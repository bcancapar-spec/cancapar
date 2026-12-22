#!/usr/bin/env python3
"""TASARIM 10 orneklemi: yerel veri setinden esdegerlik girdisi kurar (AG YOK). Olcumu `tools/esdegerlik_olc.py` yapar.

Referans yerel veri setidir (kullanici karari 2026-12-19, "Örneklem kur"). Kurulanlar:
  - kunyeler: Yargitay ve Danistay'dan tohumlu rastgele kararlar + bir 2007 HGK karari + bir 2026 tarihli karar; her
    birinin veri seti metni `ref/<id>.txt` olarak yazilir (metin karsilastirmasi icin).
  - alintilar: her karardan bir birebir cumle (12-30 kelime; tirnak ve Markdown isareti tasimayan).
  - sahte_kunyeler: uydurma (var olmayan sira numarasi) ve karisik (ayni daireden A'nin esasi + B'nin karari); veri
    setinde karsiligi olmayanlar. Sunucu bunlara TEYIT_EDILDI derse yanlis-pozitiftir.
  - sorgular: tirnakli ifade + daire + bir ay; kritik kararlar o ayda ifadeyi TAM KELIME olarak iceren veri seti
    kararlaridir (veri seti taramasi kelime icini de bulur: "ise iade" -> "ise iadesine"; bunlar kritik sayilmaz).

    HUKUK_VERISETI_DIR=... python tools/esdegerlik_orneklem_kur.py [--cikti DIZIN] [--tohum 1]

Cikti depoya konmaz (varsayilan ~/.hukuk-mcp/esdegerlik/orneklem-<tohum>). Ekrana yalniz sayi yazilir.
Bilinen sinir: veri setinde HGK bilesik esas numarasi (2007/5-859 bicimi) yok; HGK karari yalin numarayla gelir.
"""
from __future__ import annotations

import argparse
import calendar
import json
import random
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

try:
    from hukuk_mcp.config import Settings
except ImportError:  # dogrudan calistirma: src'yi yola ekle
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from hukuk_mcp.config import Settings

from hukuk_mcp.normalize import is_case_no, tr_lower
from hukuk_mcp.veriseti import DilimBuyuk, Veriseti, _dosya_yolu, sorgu_terimleri

ALINTI_EN_AZ_KELIME = 12
ALINTI_EN_COK_KELIME = 30
METIN_EN_AZ = 1500
UYDURMA_SIRA_TABANI = 90000  # gercek sira numaralari bu buyuklukte nadirdir; ayrica veri setinde yoklugu denetlenir
_YASAK = re.compile(r"[*_#|>`\"'\u201c\u201d\u2018\u2019\u00ab\u00bb\[\]{}]")
_CUMLE_SONU = re.compile(r"(?<=[.;])\s+")

# (ifade, daire, mahkeme, yil): yerel veri setinde orta buyuklukte dilimler; sirayla denenir, uygun ay bulunanlar alinir.
ADAYLAR = [
    ("tahliye taahhüdü", "H3", "YARGITAY", 2022), ("muris muvazaası", "H1", "YARGITAY", 2023),
    ("aile konutu", "H2", "YARGITAY", 2022), ("yoksulluk nafakası", "H2", "YARGITAY", 2023),
    ("kamulaştırmasız el atma", "H5", "YARGITAY", 2022), ("önalım hakkı", "H7", "YARGITAY", 2022),
    ("hizmet tespiti", "H10", "YARGITAY", 2022), ("marka hakkına tecavüz", "H11", "YARGITAY", 2022),
    ("eser sözleşmesi", "H6", "YARGITAY", 2022), ("değer kaybı", "H4", "YARGITAY", 2022),
    ("nitelikli dolandırıcılık", "C11", "YARGITAY", 2022), ("imar kirliliğine neden olma", "C4", "YARGITAY", 2023),
    ("uyuşturucu madde ticareti", "C10", "YARGITAY", 2023), ("işe iade", "H9", "YARGITAY", 2023),
    ("vergi ziyaı cezası", "D3", "DANISTAY", 2021), ("imar planı", "D6", "DANISTAY", 2021),
    ("disiplin cezası", "D12", "DANISTAY", 2021), ("tam yargı davası", "D10", "DANISTAY", 2021),
    ("kamu ihale", "D13", "DANISTAY", 2020), ("ortaklığın giderilmesi", "H7", "YARGITAY", 2023),
    ("kira tespit", "H3", "YARGITAY", 2021), ("tapu iptali", "H1", "YARGITAY", 2022), ("ecrimisil", "H1", "YARGITAY", 2021),
    ("haksız fiil", "H4", "YARGITAY", 2021), ("vergi inceleme raporu", "D4", "DANISTAY", 2021),
]


