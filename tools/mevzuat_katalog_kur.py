#!/usr/bin/env python3
"""Mevzuat katalogunu (numara, ad, tur, RG) yerel onbellege kurar (S12). mevzuat_ara bu katalogda arar.

Kullanim (CANLI AG: kullanicinin acik onayiyla, CLAUDE.md kural 1):
    python tools/mevzuat_katalog_kur.py                 # KANUN, 20'lik sayfalar, istekler arasi 6 sn (917 kanun ~46 istek)
    python tools/mevzuat_katalog_kur.py --tur KANUN --tur KHK --aralik 8

Probe 2026-12-18: adalet.gov.tr 3,6 sn aralikla ~24 istekten sonra 429 verdi; varsayilan aralik bu yuzden 6 sn.
429 / 403 / captcha / beklenmeyen hata gelirse HEMEN durulur, yeniden denenmez; o ana kadar alinanlar yazilir ve tur
"eksik" isaretlenir (mevzuat_ara bunu uyari olarak bildirir). Katalog satiri silinmez, yalniz eklenir/guncellenir.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import math
import sys

from hukuk_mcp.config import Settings
from hukuk_mcp.errors import HardStop, UpstreamError
from hukuk_mcp.ratelimit import RateLimited
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.sources.mevzuat import KATALOG_SAYFA, MevzuatClient
from hukuk_mcp.store import Store

VARSAYILAN_ARALIK_SN = 6.0


async def katalog_kur(client: MevzuatClient, store: Store, tur: str, *, en_fazla_sayfa: int = 200, log=print) -> dict:
    sayfa, toplam, alinan, gorulen = 1, None, 0, set()
    durdu, sebep = False, ""
    while True:
        try:
            kayitlar, toplam_bu = await client.katalog_sayfasi(tur, sayfa)
        except (RateLimited, HardStop) as e:
            durdu, sebep = True, ("429 hiz siniri" if isinstance(e, RateLimited) else "sert durus") + ": durduruldu, yeniden denenmedi"
            break
        except UpstreamError as e:
            durdu, sebep = True, f"kaynak hatasi ({type(e).__name__}): durduruldu"
            break
        toplam = toplam_bu if toplam is None else toplam
        if toplam_bu != toplam:
            durdu, sebep = True, "toplam sayfalar arasinda degisti; katalog tutarsiz olabilir"
            break
        son_sayfa = max(1, math.ceil(toplam / KATALOG_SAYFA))
        gorulen.update(k.mevzuat_id for k in kayitlar)
        alinan += len(kayitlar)
        tamam = sayfa >= son_sayfa and len(gorulen) >= toplam
        store.mevzuat_katalog_yaz(tur, kayitlar, toplam=toplam, tamam=tamam)
        log(f"{tur} sayfa {sayfa}/{son_sayfa}: {len(kayitlar)} kayit")
        if sayfa >= son_sayfa or not kayitlar:
            break
        if sayfa >= en_fazla_sayfa:
            durdu, sebep = True, f"sayfa tavani ({en_fazla_sayfa}) asildi"
            break
        sayfa += 1
    durum = store.mevzuat_katalog_durum(tur)
    if durdu and toplam is not None:
        store.mevzuat_katalog_yaz(tur, [], toplam=toplam, tamam=False)
        durum = store.mevzuat_katalog_durum(tur)
    return {"tur": tur, "toplam": toplam, "tekil_kayit": len(gorulen), "satir": alinan, "tamam": durum["tamam"],
            "durdu": durdu, "sebep": sebep}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tur", action="append", default=None, help="mevzuat turu (varsayilan KANUN); tekrar verilebilir")
    ap.add_argument("--aralik", type=float, default=VARSAYILAN_ARALIK_SN)
    ap.add_argument("--en-fazla-sayfa", type=int, default=200)
    a = ap.parse_args(argv)
    ayar = Settings.from_env()
    ayar = dataclasses.replace(ayar, rate_refill_s=max(a.aralik, 3.5), rate_capacity=1, retries=0)
    store = Store(ayar.db_path)

    async def calis():
        client = MevzuatClient(BedestenClient(ayar))
        sonuclar = []
        try:
            for tur in a.tur or ["KANUN"]:
                r = await katalog_kur(client, store, tur, en_fazla_sayfa=a.en_fazla_sayfa)
                sonuclar.append(r)
                if r["durdu"]:
                    break  # ayni kuruma baska tur icin de gidilmez
        finally:
            await client.aclose()
        return sonuclar

    sonuclar = asyncio.run(calis())
    store.close()
    for r in sonuclar:
        print(f"OZET {r['tur']}: {r['tekil_kayit']}/{r['toplam']} tamam={r['tamam']} durdu={r['durdu']} {r['sebep']}")
    return 0 if all(not r["durdu"] and r["tamam"] for r in sonuclar) else 1


if __name__ == "__main__":
    sys.exit(main())
