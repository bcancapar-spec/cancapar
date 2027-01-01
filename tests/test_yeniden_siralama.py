"""Ikinci, daha buyuk modelle ilk 40 adayin yeniden siralanmasi (avukat puanlari, 2026-12-22) ve grafik birimi.

Gercek model kullanilmaz. OpenVINO kuruluysa kucuk bir uydurma model gercekten calistirilir (islemcide). Ag yok.
"""
import hashlib
import json
import subprocess
import sys

import httpx
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import gomme  # noqa: E402
from hukuk_mcp import olay as ol  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402
from tests import test_veriseti_dilim as dl  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_olay import OLAY, SATIRLAR, Anlam  # noqa: E402


class Kelimeli:
    """Metindeki 'kelime' sayisini puan yapan sahte kodlayici: hangi metnin once gelecegi elle bellidir."""
    boyut = 2

    def __init__(self, kelime):
        self.kelime, self.kimlik, self.belge = kelime, f"{kelime}@1", 0

    def kodla(self, metinler, tur):
        if tur == "sorgu":
            return np.array([[1.0, 0.0]] * len(metinler), np.float32)
        self.belge += len(metinler)
        aci = np.array([1.5 - 0.15 * m.count(self.kelime) for m in metinler], np.float32)  # komsu acilar seri sayilmaz
        return np.stack([np.cos(aci), np.sin(aci)], axis=1)


def _metin(kucuk, buyuk):
    return "kucuk " * kucuk + "buyuk " * buyuk


ADAYLAR = [("a", _metin(4, 1)), ("b", _metin(3, 2)), ("c", _metin(2, 3)), ("d", _metin(1, 9))]


def _sirala(yeniden, ilk=3, monkeypatch=None):
    monkeypatch.setattr(ol, "YENIDEN", ilk)
    monkeypatch.setattr(ol, "ADAY", 0)  # kelime sirasi karismasin
    monkeypatch.setattr(ol, "ILK_PAYI", 0.0)  # yalniz buyuk modelin sirasi sinanir
    a = ol.OlayArayici(lambda: Kelimeli("kucuk"), yeniden)
    return a, [x["kimlik"] for x in a.sirala("soru", ADAYLAR)]


# ---------------------------------------------------------------- siralama
def test_buyuk_model_yalniz_ilk_adaylari_yeniden_siralar(monkeypatch):
    buyuk = Kelimeli("buyuk")
    a, sira = _sirala(lambda: buyuk, 3, monkeypatch)
    assert sira == ["c", "b", "a", "d"]  # 'd' buyuk modele gore birinci olurdu ama ilk 3'te degildi; 3 karar x 2 parca okunur
    assert buyuk.belge == 6 and a.yeniden_durumu() == {"durum": "acik", "model": "buyuk@1"}


def test_yeniden_siralamada_kucuk_modelin_puani_da_sayilir(monkeypatch):
    """Iki modelin birlikte puani, buyuk modelin tek basina puanindan iyi (olcum 2026-12-26, dilekcelerdeki atiflar)."""
    monkeypatch.setattr(ol, "ADAY", 0)
    monkeypatch.setattr(ol, "YENIDEN", 3)
    for pay, beklenen in ((0.0, ["c", "b", "a"]), (0.5, ["c", "b", "a"]), (2.0, ["a", "b", "c"])):
        monkeypatch.setattr(ol, "ILK_PAYI", pay)
        r = ol.OlayArayici(lambda: Kelimeli("kucuk"), lambda: Kelimeli("buyuk")).sirala("soru", ADAYLAR[:3])
        assert [x["kimlik"] for x in r] == beklenen
        assert [x["puan"][0] for x in r] == ["yeniden"] * 3
        assert [x["puan"][1] for x in r] == sorted((x["puan"][1] for x in r), reverse=True)  # canli kolun kararlari bu puana gore yerlesir


def test_kucuk_modelin_payi_buyuk_modelin_belirgin_tercihini_bozmaz(monkeypatch):
    """Pay 3 iken, terimleri de verilen 72 olayda dogru karar ilk sirada 9'dan 7'ye dusuyordu (olcum 2026-12-26)."""
    monkeypatch.setattr(ol, "ADAY", 0)
    r = ol.OlayArayici(lambda: Kelimeli("kucuk"), lambda: Kelimeli("buyuk")).sirala("soru", [("a", _metin(2, 3)), ("b", _metin(1, 6))])
    assert [x["kimlik"] for x in r] == ["b", "a"]


