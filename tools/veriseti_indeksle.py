#!/usr/bin/env python3
"""Indirilen HF veri seti icin kunye dizinini (veriseti.sqlite3) kurar (TASARIM 17 S10b). Tek seferlik; ag kullanmaz.

Kullanim:
    python tools/veriseti_indeksle.py                         # ~/.hukuk-mcp/veriseti, dizin HUKUK_MCP_HOME altina
    python tools/veriseti_indeksle.py D:/veriseti
    python tools/veriseti_indeksle.py --daire-indeksi         # var olan dizine yalniz daire indeksini ekler (yeniden kurmaz)

Once manifestteki tum dosyalar boyut + sha256 ile dogrulanir (5,5 GB icin birkac dakika); biri tutmazsa dizin kurulmaz ve
var olan dizin degismez. Metin sutunu okunmaz. Sunucuyu baglamak icin: HUKUK_VERISETI_DIR=<klasor>.
pyarrow gerekir (istege bagli bagimlilik).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hukuk_mcp.config import Settings
from hukuk_mcp.veriseti import VerisetiHatasi, birim_indeksi_ekle, indeks_kur

MANIFEST = Path(__file__).resolve().parent.parent / "src" / "hukuk_mcp" / "arsiv_dosyalari.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kok", nargs="?", type=Path, default=Path.home() / ".hukuk-mcp" / "veriseti")
    ap.add_argument("--manifest", type=Path, default=MANIFEST)
    ap.add_argument("--daire-indeksi", action="store_true", help="var olan dizine daire indeksini ekle, baska bir sey yapma")
    a = ap.parse_args(argv)
    if a.daire_indeksi:
        try:
            yeni = birim_indeksi_ekle(Settings.from_env().veriseti_db)
        except VerisetiHatasi as e:
            print(f"INDEKS EKLENMEDI: {e}")
            return 1
        print("Daire indeksi eklendi." if yeni else "Daire indeksi zaten var.")
        return 0
    manifest = json.loads(a.manifest.read_text(encoding="utf-8"))
    db = Settings.from_env().veriseti_db
    try:
        r = indeks_kur(a.kok, db, manifest)
    except VerisetiHatasi as e:
        print(f"DIZIN KURULMADI: {e}")
        return 1
    print(f"\nOZET: {r['satir']} kunye, {r['dosya']} dosya, {r['sure_sn']} sn -> {db}")
    print(f"Sunucu icin: HUKUK_VERISETI_DIR={a.kok}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
