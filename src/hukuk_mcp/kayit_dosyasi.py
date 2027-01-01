"""Bozulmus SQLite kayit dosyasi: silinmez, adi degistirilip kenara konur; sunucu yeni dosyayla acilir (denetim 2026-12-28).

Onceden bozuk `hukuk.sqlite3` sunucuyu acilista kapatiyordu; kullanici yalniz "baglanti kurulamadi" goruyordu. Kilitli dosya, dolu
disk ve izin hatasi bozulma degildir (sqlite3.OperationalError): onlarda dosyaya dokunulmaz.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Callable, TypeVar

_BOZUK_KODLARI = (11, 26)  # SQLITE_CORRUPT, SQLITE_NOTADB
_KILITLI_KODLARI = (5, 6)  # SQLITE_BUSY, SQLITE_LOCKED: yeni dosyayi su an baska bir pencere kuruyor olabilir
DENEME, BEKLEME_SN = 15, 0.2
T = TypeVar("T")


class KayitDosyasiMesgul(RuntimeError):
    """Bozuk dosya kenara konamadi: baska bir surec kullaniyor."""


def bozuk_mu(e: sqlite3.DatabaseError) -> bool:
    kod = getattr(e, "sqlite_errorcode", None)
    return kod is not None and (kod & 0xFF) in _BOZUK_KODLARI


def _kimlik(yol: Path) -> tuple | None:
    try:
        d = yol.stat()
    except FileNotFoundError:
        return None
    return d.st_dev, d.st_ino


def _kenara_koy(yol: Path) -> str:
    damga = time.strftime("%Y%m%d-%H%M%S")
    ad = next(a for n in range(1, 1000) if not yol.with_name(a := f"{yol.name}.bozuk-{damga}{f'-{n}' if n > 1 else ''}").exists())
    yol.rename(yol.with_name(ad))
    for ek in ("-wal", "-shm"):
        yan = yol.with_name(yol.name + ek)
        if yan.exists():
            yan.rename(yol.with_name(ad + ek))
    return ad


def ac_ya_da_yenile(yol: Path, ac: Callable[[], T]) -> tuple[T, str]:
    """(acilan kayit, kenara konan dosyanin adi ya da bos). Birkac pencere ayni anda acilabilir: dosyayi oteki yenilediyse
    dokunulmaz; oteki dosyayi tutuyorsa (Windows adini degistirtmez) kisa sure beklenir, sonra ne yapilacagi soylenir."""
    ad, kilit = "", None
    for _ in range(DENEME):
        once = _kimlik(yol)
        try:
            return ac(), ad
        except sqlite3.DatabaseError as e:
            if (getattr(e, "sqlite_errorcode", None) or 0) & 0xFF in _KILITLI_KODLARI:
                kilit = e
                time.sleep(BEKLEME_SN)
                continue
            if not bozuk_mu(e):
                raise
            kilit = None
        try:
            if once is not None and _kimlik(yol) == once:
                ad = _kenara_koy(yol)
        except FileNotFoundError:  # oteki pencere bu arada kenara koydu
            pass
        except PermissionError:
            time.sleep(BEKLEME_SN)
    if kilit is not None:
        raise kilit
    raise KayitDosyasiMesgul(f"{yol.name} bozuk ve baska bir pencerede acik. Bu programi kullanan butun uygulamalari kapatin, sonra yeniden acin; "
                             "dosya silinmez, kenara konur.")


def kenardakiler(yol: Path) -> list[str]:
    return sorted(p.name for p in yol.parent.glob(f"{yol.name}.bozuk-*") if not p.name.endswith(("-wal", "-shm")))
