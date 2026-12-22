"""Bellek ici hiz ayari (tek surec; testler ve yedek).

Uretimde varsayilan `pacer.SharedPacer` (surecler arasi, SQLite). Bu sinif ayni arayuzu sunar:
acquire / penalize / freeze / snapshot.

Yontem: kuramsal varis zamani (GCRA). Jeton sayisi tutulmaz; "kova bosaldiginda bir sonraki istegin en erken ani"
(`_tat`) tutulur. Aralik T = refill_s, patlama payi tau = (kapasite - 1) * T. Istek ancak `_tat - simdi <= tau`
iken gecer ve `_tat` bir T ilerler. Dondurma (429 cezasi ya da sert durus) ayri bir sinirdir: bitisine kadar hic
istek gecmez; dondurma boyunca bos kalan sure patlama payini yeniden doldurur.
S13: NOTICE kapsamindaki turev kovanin yerine ozgun olarak yazildi; davranis `tests/test_s13_karakterizasyon.py` ile
eski kodla birebir ayni tutulur.
"""
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable, Optional

# 429 cezasi: upstream'in istedigi sure bu araliga kirpilir, ustune kucuk bir guvenlik payi eklenir.
CEZA_EN_AZ_SN = 1.0
CEZA_EN_COK_SN = 60.0
CEZA_PAYI_SN = 0.5


class RateLimited(Exception):
    """Istek su an yapilamaz (yerel hiz siniri ya da kaynak dondurmasi); `retry_after` sn sonra denenebilir."""

    def __init__(self, retry_after: float, source: str = "yerel") -> None:
        self.retry_after = float(retry_after)
        self.source = source
        super().__init__(f"rate limited ({source}); retry_after={self.retry_after:.1f}s")


class TokenBucket:
    """Ad geriye uyum icin korunur (cagri yerleri ve testler); ic yontem GCRA."""

    def __init__(
        self,
        capacity: int,
        refill_s: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.capacity = float(capacity)
        self._aralik = float(refill_s)
        self._pay = (self.capacity - 1.0) * self._aralik
        self._saat = clock
        self._uyu = sleep
        self._tat = clock()  # baslangicta kova dolu: ilk `capacity` istek beklemeden gecer
        self._dondurma_bitisi = 0.0
        self.last_429_at: Optional[float] = None

    @property
    def refill_per_s(self) -> float:
        return 1.0 / self._aralik

    def _gereken_bekleme(self, simdi: float) -> tuple[float, bool]:
        """(sn, dondurmadan_mi). 0 = istek simdi gecebilir."""
        if simdi < self._dondurma_bitisi:
            return self._dondurma_bitisi - simdi, True
        return max(0.0, self._tat - simdi - self._pay), False

    def _bosalt(self, simdi: float) -> None:
        """Patlama payini sifirla: dondurma bitince ancak aradan gecen sure kadar istek gecer."""
        self._tat = simdi + self.capacity * self._aralik

    async def acquire(self, max_wait: Optional[float] = None) -> None:
        son_an = None if max_wait is None else self._saat() + max_wait
        while True:
            simdi = self._saat()
            bekle, donduruldu = self._gereken_bekleme(simdi)
            if bekle <= 0.0:
                self._tat = max(self._tat, simdi) + self._aralik
                return
            if son_an is not None and bekle > son_an - self._saat():
                raise RateLimited(bekle, "upstream-429" if donduruldu else "yerel")
            await self._uyu(bekle)

    def penalize(self, seconds: float) -> None:
        """Upstream 429: kaynagi istenen sure kadar dondur (1-60 sn araligina kirpilir, ustune 0,5 sn pay)."""
        sure = min(max(float(seconds), CEZA_EN_AZ_SN), CEZA_EN_COK_SN)
        simdi = self._saat()
        self._dondurma_bitisi = max(self._dondurma_bitisi, simdi + sure + CEZA_PAYI_SN)
        self._bosalt(simdi)
        self.last_429_at = time.time()

    def freeze(self, seconds: float, reason: str = "") -> None:
        """Sert durus: ust sinir olmadan dondur (sebep SharedPacer'da saklanir; burada yalniz arayuz uyumu)."""
        simdi = self._saat()
        self._dondurma_bitisi = max(self._dondurma_bitisi, simdi + float(seconds))
        self._bosalt(simdi)

    def snapshot(self) -> dict:
        simdi = self._saat()
        jeton = self.capacity - max(0.0, self._tat - simdi) / self._aralik
        return {
            "kapasite": self.capacity,
            "mevcut_jeton": round(jeton, 2),
            "durdurulmus_sn": round(max(0.0, self._dondurma_bitisi - simdi), 1),
            "son_429_epoch": self.last_429_at,
        }
