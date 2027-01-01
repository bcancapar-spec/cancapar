"""Kanit: modelin sinadigi atif, avukatin kendi basina denetleyebilecegi bir metinle sunulur (kullanici istegi 2026-12-23:
"dil modeli kararlari mevzuati da test edebilsin bu yetkiyi ispatli avukata sunabilsin")."""
import dataclasses

import httpx
import pytest

from hukuk_mcp import kanit as kn
from hukuk_mcp import mevzuat_madde as mm
from hukuk_mcp import mevzuat_zaman as mz
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from tests.conftest import _nosleep
from tests.test_faz1b import call
from tests.test_mevzuat_araclari import DIPNOTLU, K, Up


# ------------------------------------------------------------------ karar
async def test_karar_kaniti_tam(server, store):
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire="11. Hukuk Dairesi", esas_no="2021/35162", karar_no="2021/9017",
                   tarih="05.10.2021", alinti="Taşınmazın devrinin gerçek bir satış olmadığı")
    k = r["kanit"]
    assert k.startswith("KANIT: DOĞRULANDI\n")
    for parca in ("2021/35162", "2021/9017", "«Taşınmazın devrinin gerçek bir satış olmadığı»", "birebir var", r["kaynak_url"],
                  store.get_doc("100001").raw_sha256, f"defteri kaydı: {r['defter_no']}", "Sınır:", "uyan: daire, esas no, karar no, karar tarihi"):
        assert parca in k, parca


async def test_karar_kaniti_yanlis_numara_ve_uydurma_alinti(server):
    await call(server, "ictihat_ara", phrase="x")
    k = (await call(server, "ictihat_dogrula", belge_id="100001", daire="H11", esas_no="2021/99999"))["kanit"]
    assert k.startswith("KANIT: HATALI\n") and "esas no: atıfta 2021/99999, kayıtta 2021/35162" in k and "sınanmadı" in k
    k = (await call(server, "ictihat_dogrula", belge_id="100001", alinti="Haklı sebeple ortaklıktan çıkarma, her koşulda uygulanabilecek bir yoldur"))["kanit"]
    assert k.startswith("KANIT: HATALI\n") and "resmi metinde yok" in k and "Resmi metinden" not in k  # benzer parca kanit diye sunulmaz


async def test_karar_bulunamazsa_kanit_yokluk_iddia_etmez(server):
    r = await call(server, "ictihat_dogrula", daire="H11", esas_no="2000/1")
    assert r["kanit"].startswith("KANIT: BELİRSİZ\n") and "bulunamadı" in r["kanit"] and "yoktur" not in r["kanit"]
    assert f"kaydı: {r['defter_no']}" in r["kanit"]


# ------------------------------------------------------------------ madde
@pytest.fixture
def dsrv(settings, store):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(DIPNOTLU)), sleep=_nosleep))


async def test_madde_kaniti_uygulama_kaydini_ve_sinirini_soyler(dsrv):
    k = (await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", tarih="01.06.2020", alinti="tüketici fiyat endeksindeki değişim oranını geçmemek koşuluyla"))["kanit"]
    assert k.startswith("KANIT: METİNDE VAR, KESİN TEYİT YOK\n") and "8 yıl süreyle uygulanmaz" in k and "01.06.2020 tarihindeki hal" in k
    assert "https://mevzuat.adalet.gov.tr/mevzuat/777001" in k and "geçiş hükümlerini" in k


async def test_yanlis_madde_numarasi_dogru_maddeyi_gosterir(dsrv):
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="bir yıldan uzun süreli sözleşmelerde de uygulanır")
    assert r["sonuc"] == "HATALI" and r["baska_maddede"] == ["ana:2"] and "madde 2" in r["kanit"]


async def test_yanlis_fikra_hatali_ama_maddede_oldugu_soylenir(dsrv):
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", fikra=1, alinti="bir yıldan uzun süreli sözleşmelerde de uygulanır")
    assert r["sonuc"] == "HATALI" and r["maddenin_baska_yerinde"] is True and "gösterilen fıkra" in r["kanit"]
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", fikra=2, alinti="bir yıldan uzun süreli sözleşmelerde de uygulanır")
    assert r["sonuc"] == "TEYIT_EDILDI" and "2. fıkra" in r["kanit"]


