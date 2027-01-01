"""Maddenin belli bir tarihteki hali: bugunku resmi metin o tarihte de ayni miydi?

Kaynak yalniz resmi belgenin kendisidir: sondaki "yururluge giris tarihlerini gosterir tablo", dipnotlar ve metin ici
isaretler. Saf islevler; ag ve disk yok. Ilke: `AYNI` ancak ucu de okunup celismediginde denir. Tablo yoksa, ilgili satir
cozulemezse ya da isaretle tablo uyusmazsa sonuc `BELIRSIZ` olur. Eski metin kurulmaz; yalniz dipnotta yazan eski ibare
aktarilir.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from . import mevzuat_madde as mm
from .mevzuat_madde import _katla

_AYLAR = {a: i for i, a in enumerate(("ocak", "subat", "mart", "nisan", "mayis", "haziran", "temmuz", "agustos", "eylul",
                                      "ekim", "kasim", "aralik"), 1)}
_GUN = re.compile(r"(?<!\d)(\d{1,2})\s*[./]{1,2}\s*(\d{1,2})\s*[./]{1,2}\s*(\d{4})(?!\d)")
_GUN_AY = re.compile(r"(?<!\d)(\d{1,2})\s+(" + "|".join(_AYLAR) + r")\s+(\d{4})(?!\d)")
_BELIRSIZ_BASLANGIC = timedelta(days=5 * 366)  # yururluk maddesi okunamayan kanunda ilk yillar icin hukum verilmez
_GECIKME = timedelta(days=2 * 366)  # "... tarihinden baslayarak dokuz ay sonra" (gun yazmiyor); AY m.153: en cok bir yil
_AYBASI = timedelta(days=62)  # "... tarihini izleyen aybasinda"


@dataclass(frozen=True)
class Satir:
    kaynak: str  # degistiren kanun, KHK ya da Anayasa Mahkemesi karari (tablodaki yazimiyla)
    maddeler: tuple[str, ...]
    tarih: date | None  # en erken yururluk (gecmise etkilide gecerlilik) tarihi
    en_gec: date | None
    gecmise_etkili: bool
    cozulemeyen: str  # madde listesinin okunamayan parcasi
    islenemeyen: bool  # degistiren kanunun ana kanuna islenmeyen (gecis) hukmu var
    ham: str
    madde_disi: str = ""  # cetvel, bolum basligi gibi madde metni olmayan degisiklik


@dataclass
class Belge:
    tablo_var: bool = False
    satirlar: list[Satir] = field(default_factory=list)
    okunamayan: int = 0
    rg_tarihi: date | None = None
    yururluk: date | None = None  # kanunun genel yururluk tarihi; kademeli ya da okunamayan yururlukte None
    yururluk_sureyle: bool = False  # "yayimindan alti ay sonra": gun hesabi bir gun oynayabilir, sinirda hukum verilmez
    yururluk_en_gec: date | None = None  # kademeli yururlukte son asamanin gecmis oldugu tarih


def tr(d: date | None) -> str | None:
    return d.strftime("%d.%m.%Y") if d else None


def _gun(y: str, a: int | str, g: str) -> date | None:
    try:
        return date(int(y), int(a), int(g))
    except ValueError:
        return None


def tarihler(s: str) -> list[date]:
    """Metindeki gecerli tarihler, metin sirasinda ('1/7/2012' ve '1 Temmuz 2012')."""
    k = _katla(s)
    bulunan = [(m.start(), _gun(m[3], m[2], m[1])) for m in _GUN.finditer(k)]
    bulunan += [(m.start(), _gun(m[3], _AYLAR[m[2]], m[1])) for m in _GUN_AY.finditer(k)]
    return [d for _, d in sorted(bulunan, key=lambda x: x[0]) if d]


# --------------------------------------------------------------------------- tablo
_ORD = r"(?:inci|nci|uncu|ncu)"
_BOSALT = tuple(re.compile(p) for p in (
    r"“[^”]*”",
    r"islenemeyen\s+huk\w*(?:\s*\([^()]*\))?",
    r"\([^()]*\)",
    r"\d{1,2}\s*[./]\s*\d{1,2}\s*[./]\s*\d{4}(?:\s+tarihli(?:\s+ve)?)?",
    rf"\d{{1,2}}\s*{_ORD}?\s*(?:numarali\s+)?(?:alt\s+)?(?:fikra|bent|bend|cumle|satir)\w*",
    rf"(?<!\w)[a-z]*(?:inci|nci|uncu|ncu)(?!\w)(?<!\d)",
))
_BASKA_KANUN = re.compile(r"\d{1,5}\s+sayili\s+(?!cetvel|liste|tablo)[^,;|]*?(?:kanun|kararname|khk)\w*")
_ARALIK = re.compile(r"(?<![\d/])(\d{1,4})\s*(?:-|ila)\s*(\d{1,4})(?![\d/])")
_MADDE_ANISI = re.compile(r"(?:(ek\s+gecici|gecici|ek|mukerrer)\s+)?(?:(?:madde\w*|md\.?|m\.)\s*)?(?<!\d)(\d{1,4})(?!\d)"
                          r"(?:\s*/\s*([a-z])(?![a-z]))?(\s+mukerrer)?")
_NUMARASIZ = re.compile(r"(?<!\w)(ek\s+gecici|gecici|ek)\s+madde\w*(?!\s*\d)")
_MADDE_DISI = re.compile(r"cetvel|liste|tablo|cizelge|gosterge|baslangic|baslik|baslig|gerekce|(?<!\w)(?:bolum|kisim|kismi|ayirim|ayrim|kitap|fasil|bap)\w*")
_DEVAM = re.compile(r"(?<!\w)(?:fikra|bent|bend|cumle)\w*")  # onceki maddenin fikra ya da bent listesi suruyor
_DOLGU = re.compile(rf"(?<!\w)(?:ve|ile|{_ORD}|madde\w*|md\.?|hukm\w*|hukum\w*|sayili|numarali|ekli|eki|yer|alan|degisik|[a-e]|[ivxl]+)(?!\w)|[^a-z]")


def _madde_listesi(hucre: str) -> tuple[tuple[str, ...], str, str, bool]:
    """(etiketler, madde disi degisiklik, okunamayan parca, islenemeyen hukum var mi).

    Onekten sonra gelen yalin sayi ('Gecici Madde 1, 2') iki turlu de sayilir. Fikra ve bent numaralari, tirnak icleri
    ve baska kanunlarin numaralari madde sayilmaz. Numarasiz 'Ek Madde' 'ek:*' olur."""
    k = _katla(hucre)
    islenemeyen = "islenemeyen" in k
    for p in _BOSALT:
        k = p.sub(lambda m: " " * len(m[0]), k)
    k = _BASKA_KANUN.sub(lambda m: " " * len(m[0]), k)
    out: list[str] = []
    disi: list[str] = []
    kalan: list[str] = []
    onek, bas = "", 0
    for ayrac in [m.start() for m in re.finditer(r"[,;]", k)] + [len(k)]:
        parca, ham, bas0 = k[bas:ayrac], " ".join(hucre[bas:ayrac].split()), bas
        bas = ayrac + 1
        once = len(out)
        for m in _ARALIK.finditer(parca):
            if int(m[1]) < int(m[2]) <= int(m[1]) + 400:
                out += [f"ana:{n}" for n in range(int(m[1]), int(m[2]) + 1)]
        parca = _ARALIK.sub(lambda m: " " * len(m[0]), parca)
        for m in _MADDE_ANISI.finditer(parca):
            if int(m[2]) == 0:
                continue
            tur = "mukerrer" if m[4] else " ".join((m[1] or "ana").split())
            no = str(int(m[2])) + ("/" + mm._buyuk(hucre[bas0 + m.start(3)]) if m[3] else "")
            if tur != "ek gecici":  # "Ek Gecici Madde" bu sunucuda adreslenmez
                out.append(f"{tur}:{no}")
            if m[1]:
                onek = tur
            elif onek and onek != "ek gecici" and tur == "ana":
                out.append(f"{onek}:{no}")
        kalinti = _MADDE_ANISI.sub(" ", parca)
        numarasiz = _NUMARASIZ.search(kalinti)
        if numarasiz and len(out) == once:
            if " " not in numarasiz[1].strip():
                out.append(f"{numarasiz[1]}:*")
            continue
        if _MADDE_DISI.search(kalinti):
            disi.append(ham)
        elif len(out) == once and not (out and _DEVAM.search(_katla(hucre[bas0:ayrac]))) and _DOLGU.sub("", kalinti):
            kalan.append(ham)
    return tuple(dict.fromkeys(out)), ", ".join(disi), ", ".join(kalan), islenemeyen


def _yururluk_hucresi(s: str) -> tuple[date | None, date | None, bool]:
    """(en erken, en gec, gecmise etkili)."""
    k, ds = _katla(s), tarihler(s)
    if not ds:
        return None, None, False
    gecerli = re.search(r"tarihinden\s+(?:itibaren\s+)?gecerli", k)
    if gecerli and (once := tarihler(s[:gecerli.start() + 1])):
        return once[-1], (max(ds) if len(ds) > 2 else once[-1]), True
    son = re.search(r"\(([^()]*)\)\s*\.?\s*$", s) or re.search(r"tarihte\s+([\d./ ]+)\)\s*$", s)
    if son and len(tarihler(son[1])) == 1:
        d = tarihler(son[1])[0]
        return d, d, False
    if len(ds) > 1:
        return min(ds), max(ds), False
    if re.search(r"sonra|baslayarak", k):
        return ds[0], ds[0] + _GECIKME, False
    if re.search(r"izleyen|takip eden", k):
        return ds[0], ds[0] + _AYBASI, False
    return ds[0], ds[0], False


def _baslik_turu(h: list[str], s: str) -> tuple[str, tuple[int, int, int] | None] | None:
    """Tablo basligi mi: ('ana', sutunlar) | ('oran', None) | ('kaldirilan', None) | ('bilinmeyen', None); degilse None."""
    k = [_katla(x) for x in h]
    if tarihler(s) or re.match(r"\d|khk\s*[/-]\s*\d", k[0]) or not re.search(r"kanun|khk|kararname|karar|mevzuat|sira", k[0]):
        return None
    tum = " ".join(k)
    if "yururlukten kaldirilan" in k[0]:
        return "kaldirilan", None
    if re.search(r"degisiklik\s+goren", tum):
        return "oran", None
    if not re.search(r"yururlu\w*\s+gir", tum):
        return None
    tarih = [i for i, x in enumerate(k) if re.search(r"yururlu\w*\s+gir", x)]
    madde = [i for i, x in enumerate(k) if "madde" in x and i not in tarih]
    kaynak = next((i for i in range(len(k)) if i not in tarih + madde), None)
    if len(tarih) != 1 or len(madde) != 1 or kaynak is None:
        return "bilinmeyen", None
    return "ana", (kaynak, madde[0], tarih[0])


def _kaba_tarih(s: str) -> tuple[date | None, date | None]:
    ds = tarihler(s)
    return (max(ds), max(ds)) if ds else (None, None)


def _tablo_oku(metin: str, no: str) -> tuple[bool, list[Satir], int]:
    var, satirlar, okunamayan = False, [], 0
    tur, sutun, genislik, yeni_baslik = "", None, 0, False
    onceki: list[str] = []  # birlestirilmis hucreler ust satirdan tamamlanir
    tablo_no = 0
    tarihsiz: list[tuple[int, int]] = []  # (satir, tablo): taninmayan tablodaki tarihsiz satirlar
    tablo_sonu: dict[int, date] = {}
    kendi = re.compile(rf"(?<!\d){re.escape(no)}\s+sayili\s+(?:kanun|khk|cumhur\w+\s+karar)\w*") if no else None
    for satir in metin.split("\n"):
        s = satir.strip()
        if " | " not in s:
            if tur and re.match(r"\[\d{1,4}\]|(?:ek |gecici )?madde \d", _katla(s)):
                tur = ""
            continue
        h = [x.strip() for x in s.split(" | ")]
        baslik = _baslik_turu(h, s)
        if baslik:
            tur, sutun = baslik
            genislik, onceki, yeni_baslik, tablo_no = len(h), [], True, tablo_no + 1
            var = var or tur == "ana"
            continue
        if not tur:
            continue
        if yeni_baslik and not re.search(r"\d", s):  # ikinci baslik satiri ("Sayisi | Resmi Gazete Tarihi")
            if tur == "ana" and genislik == 3 and len(h) == 2 and sutun and sutun[0] == 0:
                genislik, sutun = 4, (0, sutun[1] + 1, sutun[2] + 1)
            continue
        yeni_baslik = False
        if tur == "bilinmeyen":
            d0, d1 = _kaba_tarih(s)
            if d1:
                tablo_sonu[tablo_no] = max(d1, tablo_sonu.get(tablo_no, d1))
            else:
                tarihsiz.append((len(satirlar), tablo_no))
            satirlar.append(Satir(h[0][:120], (), d0, d1, False, s[:200], False, s))
        elif tur == "oran":
            etiketler, _, kalan, _ = _madde_listesi(h[-1])
            d0, d1 = _kaba_tarih(" | ".join(h[:-1]))
            satirlar.append(Satir(" ".join(h[:2])[:120], etiketler, d0, d1, False, kalan, False, s))
        elif tur == "kaldirilan":
            m = kendi.search(_katla(h[0])) if kendi else None
            if m:
                bolum = re.split(r"\d{1,5}\s+sayılı", h[0][m.end():], maxsplit=1)[0]
                d0, d1 = _kaba_tarih(" | ".join(h[1:]))
                satirlar.append(Satir(f"{h[-2] if len(h) > 3 else h[-1]} (kaldirilan hukumler listesi)"[:120],
                                      _madde_listesi(bolum)[0], d0, d1, False, "", False, s))
        else:
            if len(h) == genislik + 1 and re.fullmatch(r"\d{1,3}\s*\.?", h[0]):
                h = h[1:]
            eksik = genislik - len(h)
            tarihli = tarihler(h[-1]) or re.search(r"yayim|tarih|izleyen|aybas", _katla(h[-1]))
            if sutun and 0 < eksik <= sutun[1] and tarihli and onceki:
                h = onceki[:eksik] + h
            if len(h) != genislik or sutun is None:
                okunamayan += 1
                etiketler = _madde_listesi(" , ".join(h[1:]))[0]
                satirlar.append(Satir(h[0][:120], etiketler, None, None, False, "" if etiketler else s[:200], False, s))
                continue
            h = [x or (onceki[i] if onceki and i < sutun[1] else "") for i, x in enumerate(h)]
            onceki = h
            kaynak, maddeler, yururluk = (" ".join(h[i].split()) for i in sutun)
            etiketler, disi, kalan, islenemeyen = _madde_listesi(maddeler)
            d0, d1, gecmis = _yururluk_hucresi(yururluk)
            karar = _AYM.search(kaynak)
            if karar and d0 and (kt := tarihler(karar[1])) and d0 < kt[0]:  # canli 2547: karar tarihinden once yururluk
                d0 = d1 = None
            if not (etiketler or disi or kalan or islenemeyen):
                kalan = "madde yazmiyor"
            satirlar.append(Satir(kaynak, etiketler, d0, d1, gecmis, kalan, islenemeyen, s, disi))
    for i, no_ in tarihsiz:
        if no_ in tablo_sonu:
            satirlar[i] = replace(satirlar[i], en_gec=tablo_sonu[no_] + _GECIKME)
    return var, satirlar, okunamayan


# --------------------------------------------------------------------------- belge
_RG = re.compile(r"Yayımland\w{1,3}\s+R(?:esm.|\.)\s*Gazete\w*[^\n]{0,60}", re.IGNORECASE)
_YURURLUGE_GIRER = re.compile(r"\bbu\s+(?:kanun|kararname|cumhurbaskanligi kararnamesi|kanun hukmunde kararname|tuzuk|yonetmelik)\w*"
                              r"[^\n]{0,200}?yururluge\s+gir(?:er|mistir)")


_YAYIMDAN_SONRA = re.compile(r"yayimi?\w*\s+tarih(?:inden|ten)\s+(?:itibaren\s+)?(\d{1,2}|\w+)\s+(ay|yil)\s+sonra")


def _sure_ekle(rg: date, sayi: str, birim: str) -> date | None:
    n = int(sayi) if sayi.isdigit() else _SAYI_SOZU.get(sayi)
    if not n:
        return None
    ay = rg.month - 1 + n * (12 if birim == "yil" else 1)
    for gun in range(rg.day, 27, -1):  # 31 Ocak + 1 ay = 28 Subat
        if d := _gun(str(rg.year + ay // 12), ay % 12 + 1, str(gun)):
            return d
    return _gun(str(rg.year + ay // 12), ay % 12 + 1, str(rg.day))


def _yururluk_tarihi(metin: str, rg: date | None) -> tuple[date | None, bool]:
    """(tarih, sureyle mi). 'Bu Kanun ... tarihinde yururluge girer' maddesi. Birden cok hukum, kademeli yururluk ya da baska kosul: None."""
    adaylar = []
    for satir in metin.split("\n"):
        k = _katla(satir)
        m = _YURURLUGE_GIRER.search(k)
        if m and len(k) < 400:
            adaylar.append((k, m.group(0)))
    if len(adaylar) != 1:
        return None, False
    k, cumle = adaylar[0]
    if len(re.findall(r"yururlu", k)) > 1 or re.search(r"\d+\s*(?:inci|nci|uncu|ncu)\s+madde|maddeleri|fikra", k):
        return None, False
    ds = tarihler(cumle)
    if rg and not ds and (m := _YAYIMDAN_SONRA.search(cumle)):
        return _sure_ekle(rg, m[1], m[2]), True
    if len(ds) == 1 and not re.search(r"sonra|itibaren\s+(?:\w+\s+){0,3}(?:ay|yil|gun)", cumle):
        return ds[0], False
    ayni_gun = not ds and re.search(r"yayimi?\s+tarihinde(?!\w)|yayimlandigi\s+tarihte(?!\w)", cumle)
    return (rg if ayni_gun else None), False


_SAYI_SOZU = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10,
              "onbir": 11, "oniki": 12, "onbes": 15, "onsekiz": 18, "yirmidort": 24}
_SURE = re.compile(r"(?<!\w)(\d{1,3}|(?:on |yirmi )?[a-z]+)\s+(gun|hafta|ay|yil)(?!\w)")
_SURE_GUN = {"gun": 1, "hafta": 7, "ay": 31, "yil": 366}
_BLOK_SONU = re.compile(r"(?:(?:ek|gecici|mukerrer)\s+)?madde\s*\d")


def _yururluk_en_gec(metin: str, rg: date | None) -> date | None:
    """Yururluk maddelerindeki son asama: yazili tarihler ve 'alti ay sonra' gibi sureler. Okunamazsa None."""
    satirlar = metin.split("\n")
    k = [_katla(x) for x in satirlar]
    adaylar: list[date] = []
    for i, x in enumerate(k):
        if "yururluge gir" not in x or not re.search(r"yururluge\s+gir(?:er|mistir)", x):
            continue
        bas = i
        while bas > 0 and i - bas < 25 and not _BLOK_SONU.match(k[bas]):
            bas -= 1
        blok, kb = "\n".join(satirlar[bas:i + 1]), " ".join(k[bas:i + 1])
        if not re.search(r"(?<!\w)bu\s+(?:kanun|kararname|khk|cumhurbaskanligi|tuzuk|yonetmelik)", kb) or len(kb) > 3000:
            continue
        ds = tarihler(blok) + ([rg] if rg else [])
        if not ds:
            return None
        sureler = [0]
        for m in _SURE.finditer(kb):
            n = int(m[1]) if m[1].isdigit() else _SAYI_SOZU.get(m[1].replace(" ", ""), 0)
            sureler.append(n * _SURE_GUN[m[2]])
        if "izleyen" in kb or "takip eden" in kb:
            sureler.append(_AYBASI.days)
        adaylar.append(max(ds) + timedelta(days=max(sureler)))
    return max(adaylar) if adaylar else None


def belge_oku(metin: str) -> Belge:
    bas = metin[:3000]
    m = _RG.search(bas)
    ds = tarihler(bas[m.start():m.end()]) if m else []
    rg = ds[0] if ds else None
    no = re.search(r"(?:Kanun Numarası|Kararnamenin Sayısı|Kararnamesinin Sayısı)\s*:\s*(\d{1,5})", bas)
    var, satirlar, okunamayan = _tablo_oku(metin, no[1] if no else "")
    yururluk, sureyle = _yururluk_tarihi(metin, rg)
    return Belge(var, satirlar, okunamayan, rg, yururluk, sureyle, _yururluk_en_gec(metin, rg))


# --------------------------------------------------------------------------- madde
_TARIHLI_KANUN = re.compile(r"(\d{1,2}\s*[./]\s*\d{1,2}\s*[./]\s*\d{4})\s+tarihli(?:\s+ve)?\s+(\d{2,5})\s+sayılı(?!\s+Resm)")
_KARARNAME = re.compile(r"(?<!\d)(\d{1,3})\s+(?:sayılı|numaralı)\s+Cumhurbaşkanlığı\s+Kararname")
_AYM = re.compile(r"Anayasa\s+Mahkemesi[’'\w]*\s+(\d{1,2}\s*[./]\s*\d{1,2}\s*[./]\s*\d{4})")
_NESNE = r"(?:ibare|kelime|sözcü|cümle|say|unvan|rakam|oran|deyim)\w*"
_DEGISTI = re.compile(r"“([^“”]{1,600})”\s*" + _NESNE + r"[,]?\s*(?:sırasıyla\s*)?“([^“”]{1,900})”\s*(?:şeklinde|olarak|biçiminde)")
_CIKTI = re.compile(r"“([^“”]{1,600})”\s*" + _NESNE + r"\s+(?:madde\s+|fıkra\s+|bent\s+)?(?:metninden\s+)?(?:çıkarıl|yürürlükten kaldırıl|iptal edil)")


def _no(kaynak: str) -> str:
    """'7161', 'KHK/700' -> kanun numarasi; Anayasa Mahkemesi kararinda bos."""
    if "anayasa mahkemesi" in _katla(kaynak):
        return ""
    if re.fullmatch(r"\d{1,5}", kaynak.strip()):
        return kaynak.strip()
    m = re.search(r"(?<![\d/.])\d{2,5}(?![\d.]|/\d)", kaynak.replace("KHK/", "").replace("KHK-", ""))
    return m.group(0) if m else ""


def _izler(m: mm.Madde) -> list[tuple[date | None, str, str]]:
    """Maddenin kendi degisiklik izleri: (tarih, kanun no ya da 'AYM', gosterim). Isaretler ve maddeye bagli dipnotlar."""
    out: list[tuple[date | None, str, str]] = []
    for i in m.isaretler:
        if i.tur == "diger" and not i.kanun_no:
            continue
        ds = tarihler(i.tarih or "")
        no = re.sub(r"^\D+", "", i.kanun_no or "")
        out.append((ds[0] if ds else None, no or ("AYM" if i.tur == "iptal" else ""), i.kanun_no or i.ham[:80]))
    for d in m.dipnotlar:
        tirnaksiz = re.sub(r"“[^“”]*”", " ", d)  # tirnak icindeki kanunlar degistiren kanun degildir
        for x in _TARIHLI_KANUN.finditer(tirnaksiz):
            out.append((tarihler(x[1])[0] if tarihler(x[1]) else None, x[2], x[2]))
        for x in _KARARNAME.finditer(tirnaksiz):
            ds = tarihler(tirnaksiz[:x.start()])
            out.append((ds[-1] if ds else None, x[1], f"{x[1]} sayili Cumhurbaskanligi Kararnamesi"))
        for x in _AYM.finditer(tirnaksiz):
            out.append((tarihler(x[1])[0] if tarihler(x[1]) else None, "AYM", "Anayasa Mahkemesi karari " + x[1]))
    return out


def eski_ibareler(m: mm.Madde, kanunlar: set[str] | None = None, aym: bool = True) -> list[dict]:
    """Dipnotta tirnak icinde yazan eski ibareler; `kanunlar` verilirse yalniz o kanunlarin (ve `aym` ise iptallerin)."""
    out = []
    for d in m.dipnotlar:
        no = re.match(r"\[(\d{1,4})\]", d)
        if kanunlar is not None and not (aym and _AYM.search(d)) and not any(
                re.search(rf"(?<!\d){re.escape(k)}\s+(?:sayılı|numaralı)", d) for k in kanunlar):
            continue
        for x in _DEGISTI.finditer(d):
            out.append({"eski": x[1].strip(), "yeni": x[2].strip(), "dipnot": int(no[1]) if no else None})
        for x in _CIKTI.finditer(d):
            out.append({"eski": x[1].strip(), "yeni": "", "dipnot": int(no[1]) if no else None})
    return out


_IPTAL_IBARE = re.compile(r"[“\"]([^“”\"]{2,900})[”\"]")
_IPTAL_TARIHI = re.compile(r"sonra\s*\(([^()]*)\)")
_IPTAL_SURESI = re.compile(r"tarihinden\s+(?:başlayarak|itibaren)\s+(\w+)\s+(ay|yıl)\s+sonra")
_SAYI_ADI = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10}


def iptal_kayitlari(m: mm.Madde) -> list[dict]:
    """Anayasa Mahkemesi iptal dipnotlari: {dipnot, metin, ibareler, yonunden, yururluk}. `yururluk` None: ileri tarih yazmiyor
    (karar yayimiyla yururlukte). `ibareler` bos: iptal ibareye degil fikraya, cumleye ya da maddeye ait."""
    out = []
    for d in m.dipnotlar:
        if not re.search(r"Anayasa\s+Mahkemesi", d) or "iptal" not in d:
            continue
        yururluk = None
        if (x := _IPTAL_TARIHI.search(d)) and (ds := tarihler(x[1])):
            yururluk = ds[-1]
        elif (x := _IPTAL_SURESI.search(d)) and (ds := tarihler(d[:x.end()])) and (n := int(x[1]) if x[1].isdigit() else _SAYI_ADI.get(x[1])):
            ay = ds[-1].month - 1 + n * (12 if x[2] == "yıl" else 1)
            yururluk = date(ds[-1].year + ay // 12, ay % 12 + 1, min(ds[-1].day, 28))
        no = re.match(r"\[(\d{1,4})\]", d)
        ibareler = [y for x in _IPTAL_IBARE.finditer(d) if (y := re.sub(r"^[\s.\u2026]+|[\s.\u2026]+$", "", x[1]))]
        out.append({"dipnot": int(no[1]) if no else None, "metin": d, "ibareler": ibareler,
                    "yonunden": bool(re.search(r"yönünden|yönüyle", d)), "yururluk": yururluk})
    return out


def _ibare_zinciri(m: mm.Madde, t: date, kanunlar: set[str], aym: bool) -> list[dict]:
    """t'den sonraki degisikliklerin ibareleri, zincir olarak: '2.500' > '3.500' > '20.000' ise {eski: 2.500, yeni: 20.000}.
    Boylece 'o tarihte yazan' diye zincirin ortasindaki bir ibare gosterilmez."""
    sonraki = {id(d) for d in m.dipnotlar if (ds := tarihler(re.sub(r"“[^“”]*”", " ", d))) and ds[0] > t}
    halka: list[dict] = []
    for d in m.dipnotlar:
        tek = mm.Madde(m.etiket, m.tekrar_sirasi, m.bolge, m.baslik, m.metin, dipnotlar=[d])
        for x in eski_ibareler(tek, None if id(d) in sonraki else kanunlar, aym):
            once = next((h for h in halka if h["yeni"] and _katla(h["yeni"]) == _katla(x["eski"])), None)
            if once:
                once["yeni"] = x["yeni"]
            else:
                halka.append(dict(x))
    return halka


_KALDIRDI = re.compile(r"(?<!\d)(\d{2,5})\s+sayılı\s+([A-ZÇĞİÖŞÜ][^.;:()\n]{2,140}?(?:Kanunu?|Kararnamesi?|Meden.si))\s+"
                       r"(?:(?:bütün\s+)?ek(?:leri)?\s+ve\s+değişiklikleri\s+ile\s+birlikte\s+)?(?:tümüyle\s+)?yürürlükten\s+kaldırılmıştır")


def kaldirdiklari(maddeler: list[mm.Madde]) -> list[dict]:
    """Kanunun butunuyle yururlukten kaldirdigi eski kanunlar ('818 sayili Borclar Kanunu yururlukten kaldirilmistir').
    Tek madde ya da fikra kaldiran hukum sayilmaz; olay tarihi yeni kanundan onceyse bakilacak metni gosterir."""
    return [{"no": x[1], "ad": " ".join(x[2].split())} for m in maddeler if m.bolge == "ana" for x in _KALDIRDI.finditer(m.metin)]


def _sonradan_eklendi(m: mm.Madde) -> str:
    """Maddenin butunu bir kanunla eklendiyse o kanunun numarasi ('EK MADDE 1 - (Ek: 24/11/2016-6763/46 md.)')."""
    satirlar = mm._govde_satirlari(m)
    ilk = re.sub(r"^[^\w(]+", "", satirlar[0]) if satirlar else ""
    for i in m.isaretler:
        if i.tur == "ek" and i.kapsam is None and ilk.startswith(i.ham):
            return re.sub(r"^\D+", "", i.kanun_no or "")
    return ""


def kalkmis_hal(hal: dict, no: str, kalkis: dict | None, t: date) -> dict:
    """Butunuyle kalkmis mevzuatta `tarihte` sonucu. Belgenin tablosu kanunun kendi kalkisini gostermez: "sonraki degisiklik yok"
    demek o gun yururlukte oldugu anlamina gelmez. Hukum "yoktu" da denmez: gecis hukmu eski kanunu bir sure daha uygulatabilir."""
    gun = date.fromisoformat(kalkis["tarih"]) if kalkis and kalkis.get("tarih") else None
    if hal["durum"] == "YURURLUKTE_DEGIL" or (gun and t < gun):
        return hal
    if gun is None:
        return hal | {"durum": "BELIRSIZ", "aciklama": "Mevzuat yürürlükten kaldırılmış; kalkış günü yerel belgelerden okunamadı, "
                                                       "o tarihte yürürlükte olduğu söylenemez."}
    yeni = f" Yerine {kalkis['yeni']} sayılı düzenleme geldi." if kalkis.get("yeni") else ""
    return hal | {"durum": "BELIRSIZ", "aciklama": f"{no} sayılı mevzuat {tr(gun)} tarihinde yürürlükten kalktı.{yeni} Bu tarihteki olaya "
                                                   "ancak bir geçiş hükmü varsa uygulanır."}


def tarihte(m: mm.Madde, b: Belge, t: date) -> dict:
    """durum: AYNI (bugunku metin o tarihte de gecerli) | DEGISMIS | YURURLUKTE_DEGIL | BELIRSIZ."""
    etiket = m.etiket.anahtar()
    out: dict = {"tarih": tr(t), "durum": "BELIRSIZ", "aciklama": "", "sonraki_degisiklikler": [], "eski_ibareler": [], "notlar": []}

    def son(durum: str, aciklama: str) -> dict:
        out.update(durum=durum, aciklama=aciklama)
        return out

    if m.bolge != "ana":
        return son("BELIRSIZ", "Madde ana metinde değil; tarih karşılaştırması yalnız ana metin için yapılır.")
    if b.rg_tarihi and t < b.rg_tarihi:
        return son("YURURLUKTE_DEGIL", f"Mevzuat {tr(b.rg_tarihi)} tarihinde yayımlandı.")
    if b.yururluk and b.yururluk_sureyle and abs((t - b.yururluk).days) <= 1:
        return son("BELIRSIZ", f"Mevzuatın yürürlüğü yayımdan sonraki bir süreye bağlı ({tr(b.yururluk)}); sorulan gün sınırda.")
    if b.yururluk and t < b.yururluk:
        return son("YURURLUKTE_DEGIL", f"Mevzuat {tr(b.yururluk)} tarihinde yürürlüğe girdi.")
    if not b.tablo_var:
        return son("BELIRSIZ", "Resmi belgede yürürlük tablosu okunamadı; maddenin o tarihteki hali söylenemez.")

    ilgili = [s for s in b.satirlar if etiket in s.maddeler]
    sonraki = [s for s in ilgili if s.tarih and s.tarih > t]
    out["sonraki_degisiklikler"] = [{"kaynak": s.kaynak, "yururluk": tr(s.tarih), "gecmise_etkili": s.gecmise_etkili}
                                    for s in sonraki]
    for s in b.satirlar:
        if s.en_gec and s.en_gec > t:
            if s.islenemeyen:
                out["notlar"].append(f"{s.kaynak}: ana metne işlenmeyen hükmü var ({tr(s.tarih)}); geçiş kuralı olabilir.")
            if s.madde_disi:
                out["notlar"].append(f"{s.kaynak}: madde dışında da değişiklik yaptı ({tr(s.tarih)}): {s.madde_disi[:80]}")
    if sonraki:
        nolar = {_no(s.kaynak) for s in sonraki}
        out["eski_ibareler"] = _ibare_zinciri(m, t, nolar - {""}, "" in nolar)
        ekleyen = _sonradan_eklendi(m)
        if ekleyen and ekleyen in nolar:
            return son("YURURLUKTE_DEGIL", f"Madde {ekleyen} sayılı Kanunla sonradan eklendi; o tarihte yoktu.")
        return son("DEGISMIS", "Madde bu tarihten sonra değişti: "
                   + ", ".join(dict.fromkeys(f"{s.kaynak} ({tr(s.tarih)})" for s in sonraki))
                   + ". Bugünkü metin o tarihin metni değildir.")

    hepsi = etiket.split(":")[0] + ":*"
    supheli = [f"{s.kaynak}: yürürlük tarihi okunamadı" for s in ilgili if s.tarih is None]
    supheli += [f"{s.kaynak}: {tr(s.tarih)} ile {tr(s.en_gec)} arasında kademeli yürürlük"
                for s in ilgili if s.tarih and s.tarih <= t < s.en_gec]
    supheli += [f"{s.kaynak}: madde listesi okunamadı ({(s.cozulemeyen or s.ham)[:60]})" for s in b.satirlar
                if (s.cozulemeyen or hepsi in s.maddeler) and (s.en_gec is None or s.en_gec > t)]
    tablodaki = {_no(s.kaynak) for s in ilgili} - {""}
    aym = any(not _no(s.kaynak) for s in ilgili)
    for d, no, ad in _izler(m):
        if (no == "AYM" and aym) or no in tablodaki:
            continue
        kanunun = [s.en_gec for s in b.satirlar if no and no != "AYM" and s.en_gec and _no(s.kaynak) == no]
        if d is not None and max([d, *kanunun]) <= t:
            continue
        supheli.append(f"{ad}: metinde değişiklik izi var, tabloda bu madde için satır yok")
    for dip in m.dipnotlar:
        tirnaksiz = re.sub(r"“[^“”]*”", " ", dip)
        if (any(x > t for x in tarihler(tirnaksiz)) and not (aym and _AYM.search(tirnaksiz))
                and not any(re.search(rf"(?<!\d){re.escape(n)}\s+(?:sayılı|numaralı)", tirnaksiz) for n in tablodaki)):
            supheli.append(f"dipnot {dip[:60]}: bu tarihten sonraki bir işlemi anlatıyor")
    if supheli:
        return son("BELIRSIZ", "; ".join(dict.fromkeys(supheli)) + ".")
    if b.yururluk is None:
        esik = b.yururluk_en_gec or (b.rg_tarihi + _BELIRSIZ_BASLANGIC if b.rg_tarihi else None)
        if esik is None or t < esik:
            return son("BELIRSIZ", "Mevzuat kademeli yürürlüğe girdi ya da yürürlük tarihi okunamadı; sorulan tarih "
                       + (f"{tr(esik)} öncesinde." if esik else "için hüküm verilemez."))
    geriye = [f"{s.kaynak} sayılı düzenleme bu metni geçmişe etkili olarak {tr(s.tarih)} tarihinden geçerli kıldı" + (f", yayımı {tr(y)}" if y else "")
              for s in ilgili if s.gecmise_etkili and s.tarih and s.tarih <= t and (y := max(tarihler(s.ham), default=None)) and y > t]
    if geriye:
        return son("AYNI", "; ".join(geriye) + ". Olay tarihinde metin henüz yayımlanmamıştı; uygulanıp uygulanmayacağını ayrıca değerlendirin.")
    return son("AYNI", "Resmi belgenin tablosunda, dipnotlarında ve metin içi işaretlerinde bu tarihten sonraki bir değişiklik yok.")
