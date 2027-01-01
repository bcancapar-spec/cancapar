"""Metin deposu: kararlar 256'lik bloklar halinde ikinci dosyada (tam sistem tasarimi bolum 2 madde 1).

Olay aramasi adaylarin metnini buradan okur. Depo yoksa, baska surumle kurulmussa ya da bozulmussa asil dosyalardan okunur;
sonuc ayni kalir ve durum kaynak_durumu'nda gorunur.
"""
import json
import sqlite3
import sys

import httpx
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import kelime_dizini as kd  # noqa: E402
from hukuk_mcp import metin_deposu as md  # noqa: E402
from hukuk_mcp import veriseti as vs  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402
from tests import test_veriseti_dilim as dl  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_olay import OLAY, SATIRLAR, Anlam  # noqa: E402

sessiz = {"isci": 0, "log": lambda *_: None}


@pytest.fixture
def kurulu(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "SATIRLAR", SATIRLAR)
    monkeypatch.setattr(md, "BLOK", 2)
    kok, db = dl._kur(tmp_path)
    kd.kur(kok, db, **sessiz)
    return kok, db, md.kur(kok, db, **sessiz)


def _ac(kok, db, tmp_path):
    v, sebep = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    assert v, sebep
    return v


def _satirlar(v):
    return v._db.execute("SELECT rowid, * FROM kunye ORDER BY rowid").fetchall()


# ------------------------------------------------------------------ kurulum
def test_depodaki_metin_asil_dosyayla_ayni(kurulu, tmp_path):
    kok, db, r = kurulu
    yol = md.depo_yolu(db)
    assert r["satir"] == len(SATIRLAR) + len(dl.AYM) and yol.is_file() and not yol.with_name(yol.name + ".tmp").exists()
    v = _ac(kok, db, tmp_path)
    s = _satirlar(v)
    asil = {x["rowid"]: m for x, m in v._dilim_metinleri(kok, s)}
    assert v.depo is not None and v.depo.oku([x["rowid"] for x in s]) == asil
    assert v.depo.oku([s[-1]["rowid"], s[0]["rowid"]]) == {k: asil[k] for k in (s[-1]["rowid"], s[0]["rowid"])}
    assert v.depo.oku([]) == {}
    v.close()


def test_blok_blok_okuma_ayni_metinleri_verir(kurulu, tmp_path):
    kok, db, r = kurulu
    d = md.MetinDeposu(md.depo_yolu(db))
    b = d.bloklar()
    assert sum(n for _, n in b) == r["satir"] and all(n <= 2 for _, n in b)
    hepsi = {k: m for ilk, _ in b for k, m in d.blok_oku(ilk).items()}
    assert hepsi == d.oku(range(1, r["satir"] + 1))
    with pytest.raises(md.DepoHatasi):
        d.blok_oku(10 ** 9)
    d.close()


def test_yarim_kurulum_eski_depoyu_bozmaz(kurulu, monkeypatch):
    kok, db, _ = kurulu
    once = md.depo_yolu(db).read_bytes()
    monkeypatch.setattr(md, "_grup_bloklari", lambda *_: (_ for _ in ()).throw(RuntimeError("bozuk")))
    with pytest.raises(RuntimeError):
        md.kur(kok, db, **sessiz)
    assert md.depo_yolu(db).read_bytes() == once and not list(db.parent.glob("*.tmp"))


def test_kurulum_sonundaki_karsilastirma_tutmazsa_depo_yerine_konmaz(tmp_path, monkeypatch):
    kok, db = dl._kur(tmp_path)
    asil = md._grup_bloklari
    monkeypatch.setattr(md, "_grup_bloklari", lambda *a: [(i, n, *md._paketle(["baska metin"] * n)) for i, n, *_ in asil(*a)])
    with pytest.raises(vs.VerisetiHatasi, match="tutm"):
        md.kur(kok, db, **sessiz)
    assert not md.depo_yolu(db).exists()


# ------------------------------------------------------------------ arama
@pytest.fixture
def msrv(kurulu, tmp_path, fake):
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
    return [{k: x[k] for k in ("esas_no", "ilgi_sirasi", "parca", "gerekce", "govde") if k in x} for x in r["sonuclar"]]


async def _durum(srv):
    return (await call(srv, "kaynak_durumu"))["yetenekler"]["veriseti"]


async def test_olay_aramasi_metni_depodan_okur(msrv, monkeypatch):
    ac, _ = msrv
    monkeypatch.setattr(vs.Veriseti, "_dilim_metinleri", staticmethod(lambda *_: pytest.fail("asil dosya okundu")))
    srv = ac()
    assert next(x["esas_no"] for x in await _ara(srv) if x["ilgi_sirasi"] == 1) in ("2020/1", "2019/3")
    assert (await _durum(srv))["metin_deposu"] == "acik"