async def test_mulga_kanun_alintisi_tam_teyit_olmaz(srv_mulga):
    r = await call(srv_mulga, "mevzuat_getir", mevzuat="mulga 9901", madde="1", alinti="amacı sözleşme ilişkilerini düzenlemektir")
    assert r["sonuc"] == "KISMI" and r["yururlukte"] == "hayir" and any("kaldirilmis" in n for n in r["notlar"])


@pytest.fixture
def srv_mulga(settings, store):
    store.mevzuat_katalog_yaz("MULGA", [dataclasses.replace(K, mevzuat_id="555001", tur="MULGA")], toplam=1, tamam=True)
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(DIPNOTLU)), sleep=_nosleep))


async def test_olay_tarihi_eski_kanun_donemindeyse_eski_metnin_kimligi_verilir(dsrv, store):
    store.mevzuat_katalog_yaz("MULGA", [dataclasses.replace(K, mevzuat_id="555818", no="818", tur="MULGA", ad="ESKİ KANUN")], toplam=1, tamam=True)
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1", tarih="01.01.2010")
    assert any("mevzuat:555818" in n for n in r["tarihteki_hal"]["notlar"])


# ------------------------------------------------------------------ saf islevler
def test_zaman_turkiye_saati():
    assert kn.zaman("2026-12-22T22:30:00+00:00") == "23.12.2026 01:30" and kn.zaman(None) == "bilinmiyor"


def test_degisiklik_isareti_alintiyi_bozmaz():
    metin = "Kira bedeli, (Değişik ibare: 17/1/2019-7161/56 md.) tüketici fiyat endeksine göre belirlenir."
    qr, _ = kn.maddede_sina(metin, "Kira bedeli, tüketici fiyat endeksine göre belirlenir")
    assert qr.durum == "normalize" and qr.notlar
    assert kn.maddede_sina(metin, "Kira bedeli, üretici fiyat endeksine göre belirlenir")[0].durum == "yok"


def test_uygulama_kaydi_tirnak_icindeki_eski_ibareyi_saymaz():
    assert kn.uygulama_kayitlari(["[1] ... “iki yıl süreyle uygulanır” ibaresi “üç yıl” şeklinde değiştirilmiştir."]) == []
    assert len(kn.uygulama_kayitlari(["[2] Bu madde 8 yıl süreyle uygulanmaz.", "[3] 1/1/2020 tarihli ve 7000 sayılı Kanunla eklenmiştir."])) == 1


@pytest.mark.parametrize("dipnot,beklenen", [
    ("[3] 17/1/2019 tarihli ve 7161 sayılı Kanunun 56 ncı maddesiyle, “a” ibaresi “b” şeklinde değiştirilmiştir.", ("degisik", "17.01.2019", "7161", "56")),
    ("[1] 2/7/2018 tarihli ve 703 sayılı KHK’nin 1 inci maddesiyle bu fıkra yürürlükten kaldırılmıştır.", ("mulga", "02.07.2018", "KHK-703", "1")),
    ("[4] Anayasa Mahkemesinin 1/6/2017 tarihli ve E.: 2017/1, K.: 2017/2 sayılı Kararı ile iptal edilmiştir.", ("iptal", None, None, None)),
    ("[2] Bu madde 1/7/2012 tarihinden itibaren 8 yıl süreyle uygulanmaz.", None),
])
def test_dipnottan_degisiklik(dipnot, beklenen):
    m = mm.Madde(mm.etiket_coz("5"), 1, "ana", None, "MADDE 5 - x", dipnotlar=[dipnot])
    z = mm.dipnot_degisiklikleri(m)
    assert [(x["tur"], x["tarih"], x["kanun_no"], x["madde_no"]) for x in z] == ([beklenen] if beklenen else [])


@pytest.mark.parametrize("metin,beklenen", [
    ("MADDE 647- 22/4/1926 tarihli ve 818 sayılı Borçlar Kanunu yürürlükten kaldırılmıştır.", [("818", "Borçlar Kanunu")]),
    ("MADDE 450- (1) 18/6/1927 tarihli ve 1086 sayılı Hukuk Usulü Muhakemeleri Kanunu ek ve değişiklikleri ile birlikte tümüyle yürürlükten kaldırılmıştır.",
     [("1086", "Hukuk Usulü Muhakemeleri Kanunu")]),
    ("MADDE 9- 3/7/2005 tarihli ve 5393 sayılı Belediye Kanununun 4 üncü maddesi yürürlükten kaldırılmıştır.", []),
])
def test_kaldirdiklari(metin, beklenen):
    m = mm.Madde(mm.etiket_coz("1"), 1, "ana", None, metin)
    assert [(x["no"], x["ad"]) for x in mz.kaldirdiklari([m])] == beklenen


