"""Alinti dogrulama. Yanlis-pozitif uretmemek oncelikli: yaklasik eslesme ASLA 'dogrulandi' saymaz."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from .normalize import birim_norm, canonical_birim, esas_uyumu, fmt_tr, no_equal, fold_with_map, parse_date

MIN_QUOTE_CHARS = 12


@dataclass
class QuoteResult:
    durum: str  # birebir | normalize | yok | cok_kisa
    offset: Optional[int] = None  # orijinal metindeki baslangic indeksi
    uzunluk: Optional[int] = None
    baglam: str = ""
    en_uzun_ortak: str = ""
    kapsam_orani: float = 0.0
    kesik: str = ""  # alinti metinde yalniz bir sozcugun ya da sayinin parcasi olarak geciyor: metindeki tam sozcuk
    notlar: list[str] = field(default_factory=list)


def _context(text: str, start: int, end: int, pad: int = 150) -> str:
    a, b = max(0, start - pad), min(len(text), end + pad)
    return text[a:b].replace("\n", " ")


def _bitisik(sol: str, sag: str) -> bool:
    """Iki metin parcasinin sinirinda sozcuk ya da sayi ikiye bolunuyor mu? ('oni|ki', '1|20.000', '20.000|,50')"""
    if not sol or not sag:
        return False
    if sol[-1].isalnum() and sag[0].isalnum():
        return True
    return bool(re.search(r"\d[.,]?$", sol) and re.match(r"[.,]?\d", sag) and (sol[-1].isdigit() or sag[0].isdigit()))


def _yerler(ft: str, fq: str):
    pos = ft.find(fq)
    while pos >= 0:
        yield pos
        pos = ft.find(fq, pos + 1)


def _find(text: str, quote: str, mode: str, *, sozcuk: bool = True) -> Optional[tuple[int, int]]:
    """Alintinin metindeki yeri. `sozcuk`: bastaki ve sondaki sozcuk ile sayi metinde tam olmali; 'iki yila kadar',
    'oniki yila kadar' icinde, 'hukuk duzeni koru', 'hukuk duzeni korumaz' icinde bulunmus sayilmaz."""
    ft, tmap = fold_with_map(text, mode)
    fq, _ = fold_with_map(quote, mode)
    if not fq:
        return None
    for pos in _yerler(ft, fq):
        son = pos + len(fq)
        if not sozcuk or not (_bitisik(ft[max(0, pos - 2):pos], fq[:2]) or _bitisik(fq[-2:], ft[son:son + 2])):
            return tmap[pos], tmap[son - 1] + 1
    return None


def _kesik_sozcuk(text: str, quote: str) -> str:
    """Alinti metinde yalniz parca olarak geciyorsa, ikiye bolunen sozcugun ya da sayinin metindeki tam hali."""
    y = _find(text, quote, "full", sozcuk=False)
    if not y:
        return ""
    for konum in y:
        sol = re.search(r"[\w.,]*$", text[:konum])[0]
        sag = re.match(r"[\w.,]*", text[konum:])[0]
        if _bitisik(sol, sag):
            return (sol + sag).strip(".,")
    return ""


def locate(text: str, quote: str) -> QuoteResult:
    q = quote.strip()
    if len(fold_with_map(q, "ws")[0]) < MIN_QUOTE_CHARS:
        return QuoteResult("cok_kisa", notlar=[f"Alinti en az {MIN_QUOTE_CHARS} karakter olmali; kisa ifade ayirt edici degildir."])
    hit = _find(text, q, "ws")
    if hit:
        return QuoteResult("birebir", hit[0], hit[1] - hit[0], _context(text, *hit))
    hit = _find(text, q, "full")
    if hit:
        return QuoteResult(
            "normalize",
            hit[0],
            hit[1] - hit[0],
            _context(text, *hit),
            notlar=["Yalniz buyuk/kucuk harf, tirnak/tire turu veya bosluk farki var; icerik ayni. Dilekcede birebir yazmak icin baglamdaki asil metni kullanin."],
        )
    if kesik := _kesik_sozcuk(text, q):
        return QuoteResult("yok", kesik=kesik, notlar=[f'Alinti sozcugun ya da sayinin ortasindan kesilmis; metinde "{kesik}" yaziyor. Tam sozcukle yazin.'])
    # bulunamadi: en uzun ortak parcayi raporla (bilgi amacli, dogrulama DEGIL)
    ft, tmap = fold_with_map(text, "full")
    fq, _ = fold_with_map(q, "full")
    sm = SequenceMatcher(None, ft, fq, autojunk=False)
    m = sm.find_longest_match(0, len(ft), 0, len(fq))
    res = QuoteResult("yok")
    if m.size >= 8:
        res.en_uzun_ortak = fq[m.b : m.b + m.size]
        res.kapsam_orani = round(m.size / max(1, len(fq)), 2)
        s = tmap[m.a]
        e = tmap[m.a + m.size - 1] + 1
        res.offset = s
        res.baglam = _context(text, s, e)
        res.notlar.append("Alinti metinde YOK. En uzun ortak parca bilgi icindir; bu bir dogrulama degildir.")
    else:
        res.notlar.append("Alintiyla anlamli bir ortak parca bulunamadi.")
    return res


# --- Kimlik capraz kontrolu: getirilen belge, kayitli kunyedeki karara mi ait? -----------------------------
_WS = re.compile(r"\s+")
_NO_TOKEN = re.compile(r"(?<!\d)((?:19|20)\d{2})\s*/\s*(\d{1,6}(?:\s*-\s*\d{1,6})?)(?!\d)")


# Genel Kurul basligi. Metinlerdeki bicimler: 2011/1-43, 2004/4.MD-187, 2005/16HD-32, 2004/YYB-111.
_KURUL_BASLIGI = re.compile(r"[\s*#]*(?:Hukuk|Ceza) Genel Kurulu\s+((?:19|20)\d{2})\s*/\s*(\d{1,2}|[YK]YB)"
                            r"(?:\s*\.?\s*[HCM]\.?D)?\s*[-\u2013?]\s*(\d{1,6})(?!\d)")


def kurul_esas_no(markdown: str) -> str | None:
    """Genel Kurul kararinin kendi basligindaki daire numarali esas no ('2011/1-43'); baslikta daire numarasi yoksa None."""
    m = _KURUL_BASLIGI.match(markdown or "")
    return f"{m[1]}/{m[2]}-{m[3]}" if m else None


def kimlik_capraz_kontrol(markdown: str, esas: str | None, karar: str | None, *, yakin: int = 400, genis: int = 1500) -> dict:
    """Belge basindaki esas/karar numaralarini kayitli kunyeyle karsilastirir.

    eslesti: beklenen tum numaralar belge basinda var | kismi: bazilari var | celisti: belge BASINDA (ilk `yakin` karakter)
    numara var ama beklenenlerin hicbiri `genis` karakter icinde yok | dogrulanamadi: belge basinda numara yok
    | kunye_yok: karsilastirilacak kayitli numara yok. Yalniz aday uyarisidir; 'celisti' teyidi engeller.
    Genel Kurul: baslikta 2011/1-43, kayitta 2011/43 yaziyorsa ve karar numarasi da tutuyorsa esas no bulunmus sayilir.
    """
    expected = {k: v for k, v in (("esas_no", esas), ("karar_no", karar)) if v and str(v).strip()}
    if not expected:
        return {"durum": "kunye_yok", "bulunan": [], "bastaki": [], "beklenen": {}}

    def toks(txt: str) -> list[str]:
        return sorted({y + "/" + _WS.sub("", n) for y, n in _NO_TOKEN.findall(txt)})

    wide, near = toks(markdown[:genis]), toks(markdown[:yakin])
    b = baslik_kunyesi(markdown)
    if b and "karar_no" in expected and not no_equal(b["karar_no"], karar):
        # Kararin kendi basligi baska numara tasiyor: govdede gecen beklenen numara, atif yapilan baska kararin numarasidir.
        esas_ayni = "esas_no" in expected and no_equal(b["esas_no"], esas)
        return {"durum": "kismi" if esas_ayni else "celisti", "bulunan": wide[:8], "bastaki": [b["esas_no"], b["karar_no"]],
                "beklenen": expected, "alan_bulundu": {k: k == "esas_no" and esas_ayni for k in expected}, "baslik_farkli": True}
    found = {k: any(no_equal(t, v) for t in wide) for k, v in expected.items()}
    if found.get("karar_no") and found.get("esas_no") is False:
        found["esas_no"] = esas_uyumu(esas, kurul_esas_no(markdown), "HGK") is True
    if all(found.values()):
        durum = "eslesti"
    elif any(found.values()):
        durum = "kismi"
    elif near:
        durum = "celisti"
    else:
        durum = "dogrulanamadi"
    return {"durum": durum, "bulunan": wide[:8], "bastaki": near[:4], "beklenen": expected, "alan_bulundu": found}


# Bedesten metninin ilk satiri: "Danıştay 6. Daire Başkanlığı 2020/2341 E. , 2024/550 K." (2026-12-22: onbellekteki 27/27 belge).
_BASLIK = re.compile(r"[\s*#]*(?:\(Kapatılan\)\s*)?([^\n:/*]{3,90}?)\s+((?:19|20)\d{2}/\d{1,6}(?:-\d{1,6})?)\s*E\.\s*,"
                     r"\s*((?:19|20)\d{2}/\d{1,6}(?:-\d{1,6})?)\s*K\.")
_YARGITAY_ADI = re.compile(r"(?:\d{1,2}\. (?:Hukuk|Ceza) Dairesi|(?:Hukuk|Ceza) Genel Kurulu)")
_DANISTAY_ADI = re.compile(r"(?:Danıştay .+|\d{1,2}\. Daire)")


def baslik_kunyesi(markdown: str) -> dict | None:
    """Kararin kendi basligindaki kunye (daire, esas, karar); baslik belge basinda bu bicimde degilse None.
    Baslikta karar tarihi yoktur: karar_tarihi None kalir. Mahkeme turu yalniz adin tamami taninirsa yazilir."""
    m = _BASLIK.match(markdown or "")
    if not m:
        return None
    ad = " ".join(m.group(1).split())
    tur = "YARGITAYKARARI" if _YARGITAY_ADI.fullmatch(ad) else "DANISTAYKARAR" if _DANISTAY_ADI.fullmatch(ad) else ""
    return {"birim_adi": ad, "birim_kodu": canonical_birim(ad), "esas_no": m.group(2), "karar_no": m.group(3),
            "karar_tarihi": None, "karar_tarihi_str": "", "item_type": tur}



# Karar tarihinin metindeki yeri. Olcum 2026-12-22, veri setinden mahkeme turu basina 5.000 kararlik iki rastgele orneklem:
# Yargitay %97-98, Danistay %99, istinaf/ilk derece %98-99 okunur. Metinde gecen herhangi bir tarih karar tarihi sayilmaz.
_GUN = r"(?<!\d)(\d{1,2})\s?[./]\s?(\d{1,2})\s?[./]\s?((?:19|20)\d{2})(?!\d)"
_GUN_DUZ = r"(?<!\d)\d{1,2}\s?[./]\s?\d{1,2}\s?[./]\s?(?:19|20)\d{2}(?!\d)"
_TARIH_ETIKETI = re.compile(r"(?:^|\n)[ \t*]*KARAR\s+TAR[İI]H[İI]\s*:?\s*" + _GUN)
_HUKUM_CUMLESI = re.compile(_GUN + r"\s*(?:tarih|gün|ünü)(?:(?!" + _GUN_DUZ + r"|karar\s+verilmiş)[\s\S]){0,260}?karar\s+verildi(?![a-zçğıöşü])")
_HUKUMDEN_SONRA = re.compile(r"(?:karar\s+verildi|anlatıldı)\s*[.,;:]?\s*" + _GUN + r"(?!\s*(?:tarih|gün|ünü|['’]))")
_OYLAMA = re.compile(r"oy\s*birli|oy\s*[çÇ]oklu", re.I)
_KARSI_OY = re.compile(r"KARŞI\s*OY|MUHALEFET\s+ŞERH|K\s?A\s?R\s?Ş\s?I\s+O\s?Y|AYRIK\s+OY|KARŞI\s+DÜŞÜNCE")


def metin_karar_tarihleri(markdown: str) -> list[str]:
    """Kararin kendi metnindeki karar tarihi (YYYY-MM-DD): bastaki KARAR TARIHI satiri ve hukum cumlesi. Ikisi farkliysa
    ikisi de doner; okunamazsa bos liste. Karsi oydan sonraki kisma bakilmaz."""
    metin = markdown or ""
    bulunan: list[re.Match] = []
    if m := _TARIH_ETIKETI.search(metin[:4000]):
        bulunan.append(m)
    ayrik = _KARSI_OY.search(metin)
    govde = metin[:ayrik.start()] if ayrik else metin
    hukum = [(m.start(), bool(_OYLAMA.search(m[0])), m) for m in _HUKUM_CUMLESI.finditer(govde)]
    hukum += [(m.start(), True, m) for m in _HUKUMDEN_SONRA.finditer(govde)]
    if hukum:  # oylama sozu olan cumle once: olay anlatimindaki "... tarihinde karar verildi" hukum degildir
        bulunan.append(max([h for h in hukum if h[1]] or hukum, key=lambda h: h[0])[2])
    out: list[str] = []
    for m in bulunan:
        d = parse_date(f"{m[1]}.{m[2]}.{m[3]}")
        if d and d.isoformat() not in out:
            out.append(d.isoformat())
    return out


# Karari veren mahkemenin adi bundan once gecer; sonrasinda denetlenen alt mahkeme ve taraflar gelir.
_MAHKEME_ADI_SONU = re.compile(r"incelenen|mahkemesi ?:|davac|davalı|hakim\b|başkan\b")


def mahkeme_sade(s: str) -> str:
    """Mahkeme adi karsilastirma bicimi: buyuk/kucuk harf, bosluk ve '21.Hukuk' / '21. Hukuk' farki yok sayilir."""
    s = re.sub(r"(\d)\s*\.\s*", r"\1. ", birim_norm(re.sub(r"[*#]", " ", s)))
    return s.replace("bölge adliye mahkemesi bam ", "bölge adliye mahkemesi ")


def metin_mahkemesi_ayni(markdown: str, ad: str | None) -> bool:
    """Kayittaki tam mahkeme adi kararin basinda yaziyor mu? False 'baska mahkeme' demek degildir, okunamadi demektir
    (sehir adi maskeli olabilir)."""
    aranan = mahkeme_sade(ad or "").strip()
    if not aranan:
        return False
    bas = mahkeme_sade((markdown or "")[:500])
    son = _MAHKEME_ADI_SONU.search(bas)
    return bool(re.search(r"(?<!\w)" + re.escape(aranan) + r"(?!\w)", bas[:son.start()] if son else bas))


# 15.2: karar metninden cikarilmis, COZULMEMIS atif listesi. Iki bicim: numaradan sonra isaret (2007/5-859 E., 2007/987 K.)
# ve isaretten sonra numara (E.: 2015/1, K.: 2016/2 | Esas No: ... Karar No: ...). Tek numara atif sayilmaz.
_NO = r"((?:19|20)\d{2}\s*/\s*\d{1,6}(?:\s*-\s*\d{1,6})?)"
_ATIF_SONRA = re.compile(_NO + r"\s*(?:E\.|Esas\b|E\b)\s*[,;]?\s*(?:ve\s+)?" + _NO + r"\s*(?:K\.|Karar\b|K\b)")
_ATIF_ONCE = re.compile(r"(?:\bE\.?|\bEsas(?:\s*No)?)\s*:?\s*" + _NO + r"\s*[,;]?\s*(?:ve\s+)?(?:\bK\.?|\bKarar(?:\s*No)?)\s*:?\s*"
                        + _NO)
_TARIH_ONCE = re.compile(r"(\d{1,2})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{4})")


def anilan_kararlari_cikar(markdown: str, esas: str | None, karar: str | None, *, geri: int = 120, en_cok: int = 30,
                           bas_bolge: int = 200) -> list[dict]:
    """Metinde anilan kararlarin esas/karar numaralari (ve yakin onceki tarih). Cozulmez, teyit degildir.

    Belgenin kendi numarasi atilir. Kendi numarasi bilinmiyorsa ilk eslesme ilk `bas_bolge` karakterdeyse baslik sayilir
    (veri seti ornegi 2026-12-19: baslik '3. Ceza Dairesi 2009/2473 E. , 2012/425 K.' metnin 16. karakterinde)."""
    bulunan = sorted([m for rx in (_ATIF_SONRA, _ATIF_ONCE) for m in rx.finditer(markdown)], key=lambda m: m.start())
    out: list[dict] = []
    gorulen: set[tuple[str, str]] = set()
    son_bitis = -1
    baslikta = kurul_esas_no(markdown)
    kendi_esas = [esas] + ([baslikta] if esas_uyumu(esas, baslikta, "HGK") else [])
    for sira, m in enumerate(bulunan):
        if m.start() < son_bitis:
            continue  # ortusen eslesme
        son_bitis = m.end()
        e_no, k_no = (_WS.sub("", g) for g in m.groups())
        if esas and karar and no_equal(k_no, karar) and any(no_equal(e_no, x) for x in kendi_esas):
            continue
        if not (esas and karar) and sira == 0 and m.start() < bas_bolge:
            continue
        if (e_no, k_no) in gorulen:
            continue
        gorulen.add((e_no, k_no))
        once = markdown[max(0, m.start() - geri): m.start()]
        tarih = None
        for t in reversed(list(_TARIH_ONCE.finditer(once))):
            d = parse_date(f"{t[1]}.{t[2]}.{t[3]}")
            if d:
                tarih = fmt_tr(d)
                break
        out.append({"esas_no": e_no, "karar_no": k_no, "tarih": tarih, "konum": m.start(),
                    "baglam": _WS.sub(" ", markdown[max(0, m.start() - geri): m.end()]).strip()})
        if len(out) >= en_cok:
            break
    return out
