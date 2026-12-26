"""Hukuk icin egitilmis E5-small agirliklarini, sunucunun kullandigi ONNX dosyasina yerlestirir. Ag kullanmaz, indirmez.

    python tools/e5_hukuk_kur.py <kaynak ONNX klasoru> <kaynak agirlik klasoru> <egitilmis agirlik klasoru> <cikti> [--pay 0.5]

Kaynak dosyadaki her agirlik, bayt dizisi (ya da devrigi) aranarak bulunur ve yerine ayni boyda yenisi yazilir: cizge, islem
sirasi ve dosya boyu degismez. --pay egitilmis modelin payidir; kalani kaynak modeldir. Ortalama alinmasinin sebebi olcumdur
(2026-12-25): yalniz egitilmis model gercek dosyalarda iyilesip gundelik dille anlatilan olaylarda geriledi, ortalama ikisini tasidi.
Yerine konamayan tek agirlik kalirsa dosya yazilmaz. "pooler" katmani ONNX dosyasinda yoktur ve kullanilmaz (metin vektoru
jeton vektorlerinin ortalamasidir), aranmaz.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np

TURLER = {"F32": np.float32, "F16": np.float16}


def agirliklar(dosya: Path) -> dict[str, np.ndarray]:
    """safetensors: 8 bayt baslik boyu, JSON baslik, ardisik ham veri. bf16 da okunur."""
    ham = np.memmap(dosya, np.uint8, "r")
    n = int.from_bytes(bytes(ham[:8]), "little")
    out = {}
    for ad, b in json.loads(bytes(ham[8:8 + n])).items():
        if ad == "__metadata__":
            continue
        bas, son = b["data_offsets"]
        v = ham[8 + n + bas:8 + n + son]
        if b["dtype"] == "BF16":
            x = (np.frombuffer(bytes(v), np.uint16).astype(np.uint32) << 16).view(np.float32)
        elif b["dtype"] in TURLER:
            x = np.frombuffer(bytes(v), TURLER[b["dtype"]]).astype(np.float32)
        else:
            continue  # konum sirasi gibi tam sayi tablolari egitilmez
        out[ad] = x.reshape(b["shape"])
    return out


def _bul(cizge: bytearray, aranan: bytes, bas: int = 0) -> int:
    """Ilk baytlariyla aranir, bulunan yerde tamami karsilastirilir: 470 MB icinde uzun dizi aramaktan cok daha hizli."""
    while (bas := cizge.find(aranan[:64], bas)) >= 0:
        if cizge[bas:bas + len(aranan)] == aranan:
            return bas
        bas += 1
    return -1


def yerlestir(cizge: bytearray, eski: dict[str, np.ndarray], yeni: dict[str, np.ndarray]) -> list[str]:
    """Bulunamayan ya da birden cok yerde bulunan agirliklarin adi; bos liste = hepsi yerinde."""
    kalan, isler = [], []
    for ad, e in eski.items():
        for cevir in (lambda x: x, lambda x: x.T):
            aranan = np.ascontiguousarray(cevir(e)).tobytes()
            yer = _bul(cizge, aranan)
            if yer >= 0:
                break
        if yer < 0 or _bul(cizge, aranan, yer + 1) >= 0 or yeni[ad].shape != e.shape:
            kalan.append(ad)
            continue
        isler.append((yer, np.ascontiguousarray(cevir(yeni[ad])).astype(np.float32).tobytes()))
    if not kalan:  # arama kaynak baytlarda yapilir, yazma en sona kalir
        for yer, b in isler:
            cizge[yer:yer + len(b)] = b
    return kalan


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("onnx", type=Path)
    a.add_argument("kaynak", type=Path)
    a.add_argument("egitilmis", type=Path)
    a.add_argument("cikti", type=Path)
    a.add_argument("--pay", type=float, default=0.5)
    s = a.parse_args()
    eski, yeni = agirliklar(s.kaynak / "model.safetensors"), agirliklar(s.egitilmis / "model.safetensors")
    if fark := set(eski) ^ set(yeni):
        print("iki modelin agirlik adlari tutmuyor:", sorted(fark)[:5])
        return 1
    eski = {ad: x for ad, x in eski.items() if not ad.startswith("pooler.")}
    karma = {ad: (1 - s.pay) * eski[ad] + s.pay * yeni[ad] for ad in eski}
    cizge = bytearray((s.onnx / "model.onnx").read_bytes())
    boy = len(cizge)
    if kalan := yerlestir(cizge, eski, karma):
        print(f"{len(kalan)}/{len(eski)} agirlik ONNX icinde tek yerde bulunamadi, dosya yazilmadi:", kalan[:8])
        return 1
    assert len(cizge) == boy
    s.cikti.mkdir(parents=True, exist_ok=True)
    (s.cikti / "model.onnx").write_bytes(cizge)
    shutil.copyfile(s.onnx / "tokenizer.json", s.cikti / "tokenizer.json")
    for ad in ("model.onnx", "tokenizer.json"):
        print(ad, (s.cikti / ad).stat().st_size, hashlib.sha256((s.cikti / ad).read_bytes()).hexdigest())
    return 0


if __name__ == "__main__":
    sys.exit(main())
