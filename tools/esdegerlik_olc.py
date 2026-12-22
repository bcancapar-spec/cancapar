#!/usr/bin/env python3
"""TASARIM 10 esdegerlik testi: sunucu bagimsiz bir referansla ayni sonucu veriyor mu (Faz 1 cikis olcutu madde 1-2).

Referans yerel veri setidir (`tools/esdegerlik_orneklem_kur.py` kurar); baska bir ticari servis referans alinmaz
(kullanici karari 2026-12-19).

CANLI AG: Bedesten'e gider. Yalniz kullanicinin acik onayiyla calistirilir (CLAUDE.md kural 1). Hiz siniri sunucunun
ortak hiz sinirleyicisidir (HUKUK_RATE_REFILL_S, varsayilan 6 sn); 429'da, kaynak durdurmasinda ve 5 ardisik 404'te
durur, tekrar denemez.

    python tools/esdegerlik_olc.py --girdi girdi.json --rapor docs/esdegerlik-1.json [--boz 5] [--dayaniklilik 30]

Girdi (depoya konmaz):
    {"kunyeler":  [{"daire": "H3", "esas_no": "2020/1", "karar_no": "2021/2",
                    "beklenen_id": "istege bagli", "referans_metin": "istege bagli: referans metnin dosya yolu"}],
     "alintilar": [{"belge_id": "1019816300", "alinti": "birebir metin"}],
     "sahte_kunyeler": [{"daire": "H3", "esas_no": "2020/99001", "karar_no": "2021/99002", "tur": "uydurma | karisik"}],
     "sorgular":  [{"sorgu": "...", "daire": "istege bagli", "mahkeme": "istege bagli",
                    "tarih_baslangic": "YYYY-AA-GG", "tarih_bitis": "YYYY-AA-GG", "kritik": ["bulunmasi gereken kimlikler"]}]}

Olcutler: (0) sahte kunyelerin hicbiri TEYIT_EDILDI olmaz. (1) her kunyede dogru belge_id bulunur ve metin referansla bosluk haric ayni (bizim
Markdown cikti once duz_metin'den gecer: referans duz metindir; metin_farki tani verir). Kunye `kaynak=yerel` ile
cozulur (onbellek ya da canli Bedesten); referans veri seti oldugu icin kimligi veri setinden cozmek olcumu dongusel
yapar. (2) gercek alintilarin hepsi TEYIT_EDILDI, bozulmus alintilarin hepsi HATALI, yanlis-pozitif sifir. (3) kritik
kararlarin en az %90'i bizim ilk 20'de. (4) dayaniklilik: ardisik sorgularda oturum kopmaz (429 gelirse durulur,
toparlanma canli olculmez; testlerde olculur). Bozulmus alinti: gercek alintinin ortadaki kelimesi silinir.
`--bolum` (tekrarlanabilir) yalniz secilen bolumleri calistirir; ozet hangilerinin calistigini yazar.

Rapor alinti ve sorgu metni TASIMAZ: yalniz sha256, kimlik, suzgec, sonuc ve sayi.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from hukuk_mcp.server import create_server
except ImportError:  # dogrudan calistirma: src'yi yola ekle
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from hukuk_mcp.server import create_server

from fastmcp import Client

DURUS_KODLARI = ("rate_limit", "kaynak_durduruldu")
ARDISIK_404_SINIRI = 5
KAPSAM_ESIGI = 0.9
ILK_N = 20


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def siki(metin: str) -> str:
    """Olcut 1 karsilastirmasi: NFC, tum bosluk atilir (bizim taraf once duz_metin'den gecer)."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", metin or ""))


_SATIR_BASI = re.compile(r"^[ \t]{0,3}(?:#{1,6}[ \t]+|>[ \t]?)", re.M)
_CIZGI = re.compile(r"^[ \t]*(?:[-*_][ \t]*){3,}$|^[ \t]*\|?(?:[ \t]*:?-{3,}:?[ \t]*\|)+[ \t]*(?::?-{3,}:?[ \t]*)?$", re.M)
_KACIS_YA_DA_ISARET = re.compile(r"\\([!-/:-@\[-`{-~])|[*_|]")


def duz_metin(md: str) -> str:
    """Markdown ciktiyi duz metne indirir (olcut 1: referans veri seti duz metindir, bizim cikti Markdown).
    Yalniz kesin isaretler atilir: satir basi baslik (#) ve alinti (>), yatay cizgi ve tablo ayirici satiri, kacissiz
    * _ | (kalin, italik, tablo). Kacisli karakter (\\* gibi) kaynagin kendi karakteridir, korunur. Satir basi tire ve
    sira numarasi korunur: kaynagin kendi metni de olabilir (veri seti "1." ve "- KARAR -" yaziyor); <li> maddesinden
    gelen tire bu yuzden esitsizlik uretir, metin_farki bunu ayri adlandirir. Iki farkli icerigi esit gostermez."""
    t = unicodedata.normalize("NFC", md or "")
    t = _CIZGI.sub("", t)
    t = _SATIR_BASI.sub("", t)
    return _KACIS_YA_DA_ISARET.sub(lambda m: m.group(1) or "", t)


def metin_farki(bizim_md: str, ref: str) -> str | None:
    """Tani (olcut degil): None esit; "yalniz_tire" fark yalniz tire isaretinde (Markdown liste maddesi); "icerik" baska."""
    a, b = siki(duz_metin(bizim_md)), siki(ref)
    if a == b:
        return None
    return "yalniz_tire" if a.replace("-", "") == b.replace("-", "") else "icerik"


def gevsek(metin: str) -> str:
    """Tani icin: ayrica Markdown isaretleri (* _ # | > `) ve tirnak bicimleri atilir. Olcut degildir."""
    t = re.sub(r"[*_#|>`\"'\u201c\u201d\u2018\u2019]", "", unicodedata.normalize("NFC", metin or ""))
    return re.sub(r"\s+", "", t)


def bozuk_alinti(alinti: str) -> str | None:
    """Ortadaki (en az 3 harfli) kelime silinir. 4 kelimeden kisa alinti bozulmaz (None)."""
    k = alinti.split()
    if len(k) < 4:
        return None
    orta = len(k) // 2
    for i in sorted(range(1, len(k) - 1), key=lambda j: abs(j - orta)):
        if sum(ch.isalpha() for ch in k[i]) >= 3:
            return " ".join(k[:i] + k[i + 1:])
    return None


async def _cagir(c: Client, ad: str, **args) -> dict:
    try:
        r = await c.call_tool(ad, args, raise_on_error=False)
    except Exception as e:  # noqa: BLE001  oturum kopmasi
        return {"hata": "oturum", "tur": type(e).__name__}
    return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)


