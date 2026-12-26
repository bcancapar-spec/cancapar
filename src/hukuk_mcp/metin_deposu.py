"""Karar metinlerinin ikinci, hizli okunan kopyasi (tam sistem tasarimi 2026-12-23, bolum 2 madde 1).

- Asil dosyalarda metin ~40 bin kararlik satir gruplarinda durur; tek karar icin butun grup acilir (olcum: 249-339 ms).
  `veriseti_metin.sqlite3` ayni metni 256 kararlik, ayri ayri sikistirilmis bloklarda tutar.
- Tek seferlik kurulur (`tools/metin_deposu_kur.py`); gecici dosyada kurulur, rastgele kararlar asil dosyayla karsilastirilir,
  sonra yerine konur. Veri seti surumu ya da satir sayisi tutmazsa acilmaz.
- Her blok okunurken ozetiyle denetlenir. Eksik ya da bozuk blokta DepoHatasi atilir; cagiran asil dosyalardan okur.
  Yanlis metin donmez.
"""
from __future__ import annotations

import os
import random
import sqlite3
import struct
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator, Optional, Sequence

DEPO_SURUMU = 1
BLOK = 256  # bir bloktaki karar sayisi
SIKISTIRMA = 3  # zstd duzeyi
BAGLANTI = 6
DENETIM = 64  # kurulum sonunda asil dosyayla karsilastirilan karar
_SEMA = """
CREATE TABLE meta(anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL);
CREATE TABLE blok(ilk INTEGER PRIMARY KEY, n INTEGER NOT NULL, boy INTEGER NOT NULL, ozet INTEGER NOT NULL, veri BLOB NOT NULL);
"""


class DepoHatasi(RuntimeError):
    """Depo okunamadi ya da blok ozeti tutmadi. Mesaj karar metni tasimaz."""


def depo_yolu(kunye_db: Path) -> Path:
    return Path(kunye_db).with_name("veriseti_metin.sqlite3")


def _codec():
    import pyarrow as pa  # istege bagli bagimlilik; asil dosyalar da onunla okunur

    return pa.Codec("zstd", compression_level=SIKISTIRMA)


def _paketle(metinler: Sequence[str]) -> tuple[int, int, bytes]:
    """(acik boy, ozet, sikistirilmis veri). Acik veri: her metnin bayt boyu (uint32), sonra metinler."""
    b = [(m or "").encode("utf-8", "surrogatepass") for m in metinler]
    ham = struct.pack(f"<{len(b)}I", *map(len, b)) + b"".join(b)
    return len(ham), zlib.crc32(ham), _codec().compress(ham, asbytes=True)


def _ac(n: int, boy: int, ozet: int, veri: bytes, istenen: Sequence[int]) -> list[str]:
    """Bloktaki istenen siralarin metni; ozet tutmazsa DepoHatasi."""
    try:
        ham = _codec().decompress(veri, decompressed_size=boy, asbytes=True)
    except Exception as e:  # pyarrow bozuk veride ArrowInvalid/OSError atar
        raise DepoHatasi(f"blok acilamadi ({type(e).__name__})") from None
    if len(ham) != boy or zlib.crc32(ham) != ozet or boy < 4 * n:
        raise DepoHatasi("blok ozeti tutmuyor")
    boylar = struct.unpack_from(f"<{n}I", ham)
    if 4 * n + sum(boylar) != boy:
        raise DepoHatasi("blok boyu tutmuyor")
    bas = [4 * n]
    for b in boylar:
        bas.append(bas[-1] + b)
    return [ham[bas[i]:bas[i + 1]].decode("utf-8", "surrogatepass") for i in istenen]


def _grup_bloklari(kok: str, dosya: str, grup: int) -> list[tuple[int, int, int, int, bytes]]:
    """Bir satir grubunun bloklari: (gruptaki ilk satir, karar sayisi, acik boy, ozet, veri)."""
    import pyarrow.parquet as pq

    with pq.ParquetFile(Path(kok) / dosya) as pf:
        metinler = pf.read_row_group(grup, columns=["text"], use_threads=False).column("text")
    out = []
    for i in range(0, len(metinler), BLOK):
        parca = metinler.slice(i, BLOK).to_pylist()
        out.append((i, len(parca), *_paketle(parca)))
    return out


def _gruplar(kok: Path, gruplar: list, isci: int) -> Iterator[list]:
    if isci <= 0:
        for g in gruplar:
            yield _grup_bloklari(str(kok), g["dosya"], g["satir_grubu"])
        return
    from collections import deque
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(isci) as havuz:
        bekleyen: deque = deque()
        kalan = iter(gruplar)
        while True:
            while len(bekleyen) < isci + 1 and (g := next(kalan, None)) is not None:  # bellek: sinirli on okuma
                bekleyen.append(havuz.submit(_grup_bloklari, str(kok), g["dosya"], g["satir_grubu"]))
            if not bekleyen:
                return
            yield bekleyen.popleft().result()


