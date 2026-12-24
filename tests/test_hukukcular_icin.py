"""Hukukcular icin anlatim: verilen ornekler ve etiketler programla ayni kalir."""
from pathlib import Path

import pytest

from hukuk_mcp.kanit import SONUC_ADI

KOK = Path(__file__).resolve().parents[1]
BELGE = next((p for p in (KOK / "yayin" / "HUKUKCULAR-ICIN.md", KOK / "HUKUKCULAR-ICIN.md") if p.is_file()), None)


@pytest.mark.skipif(BELGE is None, reason="belge yok")
def test_anlatim_programla_ayni():
    from hukuk_mcp import arsiv_kur as ak
    m = BELGE.read_text(encoding="utf-8")
    assert all(f"| {ad} |" in m for ad in SONUC_ADI.values())
    assert "releases/latest/download/hukuk-mcp.mcpb" in m and "Yapay zekaya kurdurma" in (BELGE.parent / "KURULUM.md").read_text(encoding="utf-8")
    assert f"{ak.TOPLAM_DISK_GB:.0f} GB boş disk" in m and "en az 16 GB bellek" in m
    assert not set(m) & set("—–âîûÂÎÛ")
