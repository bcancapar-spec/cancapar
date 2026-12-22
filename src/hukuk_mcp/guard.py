"""Upstream yanit siniflandirma: hangi cevaplar 'dur ve dondur', hangileri 'tekrar dene'.

Ilke: sunucu bizi engelledigini/dogrulama istedigini soyluyorsa (403, captcha, yonlendirme, JSON yerine HTML)
tekrar denemek hem ise yaramaz hem de engeli derinlestirir. Gecici arizalar (5xx, ag hatasi) ise tekrar denenir.
Tespit YAPISALDIR: karar metninin icinde gecen 'robot degilim' gibi ifadeler tetiklemez; cunku metin base64
govdenin icindedir ve burada yalniz yanit sekline bakilir.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Optional

from .errors import HardStop

_HTML_WIDGET = re.compile(
    r"data-sitekey|g-recaptcha|h-captcha|cf-turnstile|grecaptcha\.|hcaptcha\.com|challenges\.cloudflare\.com|/cdn-cgi/challenge",
    re.I,
)


def _captcha_in_json(obj: Any, depth: int = 0) -> bool:
    """Anahtar adi 'captcha' iceren alanin degeri tam True / "true" ise ya da hata metni captcha anlatiyorsa."""
    if depth > 4:
        return False
    if isinstance(obj, dict):
        for k, v in obj.items():
            if "captcha" in str(k).lower() and (v is True or (isinstance(v, str) and v.strip().lower() == "true")):
                return True
            if isinstance(v, str) and len(v) < 300 and "captcha" in v.lower() and "error" in str(k).lower():
                return True
            if _captcha_in_json(v, depth + 1):
                return True
    elif isinstance(obj, list):
        return any(_captcha_in_json(x, depth + 1) for x in obj[:20])
    return False


def classify(status: int, body: bytes, *, hard_s: float = 300.0, soft_s: float = 120.0) -> Optional[HardStop]:
    """429 ve 5xx burada ELE ALINMAZ (kendi yollari var). None = sert durus gerekmiyor."""
    if status == 429 or status >= 500:
        return None
    if 300 <= status < 400:
        return HardStop("yonlendirme", soft_s, f"HTTP {status}")
    if status == 403:
        return HardStop("yasak_403", hard_s)
    parsed: Any = None
    try:
        parsed = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        parsed = None
    if parsed is not None:
        if _captcha_in_json(parsed):
            return HardStop("captcha", hard_s, "dogrulama (captcha) isteniyor; tarayicidan resmi siteye girip dogrulayin.")
        return None
    text = body[:200_000].decode("utf-8", errors="replace")
    if _HTML_WIDGET.search(text):
        return HardStop("captcha", hard_s, "dogrulama (captcha) sayfasi dondu.")
    if 200 <= status < 300:
        return HardStop("json_degil", soft_s, "JSON beklenirken JSON olmayan yanit geldi (engel/bakim sayfasi olabilir).")
    return None


def parse_retry_after(value: Optional[str], *, default: float = 60.0, cap: float = 300.0, now: Optional[datetime] = None) -> float:
    """Saniye ya da HTTP-tarih bicimi. Eksik/bozuk -> default. En az 1, en cok cap."""
    if value is None or not str(value).strip():
        return default
    v = str(value).strip()
    try:
        secs = float(v)
    except ValueError:
        try:
            dt = parsedate_to_datetime(v)
        except (TypeError, ValueError):
            return default
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        secs = (dt - (now or datetime.now(timezone.utc))).total_seconds()
    if secs != secs:  # NaN
        return default
    return max(1.0, min(secs, cap))
