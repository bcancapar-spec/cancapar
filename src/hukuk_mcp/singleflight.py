"""Tek-ucus (singleflight): ayni anahtarli eszamanli cagrilar tek isleme birlesir (TASARIM 15.3).

Neden: hiz butcesi (~3,5 sn/istek) en dar bogaz. Ayni surecteki iki cagri ayni sorguyu ayni anda sorarsa ikinci
istek upstream'e gitmez, ilkinin sonucunu (ya da hatasini) paylasir.
Sinir: bellek ici, surec basina. Her Claude oturumu ayri stdio sureci oldugu icin surecler arasi birlesme YOK; ikinci
surec ilki ucustayken onbellegi bos bulur ve kendi istegini atar (ortak hiz kovasi yine siraya sokar). Anahtar cagiranin sorumlulugundadir; ham sorgu burada saklanmaz,
yalniz ucustaki anahtarlar bellekte durur ve is bitince silinir.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, TypeVar

T = TypeVar("T")


class SingleFlight:
    def __init__(self) -> None:
        self._inflight: dict[str, asyncio.Future] = {}

    def inflight(self) -> int:
        return len(self._inflight)

    async def do(self, key: str, fn: Callable[[], Awaitable[T]]) -> T:
        fut = self._inflight.get(key)
        if fut is not None:
            try:
                return await asyncio.shield(fut)
            except asyncio.CancelledError:
                me = asyncio.current_task()
                # Lider iptal edildi ve takipci kendisi iptal edilmedi: isi ustlenir. Takipci de iptal edildiyse
                # yeniden calistirmak bir hiz hakki harcar ve iptali yutar.
                if fut.cancelled() and not (me and me.cancelling()):
                    return await self.do(key, fn)
                raise
        fut = asyncio.get_running_loop().create_future()
        # takipci yoksa "exception was never retrieved" uyarisi cikmasin
        fut.add_done_callback(lambda f: f.cancelled() or f.exception())
        self._inflight[key] = fut
        try:
            res = await fn()
        except asyncio.CancelledError:
            fut.cancel()
            raise
        except BaseException as e:
            fut.set_exception(e)
            raise
        else:
            fut.set_result(res)
            return res
        finally:
            if self._inflight.get(key) is fut:
                del self._inflight[key]
