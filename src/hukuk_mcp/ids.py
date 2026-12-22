"""Belge kimligi grameri (TASARIM 15.1, S6): kimlikler opak ve ad alanlidir.

Karar kimligi: `bedesten:<deger>` ya da yalin `<deger>` (geriye uyum: yalin = Bedesten karar kimligi).
`deger` yalniz harf, rakam, '.', '-' ve '_' (1-40, en az bir harf/rakam). Ayni desen Bedesten arama satirlarini da
denetler (KIMLIK_DESENI): aramanin dondurdugu her kimlik getir/dogrula tarafinda da gecerlidir. URL, bosluklu serbest metin, yol parcasi ve baska ad alani
(`mevzuat:` vb.) `gecersiz_girdi` olur. Neden: modelin kimlik uydurmasi ya da URL/kunye yapistirmasi ag'a gitmeden kesilir.
Hata mesaji girdiyi yankilamaz.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .errors import GecersizGirdi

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
_MEVZUAT_TURLU = re.compile(r"^([A-Za-z_]{3,12})\s+(\d{1,6})$")
# Kaynak tur kodlari: docs/mevzuat-turleri.json (2026-12-19). Yalniz katalogu kurulan turler; baska kisaltma tahmin edilmez.
MEVZUAT_TUR_ONEKLERI = {"kanun": "KANUN", "khk": "KHK", "cbk": "CB_KARARNAME", "cb_kararname": "CB_KARARNAME"}
_MEVZUAT_ORNEK = ("Numara (orn. 6098), turuyle numara (KHK 375, CBK 1, Kanun 269) ya da mevzuat_ara sonucundaki id "
                  "(orn. mevzuat:102921) verin.")


@dataclass(frozen=True)
class MevzuatRef:
    tur: str  # "no" (mevzuat numarasi; katalogdan cozulur) | "id" (kaynagin mevzuatId'si)
    deger: str
    mevzuat_turu: str = ""  # "no" icin istege bagli kaynak tur kodu (KANUN, KHK, CB_KARARNAME); bos = kurulu tum kataloglar


def parse_mevzuat_ref(s: str | None) -> MevzuatRef:
    """Mevzuat referansi: yalin sayi = mevzuat numarasi; `mevzuat:<id>` = kaynak kimligi. Kisaltma (TBK), URL, madde
    eki ve baska ad alani `gecersiz_girdi`: kanun adi tahmini yapilmaz (yanlis kanun = yanlis-pozitif). Mesaj girdiyi yankilamaz."""
    t = (s or "").strip()
    if not t:
        raise GecersizGirdi("mevzuat bos. " + _MEVZUAT_ORNEK, "mevzuat")
    if "://" in t or t.lower().startswith("www."):
        raise GecersizGirdi("mevzuat URL olamaz. " + _MEVZUAT_ORNEK, "mevzuat")
    ns, sep, deger = t.partition(":")
    if sep:
        if ns.strip().lower() != MEVZUAT_NS or not KIMLIK_DESENI.match(deger.strip()):
            raise GecersizGirdi("mevzuat kimligi bicimi gecersiz. " + _MEVZUAT_ORNEK, "mevzuat")
        return MevzuatRef("id", deger.strip())
    turlu = _MEVZUAT_TURLU.match(t)
    if turlu and turlu.group(1).lower() in MEVZUAT_TUR_ONEKLERI:
        return MevzuatRef("no", turlu.group(2), MEVZUAT_TUR_ONEKLERI[turlu.group(1).lower()])
    if not _MEVZUAT_NO.match(t):
        raise GecersizGirdi("mevzuat yalniz numara ya da mevzuat:<id> olabilir (kisaltma ve ad kabul edilmez; "
                            "adla bulmak icin mevzuat_ara). " + _MEVZUAT_ORNEK, "mevzuat")
    return MevzuatRef("no", t)
