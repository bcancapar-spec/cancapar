"""Anlam dizini: her kararin olay ve gerekcesinden cikan anlam vektoru; olay anlatimina en yakin kararlar butun arsivden bulunur.

Kelime dizini yalniz ayni kelimeyi tasiyan karari getirir. Avukatin anlattigi olayla karardaki dil ayrisinca dogru karar aday
bile olamiyordu; bu dizin adaylara ikinci bir kol ekler. Dizin yoksa ya da baska modelle kurulmussa arama eskisi gibi calisir.
"""
import json

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import anlam_dizini as ad  # noqa: E402
from hukuk_mcp import kelime_dizini as kd  # noqa: E402
from hukuk_mcp import metin_deposu as md  # noqa: E402
from hukuk_mcp import olay as ol  # noqa: E402
from hukuk_mcp import veriseti as vs  # noqa: E402
from tests import test_veriseti_dilim as dl  # noqa: E402
from tests.test_olay import OLAY, SATIRLAR, Anlam  # noqa: E402

sessiz = {"log": lambda *_: None}


class Yon:
    """Taklit kodlayici: metindeki konu kelimesine gore sabit yon; kelime ortusmesinden bagimsiz."""
    kimlik, boyut = "taklit@1", 64

    def __init__(self, konular):
        r = np.random.default_rng(3)
        self.yon, self.cagri = {k: r.normal(size=self.boyut) for k in konular}, []

    def kodla(self, metinler, tur):
        self.cagri.append((tur, len(metinler)))
        out = []
        for i, m in enumerate(metinler):
            v = next((y for k, y in self.yon.items() if k in m), None)
            v = np.random.default_rng(len(m) + i).normal(size=self.boyut) if v is None else v
            out.append(v / np.linalg.norm(v))
        return np.array(out, np.float32)


@pytest.fixture
def kurulu(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "SATIRLAR", SATIRLAR)
    monkeypatch.setattr(md, "BLOK", 2)
    monkeypatch.setattr(ad, "EN_AZ_UZUNLUK", 1)
    kok, db = dl._kur(tmp_path)
    kd.kur(kok, db, isci=0, **sessiz)
    md.kur(kok, db, isci=0, **sessiz)
    return kok, db


def _ac(kok, db, tmp_path):
    v, sebep = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    assert v, sebep
    return v


# ------------------------------------------------------------------ arama
def test_en_yakin_karar_butun_satirlardan_bulunur(tmp_path):
    r = np.random.default_rng(0)
    V = r.normal(size=(5000, 64)).astype(np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True)
    d = ad.AnlamDizini.bellekten(V, orta=V.mean(0))
    q = V[1234] + 0.3 * V[7]
    assert d.ara(q, 5)[0] == 1235, "kimlik = kunye satir numarasi (1'den baslar)"
    assert 1235 not in d.ara(q, 5, araliklar=[(1, 1000), (3000, 4000)])
    assert all(1 <= i <= 1000 or 3000 <= i <= 4000 for i in d.ara(q, 5, araliklar=[(1, 1000), (3000, 4000)]))
    assert d.ara(q, 0) == [] and len(d.ara(q, 9999, araliklar=[(1, 3)])) == 3


def test_vektoru_olmayan_satir_aday_olmaz():
    V = np.eye(8, 64, dtype=np.float32) + 0.01
    d = ad.AnlamDizini.bellekten(V, orta=np.zeros(64, np.float32), var=[True, False] * 4)
    assert set(d.ara(V[1], 8)) == {1, 3, 5, 7}


