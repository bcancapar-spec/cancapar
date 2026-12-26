"""Kelime dizininin hizli okunan kopyasi: her kokun gectigi kararlar ve sayilari duz dizilerde.

Sonuc FTS5 dizininin BM25 sirasiyla bire bir aynidir; dosya yoksa, baska surumdense ya da bozuksa FTS5 ile aranir.
"""
import json
import random
import sys

import httpx
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import kelime_dizini as kd  # noqa: E402
from hukuk_mcp import kok_listesi as kl  # noqa: E402
from hukuk_mcp import metin_deposu as md  # noqa: E402
from hukuk_mcp import veriseti as vs  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402
from tests import test_veriseti_dilim as dl  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_olay import OLAY, Anlam  # noqa: E402

sessiz = {"isci": 0, "log": lambda *_: None}
SOZLUK = ["kiracı", "tahliye", "işyeri", "kıdem", "nafaka", "velayet", "ihale", "kaçak", "tapu", "kadastro", "senet", "haciz"]


def _satirlar(n=120):
    r = random.Random(5)
    out = []
    for i in range(n):
        metin = " ".join(r.choices(SOZLUK, weights=range(12, 0, -1), k=r.randint(1, 14))) + " mahkeme"
        out.append((str(800000 + i), f"{r.choice([3, 4, 9])}. Hukuk Dairesi", f"20{r.randint(15, 24)}/{i + 1}",
                    (y := f"20{r.randint(15, 24)}") + f"/{i + 1}", f"{y}-03-01", metin))
    return out


@pytest.fixture
def kurulu(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "SATIRLAR", _satirlar())
    monkeypatch.setattr(kd, "SIK_ORAN", 0.9)
    monkeypatch.setattr(kl, "PARTI", 40)
    kok, db = dl._kur(tmp_path)
    kd.kur(kok, db, **sessiz)
    return kok, db, kl.kur(kok, db, **sessiz)


def _ac(kok, db, tmp_path):
    v, sebep = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    assert v, sebep
    return v


def test_sonuc_fts_ile_bire_bir_ayni(kurulu, tmp_path):
    kok, db, r = kurulu
    assert r["cift"] > 300 and kl.liste_yolu(db).is_file() and not list(db.parent.glob("*.tmp"))
    v = _ac(kok, db, tmp_path)
    d, h = v.kelime, v.kelime.hizli
    assert h is not None
    rng = random.Random(9)
    kokler = [k for k in d._db.execute("SELECT kok FROM kok_df").fetchall() for k in k] + ["yokki"]
    for _ in range(40):
        listeler = [rng.sample(kokler, rng.randint(0, 6)) for _ in range(3)]
        ek = rng.choice([{}, {"yil": 2019}, {"en_eski_yil": 2020}, {"birim_kodu": "H4"}, {"birim_kodu": "H9", "yil": 2021},
                         {"alt_kumeler": ("aym_bb",)}, {"alt_kumeler": ("aym_bb",), "yil": 2020}, {"birim_kodu": "H99"}])
        n = rng.choice([1, 5, 300])
        d.hizli = h
        yeni = d.ara(listeler, n, **ek)
        yd = d.dairelerde_ara(listeler, n, ["H3", "H9"])
        d.hizli = None
        assert yeni == d.ara(listeler, n, **ek), (listeler, ek, n)
        assert yd == d.dairelerde_ara(listeler, n, ["H3", "H9"])
    d.hizli = h
    v.close()


