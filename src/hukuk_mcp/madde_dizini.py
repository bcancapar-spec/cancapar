"""Yerel resmi mevzuat metinlerinin madde dizini: "yazili tahliye taahhudu" -> TBK 352.

- Kaynak yalniz yereldeki resmi belgelerdir (store.mevzuat_doc); dizin aga cikmaz. Belge degisince yalniz o belge yeniden okunur.
- Olaydan maddeye iki yol birlesir: benzer kararlarin andigi maddeler (madde_atif.py) ve maddenin kendi basligi ile metni.
  Olcum (48 olay, 2026-12-23): dogru madde ilk 5'te yalniz kararlardan 31, ikisi birlikte 39.
- Buradaki sonuc oneridir. Metin, yururluk ve olay tarihindeki hal mevzuat_getir ile ayrica sinanir.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import madde_atif
from . import mevzuat_madde as mm
from . import mevzuat_zaman as mz
from .olay import BAGLAC, ONEK, katla
from .store import Store

SURUM = "3"  # ayristirici ya da bicim degisince artirilir; dizin kendiliginden yeniden kurulur
BASLIK_AGIRLIGI = 3.0
METIN_KOK_TAVANI = 4000  # cok uzun maddenin yalniz bas kismi dizine girer
RRF_K, METIN_AGIRLIGI = 20, 0.5
TURLER = ("KANUN", "KHK")
# Yerine gecen kanun kademeli yururluge girdigi icin kalkis tarihi belgeden kendiliginden okunamayan, kararlarda en sik anilan
# eski kanunlar. Her satir resmi metinden elle okundu (2026-12-26): kaldiran madde ve yururluk maddesi yaninda yazar.
KALKIS = {
    "765": {"yeni": "5237", "tarih": "2005-06-01"},   # 5252 m.12, m.13
    "647": {"yeni": "5275", "tarih": "2005-06-01"},   # 5275 m.122, m.123
    "1412": {"yeni": "5271", "tarih": "2005-06-01"},  # 5320 m.18
    "6762": {"yeni": "6102", "tarih": "2012-07-01"},  # 6102 m.1533, m.1534
    "5521": {"yeni": "7036", "tarih": "2017-10-25"},  # 7036 m.10, m.38
    **{no: {"yeni": "6769", "tarih": "2017-01-10"} for no in ("551", "554", "555", "556")},  # 6769 m.191, m.192
}
# Butunuyle kalkmayan eski kanunlar: bugunku metninde olmayan maddesi bu tarihte kalkmistir.
KISMEN_KALKAN = {
    "1475": {"yeni": "4857", "tarih": "2003-06-10"},  # 4857 m.120 (14. madde haric), m.121
    "506": {"yeni": "5510", "tarih": "2008-10-01"},   # 5510 m.106, m.108
    "1479": {"yeni": "5510", "tarih": "2008-10-01"},  # 5510 m.106, m.108
}
MULGA_TURLER = ("MULGA", "MULGA_KHK")  # metni saklanir ama aramaya girmez: yalniz kararlarin andigi eski madde gosterilir

_SEMA = """
CREATE TABLE IF NOT EXISTS belge(mevzuat_id TEXT PRIMARY KEY, sha TEXT NOT NULL, kanun_no TEXT NOT NULL, tur TEXT NOT NULL, ad TEXT,
  yururluk TEXT, kaldirdigi TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS madde(id INTEGER PRIMARY KEY, mevzuat_id TEXT NOT NULL, anahtar TEXT NOT NULL, baslik TEXT, metin TEXT NOT NULL,
  yururlukte TEXT NOT NULL, tekrar INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS madde_anahtar ON madde(anahtar);
CREATE INDEX IF NOT EXISTS madde_belge ON madde(mevzuat_id);
CREATE VIRTUAL TABLE IF NOT EXISTS kok USING fts5(baslik, metin);
"""


def _kokler(s: str) -> list[str]:
    """Kelime kokleri, tekrarlar korunarak: ayni kok iki terimde geciyorsa iki kez sayilir."""
    return [w[:ONEK] for w in re.findall(r"\w+", katla(s or "")) if len(w) >= 3 and not w.isdigit() and w not in BAGLAC]


def madde_yazimi(e: mm.MaddeEtiketi) -> str:
    """'344', '269/a', 'ek 19', 'gecici 7', 'mukerrer 257': karar atiflariyla ayni yazim."""
    return ("" if e.tur == "ana" else e.tur + " ") + str(e.sayi) + (f"/{e.harf.lower()}" if e.harf else "")


def birlestir(oylar: Sequence[str], metinden: Sequence[str], yazilan: Sequence[str] = (), k: int = RRF_K) -> list[str]:
    """Sira birlestirme: kararlarin oyu, maddenin metni ve anlatimda acikca yazilan madde ('CMK 150')."""
    puan: dict[str, float] = {}
    for w, liste in ((1.0, yazilan), (1.0, oylar[:60]), (METIN_AGIRLIGI, metinden)):
        for i, x in enumerate(liste):
            puan[x] = puan.get(x, 0.0) + w / (k + i + 1)
    return sorted(puan, key=lambda x: -puan[x])


def sec(d: "MaddeDizini", oylar: Sequence[str], olay: str, terimler: str, disarida: Callable[[str], bool]) -> tuple[list[str], list[str]]:
    """(uygulanacak madde onerileri sirayla, bunlardan metniyle bulunanlar). `disarida`: olaya uygulanmayan kanun numarasi."""
    harfli = madde_atif.paketli_siklik().harfli
    metinden = d.ara(terimler)
    yazilan = list(dict.fromkeys(madde_atif.sade(k, harfli) for k in madde_atif.cikar(f"{terimler}. {olay}")))
    return birlestir(*([k for k in liste if not disarida(k.partition(":")[0])] for liste in (oylar, metinden, yazilan))), metinden


class MaddeDizini:
    def __init__(self, yol: Path | str):
        self.yol = str(yol)
        self._lock = threading.RLock()
        self._kur_lock = threading.Lock()
        self._kalkan: Optional[dict[str, dict]] = None
        try:
            self._ac()
        except sqlite3.DatabaseError:  # bozuk dosya: icerik resmi belgelerden yeniden kurulur
            Path(self.yol).unlink(missing_ok=True)
            self._ac()

    def _ac(self) -> None:
        db = sqlite3.connect(self.yol, check_same_thread=False, timeout=30)
        try:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA user_version").fetchone()[0] != int(SURUM):
                for t in ("belge", "madde", "kok"):
                    db.execute(f"DROP TABLE IF EXISTS {t}")
            db.executescript(_SEMA)
            db.execute(f"PRAGMA user_version={int(SURUM)}")
            db.commit()
        except BaseException:
            db.close()
            raise
        self._db = db

    def kapat(self) -> None:
        with self._lock:
            self._db.close()

    # ------------------------------------------------------------------ kurma
    def esitle(self, store: Store, sure_sn: Optional[float] = None) -> int:
        """Yerel belgelerle dizini esitler; sure dolarsa kalan belge sayisini doner (sonraki cagri surdurur)."""
        with self._kur_lock:
            with self._lock:
                var = {r["mevzuat_id"]: r["sha"] for r in self._db.execute("SELECT mevzuat_id, sha FROM belge")}
            eksik = [(mid, sha) for mid, sha in store.mevzuat_doc_ozetleri() if var.get(mid) != sha]
            bitis = None if sure_sn is None else time.monotonic() + sure_sn
            for i, (mid, sha) in enumerate(eksik):
                if bitis is not None and time.monotonic() >= bitis:
                    return len(eksik) - i
                self._belge_yaz(store, mid, sha)
            return 0

    def _belge_yaz(self, store: Store, mid: str, sha: str) -> None:
        kayit, maddeler, yururluk, kaldirdigi = store.mevzuat_katalog_kaydi(mid), [], None, []
        tur = (kayit or {}).get("tur", "")
        if tur in TURLER + MULGA_TURLER:
            metin, _ = mm.html_metne(store.mevzuat_doc_son(mid)["raw"])
            bol, b = mm.maddelere_bol(metin), mz.belge_oku(metin)
            yururluk = b.yururluk.isoformat() if b.yururluk else None
            kaldirdigi = [x["no"] for x in mz.kaldirdiklari(bol.maddeler)] if tur == "KANUN" else []
            ana = [m for m in bol.maddeler if m.bolge == "ana"]
            say: dict[str, int] = {}
            for m in ana:
                say[m.etiket.anahtar()] = say.get(m.etiket.anahtar(), 0) + 1
            maddeler = [(mid, f"{kayit['mevzuat_no']}:{madde_yazimi(m.etiket)}", m.baslik, m.metin, m.yururlukte, say[m.etiket.anahtar()])
                        for m in ana if m.tekrar_sirasi == 1]
        with self._lock:
            c = self._db
            c.execute("BEGIN IMMEDIATE")
            try:
                c.execute("DELETE FROM kok WHERE rowid IN (SELECT id FROM madde WHERE mevzuat_id=?)", (mid,))
                c.execute("DELETE FROM madde WHERE mevzuat_id=?", (mid,))
                for m in maddeler:
                    n = c.execute("INSERT INTO madde(mevzuat_id, anahtar, baslik, metin, yururlukte, tekrar) VALUES(?,?,?,?,?,?)", m).lastrowid
                    if m[4] != "hayir" and tur in TURLER:
                        c.execute("INSERT INTO kok(rowid, baslik, metin) VALUES(?,?,?)",
                                  (n, " ".join(_kokler(m[2])), " ".join(_kokler(m[3][:METIN_KOK_TAVANI]))))
                c.execute("INSERT OR REPLACE INTO belge VALUES(?,?,?,?,?,?,?)",
                          (mid, sha, (kayit or {}).get("mevzuat_no") or "", tur, (kayit or {}).get("ad"), yururluk, json.dumps(kaldirdigi)))
                c.commit()
            except BaseException:
                c.rollback()
                raise
            self._kalkan = None

    # ------------------------------------------------------------------ okuma
    def ara(self, terimler: str, n: int = 50) -> list[str]:
        """Terimlere basligi ve metniyle en yakin yururlukteki maddeler."""
        k = _kokler(terimler)
        if not k:
            return []
        with self._lock:
            return list(dict.fromkeys(r["anahtar"] for r in self._db.execute(
                "SELECT m.anahtar FROM kok JOIN madde m ON m.id=kok.rowid WHERE kok MATCH ? ORDER BY bm25(kok, ?, 1.0) LIMIT ?",
                (" OR ".join(f'"{x}"' for x in k), BASLIK_AGIRLIGI, n))))

    def bilgi(self, anahtar: str, mulga: bool = False, mevzuat_id: str = "") -> Optional[dict]:
        """Maddenin resmi metni; ayni numara iki ayri mevzuattaysa (`mevzuat_id` verilmediyse) ya da madde yoksa None.
        mulga: yururlukten kalkmis kanunun metni."""
        with self._lock:
            r = self._db.execute("SELECT m.*, b.kanun_no, b.ad AS kanun, b.tur FROM madde m JOIN belge b USING(mevzuat_id) WHERE m.anahtar=?",
                                 (anahtar,)).fetchall()
        r = [x for x in r if x["tur"] in (MULGA_TURLER if mulga else TURLER) and mevzuat_id in ("", x["mevzuat_id"])]
        kanun = [x for x in r if x["tur"] in ("KANUN", "MULGA")] or r
        return dict(kanun[0]) if len(kanun) == 1 else None

    def kalkan(self, store: Store, no: str) -> Optional[dict]:
        """Yururlukten kalkmis kanun icin {"yeni", "tarih"}; kanun yururlukteyse ya da bilinmiyorsa None."""
        k = self.kalkanlar().get(no)
        if k is None:
            turler = {x["tur"] for x in store.mevzuat_no_bul(no)} & set(TURLER + MULGA_TURLER)
            k = {"yeni": None, "tarih": None} if turler and not turler & set(TURLER) else None
        return k

    def kalkanlar(self) -> dict[str, dict]:
        """Yereldeki kanunlarin butunuyle kaldirdigi eski kanunlar: {"818": {"yeni": "6098", "tarih": "2012-07-01"}}."""
        with self._lock:
            if self._kalkan is None:
                out: dict[str, dict] = {}
                for r in self._db.execute("SELECT kanun_no, yururluk, kaldirdigi FROM belge ORDER BY mevzuat_id"):
                    for no in json.loads(r["kaldirdigi"]):
                        out.setdefault(no, {"yeni": r["kanun_no"], "tarih": r["yururluk"]})
                self._kalkan = out | {no: k for no, k in KALKIS.items() if not (out.get(no) or {}).get("tarih")}
            return self._kalkan
