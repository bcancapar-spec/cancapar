#!/usr/bin/env python3
"""Altin set ile yerel getirme olcumu ve regresyon kapisi (TASARIM 15.2).

Kullanim:
    python tools/altin_set_olc.py --set docs/altin-set.json --getirici fts5 --cikti sonuc.json [--k 10] [--depo YOL]
    python tools/altin_set_olc.py --karsilastir taban.json yeni.json [--esik-kayip 1]

Olcum yalniz yerel depoyu okur (varsayilan: HUKUK_MCP_HOME/hukuk.sqlite3, bkz. Settings.from_env). Depo yoksa
olusturulmaz. Ag istemcisi kurulmaz; sorgu metni ekrana ve sonuc dosyasina yazilmaz (set hash'i sorulari sabitler).

Anlamsal getiriciler (gomme_parca, karma_rrf) yerel modeli kullanir (HUKUK_GOMME_MODEL_DIR ya da --model); model
indirilmez, dosyalar SHA-256 ile dogrulanmazsa olcum yapilmaz. Vektorler --gomme dosyasinda (varsayilan: deponun
yaninda <ad>-gomme.sqlite3) tutulur; ikinci kosuda yalniz degisen belgeler kodlanir.

Cikis kodu: 0 olcum tamam / kapi gecti; 1 kapi gecmedi; 2 kullanim hatasi ya da yerel depo yok;
3 karsilastirilamaz (set hash'i, koleksiyon ya da k farkli).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from hukuk_mcp.config import Settings
except ImportError:  # dogrudan calistirma: src'yi yola ekle
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from hukuk_mcp.config import Settings

from hukuk_mcp.degerlendirme import (AltinSetHatasi, Fts5Getirici, GommeGetirici, KarmaGetirici, OnekGetirici, calistir,
                                      karsilastir, load_set)
from hukuk_mcp.errors import SchemaTooNew
from hukuk_mcp.store import Store

GETIRICILER = ("fts5", "fts5_f5", "fts5_f5_parca", "gomme_parca", "karma_rrf")


def _oran(x) -> str:
    return "-" if x is None else f"{x:.3f}"


def _gomme_getirici(store, yol: Path, model: Path | None, gomme_yolu: Path | None):
    from hukuk_mcp.gomme import E5Kodlayici, GommeDizini, model_dizini_bul, model_tani

    dizin = model_dizini_bul(model)
    if dizin is None:
        raise RuntimeError("model dosyasi yok: model dizini bulunamadi (HUKUK_GOMME_MODEL_DIR ya da --model).")
    kod = E5Kodlayici(dizin, model_tani(dizin))
    return GommeGetirici(store, GommeDizini(gomme_yolu or yol.with_name(yol.stem + "-gomme.sqlite3")), kod)


def olc(set_yolu: Path, getirici_adi: str, cikti: Path, k: int, depo: Path | None,
        model: Path | None = None, gomme_yolu: Path | None = None) -> int:
    try:
        altin = load_set(set_yolu)
    except (OSError, AltinSetHatasi) as e:
        print(f"altin set okunamadi: {e}", file=sys.stderr)
        return 2
    if getirici_adi not in GETIRICILER:
        print(f"bilinmeyen getirici; izinli: {', '.join(GETIRICILER)}", file=sys.stderr)
        return 2
    yol = Path(depo) if depo else Settings.from_env().db_path
    if not yol.is_file():
        print("yerel depo bulunamadi; olusturulmadi. HUKUK_MCP_HOME ya da --depo ile mevcut depoyu verin.", file=sys.stderr)
        return 2
    try:
        store = Store(yol)  # mevcut depo: sema komutlari IF NOT EXISTS, veri yazilmaz
    except SchemaTooNew as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        if getirici_adi == "fts5":
            getirici = Fts5Getirici(store)
        elif getirici_adi in ("gomme_parca", "karma_rrf"):
            try:
                getirici = _gomme_getirici(store, yol, model, gomme_yolu)
            except (RuntimeError, ImportError) as e:  # GommeHatasi RuntimeError'dur
                print(f"anlamsal getirici kurulamadi: {e}", file=sys.stderr)
                return 2
            if getirici_adi == "karma_rrf":
                getirici = KarmaGetirici([getirici, OnekGetirici(store, roller=OnekGetirici.MAHKEME_PARCALARI),
                                          OnekGetirici(store)])
        else:
            getirici = OnekGetirici(store, roller=OnekGetirici.MAHKEME_PARCALARI if getirici_adi == "fts5_f5_parca" else None)
        sonuc = calistir(altin, getirici, k=k)
    finally:
        store.close()
    cikti.parent.mkdir(parents=True, exist_ok=True)
    cikti.write_text(json.dumps(sonuc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    t = sonuc["toplam"]
    print(f"set_sha256={sonuc['set_sha256']} getirici={sonuc['getirici']['ad']}/{sonuc['getirici']['surum']} "
          f"koleksiyon={sonuc['koleksiyon'][:16]} k={sonuc['k']}")
    print(f"recall@k={_oran(t['recall_at_k'])} mrr={_oran(t['mrr'])} cevapsiz_dogruluk={_oran(t['cevapsiz_dogruluk'])}")
    if sonuc["kira_olcutu"] is not None:
        print(f"kira_olcutu: bulunan={sonuc['kira_olcutu']['bulunan']} gecti={sonuc['kira_olcutu']['gecti']}")
    print(f"cikti: {cikti}")
    return 0


def kiyasla(taban_yolu: Path, yeni_yolu: Path, esik_kayip: int) -> int:
    try:
        taban = json.loads(Path(taban_yolu).read_text(encoding="utf-8"))
        yeni = json.loads(Path(yeni_yolu).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"sonuc dosyasi okunamadi ({type(e).__name__})", file=sys.stderr)
        return 2
    r = karsilastir(taban, yeni, esik_kayip=esik_kayip)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    if not r["karsilastirilabilir"]:
        return 3
    return 0 if r["kapi_gecti"] else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    kip = ap.add_mutually_exclusive_group(required=True)
    kip.add_argument("--set", type=Path, help="altin set dosyasi (docs/altin-set.json)")
    kip.add_argument("--karsilastir", nargs=2, type=Path, metavar=("TABAN", "YENI"), help="iki sonuc dosyasini karsilastir")
    ap.add_argument("--getirici", choices=GETIRICILER, default="fts5")
    ap.add_argument("--cikti", type=Path, help="sonuc JSON dosyasi (--set ile zorunlu)")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--depo", type=Path, default=None, help="yerel depo (varsayilan: Settings.from_env().db_path)")
    ap.add_argument("--esik-kayip", type=int, default=1, help="kapi: en fazla bu kadar soru kotulesebilir")
    ap.add_argument("--model", type=Path, default=None, help="gomme modeli dizini (varsayilan: HUKUK_GOMME_MODEL_DIR)")
    ap.add_argument("--gomme", type=Path, default=None, help="vektor dosyasi (varsayilan: deponun yaninda)")
    a = ap.parse_args(argv)
    if a.karsilastir:
        return kiyasla(a.karsilastir[0], a.karsilastir[1], a.esik_kayip)
    if a.cikti is None:
        ap.error("--set ile --cikti zorunlu")
    if a.k < 1:
        ap.error("--k pozitif olmali")
    return olc(a.set, a.getirici, a.cikti, a.k, a.depo, a.model, a.gomme)


if __name__ == "__main__":
    sys.exit(main())