class _Durus(Exception):
    def __init__(self, kod: str) -> None:
        self.kod = kod


class _Sayac:
    def __init__(self) -> None:
        self.ardisik_404 = 0

    def denetle(self, r: dict) -> dict:
        if r.get("hata") in DURUS_KODLARI or r.get("hata") == "oturum":
            raise _Durus(r["hata"])
        if r.get("hata") == "bulunamadi":
            self.ardisik_404 += 1
            if self.ardisik_404 >= ARDISIK_404_SINIRI:
                raise _Durus("ardisik_bulunamadi")
        elif not r.get("hata"):
            self.ardisik_404 = 0
        return r


async def _tam_metin(c: Client, sayac: _Sayac, belge_id: str) -> str | None:
    parcalar, sayfa, toplam = [], 1, 1
    while sayfa <= toplam:
        r = sayac.denetle(await _cagir(c, "ictihat_getir", belge_id=belge_id, sayfa=sayfa))
        if r.get("hata"):
            return None
        parcalar.append(r.get("metin") or "")
        toplam = int(r.get("toplam_sayfa") or 1)
        sayfa += 1
    return "".join(parcalar)


async def kunyeler(c: Client, sayac: _Sayac, liste: list[dict], kok: Path) -> list[dict]:
    out = []
    for i, k in enumerate(liste, 1):
        r = sayac.denetle(await _cagir(c, "ictihat_dogrula", daire=k.get("daire", ""), esas_no=k.get("esas_no", ""),
                                       karar_no=k.get("karar_no", ""), kaynak="yerel"))
        bulunan = r.get("belge_id") or None
        kayit: dict[str, Any] = {"sira": i, "etiket": k.get("etiket"), "daire": k.get("daire"), "esas_no": k.get("esas_no"),
                                 "karar_no": k.get("karar_no"),
                                 "sonuc": r.get("sonuc") or r.get("hata"), "kunye_durumu": r.get("kunye_durumu"),
                                 "bulunan_id": bulunan, "beklenen_id": k.get("beklenen_id"),
                                 "dogru_id": (bulunan == str(k["beklenen_id"])) if k.get("beklenen_id") else None,
                                 "metin_esit": None, "metin_esit_gevsek": None}
        if bulunan and k.get("referans_metin"):
            bizim = await _tam_metin(c, sayac, bulunan)
            ref = (kok / k["referans_metin"]).read_text(encoding="utf-8")
            if bizim is not None:
                kayit["metin_esit"] = siki(duz_metin(bizim)) == siki(ref)
                kayit["metin_esit_ham"] = siki(bizim) == siki(ref)  # tani: Markdown isaretleri atilmadan
                kayit["metin_farki"] = metin_farki(bizim, ref)
                kayit["metin_esit_gevsek"] = gevsek(bizim) == gevsek(ref)
        kayit["gecti"] = bool(bulunan) and kayit["dogru_id"] is not False and kayit["metin_esit"] is not False
        out.append(kayit)
    return out


