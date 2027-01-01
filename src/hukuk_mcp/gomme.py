"""Anlamsal getirme katmani (TASARIM S14): yerel gomme modeliyle karar parcalarinin vektorleri ve kosinus arama.

- Bu modul modeli INDIRMEZ (15.5). Kucuk model yalniz kullanici arsivi kurmasini isteyince, sabit surumle iner (arsiv_kur.py); kodlayici acilmadan once her
  dosya SHA-256 ile dogrulanir, tutmazsa kodlayici acilmaz.
- Yalniz karari veren dairenin gorusunu tasiyan bolumler kodlanir (gerekce, sonuc, basliksiz govde); taraf iddiasi,
  alt mahkeme gorusu ve karsi oy kodlanmaz (parca.py).
- Vektorler ayri bir SQLite dosyasinda durur; anahtar (kodlayici kimligi, PARCA_SURUMU, GOMME_SURUMU). Belgenin
  md_sha256'si degisirse parcalari yeniden kodlanir; depoda olmayan belgenin vektoru silinir.
- Anlamsal yakinlik teyit degildir: sonuc yalniz aday listesidir, alinti dogrulamasi Bedesten metniyle yapilir.
- numpy, onnxruntime ve tokenizers istege bagli bagimliliktir; yalniz kullanilinca yuklenir.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Protocol, Sequence

from . import tedarik
from .parca import PARCA_SURUMU, parcala

log = logging.getLogger("hukuk_mcp")

GOMME_SURUMU = 1
MODELLER = Path.home() / ".hukuk-mcp" / "modeller"
GRAFIK_ONBELLEGI = MODELLER / "ov-onbellek"  # derlenmis cekirdekler; silinirse yeniden olusur
MAHKEME_PARCALARI = frozenset({"gerekce", "sonuc", "govde"})
PARCA_BOYU = 1500


@dataclass(frozen=True)
class ModelBilgisi:
    ad: str
    surum: str  # kaynak deposundaki sabit commit
    boyut: int
    dosyalar: dict = field(hash=False)  # dosya adi -> sha256
    sorgu_oneki: str
    belge_oneki: str
    azami_jeton: int = 512
    dolgu: tuple[int, str] = (1, "<pad>")  # XLM-R sozlugu


# Kullanici onayi 2026-12-19: huggingface.co/intfloat/multilingual-e5-small, MIT, onnx/ dosyalari.
E5_SMALL = ModelBilgisi(
    ad="multilingual-e5-small", surum="614241f622f53c4eeff9890bdc4f31cfecc418b3", boyut=384,
    dosyalar={"model.onnx": "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
              "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"},
    sorgu_oneki="query: ", belge_oneki="passage: ")
# E5_SMALL'un yalniz acik karar arsiviyle egitilmis hali: once ayni kararin olay-gerekce ciftleri, sonra emsal ciftleri (bir kararin
# olayi -> o kararda dayanilan emsal). Egitilmis agirlik 0,7, kaynak model 0,3 payla birlestirildi (tools/e5_hukuk_kur.py --pay 0.7).
# Kullanicinin kendi dosyalari egitimde yoktur, yalniz olcumde kullanildi: dilekcelerde dayanilan 294 karar, 3386 karar icinde ilk
# 10'da %42 yerine %51, ilk 60'ta %58 yerine %70 (2026-12-25).
E5_HUKUK = ModelBilgisi(
    ad="cancapar-e5-hukuk", surum="v1", boyut=384,
    dosyalar={"model.onnx": "8330e6572e9803ab27daa3641e4f8b0070d3b92f128f959b7a86462ee40ffcbd",
              "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"},
    sorgu_oneki="query: ", belge_oneki="passage: ")
ILK_MODELLER = (E5_HUKUK, E5_SMALL)  # tercih sirasi

# Kullanici onayi 2026-12-22: huggingface.co/BILGEM-AI/Bilge-embedding-1B (Tubitak Bilge Community License; kosullari kullanici
# kendi hesabiyla kabul etti). tools/bilge_cevir.py ile int8 OpenVINO bicimine cevrildi; cevrilmis hali lisansin izniyle
# (bolum 1, 2 ve 6) Hugging Face'te Cancapar/cancapar deposundan iner (arsiv_kur).
BILGE_1B = ModelBilgisi(
    ad="bilge-embedding-1b", surum="fe80faa4a8fbf0844916e9e6933da7984f9ec229", boyut=2048,
    dosyalar={"tokenizer.json": "14c464852f93d493f7a0814a28c62f3fecedfcc987ee2e6a3714266fb72cff88"},
    sorgu_oneki="Yönerge: Bir soru verildiğinde, soruyu yanıtlayan pasajları getirin\nSorgu: ", belge_oneki="",
    dolgu=(2, "<|pad|>"))
BILGE_DOSYASI, DONUSUM = "int8.xml", "donusum.json"
DONUSUM_DOSYALARI = ("int8.xml", "int8.bin", "tokenizer.json")  # ucunun de ozeti yazili olmali


class GommeHatasi(RuntimeError):
    pass


class GrafikBirimiYok(RuntimeError):
    """OpenVINO'nun kullanabilecegi grafik birimi yok."""


