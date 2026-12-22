"""Butun veri setinin icerksiz kelime dizini (kullanici karari 2026-12-22; TASARIM 17.1 kural 4).

- `veriseti_kelime.sqlite3`: FTS5, content='' (metin saklanmaz; satir numarasi kunye tablosununki). Kelimelerin ilk 5 harfi
  (olay.kokler ile ayni kural) ve ayri sutunda daire/yil/alt kume isaretleri. Metin parquet'te kalir.
- Tek seferlik kurulur (`tools/veriseti_kelime_dizini_kur.py`); gecici dosyada kurulup yerine konur. Veri seti surumu ya da
  satir sayisi tutmazsa acilmaz.
- Cok gecen kokler (kararlarin %4'unden fazlasi) sorguya katilmaz: ayirt ediciligi dusuk, tarama suresi uzundur.
- Aday bulur; sonuc teyit degildir. Sorgu ve anlatim loglanmaz.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

from .olay import ONEK, katla

DIZIN_SURUMU = 1
# Olcum 2026-12-22 (36 olay, butun veri seti): %10/24 kok 7,7 sn, %4/16 kok 3,6 sn; dogru daire ilk 5'te ikisinde de 34/36.
SIK_ORAN = 0.04
KOK_TAVANI = 16  # bir listede en cok bu kadar (en ender) kok
BAGLANTI = 3  # olay aramasinin uc listesi paralel sorulur
_KOK = re.compile(r"\b[^\W\d]\w{2,%d}" % (ONEK - 1))
_SEMA = """
CREATE TABLE meta(anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL);
CREATE TABLE kok_df(kok TEXT PRIMARY KEY, df INTEGER NOT NULL) WITHOUT ROWID;
CREATE VIRTUAL TABLE k USING fts5(m, s, content='', tokenize='ascii');
"""


def dizin_yolu(kunye_db: Path) -> Path:
    return Path(kunye_db).with_name("veriseti_kelime.sqlite3")


def metin_kokleri(metin: str) -> str:
    """Metnin kelime kokleri, sirali ve tekrarli (BM25 icin sayilir)."""
    return " ".join(_KOK.findall(katla(metin or "")))


def _isaret(tur: str, deger: Any) -> str:
    return "zq" + tur + re.sub(r"[^a-z0-9]", "", str(deger).lower())


def _grup_kokleri(kok: str, dosya: str, grup: int) -> list[str]:
    import pyarrow.parquet as pq

    with pq.ParquetFile(Path(kok) / dosya) as pf:
        return [metin_kokleri(t) for t in pf.read_row_group(grup, columns=["text"], use_threads=False).column("text").to_pylist()]


def _gruplar(kok: Path, gruplar: list, isci: int) -> Iterator[list[str]]:
    if isci <= 0:
        for g in gruplar:
            yield _grup_kokleri(str(kok), g["dosya"], g["satir_grubu"])
        return
    from collections import deque
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(isci) as havuz:
        bekleyen: deque = deque()
        kalan = iter(gruplar)
        while True:
            while len(bekleyen) < isci + 2 and (g := next(kalan, None)) is not None:  # bellek: sinirli on okuma
                bekleyen.append(havuz.submit(_grup_kokleri, str(kok), g["dosya"], g["satir_grubu"]))
            if not bekleyen:
                return
            yield bekleyen.popleft().result()


def kur(kok: Path, kunye_db: Path, *, isci: int = 10, log=print) -> dict:
    """Dizini gecici dosyada kurar, satir sayisini denetler ve yerine koyar. Veri seti dosyalari yalniz okunur."""
    from .veriseti import Veriseti, VerisetiHatasi

    t0 = time.monotonic()
    v, sebep = Veriseti.ac(kok, kunye_db, Path(kunye_db).with_name("veriseti_kopru.json"))
    if v is None:
        raise VerisetiHatasi(sebep)
    hedef = dizin_yolu(kunye_db)
    gecici = hedef.with_name(hedef.name + ".tmp")
    gecici.unlink(missing_ok=True)
    con = sqlite3.connect(gecici)
    try:
        for p in ("journal_mode=off", "synchronous=off", "cache_size=-1000000"):
            con.execute(f"PRAGMA {p}")
        con.executescript(_SEMA)
        gruplar = v._db.execute("SELECT dosya, satir_grubu, MIN(rowid) ilk, COUNT(*) n FROM kunye GROUP BY dosya, satir_grubu "
                                "ORDER BY ilk").fetchall()
        toplam = 0
        for i, (g, kokler) in enumerate(zip(gruplar, _gruplar(Path(kok), gruplar, isci)), 1):
            satirlar = v._db.execute("SELECT rowid, satir, birim_kodu, karar_yil, alt_kume, karar_tarihi FROM kunye WHERE rowid "
                                     "BETWEEN ? AND ? ORDER BY rowid", (g["ilk"], g["ilk"] + g["n"] - 1)).fetchall()
            if len(satirlar) != len(kokler):
                raise VerisetiHatasi("satir grubu kunye dizinine uymuyor; kunye dizinini yeniden kurun")

            def isaretler(s) -> str:
                aym = s["alt_kume"].startswith("aym")  # AYM bireysel basvuruda karar numarasi yok: yil karar tarihinden
                yil = (s["karar_tarihi"] or "")[:4] if aym else s["karar_yil"]
                return " ".join([_isaret("a", s["alt_kume"])] + ([_isaret("b", s["birim_kodu"])] if s["birim_kodu"] else [])
                                + ([_isaret("y", yil)] if yil else []))

            con.executemany("INSERT INTO k(rowid, m, s) VALUES (?,?,?)",
                            ((s["rowid"], kokler[s["satir"]], isaretler(s)) for s in satirlar))
            toplam += len(satirlar)
            if i % 20 == 0 or i == len(gruplar):
                log(f"{i}/{len(gruplar)} grup, {toplam} karar, {time.monotonic() - t0:.0f} sn")
        if toplam != v.kunye_sayisi:
            raise VerisetiHatasi(f"satir sayisi tutmadi: {toplam} / {v.kunye_sayisi}")
        log("birlestiriliyor")
        con.execute("INSERT INTO k(k) VALUES('optimize')")
        con.execute("CREATE VIRTUAL TABLE temp.sozluk USING fts5vocab('main', 'k', 'col')")
        con.execute("INSERT INTO kok_df SELECT term, doc FROM temp.sozluk WHERE col='m'")
        con.execute("DROP TABLE temp.sozluk")
        con.executemany("INSERT INTO meta VALUES (?,?)", [("surum", str(DIZIN_SURUMU)), ("commit", v.meta["commit"]),
                                                          ("satir_sayisi", str(toplam))])
        con.commit()
    except BaseException:
        con.close()
        gecici.unlink(missing_ok=True)
        raise
    finally:
        v.close()
    con.close()
    os.replace(gecici, hedef)
    return {"satir": toplam, "sure_sn": round(time.monotonic() - t0, 1), "boyut_mb": round(hedef.stat().st_size / 1e6)}


class KelimeDizini:
    def __init__(self, yol: Path, con: sqlite3.Connection, satir: int) -> None:
        self._yol, self._db, self.satir, self._kilit = yol, con, satir, threading.Lock()
        self._baglantilar = [con]

    @classmethod
    def ac(cls, yol: Path, commit: str, satir: int) -> tuple[Optional["KelimeDizini"], str]:
        if not yol.is_file():
            return None, "Kelime dizini yok; olay aramasi daire ister. Kurmak icin: python tools/veriseti_kelime_dizini_kur.py"
        try:
            con = cls._baglan(yol)
            m = dict(con.execute("SELECT anahtar, deger FROM meta").fetchall())
        except sqlite3.Error:
            return None, "Kelime dizini okunamadi; yeniden kurun (tools/veriseti_kelime_dizini_kur.py)."
        if (m.get("surum"), m.get("commit"), m.get("satir_sayisi")) != (str(DIZIN_SURUMU), commit, str(satir)):
            con.close()
            return None, "Kelime dizini baska bir veri seti surumuyle kurulmus; yeniden kurun (tools/veriseti_kelime_dizini_kur.py)."
        return cls(yol, con, satir), ""

    @staticmethod
    def _baglan(yol: Path) -> sqlite3.Connection:
        return sqlite3.connect(f"{yol.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)

    def close(self) -> None:
        for c in self._baglantilar:
            c.close()

    def _sec(self, kokler: Sequence[str]) -> list[str]:
        """Dizinde gecen koklerden ayirt edici olanlar, en ender once."""
        kokler = [k for k in dict.fromkeys(kokler) if _KOK.fullmatch(k)]
        if not kokler:
            return []
        df = self._db.execute(f"SELECT kok, df FROM kok_df WHERE kok IN ({','.join('?' * len(kokler))}) ORDER BY df", kokler).fetchall()
        ender = [k for k, n in df if n <= max(10, SIK_ORAN * self.satir)]
        return (ender or [k for k, _ in df[:3]])[:KOK_TAVANI]

    def ara(self, kok_listeleri: Sequence[Sequence[str]], n: int, *, birim_kodu: Optional[str] = None,
            yil: Optional[int] = None, alt_kumeler: Optional[Sequence[str]] = None,
            en_eski_yil: Optional[int] = None) -> list[list[int]]:
        """Her liste icin BM25 sirasiyla en cok n kunye satir numarasi."""
        suz = []
        if birim_kodu:
            suz.append("s : " + _isaret("b", birim_kodu))
        if alt_kumeler:
            suz.append("s : (" + " OR ".join(_isaret("a", a) for a in alt_kumeler) + ")")
        if yil:
            suz.append("s : " + _isaret("y", int(yil)))
        elif en_eski_yil:
            suz.append("s : (" + " OR ".join(_isaret("y", y) for y in range(int(en_eski_yil), date.today().year + 1)) + ")")

        def sor(con: sqlite3.Connection, sec: list[str]) -> list[int]:
            if not sec:
                return []
            ifade = " AND ".join(suz + ["m : (" + " OR ".join(f'"{k}"' for k in sec) + ")"])
            return [r[0] for r in con.execute(
                "SELECT rowid FROM k WHERE k MATCH ? AND rank MATCH 'bm25(1.0, 0.0)' ORDER BY rank LIMIT ?", (ifade, int(n)))]

        with self._kilit:
            while len(self._baglantilar) < min(BAGLANTI, len(kok_listeleri)):
                self._baglantilar.append(self._baglan(self._yol))
            secilen = [self._sec(liste) for liste in kok_listeleri]
            out: list[list[int]] = []
            with ThreadPoolExecutor(BAGLANTI) as havuz:  # her baglanti ayni anda tek sorgu calistirir
                for i in range(0, len(secilen), BAGLANTI):
                    out += havuz.map(sor, self._baglantilar, secilen[i:i + BAGLANTI])
        return out


def daire_oyu(listeler: Sequence[Sequence[int]], birim: dict[int, Optional[str]], n: int) -> list[str]:
    """Genel aramada olayin yogunlastigi daireler; ust siradaki karar daha cok oy tasir."""
    oy: Counter = Counter()
    for liste in listeler:
        for sira, i in enumerate(liste):
            if birim.get(i):
                oy[birim[i]] += 1.0 / (20 + sira)
    return [b for b, _ in oy.most_common(n)]
