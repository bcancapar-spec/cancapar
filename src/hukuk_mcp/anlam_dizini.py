"""Anlam dizini: arsivdeki her kararin anlam vektoru; olay anlatimina en yakin kararlar kelime ortusmesi aranmadan bulunur.

- Kelime dizini yalniz ayni kelimeyi tasiyan karari aday yapar. Avukatin dili karardakinden ayrisinca dogru karar siralamaya
  hic girmez; siralama modeli ne kadar iyi olursa olsun onu bulamaz. Bu dizin adaylara ikinci bir kol ekler.
- Kararin vektoru olay bolumu ile ilk gerekce parcasinin ortalamasidir. Olcum (2026-12-26, butun arsivin
  diziniyle; avukatin dilekcelerinde dayandigi karari arayan 294 soru ve 133 olay): aranan karar kelimelerle 86, bu dizinin de
  katildigi birlesik sirayla 134 kez aday oldu.
- `veriseti_anlam.bin`: kunye satiri basina boyut/8 bayt (384 boyutta 48 bayt), satir numarasiyla dogrudan adreslenir. Vektor
  arsivin ortalamasindan cikarilip isaretine indirgenir. Bos satir (butun bitler 0) = vektor yok.
- `veriseti_anlam_ince.bin`: ayni vektorun boyut basina 4 bitlik hali (384 boyutta 192 bayt); yalniz son elemede okunur.
- `veriseti_anlam.json`: model kimligi, veri seti surumu, ortalama, olcek ve biten bloklar. Kurulum en yeni kararlardan baslar, yarida
  kesilirse kaldigi yerden surer; yarim dizin de kullanilir ve kapsami durumda soylenir.
- Arama: butun satirlarda bit farki, sonra en yakin SON_ELEME satirda sorgunun kendisiyle 4 bitlik vektorun carpimi.
- Dizin aday bulur, karar vermez: sonuc yine metni okunarak siralanir ve teyit sayilmaz.
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

DIZIN_SURUMU = 2
EN_AZ_UZUNLUK = 1200  # harf; altindaki belge cogunlukla gerekcesiz onama ya da usul karari
ORNEK_BLOK = 24  # ortalamanin hesaplandigi, arsive yayilmis blok sayisi
SON_ELEME = 4000
ISCI = 4
ORNEK_SATIR = 64  # dizinin baska bilgisayarda da ayni satirlari gosterdigi bu kadar satirla sinanir
KAYIT_SN = 20.0  # biten bloklar bu araliklarla kaydedilir; kesintide en cok bu kadar is yinelenir
_BIT = str.maketrans({format(i, "x"): format(i, "04b") for i in range(16)})  # onaltilik -> bit; kapsam sayimi


def dizin_yolu(kunye_db: Path) -> Path:
    return Path(kunye_db).with_name("veriseti_anlam.bin")


def ince_yolu(kunye_db: Path) -> Path:
    return Path(kunye_db).with_name("veriseti_anlam_ince.bin")


def kunye_yolu(kunye_db: Path) -> Path:
    return Path(kunye_db).with_name("veriseti_anlam.json")


def temsil(metin: str) -> list[str]:
    """Kararin vektorune giren bolumler: olayin anlatildigi parca ve ilk gerekce (yoksa govde) parcasi."""
    from .olay import parcalar

    return [p[1] for p in parcalar(metin)[:2]]


def _vektorler(kodlayici: Any, kararlar: Sequence[list[str]]) -> Any:
    """Karar basina bir vektor: bolumlerinin birim boya getirilmis ortalamasi."""
    import numpy as np

    V = np.asarray(kodlayici.kodla([t for k in kararlar for t in k], "belge"), np.float32)
    out = np.add.reduceat(V, np.cumsum([0] + [len(k) for k in kararlar[:-1]]), axis=0)
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def _ince(V: Any, orta: Any, olcek: Any) -> Any:
    """Boyut basina 4 bit: ortalamadan uzaklik, olcegin 16 esit araligindan hangisinde."""
    import numpy as np

    d = np.clip(np.floor((V - orta) / olcek * 7.5) + 8, 0, 15).astype(np.uint8)
    return d[:, ::2] << 4 | d[:, 1::2]


def _olcek(V: Any, orta: Any) -> Any:
    import numpy as np

    return np.maximum(3 * (V - orta).std(0), 1e-6) if len(V) > 1 else np.ones(len(orta), np.float32)


def _ikili(V: Any, orta: Any) -> Any:
    """Isaret bitleri; vektoru olan satir hicbir zaman bastan sona 0 olmaz (0 = vektor yok)."""
    import numpy as np

    b = np.packbits(V - orta > 0, axis=1)
    b[~b.any(axis=1), 0] = 1
    return b


class AnlamDizini:
    def __init__(self, bitler: Any, ince: Any, orta: Any, olcek: Any, bilgi: dict) -> None:
        self._b, self._i, self._orta, self._olcek, self.bilgi = bitler, ince, orta, olcek, bilgi

    @classmethod
    def bellekten(cls, V: Any, orta: Any, var: Optional[Sequence[bool]] = None) -> "AnlamDizini":
        import numpy as np

        V, orta = np.asarray(V, np.float32), np.asarray(orta, np.float32)
        b, olcek = _ikili(V, orta), _olcek(V, orta)
        if var is not None:
            b[~np.asarray(var)] = 0
        return cls(b.view(np.uint64), _ince(V, orta, olcek), orta, olcek, {})

    @classmethod
    def ac(cls, yol: Path, commit: str, satir: int, model: Optional[str] = None) -> tuple[Optional["AnlamDizini"], str]:
        """(dizin, "") ya da (None, kisa sebep). Baska arsivle ya da (verildiyse) baska modelle kurulan dizin acilmaz: yanlis
        karari one cikarir. model=None ise cagiran, aramadan once `model` alanini kendi modeliyle karsilastirir."""
        import numpy as np

        k, ince = Path(yol).with_suffix(".json"), Path(yol).with_name(Path(yol).stem + "_ince.bin")
        if not Path(yol).is_file() or not k.is_file():
            return None, "Anlam dizini yok; adaylar yalniz kelime dizininden bulunur."
        try:
            m = json.loads(k.read_text(encoding="utf-8"))
            tutar = (m["surum"], m["commit"], m["satir"], m["model"]) == (DIZIN_SURUMU, commit, satir, model or m["model"])
            if not tutar or Path(yol).stat().st_size != satir * m["boyut"] // 8:
                return None, "Anlam dizini baska bir model ya da arsiv surumuyle kurulmus; yeniden kurun."
            if not ince.is_file() or ince.stat().st_size != satir * m["boyut"] // 2:
                return None, "Anlam dizininin ikinci dosyasi eksik; yeniden kurun."
            b = np.memmap(yol, np.uint64, "r", shape=(satir, m["boyut"] // 64))
            i = np.memmap(ince, np.uint8, "r", shape=(satir, m["boyut"] // 2))
            return cls(b, i, np.asarray(m["orta"], np.float32), np.asarray(m["olcek"], np.float32), m), ""
        except (OSError, ValueError, KeyError, TypeError):
            return None, "Anlam dizini okunamadi; yeniden kurun."

    def satirlar_tutuyor(self, oku: Callable[[str, list], Any]) -> bool:
        """Dizindeki ornek satir numaralari bu kunyede de ayni kararlari gosteriyor mu."""
        ornek = {int(r): str(b) for r, b in self.bilgi.get("ornek") or []}
        if not ornek:
            return True
        bulunan = oku(f"SELECT rowid, document_id FROM kunye WHERE rowid IN ({','.join('?' * len(ornek))})", list(ornek))
        return {int(r[0]): str(r[1]) for r in bulunan} == ornek

    @property
    def model(self) -> str:
        return str(self.bilgi.get("model") or "")

    @property
    def kapsam(self) -> float:
        """Islenen bloklarin payi; kurulum surerken 1'in altindadir."""
        toplam = int(self.bilgi.get("blok") or 0)
        return round(bytes.fromhex(self.bilgi["biten"]).hex().translate(_BIT).count("1") / toplam, 3) if toplam else 0.0

    def close(self) -> None:
        self._b = self._i = None  # bellek eslemesi birakilir; Windows'ta acik esleme dosyanin degistirilmesini engeller

    def ara(self, vektor: Any, k: int, araliklar: Optional[Sequence[tuple[int, int]]] = None,
            satirlar: Optional[Sequence[int]] = None) -> list[int]:
        """Anlatima en yakin en cok k kararin kunye satir numarasi, yakindan uzaga. araliklar: [(ilk, son)]; satirlar: yalniz
        bu satir numaralari (daire suzgeci)."""
        import numpy as np

        if k <= 0 or self._b is None:
            return []
        q = np.asarray(vektor, np.float32)
        qb = np.packbits(q - self._orta > 0).view(np.uint64)
        n = len(self._b)
        secili = None if satirlar is None else np.unique(np.asarray(satirlar, np.int64)) - 1
        if secili is not None:
            araliklar, n = None, len(secili)
            if not n:
                return []
        dilimler = [(a, min(a + 500_000, son)) for ilk, son in (araliklar or [(1, n)])
                    for a in range(max(ilk, 1) - 1, min(son, n), 500_000)]

        def tara(d: tuple[int, int]) -> tuple[Any, Any]:
            b = np.asarray(self._b[d[0]:d[1]] if secili is None else self._b[secili[d[0]:d[1]]])
            fark = np.bitwise_count(b ^ qb).sum(1, dtype=np.uint16)
            fark[~b.any(axis=1)] = 65535
            al = min(SON_ELEME, len(fark))
            ix = np.argpartition(fark, al - 1)[:al]
            ix = ix[fark[ix] != 65535]
            return ix + d[0] if secili is None else secili[ix + d[0]], fark[ix]

        with ThreadPoolExecutor(ISCI) as h:
            parca = list(h.map(tara, dilimler))
        if not parca or not sum(len(p[0]) for p in parca):
            return []
        satir, fark = np.concatenate([p[0] for p in parca]), np.concatenate([p[1] for p in parca])
        satir = np.sort(satir[np.argsort(fark, kind="stable")[:SON_ELEME]])
        return [int(i) + 1 for i in satir[np.argsort(-self._puan(q, satir), kind="stable")[:k]]]

    def _puan(self, q: Any, satir: Any) -> Any:
        """Sorgunun 4 bitlik vektorlerle carpimi. Sorgudan ortalama cikarilmaz: cikarilinca ortalamaya yakin kararlar haksiz yere
        one geciyordu."""
        import numpy as np

        i, agirlik = np.asarray(self._i[satir]), q * self._olcek
        return (i >> 4).astype(np.float32) @ agirlik[::2] + (i & 15).astype(np.float32) @ agirlik[1::2]

    def yakinlik(self, vektor: Any, satirlar: Sequence[int]) -> Any:
        """Verilen satirlarin anlatima yakinligi (yalniz kendi aralarinda karsilastirilir); vektoru olmayan satir -sonsuz."""
        import numpy as np

        satir = np.asarray(satirlar, np.int64) - 1
        puan = self._puan(np.asarray(vektor, np.float32), satir)
        puan[~np.asarray(self._b[satir]).any(axis=1)] = -np.inf
        return puan

    def birlesik_sira(self, vektor: Any, kelime: Sequence[Sequence[int]], anlamdan: Sequence[int], rrf_k: int, n: int) -> list[int]:
        """Kelime siralari ile anlam sirasinin esit sozlu birlesimi (RRF), en iyi n satir numarasi. Anlam sirasi havuzun butunu
        icindedir: kelimeyle bulunan karar da anlamca yakinsa yukselir."""
        import numpy as np

        havuz = np.unique(np.concatenate([np.asarray(l, np.int64) for l in (*kelime, anlamdan)]))
        puan = np.zeros(len(havuz))
        for l in kelime:
            puan[np.searchsorted(havuz, np.asarray(l, np.int64))] += 1.0 / (rrf_k + 1 + np.arange(len(l)))
        if len(havuz):
            puan[np.argsort(-self.yakinlik(vektor, havuz), kind="stable")] += 1.0 / (rrf_k + 1 + np.arange(len(havuz)))
        return [int(i) for i in havuz[np.argsort(-puan, kind="stable")[:n]]]


