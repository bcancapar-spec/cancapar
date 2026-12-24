#!/usr/bin/env python3
"""HF veri setini sabit surumden indirir (src/hukuk_mcp/arsiv_dosyalari.json); kurallar src/hukuk_mcp/indir.py'de.

Kullanim (kullanicinin acik onayiyla; CLAUDE.md kural 1):
    python tools/hf_veri_seti_indir.py                       # ~/.hukuk-mcp/veriseti altina, kucuk dosyadan baslayarak
    python tools/hf_veri_seti_indir.py D:/veriseti --yalniz aym_norm

Arsivin tamamini tek komutla kurmak icin: python -m hukuk_mcp.arsiv_kur
Cikis kodu 0 = tum dosyalar eslesti.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

import hukuk_mcp
from hukuk_mcp.indir import indir

MANIFEST = Path(hukuk_mcp.__file__).with_name("arsiv_dosyalari.json")
VARSAYILAN_HEDEF = Path.home() / ".hukuk-mcp" / "veriseti"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hedef", nargs="?", type=Path, default=VARSAYILAN_HEDEF)
    ap.add_argument("--yalniz", help="yalniz yolunda bu metin gecen dosyalar")
    a = ap.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    with httpx.Client(timeout=httpx.Timeout(120.0, connect=20.0), verify=True, trust_env=False) as c:
        r = indir(manifest, a.hedef, c, yalniz=a.yalniz)
    toplam = len([f for f in manifest["dosyalar"] if not a.yalniz or a.yalniz in f["path"]])
    print(f"\nOZET: {len(r['eslesen'])}/{toplam} eslesti; boyut_farkli={len(r['boyut_farkli'])} "
          f"hash_farkli={len(r['hash_farkli'])} durdu={r['durdu']} {r['sebep']}")
    return 0 if len(r["eslesen"]) == toplam else 1


if __name__ == "__main__":
    sys.exit(main())