async def sahte_kunyeler(c: Client, sayac: _Sayac, liste: list[dict]) -> list[dict]:
    """Var olmayan kunyeler: TEYIT_EDILDI yanlis-pozitif; yalniz BELIRSIZ ya da HATALI gecer (KISMI gecmez)."""
    out = []
    for i, k in enumerate(liste, 1):
        r = sayac.denetle(await _cagir(c, "ictihat_dogrula", daire=k.get("daire", ""), esas_no=k.get("esas_no", ""),
                                       karar_no=k.get("karar_no", ""), kaynak="yerel"))
        sonuc = r.get("sonuc") or r.get("hata")
        out.append({"sira": i, "tur": k.get("tur"), "daire": k.get("daire"), "esas_no": k.get("esas_no"),
                    "karar_no": k.get("karar_no"), "sonuc": sonuc, "kunye_durumu": r.get("kunye_durumu"),
                    "bulunan_id": r.get("belge_id") or None, "gecti": sonuc in ("BELIRSIZ", "HATALI"),
                    "yanlis_pozitif": sonuc == "TEYIT_EDILDI"})
    return out


async def alintilar(c: Client, sayac: _Sayac, liste: list[dict], boz: int) -> list[dict]:
    isler = [(a["belge_id"], a["alinti"], "TEYIT_EDILDI", False) for a in liste]
    for a in liste:
        if sum(1 for x in isler if x[3]) >= boz:
            break
        b = bozuk_alinti(a["alinti"])
        if b:
            isler.append((a["belge_id"], b, "HATALI", True))
    out = []
    for i, (bid, metin, beklenen, bozuk) in enumerate(isler, 1):
        r = sayac.denetle(await _cagir(c, "ictihat_dogrula", belge_id=bid, alinti=metin))
        sonuc = r.get("sonuc") or r.get("hata")
        out.append({"sira": i, "belge_id": bid, "alinti_sha256": _sha(metin), "bozuk": bozuk, "beklenen": beklenen,
                    "sonuc": sonuc, "alinti_durumu": r.get("alinti_durumu"), "gecti": sonuc == beklenen,
                    "yanlis_pozitif": bozuk and sonuc == "TEYIT_EDILDI"})
    return out


SUZGEC_ALANLARI = ("mahkeme", "daire", "tarih_baslangic", "tarih_bitis")