def test_son_siralamada_bulunus_sirasinin_sozu_azalir():
    """Bulunus sirasi ilk asamada bir kez sayildi; iki model okuduktan sonra ayni agirlikla sayilinca dogru karar geri kaliyordu."""
    anlam, bulunus = ["a", "b", "c", "d"], ["d", "c", "b", "a"]
    assert ol.birlestir(anlam, bulunus, 1) == ["a", "b", "d", "c"]
    assert ol.birlestir(anlam, bulunus, 1, agirlik=ol.SON_AGIRLIK) == ["a", "b", "c", "d"]


def test_buyuk_model_yoksa_bugunku_sira_doner_ve_sebep_soylenir(monkeypatch):
    def yok():
        raise ol.ModelYok("grafik birimi yok")

    a, sira = _sirala(yok, 3, monkeypatch)
    assert sira == ["a", "b", "c", "d"]
    assert a.yeniden_durumu() == {"durum": "kapali", "sebep": "grafik birimi yok"}


def test_buyuk_model_calisirken_bozulursa_arama_surer_ve_metin_sizmaz(monkeypatch):
    class Bozuk(Kelimeli):
        def kodla(self, metinler, tur):
            raise RuntimeError("CL_OUT_OF_RESOURCES " + metinler[0])

    a, sira = _sirala(lambda: Bozuk("buyuk"), 3, monkeypatch)
    assert sira == ["a", "b", "c", "d"]
    d = a.yeniden_durumu()
    assert d["durum"] == "kapali" and "RuntimeError" in d["sebep"] and "kucuk" not in d["sebep"] and "soru" not in d["sebep"]


def test_model_bir_kez_bozulursa_yeniden_acilir(monkeypatch):
    """Uykudan donen bilgisayarda grafik birimi baglami kaybolabilir: model yeniden acilir, arama duser gibi olmaz."""
    acilan = []

    class IlkiBozuk(Kelimeli):
        def kodla(self, metinler, tur):
            if self is acilan[0]:
                raise RuntimeError("cihaz kayboldu")
            return super().kodla(metinler, tur)

    def ac():
        acilan.append(IlkiBozuk("kucuk"))
        return acilan[-1]

    monkeypatch.setattr(ol, "ADAY", 0)
    a = ol.OlayArayici(ac)
    assert [x["kimlik"] for x in a.sirala("soru", ADAYLAR)] == ["a", "b", "c", "d"] and len(acilan) == 2


def test_buyuk_modelin_vektorleri_oturumda_yeniden_hesaplanmaz(monkeypatch):
    buyuk = Kelimeli("buyuk")
    a, ilk = _sirala(lambda: buyuk, 3, monkeypatch)
    n = buyuk.belge
    assert [x["kimlik"] for x in a.sirala("soru", ADAYLAR)] == ilk and buyuk.belge == n > 0


def test_bosta_kalan_modeller_bellekten_birakilir_ve_yeniden_acilir(monkeypatch):
    acilan = []

    def ac(k):
        return lambda: acilan.append(k) or Kelimeli(k)

    monkeypatch.setattr(ol, "ADAY", 0)
    a = ol.OlayArayici(ac("kucuk"), ac("buyuk"))
    ilk = [x["kimlik"] for x in a.sirala("soru", ADAYLAR)]
    assert a.birak(bosta_sn=3600) is False and acilan == ["kucuk", "buyuk"]  # yeni kullanildi: birakilmaz
    assert a.birak(bosta_sn=0) is True
    assert [x["kimlik"] for x in a.sirala("baska", ADAYLAR)] == ilk and acilan == ["kucuk", "buyuk"] * 2


