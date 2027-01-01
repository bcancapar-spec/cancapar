"""Olay aramasinin canli kolu (kullanici istegi 2026-12-22; TASARIM 15.2): arsivde olmayan kararlar resmi siteden.

- Siteye yalniz hukuki terimler gider (`sorgu`); anlatim gitmez. Kisisel veri kalibi varsa hic istek atilmaz.
- Tek arama: site ilgiye gore siralar (siralama alani gonderilmezse), 100 satir; tarih, arsivin eksik basladigi aydan bugune.
  Belge numarasi arsivde olan satir elenir, kalanin ilk METIN kararinin resmi metni cekilir. Okunan metin onbellekte kalir ve
  haktan sayilmaz: ayni arama tekrarlaninca siradaki kararlara gecilir.
- Site kelimeyle siralar, metin gelmeden anlam bilinemez; bu yuzden en yakin yeni karar okunanlar arasinda olmayabilir. Arama
  yazimini degistirmek (tirnak, zorunlu kelime, arsiv kararlarindan sozcuk, ikinci arama) yeni olaylarda ise yaramadi
  (olcum 2026-12-22, docs/bedesten-ilgi-1.json).
- Anlamca siralamayi cagiran yapar (ayni yerel modeller) ve her kararin arsiv listesine gore yerini yazar. Site keserse o ana
  kadar gelen kullanilir.
- Cevap en cok BEKLE_SN bekler (kullanici istegi 2026-12-23: hiz). Kalan metinler cevaptan sonra ayni aralikla okunur ve
  onbellege girer; ayni arama tekrarlaninca hazirdir. Baska bir arac calisirken siteye onlar icin gidilmez.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Awaitable, Callable, Optional, Sequence

from .errors import Bulunamadi, HardStop, QueryRejected, UpstreamError
from .normalize import canonical_phrase, court_types_for_birim
from .olay import ModelYok, OlayArayici, ayir, gosterim, katla
from .privacy import check_query
from .ratelimit import RateLimited
from .sources.bedesten import filter_by_date

METIN = 8         # bir aramada agdan cekilen karar metni (6 sn/karar)
BEKLE_SN = 30.0   # arsiv kolu hazirken cevap, aramanin basindan en cok bu kadar sonra doner
ARKA_SN = 180.0   # cevaptan sonra arka planda okumaya taninan sure
YOKLAMA_SN = 0.5  # sirasini bekleyen arka planin yoklama araligi
KELIME = 30     # aramadaki en cok kelime
_TUR_ALT_KUME = {"YARGITAYKARARI": "yargitay", "KYB": "yargitay", "DANISTAYKARAR": "danistay",
                 "ISTINAFHUKUK": "emsal", "YERELHUKUK": "emsal"}


@dataclass
class Plan:
    ifade: str
    turler: list[str]
    birim: Optional[str]
    bas: date
    son: date


@dataclass
class Toplanan:
    """Canli kolun durumu; metinler geldikce dolar (sure dolunca eldeki okunur)."""
    durum: str = "alinamadi"  # tamam | kismi | alinamadi | atlandi | kapali (cevapta ayrica: suruyor)
    sebep: str = ""
    plan: Optional[Plan] = None
    arsivde_olmayan: int = 0
    kalan: int = 0  # arsivde olmayip henuz okunmayan
    kararlar: list[tuple[Any, str]] = field(default_factory=list)  # (Decision, metin)
    hak: int = field(default_factory=lambda: METIN)  # agdan daha kac metin cekilebilir
    ara_ver: bool = False      # ayni aramanin baska bir istegi one gecti
    devredildi: bool = False   # cevap verildi, kalan arka planda okunuyor
    dur: bool = False          # siradaki metne gecilmez


def ifade(terimler: str) -> str:
    """Terimlerin kelimeleri, sirali ve tekrarsiz; noktalama yok (kaynak yalniz harf ve rakam kabul eder). Kelimeler OR'dur."""
    out: dict[str, str] = {}
    for w in re.findall(r"[^\W_]+", canonical_phrase(terimler)):
        if len(w) > 1 and w not in ("AND", "OR", "NOT"):
            out.setdefault(katla(w), w)
    return " ".join(list(out.values())[:KELIME])


def planla(terimler: str, birim: Optional[str], aym: bool, yil: int, en_eski_yil: int, eksik: dict[str, str],
           bugun: date) -> tuple[Optional[Plan], str]:
    """(plan, sebep). Plan None ise canli kol atlanir ve sebep soylenir."""
    if aym:
        return None, "AYM kararlari bu resmi kaynakta yok"
    try:
        check_query(terimler)
    except QueryRejected as e:
        return None, f"terimlerde kisisel veri kalibi var ({', '.join(e.turler)}); resmi siteye gonderilmedi"
    kelimeler = ifade(terimler)
    if not kelimeler:
        return None, "aranacak terim yok"
    turler = court_types_for_birim(birim) if birim else list(_TUR_ALT_KUME)
    baslar = [date.fromisoformat(eksik[a]) for a in {_TUR_ALT_KUME[t] for t in turler if t in _TUR_ALT_KUME} if a in eksik]
    bas, son = (min(baslar) if baslar else date(bugun.year - 1, 1, 1)), bugun
    if yil:
        bas, son = max(bas, date(yil, 1, 1)), min(son, date(yil, 12, 31))
    elif en_eski_yil:
        bas = max(bas, date(en_eski_yil, 1, 1))
    if bas > son:
        return None, "istenen donem arsivde tam"
    return Plan(kelimeler, turler, birim, bas, son), ""


