"""Cekirdek mevzuati onceden yerele alan arac: kaldigi yerden surer, engelde durur, elde olani yeniden istemez."""
import base64
import dataclasses

import httpx
import pytest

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
    assert r["durdu"] is True and r["alinan"] == 1 and up.cagri == 2 and r["sebep"]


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