class Kodlayici(Protocol):
    kimlik: str
    boyut: int

    def kodla(self, metinler: Sequence[str], tur: str) -> Any:
        """tur: 'sorgu' | 'belge'. Donus: (n, boyut) float32, satirlari L2-normlu."""
        ...


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while b := f.read(8 * 1024 * 1024):
            h.update(b)
    return h.hexdigest()


def model_dogrula(dizin: Path | str, bilgi: ModelBilgisi) -> None:
    for ad, beklenen in bilgi.dosyalar.items():
        p = Path(dizin) / ad
        if not p.is_file():
            raise GommeHatasi(f"model dosyasi yok: {ad}. Model sunucu tarafindan indirilmez; kurulum icin README.")
        if _sha256(p) != beklenen:
            raise GommeHatasi(f"model dosyasinin hash'i tutmuyor: {ad}. Dosya kullanilmadi.")


def model_tani(dizin: Path | str) -> ModelBilgisi:
    """Klasordeki modeli dosya ozetlerinden tanir. Taninmayan dosya kullanilmaz."""
    ozet = {ad: _sha256(p) for ad in ("model.onnx", "tokenizer.json") if (p := Path(dizin) / ad).is_file()}
    if len(ozet) < 2:
        raise GommeHatasi("model dosyasi yok. Model sunucu tarafindan indirilmez; kurulum icin README.")
    for b in ILK_MODELLER:
        if b.dosyalar == ozet:
            return b
    raise GommeHatasi("model dosyalari taninmadi (hash tutmuyor). Dosya kullanilmadi.")


def donusum_dogrula(dizin: Path | str, bilgi: ModelBilgisi) -> str:
    """donusum.json'daki kaynak surum ve ozetler dosyalari tutuyor mu. Kayit dosyalarla ayni klasorde durdugundan tek basina kaynagi
    ispatlamaz; donus degeri bunu soyler: "yayimlanan" (agirliklar tedarik.json'daki ozetle ayni) ya da "yerel_cevirme"."""
    p = Path(dizin) / DONUSUM
    if not p.is_file():
        raise GommeHatasi(f"{DONUSUM} yok: model tools/bilge_cevir.py ile cevrilmemis.")
    k = json.loads(p.read_text(encoding="utf-8"))
    if k.get("surum") != bilgi.surum:
        raise GommeHatasi("cevrilen modelin kaynak surumu tutmuyor. Dosya kullanilmadi.")
    ozet = k.get("dosyalar") or {}
    if eksik := [ad for ad in DONUSUM_DOSYALARI if ad not in ozet]:
        raise GommeHatasi(f"{DONUSUM} eksik, ozeti yazilmamis dosya: {', '.join(eksik)}. Model kullanilmadi.")
    for ad, beklenen in ozet.items():
        if not (Path(dizin) / ad).is_file() or _sha256(Path(dizin) / ad) != beklenen:
            raise GommeHatasi(f"model dosyasi eksik ya da hash'i tutmuyor: {ad}. Dosya kullanilmadi.")
    yayin = {f["path"]: f["sha256"] for f in tedarik.KAYNAKLAR["bilge"]["dosyalar"]}
    kaynak = "yayimlanan" if all(ozet[ad] == yayin.get(ad) for ad in ("int8.xml", "int8.bin")) else "yerel_cevirme"
    log.info("BILGE dogrulandi: kaynak surum %s, int8.bin %s, %s", bilgi.surum[:7], ozet["int8.bin"][:12], kaynak)
    return kaynak


