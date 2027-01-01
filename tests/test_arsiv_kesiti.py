"""Arsivin bittigi ay ust katmana yapisal alanla tasinir; yarim kalan okumada kesin dil kullanilmaz (inceleme 2026-12-26)."""
import pytest

pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from fastmcp import Client  # noqa: E402

from hukuk_mcp import veriseti as vs  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_olay import OLAY, osrv  # noqa: E402,F401
from tests.test_olay_canli import _izin, _kapili_site, _kira, canli  # noqa: E402,F401

KESIT = {"yargitay": "2026-02-01", "danistay": "2025-04-01", "emsal": "2026-06-01"}


async def test_kesit_resmi_kol_tamamken_de_soylenir(canli, monkeypatch):
    srv, *_ = canli
    monkeypatch.setattr(vs.Veriseti, "eksik_baslangici", lambda self: dict(KESIT))
    for resmi in (True, False):
        r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü kiracı", olay=OLAY, daire="H3", resmi=resmi)
        assert r["arsiv_kesiti"] == {"yargitay": "2026-02", "danistay": "2025-04", "istinaf_ilk_derece": "2026-06"}, resmi
        assert r["kesin_teyit"] is False


async def test_bulunamayan_kararda_kesit_yazilir(canli, monkeypatch):
    srv, *_ = canli
    monkeypatch.setattr(vs.Veriseti, "eksik_baslangici", lambda self: dict(KESIT))
    r = await call(srv, "ictihat_dogrula", daire="H11", esas_no="2000/1")
    assert r["kunye_durumu"] == "bulunamadi" and r["arsiv_kesiti"]["yargitay"] == "2026-02" and r["kesin_teyit"] is False


async def test_yarim_kalan_arka_plan_okumasi_kesin_dil_tasimaz(osrv, monkeypatch):
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 4)
    async with Client(srv) as c:
        _izin(srv, 2)
        r = await _kira(c)
    assert r["resmi"]["durum"] == "suruyor" and r["kesin_teyit"] is False
    assert "resmi_kol_suruyor" in r["teyit_engelleri"] and all(x["teyit"] is False for x in r["resmi"]["sonuclar"] + r["sonuclar"])
