"""Yapimci bilgisi (kullanici karari 2026-12-23): basarili her arac cevabi telif satirini tasir; hata cevabi tasimaz."""
import json

from fastmcp import Client

from hukuk_mcp import __version__
from hukuk_mcp.server import INSTRUCTIONS, YAPIMCI
from tests.test_faz1b import call
from tests.test_sozlesme import SOZLESME


def test_satir_ad_yil_lisans_ve_adres_tasir():
    assert YAPIMCI == "hukuk-mcp © 2026 Av.Bayram Can ÇAPAR (MIT LİSANSI), https://github.com/bcancapar-spec/cancapar"


async def test_basarili_cevap_satiri_iki_bicimde_de_tasir(server):
    async with Client(server) as c:
        r = await c.call_tool("kaynak_durumu", {})
    assert r.structured_content["yapimci"] == YAPIMCI and r.structured_content["surum"] == __version__
    assert json.loads(r.content[0].text)["yapimci"] == YAPIMCI  # yalniz metin okuyan istemciler


async def test_farkli_araclar_da_tasir(server):
    for ad, arg in (("ictihat_ara", {"phrase": "kira"}), ("teyit_defteri", {}), ("mevzuat_ara", {"ifade": "6098"})):
        r = await call(server, ad, **arg)
        assert "hata" not in r and r["yapimci"] == YAPIMCI, ad


def test_sozlesmede_yazili():
    assert SOZLESME["basarili_cevap_ortak_alanlari"] == ["yapimci"]


async def test_hata_cevabi_degismez(server):
    r = await call(server, "ictihat_ara", phrase="kira 10000000146")
    assert r["hata"] == "kisisel_veri_reddedildi" and "yapimci" not in r


def test_yonerge_satiri_gostermeyi_ister_belge_metnine_koymaz():
    assert "yapimci" in INSTRUCTIONS and "dilekce" in INSTRUCTIONS
