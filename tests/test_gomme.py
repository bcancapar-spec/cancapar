"""Anlamsal getirme katmani (S14): parca vektorleri, kosinus arama, model dogrulama, RRF karmasi.

Gercek model testte kullanilmaz: sahte kodlayici kelime torbasini sabit boyutlu vektore katlar. Model dosyasi
indirilmez; yanlis ya da eksik dosyada kodlayici acilmaz.
"""
import hashlib
import sys

import pytest

np = pytest.importorskip("numpy")

from hukuk_mcp import gomme  # noqa: E402
from hukuk_mcp.degerlendirme import GommeGetirici, KarmaGetirici  # noqa: E402
from hukuk_mcp.parca import PARCA_SURUMU  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402

YAPILI = """3. Hukuk Dairesi 2022/1 E. , 2023/2 K.

I. DAVA
Davacı kıdem tazminatı istemiştir.
V. TEMYİZ
3. Gerekçe
Tahliye taahhüdü kira sözleşmesiyle aynı anda alınmışsa geçersizdir.
VI. SONUÇ:
Bozma.
"""


class Sahte:
    kimlik, boyut = "sahte@1", 64

    def __init__(self):
        self.kodlanan = []

    def kodla(self, metinler, tur):
        self.kodlanan += [(tur, m) for m in metinler]
        out = np.zeros((len(metinler), self.boyut), np.float32)
        for i, m in enumerate(metinler):
            for w in m.lower().split():
                out[i, int(hashlib.md5(w[:5].encode()).hexdigest(), 16) % self.boyut] += 1
        n = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(n == 0, 1, n)


@pytest.fixture
def depo(tmp_path):
    st = Store(tmp_path / "h.sqlite3")
    st.put_doc("1", "text/html", b"a", YAPILI, "u")
    st.put_doc("2", "text/html", b"b", "Kıdem tazminatı giydirilmiş ücretle hesaplanır.\nSONUÇ :\nOnama.", "u")
    yield st
    st.close()


def test_guncelle_yalniz_mahkeme_parcalari_ve_artimli(depo, tmp_path):
    k, d = Sahte(), gomme.GommeDizini(tmp_path / "g.sqlite3")
    r = d.guncelle(depo, k)
    assert r == {"belge": 2, "kodlanan_belge": 2, "silinen_belge": 0, "parca": r["parca"]} and r["parca"] >= 2
    assert all(t == "belge" for t, _ in k.kodlanan)
    assert not any("istemiştir" in m for _, m in k.kodlanan)  # DAVA bolumu (taraf iddiasi) kodlanmaz
    k.kodlanan.clear()
    assert d.guncelle(depo, k)["kodlanan_belge"] == 0 and k.kodlanan == []  # degismeyen belge yeniden kodlanmaz
    depo.put_doc("2", "text/html", b"c", "Haksız fiil zamanaşımı iki yıldır.", "u")
    assert d.guncelle(depo, k)["kodlanan_belge"] == 1
    depo._db.execute("DELETE FROM decision_doc WHERE doc_id='1'")
    assert d.guncelle(depo, k)["silinen_belge"] == 1
    d.close()


def test_ara_belge_duzeyinde_sirali(depo, tmp_path):
    k, d = Sahte(), gomme.GommeDizini(tmp_path / "g.sqlite3")
    d.guncelle(depo, k)
    r = d.ara(k, "tahliye taahhüdü geçersizdir", 5)
    assert [x[0] for x in r][0] == "1" and len({x[0] for x in r}) == len(r) and r[0][1] >= r[-1][1]
    assert k.kodlanan[-1][0] == "sorgu"

    class Baska(Sahte):
        kimlik = "baska@2"

    assert d.ara(Baska(), "x", 5) == []  # baska kodlayicinin vektoru yok: karistirilmaz
    d.close()


def test_getirici_ve_rrf(depo, tmp_path):
    g = GommeGetirici(depo, gomme.GommeDizini(tmp_path / "g.sqlite3"), Sahte())
    assert g.ad == "gomme_parca" and "sahte@1" in g.surum and f"p{PARCA_SURUMU}" in g.surum and g.koleksiyon
    assert g.getir("kıdem tazminatı", 1) == ["2"]

    class Sabit:
        def __init__(self, ad, liste):
            self.ad, self.surum, self.koleksiyon, self.liste = ad, "1", "k", liste

        def getir(self, sorgu, k, filtre=None):
            return self.liste[:k]

    karma = KarmaGetirici([Sabit("a", ["x", "y", "z"]), Sabit("b", ["y", "z", "x"])])
    assert karma.ad == "karma_rrf" and "a:1" in karma.surum and karma.getir("q", 2) == ["y", "x"]


def test_model_dogrulama_indirmez_ve_reddeder(tmp_path):
    bilgi = gomme.ModelBilgisi(ad="m", surum="0" * 40, boyut=4, dosyalar={"model.onnx": hashlib.sha256(b"dogru").hexdigest()},
                               sorgu_oneki="q: ", belge_oneki="p: ")
    with pytest.raises(gomme.GommeHatasi, match="yok"):
        gomme.model_dogrula(tmp_path, bilgi)
    (tmp_path / "model.onnx").write_bytes(b"yanlis")
    with pytest.raises(gomme.GommeHatasi, match="hash"):
        gomme.model_dogrula(tmp_path, bilgi)
    (tmp_path / "model.onnx").write_bytes(b"dogru")
    gomme.model_dogrula(tmp_path, bilgi)
    assert gomme.E5_SMALL.dosyalar["model.onnx"].startswith("ca456c06") and gomme.E5_SMALL.boyut == 384


def test_klasordeki_model_ozetinden_taninir_ve_hukuk_modeli_once_aranir(tmp_path, monkeypatch):
    a, b = (gomme.ModelBilgisi(ad=ad, surum="1", boyut=4, dosyalar={x: hashlib.sha256((ad + x).encode()).hexdigest() for x in ("model.onnx", "tokenizer.json")},
                               sorgu_oneki="", belge_oneki="") for ad in ("yeni", "eski"))
    monkeypatch.setattr(gomme, "ILK_MODELLER", (a, b))
    monkeypatch.setattr(gomme, "MODELLER", tmp_path)
    monkeypatch.delenv("HUKUK_GOMME_MODEL_DIR", raising=False)
    assert gomme.model_dizini_bul() is None
    for m in (b, a):  # yalniz eski kuruluyken o, yenisi kurulunca yenisi
        d = tmp_path / f"{m.ad}-1"
        d.mkdir()
        for x in m.dosyalar:
            (d / x).write_bytes((m.ad + x).encode())
        assert gomme.model_dizini_bul() == d and gomme.model_tani(d) is m
    (tmp_path / "yeni-1" / "tokenizer.json").write_bytes(b"baska")
    with pytest.raises(gomme.GommeHatasi, match="tanin"):
        gomme.model_tani(tmp_path / "yeni-1")
    with pytest.raises(gomme.GommeHatasi, match="yok"):
        gomme.model_tani(tmp_path)


def test_modul_agir_bagimliliklari_ust_duzeyde_yuklemez():
    for m in ("onnxruntime", "tokenizers"):
        sys.modules.pop(m, None)
    import importlib

    importlib.reload(gomme)
    assert "onnxruntime" not in sys.modules and "tokenizers" not in sys.modules
