"""Turkce hukuk metni normallestirme: esas/karar no, daire kodu, kunye, tarih, eslestirme katlama."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

# --------------------------------------------------------------------------- tarih


def parse_date(s: str | None) -> Optional[date]:
    """YYYY-MM-DD, ISO (T ile), DD.MM.YYYY, DD/MM/YYYY kabul eder. Bos/gecersiz -> None."""
    if not s:
        return None
    s = s.strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})[./](\d{1,2})[./](\d{4})", s)
    if m:
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            return None
    return None


def fmt_tr(d: Optional[date]) -> str:
    return d.strftime("%d.%m.%Y") if d else ""


_SAPKASIZ = {0xE2: "a", 0xEE: "i", 0xFB: "u", 0xC2: "A", 0xCE: "I", 0xDB: "U"}  # sapkali harfin kod noktasi -> sade harf


def canonical_phrase(s: str) -> str:
    """Arama ifadesinin kanonik bicimi: NFC + bosluk dizisi tek bosluk; harf/tirnak korunur, yalniz sapka kalkar.
    Bedesten a, i, u uzerinde sapka bulunan ifadeyi butunuyle reddeder (canli olcum 2026-12-22: 'vekaletname' 1511 karar,
    sapkali yazimi FMTY=ERROR)."""
    return " ".join(unicodedata.normalize("NFC", s or "").translate(_SAPKASIZ).split())


# --------------------------------------------------------------------------- esas / karar no


@dataclass(frozen=True)
class CaseNo:
    year: int
    seq: str  # "35162" ya da bilesik "5-859" (HGK/CGK/BGK)

    def __str__(self) -> str:
        return f"{self.year}/{self.seq}"


_NO_RE = re.compile(r"(\d{4})\s*/\s*(\d+(?:\s*-\s*\d+)?)")


def parse_no(s: str | None) -> Optional[CaseNo]:
    if not s:
        return None
    m = _NO_RE.search(s)
    if not m:
        return None
    return CaseNo(int(m[1]), re.sub(r"\s+", "", m[2]))


# Kullanicinin verdigi esas/karar numarasi yalniz bu bicimde olabilir: YYYY/sira ya da YYYY/sira-sira (HGK/CGK).
# Sira en fazla 7 hane: 11 haneli TCKN ya da telefon gibi kisisel veri numara kiliginda upstream'e gidemez (TASARIM 7).
_NO_FULL_RE = re.compile(r"^\d{4}\s*/\s*\d{1,7}(?:\s*-\s*\d{1,7})?$")


def is_case_no(s: str | None) -> bool:
    return bool(s) and bool(_NO_FULL_RE.match(s.strip()))


def no_equal(a: str | None, b: str | None) -> bool:
    pa, pb = parse_no(a), parse_no(b)
    return pa is not None and pa == pb


# Hukuk ve Ceza Genel Kurulu: kararin metni esas numarasini daire numarasiyla yazar (2011/1-43), kayit yalniz sirayla (2011/43).
# Olcum 2026-12-22 (veri seti, 43.970 karar): 11.586 kararda boyle. Ayni yil ve sirada iki ayri daire numarasi 27 cift,
# hicbirinde karar numarasi ayni degil.
ONEKLI_KURUL = frozenset({"HGK", "CGK"})
_KURUL_NO = re.compile(r"(\d{4})\s*/\s*(?:(\d+|[YK]YB)\s*-\s*)?(\d+)")


def esas_uyumu(yazilan: str | None, kayitli: str | None, birim_kodu: str | None) -> Optional[bool]:
    """True: ayni karar numarasi (Genel Kurul'da daire numarasini yazmamak yanlis degildir) | False: farkli
    | None: yil ve sira ayni, ama yazilandaki daire numarasi kayitta yok; ancak kararin metninden denetlenir."""
    if no_equal(yazilan, kayitli):
        return True
    y, k = (_KURUL_NO.match((s or "").strip()) for s in (yazilan, kayitli))
    if birim_kodu not in ONEKLI_KURUL or not (y and k) or (y[1], y[3]) != (k[1], k[3]):
        return False
    if y[2] and k[2]:
        return y[2] == k[2]
    return None if y[2] else True


def compose_no(year: int | None, seq: int | None, fallback: str | None) -> str:
    """Upstream bazen esasNo'yu bos, yil/sira alanlarini dolu dondurur."""
    if fallback and fallback.strip():
        return fallback.strip()
    if year and seq:
        return f"{year}/{seq}"
    return ""


# --------------------------------------------------------------------------- daire / kurul kodu


def tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def ascii_katla(s: str | None) -> str:
    """Ad aramasi icin GENIS katlama: Turkce kucuk harf + tum diyakritikler atilir (c/g/o/s/u, i/ı -> i).
    Yalniz aday bulmak icindir (katalog adinda arama); kesinlik gerektiren karsilastirmada kullanilmaz."""
    t = unicodedata.normalize("NFKD", tr_lower(s or "")).replace("ı", "i")
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def birim_norm(s: str | None) -> str:
    """Birim adi karsilastirma bicimi: Turkce kucuk harf, tek bosluk. Kod (H5) mahkemeyi kaybettigi icin
    istinaf/yerel kararlarda tekilleme ve teyit tam ada bakar."""
    return re.sub(r"\s+", " ", tr_lower(s or "")).strip()


# Birim kaydi (S13): NOTICE kapsamindaki turev esleme listesinin yerine ozgun kayit. Ad, mahkeme turu ve tanima ifadesi
# tek yerde durur; BIRIM_NAMES, tanima sirasi ve mahkeme turu bu kayittan turetilir. Adlar upstream `birimAdi`
# degerleridir (arayuz olgusu: Bedesten bu dizeyle suzer). Davranis tests/test_s13_karakterizasyon.py ile sabittir.

YARGITAY, DANISTAY = "YARGITAYKARARI", "DANISTAYKARAR"


@dataclass(frozen=True)
class Birim:
    kod: str
    ad: str
    mahkeme: str


@dataclass(frozen=True)
class DaireAilesi:
    """Numarali daireler: kod = harf + sira ('H11'), ad = 'sira. ek' ('11. Hukuk Dairesi')."""
    harf: str
    ek: str
    son_sira: int
    mahkeme: str
    tanima: str  # metinde sira numarasindan hemen sonra gelen ifade (kucuk harf, regex)


@dataclass(frozen=True)
class Kurul:
    kod: str
    ad: str
    mahkeme: str
    ifadeler: tuple[str, ...] = ()  # kucuk harfli metinde aranan ad parcalari
    kisaltma_metinde: bool = False  # kod serbest metinde ayri kelime olarak gecerse de taninir ('Yargitay HGK')


DAIRE_AILELERI: tuple[DaireAilesi, ...] = (
    DaireAilesi("H", "Hukuk Dairesi", 23, YARGITAY, r"(?:hukuk\s*daire\w*|h\.?\s*d\.?(?![a-zçğıöşü]))"),
    DaireAilesi("C", "Ceza Dairesi", 23, YARGITAY, r"(?:ceza\s*daire\w*|c\.?\s*d\.?(?![a-zçğıöşü]))"),
    DaireAilesi("D", "Daire", 17, DANISTAY, r"daire"),
)

_AYIM_AD = "Askeri Yüksek İdare Mahkemesi"
AYIM_DAIRE_SAYISI = 3

KURULLAR: tuple[Kurul, ...] = (
    Kurul("HGK", "Hukuk Genel Kurulu", YARGITAY, ("hukuk genel kurulu",), True),
    Kurul("CGK", "Ceza Genel Kurulu", YARGITAY, ("ceza genel kurulu",), True),
    Kurul("BGK", "Büyük Genel Kurulu", YARGITAY, ("büyük genel kurulu",), True),
    Kurul("HBK", "Hukuk Daireleri Başkanlar Kurulu", YARGITAY, ("hukuk daireleri başkanlar kurulu",), True),
    Kurul("CBK", "Ceza Daireleri Başkanlar Kurulu", YARGITAY, ("ceza daireleri başkanlar kurulu",), True),
    Kurul("DBGK", "Büyük Gen.Kur.", DANISTAY, ("büyük gen",), True),
    Kurul("IDDK", "İdare Dava Daireleri Kurulu", DANISTAY, ("idare dava daireleri kurulu", "idari dava daireleri kurulu"), True),
    Kurul("VDDK", "Vergi Dava Daireleri Kurulu", DANISTAY, ("vergi dava daireleri kurulu",), True),
    Kurul("IBK", "İçtihatları Birleştirme Kurulu", DANISTAY, ("içtihatları birleştirme",), True),
    Kurul("IIK", "İdari İşler Kurulu", DANISTAY, ("idari işler kurulu",), True),
    Kurul("DBK", "Başkanlar Kurulu", DANISTAY, ("başkanlar kurulu",)),
    Kurul("AYIM", _AYIM_AD, DANISTAY),
    Kurul("AYIMDK", f"{_AYIM_AD} Daireler Kurulu", DANISTAY, ("askeri yüksek idare mahkemesi daireler kurulu",)),
    Kurul("AYIMB", f"{_AYIM_AD} Başsavcılığı", DANISTAY, ("askeri yüksek idare mahkemesi başsavcılığı",)),
)


def _kayit_kur() -> dict[str, Birim]:
    kayit: dict[str, Birim] = {}
    for aile in DAIRE_AILELERI:
        for n in range(1, aile.son_sira + 1):
            kayit[f"{aile.harf}{n}"] = Birim(f"{aile.harf}{n}", f"{n}. {aile.ek}", aile.mahkeme)
    for k in KURULLAR:
        kayit[k.kod] = Birim(k.kod, k.ad, k.mahkeme)
    for n in range(1, AYIM_DAIRE_SAYISI + 1):
        kayit[f"AYIM{n}"] = Birim(f"AYIM{n}", f"{_AYIM_AD} {n}. Daire", DANISTAY)
    return kayit


_KAYIT: dict[str, Birim] = _kayit_kur()
BIRIM_NAMES: dict[str, str] = {k: b.ad for k, b in _KAYIT.items()}

# Kurul ad parcalari en uzundan (en ozgulden) kisaya denenir: 'hukuk daireleri baskanlar kurulu' 'baskanlar kurulu'ndan,
# 'buyuk genel kurulu' 'buyuk gen'den once. Esit uzunlukta kayit sirasi korunur.
_KURUL_IFADELERI: list[tuple[str, str]] = sorted(
    ((ifade, k.kod) for k in KURULLAR for ifade in k.ifadeler), key=lambda x: -len(x[0]))
_KISALTMA_DESENI = re.compile(
    r"\b(" + "|".join(sorted((k.kod for k in KURULLAR if k.kisaltma_metinde), key=len, reverse=True)) + r")\b")
_AYIM_ANILDI = re.compile(tr_lower(_AYIM_AD) + r"|\bay[iı]m\b")  # tam ad ya da AYIM kisaltmasi
_AYIM_DAIRE_DESENI = re.compile(r"(?:" + _AYIM_ANILDI.pattern + r")\s*(\d)\s*\.?\s*daire")
_AILE_HARFI = {a.harf: a for a in DAIRE_AILELERI}
# Metinde acikca anilan mahkeme (ASCII yazim dahil). Anilan mahkemeyle celisen kod hic donmez: Yargitay diye sorulan
# kurulun Danistay'da aranmasi yanlis-pozitiftir. Iki mahkeme birden anilirsa tahmin yapilmaz.
_MAHKEME_ADLARI = ((re.compile(r"yarg[ıi]tay"), YARGITAY), (re.compile(r"dan[ıi][şs]tay"), DANISTAY))

_GECMEZ = object()  # taniyici bu metni sahiplenmedi; siradaki denenir. None ise "sahiplendi ama gecerli kod yok".


def _kod_bicimi(s: str) -> str:
    """Kod karsilastirma bicimi: buyuk harf; noktali I ve birlesik nokta duz I olur ('İDDK' -> 'IDDK')."""
    return s.upper().replace("İ", "I").replace("\u0307", "")


def _uyar(kod: str, mahkeme: Optional[str]) -> bool:
    return mahkeme is None or _KAYIT[kod].mahkeme == mahkeme


def _kod_olarak(ham: str, kucuk: str, mahkeme: Optional[str]):
    aday = _kod_bicimi(ham).replace(" ", "")
    return aday if aday in _KAYIT and _uyar(aday, mahkeme) else _GECMEZ


def _kurul_adi(ham: str, kucuk: str, mahkeme: Optional[str]):
    for ifade, kod in _KURUL_IFADELERI:
        if ifade in kucuk and _uyar(kod, mahkeme):
            return kod
    return _GECMEZ


def _ayim(ham: str, kucuk: str, mahkeme: Optional[str]):
    if not _uyar("AYIM", mahkeme) or not _AYIM_ANILDI.search(kucuk):
        return _GECMEZ
    m = _AYIM_DAIRE_DESENI.search(kucuk)
    if m and f"AYIM{m[1]}" in _KAYIT:
        return f"AYIM{m[1]}"
    return "AYIM"  # daire numarasi yok ya da taninmiyor: mahkemenin kendisi


def _numarali(aile: DaireAilesi):
    desen = re.compile(r"(\d{1,2})\s*\.?\s*" + aile.tanima)

    def tani(ham: str, kucuk: str, mahkeme: Optional[str]):
        if mahkeme is not None and aile.mahkeme != mahkeme:
            return _GECMEZ
        m = desen.search(kucuk)
        if not m:
            return _GECMEZ
        kod = f"{aile.harf}{int(m[1])}"
        return kod if kod in _KAYIT else None  # aralik disi sira: tahmin yok

    return tani


def _kisaltma(ham: str, kucuk: str, mahkeme: Optional[str]):
    for m in _KISALTMA_DESENI.finditer(_kod_bicimi(ham)):
        if _uyar(m.group(1), mahkeme):
            return m.group(1)
    return _GECMEZ


_TANIYICILAR = (_kod_olarak, _kurul_adi, _ayim, *(_numarali(a) for a in DAIRE_AILELERI), _kisaltma)


def canonical_birim(text: str | None) -> Optional[str]:
    """'11. Hukuk Dairesi' / '11. HD' / 'H11' / 'HGK' / '3. Daire' -> kod ('H11', 'HGK', 'D3'). Taninmazsa None.
    Metinde Yargitay ya da Danistay aniliyorsa yalniz o mahkemenin kodu doner; ikisi birden aniliyorsa None."""
    if not text:
        return None
    ham = text.strip()
    kucuk = re.sub(r"\s+", " ", tr_lower(ham))
    anilan = {m for desen, m in _MAHKEME_ADLARI if desen.search(kucuk)}
    if len(anilan) > 1:
        return None
    mahkeme = next(iter(anilan), None)
    for tani in _TANIYICILAR:
        sonuc = tani(ham, kucuk, mahkeme)
        if sonuc is not _GECMEZ:
            return sonuc
    return None


_BAM_KISALTMASI = re.compile(r"\bB\s?\.?\s?A\s?\.?\s?M\b\.?", re.I)
_BIM_KISALTMASI = re.compile(r"\bB\s?\.?\s?[İIiı]\s?\.?\s?M\b\.?")
_YUKSEK_MAHKEME_SOZU = re.compile(r"\b(?:t\s?\.?\s?c|yarg[ıi]tay\w*|dan[ıi][şs]tay\w*|say[ıi]n|kapat[ıi]lan|ba[şs]kanl[ıi]\w*|daire\w*|karar[ıi]?|"
                                  r"hukuk|ceza|genel|kurul\w*|hd|cd|[hcd]\d{1,2}|h|c|d|k|y|ve)\b")


def daire_acik(text: str) -> str:
    """Mahkeme kisaltmasini acar: 'Ankara BAM 11. HD' istinaf dairesidir, Yargitay 11. Hukuk Dairesi degildir."""
    return _BIM_KISALTMASI.sub("Bölge İdare Mahkemesi", _BAM_KISALTMASI.sub("Bölge Adliye Mahkemesi", text))


def baska_mahkeme_sozu(text: str, kod: str | None) -> str:
    """Yargitay ya da Danistay dairesi olarak cozulen adda artan sozcukler ('Ankara', 'Sayistay'): bos degilse ad baska bir
    mahkemeye ait olabilir ve kod teyide yetmez."""
    if not kod or kod.startswith("AYIM"):
        return ""
    k = tr_lower(re.sub(r"['\u2019]\w*", " ", text))
    if kod in _KAYIT:
        for ifade in sorted((tr_lower(_KAYIT[kod].ad), *(i for i, c in _KURUL_IFADELERI if c == kod)), key=len, reverse=True):
            k = k.replace(ifade, " ")
        k = re.sub(rf"\b{tr_lower(kod)}\b|\b{kod.lower()}\b", " ", k)
    return " ".join(re.sub(r"[\d\W_]+", " ", _YUKSEK_MAHKEME_SOZU.sub(" ", k)).split())


def birim_full_name(code: str | None) -> str:
    """Upstream'e gonderilecek tam ad. 'ALL'/bos -> ''."""
    if not code or code == "ALL":
        return ""
    return BIRIM_NAMES.get(code, code)


def court_types_for_birim(code: str | None) -> list[str]:
    """Daire kodundan upstream itemType listesi. Kayitta olmayan kod: aile harfi + sira ya da AYIM oneki ile."""
    if not code:
        return []
    b = _KAYIT.get(code)
    if b:
        return [b.mahkeme]
    aile = _AILE_HARFI.get(code[0])
    if aile and code[1:].isdigit():
        return [aile.mahkeme]
    if code.startswith("AYIM"):
        return [DANISTAY]
    return []


# --------------------------------------------------------------------------- kunye


@dataclass
class Kunye:
    birim: Optional[str] = None
    esas: Optional[CaseNo] = None
    karar: Optional[CaseNo] = None
    tarih: Optional[date] = None


def parse_kunye(text: str) -> Kunye:
    """Serbest kunye metninden alanlari cikarir.

    Orn: 'Yargıtay 11. Hukuk Dairesi, E. 2021/35162, K. 2021/9017, T. 05.10.2021'
         '2021/35162 E., 2021/9017 K.'  /  'E.2021/35162 K.2021/9017'
    """
    k = Kunye()
    k.birim = canonical_birim(text)
    esas = re.search(r"(?:\bE\.?\s*(\d{4}\s*/\s*\d+(?:\s*-\s*\d+)?))|(?:(\d{4}\s*/\s*\d+(?:\s*-\s*\d+)?)\s*E\b(?!\.?\s*\d{4}\s*/))", text)
    karar = re.search(r"(?:\bK\.?\s*(\d{4}\s*/\s*\d+(?:\s*-\s*\d+)?))|(?:(\d{4}\s*/\s*\d+(?:\s*-\s*\d+)?)\s*K\b(?!\.?\s*\d{4}\s*/))", text)
    if esas:
        k.esas = parse_no(esas.group(1) or esas.group(2))
    if karar:
        k.karar = parse_no(karar.group(1) or karar.group(2))
    d = re.search(r"\b(\d{1,2}[./]\d{1,2}[./]\d{4})\b", text)
    if d:
        k.tarih = parse_date(d.group(1))
    return k


# --------------------------------------------------------------------------- eslestirme katlama

_QUOTES = {"“": '"', "”": '"', "„": '"', "‟": '"', "«": '"', "»": '"',
           "‘": "'", "’": "'", "‚": "'", "‛": "'", "´": "'", "`": "'"}
_DASHES = {"–": "-", "—": "-", "‑": "-", "−": "-", "‒": "-", "―": "-"}
_DROP = {"­", "​", "‌", "‍", "﻿", "*", "\\"}  # yumusak tire, sifir genislik, md vurgu, ters bolu


def fold_with_map(s: str, mode: str) -> tuple[str, list[int]]:
    """Metni karsilastirma icin katlar; her katlanmis karakterin orijinal indeksini de dondurur.

    mode='ws'   : yalniz NFC + bosluk dizisini tek bosluga (BIREBIR esdegerlik)
    mode='full' : 'ws' + Turkce buyuk/kucuk harf + tirnak/tire birlestirme + md vurgu isaretlerini atma
                  (diyakritikler KORUNUR: 's' != 'ş')
    """
    s = unicodedata.normalize("NFC", s)
    out: list[str] = []
    idx: list[int] = []
    prev_space = True  # bastaki bosluklari at
    for i, ch in enumerate(s):
        if mode == "full":
            if ch in _DROP:
                continue
            ch = _QUOTES.get(ch, _DASHES.get(ch, ch))
        if ch.isspace() or ch == " ":
            if not prev_space:
                out.append(" ")
                idx.append(i)
                prev_space = True
            continue
        if mode == "full":
            if ch == "İ":
                ch = "i"
            elif ch == "I":
                ch = "ı"
            else:
                low = ch.lower()
                ch = low if len(low) == 1 else ch
        out.append(ch)
        idx.append(i)
        prev_space = False
    while out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx
