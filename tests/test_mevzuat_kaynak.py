"""S12: mevzuat kaynagi (tel bicimi probe 2026-12-18 ile olculdu: H_bulk), onbellek tablolari ve kimlik grameri. Ag yok."""
import base64
import json

import httpx
import pytest

from hukuk_mcp.errors import GecersizGirdi, SourceChanged, UpstreamError
from hukuk_mcp.ids import parse_mevzuat_ref
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.sources.mevzuat import MevzuatClient, katalog_govdesi, mevzuat_belge_govdesi
from hukuk_mcp.store import SCHEMA_VERSION, Store
from tests.conftest import _nosleep

KAYIT = {"mevzuatId": "102921", "mevzuatNo": 2809, "mevzuatAdi": "YÜKSEKÖĞRETİM KURUMLARI TEŞKİLATI KANUNU",
         "mevzuatTur": {"name": "KANUN", "description": "Kanun"}, "mukerrer": False, "mevzuatTertip": "5",
         "resmiGazeteTarihi": "1983-03-30T00:00:00.000+00:00", "resmiGazeteSayisi": "17944",
         "kayitTarihi": None, "guncellemeTarihi": "2024-01-02", "url": None, "ekler": [], "gerekceId": None}


class Up:
    def __init__(self, cevap=None):
        self.govdeler, self.cevap = [], cevap

    def __call__(self, req):
        body = json.loads(req.content)
        self.govdeler.append((req.url.path, body))
        if self.cevap is not None:
            return self.cevap(req, body)
        if req.url.path == "/mevzuat/searchDocuments":
            return httpx.Response(200, json={"data": {"mevzuatList": [KAYIT, KAYIT | {"mevzuatId": "103339", "mevzuatNo": "6643",
                                                                                     "mevzuatAdi": "TÜRK ECZACILARI BİRLİĞİ KANUNU"}],
                                                      "total": 917}, "metadata": {"FMTY": "SUCCESS"}})
        icerik = "<html><p>MADDE 1 – Deneme</p></html>".encode("cp1254")
        return httpx.Response(200, json={"data": {"content": base64.b64encode(icerik).decode(), "mimeType": "text/html",
                                                  "version": 3}, "metadata": {"FMTY": "SUCCESS"}})


def _istemci(settings, up):
    return MevzuatClient(BedestenClient(settings, transport=httpx.MockTransport(up), sleep=_nosleep))


def test_govdeler_probe_ile_olculen_bicimde():
    assert katalog_govdesi("KANUN", 3) == {"data": {"pageSize": 20, "pageNumber": 3, "mevzuatTurList": ["KANUN"]},
                                           "applicationName": "UyapMevzuat", "paging": True}
    assert mevzuat_belge_govdesi("102921") == {"data": {"id": "102921", "documentType": "MEVZUAT"},
                                               "applicationName": "UyapMevzuat"}


async def test_katalog_sayfasi_ayristirir(settings):
    up = Up()
    kayitlar, toplam = await _istemci(settings, up).katalog_sayfasi("KANUN", 1)
    assert toplam == 917 and [k.mevzuat_id for k in kayitlar] == ["102921", "103339"]
    k = kayitlar[0]
    assert (k.no, k.tur, k.mukerrer, k.rg_tarihi, k.rg_sayisi) == ("2809", "KANUN", False, "30.03.1983", "17944")
    assert up.govdeler[0][0] == "/mevzuat/searchDocuments"


@pytest.mark.parametrize("bozuk", [
    {"data": {"mevzuatList": "x", "total": 1}},
    {"data": {"mevzuatList": [KAYIT | {"mevzuatId": "../x"}], "total": 1}},
    {"data": {"mevzuatList": [KAYIT], "total": "cok"}},
    {"data": {"mevzuatList": [KAYIT] * 101, "total": 5000}},
])
async def test_katalog_bozuk_sekil_kaynak_degismis(settings, bozuk):
    up = Up(lambda req, body: httpx.Response(200, json=bozuk | {"metadata": {"FMTY": "SUCCESS"}}))
    with pytest.raises((SourceChanged, UpstreamError)):
        await _istemci(settings, up).katalog_sayfasi("KANUN", 1)


async def test_belge_ham_bayt_doner_ve_fmty_hatasi_tekrarlanmaz(settings):
    up = Up()
    raw = await _istemci(settings, up).belge("102921")
    assert raw.content == "<html><p>MADDE 1 – Deneme</p></html>".encode("cp1254") and raw.mime == "text/html"
    assert up.govdeler[0] == ("/mevzuat/getDocumentContent", mevzuat_belge_govdesi("102921"))
    up2 = Up(lambda req, body: httpx.Response(200, json={"data": None, "metadata": {"FMTY": "ERROR"}}))
    with pytest.raises(UpstreamError):
        await _istemci(settings, up2).belge("102921")
    assert len(up2.govdeler) == 1


@pytest.mark.parametrize("girdi,beklenen", [
    ("6098", ("no", "6098")), (" 4721 ", ("no", "4721")), ("mevzuat:102921", ("id", "102921")),
    ("MEVZUAT:102921", ("id", "102921")),
])
def test_mevzuat_referansi(girdi, beklenen):
    r = parse_mevzuat_ref(girdi)
    assert (r.tur, r.deger) == beklenen and r.mevzuat_turu == ""