KULLANIMDA = "dosya kullanimda; sohbet uygulamasini kapatip yeniden deneyin"


def degistirilebilir_olmali(hedef: Path) -> None:
    """Uzun kurulumdan once: Windows'ta calisan sunucunun acik tuttugu dosya degistirilemez. Kendi adina yeniden adlandirma
    dosyaya dokunmaz, ama acik tutulan dosyada yerine koymayla ayni hatayi verir. Kurulum dosyayi kendisi acmadan cagrilir."""
    from .veriseti import VerisetiHatasi

    if hedef.exists():
        try:
            os.rename(hedef, hedef)
        except PermissionError:
            raise VerisetiHatasi(KULLANIMDA) from None


def yerine_koy(gecici: Path, hedef: Path) -> None:
    """Biten kurulumu yerine koyar; kurulum surerken acilan dosyada gecici dosya silinir, var olan degismez."""
    from .veriseti import VerisetiHatasi

    try:
        os.replace(gecici, hedef)
    except PermissionError:
        gecici.unlink(missing_ok=True)
        raise VerisetiHatasi(KULLANIMDA) from None


def kur(kok: Path, kunye_db: Path, *, isci: int = 4, log=print) -> dict:
    """Depoyu gecici dosyada kurar, satir sayisini ve rastgele kararlari denetler, yerine koyar. Asil dosyalar yalniz okunur."""
    from .veriseti import Veriseti, VerisetiHatasi

    t0 = time.monotonic()
    hedef = depo_yolu(kunye_db)
    degistirilebilir_olmali(hedef)
    v, sebep = Veriseti.ac(kok, kunye_db, Path(kunye_db).with_name("veriseti_kopru.json"))
    if v is None:
        raise VerisetiHatasi(sebep)
    gecici = hedef.with_name(hedef.name + ".tmp")
    gecici.unlink(missing_ok=True)
    con = sqlite3.connect(gecici)
    try:
        for p in ("page_size=65536", "journal_mode=off", "synchronous=off"):
            con.execute(f"PRAGMA {p}")
        con.executescript(_SEMA)
        gruplar = v._db.execute("SELECT dosya, satir_grubu, MIN(rowid) ilk, COUNT(*) n, MIN(satir) satir FROM kunye "
                                "GROUP BY dosya, satir_grubu ORDER BY ilk").fetchall()
        toplam = 0
        for i, (g, bloklar) in enumerate(zip(gruplar, _gruplar(Path(kok), gruplar, isci)), 1):
            if sum(b[1] for b in bloklar) != g["n"] or g["satir"] != 0:
                raise VerisetiHatasi("satir grubu kunye dizinine uymuyor; kunye dizinini yeniden kurun")
            con.executemany("INSERT INTO blok VALUES (?,?,?,?,?)", ((g["ilk"] + b[0], *b[1:]) for b in bloklar))
            toplam += g["n"]
            if i % 20 == 0 or i == len(gruplar):
                log(f"{i}/{len(gruplar)} grup, {toplam} karar, {time.monotonic() - t0:.0f} sn")
        if toplam != v.kunye_sayisi:
            raise VerisetiHatasi(f"satir sayisi tutmadi: {toplam} / {v.kunye_sayisi}")
        con.executemany("INSERT INTO meta VALUES (?,?)", [("surum", str(DEPO_SURUMU)), ("commit", v.meta["commit"]),
                                                          ("satir_sayisi", str(toplam))])
        con.commit()
        con.close()
        _denetle(v, Path(kok), gecici, toplam)
    except BaseException:
        con.close()
        gecici.unlink(missing_ok=True)
        raise
    finally:
        v.close()
    yerine_koy(gecici, hedef)
    return {"satir": toplam, "sure_sn": round(time.monotonic() - t0, 1), "boyut_mb": round(hedef.stat().st_size / 1e6)}


def _denetle(v, kok: Path, yol: Path, toplam: int) -> None:
    """Rastgele kararlarin depodaki metni asil dosyadakiyle bire bir ayni olmali."""
    from .veriseti import VerisetiHatasi

    ids = sorted(random.sample(range(1, toplam + 1), min(DENETIM, toplam)))
    satirlar = v._db.execute(f"SELECT rowid, * FROM kunye WHERE rowid IN ({','.join('?' * len(ids))})", ids).fetchall()
    asil = {s["rowid"]: m for s, m in v._dilim_metinleri(kok, satirlar)}
    depo = MetinDeposu(yol)
    try:
        ayni = len(asil) == len(ids) and depo.oku(ids) == asil
    except DepoHatasi:
        ayni = False
    finally:
        depo.close()
    if not ayni:
        raise VerisetiHatasi("depodaki metin asil dosyayla tutmadi; depo yerine konmadi")


