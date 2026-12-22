#!/usr/bin/env python3
"""Butun veri setinin icerksiz kelime dizinini kurar (veriseti_kelime.sqlite3). Tek seferlik; ag kullanmaz.

Kullanim:
    python tools/veriseti_kelime_dizini_kur.py                # HUKUK_VERISETI_DIR ya da ~/.hukuk-mcp/veriseti
    python tools/veriseti_kelime_dizini_kur.py D:/veriseti --isci 4

Once kunye dizini gerekir (tools/veriseti_indeksle.py). Karar metni diske yazilmaz; yalniz kelime kokleri ve satir numaralari.
Kurulum yarida kesilirse var olan dizin degismez. Olculen: 8 GB, 17 dakika (10 surec). Kurulduktan sonra calisan
sunucular yeniden baslatilinca dizini kullanir.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from hukuk_mcp.config import Settings
from hukuk_mcp.kelime_dizini import kur
from hukuk_mcp.veriseti import VerisetiHatasi

EN_AZ_BOS_GB = 15  # dizin + birlestirme sirasindaki gecici alan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    varsayilan = Path(os.environ.get("HUKUK_VERISETI_DIR") or Path.home() / ".hukuk-mcp" / "veriseti")
    ap.add_argument("kok", nargs="?", type=Path, default=varsayilan)
    ap.add_argument("--isci", type=int, default=max(1, min(10, (os.cpu_count() or 2) - 2)))
    a = ap.parse_args(argv)
    db = Settings.from_env().veriseti_db
    if db.parent.is_dir() and shutil.disk_usage(db.parent).free < EN_AZ_BOS_GB * 1e9:
        print(f"KURULMADI: en az {EN_AZ_BOS_GB} GB bos yer gerekli")
        return 1
    try:
        r = kur(a.kok, db, isci=a.isci, log=lambda m: print(m, flush=True))
    except VerisetiHatasi as e:
        print(f"KURULMADI: {e}")
        return 1
    print(f"OZET: {r['satir']} karar, {r['boyut_mb']} MB, {r['sure_sn']} sn")
    return 0


if __name__ == "__main__":
    sys.exit(main())
