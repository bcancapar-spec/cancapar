"""Daire tanimada mahkeme tutarliligi: metinde acikca anilan mahkemeyle celisen kod donmez (yanlis-pozitif:
Yargitay diye sorulan kurul Danistay'da aranir). Noktali buyuk I ile yazilan kisaltmalar da taninir."""
import pytest

from hukuk_mcp.normalize import BIRIM_NAMES, canonical_birim, court_types_for_birim
from tests.test_faz1b import call

YARGITAY, DANISTAY = "YARGITAYKARARI", "DANISTAYKARAR"


@pytest.mark.parametrize("metin,kod", [
    ("Yargıtay İçtihatları Birleştirme Büyük Genel Kurulu", "BGK"),  # eskiden IBK (Danistay kurulu)
    ("Danıştay Büyük Genel Kurulu", "DBGK"),                          # eskiden BGK (Yargitay)
    ("Danıştay İçtihatları Birleştirme Kurulu", "IBK"),
    ("Danıştay İdare Dava Daireleri Kurulu", "IDDK"),
    ("Yargıtay 11. Hukuk Dairesi", "H11"),
    ("Yargitay 11. Hukuk Dairesi", "H11"),                            # ASCII yazim
    ("Danistay 3. Daire", "D3"),
    ("Danıştay 3. Daire", "D3"),
    ("Yargıtay HGK", "HGK"),
    ("Danıştay 2. Hukuk Dairesi", None),                              # Danistay'da hukuk dairesi yok: tahmin yok
    ("Yargıtay 3. Daire", None),                                      # eskiden D3 (Danistay)
    ("Danıştay HGK", None),
    ("Yargıtay IDDK", None),
    ("Yargıtay ve Danıştay 3. Daire", None),                          # iki mahkeme birden: celiski
])
def test_anilan_mahkemeyle_celisen_kod_donmez(metin, kod):
    assert canonical_birim(metin) == kod


@pytest.mark.parametrize("metin,kod", [("İDDK", "IDDK"), ("İBK", "IBK"), ("İİK", "IIK"), ("Danıştay İDDK", "IDDK"),
                                       ("i̇ddk", "IDDK"), ("AYİM", "AYIM"), ("AYİM 1. Daire", "AYIM1"), ("ayim 2. daire", "AYIM2")])
def test_noktali_buyuk_i_ve_ayim_kisaltmasi(metin, kod):
    assert canonical_birim(metin) == kod


@pytest.mark.parametrize("sozcuk,mahkeme", [("Yargıtay", YARGITAY), ("Yargitay", YARGITAY), ("Danıştay", DANISTAY), ("Danistay", DANISTAY)])
def test_anilan_mahkeme_her_birimde_tutarli(sozcuk, mahkeme):
    for kod, ad in BIRIM_NAMES.items():
        for metin in (f"{sozcuk} {ad}", f"{ad} ({sozcuk})", f"{sozcuk} {kod}"):
            sonuc = canonical_birim(metin)
            assert sonuc is None or court_types_for_birim(sonuc) == [mahkeme], (metin, sonuc)


async def test_dogrula_celiskili_daireyi_ag_oncesi_reddeder(server):
    r = await call(server, "ictihat_dogrula", daire="Danıştay 2. Hukuk Dairesi", esas_no="2021/1")
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["daire"]