async def test_depo_yoksa_asil_dosyalardan_ayni_sonuc(msrv, monkeypatch):
    ac, db = msrv
    beklenen = await _ara(ac())
    monkeypatch.setattr(vs, "depo_yolu", lambda _: db.with_name("olmayan.sqlite3"))
    srv = ac()
    assert beklenen and await _ara(srv) == beklenen
    d = await _durum(srv)
    assert d["metin_deposu"] == "kapali" and "arsiv_kur=true" in d["metin_deposu_sebep"]


@pytest.mark.parametrize("anahtar", ["commit", "satir_sayisi", "surum"])
async def test_baska_surumle_kurulmus_depo_kullanilmaz(msrv, anahtar):
    ac, db = msrv
    beklenen = await _ara(ac())
    c = sqlite3.connect(md.depo_yolu(db))
    c.execute("UPDATE meta SET deger='999' WHERE anahtar=?", (anahtar,))
    c.commit()
    c.close()
    srv = ac()
    assert await _ara(srv) == beklenen
    d = await _durum(srv)
    assert d["metin_deposu"] == "kapali" and "yeniden kurun" in d["metin_deposu_sebep"]


@pytest.mark.parametrize("bozma", ["UPDATE blok SET veri=zeroblob(length(veri))", "UPDATE blok SET ozet=ozet+1", "DELETE FROM blok",
                                   "UPDATE blok SET n=n-1", "DROP TABLE blok"])
async def test_calisirken_bozuk_cikan_depo_aramayi_durdurmaz(msrv, bozma):
    ac, db = msrv
    beklenen = await _ara(ac())
    c = sqlite3.connect(md.depo_yolu(db))
    c.execute(bozma)
    c.commit()
    c.close()
    srv = ac()
    assert (await _durum(srv))["metin_deposu"] == "acik"  # bozukluk okuyunca anlasilir
    assert await _ara(srv) == beklenen
    d = await _durum(srv)
    assert d["metin_deposu"] == "kapali" and "asil dosyalardan" in d["metin_deposu_sebep"]
    assert "tahliye" not in json.dumps(d, ensure_ascii=False).lower()


# ------------------------------------------------------------------ arac
def test_kurma_araci(tmp_path, monkeypatch, capsys):
    from tools import metin_deposu_kur as arac

    kok, db = dl._kur(tmp_path)
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    assert arac.main([str(tmp_path / "yok"), "--isci", "0"]) == 1 and "KURULMADI" in capsys.readouterr().out
    assert arac.main([str(kok), "--isci", "0"]) == 0
    assert "OZET" in capsys.readouterr().out and md.depo_yolu(db).is_file()


KULLANIMDA = "KURULMADI: dosya kullanimda; sohbet uygulamasini kapatip yeniden deneyin"


@pytest.mark.skipif(sys.platform != "win32", reason="acik dosyanin degistirilememesi Windows'a ozgu")
def test_hedef_acikken_kurulum_hic_baslamaz(kurulu, tmp_path, monkeypatch, capsys):
    """Sunucu dosyayi acik tutarken uzun kurulum yapilip sonunda atilmaz: bastan soylenir, var olan dosya degismez."""
    from tools import metin_deposu_kur as arac

    kok, db, _ = kurulu
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    once = md.depo_yolu(db).read_bytes()
    v = _ac(kok, db, tmp_path)
    assert v.depo is not None
    monkeypatch.setattr(md, "_grup_bloklari", lambda *_: pytest.fail("kurulum basladi"))
    assert arac.main([str(kok), "--isci", "0"]) == 1
    assert capsys.readouterr().out.strip() == KULLANIMDA
    v.close()
    assert md.depo_yolu(db).read_bytes() == once and not list(db.parent.glob("*.tmp"))


def test_yerine_koyarken_kullanimdaysa_ayni_mesaj(kurulu, monkeypatch, capsys):
    from tools import metin_deposu_kur as arac

    kok, db, _ = kurulu
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    once = md.depo_yolu(db).read_bytes()

    def kullanimda(*_):
        raise PermissionError(13, "kullanimda")

    monkeypatch.setattr(md.os, "replace", kullanimda)
    assert arac.main([str(kok), "--isci", "0"]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1] == KULLANIMDA
    assert md.depo_yolu(db).read_bytes() == once and not list(db.parent.glob("*.tmp"))


def test_kapaliyken_ustune_yeniden_kurulur(kurulu, monkeypatch, capsys):
    from tools import metin_deposu_kur as arac

    kok, db, _ = kurulu
    monkeypatch.setenv("HUKUK_MCP_HOME", str(db.parent))
    assert arac.main([str(kok), "--isci", "0"]) == 0 and "OZET" in capsys.readouterr().out