def test_isitma_modelleri_bir_kez_acar_ve_hata_firlatmaz(monkeypatch):
    acilan = []
    monkeypatch.setattr(ol, "ADAY", 0)
    a = ol.OlayArayici(lambda: acilan.append("k") or Kelimeli("kucuk"), lambda: acilan.append("b") or Kelimeli("buyuk"))
    a.isit().join(5)
    a.sirala("soru", ADAYLAR)
    assert acilan == ["k", "b"] and a.isit() is None  # acikken yeniden isitilmaz

    def yok():
        raise ol.ModelYok("yok")

    b = ol.OlayArayici(yok)
    b.isit().join(5)
    with pytest.raises(ol.ModelYok):
        b.sirala("soru", ADAYLAR)


# ---------------------------------------------------------------- sunucu
@pytest.fixture
def ysrv(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(dl, "SATIRLAR", SATIRLAR)
    kok, db = dl._kur(tmp_path)
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2)
    st = Store(ayar.db_path)
    cl = BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep)
    yield lambda **k: create_server(ayar, store=st, client=cl, **k)
    st.close()


async def test_arac_hangi_modelin_siraladigini_soyler(ysrv):
    srv = ysrv(kodlayici=Anlam, yeniden=lambda: Kelimeli("buyuk"))
    a = dict(sorgu="tahliye", olay=OLAY, daire="H3", yil=2021)
    r = await call(srv, "ictihat_onbellekte_ara", **a)
    assert r["dilim"]["yeniden_siralama"] == {"durum": "acik", "model": "buyuk@1"} and r["sonuclar"]
    y = (await call(srv, "kaynak_durumu"))["yetenekler"]["anlamsal"]
    assert y["yeniden_siralama"] == {"durum": "acik", "model": "buyuk@1"}

    def yok():
        raise ol.ModelYok("bos bellek az")

    r = await call(ysrv(kodlayici=Anlam, yeniden=yok), "ictihat_onbellekte_ara", **a)
    assert r["dilim"]["siralama"] == "anlam" and r["dilim"]["yeniden_siralama"] == {"durum": "kapali", "sebep": "bos bellek az"}
    assert next(x["esas_no"] for x in r["sonuclar"] if x["ilgi_sirasi"] == 1) == "2020/1"


# ---------------------------------------------------------------- model secimi
def test_grafik_birimi_yoksa_islemci_modeli_acilir(tmp_path, monkeypatch):
    islemci = Kelimeli("kucuk")

    def yok(*a, **k):
        raise gomme.GrafikBirimiYok("grafik birimi yok")

    monkeypatch.setattr(gomme, "model_dizini_bul", lambda: tmp_path)
    monkeypatch.setattr(gomme, "model_tani", lambda d: gomme.E5_HUKUK)
    monkeypatch.setattr(gomme, "OvKodlayici", yok)
    monkeypatch.setattr(gomme, "E5Kodlayici", lambda d, b: islemci if b is gomme.E5_HUKUK else None)
    assert ol.yerel_kodlayici() is islemci


def test_grafik_birimi_deneme_metninde_bozulursa_islemci_modeli_acilir(tmp_path, monkeypatch):
    class Bozuk(Kelimeli):
        def kodla(self, metinler, tur):
            raise RuntimeError("surucu")

    islemci = Kelimeli("kucuk")
    monkeypatch.setattr(gomme, "model_dizini_bul", lambda: tmp_path)
    monkeypatch.setattr(gomme, "model_tani", lambda d: gomme.E5_HUKUK)
    monkeypatch.setattr(gomme, "OvKodlayici", lambda *a, **k: Bozuk("kucuk"))
    monkeypatch.setattr(gomme, "E5Kodlayici", lambda d, b: islemci if b is gomme.E5_HUKUK else None)
    assert ol.yerel_kodlayici() is islemci
    grafik = Kelimeli("kucuk")
    monkeypatch.setattr(gomme, "OvKodlayici", lambda *a, **k: grafik)
    assert ol.yerel_kodlayici() is grafik  # calisan grafik birimi one gecer


def test_dogrulanmayan_model_grafik_biriminde_de_acilmaz(tmp_path, monkeypatch):
    acilan = []
    (tmp_path / "model.onnx").write_bytes(b"baska")
    monkeypatch.setattr(gomme, "model_dizini_bul", lambda: tmp_path)
    monkeypatch.setattr(gomme, "OvKodlayici", lambda *a, **k: acilan.append(1) or Kelimeli("kucuk"))
    with pytest.raises(ol.ModelYok, match="dogrulanamadi"):
        ol.yerel_kodlayici()
    assert acilan == []


