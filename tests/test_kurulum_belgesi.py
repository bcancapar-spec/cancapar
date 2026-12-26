"""Tek cumlelik kurulum: butun belgelerde ayni cumle durur ve belgedeki tanitma komutlari programdakilerle aynidir."""
import re
from pathlib import Path

import pytest

from hukuk_mcp import __version__, tanit

KOK = Path(__file__).resolve().parents[1]
YER = next((p for p in (KOK / "yayin", KOK) if (p / "KURULUM.md").is_file()), None)
pytestmark = pytest.mark.skipif(YER is None, reason="belge yok")
CUMLE = ("https://github.com/bcancapar-spec/cancapar/blob/main/KURULUM.md sayfasındaki \"Yapay zekaya kurdurma\" bölümünü izleyerek programı bu "
         "bilgisayara kur. Bitince çalıştığını göster, sonra karar arşivinin kurulumunu başlat.")


def oku(ad):
    return (YER / ad).read_text(encoding="utf-8")


def bolum():
    return oku("KURULUM.md").split("## Yapay zekaya kurdurma", 1)[1].split("\n## ", 1)[0]


def test_ayni_cumle_her_belgede():
    adlar = [ad for ad in ("README.md", "HUKUKCULAR-ICIN.md", "HF-README.md", "HF-MODEL-README.md") if (YER / ad).is_file()]
    assert len(adlar) >= 2 and all(f"> {CUMLE}\n" in oku(ad) for ad in adlar)


def test_her_uygulamanin_komutu_kurulum_belgesinde():
    komutlar = re.findall(r"-m hukuk_mcp\.tanit ([a-z-]+)", bolum())
    assert sorted(komutlar) == sorted(tanit.UYGULAMALAR) and "claude mcp add hukuk --scope user" in bolum()


def test_kurulan_surum_bu_surumdur():
    assert f"refs/tags/v{__version__}.zip" in bolum() and f"Sürüm {__version__}." in oku("README.md")


@pytest.mark.parametrize("ad", ["README.md", "HUKUKCULAR-ICIN.md", "KURULUM.md", "AGENTS.md"])
def test_uygulamalar_ve_siniri_yazili(ad):
    m = oku(ad)
    assert "ChatGPT" in m and "Antigravity" in m and "Gemini" in m
    assert ad == "AGENTS.md" or "tarayıcı ve telefon" in m  # orada bilgisayardaki programa baglanilamaz
    assert not set(m) & set("—–âîûÂÎÛ")