async def _ilk20(c: Client, sayac: _Sayac, sorgu: str, suzgec: dict | None = None) -> tuple[list[list[str]], int | None]:
    """Ilk 20 SATIR (her satir kimlik listesi) ve kaynagin bildirdigi toplam. Ayni kunyenin ikinci belge kimligi ayni
    satirdadir (belge_idleri, TASARIM 15.3). ictihat_ara cagri basina en cok 10 satir verir, tarihli sorguda birkac sayfa
    tarar; sonraki cagri taranan sayfadan sonra baslar. Bos sayfa durdurmaz (suzgec o sayfayi bosaltmis olabilir)."""
    satirlar: list[list[str]] = []
    gorulen: set[str] = set()
    toplam: int | None = None
    sayfa = 1
    for _ in range(4):
        r = sayac.denetle(await _cagir(c, "ictihat_ara", phrase=sorgu, sayfa=sayfa, **(suzgec or {})))
        if r.get("hata"):
            break
        if toplam is None and isinstance(r.get("toplam"), int):
            toplam = r["toplam"]
        for x in r.get("sonuclar", []):
            kimlikler = [str(k) for k in (x.get("belge_idleri") or [x.get("id")]) if k]
            if kimlikler and not gorulen.intersection(kimlikler):
                gorulen.update(kimlikler)
                satirlar.append(kimlikler)
        sayfa += max(1, int(r.get("taranan_sayfa") or 1))
        if len(satirlar) >= ILK_N or not toplam or (sayfa - 1) * 10 >= toplam:
            break
    return satirlar[:ILK_N], toplam


async def sorgular(c: Client, sayac: _Sayac, liste: list[dict]) -> list[dict]:
    out = []
    for i, q in enumerate(liste, 1):
        suzgec = {k: q[k] for k in SUZGEC_ALANLARI if q.get(k)}
        satirlar, toplam = await _ilk20(c, sayac, q["sorgu"], suzgec or None)
        ids = {k for satir in satirlar for k in satir}
        kritik = [str(x) for x in q.get("kritik", [])]
        bulunan = [x for x in kritik if x in ids]
        out.append({"sira": i, "sorgu_sha256": _sha(q["sorgu"]), "suzgec": suzgec, "kaynak_toplam": toplam,
                    "ilk20_sayisi": len(satirlar), "kritik": len(kritik), "bulunan": len(bulunan),
                    "eksik": [x for x in kritik if x not in ids]})
    return out


