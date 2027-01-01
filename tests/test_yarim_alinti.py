"""Metinde bulunan alinti her zaman teyit degildir (Fable denetimi 2026-12-28): cumlenin sonundaki "edilemez" kesilmis olabilir,
sozler karsi oya ait olabilir, ayni numara baska dairede de bulunabilir, gecici maddenin donemi gecmis olabilir. Kanitin ilk
satiri `kesin_teyit` ile ayni seyi soyler."""
import dataclasses

import httpx
import pytest

from hukuk_mcp import kanit as kn
from hukuk_mcp.envelope import TEYIT_ENGELI
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.verify import cumle_devami, locate
from tests import conftest as cf
from tests.conftest import _nosleep
from tests.test_faz1b import call
from tests.test_mevzuat_araclari import K, Up

TAM = {"daire": "11. HD", "esas_no": "2021/35162", "karar_no": "2021/9017", "tarih": "05.10.2021"}
BAS = "<html><body><p>11. Hukuk Dairesi         2021/35162 E.  ,  2021/9017 K.</p>"
GOVDE = ("Somut olayda sözleşmenin feshinin haklı olduğu kabul edilemez. İhtarın süresinde çekildiği söylenemez. Davalının kusurlu "
         "olduğu yönündeki gerekçe yerinde değildir. Kiracının temerrüdü gerçekleşmiştir. Zararın davalıdan kaynaklandığı ispatlanmamıştır.")
YENI = (BAS + "<p>I. DAVA</p><p>Davacı vekili; devrin muvazaalı olduğunu ileri sürmüştür.</p><p>V. TEMYİZ</p><p>C. Gerekçe</p><p>" + GOVDE
        + "</p><p>VI. KARAR</p><p>Kararın BOZULMASINA, 05.10.2021 tarihinde oy çokluğuyla karar verildi.</p><p>KARŞI OY</p>"
        "<p>Muvazaanın ispatlandığı görüşündeyim.</p></body></html>")
ESKI = (BAS + "<p>Taraflar arasındaki davanın yapılan yargılaması sonunda verilen hüküm temyiz edilmekle dosya incelendi, gereği düşünüldü:</p><p>"
        + GOVDE + "</p><p>SONUÇ: Hükmün BOZULMASINA, 05.10.2021 gününde oybirliğiyle karar verildi.</p></body></html>")


# ------------------------------------------------------------------ yarim cumle
@pytest.mark.parametrize("alinti,devam", [
    ("sözleşmenin feshinin haklı olduğu kabul", "edilemez."),
    ("İhtarın süresinde çekildiği", "söylenemez."),
    ("Davalının kusurlu olduğu yönündeki gerekçe yerinde", "değildir."),
    ("Zararın davalıdan kaynaklandığı", "ispatlanmamıştır."),
])
@pytest.mark.parametrize("metin", [YENI, ESKI], ids=["baslikli", "basliksiz"])
async def test_olumsuzlamadan_once_kesilen_alinti_kesin_teyit_almaz(server, fake, metin, alinti, devam):
    fake.belgeler["100001"] = metin.encode()
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", belge_id="100001", alinti=alinti, **TAM)
    assert r["kesin_teyit"] is False and "alinti_yarim" in r["teyit_engelleri"]
    assert not r["kanit"].startswith("KANIT: DOĞRULANDI") and f'"{devam}"' in r["kanit"]


@pytest.mark.parametrize("alinti", ["Kiracının temerrüdü gerçekleşmiştir", "sözleşmenin feshinin haklı olduğu kabul edilemez",
                                    "Davalının kusurlu olduğu yönündeki gerekçe yerinde değildir."])
async def test_tam_cumle_kesin_teyit_almaya_devam_eder(server, fake, alinti):
    fake.belgeler["100001"] = YENI.encode()
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", belge_id="100001", alinti=alinti, **TAM)
    assert r["kesin_teyit"] is True and r["kanit"].startswith("KANIT: DOĞRULANDI\n")


