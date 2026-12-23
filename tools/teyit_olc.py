#!/usr/bin/env python3
"""Alinti sinamasinin olcumu: yereldeki her mevzuattan rastgele madde secer, ayni maddeden dort soru kurar ve sonuclari sayar.

  dogru  : maddeden alinan 12 kelime            -> bulunmali
  bozuk  : ayni kelimeler, ikisi degistirilmis  -> HATALI olmali
  sayi   : alintidaki ilk sayi bir artirilmis   -> HATALI olmali
  baska  : alinti baska maddeye atfedilmis      -> HATALI olmali

Aga cikilmaz; yalniz yerel veritabani okunur. Cikis kodu: yanlis onay ya da kacan dogru alinti varsa 1.

    python tools/teyit_olc.py                 # belge basina 40 madde
    python tools/teyit_olc.py --ornek 10
"""
from __future__ import annotations

import argparse
import random
import re
import sqlite3
import sys
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

from hukuk_mcp import kanit as kn
from hukuk_mcp import mevzuat_madde as mm
from hukuk_mcp import mevzuat_zaman as mz
from hukuk_mcp.config import Settings

KELIME = 12
ONAY = ("TEYIT_EDILDI", "KISMI")


def sina(m: mm.Madde, alinti: str, belge: mz.Belge, mulga: bool, bugun) -> str:
    qr, duz = kn.maddede_sina(m.metin, alinti)
    s = kn.MaddeAlintisi(qr, duz)
    if qr.durum == "yok":
        s.eski = kn.eski_ibareli(duz, alinti, mz.eski_ibareler(m))
    return kn.madde_sonucu(s, yururlukte="hayir" if mulga else m.yururlukte, tarihte=None, bugun=mz.tarihte(m, belge, bugun))[0]


def belge_olc(metin: str, mulga: bool, ornek: int, tohum: int) -> Counter:
    """{(soru, 'dogru' | 'yanlis'): sayi}"""
    r, say = random.Random(tohum), Counter()
    b, belge, bugun = mm.maddelere_bol(metin), mz.belge_oku(metin), datetime.now(kn.TR_SAATI).date()
    ana = [m for m in b.maddeler if m.bolge == "ana" and len(m.metin.split()) > 2 * KELIME + 6 and mm.madde_bul(b, m.etiket)[0] == "bulundu"]
    duz = {id(m): kn._DIPNOT_REF.sub("", m.metin) for m in ana}
    for m in r.sample(ana, min(ornek, len(ana))):
        w = duz[id(m)].split()
        k = r.randint(6, len(w) - KELIME - 2)
        q = w[k:k + KELIME]
        soru = " ".join(q)
        say["dogru", "dogru" if sina(m, soru, belge, mulga, bugun) in ONAY else "yanlis"] += 1
        bozuk = " ".join([*q[:5], "asla", *q[6:8], "hiçbir", *q[8:]])
        say["bozuk", "yanlis" if sina(m, bozuk, belge, mulga, bugun) in ONAY else "dogru"] += 1
        if d := re.search(r"\b([1-9]\d*)\b", soru):
            sayi = soru[:d.start()] + str(int(d[1]) + 1) + soru[d.end():]
            # degismis hali de maddede yaziyorsa (degisiklik notu atlanarak da olsa) soru gecersizdir
            if not kn._find(duz[id(m)], sayi, "full") and not kn._find(kn._isaretsiz(duz[id(m)]), sayi, "full"):
                say["sayi", "yanlis" if sina(m, sayi, belge, mulga, bugun) in ONAY else "dogru"] += 1
        o = r.choice(ana)
        if o is not m and not kn._find(duz[id(o)], soru, "full"):
            say["baska", "yanlis" if sina(o, soru, belge, mulga, bugun) in ONAY else "dogru"] += 1
    return say


def _is(a: tuple[bytes, bool, int, int]) -> Counter:
    return belge_olc(mm.html_metne(zlib.decompress(a[0]))[0], a[1], a[2], a[3])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Mevzuat alinti sinamasini yerel belgelerde olcer.")
    p.add_argument("--ornek", type=int, default=40, help="belge basina madde")
    p.add_argument("--surec", type=int, default=4)
    a = p.parse_args(argv)
    db = Path(Settings.from_env().db_path)
    if not db.exists():
        print("Yerel veritabani yok; once tools/mevzuat_besle.py calistirin.")
        return 2
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    isler = [(z, tur.startswith("MULGA"), a.ornek, i) for i, (tur, z) in enumerate(con.execute(
        "SELECT k.tur, d.raw_z FROM mevzuat_doc d JOIN mevzuat_katalog k USING(mevzuat_id) WHERE d.gozlem_no IN "
        "(SELECT max(gozlem_no) FROM mevzuat_doc GROUP BY mevzuat_id) ORDER BY d.mevzuat_id"))]
    con.close()
    if not isler:
        print("Yerelde mevzuat metni yok; once tools/mevzuat_besle.py calistirin.")
        return 2
    toplam = Counter()
    with ProcessPoolExecutor(max(1, a.surec)) as h:
        for c in h.map(_is, isler):
            toplam += c
    print(f"belge: {len(isler)}")
    for soru in ("dogru", "bozuk", "sayi", "baska"):
        d, y = toplam[soru, "dogru"], toplam[soru, "yanlis"]
        print(f"{soru:6} {d + y:6} soru, dogru davranis {d:6}, yanlis {y}")
    return int(any(v for (_, s), v in toplam.items() if s == "yanlis"))


if __name__ == "__main__":
    sys.exit(main())
