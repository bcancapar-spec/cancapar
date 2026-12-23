"""Olay anlatimiyla arama olcumu (S14): donmus soru setini calisan sunucunun kendi komutuyla sorar. Ag yok.

Sunucu bu ortamin `hukuk-mcp` komutuyla baslatilir (Claude Desktop'un kullandigi komut); HUKUK_MCP_HOME ve
HUKUK_VERISETI_DIR ortamdan okunur. Vekil adresleri olu bir adrese cevrilir: yanlislikla cikan istek basarisiz olur.
Rapora anlatim ve karar metni yazilmaz; yalniz kimlik, sira ve sure.

  python tools/olay_olc.py --bolum sinama --rapor docs/olay-olcum-1.json [--parcalar gecici.json]

--parcalar: aracin tam cevabini ayri dosyaya yazar (konuya uygunluk degerlendirmesi icin; metin tasir, depoya konmaz).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
from pathlib import Path

LIMIT = 25  # arac aciklamasindaki kullanim


def hedef_sirasi(sonuclar: list[dict], hedef: str, hedef_kunye: str = "") -> int | None:
    """Hedefin satir sirasi (1'den); benzer karar listesinde geciyorsa o satirin sirasi."""
    for i, s in enumerate(sonuclar[:LIMIT], 1):
        if s.get("id") == hedef or (hedef_kunye and hedef_kunye in s.get("benzer_kararlar", [])):
            return i
    return None


def ozetle(kayitlar: list[dict]) -> dict:
    s = [k["hedef_sira"] for k in kayitlar]
    ek = {"dairesi_bulunan": sum(1 for k in kayitlar if k["daire_satiri"])} if kayitlar and "daire_satiri" in kayitlar[0] else {}
    return ek | {"soru": len(s), "hedef_ilk25": sum(1 for x in s if x), "hedef_ilk10": sum(1 for x in s if x and x <= 10),
            "hedef_ilk5": sum(1 for x in s if x and x <= 5),
            "hedef_ilk1": sum(1 for x in s if x == 1), "en_uzun_sn": max((k["sure_sn"] for k in kayitlar), default=0),
            "ortalama_sn": round(sum(k["sure_sn"] for k in kayitlar) / len(kayitlar), 1) if kayitlar else 0}


def _kunye(hedef: str) -> str:
    import sqlite3

    db = Path(os.environ.get("HUKUK_MCP_HOME") or Path.home() / ".hukuk-mcp") / "veriseti.sqlite3"
    c = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
    try:
        r = c.execute("SELECT esas_no, karar_no FROM kunye WHERE document_id=?", (hedef,)).fetchone()
    finally:
        c.close()
    return f"{r[0]} E., {r[1]} K." if r else ""


async def calistir(sorular: list[dict], transport, log=print, dairesiz: bool = False) -> tuple[list[dict], dict]:
    from fastmcp import Client

    kayitlar, parcalar = [], {}
    async with Client(transport, timeout=300) as c:
        for s in sorular:
            t = time.perf_counter()
            r = (await c.call_tool("ictihat_onbellekte_ara", {
                "sorgu": ", ".join(s["terimler"]), "olay": s["olay"], "limit": LIMIT, "resmi": False,
                **({} if dairesiz else {"daire": s["birim"], "yil": s["yil"]}),
            })).structured_content
            if "hata" in r:
                raise SystemExit(f"{s['ad']}: {r['hata']}: {r.get('mesaj')}")
            k = {"ad": s["ad"], "daire": s["birim"], "yil": s["yil"], "hedef": s["hedef"],
                 "hedef_sira": hedef_sirasi(r["sonuclar"], s["hedef"], _kunye(s["hedef"])),
                 "sure_sn": round(time.perf_counter() - t, 1), "taranan_karar": r["dilim"]["satir"], "aday": r["dilim"]["aday"],
                 "siralama": r["dilim"]["siralama"], "ilk5": [x.get("id") for x in r["sonuclar"][:5]]}
            if dairesiz:  # aranan kararin dairesi sonuc satirlarinda kac kez var (0 = daire bulunamadi)
                k["daire_satiri"] = sum(1 for x in r["sonuclar"] if x.get("birim_kodu") == s["birim"])
            kayitlar.append(k)
            parcalar[s["ad"]] = {"olay": s["olay"], "cevap": r}
            log(f"{k['ad']:22} sira={k['hedef_sira']} {k['sure_sn']} sn, {k['taranan_karar']} karar")
    return kayitlar, parcalar


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    kok = Path(__file__).resolve().parent.parent
    ap.add_argument("--set", type=Path, default=kok / "docs" / "olay-seti.json")
    ap.add_argument("--bolum", choices=("gelistirme", "sinama", "teyit", "dairesiz", "ayar"), default="sinama")
    ap.add_argument("--rapor", type=Path, required=True)
    ap.add_argument("--parcalar", type=Path)
    ap.add_argument("--dairesiz", action="store_true", help="daire ve yil vermeden, butun veri setinde (kelime dizini gerekir)")
    a = ap.parse_args(argv)
    from fastmcp.client.transports import StdioTransport

    ham = a.set.read_bytes()
    d = json.loads(ham)
    ortam = dict(os.environ) | {k: "http://127.0.0.1:9" for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")}
    komut = Path(sys.executable).with_name("hukuk-mcp.exe" if os.name == "nt" else "hukuk-mcp")
    kayitlar, parcalar = asyncio.run(calistir(d[a.bolum], StdioTransport(str(komut), [], env=ortam), dairesiz=a.dairesiz))
    rapor = {"set_sha256": hashlib.sha256(ham).hexdigest(), "bolum": a.bolum, "dairesiz": a.dairesiz, "tarih": time.strftime("%Y-%m-%d"),
             "gecme_sarti": d["gecme_sarti"], "ozet": ozetle(kayitlar), "sorular": kayitlar}
    a.rapor.write_text(json.dumps(rapor, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    if a.parcalar:
        a.parcalar.write_text(json.dumps(parcalar, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rapor["ozet"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
