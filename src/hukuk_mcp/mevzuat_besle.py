"""Cekirdek mevzuati (kararlarda en cok anilan kanunlar) onceden yerel onbellege alir: sonraki sorgular beklemeden gelir.

Karar arsivi kurulumunun son adimi (arsiv_kur.py); tek basina `python tools/mevzuat_besle.py`. Canli ag: yalniz kullanici isteyince.

Kaldigi yerden surer. 429, 403 ya da dogrulama sayfasi gelirse hemen durulur ve yeniden denenmez; gecici arizada o mevzuat
atlanir, ust uste ikinci arizada durulur. Belge hic silinmez; degismisse yeni surum olarak eklenir.
Calisan sunucuyla ayni hiz kaydini kullanir: avukatin aramasi surerken sirasini bekler, onu yavaslatmaz.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import pathlib
from datetime import datetime, timedelta, timezone

from . import mevzuat_madde as mm
from .config import Settings
from .errors import HardStop, UpstreamError
from .ids import parse_mevzuat_ref
from .madde_dizini import MaddeDizini
from .ratelimit import RateLimited
from .sources.bedesten import BedestenClient
from .sources.mevzuat import MevzuatClient
from .store import Store

VARSAYILAN_ARALIK_SN = 10.0
YEREL_DENEME = 40  # ortak hiz sirasi dolu oldugunda en cok bu kadar kez beklenir
CEKIRDEK_LISTE = pathlib.Path(__file__).with_name("cekirdek_mevzuat.txt")
_ANA = ("KANUN", "KHK", "CB_KARARNAME")


def liste_oku(yol: pathlib.Path) -> list[str]:
    """Satir basina bir numara ('6098', 'KHK 375', 'Mulga 818'); '#' sonrasi aciklamadir."""
    satirlar = (s.split("#")[0].strip() for s in yol.read_text(encoding="utf-8").splitlines())
    return list(dict.fromkeys(s for s in satirlar if s))


def sirala(store: Store, referanslar: list[str]) -> tuple[list[dict], list[str]]:
    """(alinacak katalog kayitlari, katalogda olmayanlar). Ayni numarayi tasiyan iki kanunun ikisi de alinir."""
    hedef, yok, gorulen = [], [], set()
    for r in referanslar:
        ref = parse_mevzuat_ref(r)
        kayitlar = [store.mevzuat_katalog_kaydi(ref.deger)] if ref.tur == "id" else store.mevzuat_no_bul(ref.deger, ref.mevzuat_turu)
        kayitlar = [k for k in kayitlar if k]
        if ref.tur == "no" and not ref.mevzuat_turu:
            kayitlar = [k for k in kayitlar if k["tur"] in _ANA] or kayitlar
        if not kayitlar:
            yok.append(r)
        for k in kayitlar:
            if k["mevzuat_id"] not in gorulen:
                gorulen.add(k["mevzuat_id"])
                hedef.append(k)
    return hedef, yok


async def _belge(client: MevzuatClient, mid: str, bekle):
    """Kendi hiz siramiz doluysa bekler; kaynagin uyarisi (429, engel) oldugu gibi cikar."""
    for _ in range(YEREL_DENEME):
        try:
            return await client.belge(mid)
        except RateLimited as e:
            if e.source != "yerel":
                raise
            await bekle(e.retry_after)
    return await client.belge(mid)


async def besle(client: MevzuatClient, store: Store, referanslar: list[str], *, yenile_gun: int | None = None, aralik_sn: float = 0.0,
                log=print, bekle=asyncio.sleep) -> dict:
    hedef, yok = sirala(store, referanslar)
    alinan = vardi = ariza = ust_uste = istenen = 0
    durdu, gecici, sebep = False, False, ""
    esik = datetime.now(timezone.utc) - timedelta(days=yenile_gun) if yenile_gun is not None else None
    for i, k in enumerate(hedef, 1):
        mid = k["mevzuat_id"]
        son = store.mevzuat_doc_son(mid)
        if son and (esik is None or datetime.fromisoformat(son["son_gozlem"]) > esik):
            vardi += 1
            continue
        if istenen:
            await bekle(aralik_sn)
        istenen += 1
        try:
            raw = await _belge(client, mid, bekle)
            _, kodlama = mm.html_metne(raw.content)
        except (RateLimited, HardStop) as e:
            neden = "sert durus" if isinstance(e, HardStop) else "yerel hiz sirasi bosalmadi" if e.source == "yerel" else "site 429 verdi"
            durdu, gecici, sebep = True, isinstance(e, RateLimited) and e.source == "yerel", neden + ": durduruldu, yeniden denenmedi"
            break
        except (UpstreamError, ValueError) as e:
            ariza, ust_uste = ariza + 1, ust_uste + 1
            log(f"{i}/{len(hedef)} {k['mevzuat_no']}: alinamadi ({type(e).__name__})")
            if ust_uste >= 2:
                durdu, gecici, sebep = True, True, "ust uste iki kaynak hatasi: durduruldu"
                break
            continue
        ust_uste = 0
        kayit = store.mevzuat_doc_kaydet(mid, raw.content, kodlama)
        store.ledger_add(action="getir", kind="mevzuat", ref=f"mevzuat:{mid}", sha256=kayit["raw_sha256"],
                         detail={"bayt": len(raw.content), "kodlama": kodlama, "yeni_surum": kayit["yeni_surum"], "ilk_gozlem": kayit["ilk_gozlem"]})
        alinan += 1
        log(f"{i}/{len(hedef)} {k['tur']} {k['mevzuat_no']} {k['ad'][:60]}: {len(raw.content) // 1024} KB")
    return {"hedef": len(hedef), "alinan": alinan, "vardi": vardi, "ariza": ariza, "bulunamayan": yok, "durdu": durdu,
            "gecici": gecici, "sebep": sebep}


def cekirdegi_al(ayar: Settings, referanslar: list[str], *, yenile_gun: int | None = None, aralik_sn: float = VARSAYILAN_ARALIK_SN, log=print) -> dict:
    """Verilen mevzuati nazik hizda alir ve madde dizinini esitler: olay aramasinin madde onerisi beklemesin."""
    aralik_sn = max(aralik_sn, 6.0)
    ayar = dataclasses.replace(ayar, rate_refill_s=max(ayar.rate_refill_s, 6.0), rate_capacity=1, retries=0)
    store = Store(ayar.db_path)

    async def calis() -> dict:
        client = MevzuatClient(BedestenClient(ayar))
        try:
            return await besle(client, store, referanslar, yenile_gun=yenile_gun, aralik_sn=aralik_sn, log=log)
        finally:
            await client.aclose()

    try:
        r = asyncio.run(calis())
        dizin = MaddeDizini(ayar.madde_dizini_path)
        dizin.esitle(store)
        dizin.kapat()
        return r
    finally:
        store.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mevzuat", nargs="*", help="numaralar; verilmezse cekirdek liste")
    ap.add_argument("--liste", type=pathlib.Path, default=CEKIRDEK_LISTE)
    ap.add_argument("--aralik", type=float, default=VARSAYILAN_ARALIK_SN, help="iki istek arasinda beklenen saniye (en az 6)")
    ap.add_argument("--yenile-gun", type=int, default=None)
    a = ap.parse_args(argv)
    r = cekirdegi_al(Settings.from_env(), a.mevzuat or liste_oku(a.liste), yenile_gun=a.yenile_gun, aralik_sn=a.aralik,
                     log=lambda s: print(s, flush=True))
    print(f"OZET hedef={r['hedef']} alinan={r['alinan']} vardi={r['vardi']} ariza={r['ariza']} durdu={r['durdu']} {r['sebep']} "
          f"katalogda yok: {', '.join(r['bulunamayan']) or '-'}")
    return 1 if r["durdu"] else 0

