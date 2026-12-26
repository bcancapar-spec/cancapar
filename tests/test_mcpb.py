"""Tek tikla kurulan uzanti: paketteki ortam ana paketle ayni, manifest sunucuyla ayni, dosyada yalniz gerekenler var."""
import importlib.util
import json
import re
import tomllib
import zipfile
from pathlib import Path

import pytest

from hukuk_mcp import __version__

KOK = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("mcpb_kur", KOK / "tools" / "mcpb_kur.py")
mk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mk)

pytestmark = pytest.mark.skipif(not (KOK / "yayin").is_dir() and not (KOK / "LICENSE").is_file(), reason="paket kaynagi yok")


def _toml(yol):
    return tomllib.loads((KOK / yol).read_text(encoding="utf-8"))


def test_ortam_ana_paketle_ayni():
    ana, paket = _toml("pyproject.toml")["project"], _toml("paket/pyproject.toml")["project"]
    ek = ana["optional-dependencies"]
    assert set(paket["dependencies"]) == set(ana["dependencies"] + ek["veriseti"] + ek["gomme"] + ek["grafik"])
    assert paket["version"] == ana["version"] == __version__
    kilit = (KOK / "paket" / "uv.lock").read_text(encoding="utf-8")
    assert re.search(rf'name = "hukuk-mcp"\nversion = "{re.escape(__version__)}"', kilit)


def test_manifest_turkce_ve_kurallara_uygun():
    from tests.test_lint import yasaklar

    m = mk.manifest()
    assert yasaklar(json.dumps(m, ensure_ascii=False)) == []
    assert m["server"]["type"] == "uv" and m["version"] == __version__ and m["author"]["name"] == "Bayram Can Çapar"


async def test_manifest_araclari_sunucununkiyle_ayni():
    assert await mk.sunucu_araclari() == set(mk.ARACLAR)


def test_paket_yalniz_gerekenleri_tasir(tmp_path):
    mk.klasor_kur(tmp_path / "k")
    mk.paketle(tmp_path / "k", tmp_path / "a.mcpb")
    mk.paketle(tmp_path / "k", tmp_path / "b.mcpb")
    assert (tmp_path / "a.mcpb").read_bytes() == (tmp_path / "b.mcpb").read_bytes()
    adlar = set(zipfile.ZipFile(tmp_path / "a.mcpb").namelist())
    assert {"manifest.json", "baslat.py", "pyproject.toml", "uv.lock", ".python-version", "icon.png", "LICENSE", "NOTICE", "src/hukuk_mcp/server.py",
            "src/hukuk_mcp/mevzuat_listesi.json", "src/hukuk_mcp/kopru_raporu.json", "src/hukuk_mcp/arsiv_dosyalari.json", "src/hukuk_mcp/goruntu_oku.ps1"} <= adlar
    assert not [a for a in adlar if "__pycache__" in a or a.startswith(("tests/", "tools/", "docs/"))]


def test_kurulan_paket_veri_dosyalarini_tasir():
    # 0.3.0 hazirliginda cekirdek_mevzuat.txt kurulan pakete girmiyordu: temel kanunlar adimi yeni bilgisayarda acilmazdi
    desenler = _toml("pyproject.toml")["tool"]["setuptools"]["package-data"]["hukuk_mcp"]
    veri = [p for p in (KOK / "src" / "hukuk_mcp").rglob("*") if p.is_file() and p.suffix not in (".py", ".pyc")]
    assert len(veri) >= 5 and not [p.name for p in veri if p.parent.name != "hukuk_mcp" or not any(p.match(d) for d in desenler)]
