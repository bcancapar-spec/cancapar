"""Disaridan inen dosyalarin tek kaydi (tedarik.json): depo, tam commit, boyut, SHA-256, lisans. Ag kullanmaz."""
from __future__ import annotations

import json
from pathlib import Path

KAYNAKLAR: dict[str, dict] = json.loads(Path(__file__).with_name("tedarik.json").read_text(encoding="utf-8"))["kaynaklar"]


def manifest(ad: str) -> dict:
    """indir.py'nin bekledigi bicim: {"model"|"dataset": depo, "commit": ..., "dosyalar": [...]}."""
    k = KAYNAKLAR[ad]
    return {k["tur"]: k["depo"], "commit": k["commit"], "dosyalar": k["dosyalar"]}
