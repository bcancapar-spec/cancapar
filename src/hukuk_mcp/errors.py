"""Ortak hata tipleri (dongusel import olmasin diye ayri modul)."""
from __future__ import annotations


class UpstreamError(Exception):
    def __init__(self, msg: str, retryable: bool = False, status: int | None = None) -> None:
        super().__init__(msg)
        self.retryable = retryable
        self.status = status


class Bulunamadi(UpstreamError):
    """Kaynak bu kimlikle belge dondurmedi. Upstream arizasi degildir; kararin yoklugunu da kanitlamaz."""

    def __init__(self, kaynak: str = "bedesten", mesaj: str = "Kaynak bu kimlikle belge dondurmedi.") -> None:
        super().__init__(mesaj, retryable=False, status=404)
        self.kaynak = kaynak


class KaynakKapali(RuntimeError):
    """Istenen yerel kaynak kapali (ornek: veri seti baglanmadi). Mesaj sebebi soyler, girdiyi yankilamaz."""

    def __init__(self, kaynak: str, sebep: str) -> None:
        super().__init__(sebep)
        self.kaynak, self.sebep = kaynak, sebep


class GecersizGirdi(ValueError):
    """Girdi dogrulanamadi. Mesaj girdinin degerini ICERMEZ; yalniz alan adlarini ve beklenen bicimi soyler."""

    def __init__(self, mesaj: str, *alanlar: str) -> None:
        super().__init__(mesaj)
        self.alanlar = list(alanlar)


class SourceChanged(UpstreamError):
    """Upstream yaniti beklenen sekle uymuyor (sema degisikligi ya da bozuk veri). Sessizce kabul edilmez, onbellege yazilmaz."""

    def __init__(self, msg: str) -> None:
        super().__init__(f"kaynak degismis olabilir: {msg}", retryable=False)


class HardStop(UpstreamError):
    """Tekrar denemenin zarar verecegi upstream cevabi (403, captcha, yonlendirme, JSON yerine HTML).

    Istek TEKRARLANMAZ; kaynak `freeze_s` saniye dondurulur. 5xx/404/400/ag hatalari bu sinifa girmez.
    """

    def __init__(self, kind: str, freeze_s: float, detail: str = "") -> None:
        self.kind = kind
        self.freeze_s = float(freeze_s)
        self.detail = detail
        super().__init__(f"upstream sert durus ({kind}); {freeze_s:.0f} sn dondurulur. {detail}".strip(), retryable=False)


class SchemaTooNew(RuntimeError):
    """Veritabani dosyasi bu surumden daha yeni bir semayla yazilmis; bozmamak icin acilmaz (15.3)."""


class QueryRejected(ValueError):
    """Sorgu kisisel veri kalibi iceriyor; upstream'e GONDERILMEZ. Mesaj girdiyi yankilamaz."""

    def __init__(self, msg: str, turler: list[str] | None = None) -> None:
        super().__init__(msg)
        self.turler = list(turler or [])
