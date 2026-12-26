"""tools/e5_hukuk_kur.py: egitilmis agirliklar ONNX dosyasina ayni yere yazilir; biri bile yerine konamazsa dosya yazilmaz."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ARAC = Path(__file__).parents[1] / "tools" / "e5_hukuk_kur.py"


def _st(yol: Path, a: dict) -> None:
    bas, veri = {}, b""
    for ad, x in a.items():
        tur, b = ("F16", x.astype(np.float16).tobytes()) if ad.startswith("yari.") else ("F32", x.astype(np.float32).tobytes())
        bas[ad] = {"dtype": tur, "shape": list(x.shape), "data_offsets": [len(veri), len(veri) + len(b)]}
        veri += b
    h = json.dumps(bas).encode()
    yol.mkdir(parents=True)
    (yol / "model.safetensors").write_bytes(len(h).to_bytes(8, "little") + h + veri)


def _kur(tmp_path: Path, cizge: bytes, eski: dict, yeni: dict, *ek: str) -> tuple[int, str, Path]:
    (tmp_path / "onnx").mkdir()
    (tmp_path / "onnx" / "model.onnx").write_bytes(cizge)
    (tmp_path / "onnx" / "tokenizer.json").write_text("{}", encoding="utf-8")
    _st(tmp_path / "eski", eski)
    _st(tmp_path / "yeni", yeni)
    c = tmp_path / "cikti"
    r = subprocess.run([sys.executable, "-X", "utf8", str(ARAC), *map(str, (tmp_path / "onnx", tmp_path / "eski", tmp_path / "yeni", c)), *ek],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    return r.returncode, r.stdout + r.stderr, c / "model.onnx"


def test_agirliklar_duz_ve_devrik_yerine_yazilir_gerisi_degismez(tmp_path):
    u = np.random.default_rng(1)
    a, b = u.normal(size=(6, 9)).astype(np.float32), u.normal(size=(40,)).astype(np.float32)
    a2, b2 = a + 1, b * 3
    cizge = b"BAS" + a.T.tobytes() + b"ORTA" + b.tobytes() + b"SON"
    kod, cikti, dosya = _kur(tmp_path, cizge, {"kat.a": a, "kat.b": b, "pooler.dense.weight": b}, {"kat.a": a2, "kat.b": b2, "pooler.dense.weight": b})
    assert kod == 0, cikti
    ka, kb = (0.5 * a + 0.5 * a2).astype(np.float32), (0.5 * b + 0.5 * b2).astype(np.float32)
    assert dosya.read_bytes() == b"BAS" + ka.T.tobytes() + b"ORTA" + kb.tobytes() + b"SON"


def test_bulunamayan_ya_da_iki_yerde_olan_agirlikta_dosya_yazilmaz(tmp_path):
    a, b = np.arange(1, 40, dtype=np.float32), np.arange(50, 90, dtype=np.float32)
    for i, cizge in enumerate((a.tobytes(), a.tobytes() + b.tobytes() + b.tobytes())):
        k = tmp_path / str(i)
        k.mkdir()
        kod, cikti, dosya = _kur(k, cizge, {"a": a, "b": b}, {"a": a + 1, "b": b + 1})
        assert kod == 1 and "b" in cikti and not dosya.exists()