def _devam(metin: str, alinti: str) -> str:
    return cumle_devami(metin, locate(metin, alinti))


@pytest.mark.parametrize("sonu", ["değildir", "mümkün olmaz", "doğru görülmemiştir", "gerekmediği anlaşılmıştır", "yoktur", "isabetsizdir",
                                  "hatalıdır", "usul ve yasaya aykırıdır", "iddia edilmiştir", "ileri sürülmüştür", "bozmayı gerektirmiştir",
                                  "söz konusu olamayacağından davanın reddi gerekir", "kabul edilmemesi gerekir", "yapılmayan işlem", "hükümsüzdür",
                                  "araştırma yapılmaksızın hüküm kurulmasıdır"])
def test_anlami_ceviren_devam_yakalanir(sonu):
    assert _devam(f"Mahkemece davanın kabulüne karar verilmesi {sonu}. Hüküm onanmalıdır.", "davanın kabulüne karar verilmesi") == sonu + "."


@pytest.mark.parametrize("devam", ["yerindedir", "ve kira bedelinin tahsili gerekir", "sözleşmeden doğan borcun ödenmesi içindir",
                                   "mahkemeye ait yetkidir", "incelemeye esas alınmıştır", "tamamen yerindedir", "maddi olguya uygundur",
                                   "ve taşınmazın teslimi gerekir", "ile tazminata hükmedilmesi yerindedir"])
def test_anlami_cevirmeyen_devam_engel_olmaz(devam):
    assert _devam(f"Mahkemece davanın kabulüne karar verilmesi {devam}. Aksi kabul edilemez.", "davanın kabulüne karar verilmesi") == ""


@pytest.mark.parametrize("metin,alinti", [
    ("Talebin kabulü, TBK'nın 352. maddesindeki koşullar oluşmadığından doğru değildir.", "Talebin kabulü"),
    ("Davanın kabulüne karar verilmesi 6100 sayılı HMK. hükümlerine göre isabetsizdir.", "Davanın kabulüne karar verilmesi"),
    ("Tahliyeye karar verilmesi TBK'nın 352. Maddesi karşısında isabetsizdir.", "Tahliyeye karar verilmesi"),
    ("Kararın davalı Ltd. Şti. yönünden kesinleştiği söylenemez.", "Kararın davalı"),
    ("Uyuşmazlığın TBK'nın 352. maddesine göre çözülmesi mümkün değildir.", "Uyuşmazlığın TBK'nın 352"),
    ("Uyuşmazlığın TBK'nın 352. maddesine göre çözülmesi mümkün değildir.", "Uyuşmazlığın TBK'nın 352."),
    ("Kural olarak tahliye taahhüdü geçerlidir; ancak aynı tarihte verilen taahhüt geçersizdir.", "tahliye taahhüdü geçerlidir"),
    ("Kural olarak tahliye taahhüdü geçerlidir; ancak aynı tarihte verilen taahhüt geçersizdir.", "tahliye taahhüdü geçerlidir;"),
    ("Bu taahhüt ne geçerli ne de bağlayıcı kabul edilebilir.", "Bu taahhüt ne geçerli"),
    ("Taahhüdün geçerli olduğu şüphelidir.", "Taahhüdün geçerli olduğu"),
    ("Taahhüt geçerli sayılır, yeter ki kiracı yazılı olarak üstlenmiş olsun.", "Taahhüt geçerli sayılır"),
])
def test_nokta_kisaltma_ve_istisna_cumleyi_bitirmez(metin, alinti):
    assert _devam(metin + " Hüküm onanmalıdır.", alinti), alinti


@pytest.mark.parametrize("devam", [", meğerki sözleşmede aksi kararlaştırılmış olsun", "; ancak alt kiraya verende bu hak bulunmaz",
                                   ", konut kiraları hariç olmak üzere", ", şu kadar ki süre altı ayı geçemez"])
