"""S12: mevzuat_ara / mevzuat_getir / mevzuat_durum arac katmani. Ag yok: sentetik Word HTML (gercek kanun degil)."""
import base64
import dataclasses
import json

import httpx
import pytest
from fastmcp import Client

from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.sources.mevzuat import MevzuatKaydi
from tests.conftest import _nosleep

BELGE = """<html><head><meta http-equiv=Content-Type content="text/html; charset=Windows-1254"></head><body>
<p>DENEME SÖZLEŞMELER KANUNU</p>
<p>Kanun Numarası : 9901</p>
<p>Amaç</p>
<p>MADDE 1 – (1) Bu Kanunun amacı denemedir.</p>
<p>Kapsam</p>
<p>MADDE 2 – (1) Bu Kanun tüm sözleşmeleri kapsar.</p>
<p>(2) (Değişik: 4/12/2019-7186/5 md.) Aşağıdakiler kapsam dışıdır:</p>
<p>a) kamu ihaleleri,</p>
<p>b) uluslararası anlaşmalar.</p>
<p>MADDE 3 – (Mülga: 13/2/2011-6111/34 md.)</p>
<p>GEÇİCİ MADDE 1 – (1) Geçiş hükmü.</p>
</body></html>""".encode("cp1254")


class Up:
    def __init__(self, icerik=BELGE):
        self.icerik, self.belge_cagri, self.script = icerik, 0, []

    def __call__(self, req: httpx.Request):
        body = json.loads(req.content)
        if req.url.path == "/mevzuat/getDocumentContent":
            self.belge_cagri += 1
            if self.script:
                kod = self.script.pop(0)
                return httpx.Response(kod, headers={"Retry-After": "30"})
            return httpx.Response(200, json={"data": {"content": base64.b64encode(self.icerik).decode(), "mimeType": "text/html",
                                                      "version": 1}, "metadata": {"FMTY": "SUCCESS"}})
        return httpx.Response(404, text="yok")


K = MevzuatKaydi("777001", "9901", "DENEME SÖZLEŞMELER KANUNU", "KANUN", False, "11.01.2011", "27836", "5", None)


@pytest.fixture
def up():
    return Up()


@pytest.fixture
def srv(settings, store, up):
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(up), sleep=_nosleep))


async def call(server, name, **args):
    async with Client(server) as c:
        r = await c.call_tool(name, args, raise_on_error=False)
    return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)


async def test_katalog_yokken_ara_bos_ve_uyarir(srv):
    r = await call(srv, "mevzuat_ara", ifade="sözleşmeler")
    assert r["sonuc_sayisi"] == 0 and "mevzuat_katalog_eksik" in r["uyari_kodlari"]


async def test_ara_ad_ve_numarayla_bulur(srv, store):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_ara", ifade="sozlesmeler kanunu")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:777001"] and r["uyari_kodlari"] == []
    assert (await call(srv, "mevzuat_ara", ifade="9901"))["sonuclar"][0]["mevzuat_no"] == "9901"
    assert (await call(srv, "mevzuat_ara", ifade="x", tur="kanun;drop"))["hata"] == "gecersiz_girdi"


async def test_ara_ayni_adli_kayitlarda_not(srv, store):
    eski = dataclasses.replace(K, mevzuat_id="777002", no="1201", rg_tarihi="01.09.1971")
    store.mevzuat_katalog_yaz("KANUN", [K, eski], toplam=2, tamam=True)
    r = await call(srv, "mevzuat_ara", ifade="sozlesmeler kanunu")
    assert [x["mevzuat_no"] for x in r["sonuclar"]] == ["9901", "1201"]
    assert any("9901" in n and "1201" in n for n in r["notlar"])
    r = await call(srv, "mevzuat_ara", ifade="9901")
    assert r["notlar"] == []


async def test_getir_fikra_bent_ve_onbellek(srv, store, up):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="2", fikra=2, bent="b")
    assert r["durum"] == "BULUNDU" and "uluslararası" in r["metin"] and "kamu" not in r["metin"]
    assert r["mevzuat"]["id"] == "mevzuat:777001" and r["mevzuat"]["ad"] == K.ad and r["madde"] == "ana:2"
    assert r["degisiklik_zinciri"] and r["belge"]["kodlama"] == "cp1254" and r["belge"]["onbellekten"] is False
    assert "mevzuat_dogrulanmadi" not in r["uyari_kodlari"] and r["veri_notu"]  # 2026-12-19 canli dogrulandi
    r2 = await call(srv, "mevzuat_getir", mevzuat="mevzuat:777001", madde="1")
    assert r2["durum"] == "BULUNDU" and r2["belge"]["onbellekten"] is True and up.belge_cagri == 1
    assert r2["belge"]["raw_sha256"] == r["belge"]["raw_sha256"]
    defter = store.ledger_list("mevzuat:777001")
    assert {d["action"] for d in defter} == {"getir", "madde"} and all(d["kind"] == "mevzuat" for d in defter)


