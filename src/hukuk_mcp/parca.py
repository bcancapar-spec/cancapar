"""Karar metnini bolum rollerine ayirma ve parcalama (TASARIM 11.2 madde 4, 15.2).

Amac: bir eslesmenin ya da alintinin kararin HANGI bolumunde oldugunu soylemek. Yargitay'in kendi gerekcesi ile
taraf iddiasi (DAVA, CEVAP, TEMYIZ sebepleri) ve alt mahkeme gorusu (ILK DERECE, ISTINAF) ayni metinde durur.

Ilke (yalnis-pozitif pahali): "gerekce" ve "sonuc" yalniz ACIK BASLIKTAN gelir. Yeni bicimde (Roma rakamli
ust basliklar) "Gerekce" alt basligi yalniz TEMYIZ altinda Yargitay'indir; ISTINAF altindaki "Gerekce ve Sonuc"
bolge adliye mahkemesinindir ve "istinaf" kalir. Basliksiz eski bicimde govde "govde" (rol belirsiz) olur;
yalniz metnin ikinci yarisindaki son "SONUC :" satiri "sonuc" baslatir. Ceza basligindaki "HUKUM :" alt
mahkemenin hukmudur, kunyede kalir.

Ofsetler ozgun metne aittir (alinti ve eslesme konumlariyla dogrudan karsilastirilir). Metin degistirilmez.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from .normalize import ascii_katla

PARCA_SURUMU = 1  # kural ya da parcalama degisirse artar; gomme dizini bu surumle gecersizlenir (15.2)

ROLLER = ("kunye", "surec", "dava", "cevap", "ilk_derece", "istinaf", "temyiz", "gerekce", "sonuc", "karsi_oy", "govde",
          "diger")
MAHKEME_ROLLERI = frozenset({"gerekce", "sonuc"})  # Yargitay'in kendi sozu (acik basliktan)
TARAF_ALT_ROLLER = frozenset({"dava", "cevap", "ilk_derece", "istinaf", "temyiz", "surec"})  # taraf ya da alt mahkeme


@dataclass(frozen=True)
class Bolum:
    rol: str
    bas: int
    son: int
    baslik: str


@dataclass(frozen=True)
class Parca:
    rol: str
    bas: int
    son: int
    baslik: str
    sira: int
    toplam: int


_ISARET = re.compile(r"^[\s#>*_]+|[\s*_:]+$")
_ROMA = re.compile(r"^([IVX]{1,5})\s*[.\-)]\s*(\S.*)$")
_ALT = re.compile(r"^(?:[A-H]\s*[.\-)]|\d{1,2}(?:\.\d{1,2})*\s*[.\-)]?)\s*(\S.*)$")
_KUNYE_SATIRI = re.compile(r"\d{2,4}/\d+\s*E\.\s*,")
_ETIKET = re.compile(r'^\W*(?:"?İçtihat Metni"?)?\s*[A-ZÇĞİÖŞÜ\u00c2\u00ce\u00db][A-ZÇĞİÖŞÜ\u00c2\u00ce\u00db .]{1,40}\s*:')
_ICTIHAT = re.compile(r'^\W*"?İçtihat Metni"?\W*$')
_SONUC_SATIRI = re.compile(r"^\W*(?:SONUÇ|S\s+O\s+N\s+U\s+Ç)\s*:")
_KARSI_OY = re.compile(
    r"^\W*(?:\(?X{1,3}\)?\s*[-.]?\s*)?(?:K\s*A\s*R\s*Ş\s*I\s*O\s*Y(?:\s*\(X{1,3}\))?(?:\s*:|[\s\-\u2013]*$|\s+(?:YAZISI|GEREKÇES|GÖRÜŞ))"
    r"|(?:(?:GEREKÇEDE|GEREKÇEYE|DEĞİŞİK\s+GEREKÇE)\s+KARŞI\s*OY|KARŞI\s+(?:DÜŞÜNCE|GÖRÜŞ)|AYRIK\s+OY)"
    r"(?:\s+(?:YAZISI|GEREKÇESİ))?(?:\s*\(X{1,3}\))?(?:\s*:|[\s\-\u2013]*$)"
    r"|MUHALEFET\s+ŞERH|AZLIK\s+OYU|AYRIŞIK\s+OY)",
    re.IGNORECASE)

# Ust baslik -> rol; sira onemli (ilk eslesen kazanir): "ILK DERECE MAHKEMESI KARARI" "karar"dan once gelir.
_UST_KURALLAR: tuple[tuple[tuple[str, ...], str], ...] = (
    (("karsi oy", "karsioy", "muhalefet", "azlik oyu", "ayrisik oy", "ayrik oy", "karsi dusunce"), "karsi_oy"),
    (("ilk derece", "mahkeme karari"), "ilk_derece"),
    (("istinaf", "bolge adliye"), "istinaf"),
    (("temyiz", "itiraz sebep", "itiraz neden"), "temyiz"),
    (("gerekce", "degerlendir", "uyusmazlik", "uyusmazligin kapsam"), "gerekce"),
    (("surec", "olgular", "olay", "bozma", "uyusmazligin giderilmesi", "anlast", "delil"), "surec"),
    (("karar", "sonuc", "hukum"), "sonuc"),
    (("cevap", "savunma"), "cevap"),
    (("dava", "istem", "basvuru", "iddia"), "dava"),
)
_GEREKCE_ALT = ("gerekce", "degerlendirme", "uyusmazlik ve hukuki nitelendirme", "ilgili hukuk")


def _sade(satir: str) -> str:
    return _ISARET.sub("", satir)


def _ust_baslik(satir: str) -> str | None:
    s = _sade(satir)
    if len(s) > 80:
        return None
    m = _ROMA.match(s)
    if not m:
        return None
    harf = [c for c in m.group(2) if c.isalpha()]
    if len(harf) < 3 or sum(c.isupper() for c in harf) / len(harf) < 0.8:
        return None
    return s


def _ust_rol(baslik: str) -> str:
    t = ascii_katla(_ROMA.match(baslik).group(2))
    for anahtarlar, rol in _UST_KURALLAR:
        if any(a in t for a in anahtarlar):
            return rol
    return "diger"


def _alt_baslik(satir: str) -> str | None:
    s = _sade(satir)
    if len(s) > 80 or len(s.split()) > 8 or s.endswith((",", ";")):
        return None
    m = _ALT.match(s)
    if not m or not m.group(1)[:1].isupper():
        return None
    return s


def _satirlar(metin: str) -> list[tuple[int, int, str]]:
    out, i = [], 0
    for parca in metin.splitlines(keepends=True):
        out.append((i, i + len(parca), parca.rstrip("\r\n")))
        i += len(parca)
    return out


def _kunye_sonu(satirlar: list[tuple[int, int, str]], son: int) -> int:
    """Bastaki kunye satirlari (bos, 'E. ,' kunyesi, 'Ictihat Metni', BUYUK HARF etiket satirlari) nerede biter."""
    bitis = 0
    for bas, sonu, s in satirlar:
        if bas >= son:
            break
        if not s.strip() or _KUNYE_SATIRI.search(s) or _ICTIHAT.match(s) or _ETIKET.match(s):
            bitis = sonu
            continue
        break
    return min(bitis, son)


def _ekle(out: list[Bolum], rol: str, bas: int, son: int, baslik: str) -> None:
    if son > bas:
        out.append(Bolum(rol, bas, son, baslik))


def _alt_bul(satirlar: list[tuple[int, int, str]], bas: int, son: int, onekler: tuple[str, ...]) -> tuple[int, str] | None:
    for sb, _, s in satirlar:
        if bas < sb < son and (a := _alt_baslik(s)):
            if any(ascii_katla(_ALT.match(a).group(1)).startswith(o) for o in onekler):
                return sb, a
    return None


def _temyiz(out: list[Bolum], satirlar: list[tuple[int, int, str]], bas: int, son: int, baslik: str) -> None:
    """TEMYIZ bolumu: "Gerekce" alt basligindan ust basliga kadar Yargitay'in gerekcesidir."""
    g = _alt_bul(satirlar, bas, son, _GEREKCE_ALT)
    if g is None:
        _ekle(out, "temyiz", bas, son, baslik)
    else:
        _ekle(out, "temyiz", bas, g[0], baslik)
        _ekle(out, "gerekce", g[0], son, f"{baslik} > {g[1]}")