def kur(kok: Path, kunye_db: Path, kodlayici: Any, *, en_cok_blok: Optional[int] = None, sure_sn: Optional[float] = None,
        log: Callable[[str], Any] = print) -> dict:
    """Dizini kurar ya da kaldigi yerden surdurur. Metin deposu gerekir; asil dosyalar okunmaz, ag kullanilmaz."""
    import numpy as np

    from .metin_deposu import degistirilebilir_olmali
    from .veriseti import Veriseti, VerisetiHatasi

    t0 = time.monotonic()
    v, sebep = Veriseti.ac(kok, kunye_db, Path(kunye_db).with_name("veriseti_kopru.json"))
    if v is None:
        raise VerisetiHatasi(sebep)
    try:
        if v.depo is None:
            raise VerisetiHatasi(v.depo_sebep)
        if v.anlam is not None:  # kurulumun kendi acilisi dosyayi tutmasin
            v.anlam.close()
            v.anlam = None
        n, commit = v.kunye_sayisi, str(v.meta["commit"])
        bloklar = v.depo.bloklar()
        yil = [int((v._db.execute("SELECT karar_yil FROM kunye WHERE rowid=?", (ilk,)).fetchone() or (0,))[0] or 0) for ilk, _ in bloklar]
        sira = sorted(range(len(bloklar)), key=lambda i: (-yil[i], i))
        yol, ince, kunye = dizin_yolu(kunye_db), ince_yolu(kunye_db), kunye_yolu(kunye_db)
        kimlik = {"surum": DIZIN_SURUMU, "commit": commit, "satir": n, "model": kodlayici.kimlik, "boyut": kodlayici.boyut}

        def oku(i: int) -> list[tuple[int, list[str]]]:
            k = [(r, temsil(m)) for r, m in v.depo.blok_oku(bloklar[i][0]).items() if len(m or "") >= EN_AZ_UZUNLUK]
            return [(r, t) for r, t in k if t]

        try:
            m = json.loads(kunye.read_text(encoding="utf-8"))
            suruyor = ({a: m.get(a) for a in kimlik} == kimlik and yol.stat().st_size == n * kodlayici.boyut // 8
                       and ince.stat().st_size == n * kodlayici.boyut // 2)
        except (OSError, ValueError):
            suruyor = False
        if not suruyor:
            ornek = [t for i in sira[::max(1, len(sira) // ORNEK_BLOK)] for _, t in oku(i)[:64]]
            O = _vektorler(kodlayici, ornek) if ornek else np.zeros((1, kodlayici.boyut), np.float32)
            orta = O.mean(0)
            ornek_satir = sorted({1 + i * (n - 1) // (ORNEK_SATIR - 1) for i in range(ORNEK_SATIR)}) if n else []
            belge = [[int(r[0]), str(r[1])] for r in v._oku(
                f"SELECT rowid, document_id FROM kunye WHERE rowid IN ({','.join('?' * len(ornek_satir))}) ORDER BY rowid", ornek_satir)]
            m = kimlik | {"ornek": belge, "orta": [round(float(x), 6) for x in orta],
                          "olcek": [round(float(x), 6) for x in _olcek(O, orta)], "biten": "", "vektor": 0, "blok": len(bloklar)}
            for y in (yol, ince):
                degistirilebilir_olmali(y)
            for y in (kunye, yol, ince):
                y.unlink(missing_ok=True)
            for y, bolen in ((yol, 8), (ince, 2)):
                with open(y, "wb") as f:
                    f.truncate(n * kodlayici.boyut // bolen)
        orta, olcek = np.asarray(m["orta"], np.float32), np.asarray(m["olcek"], np.float32)
        biten = np.unpackbits(np.frombuffer(bytes.fromhex(m["biten"]), np.uint8), count=len(bloklar)).astype(bool) if m["biten"] \
            else np.zeros(len(bloklar), bool)
        B = np.memmap(yol, np.uint8, "r+", shape=(n, kodlayici.boyut // 8))
        I = np.memmap(ince, np.uint8, "r+", shape=(n, kodlayici.boyut // 2))

        def kaydet() -> None:
            I.flush()  # once vektorler, sonra "bitti" kaydi
            B.flush()
            m["biten"] = np.packbits(biten).tobytes().hex()
            g = kunye.with_name(kunye.name + ".tmp")
            g.write_text(json.dumps(m), encoding="utf-8")
            os.replace(g, kunye)

        kaydet()
        kalan, son_kayit, ilk = [i for i in sira if not biten[i]], time.monotonic(), m["vektor"]
        with ThreadPoolExecutor(1) as okuyucu:  # siradaki blok, model calisirken okunur
            hedef = kalan if en_cok_blok is None else kalan[:en_cok_blok]
            bekleyen = okuyucu.submit(oku, hedef[0]) if hedef else None
            for j, i in enumerate(hedef):
                blok = bekleyen.result()
                bekleyen = okuyucu.submit(oku, hedef[j + 1]) if j + 1 < len(hedef) else None
                if blok:
                    yer, V = [r - 1 for r, _ in blok], _vektorler(kodlayici, [t for _, t in blok])
                    I[yer] = _ince(V, orta, olcek)
                    B[yer] = _ikili(V, orta)
                    m["vektor"] += len(blok)
                biten[i] = True
                simdi = time.monotonic()
                if simdi - son_kayit > KAYIT_SN:
                    kaydet()
                    son_kayit = simdi
                    log(f"{int(biten.sum())}/{len(bloklar)} blok, {m['vektor']} vektor, {simdi - t0:.0f} sn")
                if sure_sn is not None and simdi - t0 > sure_sn:
                    break
        kaydet()
        del B, I
        return {"karar": n, "vektor": m["vektor"], "eklenen": m["vektor"] - ilk, "kalan": int((~biten).sum()), "sure_sn": round(time.monotonic() - t0, 1)}
    finally:
        v.close()