def is_parcacigi() -> int:
    """Modelin islemcide kullanacagi is parcacigi: en cok 8, en az iki cekirdek kullanicinin islerine kalir."""
    return max(1, min(8, (os.cpu_count() or 1) - 2))


def bos_bellek_gb() -> Optional[float]:
    """Kullanilabilir fiziksel bellek; olculemiyorsa None."""
    import ctypes

    try:
        if os.name != "nt":
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9

        class Durum(ctypes.Structure):
            _fields_ = [("boy", ctypes.c_ulong), ("yuk", ctypes.c_ulong)] + [(a, ctypes.c_ulonglong) for a in (
                "toplam", "bos", "sayfa_toplam", "sayfa_bos", "sanal_toplam", "sanal_bos", "ek")]

        d = Durum(boy=ctypes.sizeof(Durum))
        return d.bos / 1e9 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(d)) else None
    except (AttributeError, OSError, ValueError):
        return None


def openvino_ac() -> Any:
    """OpenVINO'yu kullanim istatistigi olmadan acar: openvino-telemetry kuruluysa paket import aninda disari istek atar
    (olculdu, 2026-12-22). Anlatim zaten gonderilmez; bu sunucuda hicbir istek de gitmez."""
    import sys

    if "openvino" not in sys.modules:
        sys.modules["openvino_telemetry"] = None  # type: ignore[assignment]  # import ImportError verir, paket yedegine duser
    import openvino

    return openvino


def grafik_birimi_var() -> bool:
    """OpenVINO'nun kullanabilecegi (Intel) grafik birimi; paket yoksa False."""
    try:
        return any(c.split(".")[0] == "GPU" for c in openvino_ac().Core().available_devices)
    except (ImportError, OSError, RuntimeError):
        return False


def _jetonlayici(dizin: Path | str, bilgi: ModelBilgisi, kat: Optional[int] = None) -> Any:
    from tokenizers import Padding, Tokenizer, Truncation

    tk = Tokenizer.from_file(str(Path(dizin) / "tokenizer.json"))
    tk.truncation = Truncation(max_length=bilgi.azami_jeton)
    tk.padding = Padding(pad_id=bilgi.dolgu[0], pad_token=bilgi.dolgu[1], pad_to_multiple_of=kat)
    return tk.compile()


class OvKodlayici:
    """OpenVINO ile grafik biriminde kodlama. Model ya jeton vektorlerini (maske agirlikli ortalama alinir) ya da hazir metin
    vektorunu dondurur. Uzunluk 64'un katina tamamlanir: her yeni boy grafik biriminde yeniden derleme demektir."""

    def __init__(self, dizin: Path | str, bilgi: ModelBilgisi, dosya: str, onbellek: Optional[Path], parti: int = 8,
                 cihaz: str = "GPU") -> None:
        import numpy as np

        cekirdek = openvino_ac().Core()
        if not any(c.split(".")[0] == cihaz for c in cekirdek.available_devices):
            raise GrafikBirimiYok("grafik birimi yok")
        ayar = {"PERFORMANCE_HINT": "LATENCY"} | ({"CACHE_DIR": str(onbellek)} if onbellek else {})
        self._m = cekirdek.compile_model(str(Path(dizin) / dosya), cihaz, ayar)
        self._istek, self._girdi = self._m.create_infer_request(), [i.any_name for i in self._m.inputs]
        self._tk, self._np, self.bilgi, self.parti = _jetonlayici(dizin, bilgi, 64), np, bilgi, max(1, int(parti))
        self.kimlik, self.boyut = f"{bilgi.ad}@{bilgi.surum[:7]}", bilgi.boyut

    def kodla(self, metinler: Sequence[str], tur: str) -> Any:
        np = self._np
        onek = self.bilgi.sorgu_oneki if tur == "sorgu" else self.bilgi.belge_oneki
        out = []
        for i in range(0, len(metinler), self.parti):
            enc = self._tk.encode_batch([onek + " ".join(m.split()) for m in metinler[i:i + self.parti]])
            ids = np.array([e.ids for e in enc], np.int64)
            m = np.array([e.attention_mask for e in enc], np.int64)
            deger = {"input_ids": ids, "attention_mask": m}
            v = self._istek.infer({n: deger.get(n, np.zeros_like(ids)) for n in self._girdi})[self._m.outputs[0]]
            if v.ndim == 3:
                v = (v * m[..., None]).sum(1) / np.maximum(m.sum(1, keepdims=True), 1)
            out.append(v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12))
        return np.vstack(out).astype(np.float32) if out else np.zeros((0, self.boyut), np.float32)


