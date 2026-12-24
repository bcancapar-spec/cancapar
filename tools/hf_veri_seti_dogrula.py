#!/usr/bin/env python3
"""Indirilen HF veri seti dosyalarini src/hukuk_mcp/arsiv_dosyalari.json ile karsilastirir (boyut + sha256).

Kullanim:
    python tools/hf_veri_seti_dogrula.py <indirilen_klasor>
    python tools/hf_veri_seti_dogrula.py <indirilen_klasor> --yalniz-boyut     # hizli on kontrol

<indirilen_klasor>, icinde data/yargitay/... yapisi olan koktur (huggingface-cli download ile --local-dir verdiginiz klasor).
Cikis kodu 0 = hepsi eslesti; 1 = eksik/farkli dosya var.
Not: eslesme dosyanin HF'dekiyle AYNI oldugunu gosterir; icerigin resmi kaynakla uyumunu GOSTERMEZ
(bunun icin 20 rastgele kararin Bedesten metniyle karsilastirilmasi gerekir, bkz. docs/TASARIM.md 11.2).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

MANIFEST = Path(__file__).resolve().parent.parent / "src" / "hukuk_mcp" / "arsiv_dosyalari.json"


def sha256_file(p: Path, chunk: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def verify(root: Path, manifest: dict, size_only: bool = False, log=print) -> dict:
    out = {"eslesen": [], "eksik": [], "boyut_farkli": [], "hash_farkli": []}
    for f in manifest["dosyalar"]:
        p = root / f["path"]
        if not p.is_file():
            out["eksik"].append(f["path"])
            log(f"EKSIK        {f['path']}")
            continue
        if p.stat().st_size != f["size"]:
            out["boyut_farkli"].append(f["path"])
            log(f"BOYUT FARKLI {f['path']} ({p.stat().st_size} != {f['size']})")
            continue
        if not size_only and sha256_file(p) != f["sha256"]:
            out["hash_farkli"].append(f["path"])
            log(f"HASH FARKLI  {f['path']}")
            continue
        out["eslesen"].append(f["path"])
        log(f"tamam        {f['path']}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("klasor", type=Path)
    ap.add_argument("--yalniz-boyut", action="store_true")
    a = ap.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    r = verify(a.klasor, manifest, a.yalniz_boyut)
    n = manifest["dosya_sayisi"]
    print(f"\nOZET: {len(r['eslesen'])}/{n} eslesti; eksik={len(r['eksik'])} boyut_farkli={len(r['boyut_farkli'])} hash_farkli={len(r['hash_farkli'])}")
    return 0 if len(r["eslesen"]) == n else 1


if __name__ == "__main__":
    sys.exit(main())