async def test_yok_mulga_ve_durum_araci(srv, store):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    assert (await call(srv, "mevzuat_getir", mevzuat="9901", madde="99"))["durum"] == "YOK"
    assert (await call(srv, "mevzuat_getir", mevzuat="9901", madde="ek 1"))["durum"] == "YOK"  # ana:1 ile karismaz
    d = await call(srv, "mevzuat_durum", mevzuat="9901", madde="3")
    assert d["durum"] == "BULUNDU" and d["yururlukte"] == "hayir" and "metin" not in d
    assert (await call(srv, "mevzuat_durum", mevzuat="9901", madde="gecici 1"))["madde"] == "gecici:1"
    assert (await call(srv, "mevzuat_getir", mevzuat="9901", madde="2", fikra=9))["durum"] == "YOK"


async def test_ayni_numara_iki_mevzuat_belirsiz_ag_yok(srv, store, up):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    store.mevzuat_katalog_yaz("KHK", [dataclasses.replace(K, mevzuat_id="888001", tur="KHK", ad="DENEME KHK")], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1")
    assert r["durum"] == "BELIRSIZ" and {a["id"] for a in r["adaylar"]} == {"mevzuat:777001", "mevzuat:888001"}
    assert up.belge_cagri == 0


async def test_katalogda_olmayan_numara(srv, store):
    r = await call(srv, "mevzuat_getir", mevzuat="4721", madde="1")
    assert r["hata"] == "kaynak_kapali" and r["kaynak"] == "mevzuat_katalog"
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="4721", madde="1")
    # canli bulgu 2026-12-19: kaynak listesinde olmayan kanunlar var (7589); "yok" kesin hukum gibi sunulmaz
    assert r["hata"] == "bulunamadi" and r["kaynak"] == "mevzuat"
    assert "katalog" in r["mesaj"] and "yoklugunu kanitlamaz" in r["mesaj"] and "ictihat_ara" not in r["mesaj"]
    assert "4721" not in r["mesaj"]  # girdi hata metnine yansimaz


@pytest.mark.parametrize("args,alan", [
    ({"mevzuat": "TBK 1", "madde": "1"}, "mevzuat"),  # 2026-12-23: kisaltma kabul edilir (test_kanun_adi), madde numarasi eklenemez
    ({"mevzuat": "https://x.y/z", "madde": "1"}, "mevzuat"),
    ({"mevzuat": "9901", "madde": "birinci kisim"}, "madde"),
    ({"mevzuat": "9901", "madde": "1", "bolge": "cetvel"}, "bolge"),
    ({"mevzuat": "9901", "madde": "1", "tarih": "dun"}, "tarih"),
    ({"mevzuat": "9901", "madde": "2", "fikra": 2, "bent": "abc"}, "bent"),
])
async def test_gecersiz_girdi_yankilanmaz(srv, store, args, alan):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", **args)
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == [alan]
    assert args[alan] not in r["mesaj"]


async def test_tarih_verilirse_tarihsel_surum_iddia_edilmez(srv, store):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1", tarih="01.01.2015")
    assert r["durum"] == "BULUNDU" and r["tarihsel_surum"] is False and "mevzuat_tarihsel_surum_yok" in r["uyari_kodlari"]


async def test_ttl_dolunca_yeniden_ceker_ayni_icerik_yeni_surum_degil(settings, store, up):
    s0 = dataclasses.replace(settings, mevzuat_ttl_s=0)
    srv = create_server(s0, store=store, client=BedestenClient(s0, transport=httpx.MockTransport(up), sleep=_nosleep))
    for _ in range(2):
        assert (await call(srv, "mevzuat_getir", mevzuat="mevzuat:777001", madde="1"))["durum"] == "BULUNDU"
    assert up.belge_cagri == 2 and store.mevzuat_surum_sayisi("777001") == 1


async def test_429_tek_istek_hiz_siniri(srv, up):
    up.script = [429]
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:777001", madde="1")
    assert r["hata"] == "rate_limit" and up.belge_cagri == 1


