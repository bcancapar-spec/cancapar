"""Mevzuati adindan, maddesini konusundan bulma: siteye hangi turlerle ve hangi sozcuklerle sorulacagi, donen adlarin elenmesi, belge
icinde ilgili maddenin secilmesi. Ag yok.

Site adi sozcukleri yan yana ve sirasiyla arar (sources/mevzuat.py'deki olcum). Avukat adi eksik ya da baska sirayla yazdiginda yazilan
ifade bos doner; o zaman addan iki sozcuk, sonra tek sozcuk sorulur (en cok uc istek) ve donen adlar burada butun sozcuklere gore elenir.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from typing import Optional, Sequence

from .madde_dizini import _kokler, madde_yazimi
from .normalize import ascii_katla, fold_with_map

# Listesi programla gelmeyen, sitede aranan turler. UY (universite yonetmelikleri, 5.740 kayit) yalniz sorulunca eklenir.
SITE_TURLERI = ("KKY", "TEBLIGLER", "CB_KARAR", "CB_GENELGE")
UNIVERSITE = "UY"
BUTUN_TURLER = frozenset({"KANUN", "KHK", "CB_KARARNAME", "TUZUK", "YONETMELIK", "CB_YONETMELIK", "MULGA", "MULGA_KHK", "MULGA_CBK",
                          *SITE_TURLERI, UNIVERSITE})
_TUR_SOZLERI = (  # sirayla: ifadedeki tur sozu -> sorulacak turler
    (re.compile(r"\byonetmeli[kg]"), ("KKY", "YONETMELIK", "CB_YONETMELIK")),
    (re.compile(r"\bteblig(?!at)"), ("TEBLIGLER",)),
    (re.compile(r"\bgenelge"), ("CB_GENELGE",)),
    (re.compile(r"\bkarar(?:i|lar|lari)?\b"), ("CB_KARAR",)),
)
_LISTELI_SOZLER = (  # listesi yerelde duran turler; liste tamsa siteye gidilmez
    (re.compile(r"\bkanun(?!\w* hukmunde)|\byasa|\banayasa"), ("KANUN",)),
    (re.compile(r"\btuzu[kg]"), ("TUZUK",)),
    (re.compile(r"\bkhk\b|\bkanun hukmunde"), ("KHK",)),
    (re.compile(r"\bcumhurbaskanligi kararname|\bcbk\b"), ("CB_KARARNAME",)),
)
_ZAYIF = frozenset("ve ile veya ya da ait dair iliskin hakkinda uygulama uygulanmasi uygulanmasina usul usulu esas esaslar esaslari ilgili "
                   "sayili resmi genel".split())
_SOZCUK = re.compile(r"[^\W_]+")


def turler(ifade: str, elde_var: bool = False) -> tuple[str, ...]:
    """Ifadenin gosterdigi turler. Tur sozu yoksa butun turler; yerelde sonuc varken Cumhurbaskani kararlari (cogu kamulastirma) eklenmez."""
    k = ascii_katla(ifade)
    bulunan = [t for desen, ts in _TUR_SOZLERI if desen.search(k) for t in ts]
    if not bulunan:
        bulunan = [t for desen, ts in _LISTELI_SOZLER if desen.search(k) for t in ts] or [
            "KANUN", "KHK", "CB_KARARNAME", *(t for t in SITE_TURLERI if t != "CB_KARAR" or not elde_var)]
    if "KKY" in bulunan and (re.search(r"\buniversite", k) or not re.search(r"[a-z]", k)):  # yalniz numara: butun turler
        bulunan.append(UNIVERSITE)
    return tuple(dict.fromkeys(bulunan))


def site_ture_ait(ifade: str) -> bool:
    """Ifade yonetmelik, teblig, genelge ya da karar adi mi."""
    k = ascii_katla(ifade)
    return any(desen.search(k) for desen, _ in _TUR_SOZLERI)


_GENELGE_SAYISI = re.compile(r"(20\d\d) ?/ ?(\d{1,3})(?!\d)")
_GENELGE_BASLIGI = re.compile(r"(?im)^[ \t]*(?:genelge[ \t:]*)?(?:no|sayi|say\u0131)?[ \t:]*(20\d\d)[ \t]*/[ \t]*(\d{1,3})[ \t]*$")
_BASLIK_BOYU = 1200


def genelge_sayisi(ifade: str) -> Optional[tuple[str, str]]:
    """'2026/9 sayili Cumhurbaskanligi Genelgesi' -> ('2026', '9'). Baska sozcuk (SGK, tarih, ikinci sayi) varsa None: baska kurumun
    ayni sayili genelgesi olabilir."""
    k = " ".join(ascii_katla(ifade).split())
    m = _GENELGE_SAYISI.search(k)
    if not m or not re.search(r"\bgenelge", k):
        return None
    kalan = _SOZCUK.findall(k[:m.start()] + " " + k[m.end():])
    izinli = ("genelge", "sayili", "no", "nolu", "numarali", "cumhurbaskanligi", "cumhurbaskani", "cb")
    if any(not (w.startswith("genelge") or w in izinli) for w in kalan):
        return None
    return m[1], str(int(m[2]))


def genelge_basligi(metin: str) -> str:
    """Genelge metninin kendi sayisi ('2026/9'): basta, satirda tek basina yazar. Metindeki baska genelge atiflari sayilmaz."""
    m = _GENELGE_BASLIGI.search(metin[:_BASLIK_BOYU])
    return f"{m[1]}/{int(m[2])}" if m else ""


def _tur_sozu(kelime: str) -> bool:
    return any(desen.match(kelime) for desen, _ in _TUR_SOZLERI + _LISTELI_SOZLER)


def sorgular(ifade: str) -> list[str]:
    """Siteye sirayla sorulacak adlar: yazildigi gibi; ilk yan yana iki anlamli sozcuk; en uzun sozcuk."""
    tam = " ".join(ifade.split())[:200]
    kelimeler = _SOZCUK.findall(tam)
    anlamli = [len(w) > 2 and (k := ascii_katla(w)) not in _ZAYIF and not _tur_sozu(k) for w in kelimeler]
    ikili = next((f"{a} {b}" for a, b, x, y in zip(kelimeler, kelimeler[1:], anlamli, anlamli[1:]) if x and y), "")
    uzun = max((w for w, x in zip(kelimeler, anlamli) if x), key=len, default="")
    return list(dict.fromkeys(q for q in (tam, ikili, uzun) if q))


def _ayni_kok(a: str, b: str) -> bool:
    if a == b:
        return True
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= max(3, min(len(a), len(b)) - 1)


def uyanlar(ifade: str, adlar: list[tuple[str, str]], en_cok: int = 20) -> list[str]:
    """Yerel listeden (kimlik, katlanmis ad) ifadeye uyan kimlikler; kisa, yani ozgul ad once."""
    return [i for _, i in sorted((len(ad), i) for i, ad in adlar if uyuyor(ifade, ad))[:en_cok]]


def uyuyor(ifade: str, ad: str) -> bool:
    """Ifadedeki her anlamli sozcugun koku adda geciyor mu (sira onemsiz). Tur sozu aranmaz: tur zaten suzuldu, genelge adinda yazmaz."""
    aranan = _aranan(ifade)
    adda = _SOZCUK.findall(ascii_katla(ad)) if aranan else []
    return bool(adda) and all(any(_ayni_kok(w, a) for a in adda) for w in aranan)


@lru_cache(maxsize=64)
def _aranan(ifade: str) -> tuple[str, ...]:
    return tuple(w for w in _SOZCUK.findall(ascii_katla(ifade)) if w not in _ZAYIF and not any(d.match(w) for d, _ in _TUR_SOZLERI))


BASLIK_AGIRLIGI = 3.0
_DOYUM, _UZUNLUK = 1.2, 0.5  # sozcuk tekrari ve madde uzunlugu etkisini sinirlar (BM25 bicimi)
_ESIK = 0.35  # belgede gecen sorgu sozcuklerinin agirlikca bu kadari maddede yoksa madde onerilmez
_PARCA = 300
_RRF, _ANLAM_LISTESI = 20, 60  # iki siralamanin birlesimi (olcumdeki degerler)


def anlam_metni(m) -> str:
    """Maddenin modele okutulan metni: basligi ve basi."""
    return ((m.baslik or "") + ". " + " ".join(m.metin.split()))[:1400]


def maddelerde_ara(maddeler: list, ifade: str, en_cok: int = 6, yakinlik: Optional[Sequence[float]] = None) -> list[dict]:
    """Belgenin ifadeye en yakin maddeleri. yakinlik: maddelerin ifadeye anlam yakinligi (varsa); iki siralama birlestirilir.
    Olcum (2026-12-26, TBK, IIK, TMK, Is Kanunu; 44 konu): dogru madde ilk sirada 16'dan 22'ye, ilk altida 31'den 36'ya cikti."""
    kelime = _kelimeyle(maddeler, ifade)
    if yakinlik is None:
        return kelime[:en_cok]
    by_madde = {x["madde"]: x for x in kelime[:_ANLAM_LISTESI]}
    anlam = sorted(range(len(maddeler)), key=lambda i: -yakinlik[i])[:_ANLAM_LISTESI]
    puan: dict[str, float] = {}
    for i, ad in enumerate(by_madde):
        puan[ad] = 1 / (_RRF + i)
    for i, j in enumerate(anlam):
        m = maddeler[j]
        ad = madde_yazimi(m.etiket)
        by_madde.setdefault(ad, {"madde": ad, "baslik": m.baslik, "yururlukte": m.yururlukte, "aynen_geciyor": False, "parca": _parca(m.metin, 0)})
        puan[ad] = puan.get(ad, 0.0) + 1 / (_RRF + i)
    return [by_madde[ad] for ad in sorted(puan, key=lambda a: -puan[a])][:en_cok]


def gecmeyen(maddeler: list, ifade: str) -> list[str]:
    """Ifadenin, belgenin hicbir maddesinde ve basliginda gecmeyen sozcukleri (ek farki sayilmaz)."""
    var = {k for m in maddeler for k in _kokler(f"{m.baslik or ''} {m.metin}")}
    return list(dict.fromkeys(w for w in re.findall(r"\w+", ifade) if (k := _kokler(w)) and not var.intersection(k)))


def _kelimeyle(maddeler: list, ifade: str) -> list[dict]:
    """Kelimeye gore butun uygun maddeler. Aynen gecen ifade one gelir; sozcukler belgedeki seyrekligiyle tartilir."""
    aranan = set(_kokler(ifade))
    if not aranan or not maddeler:
        return []
    kokler = []
    for m in maddeler:
        c = Counter(_kokler(m.metin))
        for k in set(_kokler(m.baslik or "")):
            c[k] += BASLIK_AGIRLIGI
        kokler.append(c)
    n = len(maddeler)
    df = {k: sum(1 for c in kokler if k in c) for k in aranan}
    aranan = {k for k in aranan if df[k]}
    if len(aranan) * 3 < len(df):  # sorulan sozcuklerin cogu belgede hic yok: konu baska mevzuatta
        return []
    agirlik = {k: math.log(1 + (n - df[k] + 0.5) / (df[k] + 0.5)) for k in aranan}
    toplam = sum(agirlik.values())
    ort = sum(sum(c.values()) for c in kokler) / n or 1.0
    duz = fold_with_map(" ".join(ifade.split()), "full")[0]
    puanli = []
    for i, (m, c) in enumerate(zip(maddeler, kokler)):
        katli, harita = fold_with_map(m.metin, "full")
        yer = katli.find(duz) if len(duz) >= 8 else -1
        var = [k for k in aranan if k in c]
        if yer < 0 and sum(agirlik[k] for k in var) < _ESIK * toplam:
            continue
        boy = 1 - _UZUNLUK + _UZUNLUK * sum(c.values()) / ort
        puan = sum(agirlik[k] * c[k] * (1 + _DOYUM) / (c[k] + _DOYUM * boy) for k in var)
        puanli.append(((yer < 0, -puan, i), m, harita[yer] if yer >= 0 else _ilk_yer(m.metin, var, agirlik), yer >= 0))
    puanli.sort(key=lambda x: x[0])
    return [{"madde": madde_yazimi(m.etiket), "baslik": m.baslik, "yururlukte": m.yururlukte, "aynen_geciyor": aynen,
             "parca": _parca(m.metin, yer)} for _, m, yer, aynen in puanli]


def _ilk_yer(metin: str, kokler: list[str], agirlik: dict[str, float]) -> int:
    """Aranan sozcuklerin en yogun gectigi parcanin basi."""
    yerler = [(w.start(), k[0]) for w in re.finditer(r"\w+", metin) if (k := _kokler(w[0])) and k[0] in kokler]
    if not yerler:
        return 0
    return max(yerler, key=lambda a: (sum(agirlik[k] for k in {k for y, k in yerler if a[0] <= y < a[0] + _PARCA}), -a[0]))[0]


def _parca(metin: str, yer: int) -> str:
    bas = max(0, yer - 60)
    while bas > 0 and not metin[bas - 1].isspace():
        bas -= 1
    son = min(len(metin), bas + _PARCA)
    return ("..." if bas else "") + " ".join(metin[bas:son].split()) + ("..." if son < len(metin) else "")
