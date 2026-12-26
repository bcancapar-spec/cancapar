"""Cekirdek mevzuati onceden yerele alan arac: kaldigi yerden surer, engelde durur, elde olani yeniden istemez."""
import base64
import dataclasses

import httpx
import pytest

from hukuk_mcp.pacer import SharedPacer
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.sources.mevzuat import MevzuatClient, MevzuatKaydi
from tests.conftest import _nosleep
from tools.mevzuat_besle import CEKIRDEK_LISTE, besle, liste_oku, sirala

BELGE = "<html><p>MADDE 1 – Deneme</p></html>".encode("utf-8")
K = MevzuatKaydi("1", "9901", "DENEME KANUNU", "KANUN", False, "11.01.2011", "27836", "5", None)


class Up:
    def __init__(self, kodlar=()):
        self.cagri, self.kodlar = 0, list(kodlar)

    def __call__(self, req):
        self.cagri += 1
        kod = self.kodlar.pop(0) if self.kodlar else 200
        if kod != 200:
            return httpx.Response(kod, headers={"Retry-After": "60"})
        return httpx.Response(200, json={"data": {"content": base64.b64encode(BELGE).decode(), "mimeType": "text/html", "version": 1},
                                         "metadata": {"FMTY": "SUCCESS"}})


def istemci(settings, up):
    return MevzuatClient(BedestenClient(dataclasses.replace(settings, retries=0), transport=httpx.MockTransport(up), sleep=_nosleep))


@pytest.fixture
def kat(store):
    store.mevzuat_katalog_yaz("KANUN", [dataclasses.replace(K, mevzuat_id=str(i), no=str(9900 + i)) for i in range(1, 5)], toplam=4, tamam=True)
    store.mevzuat_katalog_yaz("MULGA", [dataclasses.replace(K, mevzuat_id="50", no="818", tur="MULGA")], toplam=1, tamam=True)
    return store


async def test_besler_ve_eldekini_yeniden_istemez(settings, kat):
    up = Up()
    r = await besle(istemci(settings, up), kat, ["9901", "Mulga 818", "9901", "9999"], log=lambda *_: None)
    assert (r["alinan"], r["vardi"], r["bulunamayan"], r["durdu"]) == (2, 0, ["9999"], False) and up.cagri == 2
    assert kat.mevzuat_doc_son("50")["raw"] == BELGE and kat.ledger_list("mevzuat:50")[0]["action"] == "getir"
    r = await besle(istemci(settings, up), kat, ["9901", "Mulga 818", "9902"], log=lambda *_: None)
    assert (r["alinan"], r["vardi"]) == (1, 2) and up.cagri == 3


async def test_eskiyen_metin_istenirse_tazelenir(settings, kat):
    up = Up()
    await besle(istemci(settings, up), kat, ["9901"], log=lambda *_: None)
    r = await besle(istemci(settings, up), kat, ["9901"], yenile_gun=0, log=lambda *_: None)
    assert r["alinan"] == 1 and up.cagri == 2 and kat.mevzuat_surum_sayisi("1") == 1


@pytest.mark.parametrize("kod", [429, 403])
async def test_engelde_hemen_durur(settings, kat, kod):
    up = Up([200, kod])
    r = await besle(istemci(settings, up), kat, ["9901", "9902", "9903"], log=lambda *_: None)
    assert r["durdu"] is True and r["alinan"] == 1 and up.cagri == 2 and ("429" in r["sebep"]) == (kod == 429)


class Saat:
    """Uyuyunca ilerleyen saat: beklemeler gercekten beklenmeden sayilir."""

    def __init__(self):
        self.t, self.uykular = 1000.0, []

    def __call__(self):
        return self.t

    async def uyu(self, sn):
        self.uykular.append(sn)
        self.t += sn


