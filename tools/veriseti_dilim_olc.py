#!/usr/bin/env python3
"""S10c: veri setinin bir diliminde iki yerel arama yolunu olcer (TASARIM 17 S10c; S11 depolama karari icin rakam).

    python tools/veriseti_dilim_olc.py --gecici D:/olcum          # varsayilan: yargitay ilk dosyanin ilk 2 satir grubu

(a) pyarrow taramasi: metin sutunu her sorguda bastan taranir (dizin yok, ek disk yok).
(b) SQLite FTS5: metin bir kez dizinlenir (ek disk), sorgu dizinden yanitlanir.
Dilimden tum veri setine (KUNYE_TOPLAM satir) dogrusal kestirim yapilir; kestirimdir, olcum degildir.
Ayrica sunucunun FTS katlamasinin (fts_fold) hizi olculur: tam veri setini dizinlemenin asil maliyeti odur.
Ag kullanmaz. Rapora karar metni yazilmaz; yalniz sayi.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from hukuk_mcp.store import fts_fold

VARSAYILAN_DOSYA = "data/yargitay/train-00000-of-00017.parquet"
VARSAYILAN_SORGULAR = ("tahliye taahhüdü", "kıdem tazminatı", "haksız fiil", "zamanaşımı def'i")


def _sure(f):
    t = time.perf_counter()
    r = f()
    return r, time.perf_counter() - t


def olc(kok: Path, gecici: Path, *, dosya: str = VARSAYILAN_DOSYA, satir_grubu: int = 2,
        sorgular: tuple[str, ...] = VARSAYILAN_SORGULAR, toplam_satir: int | None = None, katlama_ornek_mb: float = 5.0) -> dict:
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(kok / dosya)
    n_rg = min(max(1, satir_grubu), pf.metadata.num_row_groups)
    tablo, t_oku = _sure(lambda: pq.ParquetFile(kok / dosya).read_row_groups(list(range(n_rg)), columns=["document_id", "text"]))
    metin = tablo.column("text")
    n = tablo.num_rows
    metin_mb = sum(len((x or "").encode("utf-8")) for x in metin.to_pylist()) / 1e6
    kat = (toplam_satir or n) / n

    kucuk, t_kucuk = _sure(lambda: pc.utf8_lower(metin))
    tarama = {}
    for i, q in enumerate(sorgular):
        eslesen, t = _sure(lambda: pc.sum(pc.match_substring(kucuk, q.lower())).as_py() or 0)
        tarama[f"s{i + 1}"] = {"eslesen": int(eslesen), "sn": round(t, 3)}
    tarama_ort = sum(v["sn"] for v in tarama.values()) / len(tarama)

    gecici.mkdir(parents=True, exist_ok=True)

    def fts_olc(icerikli: bool) -> dict:
        """icerikli: metin FTS icinde de saklanir (store.py bugunku hali). icerksiz (content=''): yalniz dizin; metin
        parquet'ten satir konumuyla okunur (kunye dizini konumu zaten tutuyor)."""
        with tempfile.TemporaryDirectory(dir=gecici) as d:
            db_yol = Path(d) / "dilim_fts.sqlite3"
            db = sqlite3.connect(db_yol)
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            secenek = "" if icerikli else ", content=''"
            db.execute(f"CREATE VIRTUAL TABLE f USING fts5(body{secenek}, tokenize='unicode61 remove_diacritics 0')")

            def kur():
                db.executemany("INSERT INTO f(rowid, body) VALUES(?, ?)", enumerate(metin.to_pylist(), 1))
                db.commit()
                db.execute("INSERT INTO f(f) VALUES('optimize')")
                db.commit()

            _, t_kur = _sure(kur)
            sonuc = {}
            for i, q in enumerate(sorgular):
                ifade = '"' + q.replace('"', " ").replace("'", " ") + '"'
                r, t = _sure(lambda: db.execute("SELECT COUNT(*) FROM f WHERE f MATCH ?", (ifade,)).fetchone()[0])
                sonuc[f"s{i + 1}"] = {"eslesen": int(r), "ms": round(t * 1000, 1)}
            db.close()
            mb = db_yol.stat().st_size / 1e6
        return {"kurulum_sn": round(t_kur, 1), "disk_mb": round(mb, 3), "sorgular": sonuc,
                "disk_gb_tam_veri_kestirim": round(mb * kat / 1000, 1),
                "kurulum_saat_tam_veri_kestirim": round(t_kur * kat / 3600, 2)}

    fts_icerikli, fts_icerksiz = fts_olc(True), fts_olc(False)

    ornek, kac = [], 0
    for x in metin.to_pylist():
        if kac >= katlama_ornek_mb * 1e6:
            break
        ornek.append(x or "")
        kac += len((x or "").encode("utf-8"))
    _, t_kat = _sure(lambda: [fts_fold(x) for x in ornek])
    kat_mb_sn = (kac / 1e6) / t_kat if t_kat > 0 else None

    return {
        "dilim": {"dosya": dosya, "satir_grubu": n_rg, "satir": n, "metin_mb": round(metin_mb, 1),
                  "parquet_okuma_sn": round(t_oku, 2), "toplam_satir_kestirim_tabani": toplam_satir or n},
        "pyarrow_tarama": {"kucuk_harf_sn": round(t_kucuk, 2), "sorgular": tarama,
                           "sorgu_basina_sn_tam_veri_kestirim": round((tarama_ort + t_kucuk + t_oku) * kat, 1),
                           "ek_disk_gb": 0.0},
        "fts5": fts_icerikli,
        "fts5_icerksiz": fts_icerksiz,
        "fts_fold": {"ornek_mb": round(kac / 1e6, 1), "mb_sn": round(kat_mb_sn, 2) if kat_mb_sn else None,
                     "tam_veri_saat_kestirim": round(metin_mb * kat / kat_mb_sn / 3600, 2) if kat_mb_sn else None},
        "not": "Kestirimler dogrusal; sorgu basina tarama suresi parquet okuma + kucuk harf + eslesme toplamidir.",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kok", type=Path, default=Path.home() / ".hukuk-mcp" / "veriseti")
    ap.add_argument("--gecici", type=Path, required=True, help="gecici FTS dosyasi icin klasor (sonda silinir)")
    ap.add_argument("--dosya", default=VARSAYILAN_DOSYA)
    ap.add_argument("--satir-grubu", type=int, default=2)
    ap.add_argument("--toplam-satir", type=int, default=None, help="kestirim tabani (varsayilan: kunye dizinindeki sayi)")
    ap.add_argument("--cikti", type=Path, default=None)
    a = ap.parse_args(argv)
    toplam = a.toplam_satir
    if toplam is None:
        from hukuk_mcp.config import Settings
        from hukuk_mcp.veriseti import Veriseti
        ayar = Settings.from_env()
        v, _ = Veriseti.ac(a.kok, ayar.veriseti_db, ayar.kopru_path)
        toplam = v.kunye_sayisi if v else None
        if v:
            v.close()
    r = olc(a.kok, a.gecici, dosya=a.dosya, satir_grubu=a.satir_grubu, toplam_satir=toplam)
    metin = json.dumps(r, ensure_ascii=False, indent=2)
    if a.cikti:
        a.cikti.write_text(metin, encoding="utf-8")
    print(metin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
