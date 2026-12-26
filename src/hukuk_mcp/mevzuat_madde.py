"""Mevzuat madde adresleme (TASARIM 15.1): Word 'filtered' HTML -> duz metin -> madde bolme, bulma, fikra ve bent.

Saf islevler; G/C ve ag yok. Ilke: yanlis maddeyi dondurmek (yanlis-pozitif) bulamamaktan pahalidir. Belirsiz
durumda sessiz secim yapilmaz; `belirsiz` ve gerekcesi doner. Degisiklik zinciri ve yururluk yalniz metindeki
isaretlerden turetilir; turetilemeyen alan bos kalir, deger uydurulmaz.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from html.parser import HTMLParser

from .normalize import _DASHES, tr_lower

TURLER = ("ana", "ek", "gecici", "mukerrer")
BOLGELER = ("ana", "ek", "islenemeyen", "eski_metin")
YURURLUK_DEGERLERI = ("evet", "hayir", "bilinmiyor")

# Tire karakterleri normalize._DASHES tablosundan turetilir: kaynak dizelerine uzun tire yazilmaz (lint, TASARIM 15.3).
_TIRELER = "-" + "".join(_DASHES)
_T = "[" + re.escape(_TIRELER) + "]"

_AZAMI_BASLIK_SATIRI = 6  # eski kanunlarda kademeli madde adi: "A. ...", "I. ...", "1. ..."
_AZAMI_BASLIK_UZUNLUGU = 150

# --------------------------------------------------------------------------- harf katlama


def _kucuk(s: str) -> str:
    """Turkce kucuk harf (I -> ı, İ -> i); uzunluk korunur, konumlar orijinalle eslesir."""
    k = tr_lower(s)
    if len(k) == len(s):  # lower() hicbir karakteri kisaltmaz; esit uzunluk = birebir esleme
        return k
    out = []
    for c in s:
        d = tr_lower(c)
        out.append(d if len(d) == 1 else c)
    return "".join(out)


_KATLA_ONBELLEK: dict[str, str] = {}


def _katla_harf(c: str) -> str:
    r = _KATLA_ONBELLEK.get(c)
    if r is None:
        d = "".join(x for x in unicodedata.normalize("NFD", c) if not unicodedata.combining(x))
        if d == "ı":
            d = "i"
        r = d if len(d) == 1 else c
        _KATLA_ONBELLEK[c] = r
    return r


def _katla(s: str) -> str:
    """Eslestirme bicimi: Turkce kucuk harf + ASCII katlama (ç->c, ı->i, ...); uzunluk korunur.
    Bent harfleri icin KULLANILMAZ: 'c)' ile 'ç)', 'ı)' ile 'i)' ayri bentlerdir."""
    k = _kucuk(s)
    if k.isascii():
        return k
    return "".join(c if c < "\x80" else _katla_harf(c) for c in k)


def _buyuk(c: str) -> str:
    if c == "i":
        return "İ"
    if c == "ı":
        return "I"
    u = c.upper()
    return u if len(u) == 1 else c


def _kucuk_harf_var(s: str) -> bool:
    return any(c.islower() for c in s)


# --------------------------------------------------------------------------- veri yapilari


@dataclass(frozen=True)
class MaddeEtiketi:
    tur: str
    sayi: int
    harf: str = ""

    def __post_init__(self) -> None:
        if self.tur not in TURLER:
            raise ValueError("madde turu ana, ek, gecici ya da mukerrer olmali")
        if isinstance(self.sayi, bool) or not isinstance(self.sayi, int) or self.sayi < 1:
            raise ValueError("madde sayisi pozitif tamsayi olmali")
        if self.harf and (len(self.harf) != 1 or not self.harf.isalpha() or _buyuk(self.harf) != self.harf):
            raise ValueError("madde harfi tek buyuk harf olmali")

    def anahtar(self) -> str:
        return f"{self.tur}:{self.sayi}" + (f"/{self.harf}" if self.harf else "")


@dataclass
class Isaret:
    tur: str  # degisik, ek, mulga, iptal, diger
    tarih: str | None  # GG.AA.YYYY; cozulemezse None
    kanun_no: str | None  # "7186" ya da "KHK-694"
    madde_no: str | None
    kapsam: str | None  # "birinci fikra", "ibare"... (ASCII katlanmis); belirtilmemisse None
    ham: str  # isaretin metindeki ozgun hali


@dataclass
class Madde:
    etiket: MaddeEtiketi
    tekrar_sirasi: int  # ayni bolgede ayni anahtarin 1-tabanli gecis sirasi
    bolge: str  # ana, ek (ek/cetvel), islenemeyen (degistiren kanun hukumleri), eski_metin (maddenin onceki hali)
    baslik: str | None
    metin: str  # baslik satiri dahil tam madde metni
    isaretler: list[Isaret] = field(default_factory=list)
    dipnotlar: list[str] = field(default_factory=list)
    yururlukte: str = "bilinmiyor"
    numara_notu: str | None = None  # kaynakta eksik basilmis numara siradan tamamlandiysa


@dataclass
class BolmeSonucu:
    maddeler: list[Madde] = field(default_factory=list)
    dipnotlar: list[str] = field(default_factory=list)  # hicbir maddeye tekil baglanamayan dipnotlar
    uyarilar: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- HTML -> duz metin

_BLOK_ETIKETLERI = frozenset({
    "p", "div", "br", "li", "ul", "ol", "dl", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre",
    "hr", "center", "section", "article", "header", "footer", "address", "caption", "body", "html"})
_ATLANAN_ETIKETLER = frozenset({"style", "script", "title", "head", "xml", "template", "noscript"})
_DIPNOT_CAPASI = re.compile(r"#_ftn(?:ref)?(\d{1,4})", re.IGNORECASE)
_DIPNOT_KUTUSU = re.compile(r"ftn\d{1,4}", re.IGNORECASE)
_SILINECEK = str.maketrans("", "", "\xad\u200b\u200c\u200d\ufeff")
_BOSLUK = re.compile(r"\s+")


class _MetinAyiklayici(HTMLParser):
    """Paragraf, blok ve tablo satiri basina bir satir. Tablo satirinda hucreler ' | ' ile, dipnot kutusundaki
    paragraflar boslukla birlesir (her dipnot tek satir). Dipnot capalari '[n]' olur."""

    def __init__(self, hucre_satir: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self._hucre_satir = hucre_satir  # tablo yalniz sayfa duzenidir: hucredeki her paragraf ayri satir
        self.satirlar: list[str] = []
        self._tampon: list[str] = []
        self._atla = 0
        self._capa = False  # dipnot capasi icinde: ic metin yerine '[n]' yazildi
        self._tablolar: list[bool] = []  # acik her tablo icin: satiri acik mi
        self._div = 0
        self._dipnot_div: int | None = None
        self._hucre_ayraci = False

    def _satirda(self) -> bool:
        return any(self._tablolar) and not self._hucre_satir

    def _birlesik(self) -> bool:
        return self._satirda() or self._dipnot_div is not None

    def _yaz(self, parca: str) -> None:
        if self._hucre_ayraci and parca.strip():
            self._tampon.append(" | ")
            self._hucre_ayraci = False
        self._tampon.append(parca)

    def satir_bitir(self) -> None:
        s = " ".join("".join(self._tampon).split())
        self._tampon = []
        self._hucre_ayraci = False
        self._capa = False
        if s:
            self.satirlar.append(unicodedata.normalize("NFC", s))

    def _kirim(self) -> None:
        self._capa = False  # kapanmamis capa metni yutmasin
        if self._birlesik():
            self._tampon.append(" ")
        else:
            self.satir_bitir()

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self._atla = 0  # kapanmamis <head> govdeyi yutmasin
        if tag in _ATLANAN_ETIKETLER:
            self._atla += 1
            return
        if self._atla:
            return
        nit = {k.lower(): (v or "") for k, v in attrs}
        if tag == "a":
            m = _DIPNOT_CAPASI.fullmatch(nit.get("href", "").strip())
            if m:
                self._yaz(f"[{int(m[1])}]")
                self._capa = True
            return
        if tag == "table":
            if not self._satirda():
                self.satir_bitir()
            self._tablolar.append(False)
            return
        if tag == "tr":
            if not self._tablolar:
                self._tablolar.append(False)
            if self._tablolar[-1]:  # onceki satir kapanmamis
                self._tablolar[-1] = False
                if not self._satirda():
                    self.satir_bitir()
            if self._satirda():
                self._hucre_ayraci = True  # ic ice tablo: dis satirin parcasi
            else:
                self.satir_bitir()
            self._tablolar[-1] = True
            return
        if tag in ("td", "th"):
            if self._satirda() and "".join(self._tampon).strip():
                self._hucre_ayraci = True
            return
        if tag == "div":
            self._div += 1
            stil = nit.get("style", "").replace(" ", "").lower()
            dipnot = (_DIPNOT_KUTUSU.fullmatch(nit.get("id", "").strip())
                      or ("mso-element:footnote" in stil and "footnote-list" not in stil))
            if self._dipnot_div is None and dipnot:
                self.satir_bitir()
                self._dipnot_div = self._div
                return
        if tag in _BLOK_ETIKETLERI:
            self._kirim()

    def handle_endtag(self, tag):
        if tag in _ATLANAN_ETIKETLER:
            self._atla = max(0, self._atla - 1)
            return
        if self._atla:
            return
        if tag == "a":
            self._capa = False
            return
        if tag == "tr":
            if self._tablolar and self._tablolar[-1]:
                self._tablolar[-1] = False
                if not self._satirda():
                    self.satir_bitir()
            return
        if tag == "table":
            if self._tablolar:
                self._tablolar.pop()
            if not self._satirda():
                self.satir_bitir()
            return
        if tag in ("td", "th"):
            if self._hucre_satir:
                self.satir_bitir()
            self._tampon.append(" ")
            return
        if tag == "div":
            if self._dipnot_div is not None and self._div == self._dipnot_div:
                self._dipnot_div = None
                self.satir_bitir()
            else:
                self._kirim()
            self._div = max(0, self._div - 1)
            return
        if tag in _BLOK_ETIKETLERI:
            self._kirim()

    def handle_data(self, data):
        if self._atla or self._capa:
            return
        self._yaz(_BOSLUK.sub(" ", data.translate(_SILINECEK)))


def html_metne(raw: bytes) -> tuple[str, str]:
    """Word 'filtered' HTML baytlarini duz metne cevirir; (metin, kodlama) dondurur.

    Kodlama sirasi utf-8 (kati), olmazsa cp1254 (TASARIM 15.1); bildirilen meta charset'e guvenilmez. Iki kodlamayla
    da cozulemeyen belge reddedilir (ValueError): bozuk Turkce metinle madde aramak yanlis sonuca goturur."""
    try:
        belge, kodlama = raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        try:
            belge, kodlama = raw.decode("cp1254"), "cp1254"
        except UnicodeDecodeError:
            raise ValueError("belge utf-8 ya da cp1254 olarak cozulemedi") from None
    if belge.startswith("\ufeff"):
        belge = belge[1:]
    satirlar = _ayikla(belge)
    if any(_HUCREDE_MADDE.search(s) for s in satirlar) and not any(_baslik_coz(s, _katla(s)) for s in satirlar):
        satirlar = _ayikla(belge, hucre_satir=True)  # Resmi Gazete sayfa duzeni: butun metin tek hucrede (teblig 107572)
    return "\n".join(satirlar), kodlama


_HUCREDE_MADDE = re.compile(r"\S\s+MADDE\s+\d{1,4}\s*[\u2013\u2014-]")


def _ayikla(belge: str, hucre_satir: bool = False) -> list[str]:
    ayiklayici = _MetinAyiklayici(hucre_satir)
    ayiklayici.feed(belge)
    ayiklayici.close()
    ayiklayici.satir_bitir()
    return ayiklayici.satirlar


# --------------------------------------------------------------------------- degisiklik isaretleri

_PARANTEZ = re.compile(r"\(([^()]*(?:\([^()]*\)[^()]*)*)\)")
_ANAHTAR = re.compile(r"\s*([^\W\d_]+(?:\s+[^\W\d_]+){0,4})\s*:")
_PARCA_AYIR = re.compile(r";\s*(?=[^\W\d_]+(?:\s+[^\W\d_]+){0,4}\s*:)")
# '(Mulga - 17/4/2013-6460/13 md.)': ayirici tire (canli TCK m.263). Yalniz dort ana turde ve govde yapiliysa isarettir.
_ANAHTAR_TIRE = re.compile(rf"\s*([^\W\d_]+(?:\s+[^\W\d_]+){{0,4}})\s*{_T}\s*")
_SADE_ISARET = re.compile(r"\s*(mulga|iptal)(?:\s+([a-z]+(?:\s+[a-z]+){0,3}))?\s*")  # (Mulga), (Iptal)
_TARIH = r"\d{1,2}\s*[./]\s*\d{1,2}\s*[./]\s*\d{4}"
_TARIH_PARCA = re.compile(r"(\d{1,2})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{4})")
_YAPILI_GOVDE = re.compile(
    rf"\s*(?:RG\s*{_T}\s*(?P<rgt>{_TARIH})\s*{_T}\s*\d+|(?P<t>{_TARIH}))\s*{_T}\s*"
    rf"(?:(?P<tip>KHK|CBK|CK)\s*(?:{_T}|/)?\s*)?(?P<no>\d{{1,5}})\s*/\s*(?P<md>\d{{1,4}}(?:\s*/\s*[^\W\d_])?)"
    r"\s*(?:md|mad|madde)?\s*\.?\s*", re.IGNORECASE)
_TUR_SOZLERI = {"degisik": "degisik", "ek": "ek", "mulga": "mulga", "iptal": "iptal"}
# Dort ana turun disinda isaret sayilan ifadeler; digerleri yalniz govde 'tarih-kanun/madde' bicimindeyse isarettir.
_BILINEN_DIGER = frozenset({"yeniden duzenleme", "aynen kabul", "degistirilerek kabul"})


def _tarih_norm(s: str | None) -> str | None:
    if not s:
        return None
    m = _TARIH_PARCA.fullmatch(s.strip())
    if not m:
        return None
    try:
        return date(int(m[3]), int(m[2]), int(m[1])).strftime("%d.%m.%Y")
    except ValueError:
        return None  # gecersiz tarih duzeltilmez, uydurulmaz


def _govde_coz(govde: str) -> tuple[str | None, str | None, str | None, bool]:
    """(tarih, kanun_no, madde_no, yapili_mi). Yapili bicim: 'G/A/YYYY-kanun/madde md.' (RG ve KHK/CBK onekleriyle).
    Yapili degilse yalniz metinde tek bir tarih varsa o alinir; kanun ve madde numarasi tahmin edilmez."""
    m = _YAPILI_GOVDE.fullmatch(govde)
    if m:
        tip = (m["tip"] or "").upper().replace("CBK", "CK").replace("CK", "CBK")  # canli belgede "CK-27/1 md."
        kanun = f"{tip}-{m['no']}" if tip else m["no"]
        return _tarih_norm(m["rgt"] or m["t"]), kanun, re.sub(r"\s+", "", m["md"]), True
    tarihler = re.findall(_TARIH, govde)
    return (_tarih_norm(tarihler[0]) if len(tarihler) == 1 else None), None, None, False


def _parantez_coz(tam: str, ic: str) -> list[Isaret]:
    if not _ANAHTAR.match(ic):
        tire = _ANAHTAR_TIRE.match(ic)
        if tire:
            sozler = _katla(tire[1]).split()
            tur = _TUR_SOZLERI.get(sozler[0])
            tarih, kanun, madde_no, yapili = _govde_coz(ic[tire.end():])
            if tur and yapili:
                return [Isaret(tur, tarih, kanun, madde_no, " ".join(sozler[1:]) or None, tam)]
        sade = _SADE_ISARET.fullmatch(_katla(ic))
        if sade:
            return [Isaret(sade[1], None, None, None, sade[2] or None, tam)]
        return []
    parcalar = _PARCA_AYIR.split(ic)
    out: list[Isaret] = []
    for sira, parca in enumerate(parcalar):
        m = _ANAHTAR.match(parca)
        if not m:
            continue
        sozler = _katla(m[1]).split()
        anahtar = " ".join(sozler)
        tur = _TUR_SOZLERI.get(sozler[0], "diger")
        kapsam = (" ".join(sozler[1:]) or None) if tur != "diger" else None
        tarih, kanun, madde_no, yapili = _govde_coz(parca[m.end():])
        if sira == 0 and tur == "diger" and anahtar not in _BILINEN_DIGER and not yapili:
            return []  # siradan bir parantez ("(Ornek: ...)"); isaret degil
        out.append(Isaret(tur, tarih, kanun, madde_no, kapsam, tam if len(parcalar) == 1 else parca.strip()))
    return out


def _isaret_araliklari(s: str) -> list[tuple[int, int, list[Isaret]]]:
    """Metindeki isaretlerin (baslangic, bitis, isaretler) listesi, metin sirasinda."""
    out: list[tuple[int, int, list[Isaret]]] = []
    for m in _PARANTEZ.finditer(s):
        isaretler = _parantez_coz(m.group(0), m.group(1))
        if isaretler:
            out.append((m.start(), m.end(), isaretler))
            continue
        for ic in _PARANTEZ.finditer(m.group(1)):  # isaret olmayan parantezin icindeki isaret
            ic_isaretler = _parantez_coz(ic.group(0), ic.group(1))
            if ic_isaretler:
                bas = m.start(1) + ic.start()
                out.append((bas, bas + len(ic.group(0)), ic_isaretler))
    return out


def isaretleri_cikar(s: str) -> list[Isaret]:
    """'(Degisik: ...)', '(Ek fikra: ...)', '(Mulga: ...)', '(Iptal: ...)' gibi isaretleri metin sirasinda dondurur."""
    return [i for _, _, isaretler in _isaret_araliklari(s or "") for i in isaretler]


# --------------------------------------------------------------------------- satir siniflari

_DIPNOT_REF = re.compile(r"\[(\d{1,4})\]")
_DIPNOT_GOVDE = re.compile(r"\[(\d{1,4})\]\s*\S")

_MADDE_BASLIGI = re.compile(
    r"(?:(?P<onek>ek|gecici|muvakkat|mukerrer)\s+)?madde\s*(?P<sayi>\d{1,4})(?!\d)"
    r"(?:\s*/\s*(?P<harf>[a-z])(?![a-z0-9]))?"
    r"(?:\s+(?P<muk>mukerrer)(?![a-z]))?")
# Madde basligina benzeyen ama turu desteklenmeyen satir ("Ek Gecici Madde 1 -"): sinir sayilir,
# icerigi hicbir maddeye baglanmaz (onceki maddeye eklenmesi yanlis-pozitif olurdu).
_BILINMEYEN_BASLIK = re.compile(rf"(?:[a-z]+\.?\s+){{1,3}}madde\s*\d{{1,4}}(?:\s*/\s*[a-z])?\s*(?:{_T}|$)")

_SIRA_SOZU = r"(?:[a-z]+\s+)?[a-z]*(?:nci|ncu)"  # birinci, ikinci, ucuncu, on birinci...
_YAPI_SOZU = r"(?:alt\s+)?(?:kisim|bolum|kitap|ayirim|kesim|fasil|bap)"
_YAPI_BASLIGI = re.compile(
    rf"(?:(?:{_SIRA_SOZU}|\d{{1,3}}\s*\.|son)\s+{_YAPI_SOZU}|{_YAPI_SOZU}\s+(?:{_T}\s*)?(?:[ivxlc]+|\d{{1,3}}))(?![a-z0-9])")

_ISLENEMEYEN = re.compile(r"islenemeyen\s+hukum|sayili\s+(?:ana\s+)?kanuna\s+islenemeyen$|yururluge\s+giris\s+tarih[a-z]*\s+gosterir")
_CETVEL = re.compile(
    r"\(?\s*(?:[ivxlc]+|\d{1,3})\s*\)?\s*sayili\s+(?:ek\s+)?(?:cetvel|liste|cizelge|tablo)(?:ler)?"
    r"|ek|ekler|cetvel|cetveller|ek\s+cetvel(?:ler)?|ek\s+liste(?:ler)?")
_EK_NUMARASI = re.compile(rf"ek\s*(?:{_T}|:)?\s*\(?\s*\d{{1,3}}\s*\)?(?![\w'\u2019])")


@dataclass
class _BaslikSatiri:
    etiket: MaddeEtiketi | None  # None: madde basligina benziyor ama taninmadi
    govde: str  # basliktaki etiketten (ve tireden) sonraki metin


def _baslik_sonrasi(kalan: str) -> str | None:
    """Etiketten sonrasi baslik bicimine uyuyorsa satir ici govdeyi, uymuyorsa None dondurur.
    Tiresiz baslik yalniz bosluktan sonra '(' ya da buyuk harfle devam ederse kabul edilir:
    'Madde 5 hukmu', "Madde 5'te", 'Madde 5, 6' cumle icindeki anistir."""
    r = kalan.strip()
    if not r:
        return ""
    if r[0] in _TIRELER:
        return r[1:].strip()
    if r[0] == ".":
        r2 = r[1:].strip()
        if not r2:
            return ""
        if r2[0] in _TIRELER:
            return r2[1:].strip()
        return r2 if (r2[0] == "(" or r2[0].isupper()) else None
    if kalan[:1].isspace() and (r[0] == "(" or r[0].isupper()):
        return r
    return None


def _baslik_coz(satir: str, k: str | None = None) -> _BaslikSatiri | None:
    k = _katla(satir) if k is None else k
    m = _MADDE_BASLIGI.match(k)
    if m:
        govde = _baslik_sonrasi(satir[m.end():])
        if govde is not None:
            onek, muk = m["onek"], m["muk"]
            if muk and onek:  # "Ek Madde 5 mukerrer" gibi bilesik bicim desteklenmez
                return _BaslikSatiri(None, govde)
            tur = "mukerrer" if muk else _ONEK_TURU.get(onek, "ana")
            harf = _buyuk(satir[m.start("harf")]) if m["harf"] else ""
            return _BaslikSatiri(MaddeEtiketi(tur, int(m["sayi"]), harf), govde)
    if _BILINMEYEN_BASLIK.match(k):
        return _BaslikSatiri(None, "")
    return None


def _yapi_basligi(satir: str, k: str) -> bool | None:
    """Kisim/bolum/kitap basligi ise ayni satirda ad olup olmadigini, degilse None dondurur."""
    if len(satir) > 200:
        return None
    m = _YAPI_BASLIGI.match(k)
    if not m:
        return None
    kalan = _DIPNOT_REF.sub("", satir[m.end():]).strip()
    if not kalan:
        return False
    if kalan[0] in ":." + _TIRELER:
        return bool(kalan[1:].strip())
    if not _kucuk_harf_var(satir):
        return True
    return None  # "Birinci bolum hukumleri saklidir." bir cumledir


# Belge sonundaki "6098 SAYILI KANUNA EK VE DEGISIKLIK GETIREN MEVZUATIN ... GOSTERIR TABLO" basligi: kanun metni degil,
# yayimcinin tablosu. Yerel 97 belgede hep buyuk harfle ve bu sozlerle baslar (olcum 2026-12-23).
_YURURLUK_TABLOSU = re.compile(r"\d{1,5}\s+sayili\s+(?:\S+\s+){1,4}?(?:ek\s+ve\s+)?degisiklik\s+(?:getiren|yapan)\b")


def _bolge_basligi(satir: str, k: str) -> str | None:
    """Ek/cetvel ya da degistiren kanun hukumleri bolgesi basligi ise bolge adini dondurur."""
    if len(satir) > 300:
        return None
    s = _DIPNOT_REF.sub("", k).strip().rstrip(":.").strip()
    if _ISLENEMEYEN.search(s) and not re.match(r"\(\d", s):  # "(1) Bu Kanunun ... Islenemeyen Hukumler bolumunde" bir nottur
        return "islenemeyen"
    if _CETVEL.fullmatch(s):
        return "ek"
    m = _EK_NUMARASI.match(s)
    if m:
        kalan = s[m.end():].strip()
        if not kalan or kalan[0] in ":" + _TIRELER or not _kucuk_harf_var(satir):
            return "ek"
    return None


def _baslik_adayi(satir: str) -> bool:
    """Madde adi (madde basligindan onceki satir) olabilir mi: kisa, noktalama ile bitmeyen, fikra/bent/isaret ya da
    tablo satiri olmayan satir."""
    s = _DIPNOT_REF.sub("", satir).strip()
    if not s or len(s) > _AZAMI_BASLIK_UZUNLUGU or s[0] == "(" or "|" in s:
        return False
    for bas, son, _ in reversed(_isaret_araliklari(s)):
        s = s[:bas] + s[son:]
    s = s.strip()
    s = s[:-1].rstrip() if s.endswith(":") else s  # "Zamani ve masraflar:" da madde adidir (IIK 138)
    if not s or s[-1] in ".:;,!?" or ":" in s:
        return False
    if re.match(r"(?:[^\W\d_]|\d{1,2})\)", s):
        return False
    return any(c.isalpha() for c in s)


# --------------------------------------------------------------------------- bolme


@dataclass
class _Blok:
    tur: str  # baslangic, madde, bilinmeyen, yapi, bolge
    satir: int
    bolge: str
    satir_ici: bool  # madde: baslik satirinda govde var; yapi/bolge: ayni satirda ad var
    etiket: MaddeEtiketi | None = None
    govde_ilk: str = ""
    satirlar: list[int] = field(default_factory=list)
    baslik: list[int] = field(default_factory=list)
    numara_notu: str | None = None


def _sira_anahtari(e: MaddeEtiketi) -> tuple[int, int]:
    if not e.harf:
        return (e.sayi, 0)
    i = "ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZ".find(e.harf)
    return (e.sayi, i + 1 if i >= 0 else 100 + ord(e.harf))


def _govde_metni(blok: _Blok, satirlar: list[str]) -> str:
    return "\n".join(([blok.govde_ilk] if blok.govde_ilk else []) + [satirlar[i] for i in blok.satirlar])


_YAPISIK_DIPNOT = re.compile(r"(?<=[^\W\d_])(\d{1,3})(?=(?:\[\d{1,4}\])*$)")
_BASLIK_SONU_DIPNOT = re.compile(r"[^\W\d_]\s*((?:\[\d{1,4}\])+)$")


def _yapisik_dipnotlari_ayir(satirlar: list[str], tanimlar: dict[int, int]) -> None:
    """Basligin son harfine yapisik dipnot numarasini '[n]' yapar ("Belirlenmesi2[3]", canli TBK).

    Sayi basligin parcasi da olabilir ("Tablo Ek1"); dipnot sayilmasi icin n tanimli olmali ve ya sirasi gelmis olmali
    (o ana dek anilan en buyuk numaranin bir fazlasi, ya da hemen ardindan [n+1] geliyor) ya da daha once bir baslik sonunda
    anilmis olmali."""
    govde = set(tanimlar.values())
    en_buyuk, baslikta = 0, set()
    for i, s in enumerate(satirlar):
        if i in govde:
            continue
        kisa = len(s) <= _AZAMI_BASLIK_UZUNLUGU
        m = _YAPISIK_DIPNOT.search(s) if kisa else None
        n = int(m[1]) if m else 0
        if n in tanimlar and (n == en_buyuk + 1 or n in baslikta or (n > en_buyuk and s.startswith(f"[{n + 1}]", m.end()))):
            s = satirlar[i] = f"{s[:m.start()]}[{m[1]}]{s[m.end():]}"
        sondaki = _BASLIK_SONU_DIPNOT.search(s) if kisa else None
        if sondaki and _baslik_coz(s) is None:
            baslikta.update(int(x) for x in _DIPNOT_REF.findall(sondaki[1]))
        en_buyuk = max([en_buyuk, *(int(x) for x in _DIPNOT_REF.findall(s))])


_ESKI_METIN = re.compile(r"\(\s*\d{1,2}/\d{1,2}/\d{4}\s+tarih(?:li)?\s+ve\s+\d+\s+sayili\s+[a-z]+\s+huk(?:mu|um)dur")
# Mulga kanun belgesinin on bolumu numarali listelerden olusur: "2 - 9/3/1954 tarih ve 6333 sayili Kanun ile yururlukten
# kaldirilmis ... hukumlerin metinleri". Son satir cogu belgede "14 - ... Turk Kanunu Medenisinin tam metni"dir.
_ESKI_LISTE = re.compile(rf"\d{{1,3}}\s*{_T}\s*\d{{1,2}}/\d{{1,2}}/\d{{4}}\s+tarih(?:li)?\s+ve\s.{{1,300}}?\bhukumler")
_TAM_METIN = re.compile(rf"\d{{1,3}}\s*{_T}\s*(?=\S).{{1,300}}?\b(?:tam|tum)\s+metni\s*[.:]?")
_ESKI_PARCA = re.compile(rf"(?:(?P<onek>ek|gecici)\s+)?madde\s*(?P<sayi>\d{{1,4}})(?!\d)(?:\s*/\s*(?P<harf>[a-z])(?![a-z0-9]))?.{{1,80}}?(?=\(\s*\d{{1,2}}/)")


def _eski_parca(satir: str, k: str) -> _BaslikSatiri | None:
    """On bolumde 'Madde 453 fikra uc - (... sayili Kanunun hukmudur.)': maddenin yalniz bir parcasinin eski metni."""
    n = _ESKI_METIN.search(k)
    if n is None or "madde" not in k[:n.start()]:
        return None
    m = _ESKI_PARCA.match(k)
    if m is None or m.end() != n.start():
        return _BaslikSatiri(None, "")  # numarasiz parca: sinir sayilir, icerigi baska maddeye baglanmaz
    harf = _buyuk(satir[m.start("harf")]) if m["harf"] else ""
    return _BaslikSatiri(MaddeEtiketi(m["onek"] or "ana", int(m["sayi"]), harf), satir[n.start():].strip())


def _eski_metinleri_ayir(bloklar: list[_Blok], satirlar: list[str], tam: int | None, son_liste: int | None) -> None:
    """Mulga kanun belgeleri once maddelerin degisiklikten onceki metinlerini, sonra kanunun kendisini yazar (canli 743, 765,
    818, 647). Sinir sirasiyla: 'tam metni' satiri (`tam`); 1-2-3 diye baslayan son liste (`son_liste`; canli 506, 1475);
    '(... sayili Kanunun hukmudur.)' notlu maddelerden sonra gelen notsuz 1-2-3 dizisi. Hicbiri yoksa ayrim yapilmaz."""
    if tam is None and son_liste is not None:
        ilk = [(b.etiket.tur, b.etiket.sayi) for b in bloklar[son_liste:] if b.tur == "madde" and b.bolge == "ana"][:3]
        tam = son_liste if ilk == [("ana", 1), ("ana", 2), ("ana", 3)] else None
    if tam is not None:
        for b in bloklar[:tam]:
            b.bolge = "eski_metin"
        return
    mad = [b for b in bloklar if b.tur == "madde" and b.bolge == "ana"]
    notlu = [bool(_ESKI_METIN.search(_katla(" ".join(satirlar[i] for i in [b.satir, *b.satirlar[:1]])[:240]))) for b in mad]
    if not mad or not notlu[0]:
        return
    for i in range(1, len(mad) - 2):
        if [(b.etiket.tur, b.etiket.sayi) for b in mad[i:i + 3]] == [("ana", 1), ("ana", 2), ("ana", 3)] and not notlu[i]:
            for b in mad[:i]:
                b.bolge = "eski_metin"
            return


def _eksik_numaralari_tamamla(bloklar: list[_Blok], uyarilar: list[str]) -> None:
    """Kaynakta '170, 1, 172' diye basilmis dizide ortadaki 171'dir (canli 765 ve 818: 171, 271, 371...). Yalniz iki komsu
    numara tek sayi birakiyor ve basili rakam o sayinin basiysa tamamlanir; yoksa numara oldugu gibi kalir."""
    dizi = [b for b in bloklar if b.tur == "madde" and b.bolge == "ana" and b.etiket.tur == "ana"]
    for once, b, sonra in zip(dizi, dizi[1:], dizi[2:]):
        n, basili = once.etiket.sayi + 1, b.etiket.sayi
        if basili < n and not b.etiket.harf and sonra.etiket.sayi == n + 1 and str(n).startswith(str(basili)):
            b.etiket = replace(b.etiket, sayi=n)
            b.numara_notu = f"Resmi belgede bu maddenin numarası eksik basılmış (\"{basili}\"); sırasından {n} olduğu anlaşıldı."
            uyarilar.append(f"{b.satir + 1}. satirda madde numarasi eksik basilmis ({basili}); siradan {n} okundu")


def maddelere_bol(metin: str) -> BolmeSonucu:
    """`html_metne` ciktisini maddelere boler. Madde adlari sonraki maddeye baglanir; kisim/bolum basliklari madde
    sayilmaz; ek/cetvel ve degistiren kanun hukumleri ayri bolge alir; dipnotlar silinmez."""
    satirlar = [s.strip() for s in unicodedata.normalize("NFC", metin or "").splitlines()]
    satirlar = [s for s in satirlar if s]
    uyarilar: list[str] = []

    # Dipnot govdesi: '[n] ...' ile baslayan satirlarin n icin sonuncusu (oncekiler metin icindeki atiftir).
    son_dipnot: dict[int, int] = {}
    for i, s in enumerate(satirlar):
        m = _DIPNOT_GOVDE.match(s)
        if m:
            son_dipnot[int(m[1])] = i
    dipnot_satiri = {i: n for n, i in son_dipnot.items()}
    _yapisik_dipnotlari_ayir(satirlar, son_dipnot)

    bolge = "ana"
    bloklar = [_Blok("baslangic", -1, bolge, False)]
    on_bolum = False  # mulga kanun belgesinde maddelerin eski metinlerini siralayan listelerin icinde miyiz
    tam = son_liste = None  # kanunun kendisinin basladigi blok
    for i, s in enumerate(satirlar):
        if i in dipnot_satiri:
            continue
        k = _katla(s)
        if (on_bolum or not any(x.tur == "madde" for x in bloklar)) and _ESKI_LISTE.match(k):
            on_bolum, bolge, son_liste = True, "ana", len(bloklar)
            bloklar.append(_Blok("bolge", i, bolge, True))
            continue
        if on_bolum and _TAM_METIN.fullmatch(k):
            on_bolum, bolge, tam = False, "ana", len(bloklar)
            bloklar.append(_Blok("bolge", i, bolge, False))
            continue
        b = _baslik_coz(s, k) or (_eski_parca(s, k) if on_bolum else None)
        if b is not None:
            if b.etiket is None:
                uyarilar.append(f"{i + 1}. satir madde basligina benziyor ama taninmadi; icerigi hicbir maddeye "
                                "baglanmadi")
                bloklar.append(_Blok("bilinmeyen", i, bolge, bool(b.govde)))
            else:
                bloklar.append(_Blok("madde", i, bolge, bool(b.govde), b.etiket, b.govde))
            continue
        yeni_bolge = _bolge_basligi(s, k)
        if yeni_bolge:
            bolge = yeni_bolge  # ana govdeye geri donulmez
            bloklar.append(_Blok("bolge", i, bolge, False))
            continue
        if _YURURLUK_TABLOSU.match(k) and " SAYILI " in s:
            bloklar.append(_Blok("bolge", i, bolge, False))  # onceki madde burada biter; bolge degismez
            continue
        yapi = _yapi_basligi(s, k)
        if yapi is not None:
            bloklar.append(_Blok("yapi", i, bolge, yapi))
            continue
        bloklar[-1].satirlar.append(i)

    # Madde adlari: onceki blogun sonundaki aday satirlar. Onceki madde govdesiz kalmaz; yapi/bolge basligindan ve
    # belge basindan hemen sonraki satir (bolum adi / kanun adi) madde adi sayilmaz.
    for j in range(1, len(bloklar)):
        blok = bloklar[j]
        if blok.tur not in ("madde", "bilinmeyen"):
            continue
        onceki = bloklar[j - 1]
        alt = 0 if onceki.satir_ici else 1
        bas = len(onceki.satirlar)
        while (bas > alt and len(onceki.satirlar) - bas < _AZAMI_BASLIK_SATIRI
               and _baslik_adayi(satirlar[onceki.satirlar[bas - 1]])):
            bas -= 1
        blok.baslik = onceki.satirlar[bas:]
        del onceki.satirlar[bas:]

    _eski_metinleri_ayir(bloklar, satirlar, tam, son_liste)
    _eksik_numaralari_tamamla(bloklar, uyarilar)

    maddeler: list[Madde] = []
    sayac: Counter[tuple[str, str]] = Counter()
    son_sira: dict[tuple[str, str], tuple[int, int]] = {}
    yeniden_bildirildi: set[tuple[str, str]] = set()
    for blok in bloklar:
        if blok.tur != "madde":
            continue
        e = blok.etiket
        sayac[(blok.bolge, e.anahtar())] += 1
        if blok.bolge == "ana":
            sk, onceki_sk = _sira_anahtari(e), son_sira.get(("ana", e.tur))
            if onceki_sk is not None and sk <= onceki_sk and ("ana", e.tur) not in yeniden_bildirildi:
                yeniden_bildirildi.add(("ana", e.tur))
                uyarilar.append(f"'ana' bolgede '{e.tur}' numaralamasi {blok.satir + 1}. satirda yeniden basliyor; "
                                "sonraki maddeler degistiren kanun hukmu olabilir")
            son_sira[("ana", e.tur)] = sk
        govde = _govde_metni(blok, satirlar)
        baslik = " / ".join(satirlar[i] for i in blok.baslik) or None
        maddeler.append(Madde(
            etiket=e, tekrar_sirasi=sayac[(blok.bolge, e.anahtar())], bolge=blok.bolge, baslik=baslik,
            metin="\n".join([satirlar[blok.satir]] + [satirlar[i] for i in blok.satirlar]),
            isaretler=(isaretleri_cikar(baslik) if baslik else []) + isaretleri_cikar(govde),
            yururlukte=yururluk_tahmini(govde), numara_notu=blok.numara_notu))

    # Dipnot onu anan her maddeye baglanir; hic anilmayan ya da birden cok maddede anilan ayrica belge duzeyinde kalir.
    anan: dict[int, list[int]] = {}
    for idx, md in enumerate(maddeler):
        for n in {int(x) for x in _DIPNOT_REF.findall((md.baslik or "") + "\n" + md.metin)}:
            anan.setdefault(n, []).append(idx)
    belge_dipnotlari: list[str] = []
    for i in sorted(dipnot_satiri):
        n = dipnot_satiri[i]
        hedef = anan.get(n, [])
        for h in hedef:
            maddeler[h].dipnotlar.append(satirlar[i])
        if len(hedef) != 1:
            if len(hedef) > 1:
                uyarilar.append(f"[{n}] numarali dipnot {len(hedef)} maddede aniliyor; her birine ve belgeye baglandi")
            belge_dipnotlari.append(satirlar[i])

    if not maddeler:
        uyarilar.append("metinde madde basligi bulunamadi")
    return BolmeSonucu(maddeler, belge_dipnotlari, uyarilar)


# --------------------------------------------------------------------------- yururluk

_ANLAMSIZ_GOVDE = frozenset({"mulga", "mulgadir", "iptal"})


def yururluk_tahmini(govde: str) -> str:
    """Madde govdesinden (baslik etiketinden sonrasi) uc degerli yururluk tahmini.

    'hayir' yalniz govdenin tamami tek bir kapsamsiz '(Mulga: ...)' ya da '(Iptal: ...)' isaretiyse (ardinda dipnot
    atfi olabilir). Normal govde varsa 'evet'; bos ya da belirsiz govde 'bilinmiyor'. Bir fikranin mulga ya da iptal
    edilmesi maddenin tamamini 'hayir' yapmaz."""
    s = _DIPNOT_REF.sub(" ", govde or "").strip()
    if not s:
        return "bilinmiyor"
    araliklar = _isaret_araliklari(s)
    if len(araliklar) == 1:
        bas, son, isaretler = araliklar[0]
        disi = (s[:bas] + s[son:]).strip().strip(".").strip()
        if (not disi and len(isaretler) == 1 and isaretler[0].tur in ("mulga", "iptal")
                and isaretler[0].kapsam is None):
            return "hayir"
    kalan = s
    for bas, son, _ in reversed(araliklar):
        kalan = kalan[:bas] + " " + kalan[son:]
    sozler = [w for w in re.findall(r"[^\W\d_]{3,}", _katla(kalan)) if w not in _ANLAMSIZ_GOVDE]
    return "evet" if sozler else "bilinmiyor"


# --------------------------------------------------------------------------- etiket sorgusu

_SORGU = re.compile(
    r"(?:(?P<onek>ek|gecici|gec\.|muvakkat|mukerrer|muk\.)\s*)?"
    r"(?:(?:madde|mad\.|md\.?|m\.)\s*)?"
    r"(?P<sayi>\d{1,4})"
    r"(?:\s*/\s*(?P<harf>[a-z]))?"
    r"(?:\s+(?P<muk>mukerrer|muk\.))?"
    r"\s*\.?")
_ONEK_TURU = {"ek": "ek", "gecici": "gecici", "gec.": "gecici", "muvakkat": "gecici", "mukerrer": "mukerrer", "muk.": "mukerrer"}


def etiket_coz(s: str) -> MaddeEtiketi | None:
    """Kullanici sorgusunu etikete cevirir: '5', 'm. 5', 'Madde 5/A', 'Ek Madde 3', 'gecici 1', '257 mukerrer'...
    Buyuk/kucuk harf ve Turkce I duyarsiz. Taninmayan girdi None; 'ek' ya da 'gecici' denmisse asla 'ana' tahmin
    edilmez. '5/1' (fikra) ve 'EK-1' (ek/cetvel) madde etiketi degildir."""
    if not isinstance(s, str):
        return None
    ham = " ".join(unicodedata.normalize("NFC", s).split())
    if not ham:
        return None
    m = _SORGU.fullmatch(_katla(ham))
    if not m:
        return None
    sayi = int(m["sayi"])
    if sayi < 1:
        return None
    onek = _ONEK_TURU.get(m["onek"] or "")
    if m["muk"] and onek:  # "ek 3 mukerrer" ya da cift mukerrer: anlamsiz, tahmin yok
        return None
    tur = "mukerrer" if m["muk"] else (onek or "ana")
    harf = _buyuk(ham[m.start("harf")]) if m["harf"] else ""
    return MaddeEtiketi(tur, sayi, harf)


# --------------------------------------------------------------------------- bulma


def _yeniden_baslama_sonrasi(sonuc: BolmeSonucu, hedef: Madde) -> bool:
    """Hedefin turunde 'ana' bolge numaralamasi hedeften once (ya da hedefte) geri gittiyse True; ayni numaranin art arda
    iki kez yazilmasi geri gidis degildir."""
    onceki: tuple[int, int] | None = None
    basladi = False
    for m in sonuc.maddeler:
        if m.bolge != "ana" or m.etiket.tur != hedef.etiket.tur:
            continue
        sk = _sira_anahtari(m.etiket)
        if onceki is not None and sk < onceki:  # esitlik (79, 79, 80) dizinin surdugunu gosterir
            basladi = True
        if m is hedef:
            return basladi
        onceki = sk
    return False


def madde_bul(sonuc: BolmeSonucu, etiket: MaddeEtiketi, tekrar_sirasi: int | None = None,
              bolge: str = "ana") -> tuple[str, Madde | None, str]:
    """(durum, madde, aciklama); durum: bulundu / yok / belirsiz. Etiket bolgede birden cok geciyorsa ve
    `tekrar_sirasi` verilmemisse `belirsiz` doner; sessiz secim yapilmaz."""
    if bolge not in BOLGELER:
        raise ValueError("bolge ana, ek, islenemeyen ya da eski_metin olmali")
    if tekrar_sirasi is not None and (isinstance(tekrar_sirasi, bool) or not isinstance(tekrar_sirasi, int)
                                      or tekrar_sirasi < 1):
        raise ValueError("tekrar_sirasi 1 ya da daha buyuk bir tamsayi olmali")
    anahtar = etiket.anahtar()
    adaylar = [m for m in sonuc.maddeler if m.bolge == bolge and m.etiket == etiket]
    if not adaylar:
        diger = Counter(m.bolge for m in sonuc.maddeler if m.etiket == etiket)
        ek = ("; diger bolgelerde: " + ", ".join(f"{b} ({n} kez)" for b, n in sorted(diger.items()))) if diger else ""
        return "yok", None, f"{anahtar} '{bolge}' bolgesinde yok{ek}"
    if tekrar_sirasi is not None:
        for m in adaylar:
            if m.tekrar_sirasi == tekrar_sirasi:
                notu = ""
                if bolge == "ana" and _yeniden_baslama_sonrasi(sonuc, m):
                    notu = f"; dikkat: '{etiket.tur}' numaralamasi bu maddeden once yeniden basliyor"
                return "bulundu", m, f"{anahtar} '{bolge}' bolgesinde {tekrar_sirasi}. gecis{notu}"
        return "yok", None, (f"{anahtar} '{bolge}' bolgesinde {len(adaylar)} kez geciyor; "
                             f"{tekrar_sirasi}. gecis yok")
    if len(adaylar) > 1:
        return "belirsiz", None, (
            f"{anahtar} '{bolge}' bolgesinde {len(adaylar)} kez geciyor (degistiren kanun hukumleri ayni etiketi "
            f"yeniden kullanabilir); tekrar_sirasi (1-{len(adaylar)}) verin. Sessiz secim yapilmaz.")
    m = adaylar[0]
    if bolge == "ana" and _yeniden_baslama_sonrasi(sonuc, m):
        return "belirsiz", None, (
            f"{anahtar} tek geciyor ama '{etiket.tur}' numaralamasi bu maddeden once yeniden basliyor; madde "
            "degistiren kanun hukmu olabilir. Bilerek istiyorsaniz tekrar_sirasi=1 verin.")
    return "bulundu", m, f"{anahtar} '{bolge}' bolgesinde tek"


# --------------------------------------------------------------------------- fikra ve bent

_FIKRA_NO = re.compile(r"\((\d{1,3})\)(?=\s|$|\()")
_HARF_BENT = re.compile(r"([^\W\d_])\)(?=\s|$|\()")
_RAKAM_BENT = re.compile(r"(\d{1,2})(?:[.)](?=\s|$|\()|\s*[\u2013\u2014-]\s)")  # "1." "1)" ve eski yazimda "1 - "


def _govde_satirlari(madde: Madde) -> list[str]:
    satirlar = madde.metin.split("\n")
    b = _baslik_coz(satirlar[0])
    ilk = b.govde if b is not None else satirlar[0]
    return [s for s in ([ilk] + satirlar[1:]) if s.strip()]


def _bas_isaretleri_at(satir: str) -> str:
    s = satir.strip()
    while s.startswith("("):
        ar = _isaret_araliklari(s)
        if not ar or ar[0][0] != 0:
            break
        s = s[ar[0][1]:].lstrip()
    return s


def _fikra_no(satir: str) -> int | None:
    for aday in (satir.strip(), _bas_isaretleri_at(satir)):
        m = _FIKRA_NO.match(aday)
        if m:
            return int(m[1])
    return None


def _bent_turu(satir: str) -> tuple[str, str] | None:
    s = _bas_isaretleri_at(satir)
    m = _HARF_BENT.match(s)
    if m:
        return ("harf", _kucuk(m[1]))
    m = _RAKAM_BENT.match(s)
    if m:
        return ("rakam", str(int(m[1])))
    return None


def _bent_coz(bent: str) -> tuple[str, str]:
    s = _kucuk(str(bent).strip())
    m = re.fullmatch(r"([^\W\d_])\s*\)?", s)
    if m:
        return ("harf", m[1])
    m = re.fullmatch(r"(\d{1,2})\s*[.)]?", s)
    if m and int(m[1]) > 0:
        return ("rakam", str(int(m[1])))
    raise ValueError("bent tek harf (a) ya da sayi (1) olmali")


def _metin_ici_isaret_var(govde: str) -> bool:
    """Isaretten once isaret disi metin varsa True (yalniz madde basindaki isaretler sayimi bozmaz)."""
    konum = 0
    for bas, son, _ in _isaret_araliklari(govde):
        if _DIPNOT_REF.sub("", govde[konum:bas]).strip():
            return True
        konum = son
    return False


def _fikra_sec(satirlar: list[str], n: int) -> tuple[str, list[str] | None, str]:
    baslar = [(no, i) for i, no in ((i, _fikra_no(s)) for i, s in enumerate(satirlar)) if no is not None]
    if baslar:
        if any(_bas_isaretleri_at(s) for s in satirlar[:baslar[0][1]]):
            return "belirsiz", None, "ilk fikra numarasindan once metin var; fikra siniri guvenilir degil"
        sira = [no for no, _ in baslar]
        if any(b <= a for a, b in zip(sira, sira[1:])):
            return "belirsiz", None, "fikra numaralari artan ve tekil degil; secim yapilmadi"
        if n not in sira:
            return "yok", None, f"maddede ({n}) numarali fikra yok; numarali fikralar ({sira[0]})-({sira[-1]})"
        k = sira.index(n)
        bitis = baslar[k + 1][1] if k + 1 < len(baslar) else len(satirlar)
        duzenli = sira == list(range(1, len(sira) + 1))
        return "bulundu", satirlar[baslar[k][1]:bitis], ("numarali fikra" if duzenli else
                                                         "numarali fikra; numaralamada bosluk var")
    # Numarasiz (eski usul) madde: paragraf sayimi.
    if _metin_ici_isaret_var("\n".join(satirlar)):
        return "belirsiz", None, ("numarasiz maddede metin icinde degisiklik isareti var; eklenen ya da kaldirilan "
                                  "fikralar sayimi kaydirmis olabilir, fikra secilmedi")
    # Bastaki "(Degisik: ...)" satiri maddenin notudur, fikra degildir; kaldirilan bir fikraya aitse sayim bilinemez.
    while satirlar and not _bas_isaretleri_at(satirlar[0]):
        if any(i.tur in ("mulga", "iptal") or "fikra" in (i.kapsam or "") for _, _, x in _isaret_araliklari(satirlar[0]) for i in x):
            return "belirsiz", None, "madde kaldirilmis bir fikranin notuyla basliyor; fikra secilmedi"
        satirlar = satirlar[1:]
    paragraflar: list[list[str]] = []
    guvenilmez: int | None = None  # bu numaradan itibaren paragraf siniri belirsiz
    onceki_bent = False
    for s in satirlar:
        if _bent_turu(s) is not None:
            if not paragraflar:
                paragraflar.append([])
            paragraflar[-1].append(s)
            onceki_bent = True
            continue
        if paragraflar and (onceki_bent or _bas_isaretleri_at(s)[:1].islower()):
            guvenilmez = len(paragraflar) if guvenilmez is None else min(guvenilmez, len(paragraflar))
        paragraflar.append([s])
        onceki_bent = False
    if n > len(paragraflar):
        return "yok", None, f"numarasiz maddede en fazla {len(paragraflar)} paragraf var"
    if guvenilmez is not None and n >= guvenilmez:
        return "belirsiz", None, ("numarasiz maddede paragraf siniri belirsiz (bentlerden sonra gelen ya da kucuk "
                                  "harfle baslayan satir); fikra secilmedi")
    return "bulundu", paragraflar[n - 1], "numarasiz madde; fikra paragraf sayimina dayanir"


def _bent_sec(kapsam: list[str], hedef: tuple[str, str], fikra_verildi: bool) -> tuple[str, str | None, str]:
    aile = hedef[0]
    turler = [_bent_turu(s) for s in kapsam]
    eslesen = [i for i, t in enumerate(turler) if t == hedef]
    if not eslesen:
        return "yok", None, "bent bulunamadi"
    if len(eslesen) > 1:
        neden = "alt bentler ayni isareti kullaniyor olabilir" if fikra_verildi else "fikra verin"
        return "belirsiz", None, f"bent bu kapsamda {len(eslesen)} kez geciyor; {neden}"
    i = eslesen[0]
    bitis = len(kapsam)
    for j in range(i + 1, len(kapsam)):
        if (turler[j] is not None and turler[j][0] == aile) or _fikra_no(kapsam[j]) is not None:
            bitis = j
            break
    parca = kapsam[i:bitis]
    sonraki_bent_var = bitis < len(kapsam) and turler[bitis] is not None and turler[bitis][0] == aile
    notu = ""
    if not sonraki_bent_var:
        # Son bent: alt bent olmayan izleyen satirlar bente mi fikraya mi ait belli degil; dahil edilmez.
        kes = 1
        while kes < len(parca) and turler[i + kes] is not None:
            kes += 1
        if kes < len(parca):
            notu = f"; son bentten sonra gelen {len(parca) - kes} satir (bente mi fikraya mi ait belirsiz) dahil edilmedi"
        parca = parca[:kes]
    return "bulundu", "\n".join(parca), "bent" + notu


def fikra_bent(madde: Madde, fikra: int | None, bent: str | None) -> tuple[str, str | None, str]:
    """(durum, metin, aciklama). Fikra: '(n)' numarasi varsa ona gore; numarasiz maddede paragraf sayimi (metin icinde
    isaret varsa ya da paragraf siniri belirsizse `belirsiz`). Bent: 'a)' (ya da '1.'/'1)') bicimi."""
    if fikra is not None and (isinstance(fikra, bool) or not isinstance(fikra, int) or fikra < 1):
        raise ValueError("fikra 1 ya da daha buyuk bir tamsayi olmali")
    hedef = _bent_coz(bent) if bent is not None else None
    satirlar = _govde_satirlari(madde)
    if fikra is None and hedef is None:
        return "bulundu", madde.metin, "fikra ve bent verilmedi; maddenin tamami"
    if not satirlar:
        return "yok", None, "madde govdesi bos"
    kapsam = satirlar
    aciklama = ""
    if fikra is not None:
        durum, secilen, aciklama = _fikra_sec(satirlar, fikra)
        if durum != "bulundu" or secilen is None:
            return durum, None, aciklama
        kapsam = secilen
        if hedef is None:
            return "bulundu", "\n".join(kapsam), aciklama
    durum, metin, bent_aciklama = _bent_sec(kapsam, hedef, fikra is not None)
    return durum, metin, (f"{aciklama}; {bent_aciklama}" if aciklama else bent_aciklama)


def degisiklik_zinciri(madde: Madde) -> list[dict]:
    """Maddedeki isaretlerden metin sirasinda zincir; isaret yoksa bos liste (uydurma yok)."""
    return [{"tur": i.tur, "tarih": i.tarih, "kanun_no": i.kanun_no, "madde_no": i.madde_no, "kapsam": i.kapsam,
             "ham": i.ham} for i in madde.isaretler]


_DIPNOT_KANUN = re.compile(r"(\d{1,2}/\d{1,2}/\d{4})\s+tarihli\s+ve\s+(?:(KHK)[/-])?(\d{1,5})\s+(?:sayılı|numaralı)\s+(Kanun|KHK|Kanun Hükmünde|Cumhurbaşkanlığı Kararname)")
_DIPNOT_AYM = re.compile(r"Anayasa Mahkemesi", re.I)
_DIPNOT_ISLEM = (("mulga", "yürürlükten kaldırıl"), ("degisik", "değiştiril"), ("degisik", "şeklinde"), ("ek", "eklenmiş"), ("mulga", "çıkarıl"))


def dipnot_degisiklikleri(madde: Madde) -> list[dict]:
    """Metinde isareti olmayan, yalniz dipnotta yazan degisiklikler ('17/1/2019 tarihli ve 7161 sayili Kanunun 56 nci
    maddesiyle ... seklinde degistirilmistir'). Islem soylemeyen dipnot (uygulama kaydi, atif) zincire girmez."""
    out = []
    for d in madde.dipnotlar:
        no, m = _DIPNOT_REF.match(d), _DIPNOT_KANUN.search(d)
        aym = _DIPNOT_AYM.search(d) and re.search(r"iptal", d)
        islem = "iptal" if aym and not m else next((t for t, soz in _DIPNOT_ISLEM if soz in d), None)
        if islem is None:
            continue
        kanun = None if m is None else ("KHK-" + m[3] if m[2] or m[4] in ("KHK", "Kanun Hükmünde") else "CBK-" + m[3] if m[4].startswith("Cumh") else m[3])
        madde_no = re.search(r"sayılı\s+[^.;]{0,60}?(\d{1,4})\s*(?:inci|ıncı|uncu|üncü|nci|ncı|ncu|ncü)\s+maddesi", d) if m else None
        out.append({"tur": islem, "tarih": _tarih_norm(m[1]) if m else None, "kanun_no": kanun,
                    "madde_no": madde_no[1] if madde_no else None, "kapsam": None, "ham": d[:400],
                    "dipnot": int(no[1]) if no else None})
    return out
