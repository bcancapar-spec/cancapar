#!/usr/bin/env python3
"""S10 gercek test: veri setinden rastgele kararlari Bedesten'den cekip karsilastirir (TASARIM 11.2, 17.1 kural 3).

Kullanim (kullanicinin acik onayiyla; CLAUDE.md kural 1):
    python tools/veriseti_karsilastir.py                  # 10 Yargitay + 5 Danistay + 5 emsal, 6 sn aralik
    python tools/veriseti_karsilastir.py --aralik 8 --tohum 42

Her karar icin: Bedesten bu kimlikle belge donduruyor mu; belge basindaki esas/karar numaralari veri setindeki kunyeyle
ayni mi (kopru olcutu); ham baytin sha256'si veri setindeki raw_sha256 ile ayni mi; metin benzerligi; boyutlar (S11).
Kopru yalniz ornegin TAMAMI bulunur, her satirin kimligi kanitlanir ve hicbir satir celismezse acilir
(rapor: HUKUK_MCP_HOME/veriseti_kopru.json). Kimlik kaniti (olcut 2): belge basindaki esas/karar veri setiyle eslesti
YA DA ham baytin sha256'si veri setindeki raw_sha256 ile ayni (emsal/BAM metinleri numarayi maskeleyebilir).
Olcut 1 (yalniz kunye eslesmesi) 2026-12-18 ilk kosuda maskeli bir BAM karari yuzunden gecmedi; ayni satirlar
`--yeniden-degerlendir` ile ag kullanmadan olcut 2'ye gore yeniden degerlendirilir.
429 / 403 / captcha gelirse HEMEN durulur; yeniden deneme yok. Rapora karar metni yazilmaz.
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import difflib
import hashlib
import json
import os
import re
import statistics
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

from hukuk_mcp.config import Settings
from hukuk_mcp.convert import to_markdown
from hukuk_mcp.errors import Bulunamadi, HardStop, UpstreamError
from hukuk_mcp.normalize import tr_lower
from hukuk_mcp.ratelimit import RateLimited
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.verify import kimlik_capraz_kontrol
from hukuk_mcp.veriseti import SABIT_COMMIT, Veriseti, VerisetiHatasi

VARSAYILAN_DAGILIM = {"yargitay": 10, "danistay": 5, "emsal": 5}
VARSAYILAN_ARALIK_SN = 6.0
OLCUT_SURUMU = 2
OLCUT = ("kimlik kaniti = belge basindaki esas/karar eslesti VEYA ham bayt sha256 veri setiyle esit; celisen satir yok; "
         "tum ornek bulundu; n >= 20")  # probe 2026-12-18: 3,6 sn aralikla ~24 istekten sonra 429 geldi


def _kelimeler(s: str) -> list[str]:
    return re.findall(r"\w+", tr_lower(s))[:3000]


def benzerlik(a: str, b: str) -> float:
    """Kelime dizisi benzerligi (0-1). Yaklasik bir olcudur; teyit icin kullanilmaz."""
    return round(difflib.SequenceMatcher(None, _kelimeler(a), _kelimeler(b), autojunk=False).ratio(), 3)


class _Parquet:
    def __init__(self, kok: Path):
        import pyarrow.parquet as pq  # istege bagli bagimlilik

        self._pq, self._kok, self._acik = pq, Path(kok), {}

    def satir(self, o: dict) -> dict:
        pf = self._acik.get(o["dosya"])
        if pf is None:
            pf = self._acik[o["dosya"]] = self._pq.ParquetFile(self._kok / o["dosya"])
        t = pf.read_row_group(o["satir_grubu"], columns=["document_id", "text", "raw_sha256"])
        s = t.slice(o["satir"], 1).to_pylist()[0]
        if str(s["document_id"]) != o["document_id"]:
            raise VerisetiHatasi("dizin konumu parquet satiriyla uyusmuyor; dizini yeniden kurun")
        return s


async def karsilastir(v: Veriseti, kok: Path, client: BedestenClient, dagilim: dict[str, int], *, tohum: int,
                      log=print, aralik_sn: float | None = None) -> dict:
    ornek = v.ornekle(dagilim, tohum)
    pq = _Parquet(kok)
    satirlar: list[dict] = []
    durdu, sebep = False, ""
    for o in ornek:
        ds = pq.satir(o)
        s = {"document_id": o["document_id"], "alt_kume": o["alt_kume"], "esas_no": o["esas_no"], "karar_no": o["karar_no"],
             "bulundu": False, "kimlik": None, "hash_esit": False, "benzerlik": None,
             "ham_bayt": None, "md_karakter": None, "zlib_bayt": None, "veriseti_karakter": len(ds["text"] or "")}
        try:
            raw = await client.fetch_document(o["document_id"])
        except Bulunamadi:
            satirlar.append(s)
            log(f"YOK          {o['alt_kume']:9} {o['document_id']}")
            continue
        except (RateLimited, HardStop) as e:
            durdu, sebep = True, f"{'429 hiz siniri' if isinstance(e, RateLimited) else 'sert durus'}: durduruldu, yeniden denenmedi"
            log(f"DURDU: {sebep}")
            break
        except UpstreamError as e:
            durdu, sebep = True, f"upstream hatasi (HTTP {e.status}); durduruldu"
            log(f"DURDU: {sebep}")
            break
        md = await to_markdown(raw.content, raw.mime)
        s.update(bulundu=True, kimlik=kimlik_capraz_kontrol(md, o["esas_no"], o["karar_no"])["durum"],
                 hash_esit=("sha256:" + hashlib.sha256(raw.content).hexdigest()) == ds["raw_sha256"],
                 benzerlik=benzerlik(md, ds["text"] or ""), ham_bayt=len(raw.content), md_karakter=len(md),
                 zlib_bayt=len(zlib.compress(raw.content, 9)))
        satirlar.append(s)
        log(f"{s['kimlik']:12} {o['alt_kume']:9} {o['document_id']} hash_esit={s['hash_esit']} benzerlik={s['benzerlik']}")
    bulunan = [s for s in satirlar if s["bulundu"]]
    benz = [s["benzerlik"] for s in bulunan]

    def ort(alan: str, bolen: int = 1024) -> float | None:
        d = [s[alan] for s in bulunan if s[alan] is not None]
        return round(statistics.fmean(d) / bolen, 1) if d else None

    return yeniden_degerlendir({
        "commit": SABIT_COMMIT, "tarih": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tohum": tohum,
        "aralik_sn": aralik_sn, "dagilim": dagilim, "n": len(ornek), "islenen": len(satirlar), "bulundu": len(bulunan),
        "hash_esit": sum(1 for s in bulunan if s["hash_esit"]),
        "benzerlik": {"min": min(benz) if benz else None, "medyan": statistics.median(benz) if benz else None},
        "boyut_ortalama": {"ham_kb": ort("ham_bayt"), "md_kb": ort("md_karakter"), "zlib_kb": ort("zlib_bayt"),
                           "veriseti_kb": round(statistics.fmean([s["veriseti_karakter"] for s in satirlar]) / 1024, 1)
                           if satirlar else None},
        "satirlar": satirlar, "durdu": durdu, "sebep": sebep,
    })


def yeniden_degerlendir(rapor: dict) -> dict:
    """Kopru olcutunu (OLCUT) satirlardan hesaplar; ag kullanmaz. Satir olcumleri degismez, yalniz ozet ve kanit alani."""
    satirlar = []
    for s in rapor["satirlar"]:
        if not s.get("bulundu") or s.get("kimlik") == "celisti":
            kanit = None
        elif s.get("kimlik") == "eslesti":
            kanit = "kunye"
        elif s.get("hash_esit"):
            kanit = "ham_bayt"
        else:
            kanit = None
        satirlar.append(s | {"kimlik_kaniti": kanit})
    n = int(rapor.get("n") or 0)
    bulundu = sum(1 for s in satirlar if s.get("bulundu"))
    kanitli = sum(1 for s in satirlar if s["kimlik_kaniti"])
    celisen = sum(1 for s in satirlar if s.get("kimlik") == "celisti")
    out = dict(rapor) | {
        "satirlar": satirlar, "kunye_uyumlu": sum(1 for s in satirlar if s.get("kimlik") == "eslesti"),
        "kimlik_kanitli": kanitli, "kimlik_celisen": celisen, "olcut_surumu": OLCUT_SURUMU, "olcut": OLCUT,
        "gecti": (not rapor.get("durdu") and n > 0 and len(satirlar) == n and bulundu == n and kanitli == n and celisen == 0),
    }
    return out


def rapor_yaz(rapor: dict, yol: Path) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_name(yol.name + ".tmp")
    gecici.write_text(json.dumps(rapor, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(gecici, yol)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kok", type=Path, default=None, help="veri seti klasoru (varsayilan HUKUK_VERISETI_DIR)")
    ap.add_argument("--aralik", type=float, default=VARSAYILAN_ARALIK_SN, help="istekler arasi sn")
    ap.add_argument("--tohum", type=int, default=None)
    ap.add_argument("--yeniden-degerlendir", action="store_true",
                    help="var olan raporu ag kullanmadan guncel olcute gore yeniden degerlendirir")
    for alt, n in VARSAYILAN_DAGILIM.items():
        ap.add_argument(f"--n-{alt}", type=int, default=n)
    a = ap.parse_args(argv)
    ayar = Settings.from_env()
    if a.yeniden_degerlendir:
        eski = json.loads(ayar.kopru_path.read_text(encoding="utf-8"))
        r = yeniden_degerlendir(eski) | {"yeniden_degerlendirme": {
            "tarih": datetime.now(timezone.utc).isoformat(timespec="seconds"), "onceki_olcut_surumu": eski.get("olcut_surumu", 1),
            "onceki_gecti": eski.get("gecti"), "not": "satir olcumleri ayni kosudan; yeni istek gonderilmedi"}}
        rapor_yaz(r, ayar.kopru_path)
        print(f"OZET (yeniden): n={r['n']} kimlik_kanitli={r['kimlik_kanitli']} celisen={r['kimlik_celisen']} gecti={r['gecti']}")
        return 0 if r["gecti"] else 1
    kok = a.kok or ayar.veriseti_dir or (Path.home() / ".hukuk-mcp" / "veriseti")
    ayar = dataclasses.replace(ayar, veriseti_dir=kok, rate_refill_s=max(a.aralik, 3.5), rate_capacity=1, retries=0)
    v, sebep = Veriseti.ac(kok, ayar.veriseti_db, ayar.kopru_path)
    if v is None:
        print(f"Veri seti acilamadi: {sebep}")
        return 1
    tohum = a.tohum if a.tohum is not None else int(time.time())
    dagilim = {alt: getattr(a, f"n_{alt}") for alt in VARSAYILAN_DAGILIM}

    async def calis():
        client = BedestenClient(ayar)
        try:
            return await karsilastir(v, kok, client, dagilim, tohum=tohum, aralik_sn=ayar.rate_refill_s)
        finally:
            kapat = getattr(client, "aclose", None)
            if kapat:
                await kapat()

    r = asyncio.run(calis())
    v.close()
    rapor_yaz(r, ayar.kopru_path)
    print(f"\nOZET: n={r['n']} bulundu={r['bulundu']} kunye_uyumlu={r['kunye_uyumlu']} kimlik_kanitli={r['kimlik_kanitli']} "
          f"celisen={r['kimlik_celisen']} hash_esit={r['hash_esit']} "
          f"benzerlik={r['benzerlik']} gecti={r['gecti']} durdu={r['durdu']} {r['sebep']}\nRapor: {ayar.kopru_path}")
    return 0 if r["gecti"] else 1


if __name__ == "__main__":
    sys.exit(main())