def test_daire_ici_agirlik_metinden_sayilan_hesapla_ayni(kurulu, tmp_path):
    """Beklenen puan dizinden degil, kararlarin metninden ayrica sayilir: kokun enderligi yalniz o dairenin kararlarina gore."""
    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    d = v.kelime
    satirlar = v._db.execute("SELECT rowid, * FROM kunye").fetchall()
    metin = {i: kd.metin_kokleri(m).split() for i, (_, m) in v._aday_metinleri(kok, satirlar).items()}
    ort = d.hizli._ort
    boy = {s["rowid"]: int(d.hizli._boy[s["rowid"]]) for s in satirlar}
    listeler = [["tapu", "kiraci"[:5], "senet"], ["nafak"], []]

    def beklenen(birim, liste, n, yil=None):
        daire = [s["rowid"] for s in satirlar if s["birim_kodu"] == birim]
        puan = {}
        for k in liste:
            if k not in d.hizli._yer:
                continue
            gecen = [i for i in daire if k in metin[i]]
            idf = max(kl.YEREL_TABAN, np.log((len(daire) - len(gecen) + 0.5) / (len(gecen) + 0.5)))
            for i in gecen:
                tf = metin[i].count(k)
                puan[i] = puan.get(i, 0.0) + idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * boy[i] / ort))
        yillar = {s["rowid"]: s["karar_yil"] for s in satirlar}
        return [i for i in sorted(puan, key=lambda i: (-round(puan[i], 9), i)) if yil is None or int(yillar[i]) == yil][:n]

    for birim in ("H3", "H4", "H9"):
        for n in (3, 50):
            assert d.dairelerde_ara_yerel(listeler, n, [birim])[0] == [beklenen(birim, l, n) for l in listeler]
    assert d.dairelerde_ara_yerel(listeler, 50, ["H9"], yil=2020)[0] == [beklenen("H9", l, 50, 2020) for l in listeler]
    assert d.dairelerde_ara_yerel(listeler, 50, ["H99"]) == [[[], [], []]]
    v.close()


def test_kelime_siralarinin_birlesimi():
    assert kd.liste_birlestir([[1, 2, 3], [3, 1], []], 10) == [1, 3, 2]
    assert kd.liste_birlestir([[7], [5]], 10) == [5, 7]  # esitlikte kucuk satir numarasi: sira her kosuda ayni


def test_daire_verilmeyen_aday_secimi_daire_ici_agirlikla(kurulu, tmp_path, monkeypatch):
    """Bulunan dairelerin adaylari o dairenin kendi agirliklariyla secilir; kok listesi yoksa onceki secim aynen surer."""
    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    monkeypatch.setattr(vs, "DAIRE_YEREL_ADAY", 5)
    monkeypatch.setattr(vs, "GENEL_YEREL_ADAY", 2)
    secim = lambda: v._dizinden_aday(kok, OLAY, "tahliye, kira", None, None, None, None)  # noqa: E731
    aday, kapsam = secim()
    listeler = vs.kok_listeleri(OLAY, "tahliye, kira")
    yerel = v.kelime.dairelerde_ara_yerel(listeler, vs.YEREL_DERINLIK, kapsam["aranan_daireler"])
    beklenen = [kd.liste_birlestir(l, 10)[:5] for l in yerel]
    ids = [s["rowid"] for s, _ in aday]
    assert len(beklenen) == 3 and ids[:3] == [b[0] for b in beklenen] and kapsam["kelime_agirligi"] == "daire_ici"
    assert set(ids) >= {i for b in beklenen for i in b} and len(ids) <= 3 * 5 + 2
    v.kelime.hizli.close()
    v.kelime.hizli = None
    eski, kapsam2 = secim()
    genel = v.kelime.ara(listeler, vs.OY_ADAYI)
    assert [s["rowid"] for s, _ in eski][0] == genel[0][0] and kapsam2["aranan_daireler"] == kapsam["aranan_daireler"]
    assert kapsam2["kelime_agirligi"] == "genel"
    v.close()


def test_birlesim_sabiti_yalniz_olculen_kipte_degisir(kurulu, tmp_path):
    """k=20 yalniz daire verilmeyen ve daire ici agirlikla secilen aramada olculdu; oteki aramalar onceki sabitle siralanir."""
    from hukuk_mcp import olay as ol

    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    gelen = []

    class Arayici:
        isit = staticmethod(lambda: None)
        yeniden_durumu = staticmethod(lambda: {})

        def sirala(self, olay, adaylar, rrf_k, tercih):
            gelen.append(rrf_k)
            return []

    for ek in ({}, {"birim_kodu": "H3"}, {"alt_kumeler": ("aym_bb",)}):
        v.olay_tara(kok, OLAY, "tahliye, kira", Arayici(), **ek)
    v.kelime.hizli.close()
    v.kelime.hizli = None
    v.olay_tara(kok, OLAY, "tahliye, kira", Arayici())
    assert gelen == [20, ol.RRF_K, ol.RRF_K, ol.RRF_K] and ol.RRF_K == 60
    v.close()


