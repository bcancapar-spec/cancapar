"""Butun veri setinin icerksiz kelime dizini (kullanici karari 2026-12-22; TASARIM 17.1 kural 4 degisti).

Dizin yalniz kelime koklerini ve satir numarasini tasir; metin parquet'te kalir. Olay aramasi dizinle daire istemez.
"""
import json
import sqlite3

import httpx
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import kelime_dizini as kd  # noqa: E402
from hukuk_mcp import olay as ol  # noqa: E402
from hukuk_mcp import veriseti as vs  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402
from tests import test_veriseti_dilim as dl  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_olay import OLAY, SATIRLAR, Anlam  # noqa: E402


@pytest.fixture
def kurulu(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "SATIRLAR", SATIRLAR)
    kok, db = dl._kur(tmp_path)
    r = kd.kur(kok, db, isci=0, log=lambda *_: None)
    return kok, db, r


def _ac(kok, db, tmp_path):
    v, sebep = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    assert v, sebep
    return v


# ------------------------------------------------------------------ kurulum
def test_dizin_butun_satirlari_kapsar_ve_metin_tasimaz(kurulu, tmp_path):
    kok, db, r = kurulu
    yol = kd.dizin_yolu(db)
    assert r["satir"] == len(SATIRLAR) + len(dl.AYM) and yol.is_file() and not yol.with_name(yol.name + ".tmp").exists()
    ham = yol.read_bytes().decode("utf-8", "ignore")
    assert "tahliye etmediğini" not in ham and "taahhüde rağmen" not in ham  # cumle diske yazilmaz


def test_kokler_sorgudaki_koklerle_ayni():
    m = "Kiracının İŞYERİ için 2020/15 sayılı KİRACI tahliyesi, ANKARA'da"
    assert set(ol.kokler(m)) <= set(kd.metin_kokleri(m).split())
    assert "2020" not in kd.metin_kokleri(m)


def test_ara_daire_yil_ve_kume_suzer(kurulu, tmp_path):
    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    kim = lambda ids: [v._db.execute("SELECT document_id FROM kunye WHERE rowid=?", (i,)).fetchone()[0] for i in ids]  # noqa: E731
    d = v.kelime
    assert set(kim(d.ara([["tahli"]], 10)[0])) == {"700001", "700003", "aaaa-0001", "aaaa-0002"}
    assert set(kim(d.ara([["tahli"]], 10, birim_kodu="H3")[0])) == {"700001", "700003"}
    assert kim(d.ara([["tahli"]], 10, birim_kodu="H3", yil=2021)[0]) == ["700001"]
    assert set(kim(d.ara([["tahli"]], 10, alt_kumeler=("aym_bb",))[0])) == {"aaaa-0001", "aaaa-0002"}
    assert kim(d.ara([["tahli"]], 10, alt_kumeler=("aym_bb",), yil=2020)[0]) == ["aaaa-0002"]  # AYM: yil karar tarihinden
    assert d.ara([["yokki"], []], 10) == [[], []]
    v.close()


def test_dairelerde_ara_tek_tek_aramayla_ayni_ve_ayni_anda(kurulu, tmp_path):
    """Dort dairenin aramasi ayni anda, ayri baglantilarla yapilir; sonuc sirayla aramayla bire bir aynidir."""
    kok, db, _ = kurulu
    v = _ac(kok, db, tmp_path)
    listeler, birimler = [["tahli", "kirac"], ["kirac"], []], ["H3", "H4", "H9", "H6"]
    for ek in ({}, {"yil": 2020}, {"en_eski_yil": 2021}):
        assert v.kelime.dairelerde_ara(listeler, 5, birimler, **ek) == [v.kelime.ara(listeler, 5, birim_kodu=b, **ek) for b in birimler]
    assert v.kelime.dairelerde_ara(listeler, 5, ["H3"])[0][0] and v.kelime.dairelerde_ara(listeler, 5, []) == []
    assert len(v.kelime._baglantilar) == min(kd.BAGLANTI_TAVANI, len(birimler) * 2)  # bos liste baglanti acmaz
    v.close()


