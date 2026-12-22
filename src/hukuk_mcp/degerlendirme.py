"""Altin set ile yalniz GETIRME olcumu (TASARIM 15.2, 11.2 altin olcut).

Kapsam: getiricinin beklenen karar kimliklerini ilk k icinde dondurup dondurmedigi. Cevap kalitesi ve LLM hakem
kapsam disidir; olcut kural tabanlidir.

Ne sayilir (altin setin `ne_sayilir` alaninda da yazilidir): olcum karar duzeyindedir. Getiricinin listesi karar
kimligine gore tekillestirilir, ilk gorulme sirasi korunur; ayni kararin ikinci ve sonraki parcalari sirayi
ilerletmez ve ilk k icinde yer kaplamaz. Sira, recall@k ve RR bu tekil listenin ilk k elemani uzerinden hesaplanir.

Karsilastirma kurali: set hash'i, koleksiyon ya da k farkliysa iki kosu "karsilastirilamaz"; getirici farkli
olabilir (getiricileri karsilastirmak amactir).

Bu modul ag istemcisi kurmaz ve import etmez; yalniz yerel depoyu okur.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, Protocol, runtime_checkable

KATEGORILER = ("kunye_kesin", "kavram", "kira_altin_olcut", "dava_tipi", "cevapsiz", "eski_karar")
KIRA_KATEGORI = "kira_altin_olcut"
CEVAPSIZ = "cevapsiz"
KIRA_ILK = 10   # kira olcutu ilk 10 karar uzerinden (TASARIM 11.2)
KIRA_ESIK = 4   # bes beklenen kimligin en az 4'u

_SORU_ALANLARI = {"ad", "sorgu", "kategori", "beklenen", "filtre", "not"}
_AD_DESENI = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class AltinSetHatasi(ValueError):
    """Altin set dosyasi okunamadi ya da semaya uymuyor. Mesaj sorgu metnini yankilamaz."""


@dataclass(frozen=True)
class Soru:
    ad: str
    sorgu: str
    kategori: str
    beklenen: tuple[str, ...]
    filtre: Optional[dict] = None
    notu: str = ""


@dataclass(frozen=True)
class AltinSet:
    set_sha256: str
    ne_sayilir: str
    sorular: tuple[Soru, ...]
    surum: Any = None
    aciklama: str = ""
    yol: str = ""


@runtime_checkable
class Getirici(Protocol):
    """Getirici sozlesmesi.

    `getir` en az k FARKLI karar dondurmeye calisir; liste ayni kararin birden cok parcasini (tekrar eden kimlik)
    icerebilir, tekillestirmeyi olcum yapar. `koleksiyon` getiricinin aradigi belge kumesinin kararli kimligidir.
    """

    ad: str
    surum: str
    koleksiyon: str

    def getir(self, sorgu: str, k: int, filtre: Optional[dict]) -> list[str]: ...


# ------------------------------------------------------------------ set yukleme
def load_set(path: Path | str) -> AltinSet:
    """Altin seti yukler; `set_sha256` dosyanin birebir baytlari uzerinden hesaplanir. Sema ihlalinde AltinSetHatasi."""
    p = Path(path)
    ham = p.read_bytes()
    sha = hashlib.sha256(ham).hexdigest()
    try:
        veri = json.loads(ham.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise AltinSetHatasi(f"altin set JSON olarak okunamadi ({type(e).__name__})") from None
    if not isinstance(veri, dict):
        raise AltinSetHatasi("altin set ust duzeyi nesne olmali")
    ne = veri.get("ne_sayilir")
    if not isinstance(ne, str) or not ne.strip():
        raise AltinSetHatasi("ne_sayilir zorunlu: ne sayilir kurali set tanimina yazilmali (bos olamaz)")
    aciklama = veri.get("aciklama", "")
    if not isinstance(aciklama, str):
        raise AltinSetHatasi("aciklama metin olmali")
    ham_sorular = veri.get("sorular")
    if not isinstance(ham_sorular, list) or not ham_sorular:
        raise AltinSetHatasi("sorular bos olmayan liste olmali")

    sorular: list[Soru] = []
    adlar: set[str] = set()
    for i, kayit in enumerate(ham_sorular, 1):
        sorular.append(_soru_dogrula(i, kayit, adlar))
    kira = [s.ad for s in sorular if s.kategori == KIRA_KATEGORI]
    if len(kira) > 1:
        raise AltinSetHatasi(f"en fazla bir {KIRA_KATEGORI} sorusu olabilir (kira_olcutu tek deger): {', '.join(kira)}")
    return AltinSet(set_sha256=sha, ne_sayilir=ne, sorular=tuple(sorular), surum=veri.get("surum"),
                    aciklama=aciklama, yol=str(p))


def _soru_dogrula(i: int, kayit: Any, adlar: set[str]) -> Soru:
    if not isinstance(kayit, dict):
        raise AltinSetHatasi(f"soru {i}: nesne olmali")
    ad = kayit.get("ad")
    if not isinstance(ad, str) or not _AD_DESENI.match(ad):
        raise AltinSetHatasi(f"soru {i}: ad zorunlu; yalniz harf, rakam ve '_' (1-64)")
    yer = f"soru {i} ({ad})"
    fazla = sorted(set(kayit) - _SORU_ALANLARI)
    if fazla:
        raise AltinSetHatasi(f"{yer}: bilinmeyen alan: {', '.join(fazla)}")
    if ad in adlar:
        raise AltinSetHatasi(f"{yer}: ad tekrar ediyor: {ad}")
    adlar.add(ad)
    if not isinstance(kayit.get("sorgu"), str) or not kayit["sorgu"].strip():
        raise AltinSetHatasi(f"{yer}: sorgu zorunlu ve bos olamaz")
    kategori = kayit.get("kategori")
    if kategori not in KATEGORILER:
        raise AltinSetHatasi(f"{yer}: kategori gecersiz; izinli: {', '.join(KATEGORILER)}")
    beklenen = kayit.get("beklenen")
    if not isinstance(beklenen, list) or not all(isinstance(x, str) and x.strip() for x in beklenen):
        raise AltinSetHatasi(f"{yer}: beklenen karar kimligi dizelerinden olusan liste olmali")
    if len(set(beklenen)) != len(beklenen):
        raise AltinSetHatasi(f"{yer}: beklenen listesinde tekrar eden kimlik var")
    if kategori == CEVAPSIZ and beklenen:
        raise AltinSetHatasi(f"{yer}: cevapsiz sorunun beklenen listesi bos olmali")
    if kategori != CEVAPSIZ and not beklenen:
        raise AltinSetHatasi(f"{yer}: {kategori} sorusunun beklenen listesi bos olamaz")
    filtre = kayit.get("filtre")
    if filtre is not None and not isinstance(filtre, dict):
        raise AltinSetHatasi(f"{yer}: filtre nesne olmali")
    notu = kayit.get("not", "")
    if not isinstance(notu, str):
        raise AltinSetHatasi(f"{yer}: not metin olmali")
    return Soru(ad=ad, sorgu=kayit["sorgu"], kategori=kategori, beklenen=tuple(beklenen),
                filtre=dict(filtre) if filtre is not None else None, notu=notu)


# ------------------------------------------------------------------ olcum
def tekillestir(kimlikler: Iterable[Any]) -> list[str]:
    """Ne sayilir kurali: karar kimligine gore tekillestir, ilk gorulme sirasini koru."""
    gorulen: set[str] = set()
    out: list[str] = []
    for x in kimlikler:
        s = str(x)
        if s not in gorulen:
            gorulen.add(s)
            out.append(s)
    return out


def _ortalama(degerler: list[float]) -> Optional[float]:
    return sum(degerler) / len(degerler) if degerler else None


def _ozet(kayitlar: list[dict]) -> dict:
    olculen = [r for r in kayitlar if r["kategori"] != CEVAPSIZ]
    cevapsiz = [r for r in kayitlar if r["kategori"] == CEVAPSIZ]
    return {
        "soru": len(kayitlar),
        "recall_at_k": _ortalama([r["recall_at_k"] for r in olculen]),
        "mrr": _ortalama([r["rr"] for r in olculen]),
        "dogruluk": _ortalama([1.0 if r["dogru"] else 0.0 for r in cevapsiz]),
    }


def calistir(altin_set: AltinSet, getirici: Getirici, k: int = 10) -> dict:
    """Seti getirici uzerinde kosar ve sonuc kaydini dondurur. Kayit sorgu metnini tasimaz (set hash'i sabitler)."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("k pozitif tam sayi olmali")
    kayitlar: list[dict] = []
    kira_olcutu: Optional[dict] = None
    for s in altin_set.sorular:
        istek = max(k, KIRA_ILK) if s.kategori == KIRA_KATEGORI else k
        tekil = tekillestir(getirici.getir(s.sorgu, istek, s.filtre) or [])
        ilk_k = tekil[:k]
        kayit: dict[str, Any] = {"ad": s.ad, "kategori": s.kategori, "beklenen_sayisi": len(s.beklenen),
                                 "getirilen": ilk_k}
        if s.kategori == CEVAPSIZ:
            kayit.update(bulunan=[], ilk_sira=None, recall_at_k=None, rr=None, dogru=not ilk_k)
        else:
            beklenen = set(s.beklenen)
            bulunan = [x for x in ilk_k if x in beklenen]
            ilk_sira = next((i for i, x in enumerate(ilk_k, 1) if x in beklenen), None)
            kayit.update(bulunan=bulunan, ilk_sira=ilk_sira, recall_at_k=len(bulunan) / len(beklenen),
                         rr=(1.0 / ilk_sira) if ilk_sira else 0.0, dogru=None)
            if s.kategori == KIRA_KATEGORI:
                n = sum(1 for x in tekil[:KIRA_ILK] if x in beklenen)
                kira_olcutu = {"bulunan": n, "gecti": n >= KIRA_ESIK}
                kayit["kira_olcutu"] = kira_olcutu
        kayitlar.append(kayit)

    toplam = _ozet(kayitlar)
    kategori = {kat: _ozet([r for r in kayitlar if r["kategori"] == kat])
                for kat in KATEGORILER if any(r["kategori"] == kat for r in kayitlar)}
    return {
        "set_sha256": altin_set.set_sha256,
        "set_surum": altin_set.surum,
        "getirici": {"ad": str(getirici.ad), "surum": str(getirici.surum)},
        "koleksiyon": str(getirici.koleksiyon),
        "k": k,
        "zaman": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sorular": kayitlar,
        "toplam": {"soru": toplam["soru"], "recall_at_k": toplam["recall_at_k"], "mrr": toplam["mrr"],
                   "cevapsiz_dogruluk": toplam["dogruluk"]},
        "kategori": kategori,
        "kira_olcutu": kira_olcutu,
    }


# ------------------------------------------------------------------ karsilastirma
def _bulundu(kayit: dict) -> bool:
    """Zorluk icin 'bulundu': cevapsizda dogru-bos, digerlerinde ilk k icinde en az bir beklenen kimlik."""
    if kayit["kategori"] == CEVAPSIZ:
        return bool(kayit.get("dogru"))
    return kayit.get("ilk_sira") is not None


def _yon(eski: dict, yeni: dict) -> int:
    """+1 iyilesti, -1 kotulesti, 0 degismedi (recall@k; cevapsizda dogruluk)."""
    if eski["kategori"] == CEVAPSIZ:
        a, b = bool(eski.get("dogru")), bool(yeni.get("dogru"))
    else:
        a, b = float(eski.get("recall_at_k") or 0.0), float(yeni.get("recall_at_k") or 0.0)
    return (b > a) - (b < a)


def karsilastir(taban: dict, yeni: dict, esik_kayip: int = 1) -> dict:
    """Iki kosuyu soru adiyla karsilastirir; regresyon kapisi.

    Kapi: kotulesen soru sayisi (recall@k dusen sorular ve dogrudan yanlisa donen cevapsiz sorular) `esik_kayip`
    degerini asarsa `kapi_gecti` False olur.
    """
    farkli = [a for a in ("set_sha256", "koleksiyon", "k") if taban.get(a) is None or taban.get(a) != yeni.get(a)]
    if farkli:
        return {"karsilastirilabilir": False,
                "sebep": f"{', '.join(farkli)} farkli ya da eksik: iki kosu ayni donmus seti, ayni koleksiyonu ve ayni k'yi olcmuyor"}
    t_sorular = {r["ad"]: r for r in taban.get("sorular", [])}
    y_sorular = {r["ad"]: r for r in yeni.get("sorular", [])}
    if set(t_sorular) != set(y_sorular):
        return {"karsilastirilabilir": False, "sebep": "soru adlari farkli: sonuc dosyalari ayni seti tasimiyor"}
    iyilesen, kotulesen, degismeyen = [], [], 0
    for ad, eski in t_sorular.items():
        y = _yon(eski, y_sorular[ad])
        if y > 0:
            iyilesen.append(ad)
        elif y < 0:
            kotulesen.append(ad)
        else:
            degismeyen += 1
    return {
        "karsilastirilabilir": True,
        "set_sha256": taban["set_sha256"],
        "koleksiyon": taban["koleksiyon"],
        "k": taban["k"],
        "taban_getirici": taban.get("getirici"),
        "yeni_getirici": yeni.get("getirici"),
        "iyilesen": iyilesen,
        "kotulesen": kotulesen,
        "degismeyen": degismeyen,
        "kayip_sayisi": len(kotulesen),
        "esik_kayip": esik_kayip,
        "kapi_gecti": len(kotulesen) <= esik_kayip,
        "toplam": {"taban": taban.get("toplam"), "yeni": yeni.get("toplam")},
    }


def zorluk_etiketle(sonuclar: list[dict]) -> dict[str, str]:
    """Zorluk elle degil kosulardan turetilir: tum kosular buldu -> kolay, bazisi -> orta, hicbiri -> zor.

    Yalniz ayni set hash'ine sahip kosular birlestirilir; aksi halde ValueError.
    """
    if not sonuclar:
        raise ValueError("zorluk icin en az bir kosu gerekli")
    hashler = {r.get("set_sha256") for r in sonuclar}
    if len(hashler) != 1 or None in hashler:
        raise ValueError("farkli set hash'li kosular birlestirilemez")
    adlar = [r["ad"] for r in sonuclar[0]["sorular"]]
    sayac = {ad: 0 for ad in adlar}
    for kosu in sonuclar:
        kayitlar = {r["ad"]: r for r in kosu["sorular"]}
        if set(kayitlar) != set(adlar):
            raise ValueError("kosularin soru adlari farkli")
        for ad in adlar:
            sayac[ad] += _bulundu(kayitlar[ad])
    n = len(sonuclar)
    return {ad: "kolay" if c == n else ("zor" if c == 0 else "orta") for ad, c in sayac.items()}


# ------------------------------------------------------------------ FTS5 getirici
def koleksiyon_kimligi(store: Any) -> str:
    """Yerel deponun kararli kimligi: doc_id'ye gore sirali (doc_id, raw_sha256) ciftlerinin sha256'si.

    Ekleme sirasindan bagimsizdir; belge eklenince ya da bir belgenin ham baytlari degisince degisir.
    Store bunun icin genel bir yontem sunmadigindan ayni kilit altinda dogrudan okunur (yalniz SELECT).
    """
    with store._lock:
        satirlar = store._db.execute("SELECT doc_id, raw_sha256 FROM decision_doc ORDER BY doc_id").fetchall()
    h = hashlib.sha256()
    for did, rsha in satirlar:
        h.update(f"{did}\t{rsha or ''}\n".encode("utf-8"))
    return h.hexdigest()


class Fts5Getirici:
    """Yerel onbellekteki FTS5 dizini uzerinde getirici (Store.fts_search).

    filtre su an YOK SAYILIR: Store.fts_search mahkeme/daire/tarih suzgeci almaz, sonuc suzgecsiz aramadir.
    fts_search karar basina tek satir dondurur ve en fazla 50 sonuc verir. FTS5 yoksa Store LIKE yedegine
    duser; bu durumda `surum` farkli yazilir ki iki kosu karistirilmasin.
    """

    ad = "fts5"

    def __init__(self, store: Any) -> None:
        self.store = store

    @property
    def surum(self) -> str:
        return "1" if getattr(self.store, "fts", False) else "1-like-yedek"

    @property
    def koleksiyon(self) -> str:
        return koleksiyon_kimligi(self.store)

    def getir(self, sorgu: str, k: int, filtre: Optional[dict] = None) -> list[str]:
        return [r["doc_id"] for r in self.store.fts_search(sorgu, limit=k)]


# Turkce baglac/edat: sorgudan atilir (sabit liste; altin sete gore ayarlanmadi).
_BAGLAC = frozenset({"ve", "ile", "bir", "bu", "da", "de", "ki", "icin", "için", "olarak", "olan", "gibi", "veya", "ya",
                     "mi", "mu", "en", "her", "ne", "o", "su", "şu", "daha", "ise", "ancak"})


class OnekGetirici:
    """Sabit onekli (F5) VEYA sorgusu + bm25; istenirse yalniz belirli bolum rollerinin parcalari dizinlenir.

    Turkce ekleri icin kelime basina ilk 5 harf (literaturdeki sabit onek yaklasimi; bu sette ayarlanmadi). Sorgu
    kelimeleri VEYA ile baglanir, siralama bm25. `roller` verilirse karar parca.parcala ile en cok 1500 karakterlik
    parcalara bolunur ve yalniz bu rollerin parcalari dizinlenir (aday tekrarini olcum tekillestirir).
    Dizin olusturulurken depo yalniz okunur; dizin bellekte kurulur. filtre YOK SAYILIR.
    """

    MAHKEME_PARCALARI = frozenset({"gerekce", "sonuc", "govde"})
    ONEK = 5
    PARCA_BOYU = 1500

    def __init__(self, store: Any, roller: Optional[frozenset] = None) -> None:
        import sqlite3

        from .parca import PARCA_SURUMU, parcala
        from .store import fts_fold

        self.store, self.roller, self._fold = store, roller, fts_fold
        self.ad = "fts5_f5" if roller is None else "fts5_f5_parca"
        self.surum = f"1-f{self.ONEK}" + ("" if roller is None else f"-p{PARCA_SURUMU}-" + "+".join(sorted(roller)))
        self._db = sqlite3.connect(":memory:")
        self._db.execute("CREATE VIRTUAL TABLE p USING fts5(doc_id UNINDEXED, metin, tokenize='unicode61 remove_diacritics 0')")
        with store._lock:
            belgeler = store._db.execute("SELECT doc_id, markdown FROM decision_doc ORDER BY doc_id").fetchall()
        for did, md in belgeler:
            md = md or ""
            if roller is None:
                self._db.execute("INSERT INTO p VALUES(?,?)", (did, fts_fold(md)))
                continue
            for x in parcala(md, en_cok=self.PARCA_BOYU):
                if x.rol in roller:
                    self._db.execute("INSERT INTO p VALUES(?,?)", (did, fts_fold(md[x.bas:x.son])))

    @property
    def koleksiyon(self) -> str:
        return koleksiyon_kimligi(self.store)

    def _sorgu(self, sorgu: str) -> str:
        terimler = []
        for w in re.findall(r"\w+", self._fold(sorgu)):
            if len(w) < 2 or w in _BAGLAC:
                continue
            t = '"' + w[: self.ONEK] + '"*'
            if t not in terimler:
                terimler.append(t)
        return " OR ".join(terimler)

    def getir(self, sorgu: str, k: int, filtre: Optional[dict] = None) -> list[str]:
        q = self._sorgu(sorgu)
        if not q:
            return []
        out: list[str] = []
        for (did,) in self._db.execute("SELECT doc_id FROM p WHERE p MATCH ? ORDER BY rank LIMIT ?", (q, max(50, 20 * k))):
            if str(did) not in out:
                out.append(str(did))
                if len(out) >= k:
                    break
        return out


class GommeGetirici:
    """Anlamsal getirici (gomme.py): mahkeme bolumu parcalarinin vektorleri, sorguya en yakin parca skoruyla belge sirasi.

    Olusturulurken dizin depoya gore guncellenir (yalniz degisen belgeler kodlanir). filtre YOK SAYILIR.
    Anlamsal yakinlik teyit degildir.
    """

    ad = "gomme_parca"

    def __init__(self, store: Any, dizin: Any, kodlayici: Any, roller: Optional[frozenset] = None) -> None:
        from .gomme import GOMME_SURUMU, MAHKEME_PARCALARI
        from .parca import PARCA_SURUMU

        self.store, self.dizin, self.kodlayici = store, dizin, kodlayici
        self.roller = roller or MAHKEME_PARCALARI
        self.surum = f"g{GOMME_SURUMU}-{kodlayici.kimlik}-p{PARCA_SURUMU}-" + "+".join(sorted(self.roller)) + "-max"
        self.guncelleme = dizin.guncelle(store, kodlayici, self.roller)

    @property
    def koleksiyon(self) -> str:
        return koleksiyon_kimligi(self.store)

    def getir(self, sorgu: str, k: int, filtre: Optional[dict] = None) -> list[str]:
        return [d for d, _ in self.dizin.ara(self.kodlayici, sorgu, k, self.roller)]


class KarmaGetirici:
    """Karsilikli sira birlestirmesi (RRF, k=60; literatur varsayilani, bu sette ayarlanmadi). Her getiriciden ilk
    `aday` karar alinir; puan = toplam 1/(60 + sira). Esitlikte ilk getiricideki sira one gecer."""

    ad = "karma_rrf"
    K_RRF = 60

    def __init__(self, getiriciler: list, aday: int = 400) -> None:
        self.getiriciler, self.aday = list(getiriciler), aday
        self.surum = f"rrf{self.K_RRF}(" + ",".join(f"{g.ad}:{g.surum}" for g in self.getiriciler) + ")"

    @property
    def koleksiyon(self) -> str:
        return self.getiriciler[0].koleksiyon

    def getir(self, sorgu: str, k: int, filtre: Optional[dict] = None) -> list[str]:
        puan: dict[str, float] = {}
        ilk: dict[str, tuple] = {}
        for gi, g in enumerate(self.getiriciler):
            for r, did in enumerate(g.getir(sorgu, self.aday, filtre)):
                puan[did] = puan.get(did, 0.0) + 1.0 / (self.K_RRF + r + 1)
                ilk.setdefault(did, (gi, r))
        return sorted(puan, key=lambda d: (-puan[d], ilk[d]))[:k]
