#!/usr/bin/env python3
"""Konu sorgulariyla yerel kutuphane besleme (TASARIM 11.2 madde 2). Yeni MCP araci acmaz.

Kullanim:
    python tools/kutuphane_besle.py --sorgu '"tahliye taahhudu"' --adet 240 --sorgu '"tahliye taahhutnamesi"' --adet 120 \
        --rapor docs/kutuphane-kira.json [--mahkeme YARGITAY] [--daire H3] [--max-belge 360]

Sunucunun kendi araclarini surec icinde cagirir (ictihat_ara, ictihat_getir): onbellek, teyit defteri, ortak hiz
sinirlayici (6 sn, diger surecler dahil), 429/engel kurallari aynidir. Once aramalar yapilir ve kimlik listesi kurulur,
sonra metinler cekilir. Onbellekteki arama ve metin aga gitmez: yarida kalan besleme ayni komutla surer.
429 (rate_limit) ya da engel (kaynak_durduruldu) gelirse hemen durur; engel asilmaya calisilmaz (CLAUDE.md kural 1).
Ust sinir: --max-belge ya da HUKUK_KUTUPHANE_MAX_BELGE (varsayilan 360).
Sorgu metni ekrana ve rapora yazilmaz (kural 3); raporda sorgunun sha256'si durur.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

try:
    from hukuk_mcp.config import Settings
except ImportError:  # dogrudan calistirma: src'yi yola ekle
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from hukuk_mcp.config import Settings

from fastmcp import Client

VARSAYILAN_MAX = 360
DURUS_KODLARI = ("rate_limit", "kaynak_durduruldu")
# Aramanin az once dondurdugu kimlikler art arda 404 donerse kaynak degismis ya da ortuk engel olabilir: durulur
# (2026-12-19 kosu 2: 46 istegin tamami 404, kimliklerin cogu veri setinde var).
ARDISIK_404_SINIRI = 5
ARDISIK_HATA_SINIRI = 3


def plan_coz(sorgular: list[str], adetler: list[int]) -> list[tuple[str, int]]:
    return [(q, adetler[i] if i < len(adetler) else VARSAYILAN_MAX) for i, q in enumerate(sorgular)]


async def _cagir(c: Client, ad: str, **args) -> dict:
    r = await c.call_tool(ad, args, raise_on_error=False)
    return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)


async def besle(server, plan: list[tuple[str, int]], *, max_belge: int, mahkeme: str = "YARGITAY", daire: str = "",
                tarih_baslangic: str = "", tarih_bitis: str = "", yaz: Callable[[str], None] = print,
                atla: set[str] | None = None, ardisik_404: int = ARDISIK_404_SINIRI) -> dict:
    t0 = time.monotonic()
    kimlikler: list[str] = []
    sorgu_ozet: list[dict] = []
    durus = None
    arama_istegi = 0
    async with Client(server) as c:
        for sira, (q, adet) in enumerate(plan, 1):
            oz = {"sira": sira, "sha256": hashlib.sha256(q.encode("utf-8")).hexdigest(), "istenen": adet, "alinan": 0,
                  "sayfa": 0, "toplam": None, "hata": None}
            sorgu_ozet.append(oz)
            sayfa = 1
            while oz["alinan"] < adet and len(kimlikler) < max_belge:
                r = await _cagir(c, "ictihat_ara", phrase=q, mahkeme=mahkeme, daire=daire, tarih_baslangic=tarih_baslangic,
                                 tarih_bitis=tarih_bitis, sayfa=sayfa, max_sayfa=1)
                oz["sayfa"] = sayfa
                if r.get("hata"):
                    oz["hata"] = r["hata"]
                    if r["hata"] in DURUS_KODLARI:
                        durus = r["hata"]
                    break
                arama_istegi += 0 if r.get("onbellekten") else 1
                oz["toplam"] = r["toplam"]
                for x in r["sonuclar"]:
                    if x["id"] not in kimlikler and oz["alinan"] < adet and len(kimlikler) < max_belge:
                        kimlikler.append(x["id"])
                        oz["alinan"] += 1
                yaz(f"sorgu {sira} sayfa {sayfa}: {len(r['sonuclar'])} sonuc, toplam kimlik {len(kimlikler)}"
                    f" ({time.monotonic() - t0:.0f} sn)")
                if not r["sonuclar"] or sayfa * 10 >= (r["toplam"] or 0):
                    break
                sayfa += 1
            if durus:
                break

        cekilen = onbellekten = bulunamadi = hata = ardisik = atlanan = ardisik_yok = 0
        bulunamayan: list[str] = []
        karakter = 0
        hatalar: dict[str, int] = {}
        if not durus:
            for i, did in enumerate(kimlikler, 1):
                if atla and did in atla:  # onceki kosuda 404: istek harcanmaz (--atla)
                    atlanan += 1
                    continue
                r = await _cagir(c, "ictihat_getir", belge_id=did)
                if r.get("hata"):
                    if r["hata"] in DURUS_KODLARI:
                        durus = r["hata"]
                        yaz(f"[{i}/{len(kimlikler)}] {did} DURUS: {r['hata']}")
                        break
                    if r["hata"] == "bulunamadi":
                        bulunamadi += 1
                        bulunamayan.append(did)
                        ardisik = 0
                        ardisik_yok += 1
                        if ardisik_yok >= ardisik_404:
                            durus = "ardisik_bulunamadi"
                            yaz(f"[{i}/{len(kimlikler)}] {did} DURUS: {ardisik_404} ardisik 404 (kaynak davranisi degismis olabilir)")
                            break
                    else:
                        hata += 1
                        ardisik += 1
                        hatalar[r["hata"]] = hatalar.get(r["hata"], 0) + 1
                        if ardisik >= ARDISIK_HATA_SINIRI:
                            durus = "ardisik_hata"
                            yaz(f"[{i}/{len(kimlikler)}] {did} DURUS: {ARDISIK_HATA_SINIRI} ardisik hata")
                            break
                    yaz(f"[{i}/{len(kimlikler)}] {did} {r['hata']}")
                    continue
                ardisik = ardisik_yok = 0
                karakter += r.get("karakter") or 0
                if r.get("onbellekten"):
                    onbellekten += 1
                else:
                    cekilen += 1
                    yaz(f"[{i}/{len(kimlikler)}] {did} cekildi ({time.monotonic() - t0:.0f} sn)")
    return {
        "olcum": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "durum": "durdu" if durus else "tamam", "durus": durus,
        "mahkeme": mahkeme, "daire": daire or None, "tarih_baslangic": tarih_baslangic or None, "tarih_bitis": tarih_bitis or None,
        "max_belge": max_belge, "sorgular": sorgu_ozet, "kimlik_sayisi": len(kimlikler), "arama_istegi": arama_istegi,
        "cekilen": cekilen, "onbellekten": onbellekten, "bulunamadi": bulunamadi, "atlanan": atlanan, "hata": hata,
        "hata_kodlari": hatalar, "bulunamadi_kimlikler": bulunamayan,
        "toplam_md_karakter": karakter, "sure_sn": round(time.monotonic() - t0, 1), "kimlikler": kimlikler,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sorgu", action="append", required=True, help="ictihat_ara phrase bicimi; birden cok verilebilir")
    ap.add_argument("--adet", action="append", type=int, default=[], help="her --sorgu icin en cok karar (sirayla)")
    ap.add_argument("--mahkeme", default="YARGITAY")
    ap.add_argument("--daire", default="")
    ap.add_argument("--tarih-baslangic", default="")
    ap.add_argument("--tarih-bitis", default="")
    ap.add_argument("--max-belge", type=int, default=int(os.environ.get("HUKUK_KUTUPHANE_MAX_BELGE") or VARSAYILAN_MAX))
    ap.add_argument("--rapor", type=Path, required=True)
    ap.add_argument("--atla", type=Path, action="append", default=[],
                    help="onceki rapor(lar): bulunamadi_kimlikler yeniden istenmez")
    a = ap.parse_args(argv)
    from hukuk_mcp.server import create_server

    atla: set[str] = set()
    for yol in a.atla:
        atla.update(json.loads(yol.read_text(encoding="utf-8")).get("bulunamadi_kimlikler") or [])
    server = create_server(Settings.from_env())
    rapor = asyncio.run(besle(server, plan_coz(a.sorgu, a.adet), max_belge=a.max_belge, mahkeme=a.mahkeme, daire=a.daire,
                              tarih_baslangic=a.tarih_baslangic, tarih_bitis=a.tarih_bitis,
                              yaz=lambda s: print(s, flush=True), atla=atla))
    a.rapor.parent.mkdir(parents=True, exist_ok=True)
    a.rapor.write_text(json.dumps(rapor, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in rapor.items() if k not in ("kimlikler", "sorgular")}, ensure_ascii=False), flush=True)
    return 1 if rapor["durus"] else 0


if __name__ == "__main__":
    sys.exit(main())