def test_son_eleme_ince_vektorle_yapilir_ve_tam_vektorun_sirasina_yaklasir():
    """On eleme isaret bitleriyle, son sira 4 bitlik vektorle. Bu veride tam vektorun ilk 10'undan yalniz
    isaretle ortalama 2,7'si, ince vektorle 8'i korunuyor."""
    r = np.random.default_rng(5)
    V = r.normal(size=(20000, 64)).astype(np.float32) + 0.8  # ortalamasi sifir olmayan gercek vektorler gibi
    V /= np.linalg.norm(V, axis=1, keepdims=True)
    d, ortak = ad.AnlamDizini.bellekten(V, orta=V.mean(0)), []
    for i in range(20):
        q = V[i] + 0.12 * r.normal(size=64)
        ortak.append(len(set(d.ara(q, 10)) & {int(x) + 1 for x in np.argsort(-(V @ q))[:10]}))
    assert np.mean(ortak) >= 7, ortak


# ------------------------------------------------------------------ kurulum
def test_karar_olay_ve_gerekcesiyle_temsil_edilir(kurulu, tmp_path):
    """Avukat cogu kez gerekcedeki hukuki sorunu anlatir; yalniz olay bolumu sorulunca dayanilan karar bulunmuyordu."""
    metin = "Davacı kiracı tahliye istemiştir. " * 40 + "GEREKÇE: Muvazaa iddiası incelenmiştir. " + "Muvazaa hukuki sebebi tartışılmıştır. " * 60
    ps = ol.parcalar(metin)
    assert len(ps) > 1 and ad.temsil(metin) == [ps[0][1], ps[1][1]]
    assert ad.temsil("") == [] and len(ad.temsil("Davacı kiracıdır.")) >= 1
    kok, db = kurulu
    k = Yon(["kira"])
    r = ad.kur(kok, db, k, **sessiz)
    assert sum(n for t, n in k.cagri) > r["vektor"], "her kararin birden cok parcasi kodlanir"


def test_ince_vektor_dosyasi_eksikse_dizin_acilmaz(kurulu, tmp_path):
    kok, db = kurulu
    ad.kur(kok, db, Yon(["kira"]), **sessiz)
    v = _ac(kok, db, tmp_path)
    satir, commit = v.kunye_sayisi, str(v.meta["commit"])
    v.close()
    assert ad.ince_yolu(db).stat().st_size == satir * 64 // 2
    ad.ince_yolu(db).unlink()
    d, sebep = ad.AnlamDizini.ac(ad.dizin_yolu(db), commit, satir)
    assert d is None and "yeniden kur" in sebep.lower()


def test_kurulum_yarida_kesilir_kaldigi_yerden_surer_ve_ayni_sonucu_verir(kurulu, tmp_path):
    kok, db = kurulu
    k = Yon(["kira", "işçi", "araç"])
    tam = ad.kur(kok, db, k, **sessiz)
    veri = ad.dizin_yolu(db).read_bytes()
    ince = ad.ince_yolu(db).read_bytes()
    assert any(ince) and tam["kalan"] == 0 and tam["karar"] == len(SATIRLAR) + len(dl.AYM)
    ad.dizin_yolu(db).unlink()
    ad.kunye_yolu(db).unlink()
    yarim = ad.kur(kok, db, Yon(["kira", "işçi", "araç"]), en_cok_blok=1, **sessiz)
    assert yarim["kalan"] > 0
    k2 = Yon(["kira", "işçi", "araç"])
    son = ad.kur(kok, db, k2, **sessiz)
    assert yarim["eklenen"] + son["eklenen"] == son["vektor"] == tam["eklenen"], "hiz yalniz bu kosumda eklenenden hesaplanir"
    assert son["kalan"] == 0 and sum(n for _, n in k2.cagri) < sum(n for _, n in k.cagri), "biten blok yeniden kodlanmaz"
    assert len(ad.dizin_yolu(db).read_bytes()) == len(veri) and len(ad.ince_yolu(db).read_bytes()) == len(ince)