def test_kaynak_degisirse_dizin_kapali(kurulu, tmp_path):
    kok, db, _ = kurulu
    c = sqlite3.connect(kd.dizin_yolu(db))
    c.execute("UPDATE meta SET deger='baska' WHERE anahtar='commit'")
    c.commit()
    c.close()
    v = _ac(kok, db, tmp_path)
    assert v.kelime is None and "yeniden kurun" in v.kelime_sebep
    v.close()


def test_yarim_kurulum_eski_dizini_bozmaz(kurulu, monkeypatch):
    kok, db, _ = kurulu
    once = kd.dizin_yolu(db).read_bytes()
    monkeypatch.setattr(kd, "_grup_kokleri", lambda *_: (_ for _ in ()).throw(RuntimeError("bozuk")))
    with pytest.raises(RuntimeError):
        kd.kur(kok, db, isci=0, log=lambda *_: None)
    assert kd.dizin_yolu(db).read_bytes() == once


# ------------------------------------------------------------------ arac
@pytest.fixture
def ksrv(kurulu, tmp_path, fake):
    kok, db, _ = kurulu
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2)
    st = Store(ayar.db_path)
    k = Anlam()
    yield create_server(ayar, store=st, client=BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep),
                        kodlayici=lambda: k), fake
    st.close()


async def test_olay_daire_vermeden_butun_dairelerde_arar(ksrv):
    srv, fake = ksrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye, kira", olay=OLAY)
    assert {x["esas_no"] for x in r["sonuclar"] if x["ilgi_sirasi"] <= 2} == {"2020/1", "2019/3"}
    d = r["dilim"]
    assert d["birim_kodu"] is None and d["satir"] == len(SATIRLAR) + len(dl.AYM) and d["kaynak"] == "kelime_dizini"
    assert d["kapsam_disi_yil"] == 0
    assert fake.search_calls == 1 and {x["kaynak"] for x in r["resmi"]["sonuclar"]} == {"bedesten"}  # canli kol: test_olay_canli.py
    assert any(n["daire"] == "3. Hukuk Dairesi" and n["karar"] == 3 for n in d["daireler"])  # adaylarin daire dagilimi


def test_daire_oyu_ust_siradaki_daireyi_one_alir():
    birim = {1: "H3", 2: "H4", 3: "H4", 4: None, 5: "H3"}
    assert kd.daire_oyu([[1, 5], [2]], birim, 5) == ["H3", "H4"]
    assert kd.daire_oyu([[4]], birim, 5) == []  # kodu taninmayan mahkeme oy tasimaz
    assert kd.daire_oyu([[2, 3, 1]], birim, 1) == ["H4"]


async def test_daire_verilmezse_bulunan_dairelerde_ayrica_aranir(ksrv, monkeypatch):
    """Genel listeye giremeyen karar, olayin yogunlastigi dairede ikinci aramayla aday olur."""
    srv, _ = ksrv
    monkeypatch.setattr(vs, "GENEL_ADAY", 1)
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye, kira", olay=OLAY)
    assert {"2020/1", "2019/3"} <= {x["esas_no"] for x in r["sonuclar"]}
    assert r["dilim"]["aranan_daireler"][0] == "H3"


async def test_olay_daireyle_ve_yilla_dizinden(ksrv):
    srv, _ = ksrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, daire="H3", yil=2020)
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2019/3"] and r["dilim"]["yil"] == 2020


async def test_olay_en_eski_yil_eski_karari_disarida_birakir(ksrv):
    srv, _ = ksrv
    for ek in ({}, {"daire": "H3"}):
        r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, en_eski_yil=2021, **ek)
        assert "2020/1" in {x["esas_no"] for x in r["sonuclar"]}
        assert all(x["karar_tarihi"].endswith("2021") for x in r["sonuclar"]) and r["dilim"]["en_eski_yil"] == 2021
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, en_eski_yil=2030)
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["en_eski_yil"]


async def test_olay_eslesme_yoksa_bos_doner(ksrv):
    srv, _ = ksrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="zeplin", olay="Zeplin hangarı çökmüş, pilot şikayetçi.")
    assert r["sonuc_sayisi"] == 0 and "hata" not in r


async def test_kaynak_durumu_dizini_soyler(ksrv):
    srv, _ = ksrv
    y = (await call(srv, "kaynak_durumu"))["yetenekler"]["veriseti"]
    assert y["kelime_dizini"] == "acik"
    assert "tahliye" not in json.dumps(y)