def test_birlestirme_sabiti_siralamaya_islenir():
    from hukuk_mcp.olay import birlestir

    anlam, kelime = ["a", "b", "c", "d"], ["d", "c"]
    assert birlestir(anlam, kelime) == birlestir(anlam, kelime, 60) == ["c", "d", "a", "b"]
    assert birlestir(anlam, kelime, 0) == ["a", "d", "c", "b"]


def test_daire_ici_agirlik_liste_yoksa_ya_da_bozuksa_none(kurulu, tmp_path, monkeypatch):
    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    monkeypatch.setattr(v.kelime.hizli, "_ozet", v.kelime.hizli._ozet + 1)
    assert v.kelime.dairelerde_ara_yerel([["tapu"]], 5, ["H3"]) is None
    assert v.kelime.hizli is None and "bozuk" in v.kelime.hizli_sebep
    assert v.kelime.dairelerde_ara_yerel([["tapu"]], 5, ["H3"]) is None
    v.close()


def test_hizli_liste_varken_fts_sorgusu_calismaz(kurulu, tmp_path, monkeypatch):
    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    monkeypatch.setattr(kd.KelimeDizini, "_fts", lambda *_: pytest.fail("FTS sorgusu calisti"))
    assert v.kelime.ara([["tapu"]], 5)[0]
    v.close()


def test_yarim_kurulum_eski_listeyi_bozmaz(kurulu, monkeypatch):
    kok, db, _ = kurulu
    once = kl.liste_yolu(db).read_bytes()
    monkeypatch.setattr(kl, "_parti_yaz", lambda *_: (_ for _ in ()).throw(RuntimeError("bozuk")))
    with pytest.raises(RuntimeError):
        kl.kur(kok, db, **sessiz)
    assert kl.liste_yolu(db).read_bytes() == once and not list(db.parent.glob("*.tmp"))


def test_kelime_dizini_yoksa_kurulmaz(tmp_path):
    kok, db = dl._kur(tmp_path)
    with pytest.raises(vs.VerisetiHatasi, match="[Kk]elime dizini"):
        kl.kur(kok, db, **sessiz)


# ------------------------------------------------------------------ kaynak_durumu ve bozuk dosya
@pytest.fixture
def hsrv(kurulu, tmp_path, fake):
    kok, db, _ = kurulu
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2)
    acik = []

    def ac():
        st = Store(ayar.db_path)
        acik.append(st)
        return create_server(ayar, store=st, kodlayici=lambda: Anlam(),
                             client=BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep))
    yield ac, db
    for st in acik:
        st.close()


async def _ara(srv):
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye, kira", olay=OLAY)
    return [x["esas_no"] for x in r["sonuclar"]]


async def _durum(srv):
    return (await call(srv, "kaynak_durumu"))["yetenekler"]["veriseti"]


async def _onceki(ac, monkeypatch):
    """Daire ici agirlik olmadan (onceki aday secimi), saglam listeyle bulunan sonuc: listesiz arama bununla bire bir ayni olmali."""
    with monkeypatch.context() as m:
        m.setattr(kd.KelimeDizini, "dairelerde_ara_yerel", lambda *_, **__: None)
        return await _ara(ac())


async def test_dosya_yoksa_onceki_secimle_ayni_sonuc(hsrv, monkeypatch):
    ac, db = hsrv
    beklenen = await _onceki(ac, monkeypatch)
    srv = ac()
    assert await _ara(srv)
    assert (await _durum(srv))["kok_listesi"] == "acik"
    monkeypatch.setattr(kd, "liste_yolu", lambda _: db.with_name("olmayan.bin"))
    srv = ac()
    assert beklenen and await _ara(srv) == beklenen
    d = await _durum(srv)
    assert d["kok_listesi"] == "kapali" and "arsiv_kur=true" in d["kok_listesi_sebep"]