def test_baska_modelle_ya_da_baska_arsivle_kurulan_dizin_acilmaz(kurulu, tmp_path):
    kok, db = kurulu
    ad.kur(kok, db, Yon(["kira"]), **sessiz)
    v = _ac(kok, db, tmp_path)
    satir, commit = v.kunye_sayisi, str(v.meta["commit"])
    v.close()
    assert ad.AnlamDizini.ac(ad.dizin_yolu(db), commit, satir, "taklit@1")[0] is not None
    for c, s, m in ((commit, satir, "baska@1"), ("0" * 40, satir, "taklit@1"), (commit, satir + 1, "taklit@1")):
        d, sebep = ad.AnlamDizini.ac(ad.dizin_yolu(db), c, s, m)
        assert d is None and "yeniden kur" in sebep.lower()
    yok, sebep = ad.AnlamDizini.ac(tmp_path / "yok.bin", commit, satir, "taklit@1")
    assert yok is None and sebep


def test_kisa_belge_dizine_girmez(kurulu, monkeypatch):
    kok, db = kurulu
    monkeypatch.setattr(ad, "EN_AZ_UZUNLUK", 10 ** 6)
    r = ad.kur(kok, db, Yon(["kira"]), **sessiz)
    assert r["vektor"] == 0 and r["kalan"] == 0


def test_baska_modelle_baslamis_kurulum_surdurulmez(kurulu):
    kok, db = kurulu
    ad.kur(kok, db, Yon(["kira"]), en_cok_blok=1, **sessiz)
    baska = Yon(["kira"])
    baska.kimlik = "baska@1"
    r = ad.kur(kok, db, baska, **sessiz)
    assert r["kalan"] == 0 and json.loads(ad.kunye_yolu(db).read_text(encoding="utf-8"))["model"] == "baska@1"


# ------------------------------------------------------------------ aramaya baglanti
class Genis:
    """Es anlamlilari ayni yone koyan taklit; dizin 64'un kati boyut ister."""
    kimlik, boyut = "genis@1", 64

    def __init__(self):
        self._a = Anlam()

    def kodla(self, metinler, tur):
        y = np.repeat(self._a.kodla(metinler, tur), 11, axis=1)[:, :64]
        return y / np.linalg.norm(y, axis=1, keepdims=True)


def _arayici(k):
    return ol.OlayArayici(kodlayici_ac=lambda: k)


def test_kelimesi_tutmayan_karar_anlam_dizininden_aday_olur(kurulu, tmp_path):
    """Asil kazanc: olayla tek ortak kelimesi olmayan karar da aday listesine girer."""
    kok, db = kurulu
    olay = "Patron maaşımı vermedi"  # kararda 'ücret' ve 'kıdem' yazar; hicbir kelime ortak degil
    v = _ac(kok, db, tmp_path)
    once = v.olay_tara(kok, olay, "", _arayici(Genis()))
    v.close()

    ad.kur(kok, db, Genis(), **sessiz)
    v = _ac(kok, db, tmp_path)
    sonra = v.olay_tara(kok, olay, "", _arayici(Genis()))
    assert "2020/2" not in [s["esas_no"] for s in once["sonuclar"]]
    assert "2020/2" in [s["esas_no"] for s in sonra["sonuclar"]]
    assert sonra["anlam_dizini"]["durum"] == "acik" and sonra["anlam_dizini"]["aday"] >= 1
    assert next(s["esas_no"] for s in sonra["sonuclar"] if s["ilgi_sirasi"] == 1) == "2020/2", "yalniz anlamdan gelen karar en one de cikabilir"
    v.close()


def test_yakinlik_aramayla_ayni_sirayi_verir_vektoru_olmayan_sona_duser():
    r = np.random.default_rng(5)
    V, q = r.normal(size=(40, 64)).astype(np.float32), r.normal(size=64).astype(np.float32)
    d = ad.AnlamDizini.bellekten(V, orta=V.mean(0), var=[i != 6 for i in range(40)])
    y = d.yakinlik(q, range(1, 41))
    assert y[6] == -np.inf and [int(i) + 1 for i in np.argsort(-y)[:39]] == d.ara(q, 40)


