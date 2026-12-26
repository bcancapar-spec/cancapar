"""Kararlarin dayandigi kanun maddeleri: olay anlatimindan uygulanacak maddeye giden yol.

- Olaya yakin kararlarin metninden "6098 sayili ... 344. maddesi", "TBK m. 344", "ayni Kanunun 52/1-a maddesi" gibi atiflar
  okunur. Her karar bir maddeye oy verir, cok anmasi oyu az artirir; hemen her kararda gecen usul maddeleri (HMK 353 gibi) genel sikligina gore geriye duser.
- Yanlis madde, eksik maddeden pahalidir: kanunu kesin belli olmayan atif alinmaz. "TTK m. 20" ancak ayni kararda "6762 sayili
  TTK" ya da "6102 sayili TTK" ibarelerinden yalniz biri gecerse sayilir. Degistiren kanunun kendi maddesi dayanak degildir.
- Buradaki madde bir oneridir; metni ve olay tarihindeki hali resmi belgeden ayrica sinanir (server.py, mevzuat_zaman.py).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator, Optional, Sequence

from .ids import KISALTMALAR, sade_ad

_ESLE = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZÇĞİÖŞÜçğıöşü\u2019\u2018`\u00b4\u201c\u201d\u00a0\t\n\r",
                      "abcdefghijklmnopqrstuvwxyzcgiosucgiosu''''\"\"    ")
_ESLE.update({0xc2: "a", 0xe2: "a", 0xce: "i", 0xee: "i", 0xdb: "u", 0xfb: "u"})  # sapkali harfler
# Tek kanunu gosteren kisaltmalar ve adlar; degeri kanun numarasi.
_TEK = {"hmk": "6100", "humk": "1086", "cmk": "5271", "cmuk": "1412", "tbk": "6098", "tmk": "4721", "iik": "2004", "ktk": "2918",
        "smk": "6769", "fsek": "5846", "iyuk": "2577", "kmk": "634", "vuk": "213", "aatuhk": "6183", "huak": "6325",
        "turk borclar kanunu": "6098", "turk medeni kanunu": "4721", "hukuk muhakemeleri kanunu": "6100",
        "hukuk usulu muhakemeleri kanunu": "1086", "icra ve iflas kanunu": "2004", "ceza muhakemesi kanunu": "5271",
        "ceza muhakemeleri usulu kanunu": "1412", "karayollari trafik kanunu": "2918", "kat mulkiyeti kanunu": "634",
        "kamulastirma kanunu": "2942", "avukatlik kanunu": "1136", "tebligat kanunu": "7201", "imar kanunu": "3194",
        "sinai mulkiyet kanunu": "6769", "idari yargilama usulu kanunu": "2577", "anayasa": "2709"}
# Ayni kisa adi tasiyan eski ve yeni kanun: yalniz ayni kararda numarasi yazan sayilir.
_COK = ("ttk", "tck", "bk", "mk", "tkhk", "turk ticaret kanunu", "turk ceza kanunu", "borclar kanunu", "is kanunu", "medeni kanun")
_KISA = [k for k in (*_TEK, *_COK) if " " not in k and k != "anayasa"]
_UZUN = sorted([k for k in (*_TEK, *_COK) if " " in k], key=len, reverse=True)
_TUR = r"(?:kanun|yasa|khk|kararname|" + "|".join(_KISA) + r")"
_EK = r"(?:[a-z]*)(?:\s?\.?\s?'?\s?(?:n?[iu]n|n[iu]n|[iu]n)\b)?"
_DEGIL = r"(?!sayili|resmi|gazete|karar|ilam|teblig|yonetmelik|tarife|tuzuk|genelge|dosya|esas|madde)"
_AD = re.compile(
    r"(?<![\d/.])(?P<no>\d{2,5})\s*(?:sayili|s\.)\s*(?:" + _DEGIL + r"[a-z]+['.]?[\s,(\"]+){0,9}?(?P<tur>" + _TUR + r")(?![a-z]*lik)" + _EK
    + r"|(?<![a-z])(?P<uzun>" + "|".join(k.replace(" ", r"\s+") for k in _UZUN) + r")" + _EK
    + r"|(?<![a-z])(?P<kisa>" + "|".join(_KISA) + r")(?![a-z])\s?\.?\s?'?\s?(?:n?[iu]n\b)?"
    + r"|(?<![a-z])(?P<ay>anayasa)(?:'?n[iu]n|\s(?=m|\d))(?![a-z])"
    + r"|(?<![a-z])(?P<ayni>(?:(?:ayni|anilan|adi\s+gecen|sozu\s+edilen|mezkur|soz\s+konusu|bu|isbu)\s+)?(?:kanun|yasa)'?(?:un|n?[iu]n))(?![a-z])"
    # Kanun olmayan metinler: arkalarindan gelen madde onlarindir, "ayni" sozu de artik onlari gosterir.
    + r"|(?P<baska>(?:yonetmelig|yonetmelik|tarife|tuzug|tuzuk|teblig|sozlesme|sartname|genelge|protokol|tasari|yonetim\s+plan)[a-z]*)")
_NO = r"\d{1,4}(?!\d)(?:\s?/\s?[a-z0-9]{1,3}(?![a-z0-9])(?:\s?[-./]\s?[a-z0-9]{1,3}(?![a-z0-9]))*)?"
_BAG = r"(?:\s*[.,]?\s*(?:,|ve|veya|ile|ila)\s*|\s*-\s*)"
_MADDELER = re.compile(
    r"(?:\s*\([^()]{1,60}\)\s*(?:'?\s?n?[iu]n\b)?)?[\s,.'\"]*(?:nin\s|nun\s)?(?:degisik\s+)?(?P<on>(?:(?:madde|md|m)\b\s*\.?\s*:?\s*)?)"
    r"(?P<liste>(?:(?:ek|gecici|mukerrer)\s+)?(?:(?:madde|md)\s*)?" + _NO + r"(?:" + _BAG + r"(?:(?:ek|gecici|mukerrer)\s+)?" + _NO + r")*)"
    r"(?P<son>\s*\.?\s*'?\s*(?:(?:inci|nci|uncu|ncu|ucuncu|unci|nin|un|in)\b\s*)?(?:ve\s+(?:devami|muteakip)\w*\s+)?(?:madde|md\b|maddd))?")
_PARCA = re.compile(r"(?:(?P<ek>ek|gecici|mukerrer)\s+)?(?:(?:madde|md)\s*)?(?P<no>\d{1,4})(?!\d)(?:\s?/\s?(?P<alt>[a-z0-9]{1,3}))?(?:\s?[-./]\s?[a-z0-9]{1,3}(?![a-z0-9]))*")
_DEGISTIREN = re.compile(r"(?:nin|si|leri|nde|sinin)?[^.;]{0,30}?\b(?:ile|uyarinca)\s+(?:degisik|degistiril|degisen|eklen|ek\b(?!\s+\d)|yapilan\s+degisik|yururlukten|getiril|madde)")
_DEVAM = re.compile(r"[a-z']*\s*(?:,|ve|ile)\s+(?=(?:ek|gecici|mukerrer)\s+\d|\d{1,4}[^.;]{0,40}?madde)")  # "7. maddesi ile ek 5. maddesi"
AYNI_UZAKLIK = 400  # "ayni Kanun" en cok bu kadar geride anilan kanunu gosterir


def _numaralar(t: str, bulunan: list) -> dict[str, Optional[str]]:
    """Cok anlamli kisa adlar icin: bu kararda numarasiyla yazilan tek kanun; iki farkli numara varsa None."""
    out: dict[str, Optional[str]] = {}
    for m in bulunan:
        if not m["no"]:
            continue
        ad = " ".join(re.sub(r"^\d+\s*(?:sayili|s\.)\s*", "", m[0]).split())
        for k in _COK:
            if re.match(re.escape(k), ad) and not (k == "borclar kanunu" and ad.startswith("turk")):
                out[k] = m["no"] if out.get(k, m["no"]) == m["no"] else None
    # Uzun ad ile kisaltma ayni kanundur: birinin numarasi digerine de gecer.
    for k, u in (("ttk", "turk ticaret kanunu"), ("tck", "turk ceza kanunu"), ("bk", "borclar kanunu"), ("mk", "medeni kanun")):
        nolar = {out[x] for x in (k, u) if x in out}
        if nolar:
            out[k] = out[u] = nolar.pop() if len(nolar) == 1 else None
    return out


def _parcalar(liste: str) -> Iterable[str]:
    for p in _PARCA.finditer(liste):
        n = int(p["no"])
        if not 1 <= n <= 1600:
            continue
        harf = p["alt"] if p["alt"] and p["alt"].isalpha() and len(p["alt"]) == 1 and not p["ek"] else ""
        yield (p["ek"] + " " if p["ek"] else "") + str(n) + ("/" + harf if harf else "")


def _atiflar(metin: str) -> Iterator[tuple[str, int, int]]:
    """(anahtar, bas, son): her atif ve metindeki yeri."""
    ham = metin or ""
    t = ham.translate(_ESLE)
    if len(t) != len(ham):
        return
    bulunan = [m for m in _AD.finditer(t) if not (m["kisa"] and not ham[m.start("kisa"):m.end("kisa")].isupper())]
    nolar = _numaralar(t, bulunan)
    kanun: Optional[str] = None
    son = -10 ** 9
    for m in bulunan:
        if m["baska"]:
            kanun = None
            continue
        if m["no"]:
            kanun = m["no"]
        elif m["uzun"] or m["kisa"]:
            ad = " ".join((m["uzun"] or m["kisa"]).split())
            kanun = _TEK.get(ad) or nolar.get(ad)
        elif m["ay"]:
            kanun = _TEK["anayasa"]
        elif kanun is None or m.start() - son > AYNI_UZAKLIK:
            kanun = None
        son = m.end()
        if kanun is None:
            continue
        yer = m.end()
        while x := _MADDELER.match(t, yer):
            dogrudan = bool(m["kisa"]) or m["no"] and m["tur"] in _KISA  # "TCK 157/1" madde sozu olmadan da atiftir
            if not (x["son"] or x["on"].strip() or dogrudan or "madde" in x["liste"]):
                break
            if not _DEGISTIREN.match(t, x.end()):
                for k in _parcalar(x["liste"]):
                    yield f"{kanun}:{k}", m.start(), x.end()
            son = x.end()
            devam = _DEVAM.match(t, x.end())
            if not devam:
                break
            yer = devam.end()


def cikar(metin: str) -> dict[str, int]:
    """{"6098:344": kac kez}. Anahtar kanun numarasi ve madde: "5510:gecici 7", "2004:269/a"."""
    out: dict[str, int] = {}
    for k, _, _ in _atiflar(metin):
        out[k] = out.get(k, 0) + 1
    return out


def alinti(metin: str, madde: str, harfli: frozenset[str] = frozenset(), pay: int = 90) -> str:
    """Kararin o maddeyi andigi ilk yer, iki yanindaki kelimelerle; avukat kararda ayni sozu arayip bulabilir."""
    for k, bas, son in _atiflar(metin):
        if sade(k, harfli) != madde or son - bas > 100:
            continue
        a, b = max(0, bas - pay), min(len(metin), son + pay)
        while 0 < a < bas and not metin[a - 1].isspace():
            a += 1
        while son < b < len(metin) and not metin[b].isspace():
            b -= 1
        return " ".join(metin[a:b].split())
    return ""


# Katalogda eski kanun 'TÜRK TİCARET KANUNUNUN YÜRÜRLÜKTEN KALDIRILAN HÜKÜMLERİ' adiyla durur; karar 'Turk Ticaret Kanunu' der.
_KALINTI = re.compile(r"\s*kanun(?:unun|un|u)\s+yururlukten\s+kaldiril.*$")


def adi_yazan(metinler: Iterable[str], no: str, adaylar: Sequence[tuple[str, str]]) -> Optional[int]:
    """Ayni numarayi tasiyan mevzuattan (tur, ad) hangisini kararlar adiyla ya da turuyle aniyor; tek degilse None."""
    adlar = [_KALINTI.sub(" kanunu", sade_ad(ad)) for _, ad in adaylar]
    basi = [re.sub(r"\s*kanunu?$", "", ad).replace(" ", "")[:20] for ad in adlar]
    kisa = [tuple(k for k, v in KISALTMALAR.items() if v == ad) for ad in adlar]
    turu = {t: [i for i, (x, _) in enumerate(adaylar) if x == t] for t in ("KANUN", "KHK", "CB_KARARNAME")}
    sayili = re.compile(rf"(?<![\d/.]){re.escape(no)}\s*(?:sayili|s\.)\s*")
    anilan: set[int] = set()
    for metin in metinler:
        t = (metin or "").translate(_ESLE)
        for m in sayili.finditer(t):
            dvm = re.sub(r"[^a-z0-9]", "", t[m.end():m.end() + 80])
            adli = {i for i, b in enumerate(basi) if dvm.startswith((b, *kisa[i]))}
            tur = ("KHK" if dvm.startswith(("khk", "kanunhukmunde")) else "CB_KARARNAME" if dvm.startswith("cumhurbaskanligikararname")
                   else "KANUN" if dvm.startswith(("kanun", "yasa")) else "")
            anilan |= adli or (set(turu[tur]) if tur and len(turu[tur]) == 1 else set())
    return anilan.pop() if len(anilan) == 1 else None


def adi_geciyor(metin: str, ad: str) -> bool:
    """Kanunun tam adi ya da kisaltmasi kararin herhangi bir yerinde yaziyor mu ("5846 sayili Yasa ... FSEK")."""
    tam = _KALINTI.sub(" kanunu", sade_ad(ad))
    t = (metin or "").translate(_ESLE)
    taban = re.sub(r"[^a-z0-9]", "", re.sub(r"^turkiye cumhuriyeti ", "", re.sub(r"\s*kanunu?$", "", tam)))
    return bool(taban) and taban in re.sub(r"[^a-z0-9]", "", t) or any(
        re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", t) for k, v in KISALTMALAR.items() if v == tam)


def sade(madde: str, harfli: frozenset[str]) -> str:
    """'6100:115/f' bir benttir, '2004:269/a' maddedir: harf, resmi metinde boyle bir madde yoksa atilir."""
    return madde if "/" not in madde or madde in harfli else madde.split("/")[0]


@dataclass(frozen=True)
class Siklik:
    """Bir maddenin butun arsivde kac kararda gectigi (orneklem); her kararda gecen madde olayi ayirt etmez."""
    n: int
    df: dict[str, int]
    harfli: frozenset[str] = frozenset()  # resmi metinde gercekten "269/a" bicimli madde olanlar

    def agirlik(self, madde: str) -> float:
        return math.log((self.n + 1) / (self.df.get(madde, 0) + 1))


@lru_cache(1)
def paketli_siklik() -> Siklik:
    d = json.loads(Path(__file__).with_name("madde_sikligi.json").read_text(encoding="utf-8"))
    return Siklik(d["karar"], d["df"], frozenset(d["harfli"]))


# Ust mahkemenin kendi kararina dayanak yaptigi maddeler (istinaf, temyiz, bozma); olaya uygulanacak kural genelde bunlar degildir.
_KANUN_YOLU = {"2577": range(45, 56), "6100": range(341, 382), "5271": range(260, 324), "5320": range(8, 9)}
_KANUN_YOLU_GECICI = ("6100:gecici 3", "2577:gecici 8")


def kanun_yolu(madde: str) -> bool:
    kanun, _, no = madde.partition(":")
    no = no.split("/")[0]
    return madde in _KANUN_YOLU_GECICI or no.isdigit() and int(no) in _KANUN_YOLU.get(kanun, ())


def sirala(kararlar: Sequence[tuple[str, str]], siklik: Siklik, en_cok: int = 10) -> list[dict]:
    """kararlar: (kimlik, metin), olaya yakinlik sirasiyla. Doner: madde, puan, o maddeye dayanan kararlar."""
    puan: dict[str, float] = {}
    anan: dict[str, list[str]] = {}
    for sira, (kimlik, metin) in enumerate(kararlar[:OY_KARARI]):
        kez: dict[str, int] = {}
        for x, n in cikar(metin).items():
            k = sade(x, siklik.harfli)
            kez[k] = kez.get(k, 0) + n
        for k, n in kez.items():
            puan[k] = puan.get(k, 0.0) + min(1.5, 1 + math.log(n)) / (SIRA_SABITI + sira)  # tek karar iki karardan agir basamaz
            anan.setdefault(k, []).append(kimlik)
    sonuc = [{"madde": k, "puan": round(p * siklik.agirlik(k) * (KANUN_YOLU_AGIRLIGI if kanun_yolu(k) else 1), 4), "kararlar": anan[k]} for k, p in puan.items()]
    return sorted(sonuc, key=lambda x: (-x["puan"], x["madde"]))[:en_cok]


# Olcum (48 olay, 2026-12-23, tools/olay_madde_olc.py): 20 sira sabiti ve 0,25 ile dogru madde ilk 5'te 38, ilk 8'de 39 olayda.
OY_KARARI, SIRA_SABITI, KANUN_YOLU_AGIRLIGI = 150, 20, 0.25