def _ortak(settings, up, saat):
    """Aractaki istemci ile calisan sunucunun ayni hiz kaydini paylasmasi."""
    sinir = SharedPacer(settings.pacer_path, interval_s=6.0, clock=saat, sleep=saat.uyu)
    ayar = dataclasses.replace(settings, retries=0, rate_max_wait_s=12.0)
    return MevzuatClient(BedestenClient(ayar, transport=httpx.MockTransport(up), bucket=sinir, sleep=saat.uyu)), sinir


async def test_yerel_sira_beklenir_site_uyarisi_sayilmaz(settings, kat):
    # 2026-12-23 02:17: ayni anda arama yapilinca sira 12 sn'yi asti; arac bunu "429" diye yazip durdu, oysa site uyari vermemisti.
    up, saat = Up(), Saat()
    ist, sinir = _ortak(settings, up, saat)
    for _ in range(4):
        sinir._reserve(None)  # calisan sunucunun istekleri sirayi 24 sn ileri aldi
    r = await besle(ist, kat, ["9901", "9902"], log=lambda *_: None, bekle=saat.uyu)
    assert (r["alinan"], r["durdu"], r["sebep"], up.cagri) == (2, False, "", 2)


async def test_sitenin_uyarisi_baska_surecten_gelse_de_durdurur(settings, kat):
    up, saat = Up(), Saat()
    ist, sinir = _ortak(settings, up, saat)
    sinir.penalize(60)
    r = await besle(ist, kat, ["9901"], log=lambda *_: None, bekle=saat.uyu)
    assert r["durdu"] and "429" in r["sebep"] and up.cagri == 0


async def test_uzun_aralik_calisan_sunucuyu_kilitlemez(settings, kat):
    # Aralik aracin kendi beklemesidir; ortak hiz kaydina 30 sn yazilsaydi avukatin aramasi 12 sn sinirina takilirdi.
    up, saat = Up(), Saat()
    ist, sinir = _ortak(settings, up, saat)
    r = await besle(ist, kat, ["9901", "9902", "9903"], aralik_sn=30.0, log=lambda *_: None, bekle=saat.uyu)
    assert r["alinan"] == 3 and saat.t - 1000.0 >= 60 and sinir.snapshot()["sonraki_istek_sn"] <= 6.0


async def test_gecici_ariza_atlanir_ust_uste_ikincide_durur(settings, kat):
    up = Up([500, 200, 500, 500])
    r = await besle(istemci(settings, up), kat, ["9901", "9902", "9903", "9904"], log=lambda *_: None)
    assert r["durdu"] is True and r["alinan"] == 1 and up.cagri == 4


def test_sirala_belirsiz_numarayi_secmez(kat):
    kat.mevzuat_katalog_yaz("KANUN", [dataclasses.replace(K, mevzuat_id="77", no="9901")], toplam=5, tamam=True)
    hedef, yok = sirala(kat, ["9901", "9902"])
    assert [h["mevzuat_id"] for h in hedef] == ["1", "77", "9902"[-1]] and yok == []  # ayni numarali iki kanun: ikisi de alinir


def test_cekirdek_liste_okunur():
    refs = liste_oku(CEKIRDEK_LISTE)
    assert 120 <= len(refs) <= 260 and len(set(refs)) == len(refs)
    assert {"6098", "6100", "5237", "2004", "Mulga 818", "Mulga 765", "KHK 375"} <= set(refs)


async def test_pdf_genelge_de_alinir(settings, kat, monkeypatch):
    monkeypatch.setattr("tests.test_mevzuat_besle.BELGE", b"%PDF-1.7 deneme")
    kat.mevzuat_kayit_ekle([dataclasses.replace(K, mevzuat_id="60", no="9", ad="DENEME GENELGESI", tur="CB_GENELGE")])
    r = await besle(istemci(settings, Up()), kat, ["mevzuat:60"], log=lambda *_: None)
    assert r["alinan"] == 1 and kat.mevzuat_doc_son("60")["kodlama"] == "pdf"
