"""Olaydan uygulanacak maddeye giden yolun olcumu (yerel dosyalar; ag ve model yok).

Her olay icin urunun kendi parcalari calisir: adaylar kelime dizininden, oylar madde_atif.sirala'dan, siralama madde_dizini.sec'ten.
Aranan kararin kendisi oy vermez; yoksa cevabi soylemis olurdu. Cevap anahtari: docs/olay-madde-anahtari.json.
    python tools/olay_madde_olc.py [olay-seti.json olay-seti-2.json olay-seti-3.json]
"""
from __future__ import annotations

import json
import sys
import time
from functools import lru_cache
from pathlib import Path

from hukuk_mcp import madde_atif
from hukuk_mcp import madde_dizini as md
from hukuk_mcp.config import Settings
from hukuk_mcp.store import Store
from hukuk_mcp.veriseti import Veriseti

DOCS = Path(__file__).resolve().parents[1] / "docs"


def olaylar(ad: str) -> dict[str, dict]:
    d = json.loads((DOCS / ad).read_text(encoding="utf-8"))
    return {o["ad"]: o for v in d.values() if isinstance(v, list) for o in v if isinstance(o, dict) and "olay" in o}


def main(argv: list[str]) -> int:
    ayar = Settings.from_env()
    v, sebep = Veriseti.ac(ayar.veriseti_dir, ayar.veriseti_db, ayar.kopru_path)
    if v is None or v.kelime is None:
        print("veri seti ya da kelime dizini yok:", sebep)
        return 2
    store = Store(ayar.db_path)
    d = md.MaddeDizini(ayar.madde_dizini_path)
    if eksik := d.esitle(store):
        print("madde dizini eksik:", eksik)
        return 2
    disarida = lru_cache(None)(lambda no: d.kalkan(store, no) is not None)
    anahtar = json.loads((DOCS / "olay-madde-anahtari.json").read_text(encoding="utf-8"))["olaylar"]
    for ad in argv or sorted({x["set"] for x in anahtar}):
        hepsi, sira, t0 = olaylar(ad), [], time.perf_counter()
        for x in (x for x in anahtar if x["set"] == ad):
            o = hepsi[x["ad"]]
            terimler = ", ".join(o["terimler"])
            aday, _ = v._dizinden_aday(ayar.veriseti_dir, o["olay"], terimler, None, None, None, None)
            oylar = madde_atif.sirala([(str(s["rowid"]), m) for s, m in aday if str(s["document_id"]) != str(o["hedef"])],
                                      madde_atif.paketli_siklik(), 200)
            secilen, _ = md.sec(d, [y["madde"] for y in oylar], o["olay"], terimler, disarida)
            r = next((i + 1 for i, k in enumerate(secilen) if k in x["esas"]), None)
            sira.append(r)
            if r is None or r > 5:
                print(f"  {x['ad']}: {r or '-'}  beklenen {', '.join(x['esas'][:3])}; onerilen {', '.join(secilen[:4])}")
        n = {k: sum(1 for r in sira if r and r <= k) for k in (1, 3, 5, 8)}
        print(f"{ad}: {len(sira)} olay; dogru madde ilk 1'de {n[1]}, ilk 3'te {n[3]}, ilk 5'te {n[5]}, ilk 8'de {n[8]} "
              f"({(time.perf_counter() - t0) / max(1, len(sira)):.1f} sn/olay)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