class E5Kodlayici:
    """E5 ailesi (ONNX): 'query: ' / 'passage: ' oneki, maske agirlikli ortalama, L2 norm. Yalniz CPU."""

    def __init__(self, dizin: Path | str, bilgi: ModelBilgisi = E5_SMALL, parti: int = 4) -> None:
        model_dogrula(dizin, bilgi)
        import numpy as np
        import onnxruntime as ort

        self._tk, self._np, self.bilgi, self.parti = _jetonlayici(dizin, bilgi), np, bilgi, max(1, int(parti))
        so = ort.SessionOptions()
        # Olcum 2026-12-21 (16 cekirdek, 128 parca): 8 is parcacigi/parti 4 5,6 sn; 16 is parcacigi/parti 16 9,9 sn.
        so.intra_op_num_threads = is_parcacigi()
        self._s = ort.InferenceSession(str(Path(dizin) / "model.onnx"), so, providers=["CPUExecutionProvider"])
        self.kimlik, self.boyut = f"{bilgi.ad}@{bilgi.surum[:7]}", bilgi.boyut

    def kodla(self, metinler: Sequence[str], tur: str) -> Any:
        np = self._np
        onek = self.bilgi.sorgu_oneki if tur == "sorgu" else self.bilgi.belge_oneki
        out = []
        for i in range(0, len(metinler), self.parti):
            enc = self._tk.encode_batch([onek + " ".join(m.split()) for m in metinler[i:i + self.parti]])
            ids = np.array([e.ids for e in enc], np.int64)
            m = np.array([e.attention_mask for e in enc], np.int64)
            h = self._s.run(None, {"input_ids": ids, "attention_mask": m, "token_type_ids": np.zeros_like(ids)})[0]
            v = (h * m[..., None]).sum(1) / np.maximum(m.sum(1, keepdims=True), 1)
            out.append(v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12))
        return np.vstack(out).astype(np.float32) if out else np.zeros((0, self.boyut), np.float32)


_DDL = """
CREATE TABLE IF NOT EXISTS gomme(
  kodlayici TEXT NOT NULL, parca_surumu INTEGER NOT NULL, gomme_surumu INTEGER NOT NULL, roller TEXT NOT NULL,
  doc_id TEXT NOT NULL, sira INTEGER NOT NULL, rol TEXT, bas INTEGER, son INTEGER, md_sha256 TEXT, vektor BLOB NOT NULL,
  PRIMARY KEY(kodlayici, parca_surumu, gomme_surumu, roller, doc_id, sira));
"""


