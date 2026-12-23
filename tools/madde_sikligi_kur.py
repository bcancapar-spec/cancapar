#!/usr/bin/env python3
"""Her kanun maddesinin arsivde kac kararda gectigini sayar (src/hukuk_mcp/madde_sikligi.json). Tek seferlik; ag kullanmaz.

Kullanim:
    python tools/madde_sikligi_kur.py                      # rastgele 480 blok, yaklasik 120 bin karar
    python tools/madde_sikligi_kur.py --blok 40 --cikti deneme.json

Once metin deposu gerekir (tools/metin_deposu_kur.py). Dosyada yalniz madde numaralari ve sayilar vardir; karar metni, kimligi
ya da kisi bilgisi yoktur. Harfli maddeler (IIK 269/a) yerel resmi kanun metinlerinden okunur: HMK 115/2-f bir benttir, madde degil.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Iterable

from hukuk_mcp import madde_atif as ma
from hukuk_mcp import mevzuat_madde as mm
from hukuk_mcp.config import Settings
from hukuk_mcp.metin_deposu import _ac, depo_yolu

HEDEF = Path(__file__).resolve().parents[1] / "src" / "hukuk_mcp" / "madde_sikligi.json"


def say(metinler: Iterable[str], harfli: frozenset[str]) -> dict[str, int]:
    out: Counter = Counter()
    for m in metinler:
        out.update({ma.sade(k, harfli) for k in ma.cikar(m)})
    return dict(out)


def _blok_say(yol: str, ilkler: list[int], harfli: frozenset[str]) -> tuple[int, dict[str, int]]:
    con = sqlite3.connect(f"{Path(yol).resolve().as_uri()}?mode=ro", uri=True)
    n, out = 0, Counter()
    try:
        for ilk in ilkler:
            b = con.execute("SELECT n, boy, ozet, veri FROM blok WHERE ilk=?", (ilk,)).fetchone()
            n += b[0]
            out.update(say(_ac(*b, range(b[0])), harfli))
    finally:
        con.close()
    return n, dict(out)


def harfli_maddeler(db: Path) -> frozenset[str]:
    """Yerel resmi kanun metinlerindeki '269/a' bicimli maddeler."""
    out = set()
    con = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
    try:
        satirlar = con.execute("SELECT k.mevzuat_no, d.raw_z FROM mevzuat_doc d JOIN mevzuat_katalog k USING(mevzuat_id) "
                               "WHERE d.id IN (SELECT MAX(id) FROM mevzuat_doc GROUP BY mevzuat_id) AND k.tur='KANUN'").fetchall()
    finally:
        con.close()
    for no, raw in satirlar:
        for m in mm.maddelere_bol(mm.html_metne(zlib.decompress(raw))[0]).maddeler:
            if m.bolge == "ana" and m.etiket.tur == "ana" and m.etiket.harf:
                out.add(f"{no}:{m.etiket.sayi}/{m.etiket.harf.lower()}")
    return frozenset(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blok", type=int, default=480)
    ap.add_argument("--isci", type=int, default=4)
    ap.add_argument("--tohum", type=int, default=20261223)
    ap.add_argument("--cikti", type=Path, default=HEDEF)
    a = ap.parse_args(argv)
    ayar = Settings.from_env()
    yol = depo_yolu(ayar.veriseti_db)
    if not yol.is_file():
        print("KURULMADI: metin deposu yok (tools/metin_deposu_kur.py)")
        return 1
    con = sqlite3.connect(f"{yol.resolve().as_uri()}?mode=ro", uri=True)
    ilkler = [r[0] for r in con.execute("SELECT ilk FROM blok ORDER BY ilk")]
    con.close()
    secilen = sorted(random.Random(a.tohum).sample(ilkler, min(a.blok, len(ilkler))))
    harfli = harfli_maddeler(ayar.db_path)
    toplam, df = 0, Counter()
    parcalar = [secilen[i:i + 8] for i in range(0, len(secilen), 8)]
    with ProcessPoolExecutor(max(1, a.isci)) as havuz:
        for n, d in havuz.map(_blok_say, [str(yol)] * len(parcalar), parcalar, [harfli] * len(parcalar)):
            toplam += n
            df.update(d)
    kalan = {k: v for k, v in sorted(df.items()) if v >= 2}  # tek kez gecen, sayimda okuma hatasi olabilir
    a.cikti.write_text(json.dumps({"karar": toplam, "tohum": a.tohum, "harfli": sorted(harfli), "df": kalan}, ensure_ascii=True,
                                  separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"OZET: {toplam} karar, {len(kalan)} madde, {len(harfli)} harfli madde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