def _sebep(e: Exception) -> str:
    """Kisa sebep; istisna metni yazilmaz (girdi tasiyabilir)."""
    if isinstance(e, RateLimited):
        return f"hiz siniri; yaklasik {e.retry_after:.0f} sn sonra yeniden denenebilir"
    if isinstance(e, HardStop):
        return "resmi site istegi reddetti; istek tekrarlanmadi"
    return "resmi siteden cevap alinamadi"


async def topla(t: Toplanan, ara: Callable[[Plan], Awaitable[list]], metin: Callable[[str], Awaitable[tuple[str, bool]]],
                arsivde: Callable[[list[str]], Awaitable[set[str]]], sira: Optional[Callable[[], Awaitable[bool]]] = None) -> None:
    """Listeyi alir, arsivde olanlari eler, metinleri `t.kararlar`a ekler. metin: (metin, onbellekten_mi). sira: her metinden
    once beklenir, False donerse birakilir. Kaynak hatasi firlatmaz; `t.durum` soyler."""
    p = t.plan
    try:
        kararlar, _ = filter_by_date(await ara(p), p.bas, p.son)
        kararlar = [d for d in kararlar if d.item_type in p.turler and (not p.birim or d.birim_kodu == p.birim)]
        eski = await arsivde([d.doc_id for d in kararlar])
        yeni = [d for d in kararlar if d.doc_id not in eski]
        t.arsivde_olmayan = t.kalan = len(yeni)
        for d in yeni:
            if t.hak <= 0:
                break
            if sira is not None and not await sira():
                return
            onbellek = False
            try:
                m, onbellek = await metin(d.doc_id)
                t.kararlar.append((d, m))
                t.durum = "kismi"
            except Bulunamadi:  # listede var, metni yok: siradaki karara gecilir
                pass
            t.kalan -= 1
            t.hak -= not onbellek
        t.durum = "tamam"
    except (RateLimited, UpstreamError) as e:
        t.sebep = _sebep(e)


def arsive_gore_sira(puan: Optional[tuple[str, float]], arsiv: Sequence[tuple[str, float]]) -> Optional[int]:
    """Karar arsiv listesinde olsaydi yakinlikta kacinci olurdu; listedekilerin hepsinden uzaksa None. Yalniz ayni modelin
    puanlari karsilastirilir."""
    ayni = [p for asama, p in arsiv if puan and asama == puan[0]]
    onde = sum(p > puan[1] for p in ayni) if puan else 0
    return onde + 1 if onde < len(ayni) else None


def sirala(arayici: OlayArayici, olay: str, kararlar: list[tuple[Any, str]],
           arsiv: Sequence[tuple[str, float]] = ()) -> tuple[list[tuple[Any, dict]], str]:
    """([(Decision, satir parcalari)], 'anlam' | 'kelime'). En yeni once; arsiv listesindekilerin hepsinden uzak olanlar sona.
    ilgi_sirasi yakinliktir; model yoksa sitenin ilgi sirasidir.
    arsiv: arsiv listesindeki kararlarin puanlari."""
    # Onek: arsivde kimlik satir numarasidir; ayni sayi vektor belleginde karismasin.
    karar = {f"resmi:{d.doc_id}": (d, m) for d, m in kararlar}
    siralama = "anlam"
    try:
        sirali = sorted(arayici.sirala(olay, [(k, m) for k, (_, m) in karar.items()]), key=lambda x: x["puan"][1], reverse=True)
    except ModelYok:
        siralama = "kelime"
        sirali = [ayir(m) | {"kimlik": k, "benzer": []} for k, (_, m) in karar.items()]
    out = []
    for i, x in enumerate(sirali, 1):
        s = {"ilgi_sirasi": i} | gosterim(x)
        if siralama == "anlam" and arsiv:
            s = {"arsive_gore_sira": arsive_gore_sira(x["puan"], arsiv)} | s
        if x["benzer"]:
            s["benzer_karar_sayisi"] = len(x["benzer"])
            s["benzer_kararlar"] = [f"{karar[b][0].esas_no} E., {karar[b][0].karar_no} K." for b in x["benzer"]]
        out.append((karar[x["kimlik"]][0], s))
    out.sort(key=lambda c: c[0].karar_tarihi or "", reverse=True)
    out.sort(key=lambda c: c[1].get("arsive_gore_sira", 0) is None)
    return out, siralama
