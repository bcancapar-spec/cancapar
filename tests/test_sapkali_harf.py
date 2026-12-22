"""Resmi arama sapkali harfi reddeder (canli olcum 2026-12-22); ifade sade harfle gonderilir. Ag yok."""
import pytest

from hukuk_mcp.normalize import canonical_phrase
from tests.test_faz1b import call


@pytest.mark.parametrize("yazilan,giden", [
    ("vek\u00e2letname", "vekaletname"), ("iyi h\u00e2l", "iyi hal"), ('+k\u00e2r +"mill\u00ee em\u00e2net"', '+kar +"milli emanet"'),
    ("S\u00dbK\u00dbT", "SUKUT"), ("a\u0302dil", "adil"),
    ("ta\u015f\u0131nmaz \u0130\u015e\u00c7\u0130 \u00f6\u011f\u00fc", "ta\u015f\u0131nmaz \u0130\u015e\u00c7\u0130 \u00f6\u011f\u00fc"),  # Turkce harf korunur
])
def test_sapkali_harf_resmi_aramaya_sade_gider(yazilan, giden):
    """Bedesten sapkali harf iceren ifadeyi butunuyle reddediyor (FMTY=ERROR); sade yazim kabul ediliyor."""
    assert canonical_phrase(yazilan) == giden


async def test_ictihat_ara_sapkali_harfi_sadelestirip_gonderir(server, fake):
    r = await call(server, "ictihat_ara", phrase="vek\u00e2letname")
    assert "hata" not in r and fake.last_search_payload["data"]["phrase"] == "vekaletname"