async def test_yururluk_notu_mulga_ve_degisik_maddede(srv, store):
    # canli bulgu 2026-12-19: HMK m.107 mulga (7589/19) ama 7589 gecici 1(10) ile onceki davalarda uygulanmaya devam ediyor.
    # "yururlukte" alani isaretten tahmindir; mulga/degisik maddede gecis hukmu uyarisi sabit metinle doner.
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    for madde, var in (("3", True), ("2", True), ("1", False)):
        for arac in ("mevzuat_durum", "mevzuat_getir"):
            r = await call(srv, arac, mevzuat="9901", madde=madde)
            assert ("yururluk_notu" in r) is var, (arac, madde)
            if var:
                assert "gecis" in r["yururluk_notu"] and "yururluk tarihi" in r["yururluk_notu"]


async def test_tur_oneki_cakisan_numarayi_ayirir(srv, store, up):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    store.mevzuat_katalog_yaz("KHK", [dataclasses.replace(K, mevzuat_id="888001", tur="KHK", ad="DENEME KHK")], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="KHK 9901", madde="1")
    assert r["mevzuat"]["id"] == "mevzuat:888001" and r["mevzuat"]["tur"] == "KHK" and up.belge_cagri == 1
    r = await call(srv, "mevzuat_durum", mevzuat="Kanun 9901", madde="1")
    assert r["mevzuat"]["id"] == "mevzuat:777001"


async def test_tur_katalogunda_olmayan_numara_turu_soyler(srv, store):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="KHK 9901", madde="1")
    assert r["hata"] == "kaynak_kapali" and r["kaynak"] == "mevzuat_katalog" and "KHK" in r["mesaj"]  # KHK katalogu kurulmadi
    store.mevzuat_katalog_yaz("KHK", [dataclasses.replace(K, mevzuat_id="888001", no="696", tur="KHK")], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="KHK 9901", madde="1")
    assert r["hata"] == "bulunamadi" and "KHK katalogunda" in r["mesaj"] and "9901" not in r["mesaj"]
    r = await call(srv, "mevzuat_getir", mevzuat="4721", madde="1")
    assert r["hata"] == "bulunamadi" and "KANUN, KHK" in r["mesaj"]  # oneksiz numara: kurulu tum kataloglarda arandi


async def test_katalog_durumu_tum_turleri_gosterir(srv, store):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    store.mevzuat_katalog_yaz("CB_KARARNAME", [dataclasses.replace(K, mevzuat_id="999001", no="1", tur="CB_KARARNAME",
                                                                    ad="DENEME CUMHURBASKANLIGI KARARNAMESI")], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_ara", ifade="deneme kanunu")
    assert {k["tur"] for k in r["katalog"]} == {"KANUN", "CB_KARARNAME"} and "mevzuat_katalog_eksik" not in r["uyari_kodlari"]
    r = await call(srv, "mevzuat_ara", ifade="deneme")  # tur sozu yok: iki liste de aranir
    assert {x["tur"] for x in r["sonuclar"]} == {"KANUN", "CB_KARARNAME"}
    y = (await call(srv, "kaynak_durumu"))["yetenekler"]["mevzuat_katalog"]
    assert y["durum"] == "acik" and {t["tur"]: t["kayit"] for t in y["turler"]} == {"KANUN": 1, "CB_KARARNAME": 1}


# ------------------------------------------------------------------ kanit: alinti sinamasi, tarih, dipnot
DIPNOTLU = """<html><body>
<p>DENEME SÖZLEŞMELER KANUNU</p><p>Kanun Numarası : 9901</p>
<p>Yayımlandığı Resmî Gazete : Tarih : 4/2/2011 Sayı : 27836</p>
<p>Amaç</p><p>MADDE 1 – (1) Bu Kanunun amacı sözleşme ilişkilerini düzenlemektir.</p>
<p>II. Belirlenmesi2[3]</p>
<p>MADDE 2 – Kira bedeli, tüketici fiyat endeksindeki değişim oranını[4] geçmemek koşuluyla belirlenir.</p>
<p>Bu kural, bir yıldan uzun süreli sözleşmelerde de uygulanır.</p>
<p>MADDE 3 – (Mülga: 13/2/2016-6700/34 md.)</p>
<p>MADDE 4 – 22/4/1926 tarihli ve 818 sayılı Eski Sözleşmeler Kanunu yürürlükten kaldırılmıştır.</p>
<p>MADDE 5 – Bu Kanun 1/7/2012 tarihinde yürürlüğe girer.</p>
<p>9901 SAYILI KANUNA EK VE DEĞİŞİKLİK GETİREN MEVZUATIN YÜRÜRLÜĞE GİRİŞ TARİHLERİNİ GÖSTERİR TABLO</p>
<table><tr><td>Değiştiren Kanunun Numarası</td><td>9901 Sayılı Kanunun Değişen Maddeleri</td><td>Yürürlüğe Giriş Tarihi</td></tr>
<tr><td>6700</td><td>3</td><td>20/2/2016</td></tr>
<tr><td>7161</td><td>2</td><td>1/1/2019 tarihinden geçerli olmak üzere yayımı tarihinde</td></tr></table>
<p>[2] Bu madde 1/7/2012 tarihinden itibaren 8 yıl süreyle uygulanmaz.</p>
<p>[3] 17/1/2019 tarihli ve 7161 sayılı Kanunun 56 ncı maddesiyle, bu maddenin birinci fıkrasında yer alan “üretici fiyat endeksindeki artış” ibaresi “tüketici fiyat endeksindeki değişim” şeklinde değiştirilmiştir.</p>
<p>[4] 17/1/2019 tarihli ve 7161 sayılı Kanunun 56 ncı maddesiyle bu fıkraya ibare eklenmiştir.</p>
</body></html>""".encode("utf-8")


@pytest.fixture
def dsrv(settings, store):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(DIPNOTLU)), sleep=_nosleep))


