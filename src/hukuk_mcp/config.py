"""Ayarlar. Hepsi ortam degiskeniyle gecersiz kilinabilir; varsayilanlar yerel tek kullanici icin."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return int(default)


# 15.3: otomatik tek bekleme en fazla 12 sn; daha uzunsa beklemeden rate_limit doner (arac bloke olmaz).
MAX_SINGLE_WAIT_S = 12.0


@dataclass(frozen=True)
class Settings:
    home: Path
    base_url: str = "https://bedesten.adalet.gov.tr"
    # Olculen sinir (upstream, 2026-05-08): ~10 istek / 30 sn / kaynak IP.
    # Probe 2026-12-18: 3,6 sn aralikla ~24 istekten sonra 429 geldi; 6 sn ile sorun gorulmedi. Varsayilan 6 sn
    # (TASARIM 6). HUKUK_RATE_REFILL_S ile bilincli olarak degistirilebilir.
    rate_capacity: int = 1
    rate_refill_s: float = 6.0
    rate_max_wait_s: float = MAX_SINGLE_WAIT_S
    request_timeout_s: float = 60.0
    retries: int = 3
    retry_backoff_s: float = 1.5
    hardstop_s: float = 300.0  # 403/captcha sonrasi kaynagi dondurma suresi (JSON-degil/yonlendirme: 120 sn)
    search_ttl_s: int = 24 * 3600
    page_chars: int = 12000
    mevzuat_ttl_s: int = 24 * 3600  # mevzuat tam belgesi bu sureden eskiyse yeniden cekilir (kanun degisiklik riski)
    veriseti_dir: Optional[Path] = None  # HUKUK_VERISETI_DIR: indirilen HF parquet koku (S10b); yoksa kaynak kapali

    @property
    def db_path(self) -> Path:
        return self.home / "hukuk.sqlite3"

    @property
    def pacer_path(self) -> Path:
        return self.home / "rate.sqlite3"

    @property
    def veriseti_db(self) -> Path:
        return self.home / "veriseti.sqlite3"

    @property
    def madde_dizini_path(self) -> Path:
        return self.home / "madde_dizini.sqlite3"

    @property
    def kopru_path(self) -> Path:
        return self.home / "veriseti_kopru.json"

    @classmethod
    def from_env(cls) -> "Settings":
        home = Path(os.environ.get("HUKUK_MCP_HOME") or (Path.home() / ".hukuk-mcp"))
        return cls(
            home=home,
            base_url=os.environ.get("HUKUK_BEDESTEN_URL", cls.base_url),
            rate_capacity=_i("HUKUK_RATE_CAPACITY", cls.rate_capacity),
            rate_refill_s=_f("HUKUK_RATE_REFILL_S", cls.rate_refill_s),
            rate_max_wait_s=max(0.0, min(_f("HUKUK_RATE_MAX_WAIT_S", cls.rate_max_wait_s), MAX_SINGLE_WAIT_S)),
            request_timeout_s=_f("HUKUK_TIMEOUT_S", cls.request_timeout_s),
            retries=_i("HUKUK_RETRIES", cls.retries),
            retry_backoff_s=_f("HUKUK_RETRY_BACKOFF_S", cls.retry_backoff_s),
            hardstop_s=_f("HUKUK_HARDSTOP_S", cls.hardstop_s),
            search_ttl_s=_i("HUKUK_SEARCH_TTL_S", cls.search_ttl_s),
            page_chars=_i("HUKUK_PAGE_CHARS", cls.page_chars),
            mevzuat_ttl_s=_i("HUKUK_MEVZUAT_TTL_S", cls.mevzuat_ttl_s),
            veriseti_dir=Path(os.environ["HUKUK_VERISETI_DIR"]) if os.environ.get("HUKUK_VERISETI_DIR") else None,
        )
