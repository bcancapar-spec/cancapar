"""Anlam dizinini bu bilgisayarda kurar ya da kaldigi yerden surdurur (yayimlanan dizin dosyasi boyle uretilir). Ag kullanmaz.

    python tools/anlam_dizini_kur.py --model <ONNX klasoru> --ad <model kimligi> [--saat 6] [--blok 40]

Intel grafik birimi gerekir (islemcide gunler surer). Surec dusuk oncelikle calisir; en yeni kararlardan baslar. Yarida kesilirse
ayni komut kaldigi yerden surer ve yarim dizin de kullanilir. Ekrana yalniz sayi yazilir.
"""
from __future__ import annotations

import argparse
import ctypes
import dataclasses
import os
import sys
import time
from pathlib import Path

from hukuk_mcp import anlam_dizini, gomme
from hukuk_mcp.config import Settings

JETON = 256  # olcum bu boyla yapildi; olay bolumunun basi


class TopluKodlayici:
    """Cok sayida metin icin: ortalama alma islemi modelin icinde, istekler kuyrukta (biri hesaplanirken oteki hazirlanir),
    yakin boydaki metinler ayni partide. Sonuc gomme.OvKodlayici ile aynidir; yalniz dizin kurarken kullanilir."""

    def __init__(self, dizin: Path, bilgi: gomme.ModelBilgisi, parti: int, kuyruk: int) -> None:
        import numpy as np
        import openvino.opset13 as op

        ov = gomme.openvino_ac()
        m = ov.Core().read_model(str(dizin / "model.onnx"))
        h, girdi = m.outputs[0].get_node().input_value(0), {x.get_any_name(): x.get_node() for x in m.inputs}
        k, bir = op.unsqueeze(op.convert(girdi["attention_mask"], "f32"), op.constant(2, np.int64)), op.constant(1, np.int64)
        v = op.divide(op.reduce_sum(op.multiply(h, k), bir), op.reduce_sum(k, bir))
        c = ov.Core().compile_model(ov.Model([v], m.get_parameters(), "havuzlu"), "GPU",
                                    {"PERFORMANCE_HINT": "THROUGHPUT", "CACHE_DIR": str(gomme.GRAFIK_ONBELLEGI)})
        self._np, self._adlar, self.parti = np, [i.any_name for i in c.inputs], parti
        self._kuyruk, self._tk = ov.AsyncInferQueue(c, kuyruk), gomme._jetonlayici(dizin, bilgi, 64)
        self._kuyruk.set_callback(self._al)
        self._onek, self.kimlik, self.boyut = bilgi.belge_oneki, f"{bilgi.ad}@{bilgi.surum[:7]}", bilgi.boyut

    def _al(self, istek, yer) -> None:
        cikti, satirlar = yer
        cikti[satirlar] = istek.get_output_tensor(0).data[:len(satirlar)]

    def kodla(self, metinler, tur):
        np = self._np
        if tur != "belge":
            raise ValueError("yalniz belge kodlanir")
        cikti = np.zeros((len(metinler), self.boyut), np.float32)
        sira = sorted(range(len(metinler)), key=lambda i: len(metinler[i]))
        for i in range(0, len(sira), self.parti):
            yer = sira[i:i + self.parti]
            enc = self._tk.encode_batch([self._onek + " ".join(metinler[j].split()) for j in yer])
            ids = np.array([e.ids for e in enc], np.int64)
            deger = {"input_ids": ids, "attention_mask": np.array([e.attention_mask for e in enc], np.int64)}
            self._kuyruk.start_async({n: deger.get(n, np.zeros_like(ids)) for n in self._adlar}, (cikti, yer))
        self._kuyruk.wait_all()
        return cikti / np.maximum(np.linalg.norm(cikti, axis=1, keepdims=True), 1e-12)


def dusuk_oncelik() -> None:
    if os.name == "nt":
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # normalin alti
    else:
        os.nice(10)


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--model", type=Path, required=True)
    a.add_argument("--ad", required=True)
    a.add_argument("--saat", type=float)
    a.add_argument("--blok", type=int)
    a.add_argument("--parti", type=int, default=128)
    a.add_argument("--kuyruk", type=int, default=2)
    s = a.parse_args()
    dusuk_oncelik()
    ayar = Settings.from_env()
    ad, _, surum = s.ad.partition("@")
    bilgi = dataclasses.replace(gomme.E5_SMALL, ad=ad, surum=surum, dosyalar={}, azami_jeton=JETON)
    k = TopluKodlayici(s.model, bilgi, s.parti, s.kuyruk)
    t = time.monotonic()
    r = anlam_dizini.kur(ayar.veriseti_dir, ayar.veriseti_db, k, en_cok_blok=s.blok, sure_sn=s.saat and s.saat * 3600,
                         log=lambda x: print(x, flush=True))
    print(r, f"{r['eklenen'] / max(1e-9, time.monotonic() - t):.0f} vektor/sn", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