def bolumle(metin: str) -> list[Bolum]:
    """Metni bosluksuz ortuyen, sirali bolumlere ayirir. Bos metin: []."""
    if not metin:
        return []
    satirlar = _satirlar(metin)
    ust = [(bas, b) for bas, _, s in satirlar if (b := _ust_baslik(s))]
    # Karsi oy (azlik gorusu) ana metnin sonudur; ondan sonrasi hicbir zaman sonuc ya da gerekce sayilmaz.
    ilk_ks = _kunye_sonu(satirlar, len(metin))
    ko = next((bas for bas, _, s in satirlar if bas >= ilk_ks and _KARSI_OY.match(_sade(s))), len(metin))
    ko = min([ko] + [b for b, bl in ust if _ust_rol(bl) == "karsi_oy"])
    ust = [(b, bl) for b, bl in ust if b < ko]
    out: list[Bolum] = []
    if len(ust) < 2:  # tek ya da hic Roma basligi: yapi sayilmaz (basliksiz bicim)
        ks = _kunye_sonu(satirlar, ko)
        sonuc_bas = None
        for bas, _, s in satirlar:
            if ks <= bas < ko and _SONUC_SATIRI.match(s) and bas >= ko / 2:
                sonuc_bas = bas
        _ekle(out, "kunye", 0, ks, "")
        _ekle(out, "govde", ks, sonuc_bas if sonuc_bas is not None else ko, "")
        if sonuc_bas is not None:
            _ekle(out, "sonuc", sonuc_bas, ko, _sade(metin[sonuc_bas:].split("\n", 1)[0])[:40])
        _ekle(out, "karsi_oy", ko, len(metin), _sade(metin[ko:].split("\n", 1)[0])[:40])
        return out or [Bolum("govde", 0, len(metin), "")]

    ilk = ust[0][0]
    ks = _kunye_sonu(satirlar, ilk)
    _ekle(out, "kunye", 0, ks, "")
    _ekle(out, "surec", ks, ilk, "")
    sinirlar = [b for b, _ in ust] + [ko]
    for k, (bas, baslik) in enumerate(ust):
        son = sinirlar[k + 1]
        rol = _ust_rol(baslik)
        if rol == "temyiz":
            _temyiz(out, satirlar, bas, son, baslik)
            continue
        if rol in ("surec", "diger"):  # TEMYIZ basligi metinde yoksa: "Temyiz Yoluna Basvuranlar" alt basligi baslatir
            ortuk = _alt_bul(satirlar, bas, son, ("temyiz yoluna basvuran",))
            if ortuk:
                _ekle(out, rol, bas, ortuk[0], baslik)
                _temyiz(out, satirlar, ortuk[0], son, ortuk[1])
                continue
        _ekle(out, rol, bas, son, baslik)
    _ekle(out, "karsi_oy", ko, len(metin), _sade(metin[ko:].split("\n", 1)[0])[:40])
    return out


