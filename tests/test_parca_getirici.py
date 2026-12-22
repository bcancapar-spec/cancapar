"""Onek (F5) VEYA getiricisi: tum metin ve yalniz mahkeme parcalari (TASARIM 15.2 "FTS5 + hafif yeniden siralama").

Parametreler olcumden ONCE sabittir (kelime basina ilk 5 harf, VEYA, bm25; parca: en cok 1500 karakter, roller
gerekce/sonuc/govde). Altin sete gore ayarlanmaz.
"""
from hukuk_mcp.degerlendirme import Fts5Getirici, OnekGetirici
from hukuk_mcp.store import Store

ISTINAFTA = """3. Hukuk Dairesi 2022/1 E. , 2023/2 K.

I. DAVA
Davacı alacak istemiştir.
IV. İSTİNAF
3. Gerekçe ve Sonuç
Bölge Adliye Mahkemesince tahliye taahhüdünün geçerli olduğu kabul edilmiştir.
V. TEMYİZ
3. Gerekçe
Alacak isteminin zamanaşımına uğradığı anlaşılmaktadır.
VI. KARAR
ONANMASINA.
"""

GEREKCEDE = """12. Hukuk Dairesi 2020/1 E. , 2020/2 K.

Yukarıda yazılı kararın temyizen tetkiki istenmiştir.
Kira sözleşmesiyle aynı anda alınan tahliye taahhüdü geçersizdir.
SONUÇ : Kararın BOZULMASINA karar verildi.
"""

ILGISIZ = """1. Ceza Dairesi 2019/1 E. , 2020/2 K.\n\nSanığın eylemi kasten yaralamadır.\n"""


def _depo(tmp_path):
    st = Store(tmp_path / "olcum.sqlite3")
    for did, md in (("1", ISTINAFTA), ("2", GEREKCEDE), ("3", ILGISIZ)):
        st.put_doc(did, "text/plain", md.encode(), md, f"veriseti:{did}")
    return st


def test_cekimli_kelime_onekle_bulunur_duz_fts5_bulamaz(tmp_path):
    st = _depo(tmp_path)
    q = "tahliye taahhüdünün geçerliliği"
    assert Fts5Getirici(st).getir(q, 10) == []
    assert set(OnekGetirici(st).getir(q, 10)) == {"1", "2"}
    st.close()


def test_parca_getiricisi_istinaf_bolumunu_dizinlemez(tmp_path):
    st = _depo(tmp_path)
    g = OnekGetirici(st, roller=OnekGetirici.MAHKEME_PARCALARI)
    assert g.getir("tahliye taahhüdünün geçerliliği", 10) == ["2"]
    assert g.getir("zamanaşımı alacak", 10) == ["1"]  # ayni kararin TEMYIZ altindaki gerekcesi dizinde
    st.close()


def test_kimlikler_tekil_dize_ve_k_ile_sinirli(tmp_path):
    st = _depo(tmp_path)
    r = OnekGetirici(st).getir("karar", 1)
    assert len(r) == 1 and isinstance(r[0], str)
    st.close()


def test_bos_ya_da_yalniz_baglac_sorgusu_bos(tmp_path):
    st = _depo(tmp_path)
    assert OnekGetirici(st).getir("ve ile bir", 10) == [] and OnekGetirici(st).getir("  ", 10) == []
    st.close()


def test_kimlik_alanlari_kosulari_ayirir(tmp_path):
    st = _depo(tmp_path)
    a, b = OnekGetirici(st), OnekGetirici(st, roller=OnekGetirici.MAHKEME_PARCALARI)
    assert (a.ad, b.ad) == ("fts5_f5", "fts5_f5_parca") and a.surum != b.surum and "p1" in b.surum
    assert a.koleksiyon == b.koleksiyon == Fts5Getirici(st).koleksiyon
    st.close()