async def test_maddede_alinti_sinanir_ve_kanit_sunulur(dsrv, store):
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2",
                   alinti="tüketici fiyat endeksindeki değişim oranını geçmemek koşuluyla")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["alinti_durumu"] in ("birebir", "normalize")
    kanit = r["kanit"]
    assert "mevzuat_tarih_verilmedi" in r["teyit_engelleri"]  # madde degismis, tarih yok: baslik da "DOĞRULANDI" demez
    for parca in ("METİNDE VAR, KESİN TEYİT YOK", "olay tarihi verilmediği", "9901", "madde 2", r["belge"]["raw_sha256"], str(r["defter_no"]), "değişim oranını"):
        assert parca in kanit, parca
    son = store.ledger_list("mevzuat:777001")[0]
    assert son["id"] == r["defter_no"] and son["sha256"] == r["belge"]["raw_sha256"]
    assert "endeksindeki" not in json.dumps(son, ensure_ascii=False)  # alinti metni deftere yazilmaz


async def test_maddede_olmayan_alinti_hatali(dsrv):
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="kiracı her zaman tahliye edilebilir hükmü")
    assert r["sonuc"] == "HATALI" and "HATALI" in r["kanit"] and "resmi metinde yok" in r["kanit"]


async def test_eski_metinden_alinti_bugunku_metinde_yok_ama_nedeni_soylenir(dsrv):
    eski = "üretici fiyat endeksindeki artış oranını geçmemek koşuluyla belirlenir"
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", alinti=eski)
    assert r["sonuc"] == "HATALI" and r["eski_metin"]["dipnot"] == 3 and "7161" in r["kanit"]
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", alinti=eski, tarih="01.06.2018")
    assert r["sonuc"] == "KISMI" and r["tarihteki_hal"]["durum"] == "DEGISMIS"  # o tarihin metniyle uyumlu; tam metin elde yok


async def test_bugunku_alinti_eski_tarih_icin_teyit_edilmez(dsrv):
    q = "tüketici fiyat endeksindeki değişim oranını"
    assert (await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", alinti=q, tarih="01.06.2020"))["sonuc"] == "TEYIT_EDILDI"
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", alinti=q, tarih="01.06.2018")
    assert r["sonuc"] == "HATALI" and "7161" in r["kanit"]  # olay tarihinde bu ibare yoktu


async def test_kesik_alinti_olay_tarihiyle_de_soylenir(dsrv):
    q = " ".join((await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2"))["metin"].split()[-4:])[:-3]  # son sozcuk yarim
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", alinti=q, tarih="01.06.2018")
    assert "KANIT: BELİRSİZ" in r["kanit"] and "ortasından kesilmiş" in r["kanit"] and "yeniden" in r["kanit"]


async def test_alinti_madde_yoksa_ya_da_kisaysa_belirsiz(dsrv):
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="77", alinti="bu kanunun amacı sözleşme ilişkileri")
    assert r["sonuc"] == "BELIRSIZ" and r["durum"] == "YOK"
    assert (await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="amacı"))["sonuc"] == "BELIRSIZ"


async def test_mulga_maddeden_alinti_teyit_olmaz(dsrv):
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="3", alinti="Mülga: 13/2/2016-6700/34 md.")
    assert r["sonuc"] == "KISMI" and "yürürlükte" in r["kanit"]