def test_kanunda_istisna_baglaci_yakalanir(devam):
    metin = f"Kiracı, sözleşmeyi her zaman feshedebilir{devam}. Bildirim yazılı yapılır."
    assert cumle_devami(metin, locate(metin, "sözleşmeyi her zaman feshedebilir"), karar=False)


@pytest.mark.parametrize("metin,alinti", [
    ("Kiracının temerrüdü gerçekleşmiştir. Dava kabul edilemez.", "Kiracının temerrüdü gerçekleşmiştir"),
    ("Kiracının temerrüdü gerçekleşmiştir; davacı vekili duruşmaya katılmamıştır.", "Kiracının temerrüdü gerçekleşmiştir"),
    ("Kiracı tahliye edilmelidir (HGK 2017/6 E.). Aksi görüş kabul edilemez.", "Kiracı tahliye edilmelidir"),
])
def test_biten_cumle_sonrakinden_etkilenmez(metin, alinti):
    assert _devam(metin, alinti) == ""


def test_uzun_cumlenin_sonundaki_olumsuzluk_da_yakalanir_ve_gosterilir():
    ara = "dosyada toplanan delillerin ve alınan bilirkişi raporunun birlikte incelenmesiyle, " * 4
    d = _devam(f"Feshin haklı olduğu, {ara}mahkemece kabul edilemez. Hüküm onanmalıdır.", "Feshin haklı olduğu")
    assert d.endswith("kabul edilemez.") and " ... " in d and len(d) < 200


def test_cumle_sonu_kisaltmada_bitmez_paragrafta_biter():
    assert _devam("Fesih bildiriminin 6098 sayılı K. m. 315 uyarınca geçerli olduğu kabul edilemez.", "Fesih bildiriminin 6098 sayılı").endswith("edilemez.")
    assert _devam("Davanın kabulüne karar verilmesi\n\nGeçerli değildir başlığı", "Davanın kabulüne karar verilmesi") == ""


# ------------------------------------------------------------------ kanunda yarim cumle, gecici madde
KANUN = """<html><body><p>DENEME KANUNU</p><p>Kanun Numarası : 9901</p><p>Yayımlandığı R.Gazete : Tarih : 4/2/2011 Sayı : 27836</p>
<p>MADDE 1 – Kiracı aleyhine düzenleme yapılamaz.</p><p>MADDE 2 – Taraflar dürüstlük kuralına uymakla yükümlüdür.</p>
<p>GEÇİCİ MADDE 1 – Kira artışı 1/7/2024 tarihine kadar yüzde yirmi beşi geçemez.</p>
<p>MADDE 3 – Bu Kanun yayımı tarihinde yürürlüğe girer.</p>
<p>9901 SAYILI KANUNA EK VE DEĞİŞİKLİK GETİREN MEVZUATIN YÜRÜRLÜĞE GİRİŞ TARİHİNİ GÖSTERİR LİSTE</p>
<table><tr><td>Değiştiren Kanunun Numarası</td><td>Değişen Maddeler</td><td>Yürürlüğe Giriş Tarihi</td></tr>
<tr><td>5020</td><td>2</td><td>26/12/2013</td></tr></table></body></html>"""


@pytest.fixture
def kanun(settings, store):
    store.mevzuat_katalog_yaz("KANUN", [dataclasses.replace(K)], toplam=1, tamam=True)
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(KANUN.encode())), sleep=_nosleep))


async def test_kanunda_olumsuzlamadan_once_kesilen_alinti(kanun):
    r = await call(kanun, "mevzuat_getir", mevzuat="9901", madde="1", alinti="Kiracı aleyhine düzenleme")
    assert r["kesin_teyit"] is False and "alinti_yarim" in r["teyit_engelleri"] and '"yapılamaz."' in r["kanit"]
    r = await call(kanun, "mevzuat_getir", mevzuat="9901", madde="1", alinti="Kiracı aleyhine düzenleme yapılamaz")
    assert "alinti_yarim" not in r["uyari_kodlari"]


