"""S4: surumlu arac sozlesmesi (docs/arac-sozlesmesi.json) ile calisan sunucunun birebir karsilastirilmasi (TASARIM 15.3).

Sozlesme bilerek elle tutulur: arac/parametre/hata kodu degisikligi iki yerde birden yapilir, bu test farki yakalar.
"""
import json
import math
import pathlib

from fastmcp import Client

from hukuk_mcp.envelope import ERROR_FIELDS, UYARI_KODLARI
from hukuk_mcp.server import INSTRUCTIONS

SOZLESME_YOLU = pathlib.Path(__file__).parent.parent / "docs" / "arac-sozlesmesi.json"
SOZLESME = json.loads(SOZLESME_YOLU.read_text(encoding="utf-8"))
_SINIRLAR = ("minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems")


def _param(schema: dict, zorunlu: bool) -> dict:
    tur = schema.get("type") or sorted(x.get("type") for x in schema.get("anyOf", []))
    d = {"tur": tur, "zorunlu": zorunlu}
    if "default" in schema:
        d["varsayilan"] = schema["default"]
    d.update({k: schema[k] for k in _SINIRLAR if k in schema})
    return d


async def canli_araclar(server) -> tuple[dict, list]:
    async with Client(server) as c:
        tools = await c.list_tools()
    araclar = {}
    for t in tools:
        props = t.input_schema.get("properties", {})
        req = set(t.input_schema.get("required", []))
        araclar[t.name] = {"parametreler": {k: _param(v, k in req) for k, v in props.items()}}
    return araclar, tools


async def test_arac_listesi_sozlesmeyle_birebir(server):
    araclar, _ = await canli_araclar(server)
    assert set(araclar) == set(SOZLESME["araclar"]), "arac adlari sozlesmeden farkli"
    for ad, beklenen in SOZLESME["araclar"].items():
        assert araclar[ad] == beklenen, f"{ad}: parametreler sozlesmeden farkli"


async def test_arac_tavani(server):
    araclar, _ = await canli_araclar(server)
    assert SOZLESME["arac_tavani"] == 11 and len(araclar) <= SOZLESME["arac_tavani"]


def test_hata_ve_uyari_kodlari_sozlesmede():
    assert SOZLESME["hata_kodlari"] == {k: list(v) for k, v in ERROR_FIELDS.items()}
    assert SOZLESME["uyari_kodlari"] == list(UYARI_KODLARI)
    assert len(SOZLESME["zarf_degismezleri"]) == 5


async def test_aciklama_butcesi(server):
    """Arac semalari her oturumda baglama girer: aciklamalar toplam butcenin altinda kalir."""
    _, tools = await canli_araclar(server)
    toplam = len(INSTRUCTIONS)
    for t in tools:
        toplam += len(t.description or "")
        toplam += sum(len(p.get("description", "")) for p in t.input_schema.get("properties", {}).values())
    butce = SOZLESME["aciklama_butcesi_karakter"]
    jeton = math.ceil(toplam / 3.5)  # kaba tahmin: Turkce metinde ~3,5 karakter/jeton
    assert toplam <= butce, f"aciklamalar {toplam} karakter (~{jeton} jeton) > butce {butce}"