def rol_bul(bolumler: list, konum: int) -> str | None:
    """Konumu iceren bolumun (ya da parcanin) rolu; disarida None."""
    if not bolumler or konum < 0 or konum >= bolumler[-1].son:
        return None
    i = bisect.bisect_right([b.bas for b in bolumler], konum) - 1
    return bolumler[i].rol if i >= 0 and bolumler[i].bas <= konum < bolumler[i].son else None


def _kirp(metin: str, bas: int, son: int) -> tuple[int, int]:
    while bas < son and metin[bas].isspace():
        bas += 1
    while son > bas and metin[son - 1].isspace():
        son -= 1
    return bas, son


def parcala(metin: str, en_cok: int = 1500) -> list[Parca]:
    """Her bolumu en cok `en_cok` karakterlik parcalara boler (once satir sinirinda, gerekirse boslukta, en son
    zorla). Parca bolum sinirini asmaz; yalniz bosluktan olusan parca atlanir. sira/toplam tum belge icindir."""
    if en_cok < 1:
        raise ValueError("en_cok pozitif olmali")
    ham: list[tuple[str, int, int, str]] = []
    for b in bolumle(metin):
        i = b.bas
        while i < b.son:
            j = min(i + en_cok, b.son)
            if j < b.son:
                nl = metin.rfind("\n", i, j)
                if nl > i:
                    j = nl + 1
                else:
                    sp = max(metin.rfind(" ", i, j), metin.rfind("\t", i, j))
                    if sp > i:
                        j = sp + 1
            s, e = _kirp(metin, i, j)
            if e > s:
                ham.append((b.rol, s, e, b.baslik))
            i = j
    n = len(ham)
    return [Parca(r, s, e, bl, k + 1, n) for k, (r, s, e, bl) in enumerate(ham)]
