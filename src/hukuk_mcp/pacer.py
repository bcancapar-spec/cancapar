"""Surecler-arasi hiz ayari: bir host icin 'siradaki izinli an' SQLite'ta tutulur.

Neden: birden cok Claude oturumu = birden cok MCP sureci. Bellekteki kova her surecte ayri sayar ve upstream'in
IP basina sinirini birlikte asar. Burada tek satirlik kalici durum atomik olarak ilerletilir (BEGIN IMMEDIATE),
boylece surecler birbirini bekler. Dondurma (429/sert durus) de ayni satirda tutulur: bir surec dondurursa
digerleri de ag'a gitmeden durur.
Arayuz TokenBucket ile ayni (acquire / penalize / snapshot) + freeze.
"""
from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional

from .kayit_dosyasi import ac_ya_da_yenile
from .ratelimit import RateLimited

_DDL = """CREATE TABLE IF NOT EXISTS rate_state(
  host TEXT PRIMARY KEY, next_at REAL NOT NULL DEFAULT 0, frozen_until REAL NOT NULL DEFAULT 0,
  frozen_reason TEXT NOT NULL DEFAULT '', last_429 REAL)"""

YENI_DOSYA_DURUSU_SN = 300.0  # sitenin istedigi en uzun durus (guard.py: 403/captcha 300 sn, 429 120 sn)
HEPSI = "*"  # dosyayi kullanan butun kaynaklari durduran satir


class SharedPacer:
    def __init__(
        self,
        path: Path | str,
        *,
        host: str = "bedesten",
        interval_s: float = 6.0,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        self.host = host
        self.interval_s = float(interval_s)
        self._clock = clock
        self._sleep = sleep
        self._mu = threading.Lock()
        self._db, yenilendi = ac_ya_da_yenile(p, lambda: self._ac(p))
        if yenilendi:  # kaybolan kayitta bir "dur" suresi olabilir: dosyayi kullanan butun kaynaklar en uzun durus kadar bekler
            self._write(0.0, self._clock() + YENI_DOSYA_DURUSU_SN, "hiz-kaydi-yenilendi", None, host=HEPSI)

    @staticmethod
    def _ac(p: Path) -> sqlite3.Connection:
        db = sqlite3.connect(str(p), timeout=15, isolation_level=None, check_same_thread=False)
        try:
            try:
                db.execute("PRAGMA journal_mode=WAL")
            except sqlite3.DatabaseError:
                pass
            db.execute(_DDL)
        except BaseException:
            db.close()
            raise
        return db

    def _row(self) -> tuple[float, float, str, Optional[float]]:
        r = {h[0]: h[1:] for h in self._db.execute(
            "SELECT host, next_at, frozen_until, frozen_reason, last_429 FROM rate_state WHERE host IN (?,?)", (self.host, HEPSI))}
        next_at, frozen_until, reason, last_429 = r.get(self.host, (0.0, 0.0, "", None))
        if HEPSI in r and r[HEPSI][1] > frozen_until:
            frozen_until, reason = r[HEPSI][1:3]
        return next_at, frozen_until, reason, last_429

    def _write(self, next_at: float, frozen_until: float, reason: str, last_429: Optional[float], host: str = "") -> None:
        self._db.execute(
            "INSERT INTO rate_state(host,next_at,frozen_until,frozen_reason,last_429) VALUES(?,?,?,?,?) "
            "ON CONFLICT(host) DO UPDATE SET next_at=excluded.next_at, frozen_until=excluded.frozen_until, "
            "frozen_reason=excluded.frozen_reason, last_429=excluded.last_429",
            (host or self.host, next_at, frozen_until, reason, last_429),
        )

    def _reserve(self, max_wait: Optional[float]) -> float:
        with self._mu:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                now = self._clock()
                next_at, frozen_until, reason, last_429 = self._row()
                start = max(now, next_at, frozen_until)
                wait = start - now
                if max_wait is not None and wait > max_wait:
                    self._db.execute("ROLLBACK")
                    frozen = frozen_until > now and frozen_until >= next_at
                    raise RateLimited(wait, (reason or "dondurulmus") if frozen else "yerel")
                self._write(start + self.interval_s, frozen_until, reason, last_429)
                self._db.execute("COMMIT")
                return wait
            except RateLimited:
                raise
            except Exception:
                try:
                    self._db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise

    async def acquire(self, max_wait: Optional[float] = None) -> None:
        wait = self._reserve(max_wait)
        if wait > 0:
            await self._sleep(wait)

    def _freeze(self, seconds: float, reason: str, is_429: bool) -> None:
        with self._mu:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                now = self._clock()
                next_at, frozen_until, old_reason, last_429 = self._row()
                until = now + max(1.0, float(seconds))
                if until >= frozen_until:
                    frozen_until, old_reason = until, reason
                self._write(next_at, frozen_until, old_reason, now if is_429 else last_429)
                self._db.execute("COMMIT")
            except Exception:
                try:
                    self._db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise

    def penalize(self, seconds: float) -> None:
        """Upstream 429: en fazla 120 sn dondur (Retry-After daha uzunsa ust sinir uygulanir)."""
        self._freeze(min(float(seconds), 120.0) + 0.5, "upstream-429", True)

    def freeze(self, seconds: float, reason: str) -> None:
        """Sert durus: kaynagi tum surecler icin dondur (ust sinir yok)."""
        self._freeze(seconds, reason, False)

    def snapshot(self) -> dict:
        with self._mu:
            now = self._clock()
            next_at, frozen_until, reason, last_429 = self._row()
        return {
            "kapsam": "surecler-arasi (SQLite)",
            "aralik_sn": self.interval_s,
            "sonraki_istek_sn": round(max(0.0, next_at - now), 1),
            "durdurulmus_sn": round(max(0.0, frozen_until - now), 1),
            "durdurma_nedeni": reason if frozen_until > now else "",
            "son_429_epoch": last_429,
        }

    def close(self) -> None:
        self._db.close()
