"""Bedesten (bedesten.adalet.gov.tr) ictihat adaptoru.

Tel bicimi (alan adlari ve sabit degerler: pageSize, itemTypeList, emsalKararList, applicationName ...) upstream'in
arayuzudur ve upstream tarafindan belirlenir; ilk calisan ornegi saidsurucu/yargi-mcp (MIT) istemcisinde gorulmustur
(bkz. NOTICE). Bu moduldeki kod (govde kurma, satir ayristirma, dogrulama, hata ve yeniden deneme mantigi) S13'te
ozgun olarak yazilmistir; davranis tests/test_s13_karakterizasyon.py ile sabittir.
Ilkeler:
- Yanit alanlari sozluk uzerinden savunmaci ayristirilir (upstream sema degisikligine dayanikli).
- 'data' alani bos (None) donerse bu 'sonuc yok' DEGIL, gecici upstream hatasi sayilir ve yeniden denenir.
- 5xx / zaman asimi / baglanti hatasi: ustel geri cekilmeyle yeniden dene. 429: kovayi dondur, RateLimited firlat.
- Tarih filtresi upstream'de sik yok sayildigi icin ayrica istemci tarafinda uygulanir (filter_by_date).
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

import httpx

from .. import __version__
from ..config import MAX_SINGLE_WAIT_S, Settings
from ..errors import Bulunamadi, HardStop, SourceChanged, UpstreamError
from ..guard import classify, parse_retry_after
from ..ids import KIMLIK_DESENI
from ..normalize import canonical_birim, compose_no, parse_date
from ..pacer import SharedPacer
from ..ratelimit import RateLimited, TokenBucket

log = logging.getLogger("hukuk_mcp.bedesten")

SEARCH_PATH = "/emsal-karar/searchDocuments"
DOC_PATH = "/emsal-karar/getDocumentContent"

# ------------------------------------------------------------------ tel bicimi (arayuz olgusu)
UYGULAMA_ADI = "UyapMevzuat"  # govdede applicationName, baslikta AdaletApplicationName
SAYFA_BOYUTU = 10
_SIRALAMA = {"sortFields": ["KARAR_TARIHI"], "sortDirection": "desc"}  # en yeni karar once
_KIMLIK_BASLIKLARI = {  # 15.4: probe olcene kadar surer (S1_kimlik); tarayici taklidi degil
    "AdaletApplicationName": UYGULAMA_ADI,
    "Origin": "https://mevzuat.adalet.gov.tr",
    "Referer": "https://mevzuat.adalet.gov.tr/",
}


NUMARA_ALANLARI = ("esasNoYil", "esasNoSira", "kararNoYil", "kararNoSira")
GENEL_IFADE = "karar"  # probe-ek 2026-12-18: ifade bos olamaz; "karar" + numara alanlari hedefi tek sonucla buldu


def arama_govdesi(ifade: str, turler: list[str], *, birim: str = "", baslangic: Optional[str] = None,
                  bitis: Optional[str] = None, sayfa: int = 1, numaralar: Optional[dict[str, str]] = None,
                  ilgi: bool = False) -> dict[str, Any]:
    """Emsal arama istegi. Tarih sinirlari ISO metni (None = sinirsiz); birim bos ise alan hic gonderilmez.
    numaralar: esas/karar yil-sira sunucu filtresi (dize; probe S1_numara_tipi + probe-ek). Yalniz verilen alanlar gider.
    ilgi: siralama alani gonderilmez, kaynak ilgiye gore siralar; tek istekte en cok satir (olcum 2026-12-22,
    docs/bedesten-ilgi-1.json)."""
    suzgec: dict[str, Any] = {
        "pageSize": SAYFA_BOYUTU, "pageNumber": sayfa, "itemTypeList": turler, "phrase": ifade,
        "kararTarihiStart": baslangic, "kararTarihiEnd": bitis, **_SIRALAMA,
    }
    if ilgi:
        for alan in _SIRALAMA:
            del suzgec[alan]
        suzgec["pageSize"] = MAX_PAGE_ROWS
    if birim:
        suzgec["birimAdi"] = birim
    for alan, deger in (numaralar or {}).items():
        if alan not in NUMARA_ALANLARI:
            raise ValueError("bilinmeyen numara alani")
        suzgec[alan] = str(deger)
    return {"data": suzgec, "applicationName": UYGULAMA_ADI, "paging": True}


def belge_govdesi(doc_id: str) -> dict[str, Any]:
    return {"data": {"documentId": doc_id}, "applicationName": UYGULAMA_ADI}


def _arama_cevabi_mi(j: Any) -> bool:
    return isinstance(j, dict) and isinstance(j.get("data"), dict) and isinstance(j["data"].get("emsalKararList"), list)


def _belge_cevabi_mi(j: Any) -> bool:
    veri = j.get("data") if isinstance(j, dict) else None
    return isinstance(veri, dict) and bool(veri.get("content")) and bool(veri.get("mimeType"))

COURT_LABEL = {
    "YARGITAYKARARI": "Yargıtay",
    "DANISTAYKARAR": "Danıştay",
    "YERELHUKUK": "Yerel Mahkeme",
    "ISTINAFHUKUK": "İstinaf",
    "KYB": "Yargıtay KYB",
}


def mahkeme_adi(item_type: str, birim_adi: str) -> str:
    """'Yargıtay' + '3. Hukuk Dairesi'. Birim adi mahkemeyi zaten tasiyorsa ('Danıştay 8. Daire Başkanlığı') yinelenmez."""
    tur, birim = COURT_LABEL.get(item_type, item_type) or "", birim_adi or ""
    return birim if birim == tur or birim.startswith(tur + " ") else " ".join(p for p in (tur, birim) if p)



_DOC_ID_OK = KIMLIK_DESENI  # parse_karar_id ile ayni gramer: aramanin verdigi kimlik getir tarafinda reddedilmez
MAX_PAGE_ROWS = 100  # upstream tavani; bunun ustu bozuk yanit sayilir
MAX_BODY_BYTES = 25 * 1024 * 1024
IZINLI_HOSTLAR = frozenset({"bedesten.adalet.gov.tr"})


def guvenli_taban(url: str) -> str:
    """TASARIM 15.3 guvenli cikis: yalniz https, izinli host; kullanici bilgisi, port ve yol yok.
    Yonlendirme izlenmez (follow_redirects=False; 3xx sert durustur). Hata mesaji adresi yankilamaz (sifre tasiyabilir)."""
    try:
        u = httpx.URL(url)
    except (httpx.InvalidURL, TypeError, ValueError):
        u = None
    if (u is None or u.scheme != "https" or u.host not in IZINLI_HOSTLAR or u.userinfo or u.port not in (None, 443)
            or u.path not in ("", "/") or u.query or u.fragment):
        raise ValueError("Bedesten taban adresi izinli degil (HUKUK_BEDESTEN_URL): yalniz https://bedesten.adalet.gov.tr; "
                         "kullanici bilgisi, port ve yol kabul edilmez.")
    return f"https://{u.host}"

@dataclass
class Decision:
    doc_id: str
    item_type: str
    birim_adi: str
    birim_kodu: Optional[str]
    esas_no: str
    karar_no: str
    karar_tarihi: Optional[str]  # ISO YYYY-MM-DD
    karar_tarihi_str: str
    karar_turu: Optional[str]
    kesinlesme: Optional[str]

    def kunye(self) -> str:
        s = mahkeme_adi(self.item_type, self.birim_adi)
        if self.esas_no:
            s += f", E. {self.esas_no}"
        if self.karar_no:
            s += f", K. {self.karar_no}"
        if self.karar_tarihi_str:
            s += f", T. {self.karar_tarihi_str}"
        return s


@dataclass
class SearchPage:
    decisions: list[Decision]
    total: int
    page_number: int
    page_size: int = 10
    uyarilar: list[str] = field(default_factory=list)
    uyari_kodlari: list[str] = field(default_factory=list)


@dataclass
class RawDocument:
    doc_id: str
    content: bytes
    mime: str


def _tur_adi(deger: Any) -> Any:
    """itemType bazen {"name": ...} nesnesi, bazen duz metin gelir."""
    if isinstance(deger, dict):
        return deger.get("name") or ""
    return str(deger or "")


def _numara(satir: dict[str, Any], onek: str) -> str:
    """esas/karar numarasi: hazir metin varsa o, yoksa yil + sira alanlarindan."""
    return compose_no(satir.get(f"{onek}NoYil"), satir.get(f"{onek}NoSira"), satir.get(f"{onek}No"))


_GUN_METNI = re.compile(r"^\d{1,2}[./]\d{1,2}[./]\d{4}")
_DAMGA = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def karar_gunu(damga: Optional[str], gun_metni: Optional[str]) -> Optional[date]:
    """Kararin Turkiye takvimindeki gunu. Kaynagin kendi gun metni (kararTarihiStr) esastir. Yoksa damga UTC'den Turkiye
    gunune cevrilir: kaynak gece yarisini UTC yazar (olcum: 26.11.2026 -> "2026-11-25T21:00:00.000+00:00",
    docs/probe-report.json). UTC'ye 3 saat eklemek +03 (2016 sonrasi) ve +02 (onceki kis saati) gece yarisinda dogru gunu verir."""
    if gun_metni and _GUN_METNI.match(gun_metni.strip()):
        g = parse_date(gun_metni)
        if g:
            return g
    s = (damga or "").strip()
    if _DAMGA.match(s):
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt.date() if dt.tzinfo is None else (dt.astimezone(timezone.utc) + timedelta(hours=3)).date()
    return parse_date(s)