async def dayaniklilik(c: Client, sayac: _Sayac, liste: list[dict], n: int) -> dict:
    basarili = 0
    for i in range(n):
        r = await _cagir(c, "ictihat_ara", phrase=liste[i % len(liste)]["sorgu"], sayfa=1 + i // len(liste))
        if r.get("hata") in DURUS_KODLARI or r.get("hata") == "oturum":
            return {"istenen": n, "yapilan": i + 1, "basarili": basarili, "durus": r["hata"],
                    "not": "Durulan yer kaydedildi; 429 sonrasi toparlanma canli olculmedi (kural 1), testlerde olculur."}
        basarili += 0 if r.get("hata") else 1
    return {"istenen": n, "yapilan": n, "basarili": basarili, "durus": None, "oturum_koptu": False}


BOLUMLER = ("kunye", "sahte", "alinti", "sorgu", "dayaniklilik")


async def calistir(server, girdi: dict, *, kok: Path, boz: int = 5, dayanik: int = 0, yaz=print,
                   bolumler: set[str] | None = None) -> dict:
    """bolumler: yalniz bu bolumler calisir (yeniden olcum icin; ozet hangilerinin calistigini yazar). Yok: hepsi."""
    t0 = time.monotonic()
    rapor: dict[str, Any] = {"olcum": datetime.now(timezone.utc).isoformat(timespec="seconds"), "durus": None}
    sec = set(bolumler) if bolumler else set(BOLUMLER)
    sayac = _Sayac()
    async with Client(server) as c:
        try:
            if "kunye" in sec:
                yaz("kunyeler...")
                rapor["kunyeler"] = await kunyeler(c, sayac, girdi.get("kunyeler", []), kok)
            if "sahte" in sec and girdi.get("sahte_kunyeler"):
                yaz("sahte kunyeler...")
                rapor["sahte_kunyeler"] = await sahte_kunyeler(c, sayac, girdi["sahte_kunyeler"])
            if "alinti" in sec:
                yaz("alintilar...")
                rapor["alintilar"] = await alintilar(c, sayac, girdi.get("alintilar", []), boz)
            if "sorgu" in sec:
                yaz("sorgular...")
                rapor["sorgular"] = await sorgular(c, sayac, girdi.get("sorgular", []))
            if "dayaniklilik" in sec and dayanik and girdi.get("sorgular"):
                yaz("dayaniklilik...")
                rapor["dayaniklilik"] = await dayaniklilik(c, sayac, girdi["sorgular"], dayanik)
        except _Durus as e:
            rapor["durus"] = e.kod
            yaz(f"DURUS: {e.kod} (tekrar denenmedi)")
    rapor["ozet"] = ozet(rapor, girdi)
    if sec != set(BOLUMLER):
        rapor["ozet"]["bolumler"] = [b for b in BOLUMLER if b in sec]
    rapor["sure_sn"] = round(time.monotonic() - t0, 1)
    return rapor


def ozet(rapor: dict, girdi: dict) -> dict:
    k, a, s = rapor.get("kunyeler"), rapor.get("alintilar"), rapor.get("sorgular")
    out: dict[str, Any] = {}
    if k is not None:
        out["kunye"] = {"n": len(k), "istenen": len(girdi.get("kunyeler", [])), "gecen": sum(x["gecti"] for x in k),
                        "gecti": bool(k) and len(k) == len(girdi.get("kunyeler", [])) and all(x["gecti"] for x in k)}
    if rapor.get("sahte_kunyeler") is not None:
        sk = rapor["sahte_kunyeler"]
        out["sahte"] = {"n": len(sk), "yanlis_pozitif": sum(x["yanlis_pozitif"] for x in sk), "gecti": all(x["gecti"] for x in sk)}
    if a is not None:
        gercek, bozuk = [x for x in a if not x["bozuk"]], [x for x in a if x["bozuk"]]
        out["alinti"] = {"gercek": len(gercek), "gercek_teyit": sum(x["gecti"] for x in gercek), "bozuk": len(bozuk),
                         "bozuk_hatali": sum(x["gecti"] for x in bozuk), "yanlis_pozitif": sum(x["yanlis_pozitif"] for x in a),
                         "gecti": bool(a) and all(x["gecti"] for x in a)}
    if s is not None:
        kritik, bulunan = sum(x["kritik"] for x in s), sum(x["bulunan"] for x in s)
        out["sorgu"] = {"n": len(s), "kritik": kritik, "bulunan": bulunan, "oran": round(bulunan / kritik, 3) if kritik else None,
                        "gecti": bool(kritik) and bulunan / kritik >= KAPSAM_ESIGI}
    if rapor.get("dayaniklilik"):
        d = rapor["dayaniklilik"]
        out["dayaniklilik"] = {"gecti": d["durus"] is None and d["yapilan"] == d["istenen"]}
    out["tam_olcek"] = (len(girdi.get("kunyeler", [])) >= 20 and len(girdi.get("alintilar", [])) >= 20
                        and len(girdi.get("sorgular", [])) >= 10)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--girdi", type=Path, required=True)
    ap.add_argument("--rapor", type=Path, required=True)
    ap.add_argument("--boz", type=int, default=5, help="uretilecek bozulmus alinti sayisi (varsayilan 5)")
    ap.add_argument("--dayaniklilik", type=int, default=0, help="ardisik sorgu sayisi (TASARIM 10 madde 4: 30)")
    ap.add_argument("--bolum", action="append", choices=BOLUMLER, help="yalniz bu bolum (tekrarlanabilir); yoksa hepsi")
    a = ap.parse_args(argv)
    try:
        girdi = json.loads(a.girdi.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"girdi okunamadi ({type(e).__name__})", file=sys.stderr)
        return 2
    rapor = asyncio.run(calistir(create_server(), girdi, kok=a.girdi.parent, boz=a.boz, dayanik=a.dayaniklilik,
                                 bolumler=set(a.bolum or ())))
    a.rapor.parent.mkdir(parents=True, exist_ok=True)
    a.rapor.write_text(json.dumps(rapor, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(rapor["ozet"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
