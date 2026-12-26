"""Belge kimligi grameri (TASARIM 15.1, S6): kimlikler opak ve ad alanlidir.

Karar kimligi: `bedesten:<deger>` ya da yalin `<deger>` (geriye uyum: yalin = Bedesten karar kimligi).
`deger` yalniz harf, rakam, '.', '-' ve '_' (1-40, en az bir harf/rakam). Ayni desen Bedesten arama satirlarini da
denetler (KIMLIK_DESENI): aramanin dondurdugu her kimlik getir/dogrula tarafinda da gecerlidir. URL, bosluklu serbest metin, yol parcasi ve baska ad alani
(`mevzuat:` vb.) `gecersiz_girdi` olur. Neden: modelin kimlik uydurmasi ya da URL/kunye yapistirmasi ag'a gitmeden kesilir.
Hata mesaji girdiyi yankilamaz.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .errors import GecersizGirdi
from .normalize import ascii_katla

KARAR_NS = "bedesten"
KIMLIK_DESENI = re.compile(r"^(?=[0-9A-Za-z_.-]*[0-9A-Za-z])[0-9A-Za-z_.-]{1,40}$")
_ORNEK = "ictihat_ara sonucundaki id'yi verin (orn. 1019816300 ya da bedesten:1019816300)."


@dataclass(frozen=True)
class BelgeId:
    ns: str
    deger: str

    def __str__(self) -> str:
        return f"{self.ns}:{self.deger}"


def parse_karar_id(s: str | None) -> BelgeId:
    t = (s or "").strip()
    if not t:
        raise GecersizGirdi("belge_id bos. " + _ORNEK, "belge_id")
    if "://" in t or t.lower().startswith("www."):
        raise GecersizGirdi("belge_id URL olamaz; " + _ORNEK, "belge_id")
    ns, sep, deger = t.partition(":")
    if not sep:
        ns, deger = KARAR_NS, t
    if ns.lower() != KARAR_NS:
        raise GecersizGirdi("Bu arac yalniz karar kimligi alir (ad alani 'bedesten'). " + _ORNEK, "belge_id")
    if not KIMLIK_DESENI.match(deger):
        raise GecersizGirdi("belge_id bicimi gecersiz: yalniz harf, rakam, '.', '-' ve '_' (en fazla 40). " + _ORNEK, "belge_id")
    return BelgeId(KARAR_NS, deger)


MEVZUAT_NS = "mevzuat"
_MEVZUAT_NO = re.compile(r"^\d{1,6}$")
_MEVZUAT_TURLU = re.compile(r"^([a-z_]{3,13})\s+(\d{1,9})$")  # tuzuk ve yonetmelik numaralari 9 haneye cikar
# Kaynak tur kodlari: docs/mevzuat-turleri.json (2026-12-19). Yalniz katalogu kurulan turler; baska kisaltma tahmin edilmez.
MEVZUAT_TUR_ONEKLERI = {"kanun": "KANUN", "khk": "KHK", "cbk": "CB_KARARNAME", "cb_kararname": "CB_KARARNAME",
                        "mulga": "MULGA", "mulga_khk": "MULGA_KHK", "mulga_cbk": "MULGA_CBK", "tuzuk": "TUZUK",
                        "yonetmelik": "YONETMELIK", "cb_yonetmelik": "CB_YONETMELIK"}
MULGA_KARSILIGI = {"KANUN": "MULGA", "KHK": "MULGA_KHK", "CB_KARARNAME": "MULGA_CBK"}
_MULGA_SOZU = re.compile(r"(?<![a-z0-9])mulga\s+")
_MEVZUAT_ORNEK = ("Numara (orn. 6098), kisaltma ya da resmi ad (TMK, Turk Medeni Kanunu), turuyle numara (KHK 375, CBK 1, Kanun 269, Mulga 818) ya da mevzuat_ara sonucundaki id "
                  "(orn. mevzuat:102921) verin.")


# Sitenin kendi mevzuat linki (kullanici istegi 2026-12-26). Baska adres, kullanici adi ya da karar linki kabul edilmez.
_SITE_LINKI = re.compile(r"(?:https?://)?(?:www\.)?mevzuat\.adalet\.gov\.tr/mevzuat/(\d{1,20})/?(?:[?#].*)?", re.IGNORECASE)

# Avukatlarin kullandigi kisaltma -> katalogdaki resmi ad (sade_ad bicimi). Resmi adla tam eslesmeyen (bk, mk) aday listesi dondurur.
KISALTMALAR = {
    "tbk": "turk borclar kanunu", "tmk": "turk medeni kanunu", "tck": "turk ceza kanunu", "ttk": "turk ticaret kanunu",
    "hmk": "hukuk muhakemeleri kanunu", "humk": "hukuk usulu muhakemeleri kanunu", "cmk": "ceza muhakemesi kanunu",
    "cmuk": "ceza muhakemeleri usulu kanunu", "iik": "icra ve iflas kanunu", "iyuk": "idari yargilama usulu kanunu",
    "ktk": "karayollari trafik kanunu", "kmk": "kat mulkiyeti kanunu", "smk": "sinai mulkiyet kanunu",
    "fsek": "fikir ve sanat eserleri kanunu", "vuk": "vergi usul kanunu", "gvk": "gelir vergisi kanunu",
    "kvk": "kurumlar vergisi kanunu", "kdvk": "katma deger vergisi kanunu", "otvk": "ozel tuketim vergisi kanunu",
    "aatuhk": "amme alacaklarinin tahsil usulu hakkinda kanun", "tkhk": "tuketicinin korunmasi hakkinda kanun",
    "kvkk": "kisisel verilerin korunmasi kanunu", "dmk": "devlet memurlari kanunu", "kik": "kamu ihale kanunu",
    "cgtihk": "ceza ve guvenlik tedbirlerinin infazi hakkinda kanun", "cgtik": "ceza ve guvenlik tedbirlerinin infazi hakkinda kanun",
    "huak": "hukuk uyusmazliklarinda arabuluculuk kanunu", "imk": "is mahkemeleri kanunu", "spk": "sermaye piyasasi kanunu",
    "ssgssk": "sosyal sigortalar ve genel saglik sigortasi kanunu", "stisk": "sendikalar ve toplu is sozlesmesi kanunu",
    "mohuk": "milletlerarasi ozel hukuk ve usul hukuku hakkinda kanun", "pvsk": "polis vazife ve salahiyet kanunu",
    "ay": "turkiye cumhuriyeti anayasasi", "anayasa": "turkiye cumhuriyeti anayasasi", "bk": "borclar kanunu", "mk": "medeni kanunu"}
_SAYILI = re.compile(r"^(\d{1,6}) (?:sayili|s)\b ?(.*)$")
_NUMARA_ADI = {"": "", "kanun": "", "yasa": "", "kanunu": "", "khk": "KHK", "kanun hukmunde kararname": "KHK"}


def sade_ad(s: str) -> str:
    """Kanun adinin karsilastirma bicimi: kucuk ASCII, parantezsiz, noktalama yerine bosluk."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"\([^)]*\)", " ", ascii_katla(s))).split())


