"""Kelime dizininin hizli okunan kopyasi: her ayirt edici kokun gectigi kararlar ve gecme sayilari duz dizilerde.

- FTS5 dizini bir olay aramasinda ayni kok listelerini her daire icin yeniden acar ve sirayla puanlar (saniyeler). Burada ayni
  listeler bir kez okunur, BM25 puani butun veri seti icin bir kez toplanir; daire, yil ve alt kume suzgeci sonuca uygulanir.
- ara(): puan FTS5'in bm25(1.0, 0.0) hesabiyla ayni islem sirasindadir; sonuc ve sira bire bir aynidir (test ve gercek veri).
- dairede_ara(): kok agirligi dairenin kendi kararlarindan. FTS5'te karsiligi yoktur; liste yoksa arama onceki aday secimiyle surer.
- `veriseti_kokler.bin` kelime dizininden kurulur (`tools/kok_listesi_kur.py`); gecici dosyada kurulup yerine konur. Karar metni
  tasimaz. Surum tutmazsa acilmaz; her kokun ozeti okunurken denetlenir, tutmazsa ListeHatasi atilir ve FTS5 ile aranir.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

LISTE_SURUMU = 1
IMZA = b"HUKUKKL1"
PARTI = 3_000_000  # bir iscinin tek seferde topladigi kok-karar cifti
_K1, _B = 1.2, 0.75  # FTS5 bm25 degismezleri
YEREL_TABAN = 0.1  # dairenin kararlarinin yaridan cogunda gecen kok de az da olsa sayilir


class ListeHatasi(RuntimeError):
    """Dosya okunamadi ya da ozet tutmadi. Mesaj sorgu tasimaz."""


def liste_yolu(kunye_db: Path) -> Path:
    return Path(kunye_db).with_name("veriseti_kokler.bin")


def _duzen(satir: int, kok: int, cift: int, kok_bayt: int) -> tuple[dict[str, tuple[int, str, int]], int]:
    """{dizi: (baslangic, tur, uzunluk)} ve toplam boy; baslangiclar govdeye gore, 8'e hizali."""
    out, yer = {}, 0
    for ad, tur, n in (("boy", "<u4", satir + 1), ("birim", "<i2", satir + 1), ("yil", "<i2", satir + 1), ("alt", "<i1", satir + 1),
                       ("df", "<u4", kok), ("ozet", "<u4", kok), ("kokler", "<u1", kok_bayt), ("karar", "<u4", cift), ("sayi", "<u2", cift)):
        out[ad] = (yer, tur, n)
        yer += -(-n * int(tur[2]) // 8) * 8
    return out, yer


def _parti(yol: str, kokler: list[str]) -> tuple[bytes, bytes, list[int], list[int]]:
    """Koklerin (kararlar, sayilar, df, ozet) dizileri; kelime dizininin kendi sozlugunden."""
    import numpy as np

    con = sqlite3.connect(f"{Path(yol).resolve().as_uri()}?mode=ro", uri=True)
    try:
        con.execute("CREATE VIRTUAL TABLE temp.gecis USING fts5vocab('main', 'k', 'instance')")
        kararlar, sayilar, dfler, ozetler = [], [], [], []
        for k in kokler:
            ham = np.fromiter(chain.from_iterable(con.execute("SELECT doc FROM temp.gecis WHERE term=? AND col='m'", (k,))), np.int64)
            karar, sayi = np.unique(ham, return_counts=True)
            if len(karar) and (karar[0] < 1 or karar[-1] >= 1 << 32 or sayi.max() >= 1 << 16):
                raise ListeHatasi("dizin degeri siniri asiyor")
            a, b = karar.astype("<u4").tobytes(), sayi.astype("<u2").tobytes()
            kararlar.append(a)
            sayilar.append(b)
            dfler.append(len(karar))
            ozetler.append(zlib.crc32(b, zlib.crc32(a)))
    finally:
        con.close()
    return b"".join(kararlar), b"".join(sayilar), dfler, ozetler


def _parti_yaz(f: Any, govde: int, duzen: dict, yer: int, parti: tuple) -> None:
    f.seek(govde + duzen["karar"][0] + 4 * yer)
    f.write(parti[0])
    f.seek(govde + duzen["sayi"][0] + 2 * yer)
    f.write(parti[1])


def _partiler(yol: Path, bolukler: list[list[str]], isci: int) -> Iterator[tuple]:
    if isci <= 0:
        for b in bolukler:
            yield _parti(str(yol), b)
        return
    from collections import deque
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(isci) as havuz:
        bekleyen: deque = deque()
        kalan = iter(bolukler)
        while True:
            while len(bekleyen) < isci + 2 and (b := next(kalan, None)) is not None:  # bellek: sinirli on okuma
                bekleyen.append(havuz.submit(_parti, str(yol), b))
            if not bekleyen:
                return
            yield bekleyen.popleft().result()


def _boylar(con: sqlite3.Connection, satir: int) -> Any:
    """FTS5'in karar basina kelime sayisi (butun sutunlar)."""
    import numpy as np

    out = np.zeros(satir + 1, np.uint32)
    for kimlik, sz in con.execute("SELECT id, sz FROM k_docsize"):
        toplam = v = 0
        for b in sz:
            v = (v << 7) | (b & 0x7F)
            if b < 0x80:
                toplam += v
                v = 0
        out[kimlik] = toplam
    return out


def _sayi(x: Any) -> int:
    try:
        return n if 0 < (n := int(x)) < 1 << 15 else 0
    except (TypeError, ValueError):
        return 0


def kur(kok: Path, kunye_db: Path, *, isci: int = 6, log=print) -> dict:
    """Listeyi kelime dizininden gecici dosyada kurar ve yerine koyar. Var olan dosyalar yalniz okunur."""
    import numpy as np

    from .kelime_dizini import DIZIN_SURUMU, SIK_ORAN, _isaret, dizin_yolu, sik_siniri
    from .metin_deposu import degistirilebilir_olmali, yerine_koy
    from .veriseti import Veriseti, VerisetiHatasi

    t0 = time.monotonic()
    hedef = liste_yolu(kunye_db)
    degistirilebilir_olmali(hedef)
    v, sebep = Veriseti.ac(kok, kunye_db, Path(kunye_db).with_name("veriseti_kopru.json"))
    if v is None:
        raise VerisetiHatasi(sebep)
    gecici = hedef.with_name(hedef.name + ".tmp")
    try:
        if v.kelime is None:
            raise VerisetiHatasi(v.kelime_sebep)
        satir, con = v.kunye_sayisi, v.kelime._db
        secilen = con.execute("SELECT kok, df FROM kok_df WHERE df<=? ORDER BY kok", (sik_siniri(satir),)).fetchall()
        cift = sum(n for _, n in secilen)
        metin = "\n".join(k for k, _ in secilen).encode("utf-8")
        duzen, govde_boyu = _duzen(satir, len(secilen), cift, len(metin))
        boy = _boylar(con, satir)
        log(f"karar boylari okundu, {time.monotonic() - t0:.0f} sn")
        birim, yil, alt = np.zeros(satir + 1, "<i2"), np.zeros(satir + 1, "<i2"), np.zeros(satir + 1, "<i1")
        birimler, altlar = {"": 0}, {"": 0}
        for r in v._db.execute("SELECT rowid, birim_kodu, karar_yil, alt_kume, substr(karar_tarihi, 1, 4) t FROM kunye"):
            i = r["rowid"]
            aym = r["alt_kume"].startswith("aym")  # kelime dizinindeki yil isaretiyle ayni kural
            yil[i] = _sayi(r["t"] if aym else r["karar_yil"])
            birim[i] = birimler.setdefault(_isaret("b", r["birim_kodu"]) if r["birim_kodu"] else "", len(birimler))
            alt[i] = altlar.setdefault(_isaret("a", r["alt_kume"]), len(altlar))
        log(f"kunye suzgecleri okundu, {time.monotonic() - t0:.0f} sn")
        bas = json.dumps({"surum": LISTE_SURUMU, "dizin_surumu": DIZIN_SURUMU, "sik_oran": SIK_ORAN, "commit": v.meta["commit"],
                          "satir": satir, "kok": len(secilen), "cift": cift, "kok_bayt": len(metin), "toplam_boy": int(boy.sum()),
                          "birimler": birimler, "altlar": altlar}).encode("ascii")
        bas += b" " * (-(len(bas) + 16) % 8)
        govde = 16 + len(bas)
        bolukler, toplam = [[]], 0
        for k, n in secilen:
            if toplam >= PARTI:
                bolukler.append([])
                toplam = 0
            bolukler[-1].append(k)
            toplam += n
        with gecici.open("wb") as f:
            f.write(IMZA + len(bas).to_bytes(8, "little") + bas)
            f.truncate(govde + govde_boyu)
            dfler, ozetler, yer = [], [], 0
            for i, p in enumerate(_partiler(dizin_yolu(kunye_db), bolukler, isci), 1):
                _parti_yaz(f, govde, duzen, yer, p)
                dfler += p[2]
                ozetler += p[3]
                yer += sum(p[2])
                if i % 10 == 0 or i == len(bolukler):
                    log(f"{i}/{len(bolukler)} parti, {yer} cift, {time.monotonic() - t0:.0f} sn")
            if dfler != [n for _, n in secilen]:
                raise VerisetiHatasi("kok sayilari kelime dizinine uymuyor; kelime dizinini yeniden kurun")
            for ad, x in (("boy", boy.astype("<u4")), ("birim", birim), ("yil", yil), ("alt", alt), ("df", np.array(dfler, "<u4")),
                          ("ozet", np.array(ozetler, "<u4")), ("kokler", np.frombuffer(metin, "<u1"))):
                f.seek(govde + duzen[ad][0])
                f.write(x.tobytes())
    except BaseException:
        gecici.unlink(missing_ok=True)
        raise
    finally:
        v.close()
    yerine_koy(gecici, hedef)
    return {"kok": len(secilen), "cift": cift, "sure_sn": round(time.monotonic() - t0, 1), "boyut_mb": round(hedef.stat().st_size / 1e6)}


class KokListesi:
    def __init__(self, yol: Path, bas: dict, govde: int) -> None:
        import numpy as np

        duzen, _ = _duzen(bas["satir"], bas["kok"], bas["cift"], bas["kok_bayt"])
        self._esle = np.memmap(yol, np.uint8, "r")
        for ad, (yer, tur, n) in duzen.items():
            dizi = self._esle[govde + yer:govde + yer + n * int(tur[2])].view(tur)
            setattr(self, "_" + ad, np.array(dizi) if ad in ("df", "ozet") else dizi)
        self._bas = bas
        kokler = bytes(self._kokler).decode("utf-8").split("\n") if bas["kok"] else []
        self._yer = {k: i for i, k in enumerate(kokler)}
        self._ilk = np.concatenate([[0], np.cumsum(self._df, dtype=np.int64)])
        self._ort = bas["toplam_boy"] / bas["satir"]
        self._birim_sayisi: Any = None  # dairenin karar sayisi; ilk daire aramasinda sayilir
        self._kilit = threading.Lock()

    @classmethod
    def ac(cls, yol: Path, commit: str, satir: int, dizin_surumu: int, sik_oran: float) -> tuple[Optional["KokListesi"], str]:
        yeniden = "; arama kelime dizininin kendisiyle, daha yavas ve daha az isabetli surer. Yeniden kurun: kaynak_durumu(arsiv_kur=true)."
        if not Path(yol).is_file():
            return None, "Kok listesi yok; olay aramasi daha yavas ve daha az isabetli surer. Kurmak icin: kaynak_durumu(arsiv_kur=true)"
        try:
            with Path(yol).open("rb") as f:
                if f.read(8) != IMZA:
                    return None, "Kok listesi taninmadi" + yeniden
                bas = json.loads(f.read(int.from_bytes(f.read(8), "little")))
                govde = f.tell()
            if [bas[k] for k in ("surum", "dizin_surumu", "sik_oran", "commit", "satir")] != [LISTE_SURUMU, dizin_surumu, sik_oran, commit, satir]:
                return None, "Kok listesi baska bir surumle kurulmus" + yeniden
            if Path(yol).stat().st_size != govde + _duzen(satir, bas["kok"], bas["cift"], bas["kok_bayt"])[1]:
                return None, "Kok listesi eksik" + yeniden
            return cls(yol, bas, govde), ""
        except ImportError as e:
            return None, f"Kok listesi icin eksik paket: {e.name}; arama kelime dizininin kendisiyle surer."
        except (OSError, ValueError, KeyError, TypeError):
            return None, "Kok listesi okunamadi" + yeniden

    def close(self) -> None:
        for ad in list(vars(self)):  # esleme, ona bakan dizi kalmayinca kapanir
            if ad != "_kilit":
                setattr(self, ad, None)

    def _oku(self, k: str) -> tuple[Any, Any]:
        """Kokun gectigi kararlar ve her karardaki sayisi; ozet tutmazsa ListeHatasi."""
        import numpy as np

        i = self._yer[k]
        a, b = int(self._ilk[i]), int(self._ilk[i + 1])
        karar, sayi = np.array(self._karar[a:b]), np.array(self._sayi[a:b])
        if zlib.crc32(sayi, zlib.crc32(karar)) != self._ozet[i]:
            raise ListeHatasi("kok ozeti tutmuyor")
        return karar, sayi

    def _puanlar(self, kokler: Sequence[str]) -> tuple[Any, Any]:
        """(kararlar, BM25 puanlari): koklerden en az biri gecen butun kararlar."""
        import numpy as np

        n = self._bas["satir"]
        puan = np.zeros(n + 1, np.float64)
        for k in kokler:
            karar, sayi = self._oku(k)  # KeyError: cok gecen kok listede tutulmaz, cagiran FTS5'e doner
            idf = math.log((n - len(karar) + 0.5) / (len(karar) + 0.5))
            tf = sayi.astype(np.float64)
            puan[karar] += (idf if idf > 0 else 1e-6) * ((tf * (_K1 + 1.0)) / (tf + _K1 * (1 - _B + _B * self._boy[karar] / self._ort)))
        ids = np.flatnonzero(puan)
        return ids, puan[ids]

    def ara(self, listeler: Sequence[Sequence[str]], suzgecler: Sequence[dict], n: int) -> list[list[list[int]]]:
        """[suzgec][liste] -> puan sirasiyla en cok n kunye satir numarasi. suzgec: birim, altlar (isaretler), ilk_yil, son_yil."""
        import numpy as np

        def sor(liste: Sequence[str]) -> list[list[int]]:
            if not liste:
                return [[] for _ in suzgecler]
            ids, puan = self._puanlar(liste)
            out = []
            for s in suzgecler:
                tut = np.ones(len(ids), bool)
                if s.get("birim"):
                    tut &= self._birim[ids] == self._bas["birimler"].get(s["birim"], -1)
                if s.get("altlar"):
                    tut &= np.isin(self._alt[ids], [self._bas["altlar"].get(a, -1) for a in s["altlar"]])
                if s.get("ilk_yil"):
                    y = self._yil[ids]
                    tut &= (y >= s["ilk_yil"]) & (y <= s["son_yil"])
                i, p = (ids, puan) if tut.all() else (ids[tut], puan[tut])
                if len(p) > n > 0:
                    ust = p >= np.partition(p, len(p) - n)[len(p) - n]
                    i, p = i[ust], p[ust]
                out.append(i[np.lexsort((i, -p))][:n].tolist())
            return out

        with self._kilit:
            try:
                with ThreadPoolExecutor(max(1, len(listeler))) as havuz:
                    listeden = list(havuz.map(sor, listeler))
            except (OSError, IndexError, ValueError) as e:
                raise ListeHatasi(f"liste okunamadi ({type(e).__name__})") from None
        return [[l[a] for l in listeden] for a in range(len(suzgecler))]

    def dairede_ara(self, listeler: Sequence[Sequence[str]], suzgecler: Sequence[dict], n: int) -> list[list[list[int]]]:
        """ara() gibi, ama kokun agirligi butun veri setine gore degil o dairenin kararlarina gore: genelde ender olup dairenin
        her kararinda gecen kok (ise iade dairesinde "fesih") olayi ayirt etmez. Listede olmayan kok atlanir."""
        import numpy as np

        birimler = [self._bas["birimler"].get(s["birim"], -1) for s in suzgecler]

        def oku(k: str) -> tuple[str, list[tuple[Any, Any]]]:
            karar, sayi = self._oku(k)
            birim, out = self._birim[karar], []
            for b in birimler:
                tut = birim == b
                ids, tf = karar[tut], sayi[tut].astype(np.float64)
                idf = max(YEREL_TABAN, math.log((self._birim_sayisi[b] - len(ids) + 0.5) / (len(ids) + 0.5))) if len(ids) else 0.0
                out.append((ids, idf * tf * (_K1 + 1.0) / (tf + _K1 * (1 - _B + _B * self._boy[ids] / self._ort))))
            return k, out

        with self._kilit:
            try:
                if self._birim_sayisi is None:
                    self._birim_sayisi = np.bincount(self._birim[1:].astype(np.int64), minlength=len(self._bas["birimler"]))
                kokler = [k for k in dict.fromkeys(k for l in listeler for k in l) if k in self._yer]
                with ThreadPoolExecutor(6) as havuz:
                    puan = dict(havuz.map(oku, kokler))
            except (OSError, IndexError, ValueError) as e:
                raise ListeHatasi(f"liste okunamadi ({type(e).__name__})") from None
            out = []
            for a, s in enumerate(suzgecler):
                satir = []
                for liste in listeler:
                    parca = [puan[k][a] for k in dict.fromkeys(liste) if k in puan]
                    if not sum(len(i) for i, _ in parca):
                        satir.append([])
                        continue
                    ids, yer = np.unique(np.concatenate([i for i, _ in parca]), return_inverse=True)
                    p = np.bincount(yer, np.concatenate([x for _, x in parca]))
                    if s.get("ilk_yil"):
                        y = self._yil[ids]
                        tut = (y >= s["ilk_yil"]) & (y <= s["son_yil"])
                        ids, p = ids[tut], p[tut]
                    satir.append(ids[np.lexsort((ids, -np.round(p, 9)))][:n].tolist())
                out.append(satir)
        return out
