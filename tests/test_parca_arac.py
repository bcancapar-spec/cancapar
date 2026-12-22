"""Bolum rolleri araclarda (TASARIM 11.2 madde 4): eslesmenin ve alintinin kararin hangi bolumunde oldugu.

Rol bilgilendiricidir: ictihat_dogrula'nin sonucunu degistirmez (teyit = kunye + metin eslesmesi), ama alinti
Yargitay'in kendi gerekcesi ya da sonucu disindaysa uyari kodu ve not doner.
"""
import json

import pytest
from fastmcp import Client

from hukuk_mcp.envelope import UYARI_KODLARI

YAPILI = """3. Hukuk Dairesi 2022/1 E. , 2023/2 K.

"İçtihat Metni"MAHKEMESİ : Bölge Adliye Mahkemesi
I. DAVA
Davacı vekili tahliye taahhüdünün geçerli olduğunu ileri sürmüştür.
II. CEVAP
Davalı vekili tahliye taahhüdünün baskı altında alındığını savunmuştur.
IV. İSTİNAF
3. Gerekçe ve Sonuç
Bölge Adliye Mahkemesince tahliye taahhüdünün geçerli olduğu kabul edilmiştir.
V. TEMYİZ
2. Temyiz Nedenleri
Davalı tahliye taahhüdünün kira sözleşmesiyle aynı gün alındığını ileri sürmüştür.
3. Gerekçe
3.3. Değerlendirme
Kira sözleşmesiyle aynı anda alınan tahliye taahhüdü geçersizdir.
VI. SONUÇ:
Kararın BOZULMASINA oy birliğiyle karar verildi.
KARŞI OY YAZISI:
Tahliye taahhüdü bu olayda serbest iradeyle verilmiştir.
"""


async def call(server, name, **args):
    async with Client(server) as c:
        r = await c.call_tool(name, args, raise_on_error=False)
    return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)


@pytest.fixture
def yapili(store):
    store.upsert_meta(doc_id="700001", item_type="YARGITAYKARARI", birim_adi="3. Hukuk Dairesi", birim_kodu="H3",
                      esas_no="2022/1", karar_no="2023/2", karar_tarihi="2023-01-10", karar_tarihi_str="10.01.2023",
                      karar_turu=None, kesinlesme=None)
    store.put_doc("700001", "text/html", YAPILI.encode(), YAPILI, "https://mevzuat.adalet.gov.tr/ictihat/700001")
    return "700001"


async def test_icinde_ara_her_eslesmede_parca_rolu(server, yapili):
    r = await call(server, "ictihat_icinde_ara", belge_id=yapili, ifade="tahliye taahhüd", max_sonuc=20)
    assert r["onbellekten"] is True
    assert [h["parca_rolu"] for h in r["eslesmeler"]] == ["dava", "cevap", "istinaf", "temyiz", "gerekce", "karsi_oy"]
    m = await call(server, "ictihat_icinde_ara", belge_id=yapili, ifade='"aynı anda" AND geçersizdir')
    assert {h["parca_rolu"] for h in m["eslesmeler"]} == {"gerekce"}


async def test_getir_ilk_sayfada_bolum_haritasi(server, yapili):
    r = await call(server, "ictihat_getir", belge_id=yapili)
    roller = [b["rol"] for b in r["bolumler"]]
    assert roller == ["kunye", "dava", "cevap", "istinaf", "temyiz", "gerekce", "sonuc", "karsi_oy"]
    assert all(set(b) == {"rol", "bas", "son", "baslik"} for b in r["bolumler"]) and r["parca_surumu"] == 1
    r2 = await call(server, "ictihat_getir", belge_id=yapili, sayfa=2)
    assert "bolumler" not in r2


async def test_dogrula_gerekcedeki_alinti_uyarisiz(server, yapili):
    r = await call(server, "ictihat_dogrula", belge_id=yapili, alinti="Kira sözleşmesiyle aynı anda alınan tahliye taahhüdü geçersizdir.")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["alinti_parca_rolu"] == "gerekce"
    assert "alinti_gerekce_disinda" not in r["uyari_kodlari"]


@pytest.mark.parametrize("alinti,rol", [
    ("Bölge Adliye Mahkemesince tahliye taahhüdünün geçerli olduğu kabul edilmiştir.", "istinaf"),
    ("Davacı vekili tahliye taahhüdünün geçerli olduğunu ileri sürmüştür.", "dava"),
    ("Tahliye taahhüdü bu olayda serbest iradeyle verilmiştir.", "karsi_oy"),
])
async def test_dogrula_gerekce_disi_alinti_uyari_kodu_ve_not(server, yapili, alinti, rol):
    r = await call(server, "ictihat_dogrula", belge_id=yapili, alinti=alinti)
    assert r["sonuc"] == "TEYIT_EDILDI"  # teyit kunye + metin eslesmesidir; rol sonucu degistirmez
    assert r["alinti_parca_rolu"] == rol and "alinti_gerekce_disinda" in r["uyari_kodlari"]
    assert any("kendi gerekcesi" in n for n in r["notlar"])
    assert set(r["uyari_kodlari"]) <= set(UYARI_KODLARI)


async def test_dogrula_basliksiz_metinde_rol_belirsiz_notu(server, store):
    md = ("12. Hukuk Dairesi 2020/1 E. , 2020/2 K.\n\nYukarıda yazılı kararın temyizen tetkiki istenmiştir.\n"
          "Tahliye taahhüdünün kira sözleşmesinden sonra verildiği ispatlanamamıştır.\n"
          "SONUÇ : Kararın BOZULMASINA oy birliğiyle karar verildi.\n")
    store.put_doc("700002", "text/html", md.encode(), md, "https://mevzuat.adalet.gov.tr/ictihat/700002")
    d = await call(server, "ictihat_dogrula", belge_id="700002",
                   alinti="Tahliye taahhüdünün kira sözleşmesinden sonra verildiği ispatlanamamıştır.")
    assert d["alinti_parca_rolu"] == "govde" and "alinti_gerekce_disinda" not in d["uyari_kodlari"]
    assert any("bolum basligi yok" in n.lower() for n in d["notlar"])