def _donusum(tmp_path, surum=None):
    d = tmp_path / "bilge"
    d.mkdir()
    for ad in ("int8.xml", "int8.bin", "tokenizer.json"):
        (d / ad).write_bytes(ad.encode())
    ozet = {ad: hashlib.sha256(ad.encode()).hexdigest() for ad in ("int8.xml", "int8.bin", "tokenizer.json")}
    (d / "donusum.json").write_text(json.dumps({"surum": surum or gomme.BILGE_1B.surum, "dosyalar": ozet}), encoding="utf-8")
    return d


def test_donusturulmus_model_kunyesiyle_dogrulanir(tmp_path):
    d = _donusum(tmp_path)
    gomme.donusum_dogrula(d, gomme.BILGE_1B)
    (d / "int8.bin").write_bytes(b"degisti")
    with pytest.raises(gomme.GommeHatasi, match="int8.bin"):
        gomme.donusum_dogrula(d, gomme.BILGE_1B)
    (d / "donusum.json").unlink()
    with pytest.raises(gomme.GommeHatasi, match="donusum.json"):
        gomme.donusum_dogrula(d, gomme.BILGE_1B)


def test_baska_surumden_donusturulmus_model_kabul_edilmez(tmp_path):
    with pytest.raises(gomme.GommeHatasi, match="surum"):
        gomme.donusum_dogrula(_donusum(tmp_path, "baska"), gomme.BILGE_1B)


def test_buyuk_model_bos_bellek_azsa_acilmaz(tmp_path, monkeypatch):
    acilan = []
    monkeypatch.setenv("HUKUK_BILGE_MODEL_DIR", str(_donusum(tmp_path)))
    monkeypatch.setattr(gomme, "OvKodlayici", lambda *a, **k: acilan.append(1) or Kelimeli("buyuk"))
    monkeypatch.setattr(gomme, "bos_bellek_gb", lambda: 2.4)
    with pytest.raises(ol.ModelYok, match="bellek"):
        ol.yerel_yeniden()
    assert acilan == []
    monkeypatch.setattr(gomme, "bos_bellek_gb", lambda: 12.0)
    assert ol.yerel_yeniden().kimlik == "buyuk@1"
    monkeypatch.setattr(gomme, "bos_bellek_gb", lambda: None)  # olculemiyorsa engel degil
    assert ol.yerel_yeniden().kimlik == "buyuk@1"


def test_buyuk_model_kurulu_degilse_sebep_soylenir(tmp_path, monkeypatch):
    monkeypatch.setenv("HUKUK_BILGE_MODEL_DIR", str(tmp_path / "yok"))
    with pytest.raises(ol.ModelYok, match="kurulu degil"):
        ol.yerel_yeniden()


def test_bos_bellek_gercekten_olculur():
    b = gomme.bos_bellek_gb()
    assert b is None or 0 < b < 4096


# ---------------------------------------------------------------- OpenVINO (kuruluysa gercek calistirma)
def test_openvino_acilirken_ag_istegi_yok():
    """openvino-telemetry kuruluysa paket import aninda Google Analytics'e istek atar; sunucu bunu engeller."""
    pytest.importorskip("openvino")
    kod = ("import sys,types,importlib.machinery as m\n"
           "ag=[]\n"
           "sys.addaudithook(lambda e,a: ag.append(e) if e in('socket.connect','socket.getaddrinfo') else None)\n"
           "class B:\n"  # paket kurulu gibi: import edilirse yakalanir
           "    def find_spec(s,ad,yol=None,hedef=None):\n"
           "        if ad=='openvino_telemetry': ag.append('telemetri import edildi')\n"
           "sys.meta_path.insert(0,B())\n"
           "from hukuk_mcp.gomme import openvino_ac\n"
           "openvino_ac().Core()\n"
           "import time; time.sleep(0.5); print(ag)\n")
    r = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    assert r.stdout.strip() == "[]"