def test_iki_kolun_da_buldugu_karar_tek_kolun_bulduklarindan_once_gelir():
    V = np.eye(6, 64, dtype=np.float32) + 0.01
    d = ad.AnlamDizini.bellekten(V, orta=np.zeros(64, np.float32), var=[True] * 5 + [False])
    q = V[0] * 3 + V[1] * 2 + V[2]  # anlam sirasi: 1, 2, 3, ...
    assert d.birlesik_sira(q, [[5, 2]], [1, 2, 3], rrf_k=60, n=6)[0] == 2
    assert d.birlesik_sira(q, [[6]], [], rrf_k=60, n=6) == [6], "vektoru olmayan karar kelime sirasiyla kalir"
    assert len(d.birlesik_sira(q, [[5, 2]], [1, 2, 3], rrf_k=60, n=2)) == 2
    assert d.birlesik_sira(q, [[], []], [], rrf_k=60, n=5) == []


def test_daire_secimine_anlam_da_oy_verir(kurulu, tmp_path):
    """Olay baska sozlerle anlatilinca kelimeler yanlis daireye goturuyordu; anlamca yakin kararlarin dairesi de sayilir."""
    kok, db = kurulu
    olay = "Patron kazası sonrası maaşımı kesti"  # 'kaza' yalniz 4. dairede gecer; uyusmazlik ucret, 3. dairede
    v = _ac(kok, db, tmp_path)
    assert v.olay_tara(kok, olay, "", _arayici(Genis()))["aranan_daireler"] == ["H4"]
    v.close()
    ad.kur(kok, db, Genis(), **sessiz)
    v = _ac(kok, db, tmp_path)
    assert "H3" in v.olay_tara(kok, olay, "", _arayici(Genis()))["aranan_daireler"]
    v.close()


def test_birlesik_havuzda_siralama_ust_siralari_ayirt_eder(kurulu, tmp_path, monkeypatch):
    """Birlesik sira da dairenin kendi listeleri gibi olculerek kurulur; siralama onu ayni keskinlikle kullanir."""
    kok, db = kurulu
    ad.kur(kok, db, Genis(), **sessiz)
    v, gorulen, asil = _ac(kok, db, tmp_path), [], ol.OlayArayici.sirala
    monkeypatch.setattr(ol.OlayArayici, "sirala", lambda self, olay, adaylar, rrf_k=0, **k: gorulen.append(rrf_k) or asil(self, olay, adaylar, rrf_k, **k))
    v.olay_tara(kok, OLAY, "", _arayici(Genis()))
    v.close()
    assert gorulen == [vs.YEREL_SIRA_RRF]


def test_daire_secimi_iki_oyu_birlestirir():
    assert vs.daire_sec(["H3", "H4", "H9"], ["H4", "H6"], 2) == ["H4", "H3"]
    assert vs.daire_sec([], ["H6"], 3) == ["H6"] and vs.daire_sec([], [], 3) == []


def test_aday_sayisi_tavani_gecmez(kurulu, tmp_path, monkeypatch):
    monkeypatch.setattr(vs, "HAVUZ_ADAYI", 2)
    kok, db = kurulu
    ad.kur(kok, db, Genis(), **sessiz)
    v = _ac(kok, db, tmp_path)
    for suz in ({}, {"birim_kodu": "H3"}):
        r = v.olay_tara(kok, OLAY, "tahliye", _arayici(Genis()), **suz)
        assert r["aday"] == 2, suz
    v.close()


def test_dizin_yokken_arama_eskisi_gibi_ve_sebep_soylenir(kurulu, tmp_path):
    kok, db = kurulu
    v = _ac(kok, db, tmp_path)
    r = v.olay_tara(kok, OLAY, "", _arayici(Genis()))
    assert r["sonuclar"] and r["anlam_dizini"]["durum"] == "kapali" and r["anlam_dizini"]["sebep"]
    v.close()