async def test_gecici_madde_kesin_teyit_almaz(kanun):
    r = await call(kanun, "mevzuat_getir", mevzuat="9901", madde="gecici 1", tarih="01.03.2025", alinti="yüzde yirmi beşi geçemez")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kesin_teyit"] is False and "mevzuat_gecici_madde" in r["teyit_engelleri"]
    assert not r["kanit"].startswith("KANIT: DOĞRULANDI") and "dönem" in r["kanit"]
    r = await call(kanun, "mevzuat_getir", mevzuat="9901", madde="2", alinti="dürüstlük kuralına uymakla yükümlüdür")
    assert "mevzuat_gecici_madde" not in r["uyari_kodlari"]


# ------------------------------------------------------------------ baslik kesin_teyit ile ayni seyi soyler
@pytest.mark.parametrize("alinti", ["Muvazaanın ispatlandığı görüşündeyim", "devrin muvazaalı olduğunu ileri sürmüştür"])
async def test_karsi_oy_ve_iddia_dogrulandi_basligi_tasimaz(server, fake, alinti):
    fake.belgeler["100001"] = YENI.encode()
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", belge_id="100001", alinti=alinti, **TAM)
    ilk = r["kanit"].splitlines()[0]
    assert r["kesin_teyit"] is False and "DOĞRULANDI" not in ilk and "GÖRÜŞÜ DEĞİL" in ilk


@pytest.mark.parametrize("kod", sorted(TEYIT_ENGELI))
def test_her_engelin_avukat_dilinde_sozu_var(kod):
    assert kn.ENGEL_SOZU[kod] and "DOĞRULANDI" not in kn.kanit_basligi("TEYIT_EDILDI", [kod])
    assert kn.kanit_basligi("TEYIT_EDILDI", []) == "KANIT: DOĞRULANDI"


async def test_defter_engelli_teyidi_teyit_saymaz(server, fake):
    fake.belgeler["100001"] = YENI.encode()
    await call(server, "ictihat_ara", phrase="x")
    await call(server, "ictihat_dogrula", belge_id="100001", alinti="Muvazaanın ispatlandığı görüşündeyim", **TAM)
    await call(server, "ictihat_dogrula", belge_id="100001", alinti="Kiracının temerrüdü gerçekleşmiştir", **TAM)
    k = [x for x in (await call(server, "teyit_defteri"))["kayitlar"] if x["action"] == "dogrula"]
    assert [x["teyit"] for x in k] == [True, False]


# ------------------------------------------------------------------ daire verilmeden
async def test_daire_verilmeyen_numara_kesin_teyit_almaz(server, fake, monkeypatch):
    monkeypatch.setattr(cf, "DECISIONS", cf.DECISIONS + [cf._dec("100009", "YARGITAYKARARI", "3. Hukuk Dairesi", 2021, 35162, 2021, 9017,
                                                              "2021-11-05T00:00:00.000+00:00", "05.11.2021", "2021/35162", "2021/9017")])
    await call(server, "ictihat_ara", phrase="x", daire="H11")  # yerelde yalniz 11. HD karari var
    r = await call(server, "ictihat_dogrula", esas_no="2021/35162", karar_no="2021/9017")
    assert r["kesin_teyit"] is False and "kunye_daire_verilmedi" in r["teyit_engelleri"]
    assert "DAİRESİ SINANMADI" in r["kanit"].splitlines()[0] and "11. Hukuk Dairesi" in r["kanit"]


async def test_daire_ya_da_belge_verilince_engel_yok(server):
    await call(server, "ictihat_ara", phrase="x")
    for ek in ({"daire": "H11"}, {"belge_id": "100001"}):
        r = await call(server, "ictihat_dogrula", esas_no="2021/35162", karar_no="2021/9017", **ek)
        assert r["kesin_teyit"] is True, ek
