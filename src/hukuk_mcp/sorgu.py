"""Ortak sorgu cozumleyici (TASARIM 15.1): parantez, AND/OR/NOT, +zorunlu, -haric, tirnakli ifade, Turkce katlama.

Yerel metin uzerinde degerlendirilir (ictihat_icinde_ara). Bedesten'in Solr sozdizimiyle ayni yuzey: ajan ayni ifadeyi
ictihat_ara'da ve karar icinde kullanabilir. Bitisik terimler VE ile baglanir (yanlis-pozitife karsi temkinli secim).
Operatorler yalniz BUYUK harfle taninir; terimler fold_with_map(..., "full") ile katlanir (diyakritik korunur).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import fold_with_map

_TIRNAK = "\"\u201c\u201d"
_SIMGE = re.compile(r'\s*(\(|\)|["\u201c\u201d][^"\u201c\u201d]*["\u201c\u201d]?|[^\s()"\u201c\u201d]+)')
_MANTIKSAL = re.compile(r'["\u201c\u201d()]|(?<!\S)(?:AND|OR|NOT)(?!\S)|(?<!\S)[+-]\w')


class SorguHatasi(ValueError):
    """Sozdizimi hatasi; mesaj sorgu metnini icermez (CLAUDE.md kural 3)."""


@dataclass(frozen=True)
class Terim:
    metin: str  # katlanmis

    def degerlendir(self, katli_metin: str) -> bool:
        return self.metin in katli_metin

    def olumlu(self) -> list[str]:
        return [self.metin]


@dataclass(frozen=True)
class Degil:
    ic: object

    def degerlendir(self, katli_metin: str) -> bool:
        return not self.ic.degerlendir(katli_metin)

    def olumlu(self) -> list[str]:
        return []


@dataclass(frozen=True)
class Ve:
    parcalar: tuple

    def degerlendir(self, katli_metin: str) -> bool:
        return all(p.degerlendir(katli_metin) for p in self.parcalar)

    def olumlu(self) -> list[str]:
        return [t for p in self.parcalar for t in p.olumlu()]


@dataclass(frozen=True)
class Veya(Ve):
    def degerlendir(self, katli_metin: str) -> bool:
        return any(p.degerlendir(katli_metin) for p in self.parcalar)


@dataclass(frozen=True)
class Sorgu:
    kok: object

    def degerlendir(self, katli_metin: str) -> bool:
        return self.kok.degerlendir(katli_metin)

    def olumlu_terimler(self) -> list[str]:
        gorulen: list[str] = []
        for t in self.kok.olumlu():
            if t not in gorulen:
                gorulen.append(t)
        return gorulen


def mantiksal_mi(ifade: str) -> bool:
    """Tirnak, parantez, AND/OR/NOT ya da +/- onekli terim varsa mantiksal kip; yoksa duz (bitisik) ifade."""
    return bool(_MANTIKSAL.search(ifade))


def _simgeler(ifade: str) -> list[str]:
    out, i = [], 0
    while i < len(ifade):
        m = _SIMGE.match(ifade, i)
        if not m or not m.group(1):
            break
        out.append(m.group(1))
        i = m.end()
    if ifade[i:].strip():
        raise SorguHatasi("sorgu cozumlenemedi.")
    return out


def coz(ifade: str) -> Sorgu:
    simge = _simgeler(ifade)
    if not simge:
        raise SorguHatasi("sorgu bos.")
    konum = 0

    def bak():
        return simge[konum] if konum < len(simge) else None

    def al():
        nonlocal konum
        konum += 1
        return simge[konum - 1]

    def veya():
        parcalar = [ve()]
        while bak() == "OR":
            al()
            parcalar.append(ve())
        return parcalar[0] if len(parcalar) == 1 else Veya(tuple(parcalar))

    def ve():
        parcalar = [degil()]
        while bak() is not None and bak() not in (")", "OR"):
            if bak() == "AND":
                al()
            parcalar.append(degil())
        return parcalar[0] if len(parcalar) == 1 else Ve(tuple(parcalar))

    def degil():
        s = bak()
        if s == "NOT":
            al()
            return Degil(degil())
        if s is not None and len(s) > 1 and s[0] == "-" and s[1] not in _TIRNAK + "()":
            al()
            return Degil(_terim(s[1:]))
        if s == "-":  # -"tam ifade" ya da -(grup)
            al()
            return Degil(oge())
        if s == "+":
            al()
        return oge()

    def oge():
        s = bak()
        if s is None or s in (")", "AND", "OR"):
            raise SorguHatasi("beklenen terim yok (operator yeri ya da bos parantez).")
        al()
        if s == "(":
            ic = veya()
            if bak() != ")":
                raise SorguHatasi("kapanmayan parantez.")
            al()
            return ic
        if s[0] in _TIRNAK:
            if len(s) < 2 or s[-1] not in _TIRNAK:
                raise SorguHatasi("kapanmayan tirnak.")
            return _terim(s[1:-1])
        return _terim(s[1:] if s[0] == "+" and len(s) > 1 else s)

    kok = veya()
    if konum != len(simge):
        raise SorguHatasi("fazla kapanan parantez ya da operator.")
    return Sorgu(kok)


def _terim(ham: str) -> Terim:
    katli = fold_with_map(ham, "full")[0].strip()
    if not katli:
        raise SorguHatasi("bos terim.")
    return Terim(katli)
