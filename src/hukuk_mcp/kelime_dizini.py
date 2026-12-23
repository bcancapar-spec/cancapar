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
from queue import SimpleQueue
from typing import Any, Iterator, Optional, Sequence

from .kok_listesi import KokListesi, ListeHatasi, liste_yolu
from .olay import ONEK, katla

DIZIN_SURUMU = 1
# Olcum 2026-12-22 (36 olay, butun veri seti): %10/24 kok 7,7 sn, %4/16 kok 3,6 sn; dogru daire ilk 5'te ikisinde de 34/36.
SIK_ORAN = 0.04
KOK_TAVANI = 16  # bir listede en cok bu kadar (en ender) kok
BAGLANTI_TAVANI = 12  # dort dairenin uc listesi ayni anda sorulur
_KOK = re.compile(r"\b[^\W\d]\w{2,%d}" % (ONEK - 1))
_SEMA = """
CREATE TABLE meta(anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL);
CREATE TABLE kok_df(kok TEXT PRIMARY KEY, df INTEGER NOT NULL) WITHOUT ROWID;
CREATE VIRTUAL TABLE k USING fts5(m, s, content='', tokenize='ascii');
"""


def sik_siniri(satir: int) -> float:
    """Bundan cok kararda gecen kok ayirt edici sayilmaz."""
    return max(10, SIK_ORAN * satir)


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
        self.hizli: Optional[KokListesi] = None  # ayni sonucu hizli veren kopya; yoksa FTS5 sorulur
        self.hizli_sebep = ""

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
        d = cls(yol, con, satir)
        d.hizli, d.hizli_sebep = KokListesi.ac(liste_yolu(yol), commit, satir, DIZIN_SURUMU, SIK_ORAN)
        return d, ""

    @staticmethod
    def _baglan(yol: Path) -> sqlite3.Connection:
        return sqlite3.connect(f"{yol.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)

    def close(self) -> None:
        for c in self._baglantilar:
            c.close()
        if self.hizli is not None:
            self.hizli.close()

    def _sec(self, kokler: Sequence[str]) -> list[str]:
        """Dizinde gecen koklerden ayirt edici olanlar, en ender once."""
        kokler = [k for k in dict.fromkeys(kokler) if _KOK.fullmatch(k)]
        if not kokler:
            return []
        df = self._db.execute(f"SELECT kok, df FROM kok_df WHERE kok IN ({','.join('?' * len(kokler))}) ORDER BY df", kokler).fetchall()
        ender = [k for k, n in df if n <= sik_siniri(self.satir)]
        return (ender or [k for k, _ in df[:3]])[:KOK_TAVANI]

    @staticmethod
    def _suzgec(birim_kodu: Optional[str], yil: Optional[int], alt_kumeler: Optional[Sequence[str]],
                en_eski_yil: Optional[int]) -> dict:
        s: dict[str, Any] = {}
        if birim_kodu:
            s["birim"] = _isaret("b", birim_kodu)
        if alt_kumeler:
            s["altlar"] = [_isaret("a", a) for a in alt_kumeler]
        if yil or en_eski_yil:
            s |= {"ilk_yil": int(yil or en_eski_yil), "son_yil": int(yil) if yil else date.today().year}
        return s

    def _sor(self, kok_listeleri: Sequence[Sequence[str]], suzgecler: list[dict], n: int) -> list[list[list[int]]]:
        """[suzgec][liste] -> en iyi n satir. Once kok listesinden; o yoksa, bozuksa ya da kok orada degilse FTS5'ten."""
        with self._kilit:
            secilen = [self._sec(liste) for liste in kok_listeleri]
            if self.hizli is not None:
                try:
                    return self.hizli.ara(secilen, suzgecler, int(n))
                except KeyError:  # yalniz cok gecen koklerden olusan liste
                    pass
                except ListeHatasi as e:
                    self._listeyi_birak(e)
            return self._fts(secilen, suzgecler, int(n))

    def _listeyi_birak(self, e: ListeHatasi) -> None:
        self.hizli.close()
        self.hizli = None
        self.hizli_sebep = (f"Kok listesi bozuk: {e}; arama kelime dizininin kendisiyle, daha az isabetli suruyor. Yeniden kurun "
                            "(tools/kok_listesi_kur.py).")

    def _fts(self, secilen: list[list[str]], suzgecler: list[dict], n: int) -> list[list[list[int]]]:
        """Her suzgec ve her liste icin bir sorgu; hepsi ayni anda, her baglantida ayni anda tek sorgu."""
        def ifade(s: dict, sec: list[str]) -> str:
            suz = ["s : " + s["birim"]] if "birim" in s else []
            if "altlar" in s:
                suz.append("s : (" + " OR ".join(s["altlar"]) + ")")
            if "ilk_yil" in s:
                suz.append("s : (" + " OR ".join(_isaret("y", y) for y in range(s["ilk_yil"], s["son_yil"] + 1)) + ")")
            return " AND ".join(suz + ["m : (" + " OR ".join(f'"{k}"' for k in sec) + ")"])

        isler = [(a, b, ifade(s, sec)) for a, s in enumerate(suzgecler) for b, sec in enumerate(secilen) if sec]
        out: list[list[list[int]]] = [[[] for _ in secilen] for _ in suzgecler]
        if not isler:
            return out
        sayi = min(BAGLANTI_TAVANI, len(isler))
        while len(self._baglantilar) < sayi:
            self._baglantilar.append(self._baglan(self._yol))
        bos: SimpleQueue = SimpleQueue()
        for c in self._baglantilar[:sayi]:
            bos.put(c)

        def sor(is_: tuple[int, int, str]) -> None:
            con = bos.get()
            try:
                out[is_[0]][is_[1]] = [r[0] for r in con.execute(
                    "SELECT rowid FROM k WHERE k MATCH ? AND rank MATCH 'bm25(1.0, 0.0)' ORDER BY rank LIMIT ?", (is_[2], n))]
            finally:
                bos.put(con)

        with ThreadPoolExecutor(sayi) as havuz:
            list(havuz.map(sor, isler))
        return out

    def ara(self, kok_listeleri: Sequence[Sequence[str]], n: int, *, birim_kodu: Optional[str] = None,
            yil: Optional[int] = None, alt_kumeler: Optional[Sequence[str]] = None,
            en_eski_yil: Optional[int] = None) -> list[list[int]]:
        """Her liste icin BM25 sirasiyla en cok n kunye satir numarasi."""
        return self._sor(kok_listeleri, [self._suzgec(birim_kodu, yil, alt_kumeler, en_eski_yil)], n)[0]

    def dairelerde_ara(self, kok_listeleri: Sequence[Sequence[str]], n: int, birimler: Sequence[str], *,
                       yil: Optional[int] = None, en_eski_yil: Optional[int] = None) -> list[list[list[int]]]:
        """[ara(..., birim_kodu=b) for b in birimler] ile ayni sonuc; dairelerin sorgulari ayni anda calisir."""
        return self._sor(kok_listeleri, [self._suzgec(b, yil, None, en_eski_yil) for b in birimler], n) if birimler else []

    def dairelerde_ara_yerel(self, kok_listeleri: Sequence[Sequence[str]], n: int, birimler: Sequence[str], *,
                             yil: Optional[int] = None, en_eski_yil: Optional[int] = None) -> Optional[list[list[list[int]]]]:
        """dairelerde_ara gibi, ama kok agirliklari dairenin kendi kararlarindan. None: kok listesi yok ya da bozuk."""
        with self._kilit:
            if self.hizli is None:
                return None
            try:
                return self.hizli.dairede_ara(kok_listeleri, [self._suzgec(b, yil, None, en_eski_yil) for b in birimler], int(n))
            except ListeHatasi as e:
                self._listeyi_birak(e)
                return None


def liste_birlestir(listeler: Sequence[Sequence[int]], k: int) -> list[int]:
    """Siralarin esit agirlikli birlesimi (RRF); esitlikte kucuk satir numarasi once."""
    puan: Counter = Counter()
    for liste in listeler:
        for sira, i in enumerate(liste):
            puan[i] += 1.0 / (k + sira + 1)
    return sorted(puan, key=lambda i: (-puan[i], i))


def daire_oyu(listeler: Sequence[Sequence[int]], birim: dict[int, Optional[str]], n: int) -> list[str]:
    """Genel aramada olayin yogunlastigi daireler; ust siradaki karar daha cok oy tasir."""
    oy: Counter = Counter()
    for liste in listeler:
        for sira, i in enumerate(liste):
            if birim.get(i):
                oy[birim[i]] += 1.0 / (20 + sira)
    return [b for b, _ in oy.most_common(n)]