# Kaynak tur kodlari: docs/mevzuat-turleri.json (2026-12-19, /mevzuat/mevzuatTypes). Numara turler arasinda cakisir
# (orn. 269 hem KANUN hem KHK); tur oneki secimi kullaniciya birakir, tahmin yapilmaz.
@pytest.mark.parametrize("girdi,tur,no", [
    ("KHK 375", "KHK", "375"), ("khk  696", "KHK", "696"), ("Kanun 4857", "KANUN", "4857"), ("KANUN 6098", "KANUN", "6098"),
    ("CBK 1", "CB_KARARNAME", "1"), ("CB_KARARNAME 1", "CB_KARARNAME", "1"), ("cbk 17", "CB_KARARNAME", "17"),
    # 2026-12-23: mulga, tuzuk ve yonetmelik kataloglari kuruldu; tuzuk numaralari 8 hanelidir (20135150)
    ("Mülga 818", "MULGA", "818"), ("mulga_khk 556", "MULGA_KHK", "556"), ("Tüzük 20135150", "TUZUK", "20135150"),
    ("YONETMELIK 5", "YONETMELIK", "5"), ("cb_yonetmelik 2646", "CB_YONETMELIK", "2646"),
    # 2026-12-24: dilekcede "mulga" sozu turun ya da numaranin yaninda yazilir
    ("Mülga KHK 556", "MULGA_KHK", "556"), ("556 sayılı mülga KHK", "MULGA_KHK", "556"), ("mülga 556 sayılı KHK", "MULGA_KHK", "556"),
    ("mülga 556 sayılı Kanun Hükmünde Kararname", "MULGA_KHK", "556"), ("818 sayılı mülga Kanun", "MULGA", "818"), ("Mülga Kanun 818", "MULGA", "818"),
])
def test_mevzuat_referansi_tur_oneki(girdi, tur, no):
    r = parse_mevzuat_ref(girdi)
    assert (r.tur, r.deger, r.mevzuat_turu) == ("no", no, tur)


@pytest.mark.parametrize("girdi", ["", "https://mevzuat.gov.tr/x", "bedesten:1", "mevzuat:../x", "TBK 344", "6098a", "1234567",
                                   "khk", "KHK 37a", "KHK 375 344", "TEBLIG 5"])
def test_mevzuat_referansi_reddi(girdi):
    with pytest.raises(GecersizGirdi) as ei:
        parse_mevzuat_ref(girdi)
    assert ei.value.alanlar == ["mevzuat"] and (not girdi or girdi not in str(ei.value))


def test_store_sema_surumu_ve_v1_dosya_yukselir(tmp_path):
    assert SCHEMA_VERSION == 3  # 2: mevzuat tablolari, 3: icerksiz FTS5 (S11)
    s = Store(tmp_path / "h.sqlite3")
    s._db.execute("PRAGMA user_version=1")
    s._db.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
    s._db.commit()
    s.close()
    s2 = Store(tmp_path / "h.sqlite3")
    assert s2._db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    s2.close()


def test_katalog_onbellek_arama(tmp_path):
    from hukuk_mcp.sources.mevzuat import MevzuatKaydi
    s = Store(tmp_path / "h.sqlite3")
    k1 = MevzuatKaydi("1", "6098", "TÜRK BORÇLAR KANUNU", "KANUN", False, "04.02.2011", "27836", "5", None)
    k2 = MevzuatKaydi("2", "4721", "TÜRK MEDENİ KANUNU", "KANUN", False, "08.12.2001", "24607", "5", None)
    k3 = MevzuatKaydi("3", "6098", "MÜKERRER DENEME KANUNU", "KANUN", True, None, None, None, None)
    s.mevzuat_katalog_yaz("KANUN", [k1, k2, k3], toplam=3, tamam=True)
    assert [r["mevzuat_id"] for r in s.mevzuat_katalog_ara("borclar", "KANUN")] == ["1"]  # Turkce katlama
    assert [r["mevzuat_id"] for r in s.mevzuat_katalog_ara("türk kanunu", "KANUN")] == ["2", "1"]  # kisa (ozgul) ad once
    assert {r["mevzuat_id"] for r in s.mevzuat_no_bul("6098")} == {"1", "3"}
    d = s.mevzuat_katalog_durum("KANUN")
    assert d["kayit"] == 3 and d["toplam"] == 3 and d["tamam"] is True
    s.close()