def parse_decision(satir: dict[str, Any]) -> Decision:
    """Bir emsalKararList satiri -> Decision. Eksik ya da bozuk alan hata degil, bos deger olur (savunmaci)."""
    birim = satir.get("birimAdi") or ""
    tarih = karar_gunu(satir.get("kararTarihi"), satir.get("kararTarihiStr"))
    gosterim = satir.get("kararTarihiStr") or (tarih.strftime("%d.%m.%Y") if tarih else "")
    return Decision(
        doc_id=str(satir["documentId"]),
        item_type=_tur_adi(satir.get("itemType")),
        birim_adi=birim,
        birim_kodu=canonical_birim(birim),
        esas_no=_numara(satir, "esas"),
        karar_no=_numara(satir, "karar"),
        karar_tarihi=tarih.isoformat() if tarih else None,
        karar_tarihi_str=gosterim,
        karar_turu=satir.get("kararTuru"),
        kesinlesme=satir.get("kesinlesmeDurumu"),
    )


def onbellekten_karar(kayit: dict[str, Any]) -> Decision:
    """Arama onbellegindeki (asdict) kayit -> Decision. 2026-12-21 oncesi kayitlarda karar_tarihi bir gun erkendi (UTC gun
    kismi); gun, kaynagin kendi gun metninden (karar_tarihi_str) yeniden hesaplanir, yoksa kayitli deger kalir."""
    d = Decision(**kayit)
    gun = karar_gunu(d.karar_tarihi, d.karar_tarihi_str)
    if gun:
        d.karar_tarihi = gun.isoformat()
    return d