async def test_dipnotlar_ve_dipnottan_degisiklik_zinciri(dsrv):
    for arac in ("mevzuat_getir", "mevzuat_durum"):
        r = await call(dsrv, arac, mevzuat="9901", madde="2")
        assert len(r["dipnotlar"]) == 3 and "mevzuat_uygulama_kaydi" in r["uyari_kodlari"]
        assert [(z["kanun_no"], z["tarih"], z["dipnot"]) for z in r["degisiklik_zinciri"]] == [("7161", "17.01.2019", 3), ("7161", "17.01.2019", 4)]
        assert "yururluk_notu" in r
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1")
    assert "dipnotlar" not in r and "mevzuat_uygulama_kaydi" not in r["uyari_kodlari"]


async def test_tarihteki_hal(dsrv):
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1", tarih="01.01.2015")
    assert r["tarihteki_hal"]["durum"] == "AYNI" and r["tarihsel_surum"] is True and "mevzuat_tarihsel_surum_yok" not in r["uyari_kodlari"]
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="2", tarih="01.06.2018")
    assert r["tarihteki_hal"]["durum"] == "DEGISMIS" and r["tarihsel_surum"] is False
    assert r["tarihteki_hal"]["eski_ibareler"][0]["eski"] == "üretici fiyat endeksindeki artış"
    r = await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1", tarih="01.01.2010")
    assert r["tarihteki_hal"]["durum"] == "YURURLUKTE_DEGIL" and r["tarihteki_hal"]["kaldirdigi_mevzuat"] == ["818 sayılı Eski Sözleşmeler Kanunu"]
    assert (await call(dsrv, "mevzuat_getir", mevzuat="9901", madde="1", tarih="01.01.2090"))["hata"] == "gecersiz_girdi"


async def test_kanun_numarasi_mulga_ve_yonetmelikle_cakisirsa_yururlukteki_kanun(srv, store, up):
    # canli bulgu 2026-12-23: mulga katalogu eklenince 1475 gibi 66 numara belirsizlesti
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    for tur, mid in (("MULGA", "555001"), ("YONETMELIK", "555002")):
        store.mevzuat_katalog_yaz(tur, [dataclasses.replace(K, mevzuat_id=mid, tur=tur, ad="KALDIRILMIŞ HÜKÜMLER")], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1")
    assert r["mevzuat"]["id"] == "mevzuat:777001" and any("mevzuat:555001" in n for n in r["notlar"])
    assert (await call(srv, "mevzuat_getir", mevzuat="mulga 9901", madde="1"))["mevzuat"]["id"] == "mevzuat:555001"


async def test_uzun_maddede_kesilen_kisimdaki_alinti_da_sinanir(settings, store):
    uzun = BELGE.decode("cp1254").replace("Bu Kanunun amacı denemedir.", "Bu Kanunun amacı denemedir. " + "dolgu metni " * 4000 + "sondaki özel hüküm burada biter.")
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    srv = create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(uzun.encode("cp1254"))), sleep=_nosleep))
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="sondaki özel hüküm burada biter")
    assert r["sonuc"] == "TEYIT_EDILDI" and "mevzuat_metin_kesildi" in r["uyari_kodlari"]


# ------------------------------------------------------------------ resmi site yanit vermezse yerel kopya
@pytest.mark.parametrize("kod", [429, 500, 403])
async def test_kaynak_yanit_vermezse_yerel_kopya_uyariyla_verilir(settings, store, up, kod):
    # canli bulgu 2026-12-23: 4857'nin metni yereldeyken "hiz siniri" hatasi dondu
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    s0 = dataclasses.replace(settings, mevzuat_ttl_s=0, retries=0)
    srv = create_server(s0, store=store, client=BedestenClient(s0, transport=httpx.MockTransport(up), sleep=_nosleep))
    assert (await call(srv, "mevzuat_getir", mevzuat="9901", madde="1"))["durum"] == "BULUNDU"
    up.script = [kod] * 4
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="Bu Kanunun amacı denemedir")
    assert r["durum"] == "BULUNDU" and "mevzuat_yerel_kopya" in r["uyari_kodlari"] and r["sonuc"] == "TEYIT_EDILDI"
    assert "güncelliği şu an denetlenemedi" in r["kanit"]


async def test_eski_yerel_kopya_tam_teyit_vermez(settings, store, up):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    store.mevzuat_doc_kaydet("777001", BELGE, "cp1254")
    store._db.execute("UPDATE mevzuat_doc SET son_gozlem='2026-01-01T00:00:00+00:00'")
    up.script = [429]
    srv = create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(up), sleep=_nosleep))
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="Bu Kanunun amacı denemedir")
    assert r["sonuc"] == "KISMI" and "01.01.2026" in r["kanit"]