def test_katalog_aramasi_ozgul_ad_once_tarihsiz_kayit_dusmez(tmp_path):
    # canli katalog 2026-12-19: 182 kayitta RG tarihi bos (TBK, 4857 dahil); tarih sirasi onlari sona atiyordu
    from hukuk_mcp.sources.mevzuat import MevzuatKaydi
    s = Store(tmp_path / "h.sqlite3")
    s.mevzuat_katalog_yaz("KANUN", [
        MevzuatKaydi("10", "6101", "TÜRK BORÇLAR KANUNUNUN YÜRÜRLÜĞÜ VE UYGULAMA ŞEKLİ HAKKINDA KANUN", "KANUN", False,
                     "04.02.2011", "27836", "5", None),
        MevzuatKaydi("11", "5834", "KARŞILIKSIZ ÇEK VE PROTESTOLU SENETLER İLE KREDİ VE KREDİ KARTLARI BORÇLARINA İLİŞKİN "
                     "KAYITLARIN DİKKATE ALINMAMASI HAKKINDA KANUN", "KANUN", False, "28.01.2009", "27124", "5", None),
        MevzuatKaydi("12", "6098", "TÜRK BORÇLAR KANUNU", "KANUN", False, None, None, "5", None),
        MevzuatKaydi("13", "1475", "İŞ KANUNU", "KANUN", False, "01.09.1971", "13943", "5", None),
        MevzuatKaydi("14", "4857", "İŞ KANUNU", "KANUN", False, None, None, "5", None),
        MevzuatKaydi("15", "5543", "İSKAN KANUNU", "KANUN", False, "26.09.2006", "26303", "5", None),
        MevzuatKaydi("16", "6085", "SAYIŞTAY KANUNU", "KANUN", False, "19.12.2010", "27790", "5", None),
    ], toplam=7, tamam=True)
    assert [r["mevzuat_no"] for r in s.mevzuat_katalog_ara("borclar", "KANUN", 1)] == ["6098"]
    assert [r["mevzuat_no"] for r in s.mevzuat_katalog_ara("borclar", "KANUN")] == ["6098", "6101", "5834"]
    # tam kelime eslesmesi once; kelime ortasi eslesme (SAYIS-TAY) aday degil, kelime basi (IS-KAN) sonda
    assert [r["mevzuat_no"] for r in s.mevzuat_katalog_ara("iş kanunu", "KANUN")] == ["4857", "1475", "5543"]  # esit ad: buyuk numara once
    assert [r["mevzuat_no"] for r in s.mevzuat_katalog_ara("borçlar kanunu", "KANUN", 1)] == ["6098"]  # ek almis kelime de eslesir
    s.close()


def test_mevzuat_belge_surumleri_silinmez(tmp_path):
    s = Store(tmp_path / "h.sqlite3")
    a = s.mevzuat_doc_kaydet("1", b"<p>bir</p>", "cp1254")
    b = s.mevzuat_doc_kaydet("1", b"<p>bir</p>", "cp1254")
    c = s.mevzuat_doc_kaydet("1", b"<p>iki</p>", "cp1254")
    assert a["yeni_surum"] and not b["yeni_surum"] and c["yeni_surum"]
    assert a["ilk_gozlem"] == b["ilk_gozlem"] and s.mevzuat_surum_sayisi("1") == 2
    son = s.mevzuat_doc_son("1")
    assert son["raw"] == b"<p>iki</p>" and son["raw_sha256"] == c["raw_sha256"] and son["kodlama"] == "cp1254"
    s.close()


def _katalog_arac():
    import importlib.util
    from pathlib import Path
    p = Path(__file__).resolve().parent.parent / "tools" / "mevzuat_katalog_kur.py"
    spec = importlib.util.spec_from_file_location("mevzuat_katalog_kur", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _katalog_up(toplam, bozuk_sayfa=None, kod=429):
    def cevap(req, body):
        sayfa = body["data"]["pageNumber"]
        if sayfa == bozuk_sayfa:
            return httpx.Response(kod, headers={"Retry-After": "60"})
        bas = (sayfa - 1) * 20
        n = max(0, min(20, toplam - bas))
        satirlar = [KAYIT | {"mevzuatId": str(500000 + bas + i), "mevzuatNo": str(1000 + bas + i)} for i in range(n)]
        return httpx.Response(200, json={"data": {"mevzuatList": satirlar, "total": toplam}, "metadata": {"FMTY": "SUCCESS"}})
    return Up(cevap)


async def test_katalog_kurulumu_tum_sayfalari_alir(settings, tmp_path):
    arac, s = _katalog_arac(), Store(tmp_path / "h.sqlite3")
    up = _katalog_up(45)
    r = await arac.katalog_kur(_istemci(settings, up), s, "KANUN", log=lambda *_: None)
    assert r["tamam"] and not r["durdu"] and r["tekil_kayit"] == 45 and len(up.govdeler) == 3
    assert s.mevzuat_katalog_durum("KANUN") | {"guncelleme": None} == {"tur": "KANUN", "kayit": 45, "toplam": 45,
                                                                     "tamam": True, "guncelleme": None}
    s.close()


async def test_katalog_429da_durur_eksik_isaretler(settings, tmp_path):
    arac, s = _katalog_arac(), Store(tmp_path / "h.sqlite3")
    up = _katalog_up(45, bozuk_sayfa=2)
    r = await arac.katalog_kur(_istemci(settings, up), s, "KANUN", log=lambda *_: None)
    assert r["durdu"] and "429" in r["sebep"] and not r["tamam"] and len(up.govdeler) == 2
    d = s.mevzuat_katalog_durum("KANUN")
    assert d["kayit"] == 20 and d["tamam"] is False
    s.close()
