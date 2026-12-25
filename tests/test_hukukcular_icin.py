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


async def test_ornek_soru_sunucuda_ve_belgelerde_ayni(server):
    """Dogal dille yazilmis ornek: sunucunun hazir sorusu, belgeler ve uzanti tanitimi ayni metni tasir."""
    from fastmcp import Client

    from hukuk_mcp.server import ORNEK_SORU
    from tests.test_mcpb import mk

    async with Client(server) as c:
        hazir = await c.list_prompts()
        assert [p.name for p in hazir] == ["ornek_olay"] and not hazir[0].arguments
        m = (await c.get_prompt("ornek_olay")).messages
    assert len(m) == 1 and m[0].role == "user" and m[0].content.text == ORNEK_SORU
    assert not set(ORNEK_SORU) & set("—–âîûÂÎÛ")
    if BELGE is None:
        pytest.skip("belge yok")
    adlar = ("HUKUKCULAR-ICIN.md", "README.md", "HF-README.md", "HF-MODEL-README.md")
    metinler = [p.read_text(encoding="utf-8") for ad in adlar if (p := BELGE.parent / ad).is_file()]
    assert len(metinler) >= 2 and all(f"> {ORNEK_SORU}\n" in x for x in [*metinler, mk.UZUN])