class MetinDeposu:
    def __init__(self, yol: Path) -> None:
        self._yol, self._kilit = Path(yol), threading.Lock()
        self._baglantilar: list[sqlite3.Connection] = []

    @classmethod
    def ac(cls, yol: Path, commit: str, satir: int) -> tuple[Optional["MetinDeposu"], str]:
        if not Path(yol).is_file():
            return None, "Metin deposu yok; metinler asil dosyalardan daha yavas okunur. Kurmak icin: kaynak_durumu(arsiv_kur=true)"
        d = cls(yol)
        try:
            m = dict(d._baglan().execute("SELECT anahtar, deger FROM meta").fetchall())
        except sqlite3.Error:
            d.close()
            return None, "Metin deposu acilamadi; metinler asil dosyalardan okunur. Yeniden kurun: kaynak_durumu(arsiv_kur=true)."
        if (m.get("surum"), m.get("commit"), m.get("satir_sayisi")) != (str(DEPO_SURUMU), commit, str(satir)):
            d.close()
            return None, ("Metin deposu baska bir veri seti surumuyle kurulmus; metinler asil dosyalardan okunur, yeniden kurun "
                          "(kaynak_durumu(arsiv_kur=true)).")
        return d, ""

    def _baglan(self) -> sqlite3.Connection:
        self._baglantilar.append(sqlite3.connect(f"{self._yol.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False))
        return self._baglantilar[-1]

    def close(self) -> None:
        with self._kilit:  # suren okuma bitsin
            for c in self._baglantilar:
                c.close()
            self._baglantilar.clear()

    def bloklar(self) -> list[tuple[int, int]]:
        """[(ilk satir numarasi, karar sayisi)]; butun arsivi sirayla okuyan kurulumlar icin."""
        with self._kilit:
            con = self._baglantilar[0] if self._baglantilar else self._baglan()
            return [(int(i), int(n)) for i, n in con.execute("SELECT ilk, n FROM blok ORDER BY ilk")]

    def blok_oku(self, ilk: int) -> dict[int, str]:
        """Tek blogun butun metinleri; blok bir kez acilir (`oku` ayni blogu baglantilar arasinda boler)."""
        with self._kilit:
            con = self._baglantilar[0] if self._baglantilar else self._baglan()
            try:
                b = con.execute("SELECT n, boy, ozet, veri FROM blok WHERE ilk=?", (int(ilk),)).fetchone()
            except sqlite3.Error as e:
                raise DepoHatasi(f"depo okunamadi ({type(e).__name__})") from None
        if b is None:
            raise DepoHatasi("blok depoda yok")
        return dict(zip(range(ilk, ilk + b[0]), _ac(*b, range(b[0]))))

    def oku(self, satirlar: Sequence[int]) -> dict[int, str]:
        """{kunye satir numarasi: karar metni}. Istenen her satir doner; donemiyorsa DepoHatasi."""
        ids = sorted(set(satirlar))
        if not ids:
            return {}

        def sor(con: sqlite3.Connection, dilim: list[int]) -> dict[int, str]:
            out: dict[int, str] = {}
            i = 0
            while i < len(dilim):
                b = con.execute("SELECT ilk, n, boy, ozet, veri FROM blok WHERE ilk<=? ORDER BY ilk DESC LIMIT 1", (dilim[i],)).fetchone()
                j = i
                while b and j < len(dilim) and dilim[j] < b[0] + b[1]:
                    j += 1
                if j == i:
                    raise DepoHatasi("satir depoda yok")
                out.update(zip(dilim[i:j], _ac(*b[1:], [x - b[0] for x in dilim[i:j]])))
                i = j
            return out

        n = min(BAGLANTI, len(ids))
        adim = -(-len(ids) // n)
        dilimler = [ids[i:i + adim] for i in range(0, len(ids), adim)]
        with self._kilit:
            try:
                while len(self._baglantilar) < len(dilimler):
                    self._baglan()
                with ThreadPoolExecutor(len(dilimler)) as havuz:  # her baglanti ayni anda tek is yapar
                    parcalar = list(havuz.map(sor, self._baglantilar, dilimler))
            except sqlite3.Error as e:
                raise DepoHatasi(f"depo okunamadi ({type(e).__name__})") from None
        return {k: m for p in parcalar for k, m in p.items()}
