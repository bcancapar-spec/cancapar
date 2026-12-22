#!/usr/bin/env python3
"""Veri seti metinleriyle AYRI bir olcum deposu kurar (TASARIM 11.2 madde 0 ve 15.2, ag yok).

Kullanim:
    python tools/olcum_dizini_kur.py --kimlikler docs/kutuphane-kira-1.json --cikti OLCUM.sqlite3
    python tools/altin_set_olc.py --set docs/altin-set.json --getirici fts5 --depo OLCUM.sqlite3 --cikti sonuc.json

Amac yalniz getirme olcumudur: Bedesten metni gelmeden beslenen kutuphanenin kimlikleriyle FTS5 tabani olculur.
Kurallar (17.1): veri seti salt-okunur; metin teyit degildir; bu depo Bedesten onbellegi (HUKUK_MCP_HOME/hukuk.sqlite3)
OLAMAZ ve var olan bir dosyanin uzerine yazilmaz. Her belgenin source_url'i 'veriseti:<id>' olur ki karismasin.
Veri setinde olmayan kimlik (anlik goruntuden yeni karar) raporlanir, uydurulmaz.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

try:
    from hukuk_mcp.config import Settings
except ImportError:  # dogrudan calistirma: src'yi yola ekle
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from hukuk_mcp.config import Settings

from hukuk_mcp.store import Store
from hukuk_mcp.veriseti import _dosya_yolu


def kur(kok: Path, vdb: Path, kimlikler: list[str], cikti: Path, *, yasak: Path) -> dict:
    import pyarrow.parquet as pq

    if cikti.resolve() == yasak.resolve():
        raise SystemExit("olcum deposu Bedesten onbellegi olamaz (veri seti metni teyit degildir).")
    if cikti.exists():
        raise SystemExit("cikti zaten var; uzerine yazilmaz. Yeni bir yol verin.")
    tekil = list(dict.fromkeys(str(k) for k in kimlikler))
    con = sqlite3.connect(f"file:{vdb}?mode=ro", uri=True)
    yer: dict[tuple[str, int], dict[str, int]] = defaultdict(dict)
    bulunan: set[str] = set()
    for did in tekil:
        r = con.execute("SELECT dosya, satir_grubu, satir FROM kunye WHERE document_id=? LIMIT 1", (did,)).fetchone()
        if r:
            yer[(r[0], r[1])][did] = r[2]
            bulunan.add(did)
    con.close()
    cikti.parent.mkdir(parents=True, exist_ok=True)
    st = Store(cikti)
    yazilan = 0
    try:
        for (dosya, grup), satirlar in sorted(yer.items()):
            tablo = pq.ParquetFile(_dosya_yolu(kok, dosya)).read_row_group(grup, columns=["document_id", "text"])
            ids, metinler = tablo.column("document_id").to_pylist(), tablo.column("text").to_pylist()
            for did, satir in satirlar.items():
                if ids[satir] != did:  # dizin ile dosya uyusmazsa yazma
                    continue
                metin = metinler[satir] or ""
                st.put_doc(did, "text/plain", metin.encode("utf-8"), metin, f"veriseti:{did}")
                yazilan += 1
    finally:
        st.close()
    return {"istenen": len(tekil), "yazilan": yazilan, "veri_setinde_yok": [d for d in tekil if d not in bulunan],
            "fts5": None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kimlikler", type=Path, action="append", required=True, help="kutuphane_besle raporu (kimlikler alani)")
    ap.add_argument("--cikti", type=Path, required=True)
    a = ap.parse_args(argv)
    ayar = Settings.from_env()
    if not ayar.veriseti_dir:
        print("HUKUK_VERISETI_DIR tanimli degil.", file=sys.stderr)
        return 2
    kimlikler: list[str] = []
    for yol in a.kimlikler:
        kimlikler += json.loads(yol.read_text(encoding="utf-8"))["kimlikler"]
    r = kur(ayar.veriseti_dir, ayar.home / "veriseti.sqlite3", kimlikler, a.cikti, yasak=ayar.db_path)
    st = Store(a.cikti)
    r["fts5"] = st.fts
    st.close()
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
