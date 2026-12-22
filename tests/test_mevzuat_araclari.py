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
    ({"mevzuat": "TBK", "madde": "1"}, "mevzuat"),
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
    r = await call(srv, "mevzuat_ara", ifade="deneme")
    assert {k["tur"] for k in r["katalog"]} == {"KANUN", "CB_KARARNAME"} and "mevzuat_katalog_eksik" not in r["uyari_kodlari"]
    assert {x["tur"] for x in r["sonuclar"]} == {"KANUN", "CB_KARARNAME"}
    y = (await call(srv, "kaynak_durumu"))["yetenekler"]["mevzuat_katalog"]
    assert y["durum"] == "acik" and {t["tur"]: t["kayit"] for t in y["turler"]} == {"KANUN": 1, "CB_KARARNAME": 1}