# ------------------------------------------------------------------ ayni maddenin birden cok metni (canli 765: 448 uc kez)
TEKRARLI = """<html><body><p>ESKİ CEZA KANUNU</p>
<p>Madde 447 – Dört yüz kırk yedi.</p>
<p>Madde 448 – (1/3/1926 tarih ve 765 sayılı Kanunun hükmüdür.) Her kim bir kimseyi kasten öldürürse on beş sene hapis cezası alır.</p>
<p>Madde 447 – Yeni dört yüz kırk yedi.</p>
<p>Madde 448 – (Değişik: 9/7/1953 - 6123/1 md.) Her kim, bir kimseyi kasten öldürürse 24 seneden 30 seneye kadar cezaya mahkum olur.</p>
</body></html>""".encode("utf-8")


async def test_tekrarli_maddede_her_metin_sinanir(settings, store):
    store.mevzuat_katalog_yaz("MULGA", [dataclasses.replace(K, mevzuat_id="555765", no="765", tur="MULGA")], toplam=1, tamam=True)
    srv = create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(TEKRARLI)), sleep=_nosleep))
    r = await call(srv, "mevzuat_getir", mevzuat="mulga 765", madde="448")
    assert r["durum"] == "BELIRSIZ" and [t["tekrar_sirasi"] for t in r["tekrarlar"]] == [1, 2] and "1926" in r["tekrarlar"][0]["baslangic"]
    r = await call(srv, "mevzuat_getir", mevzuat="mulga 765", madde="448", alinti="kasten öldürürse 24 seneden 30 seneye kadar")
    assert r["sonuc"] == "KISMI" and "tekrar_sirasi=2" in r["kanit"] and "«kasten" in r["kanit"]
    r = await call(srv, "mevzuat_getir", mevzuat="mulga 765", madde="448", alinti="kasten öldürürse ölüm cezasına mahkum olur")
    assert r["sonuc"] == "HATALI"


ESKI_METINLI = """<html><body><p>ESKİ CEZA KANUNU</p>
<p>Madde 2 – (1/3/1926 tarih ve 765 sayılı Kanunun hükmüdür.) Her kim bir kimseyi kasten öldürürse on beş sene hapis cezası alır.</p>
<p>Madde 1 – Birinci madde metni.</p>
<p>Madde 2 – Her kim, bir kimseyi kasten öldürürse 24 seneden 30 seneye kadar cezaya mahkum olur.</p>
<p>Madde 3 – Üçüncü madde metni.</p></body></html>""".encode("utf-8")


async def test_alinti_maddenin_eski_metninde_ise_soylenir(settings, store):
    store.mevzuat_katalog_yaz("MULGA", [dataclasses.replace(K, mevzuat_id="555765", no="765", tur="MULGA")], toplam=1, tamam=True)
    srv = create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(ESKI_METINLI)), sleep=_nosleep))
    r = await call(srv, "mevzuat_getir", mevzuat="mulga 765", madde="2", alinti="kasten öldürürse 24 seneden 30 seneye kadar")
    assert r["sonuc"] == "KISMI" and "yürürlükte değil" in r["kanit"]
    r = await call(srv, "mevzuat_getir", mevzuat="mulga 765", madde="2", alinti="kasten öldürürse on beş sene hapis cezası")
    assert r["sonuc"] == "KISMI" and "eski metninde var" in r["kanit"] and "1/3/1926" in r["kanit"]
    r = await call(srv, "mevzuat_getir", mevzuat="mulga 765", madde="2", alinti="kasten öldürürse ölüm cezasına mahkum olur")
    assert r["sonuc"] == "HATALI"
    r = await call(srv, "mevzuat_getir", mevzuat="mulga 765", madde="2", bolge="eski_metin")
    assert r["durum"] == "BULUNDU" and "on beş sene" in r["metin"]


