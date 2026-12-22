#!/usr/bin/env python3
"""Faz 0: uc kesif ve davranis olcumu. KENDI MAKINENIZDE calistirin (sandbox'tan Bedesten/Mevzuat'a erisim kapali).

Kullanim:
    python tools/probe_endpoints.py                 # ~45 istek, ~3 dk, probe-report.json uretir
    python tools/probe_endpoints.py --burst         # (opsiyonel) 429 esigini olcer; kasitli olarak hizli istek atar
    python tools/probe_endpoints.py --out rapor.json --interval 4

Istemci kimligi: her istekte durust UA (DURUST_UA). Tarayici taklidi YAPILMAZ (TASARIM 7, 15.4). Bedesten isteklerine
adaptorun bugunku gonderimi olan Origin/Referer/AdaletApplicationName eklenir; S1_kimlik bunlarsiz varyanti ayrica olcer.
Durdurma: bir kurumdan (adalet.gov.tr, yargitay.gov.tr) 429, 403, yapisal captcha ya da kurum disina / https olmayan
yonlendirme gelirse o kuruma BASKA ISTEK GITMEZ. Yeniden deneme, baslik/IP degistirme yok; TLS dogrulamasi acik.

Ne olcer:
  A  Bedesten arama temel sekli, basliklar (Retry-After / X-RateLimit-*), sayfa boyutu
  B  Tarih filtresi gercekten uygulaniyor mu?
  C  Esas/karar numarasi ile arama calisiyor mu? (ictihat_dogrula'nin kunyeden bulma ozelligi buna dayanir)
  D  Daire filtresi, siralama (desc?)
  E  Belge cekme: mimeType, boyut, charset
  F  Mevzuat kesfi: mevzuat.adalet.gov.tr ana sayfa + js paketlerinde uc adaylari; bedesten /mevzuat/* adaylari (VARSAYIM)
  G  (--burst) kac hizli istekte 429 geliyor
  H  Toplu cekme imkanlari: arama sayfa boyutu tavani, mevzuat tam metni tek istekte mi, birden cok kimlikle belge cekilebiliyor mu
     (Mevzuat uclari UCUNCU TARAF depolardan alindi: Umutoku/acik-dava-hukuk-mcp-public ag-istekleri.md ve
      Deniz1923/cicero scripts/07_mevzuat.py. Bizim tarafimizdan DOGRULANMADI; bu bolum onlari olcer.)
  S1 (TASARIM 17 S1, risk 8 a-h). Hepsi DOGRULANMAMIS ucuncu taraf iddiasidir; her bolumde "hipotez", "iddia", "kaynak",
     "hukum" (DESTEKLENDI / DESTEKLENMEDI / OLCULDU / BELIRSIZ / OLCULEMEDI) ve tek satir "aciklama" vardir:
     S1_kimlik        durust UA tek basina / durust UA + Origin/Referer/AdaletApplicationName (15.4, risk 8a)
     S1_numara_tipi   esas/karar yil-sira alanlari dize mi sayi mi; sunucu filtresi uygulaniyor mu (risk 8c; tarih: B)
     S1_fmty          HTTP 200 icinde metadata.FMTY/FMTE hata isareti; normal ve kasitli bozuk istekler (risk 8d)
     S1_sayfa_boyutu  pageSize 10/50 (+ H'nin 100/500 olcumu) tavani (risk 8b)
     S1_tirnak        tirnakli / tirnaksiz / ters sirali tirnakli toplamlar (risk 8g)
     S1_mevzuat_tur   mevzuat tur listesinde MULGA, mukerrer alanlari (risk 8e)
     S1_etag          belge iceriginde ETag/Last-Modified ve If-None-Match ile 304 (risk 8e)
     S1_portal        karararama.yargitay.gov.tr: yalniz robots.txt + ana sayfa GET; form, API, kazima yok (risk 8f)

Cikti dosyasi (probe-report.json) kamuya acik veri icerir; kisisel veri icermez. Bana geri verin: Faz 2 adaptorunu ona gore yazarim.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import platform
import re
import sys
import time
import urllib.robotparser
from collections import Counter
from typing import Any

import httpx

SURUM = "0.2.0"  # probe betiginin surumu (S1 genisletmesi)
DURUST_UA = f"hukuk-mcp-probe/{SURUM} (yerel, kisisel kullanim)"
BEDESTEN = "https://bedesten.adalet.gov.tr"
EMSAL_ARA = BEDESTEN + "/emsal-karar/searchDocuments"
MEVZUAT_SITE = "https://mevzuat.adalet.gov.tr/"
MEVZUAT_API = BEDESTEN + "/mevzuat"
YARGITAY_PORTAL = "https://karararama.yargitay.gov.tr"
# Her istekte: durust UA. Tarayici taklidi yok.
TEMEL_BASLIKLAR = {"Accept": "*/*", "Accept-Language": "tr-TR,tr;q=0.9", "User-Agent": DURUST_UA}
# Adaptorun bugunku kimlik gonderimi (Bedesten/Mevzuat). Yargitay portaline gonderilmez; S1_kimlik bunlarsiz da olcer.
KIMLIK_BASLIKLARI = {"AdaletApplicationName": "UyapMevzuat", "Origin": "https://mevzuat.adalet.gov.tr",
                     "Referer": "https://mevzuat.adalet.gov.tr/"}
JSON_ICERIK = "application/json; charset=utf-8"
INTERESTING_HEADERS = ("retry-after", "content-type", "server", "x-ratelimit-limit", "x-ratelimit-remaining",
                       "x-ratelimit-reset", "ratelimit-limit", "ratelimit-remaining", "ratelimit-reset", "cache-control", "date",
                       "etag", "last-modified")
# VARSAYIM: dogrulanmamis adaylar. 404 = yok; 400/405/415/422/200 = uc var olabilir.
MEVZUAT_CANDIDATES = [
    "/mevzuat/searchDocuments", "/mevzuat/getDocumentContent", "/mevzuat/getDocument", "/mevzuat/getMevzuat",
    "/mevzuat/searchMevzuat", "/mevzuat/getMevzuatTree", "/mevzuat/getMaddeTree", "/mevzuat/getMadde",
    "/mevzuat-karar/searchDocuments", "/mevzuat/getFihrist",
]
KEYWORDS = re.compile(r"mevzuat|kanun|madde|search|document|ictihat|fihrist|tree|getir|karar|gazete", re.I)
HIPOTEZ = "dogrulanmamis"
ARAMA_IFADESI = '"kıdem tazminatı"'
NUMARA_ALANLARI = ("esasNoYil", "esasNoSira", "kararNoYil", "kararNoSira")
# Captcha tespiti YAPISALDIR (TASARIM 15.4, risk 9): gorunur sinama widget'i ya da formu. Betik varligi tek basina sayilmaz.
CAPTCHA_WIDGET = re.compile(
    r"""data-sitekey\s*=|class\s*=\s*["'][^"']*\b(?:g-recaptcha|h-captcha|cf-turnstile)\b|id\s*=\s*["']challenge-form"""
    r"""|<input\b[^>]*\bname\s*=\s*["'][^"']*captcha|<img\b[^>]*\b(?:id|class|src)\s*=\s*["'][^"']*captcha""",
    re.I)
CAPTCHA_BETIK = re.compile(r"recaptcha/api\.js|grecaptcha\.|hcaptcha\.com/1/api\.js|turnstile/v0/api\.js", re.I)
TUR_KODU = re.compile(r"^[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ0-9_]{2,40}$")


# ---------------------------------------------------------------------- yardimcilar (ag yok)
def kurum_alani(url: Any) -> str:
    """Durdurma birimi: bedesten.adalet.gov.tr ve mevzuat.adalet.gov.tr -> adalet.gov.tr (ayni kurum)."""
    host = (httpx.URL(str(url)).host or "").lower()
    parca = host.split(".")
    return ".".join(parca[-3:] if host.endswith(".gov.tr") else parca[-2:])


