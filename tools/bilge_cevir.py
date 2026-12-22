"""BILGE-embedding-1B'yi OpenVINO int8 bicimine cevirir (olay aramasinin ikinci siralama modeli). Ag kullanmaz, indirmez.

Ayri bir ortam ister (sunucunun ortami bu paketleri tasimaz):
    uv venv <ortam klasoru>
    uv pip install --python <o ortam> torch transformers openvino nncf
    <o ortam>\\Scripts\\python.exe tools/bilge_cevir.py

Girdi: ~/.hukuk-mcp/modeller/bilge-embedding-1b-fe80faa (Hugging Face'te BILGEM-AI/Bilge-embedding-1B; kosullari kullanici kendi
hesabiyla kabul eder). Kaynak dosyalar sabit SHA-256 ile dogrulanir; modelin kendi kodu ancak ondan sonra calistirilir.
Cikti: ~/.hukuk-mcp/modeller/bilge-embedding-1b-fe80faa-int8 (int8.xml, int8.bin, tokenizer.json, donusum.json). Sunucu acarken
donusum.json'daki surum ve ozetleri denetler.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from datetime import date
from pathlib import Path

KOK = Path.home() / ".hukuk-mcp" / "modeller"
SURUM = "fe80faa4a8fbf0844916e9e6933da7984f9ec229"
KAYNAK = {
    "model.safetensors": "897be5643445420ac10cf152b6c812a54519e738225b186cfc45bba8881df27f",
    "modeling_llama_bidirect.py": "b60c0798118039bbcef5f54058703870d400c72eb99ba7244e0dbce6f46680d3",
    "config.json": "eac9d81ce33de8f19c68ef8b87f51f14399365ef82ab35e54832a5414b190a88",
    "tokenizer.json": "14c464852f93d493f7a0814a28c62f3fecedfcc987ee2e6a3714266fb72cff88",
}


def ozet(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while b := f.read(8 * 1024 * 1024):
            h.update(b)
    return h.hexdigest()


def kaynak_dogrula(dizin: Path, beklenen: dict[str, str] = KAYNAK) -> list[str]:
    """Eksik ya da ozeti tutmayan dosya adlari."""
    return [ad for ad, h in beklenen.items() if not (dizin / ad).is_file() or ozet(dizin / ad) != h]


def kunye_yaz(hedef: Path, dosyalar: list[str], paketler: dict[str, str]) -> None:
    kayit = {"model": "BILGEM-AI/Bilge-embedding-1B", "surum": SURUM, "tarih": date.today().isoformat(), "paketler": paketler,
             "dosyalar": {ad: ozet(hedef / ad) for ad in dosyalar}}
    (hedef / "donusum.json").write_text(json.dumps(kayit, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def cevir(kaynak: Path, hedef: Path) -> dict[str, str]:
    sys.modules["openvino_telemetry"] = None  # type: ignore[assignment]  # kullanim istatistigi gonderilmesin
    os.environ["HF_HUB_OFFLINE"] = "1"
    import nncf
    import openvino as ov
    import torch
    import transformers

    model = transformers.AutoModel.from_pretrained(str(kaynak), trust_remote_code=True, dtype=torch.float16,
                                                   low_cpu_mem_usage=True, attn_implementation="sdpa").eval()

    class Metin(torch.nn.Module):
        """Jeton vektorlerinin maske agirlikli ortalamasi, L2 normlu."""

        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, input_ids, attention_mask):
            h = self.m(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state.float()
            a = attention_mask[..., None].float()
            v = (h * a).sum(1) / a.sum(1)
            return v / v.norm(dim=1, keepdim=True)

    ornek = (torch.randint(5, 1000, (2, 16)), torch.ones(2, 16, dtype=torch.long))
    ornek[1][1, 10:] = 0
    parti, uzunluk = torch.export.Dim("parti", min=1, max=64), torch.export.Dim("uzunluk", min=2, max=2048)
    with torch.no_grad():
        ep = torch.export.export(Metin(model), ornek, dynamic_shapes=({0: parti, 1: uzunluk}, {0: parti, 1: uzunluk}), strict=False)
    ara = hedef / "tam.xml"  # int8'den once 16 bit yazilir: bellekte iki kopya tutulmaz
    ov.save_model(ov.convert_model(ep), ara, compress_to_fp16=True)
    del ep, model
    kucuk = nncf.compress_weights(ov.Core().read_model(ara), mode=nncf.CompressWeightsMode.INT8_ASYM)
    ov.save_model(kucuk, hedef / "int8.xml")
    del kucuk
    return {"torch": torch.__version__, "transformers": transformers.__version__, "openvino": ov.__version__, "nncf": nncf.__version__}


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--kaynak", type=Path, default=KOK / f"bilge-embedding-1b-{SURUM[:7]}")
    a.add_argument("--hedef", type=Path, default=KOK / f"bilge-embedding-1b-{SURUM[:7]}-int8")
    s = a.parse_args(argv)
    if bozuk := kaynak_dogrula(s.kaynak):
        print("Kaynak dosya eksik ya da ozeti tutmuyor: " + ", ".join(bozuk), file=sys.stderr)
        return 1
    if s.hedef.exists():
        print("Hedef zaten var; uzerine yazilmaz.", file=sys.stderr)
        return 1
    t, gecici = time.time(), s.hedef.with_name(s.hedef.name + ".yarim")
    shutil.rmtree(gecici, ignore_errors=True)
    gecici.mkdir(parents=True)
    paketler = cevir(s.kaynak, gecici)
    for ad in ("tam.xml", "tam.bin"):
        (gecici / ad).unlink(missing_ok=True)
    shutil.copyfile(s.kaynak / "tokenizer.json", gecici / "tokenizer.json")
    kunye_yaz(gecici, ["int8.xml", "int8.bin", "tokenizer.json"], paketler)
    gecici.rename(s.hedef)
    print(f"Tamam: int8.bin {(s.hedef / 'int8.bin').stat().st_size / 1e9:.2f} GB, {time.time() - t:.0f} sn")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
