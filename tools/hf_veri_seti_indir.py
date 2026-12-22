#!/usr/bin/env python3
"""HF veri setini docs/hf-manifest-mrfg.json'daki SABIT commit'ten indirir; her dosyayi boyut + sha256 ile denetler.

Kullanim (kullanicinin acik onayiyla; CLAUDE.md kural 1):
    python tools/hf_veri_seti_indir.py                       # ~/.hukuk-mcp/veriseti altina, kucuk dosyadan baslayarak
    python tools/hf_veri_seti_indir.py D:/veriseti --yalniz aym_norm

Kurallar:
  - Yalniz https; yalniz huggingface.co / hf.co alan adlari. Yonlendirmenin HER adimi ayrica denetlenir; kullanici bilgisi
    ya da 443 disi port reddedilir.
  - Token / kimlik bilgisi gonderilmez. Veri seti erisim izni istiyorsa (401/403) durulur ve bildirilir.
  - 401 / 403 / 429 / beklenmeyen yanit: o anda DURULUR, baska istek gitmez; yeniden deneme yok.
  - Dosyalar sirayla (tek baglanti) indirilir. Yarim kalan `.part` dosyasindan devam edilir (Range); sunucu Range
    desteklemezse bastan yazilir. Hash tutmazsa parca silinir, son dosya olusmaz.
Cikis kodu 0 = tum dosyalar eslesti.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import httpx

MANIFEST = Path(__file__).resolve().parent.parent / "docs" / "hf-manifest-mrfg.json"
VARSAYILAN_HEDEF = Path.home() / ".hukuk-mcp" / "veriseti"
UA = "hukuk-mcp-veriseti/0.1 (yerel, kisisel kullanim)"
ENGEL_KODLARI = {401, 403, 429}
YONLENDIRME_KODLARI = {301, 302, 303, 307, 308}
AZAMI_YONLENDIRME = 5
PARCA = 1024 * 1024


def izinli(url: httpx.URL) -> bool:
    host = (url.host or "").lower()
    alan_uygun = host in ("huggingface.co", "hf.co") or host.endswith((".huggingface.co", ".hf.co"))
    return url.scheme == "https" and alan_uygun and not url.userinfo and url.port in (None, 443)


def kaynak_url(manifest: dict, yol: str) -> str:
    return f"https://huggingface.co/datasets/{manifest['dataset']}/resolve/{manifest['commit']}/{yol}"


def sha256_dosya(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while b := f.read(8 * PARCA):
            h.update(b)
    return h.hexdigest()


class Durus(Exception):
    """Calisma burada durur; sebep kullaniciya yazilir."""


def _guvenli_yol(kok: Path, yol: str) -> Path:
    p = (kok / yol).resolve()
    if not p.is_relative_to(kok.resolve()):
        raise Durus(f"manifest yolu hedef klasorun disina cikiyor: {yol}")
    return p


def _parca_indir(client: httpx.Client, url: str, parca: Path, beklenen: int) -> None:
    """`parca` dosyasini `beklenen` bayta tamamlamaya calisir. Engel/izinsiz yonlendirmede Durus atar."""
    bas = parca.stat().st_size if parca.exists() else 0
    if bas >= beklenen:
        bas = 0
    hedef = httpx.URL(url)
    for _ in range(AZAMI_YONLENDIRME + 1):
        basliklar = {"User-Agent": UA, "Accept": "*/*"}
        if bas:
            basliklar["Range"] = f"bytes={bas}-"
        with client.stream("GET", hedef, headers=basliklar, follow_redirects=False) as r:
            if r.status_code in YONLENDIRME_KODLARI:
                sonraki = r.url.join(r.headers.get("Location", ""))
                if not izinli(sonraki):
                    raise Durus(f"izinsiz yonlendirme hedefi ({sonraki.scheme}://{sonraki.host}); istek gonderilmedi")
                hedef = sonraki
                continue
            if r.status_code in ENGEL_KODLARI:
                raise Durus(f"HTTP {r.status_code}: kaynak erisimi reddetti ya da hiz siniri; durduruldu, yeniden denenmedi")
            if r.status_code == 206 and bas:
                kip = "ab"
            elif r.status_code == 200:
                kip, bas = "wb", 0
            else:
                raise Durus(f"beklenmeyen yanit HTTP {r.status_code}; durduruldu")
            yazilan = bas
            with parca.open(kip) as f:
                for blok in r.iter_bytes(PARCA):
                    f.write(blok)
                    yazilan += len(blok)
                    if yazilan > beklenen:
                        return  # fazla bayt: akis kesilir; cagiran boyut denetiminde parcayi siler
            return
    raise Durus("cok fazla yonlendirme; durduruldu")


def indir(manifest: dict, hedef: Path, client: httpx.Client, log=print, yalniz: str | None = None) -> dict:
    out: dict = {"eslesen": [], "boyut_farkli": [], "hash_farkli": [], "durdu": False, "sebep": ""}
    hedef.mkdir(parents=True, exist_ok=True)
    dosyalar = sorted(manifest["dosyalar"], key=lambda f: f["size"])
    if yalniz:
        dosyalar = [f for f in dosyalar if yalniz in f["path"]]
    try:
        for f in dosyalar:
            son = _guvenli_yol(hedef, f["path"])
            son.parent.mkdir(parents=True, exist_ok=True)
            if son.is_file() and son.stat().st_size == f["size"] and sha256_dosya(son) == f["sha256"]:
                out["eslesen"].append(f["path"])
                log(f"hazir        {f['path']}")
                continue
            parca = son.with_name(son.name + ".part")
            t0 = time.monotonic()
            _parca_indir(client, kaynak_url(manifest, f["path"]), parca, f["size"])
            boyut = parca.stat().st_size
            if boyut > f["size"]:
                parca.unlink()
                out["boyut_farkli"].append(f["path"])
                log(f"BOYUT FAZLA  {f['path']}")
                continue
            if boyut < f["size"]:
                raise Durus(f"{f['path']} eksik indi ({boyut}/{f['size']} bayt); yeniden calistirinca kaldigi yerden surer")
            if sha256_dosya(parca) != f["sha256"]:
                parca.unlink()
                out["hash_farkli"].append(f["path"])
                log(f"HASH FARKLI  {f['path']}")
                continue
            os.replace(parca, son)
            out["eslesen"].append(f["path"])
            sure = max(time.monotonic() - t0, 1e-6)
            log(f"indi         {f['path']} ({f['size'] / 1048576:.0f} MB, {f['size'] / 1048576 / sure:.1f} MB/sn)")
    except Durus as e:
        out["durdu"], out["sebep"] = True, str(e)
        log(f"DURDU: {e}")
    except httpx.HTTPError as e:
        out["durdu"], out["sebep"] = True, f"ag hatasi ({type(e).__name__}); yeniden calistirinca kaldigi yerden surer"
        log(f"DURDU: {out['sebep']}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hedef", nargs="?", type=Path, default=VARSAYILAN_HEDEF)
    ap.add_argument("--yalniz", help="yalniz yolunda bu metin gecen dosyalar")
    a = ap.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    with httpx.Client(timeout=httpx.Timeout(120.0, connect=20.0), verify=True, trust_env=False) as c:
        r = indir(manifest, a.hedef, c, yalniz=a.yalniz)
    toplam = len([f for f in manifest["dosyalar"] if not a.yalniz or a.yalniz in f["path"]])
    print(f"\nOZET: {len(r['eslesen'])}/{toplam} eslesti; boyut_farkli={len(r['boyut_farkli'])} "
          f"hash_farkli={len(r['hash_farkli'])} durdu={r['durdu']} {r['sebep']}")
    return 0 if len(r["eslesen"]) == toplam else 1


if __name__ == "__main__":
    sys.exit(main())
