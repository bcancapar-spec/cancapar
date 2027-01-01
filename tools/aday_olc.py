"""Aday havuzu olcumu: aranan karar, siralama modellerinden once kurulan aday listesine giriyor mu (Recall@N)? Ag yok.

Yayimlanan 72 olayi (docs/olay-seti*.json) programin kendi aday secimiyle sorar; siralama modelleri calismaz. Rapora anlatim ve
karar metni yazilmaz. Kurulu arsiv ve kucuk model gerekir; yaklasik iki dakika surer.

  python tools/aday_olc.py --rapor docs/aday-olcum-1.json
  python tools/aday_olc.py --taban docs/aday-olcum-1.json     # gerileme varsa cikis kodu 1
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import time
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
SETLER = (("olay-seti", ("gelistirme", "sinama", "teyit")), ("olay-seti-2", ("dairesiz",)), ("olay-seti-3", ("ayar", "teyit")))
BOYLAR = (190, 260, 400, 600, 1000)  # ilki programin bugunku havuzu


def sorulari_oku() -> list[dict]:
    out = []
    for dosya, bolumler in SETLER:
        d = json.loads((KOK / "docs" / f"{dosya}.json").read_text(encoding="utf-8"))
        out += [{"kimlik": f"{dosya}/{b}/{x['ad']}", **x} for b in bolumler for x in d[b]]
    return out


def sinif(k: dict) -> str:
    if k.get("arsivde") is False:
        return "arsivde_yok"
    if k["sira"] is not None and k["sira"] <= BOYLAR[0]:
        return "aday"
    if not k["vektor"]:
        return "vektoru_yok"
    if not k["daire_secildi"]:
        return "daire_secilmedi"
    return "sirada_geride" if k["sira"] else "ilk_1000_disinda"


def ozetle(ks: list[dict]) -> dict:
    return {"soru": len(ks), "bulunan": {str(n): sum(1 for k in ks if k["sira"] and k["sira"] <= n) for n in BOYLAR},
            "siniflar": dict(collections.Counter(sinif(k) for k in ks).most_common())}


def gerileme(taban: dict, ks: list[dict]) -> list[str]:
    n, eski = BOYLAR[0], {k["kimlik"]: k["sira"] for k in taban["sorular"]}
    yeni = {k["kimlik"]: k["sira"] for k in ks}
    if set(eski) != set(yeni):
        return ["soru kumesi tabanla ayni degil"]
    b0, b1 = ({a for a, s in d.items() if s and s <= n} for d in (eski, yeni))
    return [f"{n} adayda bulunan {len(b0)} yerine {len(b1)}; yitirilen: {', '.join(sorted(b0 - b1))}"] if len(b1) < len(b0) else []


def olc(sorular: list[dict]) -> list[dict]:
    from hukuk_mcp import gomme
    from hukuk_mcp import veriseti as vs
    from hukuk_mcp.config import Settings
    from hukuk_mcp.olay import kok_listeleri

    s = Settings.from_env()
    v, sebep = vs.Veriseti.ac(s.veriseti_dir, s.veriseti_db, s.kopru_path)
    if v is None or v.kelime is None or v.anlam is None:
        raise SystemExit("Arsiv ya da dizinler kurulu degil: " + (sebep or getattr(v, "anlam_sebep", "")))
    dizin = gomme.model_dizini_bul()
    if dizin is None:
        raise SystemExit("Kucuk model kurulu degil")
    model = gomme.E5Kodlayici(dizin, gomme.model_tani(dizin))
    if model.kimlik != v.anlam.model:
        raise SystemExit("Anlam dizini baska bir modelle kurulmus")
    vs.HAVUZ_ADAYI, out = BOYLAR[-1], []  # genis havuz, dar havuzun devamidir (tests/test_anlam_dizini.py)
    kosul, deger = v._dilim_kosulu(None, None)
    for x in sorular:
        h = v._oku("SELECT rowid, birim_kodu FROM kunye WHERE document_id=?", [x["hedef"]])
        if not h:
            out.append({"kimlik": x["kimlik"], "sira": None, "daire_secildi": False, "vektor": False, "arsivde": False})
            continue
        t, no = time.perf_counter(), h[0][0]
        ids, daireler, _ = v._birlesik_aday(model.kodla([x["olay"]], "sorgu")[0], kok_listeleri(x["olay"], ", ".join(x["terimler"])),
                                            None, None, {"yil": None, "en_eski_yil": None}, list(kosul), list(deger))
        out.append({"kimlik": x["kimlik"], "sira": ids.index(no) + 1 if no in ids else None, "daire_secildi": h[0][1] in daireler,
                    "vektor": bool(v.anlam._b[no - 1].any()), "sure_sn": round(time.perf_counter() - t, 2)})
    v.close()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rapor", type=Path)
    ap.add_argument("--taban", type=Path)
    a = ap.parse_args(argv)
    from hukuk_mcp import __version__

    ks = olc(sorulari_oku())
    print(json.dumps(oz := ozetle(ks), ensure_ascii=False))
    if a.rapor:
        a.rapor.write_text(json.dumps({"tarih": time.strftime("%Y-%m-%d"), "surum": __version__, "aciklama": __doc__.splitlines()[0], "ozet": oz,
                                       "sorular": [{k: d for k, d in x.items() if k != "sure_sn"} for x in ks]}, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8", newline="\n")
    sorun = gerileme(json.loads(a.taban.read_text(encoding="utf-8")), ks) if a.taban else []
    print("\n".join(f"GERILEME: {s}" for s in sorun) or "gerileme yok" if a.taban else "", end="\n" if a.taban else "")
    return 1 if sorun else 0


if __name__ == "__main__":
    sys.exit(main())
