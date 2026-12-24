#!/usr/bin/env python3
"""Programla gelen verileri bu bilgisayardaki depodan yazar: src/hukuk_mcp/mevzuat_listesi.json ve kopru_raporu.json. Ag kullanmaz.

Kullanim: once listeyi yenileyin (tools/mevzuat_katalog_kur.py), sonra: python tools/yerlesik_veri_yaz.py
Yalniz butun sayfalari alinmis turler yazilir. Karsilastirma raporu ancak kopruyu aciyorsa yazilir.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from types import SimpleNamespace

from hukuk_mcp.config import Settings
from hukuk_mcp.veriseti import Veriseti
from hukuk_mcp.yerlesik import KARSILASTIRMA, LISTE

ALANLAR = ("mevzuat_id", "mevzuat_no", "ad", "tur", "mukerrer", "rg_tarihi", "rg_sayisi", "tertip", "guncelleme", "goruldu")


def main() -> int:
    ayar = Settings.from_env()
    db = sqlite3.connect(f"{ayar.db_path.resolve().as_uri()}?mode=ro", uri=True)
    durum = [dict(zip(("tur", "toplam", "guncelleme"), r)) for r in
             db.execute("SELECT tur, toplam, guncelleme FROM mevzuat_katalog_durum WHERE tamam=1 ORDER BY tur")]
    turler = [d["tur"] for d in durum] + ["MULGA_KHK", "MULGA_CBK"]
    kayitlar = db.execute(f"SELECT {', '.join(ALANLAR)} FROM mevzuat_katalog WHERE tur IN ({','.join('?' * len(turler))}) "
                          "ORDER BY tur, CAST(mevzuat_no AS INTEGER), mevzuat_id", turler).fetchall()
    satir = [json.dumps(k, ensure_ascii=False) for k in kayitlar]
    LISTE.write_text('{"kaynak": "https://mevzuat.adalet.gov.tr",\n"durum": ' + json.dumps(durum, ensure_ascii=False)
                     + ',\n"alanlar": ' + json.dumps(ALANLAR) + ',\n"kayitlar": [\n' + ",\n".join(satir) + "\n]}\n",
                     encoding="utf-8", newline="\n")
    print(f"{LISTE.name}: {len(kayitlar)} kayit, {LISTE.stat().st_size // 1024} KB")
    acik = Veriseti.kopru_durumu(SimpleNamespace(kopru_yolu=ayar.kopru_path))
    if not acik["acik"]:
        print(f"{KARSILASTIRMA.name} yazilmadi: {acik['sebep']}")
        return 1
    KARSILASTIRMA.write_text(json.dumps(json.loads(ayar.kopru_path.read_text(encoding="utf-8")), ensure_ascii=False, indent=1) + "\n",
                             encoding="utf-8", newline="\n")
    print(f"{KARSILASTIRMA.name}: yazildi")
    return 0


if __name__ == "__main__":
    sys.exit(main())