def test_daire_ve_yil_suzgeci_anlam_adaylarina_da_uygulanir(kurulu, tmp_path):
    kok, db = kurulu
    ad.kur(kok, db, Genis(), **sessiz)
    v = _ac(kok, db, tmp_path)
    olay = "Patron maaşımı vermedi"
    for suz in ({"birim_kodu": "H4"}, {"yil": 2020}, {"en_eski_yil": 2022}, {"alt_kumeler": ("aym_norm",)}):
        r = v.olay_tara(kok, olay, "", _arayici(Genis()), **suz)
        assert "2020/2" not in [s["esas_no"] for s in r["sonuclar"]], suz
    r = v.olay_tara(kok, olay, "", _arayici(Genis()), birim_kodu="H3", yil=2021)
    assert "2020/2" in [s["esas_no"] for s in r["sonuclar"]]
    v.close()


def test_baska_modelin_dizini_aramada_kullanilmaz(kurulu, tmp_path):
    kok, db = kurulu
    ad.kur(kok, db, Genis(), **sessiz)
    baska = Genis()
    baska.kimlik = "baska@1"
    v = _ac(kok, db, tmp_path)
    r = v.olay_tara(kok, OLAY, "", _arayici(baska))
    assert r["anlam_dizini"]["durum"] == "kapali" and "model" in r["anlam_dizini"]["sebep"]
    assert v.durum()["anlam_dizini"]["kapsam"] == 1.0
    v.close()


def test_acik_tutulan_dizin_bastan_kurulamaz_ve_bozulmaz(kurulu, tmp_path):
    kok, db = kurulu
    ad.kur(kok, db, Genis(), **sessiz)
    v = _ac(kok, db, tmp_path)
    once = ad.dizin_yolu(db).read_bytes()
    baska = Genis()
    baska.kimlik = "baska@1"
    if __import__("sys").platform == "win32":
        with pytest.raises(vs.VerisetiHatasi, match="kullanimda"):
            ad.kur(kok, db, baska, **sessiz)
        assert ad.dizin_yolu(db).read_bytes() == once and ad.kunye_yolu(db).is_file()
    v.close()


def test_satir_numaralari_tutmayan_dizin_acilmaz(kurulu, tmp_path):
    """Yayimlanan dizin baska bilgisayarda kurulmustur: satir numarasi ayni karari gostermiyorsa yanlis karar one cikar."""
    kok, db = kurulu
    ad.kur(kok, db, Yon(["tahliye"]), **sessiz)
    k = ad.kunye_yolu(db)
    m = json.loads(k.read_text(encoding="utf-8"))
    assert m["ornek"] and all(isinstance(r, int) and b for r, b in m["ornek"])
    v = _ac(kok, db, tmp_path)
    assert v.anlam is not None
    v.close()
    m["ornek"][-1][1] = "999999999"
    k.write_text(json.dumps(m), encoding="utf-8")
    v = _ac(kok, db, tmp_path)
    assert v.anlam is None and "satir" in v.anlam_sebep
    v.close()


def test_genis_havuz_dar_havuzun_devamidir():
    """Aday sayisi buyutulunce bugunku adaylar ve sirasi degismez: havuz deneyi geriye donuk guvenlidir."""
    r = np.random.default_rng(5)
    V = r.normal(size=(800, 64)).astype(np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True)
    d = ad.AnlamDizini.bellekten(V, orta=np.zeros(64, np.float32))
    listeler, anlam = [list(range(1, 300)), list(range(500, 150, -1))], d.ara(V[3], 300)
    dar = d.birlesik_sira(V[3], listeler, anlam, vs.HAVUZ_RRF, 190)
    assert len(dar) == 190 == len(set(dar)) and d.birlesik_sira(V[3], listeler, anlam, vs.HAVUZ_RRF, 600)[:190] == dar


def test_havuz_ayarlari_olculen_degerdedir():
    """Bu sayilar docs/olay-olcum-5.json ve inceleme 2026-12-26 ile olculdu. Degistiren, tools/aday_olc.py ciktisini da yeniler."""
    assert (vs.HAVUZ_DAIRESI, vs.HAVUZ_DERINLIGI, vs.HAVUZ_RRF, vs.HAVUZ_ADAYI) == (5, 1000, 120, 190)
    assert (vs.YEREL_DERINLIK, vs.YEREL_RRF, ol.YENIDEN) == (400, 10, 40)