def _json_coz(r: httpx.Response) -> Any:
    ct = r.headers.get("content-type", "").lower()
    if "json" not in ct and r.content[:1] not in (b"{", b"["):
        return None
    try:
        return json.loads(r.content)
    except ValueError:
        return None


def _html_mi(r: httpx.Response) -> bool:
    return "html" in r.headers.get("content-type", "").lower()


def _metin(r: httpx.Response, sinir: int = 200_000) -> str:
    return r.content[:sinir].decode("utf-8", errors="replace")


def _json_captcha(obj: Any, derinlik: int = 0) -> bool:
    """Anahtar adinda 'captcha' gecen alanin degeri tam True / "true" ise."""
    if derinlik > 4:
        return False
    if isinstance(obj, dict):
        for k, v in obj.items():
            if "captcha" in str(k).lower() and (v is True or (isinstance(v, str) and v.strip().lower() == "true")):
                return True
            if _json_captcha(v, derinlik + 1):
                return True
    elif isinstance(obj, list):
        return any(_json_captcha(x, derinlik + 1) for x in obj[:20])
    return False


def _sayi(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _tur_kodlari(obj: Any, derinlik: int = 0, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if derinlik > 6 or len(out) > 200:
        return out
    if isinstance(obj, dict):
        for v in obj.values():
            _tur_kodlari(v, derinlik + 1, out)
    elif isinstance(obj, list):
        for v in obj[:500]:
            _tur_kodlari(v, derinlik + 1, out)
    elif isinstance(obj, str) and TUR_KODU.match(obj.strip()):
        out.add(obj.strip())
    return out


def _mulga_mi(s: Any) -> bool:
    t = str(s).lower()
    return "mulga" in t or "mülga" in t


def _mulga_metinde(obj: Any, derinlik: int = 0) -> bool:
    if derinlik > 6:
        return False
    if isinstance(obj, dict):
        return any(_mulga_metinde(v, derinlik + 1) for v in obj.values())
    if isinstance(obj, list):
        return any(_mulga_metinde(v, derinlik + 1) for v in obj[:500])
    return isinstance(obj, str) and _mulga_mi(obj)


def _anahtar_yollari(obj: Any, aranan: str, yol: str, out: set[str], derinlik: int = 0) -> set[str]:
    if derinlik > 6:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            y = f"{yol}.{k}"
            if aranan in str(k).lower():
                out.add(y)
            _anahtar_yollari(v, aranan, y, out, derinlik + 1)
    elif isinstance(obj, list):
        for v in obj[:50]:
            _anahtar_yollari(v, aranan, yol + "[]", out, derinlik + 1)
    return out


def _tur_adi(it: Any) -> str | None:
    v = it.get("mevzuatTur", it.get("mevzuatTuru")) if isinstance(it, dict) else None
    if isinstance(v, dict):
        v = v.get("name") or v.get("kod") or v.get("code")
    return str(v) if v else None


def _tavan_hukmu(olc: dict[str, dict]) -> tuple[str, int | None, str]:
    """Sayfa boyutu olcumlerinden tavan. Toplam < istenen boyut ise o olcum tavan hakkinda bilgi vermez (BELIRSIZ)."""
    tam: list[int] = []
    kirpilan: list[int] = []
    reddedilen: list[int] = []
    kucuk_toplam: list[int] = []
    for k, e in olc.items():
        s, st, n, tot = int(k), e.get("status"), e.get("returned"), _sayi(e.get("total"))
        if st is None:
            continue
        if st != 200 or n is None:
            reddedilen.append(s)
            continue
        beklenen = min(s, tot) if tot is not None else s
        if n < beklenen:
            kirpilan.append(s)
        elif tot is not None and tot < s:
            kucuk_toplam.append(s)
        else:
            tam.append(s)
    if kirpilan:
        tavan = max(olc[str(s)]["returned"] for s in kirpilan)
        return "OLCULDU", tavan, f"tavan {tavan}: {kirpilan} istenince en cok {tavan} kayit dondu"
    if tam:
        if reddedilen and min(reddedilen) > max(tam):
            return "OLCULDU", max(tam), f"en buyuk kabul edilen {max(tam)}; {reddedilen} reddedildi"
        ek = f"; reddedilen {reddedilen}" if reddedilen else ""
        return "OLCULDU", None, f"kirpma gorulmedi; en az {max(tam)} kabul ediliyor{ek}"
    if kucuk_toplam:
        return "BELIRSIZ", None, "toplam kayit sayfa boyutundan kucuk; tavan olculemedi"
    if reddedilen:
        return "BELIRSIZ", None, f"tum boyutlar reddedildi ({reddedilen})"
    return "OLCULEMEDI", None, "hicbir sayfa boyutu olculemedi"


class Probe:
    def __init__(self, transport: httpx.AsyncBaseTransport | None, interval: float) -> None:
        # follow_redirects=False: yonlendirmeyi req() kendisi izler, yalniz ayni kurum + https ise. TLS dogrulamasi varsayilan (acik).
        self.http = httpx.AsyncClient(transport=transport, timeout=45.0, headers=TEMEL_BASLIKLAR, follow_redirects=False)
        self.interval = interval
        self.n = 0
        self.report: dict[str, Any] = {}
        self.bolum = "-"
        self.durdurma: dict[str, dict[str, Any]] = {}  # kurum -> ilk durdurma kaydi
        self.fmty_gozlem: list[dict[str, Any]] = []
        self._belge_istekleri: dict[str, dict[str, Any]] = {}  # S1_etag icin E ve H3 istekleri

    async def _sleep(self) -> None:
        if self.interval:
            await asyncio.sleep(self.interval)

    async def req(self, method: str, url: str, *, kimlik: bool = True, headers: dict | None = None, **kw) -> dict[str, Any]:
        out: dict[str, Any] = {"method": method, "url": url}
        kurum = kurum_alani(url)
        if kurum in self.durdurma:  # sunucu "dur" dedi: bu kuruma istek gitmez, sayilmaz, beklenmez
            out.update(status=None, atlandi=True, error=f"atlandi: {kurum} icin probe durduruldu ({self.durdurma[kurum]['sebep']})")
            return out
        h = dict(KIMLIK_BASLIKLARI) if kimlik else {}
        if "json" in kw:
            h["Content-Type"] = JSON_ICERIK
        h.update(headers or {})
        self.n += 1
        t = time.perf_counter()
        try:
            r = await self.http.request(method, url, headers=h, **kw)
            hops: list[dict[str, Any]] = []
            while r.next_request is not None and len(hops) < 3:
                nxt = r.next_request
                hops.append({"status": r.status_code, "konum": str(nxt.url)})
                if nxt.url.scheme != "https" or kurum_alani(nxt.url) != kurum:
                    break  # kurum disina ya da https olmayan adrese gidilmez
                await self._sleep()
                self.n += 1
                r = await self.http.send(nxt)
            out.update(status=r.status_code, ms=round((time.perf_counter() - t) * 1000), bytes=len(r.content),
                       headers={k: v for k, v in r.headers.items() if k.lower() in INTERESTING_HEADERS})
            if hops:
                out["yonlendirme"] = hops
            j = _json_coz(r)
            out["_resp"], out["_json"] = r, j
            self._fmty_kaydet(r.status_code, j)
            sebep = self._durdurma_sebebi(r, j, kurum)
            if sebep:
                self.durdurma[kurum] = {"sebep": sebep, "status": r.status_code, "url": str(r.url), "bolum": self.bolum}
                out["durdurma"] = sebep
        except Exception as e:  # noqa: BLE001
            out.update(status=None, error=f"{type(e).__name__}: {e}")
        await self._sleep()
        return out

    @staticmethod
    def _durdurma_sebebi(r: httpx.Response, j: Any, kurum: str) -> str | None:
        if r.status_code == 429:
            return "429"
        if r.status_code == 403:
            return "403"
        if r.next_request is not None:
            u = r.next_request.url
            return "yonlendirme_dis_host" if (u.scheme != "https" or kurum_alani(u) != kurum) else "yonlendirme_siniri"
        if j is not None and _json_captcha(j):
            return "captcha"
        if _html_mi(r) and CAPTCHA_WIDGET.search(_metin(r)):
            return "captcha"
        return None

    def _fmty_kaydet(self, status: int, j: Any) -> None:
        md = j.get("metadata") if isinstance(j, dict) else None
        if isinstance(md, dict) and len(self.fmty_gozlem) < 500:
            fmte = md.get("FMTE")
            self.fmty_gozlem.append({"bolum": self.bolum, "status": status, "FMTY": md.get("FMTY"),
                                     "FMTE": str(fmte)[:200] if fmte is not None else None})

    def _fmty_ozeti(self) -> list[dict[str, Any]]:
        say = Counter((g["status"], g["FMTY"], g["FMTE"]) for g in self.fmty_gozlem)
        return [{"status": s, "FMTY": f, "FMTE": e, "adet": n} for (s, f, e), n in say.most_common()]

    @staticmethod
    def clean(o: dict) -> dict:
        return {k: v for k, v in o.items() if not k.startswith("_")}

    @staticmethod
    def _data(o: dict) -> dict | None:
        """200 + JSON nesne ise `data` (yoksa {}); aksi halde None."""
        j = o.get("_json")
        if o.get("status") != 200 or not isinstance(j, dict):
            return None
        d = j.get("data")
        return d if isinstance(d, dict) else {}

    def search_payload(self, phrase, types=("YARGITAYKARARI",), birim=None, start=None, end=None, page=1):
        d = {"pageSize": 10, "pageNumber": page, "itemTypeList": list(types), "phrase": phrase,
             "kararTarihiStart": start, "kararTarihiEnd": end, "sortFields": ["KARAR_TARIHI"], "sortDirection": "desc"}
        if birim:
            d["birimAdi"] = birim
        return {"data": d, "applicationName": "UyapMevzuat", "paging": True}

    async def search(self, **kw) -> tuple[dict, list[dict]]:
        o = await self.req("POST", EMSAL_ARA, json=self.search_payload(**kw))
        d = self._data(o)
        items = (d.get("emsalKararList") or []) if d is not None else []
        return o, items if isinstance(items, list) else []

    # ------------------------------------------------------------------ bolumler
    async def part_a(self):
        o, items = await self.search(phrase=ARAMA_IFADESI)
        j = o.get("_json")
        info: dict[str, Any] = {"request": self.clean(o), "item_count": len(items)}
        if o.get("status") == 200 and isinstance(j, dict):
            d = j.get("data") if isinstance(j.get("data"), dict) else {}
            info["top_level_keys"] = list(j.keys())
            info["data_keys"] = list(d.keys())
            info["total"] = d.get("total")
            info["metadata"] = j.get("metadata")
            if items:
                info["first_item_keys"] = sorted(items[0].keys())
                info["first_item"] = {k: items[0].get(k) for k in ("documentId", "itemType", "birimAdi", "esasNo", "kararNo",
                                                                    "esasNoYil", "esasNoSira", "kararNoYil", "kararNoSira",
                                                                    "kararTarihi", "kararTarihiStr", "kesinlesmeDurumu")}
        self.report["A_search_basic"] = info
        return items

    async def part_b(self):
        o, items = await self.search(phrase=ARAMA_IFADESI, start="2024-01-01T00:00:00.000Z", end="2024-12-31T23:59:59.999Z")
        yrs = [str(i.get("kararTarihi", ""))[:4] for i in items]
        self.report["B_date_filter"] = {"request": self.clean(o), "years_returned": yrs,
                                        "honored": bool(yrs) and all(y == "2024" for y in yrs),
                                        "note": "honored=false -> upstream tarih filtresini yok sayiyor; istemci tarafi filtre sart."}

    async def part_c(self, first: list[dict]):
        res: dict[str, Any] = {}
        if first:
            it = first[0]
            esas = it.get("esasNo") or f"{it.get('esasNoYil')}/{it.get('esasNoSira')}"
            for label, phrase in (("quoted", f'"{esas}"'), ("bare", esas)):
                o, items = await self.search(phrase=phrase)
                hit = any((i.get("esasNo") or f"{i.get('esasNoYil')}/{i.get('esasNoSira')}") == esas for i in items)
                res[label] = {"phrase": phrase, "request": self.clean(o), "returned": len(items), "target_in_results": hit}
            res["interpretation"] = ("target_in_results=true -> esas no ile arama calisiyor (kunyeden bulma guvenilir). "
                                     "false -> ictihat_dogrula kunye-modu icin baska yol (belge metninde 'Esas No' tarama) gerekir.")
        self.report["C_number_search"] = res

    async def part_d(self):
        o, items = await self.search(phrase=ARAMA_IFADESI, birim="9. Hukuk Dairesi")
        names = sorted({i.get("birimAdi") for i in items})
        dates = [str(i.get("kararTarihi", ""))[:10] for i in items]
        self.report["D_birim_and_sort"] = {"request": self.clean(o), "birim_values": names,
                                           "birim_filter_honored": names == ["9. Hukuk Dairesi"] if items else None,
                                           "dates": dates, "sorted_desc": dates == sorted(dates, reverse=True)}

    async def part_e(self, first: list[dict]):
        res: dict[str, Any] = {}
        if first:
            did = first[0]["documentId"]
            url = BEDESTEN + "/emsal-karar/getDocumentContent"
            body = {"data": {"documentId": did}, "applicationName": "UyapMevzuat"}
            o = await self.req("POST", url, json=body)
            res["request"] = self.clean(o)
            d = self._data(o)
            if d is not None:
                self._belge_istekleri["emsal"] = {"url": url, "json": body, "headers": o.get("headers") or {}}
                res["mimeType"] = d.get("mimeType")
                res["version"] = d.get("version")
                try:
                    raw = base64.b64decode(d.get("content") or "")
                    res["decoded_bytes"] = len(raw)
                    head = raw[:2000].decode("utf-8", errors="replace")
                    m = re.search(r"charset=([\w-]+)", head, re.I)
                    res["meta_charset_declared"] = m.group(1) if m else None
                    try:
                        raw.decode("utf-8")
                        res["utf8_strict_ok"] = True
                    except UnicodeDecodeError:
                        res["utf8_strict_ok"] = False
                    res["head_sample"] = head[:300]
                except Exception as e:  # noqa: BLE001
                    res["decode_error"] = str(e)
        self.report["E_document"] = res

    async def part_f(self):
        res: dict[str, Any] = {"site": None, "script_hits": [], "bedesten_candidates": []}
        o = await self.req("GET", MEVZUAT_SITE, headers={"Accept": "text/html"})
        res["site"] = self.clean(o)
        r = o.get("_resp")
        scripts: list[str] = []
        if r is not None and r.status_code == 200:
            scripts = re.findall(r'<script[^>]+src="([^"]+)"', r.text)
        found: dict[str, int] = {}
        for src in scripts[:8]:
            url = httpx.URL(MEVZUAT_SITE).join(src)
            if "adalet.gov.tr" not in str(url):
                continue
            so = await self.req("GET", str(url), headers={"Accept": "*/*"})
            rr = so.get("_resp")
            if rr is None or rr.status_code != 200 or len(rr.content) > 6_000_000:
                continue
            txt = rr.text
            for m in re.finditer(r"""["'`](https?://[^"'`\s]*adalet\.gov\.tr[^"'`\s]*)["'`]""", txt):
                found[m.group(1)] = found.get(m.group(1), 0) + 1
            for m in re.finditer(r"""["'`](/[A-Za-z0-9_\-]{2,40}(?:/[A-Za-z0-9_\-]{2,40}){0,3})["'`]""", txt):
                p = m.group(1)
                if KEYWORDS.search(p):
                    found[p] = found.get(p, 0) + 1
        res["script_hits"] = sorted(found, key=lambda k: -found[k])[:120]
        for path in MEVZUAT_CANDIDATES:
            o = await self.req("POST", BEDESTEN + path, json={"data": {}, "applicationName": "UyapMevzuat"})
            res["bedesten_candidates"].append({"path": path, "status": o.get("status"), "error": o.get("error"),
                                               "maybe_exists": (o.get("status") not in (None, 404))})
        self.report["F_mevzuat_discovery"] = res

    async def _sayfa_olc(self, size: int) -> dict[str, Any]:
        """Emsal arama sayfa boyutu olcumu (yalniz kunye doner; metin donmez). H1 ve S1_sayfa_boyutu ortak kullanir."""
        payload = self.search_payload(phrase=ARAMA_IFADESI)
        payload["data"]["pageSize"] = size
        o = await self.req("POST", EMSAL_ARA, json=payload)
        d = self._data(o)
        n = total = None
        if d is not None:
            lst = d.get("emsalKararList") or []
            n, total = (len(lst) if isinstance(lst, list) else None), d.get("total")
        return {"status": o.get("status"), "returned": n, "total": total}

    async def part_h(self, first: list[dict]):
        """Toplu cekme: (1) sayfa boyutu tavani, (2) mevzuat listesi + tam metin tek istekte, (3) coklu kimlik.
        Her istek tek ve kucuk; kasitli olarak hizli degil. Sonuclar hipotez dogrulamasidir.
        (Eski H5 basliksiz istek kaldirildi: S1_kimlik durust UA ile olcer ve `minimal_headers` anahtarini doldurur.)"""
        res: dict[str, Any] = {"emsal_page_size": {}, "mevzuat_list": None, "mevzuat_content": None, "emsal_multi_id": []}
        # H1: emsal arama sayfa boyutu
        for size in (100, 500):
            res["emsal_page_size"][str(size)] = await self._sayfa_olc(size)
        # H2: mevzuat listesi
        body = {"data": {"pageSize": 20, "pageNumber": 1, "mevzuatTurList": ["KANUN"]}, "applicationName": "UyapMevzuat", "paging": True}
        o = await self.req("POST", MEVZUAT_API + "/searchDocuments", json=body)
        lst: list[dict] = []
        info: dict[str, Any] = {"request": self.clean(o)}
        d = self._data(o)
        if d is not None:
            lst = [x for x in (d.get("mevzuatList") or []) if isinstance(x, dict)]
            info.update(total=d.get("total"), returned=len(lst), item_keys=sorted(lst[0].keys()) if lst else [])
            info["sample"] = [{k: it.get(k) for k in ("mevzuatId", "mevzuatNo", "mevzuatAdi")} for it in lst[:3]]
        res["mevzuat_list"] = info
        # H3: ilk mevzuatin tam metni TEK istekte mi?
        if lst and lst[0].get("mevzuatId") is not None:
            url = MEVZUAT_API + "/getDocumentContent"
            body = {"data": {"id": lst[0]["mevzuatId"], "documentType": "MEVZUAT"}, "applicationName": "UyapMevzuat"}
            o = await self.req("POST", url, json=body)
            c: dict[str, Any] = {"request": self.clean(o)}
            d = self._data(o)
            if d is not None:
                self._belge_istekleri["mevzuat"] = {"url": url, "json": body, "headers": o.get("headers") or {}}
                c["data_keys"] = sorted(d.keys())
                try:
                    raw = base64.b64decode(d.get("content") or "")
                    c.update(mimeType=d.get("mimeType"), decoded_bytes=len(raw), head_sample=raw[:300].decode("utf-8", errors="replace"),
                             has_madde_marker=bool(re.search(rb"MADDE\s+1", raw)))
                except Exception as e:  # noqa: BLE001
                    c["decode_error"] = str(e)
            res["mevzuat_content"] = c
        # H4: birden cok kimlikle belge cekme (HIPOTEZ: buyuk olasilikla yok; 2 kucuk istek)
        ids = [it["documentId"] for it in first[:2] if it.get("documentId")]
        if len(ids) == 2:
            for key in ("documentId", "documentIds"):
                o = await self.req("POST", BEDESTEN + "/emsal-karar/getDocumentContent",
                                   json={"data": {key: ids}, "applicationName": "UyapMevzuat"})
                r = o.get("_resp")
                res["emsal_multi_id"].append({"field": key, "status": o.get("status"),
                                              "body_head": (r.text[:200] if r is not None else o.get("error"))})
        # H5: basliksiz istek artik S1_kimlik'te (durust UA, kimlik basliklari ve applicationName gercekten yok). Anahtar korunur.
        res["minimal_headers"] = {"status": None, "not": "S1_kimlik bolumunde olculur (durust UA tek basina; ayri istek yok)"}
        self.report["H_bulk"] = res

    async def part_g2(self):
        """--burst ile: mevzuat ucunda 1.1 sn aralikli 10 istek (ucuncu taraf kaynak 1/sn'nin sorunsuz oldugunu soyluyor)."""
        res: dict[str, Any] = {"interval_s": 1.1, "statuses": [], "first_429_at": None}
        old, self.interval = self.interval, (1.1 if self.interval else 0)
        body = {"data": {"pageSize": 20, "pageNumber": 1, "mevzuatTurList": ["KANUN"]}, "applicationName": "UyapMevzuat", "paging": True}
        for i in range(1, 11):
            o = await self.req("POST", MEVZUAT_API + "/searchDocuments", json=body)
            if o.get("atlandi"):
                res["atlandi"] = True
                break
            res["statuses"].append(o.get("status"))
            if o.get("status") == 429:
                res["first_429_at"] = i
                break
        self.interval = old
        self.report["G2_mevzuat_1_1s"] = res

    async def part_g(self):
        res: dict[str, Any] = {"sent": 0, "first_429_at": None, "retry_after": None, "statuses": []}
        t0 = time.perf_counter()
        old, self.interval = self.interval, 0
        for i in range(1, 16):
            o, _ = await self.search(phrase='"hukuk"', page=1)
            if o.get("atlandi"):
                res["atlandi"] = True
                break
            res["sent"] = i
            res["statuses"].append(o.get("status"))
            if o.get("status") == 429:
                res["first_429_at"] = i
                res["retry_after"] = o.get("headers", {}).get("retry-after")
                break
        res["elapsed_s"] = round(time.perf_counter() - t0, 1)
        self.interval = old
        self.report["G_burst"] = res

    # ------------------------------------------------------------------ S1: dogrulanmamis hipotezler (risk 8 a-h)
    @staticmethod
    def _bolum_basi(iddia: str, kaynak: str) -> dict[str, Any]:
        return {"hipotez": HIPOTEZ, "iddia": iddia, "kaynak": kaynak}

    def _kaydet(self, anahtar: str, res: dict[str, Any], hukum: str, aciklama: str) -> dict[str, Any]:
        res["hukum"], res["aciklama"] = hukum, aciklama
        self.report[anahtar] = res
        return res

    def _kimlik_olcumu(self, o: dict) -> dict[str, Any]:
        j = o.get("_json")
        d = self._data(o)
        lst = d.get("emsalKararList") if d is not None else None
        md = j.get("metadata") if isinstance(j, dict) else None
        return {"status": o.get("status"), "bytes": o.get("bytes"), "content_type": (o.get("headers") or {}).get("content-type"),
                "json_ok": j is not None, "top_level_keys": list(j.keys()) if isinstance(j, dict) else None,
                "data_keys": sorted(d.keys()) if d else None, "item_count": len(lst) if isinstance(lst, list) else None,
                "total": d.get("total") if d else None, "FMTY": md.get("FMTY") if isinstance(md, dict) else None,
                "calisti": isinstance(lst, list), "durdurma": o.get("durdurma"), "error": o.get("error")}

    async def part_s1_kimlik(self):
        """15.4: (2) durust UA + Origin/Referer/AdaletApplicationName ONCE, (1) durust UA tek basina SONRA, ayni govdeyle.
        Tek basina varyanti 403/429 alirsa kurum durur; yeniden deneme yok, tarayici taklidi yok."""
        res = self._bolum_basi(
            "Bedesten, Origin/Referer/AdaletApplicationName basliklari ve govdede applicationName olmadan durust UA ile calisir",
            "AYD/MEV depo beyani (DEPO-INCELEME C1, DEPO-INCELEME-2 C12); YMC, TLM ve MUT bu basliklari gonderir")
        res["ua"] = DURUST_UA
        o2 = await self.req("POST", EMSAL_ARA, json=self.search_payload(phrase=ARAMA_IFADESI), kimlik=True)
        minimal = self.search_payload(phrase=ARAMA_IFADESI)
        minimal.pop("applicationName", None)
        o1 = await self.req("POST", EMSAL_ARA, json=minimal, kimlik=False)
        arti, tek = self._kimlik_olcumu(o2), self._kimlik_olcumu(o1)
        res["durust_ua_arti_kimlik"], res["durust_ua_tek_basina"] = arti, tek
        hb = self.report.get("H_bulk")
        if isinstance(hb, dict):  # geriye uyum: H_bulk.minimal_headers
            hb["minimal_headers"] = {"status": tek["status"], "bytes": tek["bytes"], "json_ok": tek["json_ok"],
                                     "not": "S1_kimlik.durust_ua_tek_basina olcumu"}
        if tek["calisti"]:
            res["onerilen"] = "durust_ua_tek_basina"
            return self._kaydet("S1_kimlik", res, "DESTEKLENDI", "durust UA tek basina calisiyor; en az kosullu kimlik bu")
        if arti["calisti"]:
            res["onerilen"] = "durust_ua_arti_kimlik"
            return self._kaydet("S1_kimlik", res, "DESTEKLENMEDI",
                                f"durust UA tek basina HTTP {tek['status']}; Origin/Referer/applicationName ile calisiyor")
        res["onerilen"] = None
        if arti["status"] is None and tek["status"] is None:
            return self._kaydet("S1_kimlik", res, "OLCULEMEDI", "iki varyant da gonderilemedi (kurum durduruldu ya da ag hatasi)")
        return self._kaydet("S1_kimlik", res, "BELIRSIZ",
                            f"durust UA ile iki varyant da calismadi (HTTP {arti['status']} / {tek['status']}); "
                            "mevcut gonderim surer, risk yazili kalir")

    @staticmethod
    def _filtre_durumu(items: list | None, total: Any, hedef: dict, a_total: Any) -> str:
        if items is None:
            return "hata"
        if not items:
            return "bos"
        uyan = all(isinstance(i, dict) and all(str(i.get(k)) == str(hedef.get(k)) for k in NUMARA_ALANLARI) for i in items)
        t, at = _sayi(total), _sayi(a_total)
        daraldi = t is None or at is None or t < at
        return "filtre_uygulandi" if uyan and daraldi else "filtre_yok_sayildi"

    async def part_s1_numara_tipi(self, first: list[dict]):
        res = self._bolum_basi(
            "Esas/karar yil-sira alanlari DIZE gonderilince sunucu filtreler; sayi gonderilince eslesmez",
            "MUT depo beyani (DEPO-INCELEME-2 bolum 4 madde 1, bolum 7 madde 1); sunucu tarafi filtre: UMT (DEPO-INCELEME S8, C5)")
        res["tarih_filtresi_B"] = (self.report.get("B_date_filter") or {}).get("honored")
        hedef = first[0] if first else None
        if not hedef or any(hedef.get(k) in (None, "") for k in NUMARA_ALANLARI):
            return self._kaydet("S1_numara_tipi", res, "OLCULEMEDI", "hedef karar yok (A bos) ya da esas/karar alanlari eksik")
        res["hedef"] = {"documentId": hedef.get("documentId"), **{k: hedef.get(k) for k in NUMARA_ALANLARI}}
        a_total = (self.report.get("A_search_basic") or {}).get("total")
        for etiket, cevir in (("dize", lambda v: str(v).strip()), ("sayi", _sayi)):
            degerler = {k: cevir(hedef.get(k)) for k in NUMARA_ALANLARI}
            if any(v is None for v in degerler.values()):
                res[etiket] = {"durum": "gonderilmedi", "neden": "alan sayiya cevrilemedi (bilesik numara)"}
                continue
            payload = self.search_payload(phrase=ARAMA_IFADESI)
            payload["data"].update(degerler)
            o = await self.req("POST", EMSAL_ARA, json=payload)
            d = self._data(o)
            items = (d.get("emsalKararList") or []) if d is not None else None
            items = items if isinstance(items, list) or items is None else []
            res[etiket] = {"gonderilen": degerler, "request": self.clean(o), "returned": len(items) if items is not None else None,
                           "total": d.get("total") if d else None,
                           "hedef_var": any(isinstance(i, dict) and i.get("documentId") == hedef.get("documentId") for i in items or []),
                           "durum": self._filtre_durumu(items, d.get("total") if d else None, hedef, a_total)}
        ds, ss = res["dize"]["durum"], res["sayi"]["durum"]
        tarih = f"; tarih filtresi (B): {res['tarih_filtresi_B']}"
        if ds == "filtre_uygulandi" and ss == "gonderilmedi":
            return self._kaydet("S1_numara_tipi", res, "BELIRSIZ", "dize ile sunucu filtresi calisiyor; sayi varyanti gonderilemedi" + tarih)
        if ds == "filtre_uygulandi" and ss != "filtre_uygulandi":
            return self._kaydet("S1_numara_tipi", res, "DESTEKLENDI", f"dize ile sunucu filtresi calisiyor, sayi ile calismiyor ({ss})" + tarih)
        if ds == ss == "filtre_uygulandi":
            return self._kaydet("S1_numara_tipi", res, "DESTEKLENMEDI", "sunucu esas/karar filtresi calisiyor ama tip fark etmiyor" + tarih)
        if ss == "filtre_uygulandi":
            return self._kaydet("S1_numara_tipi", res, "DESTEKLENMEDI", "yalniz sayi ile filtre calisiyor" + tarih)
        if ds == ss == "filtre_yok_sayildi":
            return self._kaydet("S1_numara_tipi", res, "DESTEKLENMEDI", "sunucu esas/karar alanlarini yok sayiyor (dize ve sayi)" + tarih)
        if all((res[x].get("request") or {}).get("status") is None for x in ("dize", "sayi")):
            return self._kaydet("S1_numara_tipi", res, "OLCULEMEDI", "istekler gonderilemedi (kurum durduruldu ya da ag hatasi)")
        return self._kaydet("S1_numara_tipi", res, "BELIRSIZ", f"dize={ds}, sayi={ss}" + tarih)

    async def part_s1_fmty(self):
        res = self._bolum_basi(
            "Bedesten hatayi HTTP 200 icinde metadata.FMTY (ve FMTE) ile bildirir; basari FMTY=SUCCESS",
            "MUT ve YKA depo beyani (DEPO-INCELEME-2 bolum 4 madde 2, bolum 7 madde 5); CIC (DEPO-INCELEME R6, C3)")
        md = (self.report.get("A_search_basic") or {}).get("metadata")
        md = md if isinstance(md, dict) else {}
        res["normal"] = {"kaynak": "A_search_basic", "FMTY": md.get("FMTY"), "FMTE": md.get("FMTE")}
        govdeler = {"bos_data": {"data": {}, "applicationName": "UyapMevzuat", "paging": True},
                    "gecersiz_tur": self.search_payload(phrase=ARAMA_IFADESI, types=("GECERSIZ_TUR_PROBE",))}
        bozuk: dict[str, dict[str, Any]] = {}
        for etiket, body in govdeler.items():  # her biri TEK istek; tekrar yok
            o = await self.req("POST", EMSAL_ARA, json=body)
            j = o.get("_json")
            m = j.get("metadata") if isinstance(j, dict) else None
            m = m if isinstance(m, dict) else {}
            bozuk[etiket] = {"status": o.get("status"), "json_ok": j is not None,
                             "data_null": isinstance(j, dict) and j.get("data") is None, "FMTY": m.get("FMTY"),
                             "FMTE": str(m["FMTE"])[:200] if m.get("FMTE") is not None else None, "error": o.get("error")}
        res["bozuk"] = bozuk
        res["gozlem_ozeti"] = self._fmty_ozeti()  # run() sonunda tum kosuyla yenilenir
        normal = res["normal"]["FMTY"]
        if normal is None and all(x["status"] is None for x in bozuk.values()):
            return self._kaydet("S1_fmty", res, "OLCULEMEDI", "normal FMTY gorulmedi ve bozuk istekler gonderilemedi")
        hatali = [f"{k} FMTY={v['FMTY']}" for k, v in bozuk.items() if v["status"] == 200 and v["FMTY"] is not None and v["FMTY"] != normal]
        if normal is not None and hatali:
            return self._kaydet("S1_fmty", res, "DESTEKLENDI", f"HTTP 200 icinde hata isareti ({', '.join(hatali)}; normal FMTY={normal})")
        kodlar = [x["status"] for x in bozuk.values() if x["status"] is not None]
        if kodlar and all(k >= 400 for k in kodlar):
            return self._kaydet("S1_fmty", res, "DESTEKLENMEDI", f"bozuk istekler HTTP {kodlar} ile donuyor; FMTY hata yolu gorulmedi")
        ozet = ", ".join(f"{k} HTTP {v['status']} FMTY={v['FMTY']}" for k, v in bozuk.items())
        return self._kaydet("S1_fmty", res, "BELIRSIZ", f"normal FMTY={normal}; bozuk: {ozet}")

    async def part_s1_sayfa_boyutu(self):
        res = self._bolum_basi(
            "Bedesten emsal aramasinda pageSize tavani var (iddialar celisik: sabit 10 / 50'ye kadar / 5)",
            "YMC, AYD, TLM, UMT depo beyanlari (DEPO-INCELEME C2, V3; DEPO-INCELEME-2 bolum 4 madde 3, C18)")
        olc: dict[str, dict[str, Any]] = {}
        for size in (10, 50):
            olc[str(size)] = await self._sayfa_olc(size)
        for k, v in ((self.report.get("H_bulk") or {}).get("emsal_page_size") or {}).items():  # 100/500 tekrar istenmez
            olc[k] = dict(v, kaynak="H_bulk")
        res["olcumler"] = dict(sorted(olc.items(), key=lambda kv: int(kv[0])))
        hukum, tavan, aciklama = _tavan_hukmu(res["olcumler"])
        res["tavan"] = tavan
        return self._kaydet("S1_sayfa_boyutu", res, hukum, aciklama)

    async def part_s1_tirnak(self):
        res = self._bolum_basi(
            "Tirnakli ifade sunucuda tam ifade (kelime sirasina duyarli) eslesmesi verir; tirnak tek basina Boolean degil",
            "YMC regresyon beyani (DEPO-INCELEME-2 bolum 4 madde 9); AYD sorgu ayristirma (DEPO-INCELEME S1)")
        res["tirnakli"] = {"phrase": ARAMA_IFADESI, "total": (self.report.get("A_search_basic") or {}).get("total"),
                           "kaynak": "A_search_basic"}
        for etiket, ifade in (("tirnaksiz", "kıdem tazminatı"), ("tirnakli_ters_sira", '"tazminatı kıdem"')):
            o, _ = await self.search(phrase=ifade)
            d = self._data(o)
            res[etiket] = {"phrase": ifade, "status": o.get("status"), "total": d.get("total") if d else None}
        q, u, r = (_sayi(res[x]["total"]) for x in ("tirnakli", "tirnaksiz", "tirnakli_ters_sira"))
        ozet = f"tirnakli={q}, tirnaksiz={u}, ters sirali tirnakli={r}"
        if q is None or u is None or r is None:
            return self._kaydet("S1_tirnak", res, "OLCULEMEDI", f"toplamlar eksik ({ozet})")
        if r < q <= u:
            return self._kaydet("S1_tirnak", res, "DESTEKLENDI", f"kelime sirasi onemli, tirnaksiz daha genis ({ozet})")
        if q == u == r:
            return self._kaydet("S1_tirnak", res, "DESTEKLENMEDI", f"tirnak ve kelime sirasi toplami degistirmiyor ({ozet})")
        return self._kaydet("S1_tirnak", res, "BELIRSIZ", ozet)

    async def part_s1_mevzuat_tur(self):
        res = self._bolum_basi(
            "Mevzuat tur listesinde MULGA var; mevzuat kayitlarinda mukerrer alani var",
            "MUT depo beyani (DEPO-INCELEME-2 bolum 4 madde 4, bolum 7 madde 5); celiski C16 (CIC: mulga yok)")
        o = await self.req("POST", MEVZUAT_API + "/mevzuatTypes", json={"data": {}, "applicationName": "UyapMevzuat"})
        j = o.get("_json")
        kok = (j.get("data", j) if isinstance(j, dict) else j) if (o.get("status") == 200 and j is not None) else None
        kodlar = sorted(_tur_kodlari(kok))[:80] if kok is not None else None
        res["tur_listesi"] = {"request": self.clean(o), "kodlar": kodlar}
        body = {"data": {"pageSize": 5, "pageNumber": 1, "mevzuatTurList": ["MULGA"]}, "applicationName": "UyapMevzuat", "paging": True}
        o2 = await self.req("POST", MEVZUAT_API + "/searchDocuments", json=body)
        d2 = self._data(o2)
        lst = [x for x in (d2.get("mevzuatList") or []) if isinstance(x, dict)] if d2 is not None else []
        turler = sorted({t for t in map(_tur_adi, lst) if t})
        ids = [x.get("mevzuatId") for x in lst]
        res["mulga_aramasi"] = {"request": self.clean(o2), "total": d2.get("total") if d2 else None,
                                "returned": len(lst) if d2 is not None else None, "item_keys": sorted(lst[0].keys()) if lst else [],
                                "tur_degerleri": turler, "ids": ids}
        # mukerrer: yalniz alan ADLARINDA aranir (liste ve belge ust alanlari); madde duzeyi bu probe'da yok
        h = self.report.get("H_bulk") or {}
        yollar: set[str] = set()
        if kok is not None:
            _anahtar_yollari(kok, "mukerrer", "mevzuatTypes", yollar)
        if d2 is not None:
            _anahtar_yollari(d2, "mukerrer", "mulga_aramasi.data", yollar)
        for alan, liste in (("mevzuat_list", "item_keys"), ("mevzuat_content", "data_keys")):
            for k in (h.get(alan) or {}).get(liste) or []:
                if "mukerrer" in str(k).lower():
                    yollar.add(f"H_bulk.{alan}.{k}")
        res["mukerrer_alanlari"] = sorted(yollar)
        gozlenen = kok is not None or d2 is not None or bool((h.get("mevzuat_list") or {}).get("item_keys"))
        if yollar:
            res["mukerrer_hukum"], res["mukerrer_aciklama"] = "DESTEKLENDI", "mukerrer alani goruldu: " + ", ".join(sorted(yollar)[:5])
        elif gozlenen:
            res["mukerrer_hukum"], res["mukerrer_aciklama"] = ("BELIRSIZ", "liste ve belge ust alanlarinda mukerrer gorulmedi; "
                                                                           "madde duzeyi bu probe'da olculmedi")
        else:
            res["mukerrer_hukum"], res["mukerrer_aciklama"] = "OLCULEMEDI", "mevzuat yaniti alinamadi"
        kanun_ids = [x.get("mevzuatId") for x in (h.get("mevzuat_list") or {}).get("sample") or []]
        st1, st2 = o.get("status"), o2.get("status")
        if kok is not None and _mulga_metinde(kok):
            return self._kaydet("S1_mevzuat_tur", res, "DESTEKLENDI", "tur listesinde MULGA var")
        if lst and turler and all(_mulga_mi(t) for t in turler):
            return self._kaydet("S1_mevzuat_tur", res, "DESTEKLENDI", "MULGA aramasi yalniz MULGA turunde kayit dondurdu")
        if st1 is None and st2 is None:
            return self._kaydet("S1_mevzuat_tur", res, "OLCULEMEDI", "istekler gonderilemedi (kurum durduruldu ya da ag hatasi)")
        if kodlar:
            return self._kaydet("S1_mevzuat_tur", res, "DESTEKLENMEDI",
                                f"tur listesinde MULGA yok ({len(kodlar)} kod); MULGA aramasi HTTP {st2}, {len(lst)} kayit")
        if lst and not turler and kanun_ids and ids[:len(kanun_ids)] == kanun_ids:
            return self._kaydet("S1_mevzuat_tur", res, "BELIRSIZ",
                                "MULGA aramasi KANUN listesiyle ayni kayitlari dondu (tur filtresi yok sayilmis olabilir)")
        return self._kaydet("S1_mevzuat_tur", res, "BELIRSIZ",
                            f"tur listesi alinamadi (HTTP {st1}); MULGA aramasi HTTP {st2}, {len(lst)} kayit, tur alani {turler or 'yok'}")

    async def part_s1_etag(self):
        res = self._bolum_basi(
            "Belge icerigi (ozellikle mevzuat) ETag/Last-Modified verir; If-None-Match / If-Modified-Since ile 304 doner",
            "MUT depo beyani (DEPO-INCELEME-2 bolum 4 madde 5, bolum 7 madde 5)")
        olculen = dogrulayici = False
        for ad in ("emsal", "mevzuat"):  # E ve H3'un AYNI istegi; dogrulayici yoksa istek atilmaz
            b = self._belge_istekleri.get(ad)
            if not b:
                res[ad] = None
                continue
            olculen = True
            e: dict[str, Any] = {"etag": b["headers"].get("etag"), "last_modified": b["headers"].get("last-modified"), "kosullu": None}
            kh = {}
            if e["etag"]:
                kh["If-None-Match"] = e["etag"]
            if e["last_modified"]:
                kh["If-Modified-Since"] = e["last_modified"]
            if kh:
                dogrulayici = True
                o = await self.req("POST", b["url"], json=b["json"], headers=kh)
                e["kosullu"] = {"status": o.get("status"), "bytes": o.get("bytes"), "headers": o.get("headers"), "error": o.get("error")}
            res[ad] = e
        kos = {ad: res[ad]["kosullu"] for ad in ("emsal", "mevzuat") if res.get(ad) and res[ad]["kosullu"]}
        if any(k["status"] == 304 for k in kos.values()):
            return self._kaydet("S1_etag", res, "DESTEKLENDI",
                                "kosullu istekte 304 dondu: " + ", ".join(ad for ad, k in kos.items() if k["status"] == 304))
        if not olculen:
            return self._kaydet("S1_etag", res, "OLCULEMEDI", "belge icerigi alinamadi (E ve H3 yok)")
        if not dogrulayici:
            return self._kaydet("S1_etag", res, "DESTEKLENMEDI", "belge yanitlarinda ETag/Last-Modified basligi yok")
        if any(k["status"] == 200 for k in kos.values()):
            return self._kaydet("S1_etag", res, "DESTEKLENMEDI", "dogrulayici var ama kosullu istek 200 dondu (304 yok)")
        return self._kaydet("S1_etag", res, "BELIRSIZ", "kosullu istek HTTP " + ", ".join(f"{ad}={k['status']}" for ad, k in kos.items()))

    @staticmethod
    def _robots_izin(o: dict) -> bool:
        """robots.txt kok yola izin veriyor mu. Yoksa (404/410) izinli; okunamazsa (5xx, ag, 401/403/429) izinsiz say."""
        st = o.get("status")
        if st in (404, 410):
            return True
        if st != 200 or o.get("_resp") is None:
            return False
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(_metin(o["_resp"], 100_000).splitlines())
        return rp.can_fetch(DURUST_UA, YARGITAY_PORTAL + "/")

    def _sayfa_yapisi(self, o: dict) -> dict[str, Any]:
        r = o.get("_resp")
        out: dict[str, Any] = {"request": self.clean(o)}
        if r is None:
            return out
        out["content_type"] = r.headers.get("content-type")
        out["son_url"] = str(r.url)
        if _html_mi(r):
            t = _metin(r)
            m = re.search(r"<title[^>]*>(.*?)</title>", t, re.I | re.S)
            out.update(captcha_widget_var=bool(CAPTCHA_WIDGET.search(t)), captcha_betigi_var=bool(CAPTCHA_BETIK.search(t)),
                       form_var=bool(re.search(r"<form\b", t, re.I)), script_sayisi=len(re.findall(r"<script\b", t, re.I)),
                       baslik=m.group(1).strip()[:120] if m else None)
        return out

    async def part_s1_portal(self):
        """Yalniz kesif: robots.txt ve (izinliyse) ana sayfa. Form gonderimi, API cagrisi, kazima YOK; kimlik basliklari gonderilmez."""
        res = self._bolum_basi(
            "Yeni Yargitay portali (karararama.yargitay.gov.tr) erisilebilir ve kendi parametreleriyle arama sunar",
            "TLM depo beyani (DEPO-INCELEME-2 bolum 4 madde 7, bolum 7 madde 4); UMT 403 beyani (DEPO-INCELEME C9)")
        res["kapsam"] = "yalniz robots.txt ve ana sayfa GET; form gonderimi, API cagrisi, kazima yok; TLS dogrulamasi acik"
        o = await self.req("GET", YARGITAY_PORTAL + "/robots.txt", kimlik=False, headers={"Accept": "text/plain"})
        izin = self._robots_izin(o)
        res["robots"] = {"request": self.clean(o), "izin_kok": izin}
        res["ana_sayfa"] = None
        o2: dict[str, Any] = {}
        if izin:
            o2 = await self.req("GET", YARGITAY_PORTAL + "/", kimlik=False, headers={"Accept": "text/html"})
            res["ana_sayfa"] = self._sayfa_yapisi(o2)
        hatalar = [x for x in (o.get("error"), o2.get("error")) if x]
        res["tls_hatasi"] = any("SSL" in x.upper() or "CERTIFICATE" in x.upper() for x in hatalar)
        a = res["ana_sayfa"]
        if res["tls_hatasi"]:
            return self._kaydet("S1_portal", res, "OLCULEMEDI", "TLS dogrulamasi basarisiz; dogrulama kapatilmaz, kaynak erisilemedi sayilir")
        if a is None and o.get("status") is None:
            return self._kaydet("S1_portal", res, "OLCULEMEDI", "robots.txt alinamadi (ag hatasi ya da durdurma); ana sayfa istenmedi")
        if a is None:
            return self._kaydet("S1_portal", res, "BELIRSIZ",
                                f"robots.txt HTTP {o.get('status')}; kok yol izinli degil, ana sayfa istenmedi; parametre iddiasi olculmedi")
        if a["request"].get("status") is None:
            return self._kaydet("S1_portal", res, "OLCULEMEDI", "ana sayfa alinamadi (ag hatasi ya da durdurma)")
        widget = "var" if a.get("captcha_widget_var") else "yok"
        return self._kaydet("S1_portal", res, "BELIRSIZ",
                            f"ana sayfa HTTP {a['request']['status']} ({a.get('content_type')}); captcha widget {widget}; "
                            "parametre iddiasi bilerek olculmedi (form ve API cagrisi yok)")

    async def _bolum(self, ad: str, fn, *a):
        self.bolum = ad
        return await fn(*a)

    async def run(self, burst: bool) -> dict:
        self.report["meta"] = {"python": sys.version.split()[0], "httpx": httpx.__version__, "platform": platform.platform(),
                               "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "interval_s": self.interval,
                               "probe_surum": SURUM, "ua": DURUST_UA}
        first = await self._bolum("A_search_basic", self.part_a)
        await self._bolum("B_date_filter", self.part_b)
        await self._bolum("C_number_search", self.part_c, first)
        await self._bolum("D_birim_and_sort", self.part_d)
        await self._bolum("E_document", self.part_e, first)
        await self._bolum("F_mevzuat_discovery", self.part_f)
        await self._bolum("H_bulk", self.part_h, first)
        await self._bolum("S1_numara_tipi", self.part_s1_numara_tipi, first)
        await self._bolum("S1_fmty", self.part_s1_fmty)
        await self._bolum("S1_sayfa_boyutu", self.part_s1_sayfa_boyutu)
        await self._bolum("S1_tirnak", self.part_s1_tirnak)
        await self._bolum("S1_mevzuat_tur", self.part_s1_mevzuat_tur)
        await self._bolum("S1_etag", self.part_s1_etag)
        # Kimlik sona yakin: tek basina varyanti 403/429 alirsa kurum durur ama onceki olcumler elde kalir.
        await self._bolum("S1_kimlik", self.part_s1_kimlik)
        await self._bolum("S1_portal", self.part_s1_portal)
        if burst:
            await self._bolum("G_burst", self.part_g)
            await self._bolum("G2_mevzuat_1_1s", self.part_g2)
        if "S1_fmty" in self.report:
            self.report["S1_fmty"]["gozlem_ozeti"] = self._fmty_ozeti()
        self.report["meta"]["durdurma"] = self.durdurma
        self.report["meta"]["requests_sent"] = self.n
        await self.http.aclose()
        return self.report


def summarize(rep: dict) -> str:
    g = lambda *p: __import__("functools").reduce(lambda d, k: (d or {}).get(k) if isinstance(d, dict) else None, p, rep)  # noqa: E731

    def h(key: str, alan: str = "hukum", ac: str = "aciklama"):
        s = rep.get(key)
        return f"{s.get(alan)}: {s.get(ac)}" if isinstance(s, dict) and s.get(alan) else None

    dur = g("meta", "durdurma") or {}
    rows = [
        ("Bedesten arama HTTP", g("A_search_basic", "request", "status")),
        ("Toplam kayit (kidem tazminati)", g("A_search_basic", "total")),
        ("Tarih filtresi uygulaniyor mu", g("B_date_filter", "honored")),
        ("Esas no ile arama (tirnakli)", g("C_number_search", "quoted", "target_in_results")),
        ("Esas no ile arama (tirnaksiz)", g("C_number_search", "bare", "target_in_results")),
        ("Daire filtresi uygulaniyor mu", g("D_birim_and_sort", "birim_filter_honored")),
        ("Sonuclar tarihe gore azalan mi", g("D_birim_and_sort", "sorted_desc")),
        ("Belge mimeType", g("E_document", "mimeType")),
        ("Belge utf-8 gecerli mi", g("E_document", "utf8_strict_ok")),
        ("Mevzuat site HTTP", g("F_mevzuat_discovery", "site", "status")),
        ("Mevzuat uc adaylari (var olabilir)", [c["path"] for c in (g("F_mevzuat_discovery", "bedesten_candidates") or []) if c["maybe_exists"]]),
        ("Emsal sayfa boyutu 100 -> donen", g("H_bulk", "emsal_page_size", "100", "returned")),
        ("Emsal sayfa boyutu 500 -> donen", g("H_bulk", "emsal_page_size", "500", "returned")),
        ("Mevzuat listesi (toplam kanun)", g("H_bulk", "mevzuat_list", "total")),
        ("Mevzuat tam metin tek istekte (bayt)", g("H_bulk", "mevzuat_content", "decoded_bytes")),
        ("Basliksiz istek HTTP (3. taraf iddiasi)", g("H_bulk", "minimal_headers", "status")),
        ("Coklu kimlik cekme HTTP (liste)", [x["status"] for x in (g("H_bulk", "emsal_multi_id") or [])]),
        ("Burst: ilk 429 kacinci istekte", g("G_burst", "first_429_at")),
        ("Mevzuat 1.1sn'de 429 var mi", g("G2_mevzuat_1_1s", "first_429_at")),
        # S1: dogrulanmamis hipotezler; satir = hukum: tek satir aciklama
        ("S1.1 Kimlik: durust UA tek basina", h("S1_kimlik")),
        ("S1.2 Esas/karar dize-sayi, sunucu filtre", h("S1_numara_tipi")),
        ("S1.3 FMTY hatasi HTTP 200 icinde", h("S1_fmty")),
        ("S1.4 pageSize tavani (10/50/100)", h("S1_sayfa_boyutu")),
        ("S1.5 Tirnakli ifade tam eslesme", h("S1_tirnak")),
        ("S1.6a Mevzuat turunde MULGA", h("S1_mevzuat_tur")),
        ("S1.6b Mevzuat mukerrer alani", h("S1_mevzuat_tur", "mukerrer_hukum", "mukerrer_aciklama")),
        ("S1.7 ETag / 304 (belge icerigi)", h("S1_etag")),
        ("S1.8 Yeni Yargitay portali (yalniz GET)", h("S1_portal")),
        ("Durdurma (429/403/captcha/yonlendirme)",
         ", ".join(f"{k}: {v.get('sebep')} ({v.get('bolum')})" for k, v in dur.items()) or "yok"),
    ]
    return "\n".join(f"  {k:<40} {v}" for k, v in rows)


async def amain(args, transport=None) -> dict:
    p = Probe(transport, args.interval)
    rep = await p.run(args.burst)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2, default=str)
    return rep


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="probe-report.json")
    ap.add_argument("--interval", type=float, default=3.6, help="istekler arasi sn (varsayilan 3.6; upstream siniri ~10/30sn)")
    ap.add_argument("--burst", action="store_true", help="429 esigini olc (kasitli hizli istek)")
    args = ap.parse_args()
    rep = asyncio.run(amain(args))
    print("\nOZET (S1 satirlari dogrulanmamis hipotezlerin olcumudur)\n" + summarize(rep))
    print(f"\nRapor yazildi: {args.out}  (istek sayisi: {rep['meta']['requests_sent']})")


if __name__ == "__main__":
    main()