def tur_uyarilari(decisions: list[Decision], item_types: list[str]) -> tuple[list[str], list[str]]:
    """Istenmeyen karar turu uyarisi (metin, kod). Canli cevapta ve onbellek isabetinde ayni sonucu verir."""
    wanted = set(item_types)
    strange = {d.item_type for d in decisions if d.item_type and d.item_type not in wanted}
    if not strange:
        return [], []
    return [f"Istenmeyen tur(ler) dondu: {', '.join(sorted(strange))}"], ["istenmeyen_tur"]


def filter_by_date(decisions: list[Decision], start: Optional[date], end: Optional[date]) -> tuple[list[Decision], int]:
    """Istemci tarafi tarih suzgeci. (kalan, elenen_sayisi). Tarihi bilinmeyen kayit KORUNUR (elenmez)."""
    if not start and not end:
        return decisions, 0
    kept: list[Decision] = []
    for d in decisions:
        dt = parse_date(d.karar_tarihi)
        if dt is None or ((not start or dt >= start) and (not end or dt <= end)):
            kept.append(d)
    return kept, len(decisions) - len(kept)


class BedestenClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        bucket: "TokenBucket | SharedPacer | None" = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.s = settings
        self._sleep = sleep
        self.bucket = bucket or SharedPacer(settings.pacer_path, interval_s=settings.rate_refill_s)
        self.http = httpx.AsyncClient(
            base_url=guvenli_taban(settings.base_url),
            follow_redirects=False,
            transport=transport,
            timeout=settings.request_timeout_s,
            headers={
                "Accept": "*/*",
                "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
                "Content-Type": "application/json; charset=utf-8",
                **_KIMLIK_BASLIKLARI,
                "User-Agent": f"hukuk-mcp/{__version__} (yerel, kisisel kullanim)",  # 15.4: durust istemci kimligi
            },
        )
        self.calls = 0  # test/teshis icin

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _post(self, path: str, payload: dict, validate: Callable[[Any], bool], op: str) -> Any:
        last: Optional[str] = None
        for attempt in range(self.s.retries + 1):
            await self.bucket.acquire(max_wait=self.s.rate_max_wait_s)
            self.calls += 1
            try:
                resp = await self.http.post(path, json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last = f"{type(e).__name__}: {e}"
            else:
                body = resp.content
                if len(body) > MAX_BODY_BYTES:
                    raise UpstreamError(f"{op}: yanit cok buyuk ({len(body)} bayt)", retryable=False)
                if resp.status_code == 429:
                    ra = parse_retry_after(resp.headers.get("Retry-After"), default=60.0, cap=300.0)
                    self.bucket.penalize(ra)
                    log.warning("429 on %s; kaynak %.0f sn dondu", op, ra)
                    raise RateLimited(ra, "upstream-429")
                hs = classify(resp.status_code, body, hard_s=self.s.hardstop_s)
                if hs is not None:
                    self.bucket.freeze(hs.freeze_s, hs.kind)
                    log.warning("sert durus (%s) on %s; %.0f sn dondu", hs.kind, op, hs.freeze_s)
                    raise hs
                if resp.status_code >= 500:
                    last = f"HTTP {resp.status_code}"
                elif resp.status_code >= 400:
                    raise UpstreamError(f"{op}: HTTP {resp.status_code}", retryable=False, status=resp.status_code)
                else:
                    try:
                        j = resp.json()
                    except ValueError:
                        j = None
                    if j is not None and validate(j):
                        return j
                    if isinstance(j, dict) and isinstance(j.get("metadata"), dict) and j["metadata"].get("FMTY") == "ERROR":
                        # probe 2026-12-18 (S1.3): HTTP 200 icinde parametre reddi; deterministik, yeniden denenmez.
                        # FMTE metni yanita konmaz (kaynak metnidir; girdiyi yankilayabilir).
                        raise UpstreamError(f"{op}: kaynak istegi reddetti (FMTY=ERROR); istek tekrarlanmadi",
                                            retryable=False, status=resp.status_code)
                    last = "gecersiz/bos yanit govdesi"
            if attempt < self.s.retries:
                delay = min(self.s.retry_backoff_s * (2 ** attempt), MAX_SINGLE_WAIT_S)
                log.warning("%s gecici hata (%s); %.1fs sonra yeniden (%d/%d)", op, last, delay, attempt + 1, self.s.retries)
                await self._sleep(delay)
        raise UpstreamError(f"{op}: {last} ({self.s.retries + 1} deneme sonrasi)", retryable=True)

    async def search(
        self,
        phrase: str,
        item_types: list[str],
        *,
        birim_full_name: str = "",
        date_start_iso: Optional[str] = None,
        date_end_iso: Optional[str] = None,
        page: int = 1,
        numaralar: Optional[dict[str, str]] = None,
        ilgi: bool = False,
    ) -> SearchPage:
        govde = arama_govdesi(phrase, item_types, birim=birim_full_name, baslangic=date_start_iso, bitis=date_end_iso, sayfa=page,
                              numaralar=numaralar, ilgi=ilgi)
        j = await self._post(SEARCH_PATH, govde, validate=_arama_cevabi_mi, op="search")
        dd = j["data"]
        rows = [x for x in dd["emsalKararList"] if isinstance(x, dict)]
        try:
            total = int(dd.get("total") or 0)
        except (TypeError, ValueError):
            raise SourceChanged("'total' sayi degil") from None
        if len(rows) > MAX_PAGE_ROWS:
            raise SourceChanged(f"sayfada {len(rows)} satir (tavan {MAX_PAGE_ROWS})")
        if total < len(rows):
            raise SourceChanged(f"toplam ({total}) donen satir sayisindan ({len(rows)}) kucuk")
        bad = [x.get("documentId") for x in rows if not _DOC_ID_OK.match(str(x.get("documentId") or ""))]
        if bad:
            raise SourceChanged(f"{len(bad)} satirda documentId yok/gecersiz")
        decisions = [parse_decision(x) for x in rows]
        warnings, codes = tur_uyarilari(decisions, item_types)
        return SearchPage(decisions=decisions, total=total, page_number=page, uyarilar=warnings, uyari_kodlari=codes)

    async def fetch_document(self, doc_id: str) -> RawDocument:
        # op metnine kimlik yazilmaz: hata mesaji ve gunluk girdiyi yankilamaz (15.3).
        try:
            j = await self._post(DOC_PATH, belge_govdesi(doc_id), validate=_belge_cevabi_mi, op="belge")
        except UpstreamError as e:
            if e.status == 404:  # olcum 2026-12-19 (docs/bedesten-tani-1.json): var olan karar da 404 dondu; belirsizdir
                raise Bulunamadi("bedesten", "Bedesten belge servisi bu kimlik icin 404 (bulunamadi) dondu.") from None
            raise
        try:
            raw = base64.b64decode(j["data"]["content"])
        except Exception:  # noqa: BLE001
            raise UpstreamError("belge: base64 cozulemedi") from None
        return RawDocument(doc_id=doc_id, content=raw, mime=j["data"]["mimeType"])