def alinti_sec(metin: str, rng: random.Random) -> Optional[str]:
    """Metnin bas kismi (kunye) atlanir; uygun cumleler arasindan tohumla biri secilir. Uygun yoksa None."""
    s = " ".join((metin or "").split())
    if not s:
        return None
    adaylar = []
    for c in _CUMLE_SONU.split(s[len(s) // 6:]):
        k = c.split()
        if not (ALINTI_EN_AZ_KELIME <= len(k) <= ALINTI_EN_COK_KELIME) or _YASAK.search(c):
            continue
        if sum(any(ch.isalpha() for ch in w) for w in k) < 0.8 * len(k):  # numara dokumu degil, cumle
            continue
        adaylar.append(c)
    return rng.choice(adaylar) if adaylar else None


def ay_dilimi_sec(sonuclar: list[dict], yil: int, en_az: int = 2, en_cok: int = 8) -> Optional[dict]:
    """Yil icinde karar sayisi [en_az, en_cok] olan en kalabalik ay (esitlikte erken ay). Tarih GG.AA.YYYY."""
    aylar: dict[int, list[str]] = {}
    for x in sonuclar:
        t = str(x.get("karar_tarihi") or "")
        m = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", t)
        if m and int(m.group(3)) == yil:
            aylar.setdefault(int(m.group(2)), []).append(str(x["document_id"]))
    uygun = [(len(v), -a) for a, v in aylar.items() if en_az <= len(v) <= en_cok]
    if not uygun:
        return None
    ay = -max(uygun)[1]
    return {"tarih_baslangic": f"{yil}-{ay:02d}-01", "tarih_bitis": f"{yil}-{ay:02d}-{calendar.monthrange(yil, ay)[1]:02d}",
            "kritik": aylar[ay]}


def sahte_kunyeler(ornekler: list[dict], var: Callable[[str, str, str], bool], *, uydurma: int, karisik: int,
                   rng: random.Random) -> list[dict]:
    """Gercek orneklerden turetilmis, var() ile karsiligi olmadigi denetlenmis sahte kunyeler."""
    out: list[dict] = []
    for o in ornekler:
        if sum(x["tur"] == "uydurma" for x in out) >= uydurma:
            break
        ey, ky = o["esas_no"].split("/")[0], o["karar_no"].split("/")[0]
        for _ in range(20):
            e, k = f"{ey}/{UYDURMA_SIRA_TABANI + rng.randrange(9999)}", f"{ky}/{UYDURMA_SIRA_TABANI + rng.randrange(9999)}"
            if not var(o["birim_kodu"], e, k):
                out.append({"daire": o["birim_kodu"], "esas_no": e, "karar_no": k, "tur": "uydurma"})
                break
    for i, a in enumerate(ornekler):
        for b in ornekler[i + 1:]:
            if sum(x["tur"] == "karisik" for x in out) >= karisik:
                return out
            if a["birim_kodu"] != b["birim_kodu"]:
                continue
            for e, k in ((a["esas_no"], b["karar_no"]), (b["esas_no"], a["karar_no"])):
                if not var(a["birim_kodu"], e, k):
                    out.append({"daire": a["birim_kodu"], "esas_no": e, "karar_no": k, "tur": "karisik"})
                    break
    return out


class _Metinler:
    def __init__(self, kok: Path) -> None:
        import pyarrow.parquet as pq

        self.kok, self.pq, self.acik, self.grup = kok, pq, {}, {}

    def oku(self, dosya: str, grup: int, satir: int) -> str:
        anahtar = (dosya, grup)
        if anahtar not in self.grup:
            pf = self.acik.get(dosya) or self.acik.setdefault(dosya, self.pq.ParquetFile(_dosya_yolu(self.kok, dosya)))
            self.grup = {anahtar: pf.read_row_group(grup, columns=["text"]).column("text")}  # tek grup bellekte
        return self.grup[anahtar][satir].as_py() or ""


def _satir(vs: Veriseti, s) -> dict:
    return vs._sonuc(s) | {"dosya": s["dosya"], "satir_grubu": s["satir_grubu"], "satir": s["satir"]}


def kunye_ve_alinti(vs: Veriseti, mt: _Metinler, rng: random.Random, n_yargitay: int, n_danistay: int,
                    tohum: int) -> tuple[list[dict], list[dict], dict[str, str]]:
    ozel = []
    hgk = vs._db.execute("SELECT * FROM kunye WHERE birim_kodu='HGK' AND karar_yil=2007 ORDER BY rowid").fetchall()
    yeni = vs._db.execute("SELECT * FROM kunye WHERE alt_kume='yargitay' AND karar_tarihi >= '2026-01-01' "
                          "ORDER BY rowid LIMIT 5000").fetchall()
    for etiket, havuz in (("hgk_2007", hgk), ("tarih_2026", yeni)):
        if havuz:
            ozel += [(etiket, _satir(vs, s)) for s in rng.sample(havuz, min(10, len(havuz)))]
    rastgele = [("", x) for x in vs.ornekle({"yargitay": n_yargitay * 6, "danistay": n_danistay * 6}, tohum)]
    kota = {"hgk_2007": 1, "tarih_2026": 1, "yargitay": n_yargitay, "danistay": n_danistay}
    secilen: list[dict] = []
    metinler: dict[str, str] = {}
    for etiket, x in ozel + rastgele:
        kume = etiket or x["alt_kume"]
        if kota.get(kume, 0) <= 0 or x["document_id"] in metinler:
            continue
        if not (x["birim_kodu"] and is_case_no(x["esas_no"]) and is_case_no(x["karar_no"])):
            continue
        metin = mt.oku(x["dosya"], x["satir_grubu"], x["satir"])
        alinti = alinti_sec(metin, rng) if len(metin) >= METIN_EN_AZ else None
        if not alinti:
            continue
        kota[kume] -= 1
        metinler[x["document_id"]] = metin
        secilen.append(x | {"etiket": etiket, "alinti": alinti})
    kunyeler = [{"daire": x["birim_kodu"], "esas_no": x["esas_no"], "karar_no": x["karar_no"], "beklenen_id": x["document_id"],
                 "referans_metin": f"ref/{x['document_id']}.txt", "etiket": x["etiket"] or x["alt_kume"]} for x in secilen]
    alintilar = [{"belge_id": x["document_id"], "alinti": x["alinti"]} for x in secilen]
    return kunyeler, alintilar, metinler


def sorgu_orneklemi(vs: Veriseti, mt: _Metinler, adaylar: list[tuple], n: int, yaz=print) -> list[dict]:
    out = []
    for ifade, daire, mahkeme, yil in adaylar:
        if len(out) >= n:
            break
        try:
            res = vs.dilim_tara(mt.kok, sorgu_terimleri(f'"{ifade}"'), birim_kodu=daire, yil=yil, limit=100000)
        except DilimBuyuk:
            continue
        d = ay_dilimi_sec(res["sonuclar"], yil, en_az=2, en_cok=12)
        if not d:
            continue
        tam = re.compile(r"(?<!\w)" + r"\s+".join(re.escape(p) for p in tr_lower(ifade).split()) + r"(?!\w)")
        kritik = []
        for did in d["kritik"]:
            s = vs._db.execute("SELECT dosya, satir_grubu, satir FROM kunye WHERE document_id=? LIMIT 1", (did,)).fetchone()
            if s and tam.search(tr_lower(mt.oku(s["dosya"], s["satir_grubu"], s["satir"]))):
                kritik.append(did)
        if len(kritik) < 2:
            continue
        out.append({"sorgu": f'"{ifade}"', "mahkeme": mahkeme, "daire": daire, "tarih_baslangic": d["tarih_baslangic"],
                    "tarih_bitis": d["tarih_bitis"], "kritik": kritik})
        yaz(f"sorgu {len(out)}: daire {daire}, ay {d['tarih_baslangic'][:7]}, kritik {len(kritik)}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cikti", type=Path, default=None)
    ap.add_argument("--tohum", type=int, default=1)
    ap.add_argument("--yargitay", type=int, default=14)
    ap.add_argument("--danistay", type=int, default=4)
    ap.add_argument("--sorgu", type=int, default=10)
    ap.add_argument("--uydurma", type=int, default=3)
    ap.add_argument("--karisik", type=int, default=2)
    a = ap.parse_args(argv)
    ayar = Settings.from_env()
    vs, sebep = Veriseti.ac(ayar.veriseti_dir, ayar.veriseti_db, ayar.kopru_path)
    if vs is None:
        print(f"veri seti kapali: {sebep} (HUKUK_VERISETI_DIR verin)", file=sys.stderr)
        return 2
    cikti = a.cikti or (ayar.home / "esdegerlik" / f"orneklem-{a.tohum}")
    (cikti / "ref").mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.tohum)
    mt = _Metinler(Path(ayar.veriseti_dir))
    kunyeler, alintilar, metinler = kunye_ve_alinti(vs, mt, rng, a.yargitay, a.danistay, a.tohum)
    for did, metin in metinler.items():
        (cikti / "ref" / f"{did}.txt").write_text(metin, encoding="utf-8")
    ornekler = [{"birim_kodu": k["daire"], "esas_no": k["esas_no"], "karar_no": k["karar_no"]} for k in kunyeler]
    sahte = sahte_kunyeler(ornekler, lambda d, e, k: bool(vs.kunye_bul(d, e, k)), uydurma=a.uydurma, karisik=a.karisik, rng=rng)
    sorgular = sorgu_orneklemi(vs, mt, ADAYLAR, a.sorgu)
    girdi: dict[str, Any] = {"aciklama": "TASARIM 10 orneklemi; referans yerel veri seti", "tohum": a.tohum,
                             "veriseti_commit": vs.meta.get("commit"), "kunyeler": kunyeler, "alintilar": alintilar,
                             "sahte_kunyeler": sahte, "sorgular": sorgular}
    (cikti / "girdi.json").write_text(json.dumps(girdi, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"ORNEKLEM {cikti}: kunye {len(kunyeler)}, alinti {len(alintilar)}, sahte {len(sahte)}, sorgu {len(sorgular)}")
    return 0 if kunyeler and sorgular else 1


if __name__ == "__main__":
    sys.exit(main())