class GommeDizini:
    def __init__(self, yol: Path | str) -> None:
        self.yol = str(yol)
        if self.yol != ":memory:":
            Path(self.yol).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.yol, check_same_thread=False)
        self._db.executescript(_DDL)
        self._lock = threading.RLock()
        self._onbellek: dict[tuple, tuple] = {}

    def close(self) -> None:
        self._db.close()

    @staticmethod
    def _anahtar(kodlayici: Kodlayici, roller: frozenset) -> tuple:
        return (kodlayici.kimlik, PARCA_SURUMU, GOMME_SURUMU, "+".join(sorted(roller)))

    def guncelle(self, store: Any, kodlayici: Kodlayici, roller: frozenset = MAHKEME_PARCALARI) -> dict:
        import numpy as np

        a = self._anahtar(kodlayici, roller)
        with store._lock:
            belgeler = store._db.execute("SELECT doc_id, markdown, md_sha256 FROM decision_doc ORDER BY doc_id").fetchall()
        with self._lock:
            var = dict(self._db.execute(
                "SELECT doc_id, md_sha256 FROM gomme WHERE kodlayici=? AND parca_surumu=? AND gomme_surumu=? AND roller=? "
                "GROUP BY doc_id", a).fetchall())
            depoda = {b[0] for b in belgeler}
            silinen = [d for d in var if d not in depoda]
            yeni = [b for b in belgeler if var.get(b[0]) != b[2]]
            for did in silinen + [b[0] for b in yeni]:
                self._db.execute("DELETE FROM gomme WHERE kodlayici=? AND parca_surumu=? AND gomme_surumu=? AND roller=? "
                                 "AND doc_id=?", (*a, did))
            parca_sayisi = 0
            for did, md, sha in yeni:
                md = md or ""
                ps = [x for x in parcala(md, en_cok=PARCA_BOYU) if x.rol in roller]
                if not ps:  # bos isaret: belge gorulmus, kodlanacak parcasi yok (tekrar denenmez)
                    self._db.execute("INSERT INTO gomme VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                     (*a, did, -1, None, None, None, sha, b""))
                    continue
                v = kodlayici.kodla([md[x.bas:x.son] for x in ps], "belge")
                for x, vek in zip(ps, v):
                    self._db.execute("INSERT INTO gomme VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                     (*a, did, x.sira, x.rol, x.bas, x.son, sha, np.asarray(vek, np.float32).tobytes()))
                parca_sayisi += len(ps)
            self._db.commit()
            self._onbellek.pop(a, None)
        return {"belge": len(belgeler), "kodlanan_belge": len(yeni), "silinen_belge": len(silinen), "parca": parca_sayisi}

    def _matris(self, a: tuple) -> tuple[list[str], Any]:
        import numpy as np

        with self._lock:
            if a not in self._onbellek:
                satirlar = self._db.execute(
                    "SELECT doc_id, vektor FROM gomme WHERE kodlayici=? AND parca_surumu=? AND gomme_surumu=? AND roller=? "
                    "AND sira >= 0 ORDER BY doc_id, sira", a).fetchall()
                ids = [r[0] for r in satirlar]
                m = np.vstack([np.frombuffer(r[1], np.float32) for r in satirlar]) if satirlar else None
                self._onbellek[a] = (ids, m)
            return self._onbellek[a]

    def ara(self, kodlayici: Kodlayici, sorgu: str, k: int, roller: frozenset = MAHKEME_PARCALARI) -> list[tuple[str, float]]:
        """Belge duzeyinde (en yakin parcanin skoru) azalan kosinus benzerligi; en cok k belge."""
        ids, m = self._matris(self._anahtar(kodlayici, roller))
        if m is None:
            return []
        skor = m @ kodlayici.kodla([sorgu], "sorgu")[0]
        en: dict[str, float] = {}
        for i in skor.argsort()[::-1]:
            en.setdefault(ids[i], float(skor[i]))
            if len(en) >= k:
                break
        return list(en.items())


def model_dizini_bul(yol: Optional[Path | str] = None) -> Optional[Path]:
    """Verilen yol ya da HUKUK_GOMME_MODEL_DIR; ikisi de yoksa ~/.hukuk-mcp/modeller altinda kurulu ilk model."""

    for aday in (yol, os.environ.get("HUKUK_GOMME_MODEL_DIR"), *(MODELLER / f"{b.ad}-{b.surum[:7]}" for b in ILK_MODELLER)):
        if aday and Path(aday).is_dir():
            return Path(aday)
    return None


def bilge_dizini_bul() -> Optional[Path]:
    """HUKUK_BILGE_MODEL_DIR verildiyse yalniz orasi; yoksa modeller altindaki cevrilmis BILGE dizini (varsa)."""

    aday = Path(os.environ.get("HUKUK_BILGE_MODEL_DIR") or MODELLER / f"{BILGE_1B.ad}-{BILGE_1B.surum[:7]}-int8")
    return aday if aday.is_dir() else None