@pytest.mark.parametrize("alinti,durum", [
    ("yetkisi vardır. (Ek fıkra:18/6/2021-7328/1 md.) Cumhuriyet başsavcısı denetler", "birebir"),
    ("denetim yetkisi vardır. Cumhuriyet başsavcısı denetler", "normalize"),
    ("yetkisi vardır. (Ek fıkra:18/6/2021-7328/2 md.) Cumhuriyet başsavcısı denetler", "yok"),  # madde numarasi uydurma
    ("yetkisi vardır. (Ek fıkra:19/6/2021-7328/1 md.) Cumhuriyet başsavcısı denetler", "yok"),  # tarih uydurma
])
def test_alintidaki_degisiklik_notu_da_sinanir(alinti, durum):
    # toplu sinama 2026-12-23: notu bozulmus alinti "dogrulandi" donuyordu
    metin = "Madde 18- Gözetim ve denetim yetkisi vardır. (Ek fıkra:18/6/2021-7328/1 md.) Cumhuriyet başsavcısı denetler."
    assert kn.maddede_sina(metin, alinti)[0].durum == durum


async def test_bulunamayan_kararda_ne_arandigi_ve_alintinin_sinanamadigi_yazilir(server):
    r = await call(server, "ictihat_dogrula", daire="11. Hukuk Dairesi", esas_no="2000/1", karar_no="2000/2", tarih="01.02.2000",
                   alinti="kiracının tahliye taahhüdü her halde geçerlidir")
    k = r["kanit"]
    assert "Aranan: 11. Hukuk Dairesi, E. 2000/1, K. 2000/2, T. 01.02.2000" in k
    assert "alıntı verilmedi" not in k and "sınanamadı" in k and "teyitsiz" in k


def _islenemeyen(metin, no=2):
    return mm.Madde(etiket=mm.MaddeEtiketi("gecici", no), tekrar_sirasi=1, bolge="islenemeyen", baslik=None, metin=metin)


GECIS = ("GEÇİCİ MADDE 2 – Kiracının tacir ya da tüzel kişi olduğu işyeri kiralarında 323, 325, 344, 346 ve 354 üncü maddeleri "
         "1/7/2012 tarihinden itibaren 8 yıl süreyle uygulanmaz. Bu halde sözleşme hükümleri tatbik olunur.")


def test_uygulama_kaydinin_asil_hukmu_bulunur():
    # canli bulgu 2026-12-23: TBK 344 dipnotu "bu madde 8 yil uygulanmaz" der; asil hukum yalniz tacir ve tuzel kisi isyeri kiralaridir
    kayit = ["[2] Bu madde 1/7/2012 tarihinden itibaren 8 yıl süreyle uygulanmaz."]
    m = [_islenemeyen(GECIS)]
    assert kn.gecis_hukumleri(m, "344", kayit) == [GECIS]
    assert kn.gecis_hukumleri(m, "354", kayit) == [GECIS]
    assert kn.gecis_hukumleri(m, "344", ["[1] 1/1/2020 tarihli ve 7000 sayılı Kanunla eklenmiştir."]) == []  # kayit yoksa aranmaz
    for yok in ("34", "44", "8", "2012", "345"):  # sayi parcasi, sure ya da yil madde numarasi sayilmaz
        assert kn.gecis_hukumleri(m, yok, kayit) == [], yok


async def test_asil_gecis_hukmu_cevapta_ve_kanitta(settings, store):
    ek = DIPNOTLU.decode().replace("</body>", "<p><b>9901 SAYILI KANUNA İŞLENEMEYEN HÜKÜMLER</b></p><p>1- 31/3/2011 tarihli ve 6217 sayılı Kanunun hükmüdür:</p>"
                          "<p>GEÇİCİ MADDE 2 – Kiracının tacir olduğu işyeri kiralarında 1, 2 ve 3 üncü maddeleri 1/7/2012 tarihinden itibaren "
                          "8 yıl süreyle uygulanmaz.</p></body>").encode()
    assert ek != DIPNOTLU
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    srv = create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(ek)), sleep=_nosleep))
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="2", alinti="tüketici fiyat endeksindeki değişim oranını")
    assert len(r["gecis_hukumleri"]) == 1 and "tacir olduğu işyeri" in r["gecis_hukumleri"][0]
    assert "İlgili geçiş hükmü" in r["kanit"] and "tacir olduğu işyeri" in r["kanit"]


def test_kirpilan_metin_kirpildigini_soyler():
    assert kn.kirp("kısa metin", 50) == "kısa metin"
    k = kn.kirp("bir iki üç dört beş altı", 12)
    assert k == "bir iki üç (...)"