def _kucuk_model(dizin):
    """input_ids -> sabit gomme tablosu (belirtec kimligi i icin [i, 1]); cikti (parti, uzunluk, 2)."""
    tk = pytest.importorskip("tokenizers")
    ov = gomme.openvino_ac()
    from openvino import opset13 as op

    ids = op.parameter([-1, -1], np.int64, name="input_ids")
    maske = op.parameter([-1, -1], np.int64, name="attention_mask")
    ids.output(0).set_names({"input_ids"})
    maske.output(0).set_names({"attention_mask"})
    tablo = op.constant(np.array([[i, 1.0] for i in range(8)], np.float32))
    ov.save_model(ov.Model([op.gather(tablo, ids, op.constant(0))], [ids, maske]), dizin / "m.xml", compress_to_fp16=False)
    t = tk.Tokenizer(tk.models.WordLevel({"<pad>": 0, "x": 1, "kira": 2, "tahliye": 3, "soru:": 4}, unk_token="x"))
    t.pre_tokenizer = tk.pre_tokenizers.WhitespaceSplit()
    t.save(str(dizin / "tokenizer.json"))


def test_openvino_kodlayici_dolguyu_ortalamaya_katmaz_ve_onek_ekler(tmp_path):
    pytest.importorskip("openvino")
    _kucuk_model(tmp_path)
    b = gomme.ModelBilgisi(ad="kucuk", surum="0123456789", boyut=2, dosyalar={}, sorgu_oneki="soru: ", belge_oneki="",
                           azami_jeton=4, dolgu=(0, "<pad>"))
    k = gomme.OvKodlayici(tmp_path, b, "m.xml", None, parti=2, cihaz="CPU")
    v = k.kodla(["kira", "kira tahliye", "tahliye tahliye tahliye tahliye kira kira"], "belge")
    # ortalamalar: [2,1], [2.5,1], ilk 4 belirtec [3,1]; dolgu (kimlik 0) sayilsa ilk satir farkli olurdu
    n = lambda a: [a / (a * a + 1) ** 0.5, 1 / (a * a + 1) ** 0.5]
    assert np.allclose(v, [n(2.0), n(2.5), n(3.0)], atol=1e-3) and v.dtype == np.float32
    assert np.allclose(k.kodla(["kira"], "sorgu"), [n(3.0)], atol=1e-3)  # (4 + 2) / 2
    assert k.kodla([], "belge").shape == (0, 2)


def test_openvino_kodlayici_istenen_cihaz_yoksa_soyler(tmp_path):
    pytest.importorskip("openvino")
    _kucuk_model(tmp_path)
    b = gomme.ModelBilgisi(ad="k", surum="0" * 10, boyut=2, dosyalar={}, sorgu_oneki="", belge_oneki="", dolgu=(0, "<pad>"))
    with pytest.raises(gomme.GrafikBirimiYok):
        gomme.OvKodlayici(tmp_path, b, "m.xml", None, cihaz="OLMAYAN")


# ---------------------------------------------------------------- cevirme araci
def _cevir_araci():
    import importlib.util
    from pathlib import Path

    yol = Path(__file__).resolve().parent.parent / "tools" / "bilge_cevir.py"
    spec = importlib.util.spec_from_file_location("bilge_cevir", yol)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_cevirme_araci_kunyesini_sunucu_kabul_eder(tmp_path):
    b = _cevir_araci()
    for ad in ("int8.xml", "int8.bin", "tokenizer.json"):
        (tmp_path / ad).write_bytes(ad.encode())
    b.kunye_yaz(tmp_path, ["int8.xml", "int8.bin", "tokenizer.json"], {"openvino": "x"})
    gomme.donusum_dogrula(tmp_path, gomme.BILGE_1B)


def test_cevirme_araci_bozuk_kaynagi_calistirmaz(tmp_path, capsys, monkeypatch):
    b = _cevir_araci()
    monkeypatch.setattr(b, "cevir", lambda *a: pytest.fail("dogrulanmayan kaynagin kodu calistirildi"))
    (tmp_path / "config.json").write_text("{}")
    assert b.main(["--kaynak", str(tmp_path), "--hedef", str(tmp_path / "h")]) == 1
    assert "config.json" in capsys.readouterr().err and not (tmp_path / "h").exists()