def kanun_yazimi(s: str) -> tuple[str, str]:
    """(sade ad, yaninda yazilan numara): 'TMK' -> ('turk medeni kanunu', ''), '4721 sayili Kanun' -> ('kanun', '4721')."""
    ad, sayi = sade_ad(s), ""
    if m := _SAYILI.match(ad):
        sayi, ad = m.groups()
    return KISALTMALAR.get(ad.replace(" ", ""), ad), sayi


@dataclass(frozen=True)
class MevzuatRef:
    tur: str  # "no" (mevzuat numarasi) | "ad" (sade_ad bicimli kanun adi); ikisi de katalogdan cozulur | "id" (kaynagin mevzuatId'si)
    deger: str
    mevzuat_turu: str = ""  # istege bagli kaynak tur kodu (KANUN, KHK, CB_KARARNAME, MULGA); bos = kurulu tum kataloglar
    sayi: str = ""  # "ad" icin yaninda yazilan numara: ikisi ayni kanunu gostermeli


def parse_mevzuat_ref(s: str | None) -> MevzuatRef:
    """Mevzuat referansi: yalin sayi = mevzuat numarasi; `mevzuat:<id>` = kaynak kimligi; kisaltma ya da ad = katalogdaki resmi adla
    karsilastirilir, tahmin yapilmaz (yanlis kanun = yanlis-pozitif); resmi sitenin mevzuat linki kimliktir. Baska URL, madde eki ve baska ad alani `gecersiz_girdi`.
    Mesaj girdiyi yankilamaz."""
    t = (s or "").strip()
    if not t:
        raise GecersizGirdi("mevzuat bos. " + _MEVZUAT_ORNEK, "mevzuat")
    if m := _SITE_LINKI.fullmatch(t):
        return MevzuatRef("id", m[1])
    if "://" in t or t.lower().startswith("www."):
        raise GecersizGirdi("Yalniz mevzuat.adalet.gov.tr/mevzuat/<numara> linki kabul edilir. " + _MEVZUAT_ORNEK, "mevzuat")
    ns, sep, deger = t.partition(":")
    if sep:
        if ns.strip().lower() != MEVZUAT_NS or not KIMLIK_DESENI.match(deger.strip()):
            raise GecersizGirdi("mevzuat kimligi bicimi gecersiz. " + _MEVZUAT_ORNEK, "mevzuat")
        return MevzuatRef("id", deger.strip())
    k = ascii_katla(t)
    turlu = _MEVZUAT_TURLU.match(k)
    if turlu and turlu.group(1) in MEVZUAT_TUR_ONEKLERI:
        return MevzuatRef("no", turlu.group(2), MEVZUAT_TUR_ONEKLERI[turlu.group(1)])
    if _MEVZUAT_NO.match(t):
        return MevzuatRef("no", t)
    if m := _MULGA_SOZU.search(k):  # "556 sayili mulga KHK", "Mulga KHK 556", "mulga Borclar Kanunu"
        r = parse_mevzuat_ref(k[:m.start()] + k[m.end():])
        return replace(r, mevzuat_turu=MULGA_KARSILIGI.get(r.mevzuat_turu or "KANUN", r.mevzuat_turu))
    ad, sayi = kanun_yazimi(t)
    if sayi and ad in _NUMARA_ADI:
        return MevzuatRef("no", sayi, _NUMARA_ADI[ad])
    if len(ad) < 4 or re.search(r"\d", ad):
        raise GecersizGirdi("mevzuat yalniz kanunu gosterir; madde numarasini madde alanina yazin. " + _MEVZUAT_ORNEK, "mevzuat")
    return MevzuatRef("ad", ad, sayi=sayi)