@pytest.mark.parametrize("bozma", ["bas", "surum", "kisa", "govde"])
async def test_bozuk_dosya_aramayi_durdurmaz(hsrv, monkeypatch, bozma):
    ac, db = hsrv
    beklenen = await _onceki(ac, monkeypatch)
    ham = bytearray(kl.liste_yolu(db).read_bytes())
    if bozma == "bas":
        ham[:4] = b"xxxx"
    elif bozma == "surum":
        ham = ham.replace(vs.SABIT_COMMIT.encode(), b"0" * len(vs.SABIT_COMMIT))
    elif bozma == "kisa":
        ham = ham[:-10]
    else:
        ham[-200:] = bytes(200)
    yol = db.with_name("bozuk.bin")
    yol.write_bytes(bytes(ham))
    monkeypatch.setattr(kd, "liste_yolu", lambda _: yol)
    srv = ac()
    assert await _ara(srv) == beklenen
    d = await _durum(srv)
    if bozma != "govde":  # govde yalniz bozuk koke rastlaninca anlasilir
        assert d["kok_listesi"] == "kapali" and "arsiv_kur=true" in d["kok_listesi_sebep"]
    assert "tahliye" not in json.dumps(d)


def test_bozuk_kok_okununca_liste_kapanir_sonuc_ayni_kalir(kurulu, tmp_path, monkeypatch):
    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    beklenen = v.kelime.ara([["tapu", "senet"]], 20)
    monkeypatch.setattr(kl.zlib, "crc32", lambda *_: 1)
    assert v.kelime.ara([["tapu", "senet"]], 20) == beklenen
    assert v.kelime.hizli is None and "bozuk" in v.kelime.hizli_sebep
    v.close()


def test_kurma_araci(tmp_path, monkeypatch, capsys):
    from tools import kok_listesi_kur as arac

    kok, db = dl._kur(tmp_path)
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    assert arac.main([str(kok), "--isci", "0"]) == 1 and "KURULMADI" in capsys.readouterr().out
    kd.kur(kok, db, **sessiz)
    assert arac.main([str(kok), "--isci", "0"]) == 0
    assert "OZET" in capsys.readouterr().out and kl.liste_yolu(db).is_file()


KULLANIMDA = "KURULMADI: dosya kullanimda; sohbet uygulamasini kapatip yeniden deneyin"


@pytest.mark.skipif(sys.platform != "win32", reason="acik dosyanin degistirilememesi Windows'a ozgu")
def test_hedef_acikken_kurulum_hic_baslamaz(kurulu, tmp_path, monkeypatch, capsys):
    """Sunucu dosyayi acik tutarken uzun kurulum yapilip sonunda atilmaz: bastan soylenir, var olan dosya degismez."""
    from tools import kok_listesi_kur as arac

    kok, db, _ = kurulu
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    once = kl.liste_yolu(db).read_bytes()
    v = _ac(kok, db, tmp_path)
    assert v.kelime.hizli is not None
    monkeypatch.setattr(kl, "_parti", lambda *_: pytest.fail("kurulum basladi"))
    assert arac.main([str(kok), "--isci", "0"]) == 1
    assert capsys.readouterr().out.strip() == KULLANIMDA
    v.close()
    assert kl.liste_yolu(db).read_bytes() == once and not list(db.parent.glob("*.tmp"))


def test_yerine_koyarken_kullanimdaysa_ayni_mesaj(kurulu, monkeypatch, capsys):
    from tools import kok_listesi_kur as arac

    kok, db, _ = kurulu
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    once = kl.liste_yolu(db).read_bytes()

    def kullanimda(*_):
        raise PermissionError(13, "kullanimda")

    monkeypatch.setattr(md.os, "replace", kullanimda)
    assert arac.main([str(kok), "--isci", "0"]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1] == KULLANIMDA
    assert kl.liste_yolu(db).read_bytes() == once and not list(db.parent.glob("*.tmp"))


def test_kapaliyken_ustune_yeniden_kurulur(kurulu, monkeypatch, capsys):
    from tools import kok_listesi_kur as arac

    kok, db, _ = kurulu
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    assert arac.main([str(kok), "--isci", "0"]) == 0 and "OZET" in capsys.readouterr().out
