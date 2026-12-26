"""Mevzuat adaptoru (TASARIM 15.1, S12). Tel bicimi probe 2026-12-18 (H_bulk) ile olculdu:

- `/mevzuat/searchDocuments`: `{"data": {"pageSize", "pageNumber", "mevzuatTurList"}, "applicationName", "paging"}`;
  yanit `data.mevzuatList[]` (mevzuatId, mevzuatNo, mevzuatAdi, mevzuatTur, mukerrer, resmiGazeteTarihi, ...) + `data.total`.
- `/mevzuat/getDocumentContent`: `{"data": {"id", "documentType": "MEVZUAT"}, "applicationName"}`; yanit base64 HTML
  (Word ciktisi, charset Windows-1254), tek istekte tam belge.
- Madde agaci / getMadde / getFihrist uclari 401 (oturum ister): KULLANILMAZ. 15.1 "iki yollu getirme" bu yuzden yalniz
  (b) yoludur: tam belge indirilip bolunur, belirsizse reddedilir.
- `data.mevzuatAdi` ile ad aramasi (canli olcum 2026-12-26, 20 istek): birden cok turde calisir. Sozcukler adda yan yana ve yazildigi
  sirada gecmelidir; ekler kismen esnetilir, yarim sozcuk ve Turkce harfsiz yazim bulmaz, sapka sonucu degistirir. `mevzuatNo` da
  suzer. Sayfa 20 satirdir: 100 istenince FMTY=ERROR doner. `phrase` (tam metin) sonuc vermedi; kullanilmaz.
- Kanun, yonetmelik ve tebligler HTML, Cumhurbaskani karari ve genelgeleri PDF gelir; bir kisim PDF'in sayfalari goruntudur.

Istekler Bedesten istemcisinin `_post`'undan gecer: ayni paylasilan hiz sinirlayici (ayni kurum), ayni sert durus,
ayni FMTY=ERROR davranisi, ayni yanit boyutu tavani.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any, Optional

from ..errors import Bulunamadi, SourceChanged, UpstreamError
from ..ids import KIMLIK_DESENI
from ..normalize import fmt_tr, parse_date
from .bedesten import UYGULAMA_ADI, BedestenClient, RawDocument, _tur_adi

KATALOG_PATH = "/mevzuat/searchDocuments"
BELGE_PATH = "/mevzuat/getDocumentContent"
KATALOG_SAYFA = 20  # sitenin kabul ettigi boyut (100 istenince hata doner, 2026-12-26)
MAX_KATALOG_SATIR = 100
# Madde ayristirici 2026-12-19 canli dogrulandi (kullanici onayi; docs/s12-ayristirici-dogrulama.json): 5 kanun
# (6098, 4721, 6100, 5237, 6698), 15 madde bagimsiz bir kaynakla metin uyumlu (13 birebir, 2 yalniz dipnot isareti farki), 3 mulga/iptal
# maddesi yine o kaynakla, 2 degisiklik isareti Resmi Gazete metniyle tutarli. Kapsam disi kalan: mukerrer/tekrarli madde canli
# ornekte yoktu (yalniz sentetik test). Ayristirici degisirse ayni olcum yeniden yapilmadan bu deger korunmaz.
AYRISTIRICI_DOGRULANDI = True


def katalog_govdesi(tur: str, sayfa: int) -> dict[str, Any]:
    return {"data": {"pageSize": KATALOG_SAYFA, "pageNumber": int(sayfa), "mevzuatTurList": [tur]},
            "applicationName": UYGULAMA_ADI, "paging": True}


def arama_govdesi(turler: list[str], ad: str = "", no: str = "") -> dict[str, Any]:
    veri: dict[str, Any] = {"pageSize": KATALOG_SAYFA, "pageNumber": 1, "mevzuatTurList": list(turler)}
    if no:
        veri["mevzuatNo"] = no
    if ad:
        veri["mevzuatAdi"] = ad
    return {"data": veri, "applicationName": UYGULAMA_ADI, "paging": True}


def mevzuat_belge_govdesi(mevzuat_id: str) -> dict[str, Any]:
    return {"data": {"id": mevzuat_id, "documentType": "MEVZUAT"}, "applicationName": UYGULAMA_ADI}


@dataclass(frozen=True)
class MevzuatKaydi:
    mevzuat_id: str
    no: str
    ad: str
    tur: str
    mukerrer: bool
    rg_tarihi: Optional[str]  # GG.AA.YYYY
    rg_sayisi: Optional[str]
    tertip: Optional[str]
    guncelleme: Optional[str]


def _metin(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def kayit_ayristir(x: dict[str, Any]) -> MevzuatKaydi:
    mid = _metin(x.get("mevzuatId"))
    if not mid or not KIMLIK_DESENI.match(mid):
        raise SourceChanged("mevzuat satirinda mevzuatId yok/gecersiz")
    ad = _metin(" ".join(str(x.get("mevzuatAdi") or "").split()))  # uzun adlar kaynakta satir sonu tasir
    if not ad:
        raise SourceChanged("mevzuat satirinda mevzuatAdi yok")
    rg = parse_date(_metin(x.get("resmiGazeteTarihi")))
    return MevzuatKaydi(
        mevzuat_id=mid, no=_metin(x.get("mevzuatNo")) or "", ad=ad, tur=_tur_adi(x.get("mevzuatTur")) or "",
        mukerrer=bool(x.get("mukerrer")), rg_tarihi=fmt_tr(rg) if rg else None,
        rg_sayisi=_metin(x.get("resmiGazeteSayisi")), tertip=_metin(x.get("mevzuatTertip")),
        guncelleme=_metin(x.get("guncellemeTarihi")))


def _katalog_cevabi_mi(j: Any) -> bool:
    return isinstance(j, dict) and isinstance(j.get("data"), dict) and isinstance(j["data"].get("mevzuatList"), list)


def _belge_cevabi_mi(j: Any) -> bool:
    veri = j.get("data") if isinstance(j, dict) else None
    return isinstance(veri, dict) and bool(veri.get("content")) and bool(veri.get("mimeType"))


class MevzuatClient:
    def __init__(self, bedesten: BedestenClient) -> None:
        self.b = bedesten

    async def aclose(self) -> None:
        await self.b.aclose()

    async def katalog_sayfasi(self, tur: str, sayfa: int) -> tuple[list[MevzuatKaydi], int]:
        return await self._liste(katalog_govdesi(tur, sayfa))

    async def ara(self, turler: list[str], ad: str = "", no: str = "") -> tuple[list[MevzuatKaydi], int]:
        """Sitede ada ya da numaraya gore ilk sayfa ve toplam kayit sayisi."""
        return await self._liste(arama_govdesi(turler, ad, no))

    async def _liste(self, govde: dict[str, Any]) -> tuple[list[MevzuatKaydi], int]:
        j = await self.b._post(KATALOG_PATH, govde, validate=_katalog_cevabi_mi, op="mevzuat-katalog")
        dd = j["data"]
        satirlar = [x for x in dd["mevzuatList"] if isinstance(x, dict)]
        if len(satirlar) != len(dd["mevzuatList"]):
            raise SourceChanged("mevzuatList nesne olmayan satir iceriyor")
        if len(satirlar) > MAX_KATALOG_SATIR:
            raise SourceChanged(f"sayfada {len(satirlar)} satir (tavan {MAX_KATALOG_SATIR})")
        try:
            toplam = int(dd.get("total") or 0)
        except (TypeError, ValueError):
            raise SourceChanged("'total' sayi degil") from None
        if toplam < len(satirlar):
            raise SourceChanged(f"toplam ({toplam}) donen satir sayisindan ({len(satirlar)}) kucuk")
        return [kayit_ayristir(x) for x in satirlar], toplam

    async def belge(self, mevzuat_id: str) -> RawDocument:
        try:
            j = await self.b._post(BELGE_PATH, mevzuat_belge_govdesi(mevzuat_id), validate=_belge_cevabi_mi, op="mevzuat-belge")
        except UpstreamError as e:
            if e.status == 404:
                raise Bulunamadi("mevzuat") from None
            raise
        try:
            raw = base64.b64decode(j["data"]["content"], validate=True)
        except Exception:  # noqa: BLE001
            raise UpstreamError("mevzuat-belge: base64 cozulemedi", retryable=False) from None
        return RawDocument(doc_id=mevzuat_id, content=raw, mime=str(j["data"]["mimeType"]))


def kod_coz(raw: bytes) -> tuple[str, str]:
    """15.1: once utf-8, olmazsa cp1254. (metin, kullanilan_kodlama). Hangisinin kullanildigi belgeye not edilir."""
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1254", errors="replace"), "cp1254"
