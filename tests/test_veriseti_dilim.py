"""Veri setinde dilim taramasi (TASARIM 17.1 kural 4; kullanici karari 2026-12-19).

ictihat_onbellekte_ara: kaynak=veriseti|hepsi ve daire/yil verilince kunye dizininden dilim secilir, yalniz o satir
gruplarinin metni okunur ve taranir. Metin dizinlenmez. Sonuclar teyit degildir (kaynak=veriseti, teyit=false).
"""
import hashlib
from pathlib import Path

import httpx
import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from hukuk_mcp import veriseti as vs  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_veriseti import _kopru_yaz  # noqa: E402

SATIRLAR = [  # document_id, daire, esas, karar, tarih, metin
    ("600001", "3. Hukuk Dairesi", "2020/1", "2021/1", "2021-03-01",
     "Kira sözleşmesiyle aynı anda alınan TAHLİYE\nTAAHHÜDÜ geçersizdir."),
    ("600002", "3. Hukuk Dairesi", "2020/2", "2021/2", "2021-04-01", "Kıdem tazminatı giydirilmiş ücretle hesaplanır."),
    ("600003", "3. Hukuk Dairesi", "2019/3", "2020/3", "2020-05-01", "Tahliye taahhüdü yazılı olmalıdır."),
    ("600004", "4. Hukuk Dairesi", "2020/4", "2021/4", "2021-06-01", "Tahliye taahhüdü ile ilgili tazminat istemi."),
    ("600005", "3. Hukuk Dairesi", "2020/5", "2021/5", "2021-07-01", "Tahliye davasında kira bedeli taahhüdü tartışılmıştır."),
]


AYM = [  # AYM bireysel basvuru: karar_no yok, birim kodu yok; yil karar tarihinden
    ("aaaa-0001", "İkinci Bölüm", "2019/100", None, "2021-05-01", "Tahliye taahhüdü nedeniyle mülkiyet hakkının ihlal edildiğine."),
    ("aaaa-0002", "Birinci Bölüm", "2018/50", None, "2020-02-01", "Tahliye taahhüdü ile ilgili başvurunun kabul edilemez olduğuna."),
]


def _tablo(alt, s):
    return pa.table({
        "id": [f"{alt}:{r[0]}" for r in s], "source": [alt] * len(s), "document_id": [r[0] for r in s],
        "court": [r[1] for r in s], "esas_no": [r[2] for r in s], "karar_no": [r[3] for r in s],
        "karar_tarihi": [r[4] for r in s], "year": pa.array([int(r[4][:4]) for r in s], pa.int16()),
        "month": pa.array([int(r[4][5:7]) for r in s], pa.int8()), "text": [r[5] for r in s],
        "text_len": pa.array([len(r[5]) for r in s], pa.int32()), "masked_count": pa.array([0] * len(s), pa.int16()),
        "raw_sha256": ["sha256:" + hashlib.sha256(r[0].encode()).hexdigest() for r in s],
    })


def _kur(tmp_path: Path):
    kok = tmp_path / "veriseti"
    dosyalar = []
    for alt, satirlar in (("yargitay", SATIRLAR), ("aym_bb", AYM)):
        yol = f"data/{alt}/train-00000-of-00001.parquet"
        p = kok / yol
        p.parent.mkdir(parents=True)
        pq.write_table(_tablo(alt, satirlar), p, row_group_size=2)
        b = p.read_bytes()
        dosyalar.append({"path": yol, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()})
    manifest = {"dataset": "x", "commit": vs.SABIT_COMMIT, "dosya_sayisi": len(dosyalar), "dosyalar": dosyalar}
    db = tmp_path / "home" / "veriseti.sqlite3"
    db.parent.mkdir()
    vs.indeks_kur(kok, db, manifest, log=lambda *_: None)
    return kok, db


@pytest.fixture
def dsrv(tmp_path, fake):
    kok, db = _kur(tmp_path)
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2)
    st = Store(ayar.db_path)
    cl = BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep)
    yield create_server(ayar, store=st, client=cl), ayar, st, fake
    st.close()


def test_dilim_secimi_kunye_tablosunu_bastan_taramaz(tmp_path):
    """Olcum 2026-12-21: daire indeksi yokken 47 bin kararlik dilimin kunyesi 16 sn suruyordu (11 milyon satir taramasi)."""
    kok, db = _kur(tmp_path)
    v, _ = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    for birim, alt in (("H3", None), (None, ("aym_bb",))):
        kosul, deger = v._dilim_kosulu(birim, alt)
        plan = " ".join(r["detail"] for r in v._db.execute(
            f"EXPLAIN QUERY PLAN SELECT rowid, * FROM kunye WHERE {' AND '.join(kosul)}", deger))
        assert "SEARCH" in plan and "SCAN" not in plan, plan
    assert [s["document_id"] for s in v._dilim_satirlari(None, ("aym_bb",), None)] == ["aaaa-0001", "aaaa-0002"]
    v.close()


def test_eski_dizine_daire_indeksi_yerinde_eklenir(tmp_path):
    import sqlite3

    kok, db = _kur(tmp_path)
    c = sqlite3.connect(db)
    c.execute("DROP INDEX kunye_birim")
    c.commit()
    c.close()
    assert vs.birim_indeksi_ekle(db) is True and vs.birim_indeksi_ekle(db) is False  # ikinci kez is yapmaz
    v, sebep = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    assert v and not sebep and len(v._dilim_satirlari("H3", None, 2021)) == 3
    v.close()
    with pytest.raises(vs.VerisetiHatasi):
        vs.birim_indeksi_ekle(tmp_path / "olmayan.sqlite3")


async def test_dilim_daire_yil_ve_kelime_and(dsrv):
    srv, _, _, fake = dsrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="veriseti", daire="3. Hukuk Dairesi", yil=2021)
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2020/5", "2020/1"]  # yeni tarih once; buyuk harf/satir sonu katlanir
    for x in r["sonuclar"]:
        assert x["kaynak"] == "veriseti" and x["teyit"] is False and "id" not in x and x["parca"]
    assert "TAHLİYE" in r["sonuclar"][1]["parca"]
    d = r["dilim"]
    assert d["birim_kodu"] == "H3" and d["yil"] == 2021 and d["satir"] == 3 and d["eslesen"] == 2 and d["sure_sn"] >= 0
    assert "veriseti_kopru_kapali" in r["uyari_kodlari"] and r["veri_notu"]
    assert fake.doc_calls == 0  # ag yok


async def test_dilim_tirnakli_ifade_bitisik_arar(dsrv):
    srv, *_ = dsrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu='"tahliye taahhüdü"', kaynak="veriseti", daire="H3", yil=2021)
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2020/1"]


async def test_dilim_yalniz_daire_ya_da_yalniz_yil(dsrv):
    srv, *_ = dsrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="veriseti", daire="H3")
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2020/5", "2020/1", "2019/3"] and r["dilim"]["satir"] == 4
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="veriseti", yil=2021)
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2020/5", "2020/4", "2020/1"]


async def test_dilimsiz_kelime_sorgusu_eskisi_gibi(dsrv):
    srv, *_ = dsrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="veriseti")
    assert r["hata"] == "gecersiz_girdi" and "daire" in r["mesaj"] and "tahliye" not in r["mesaj"]
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="hepsi")
    assert "veriseti_yalniz_numara" in r["uyari_kodlari"] and "dilim" not in r


async def test_dilim_taninmayan_daire_ve_tavan(dsrv, monkeypatch):
    srv, *_ = dsrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", kaynak="veriseti", daire="Olmayan Daire")
    assert r["hata"] == "gecersiz_girdi" and "daire" in r["alanlar"]
    monkeypatch.setattr(vs, "DILIM_SATIR_TAVANI", 2)
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", kaynak="veriseti", daire="H3")
    assert r["hata"] == "gecersiz_girdi" and "daralt" in r["mesaj"]


async def test_dilim_kopru_acikken_kimlik_ve_hepsi(dsrv):
    srv, ayar, st, _ = dsrv
    _kopru_yaz(ayar.kopru_path)
    st.put_doc("1", "text/html", b"x", "Tahliye taahhüdü yerel onbellekte.", "u")
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="hepsi", daire="H3", yil=2021, limit=2)
    assert [(x["kaynak"], x.get("id")) for x in r["sonuclar"]] == [("yerel", "1"), ("veriseti", "600005")]
    assert "veriseti_kopru_kapali" not in r["uyari_kodlari"]


async def test_dilim_aym_yerel_veri_setinde(dsrv):
    srv, ayar, *_ = dsrv
    _kopru_yaz(ayar.kopru_path)  # kopru acik olsa da AYM kimligi Bedesten kimligi degil: id verilmez
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="veriseti", daire="AYM")
    assert [(x["alt_kume"], x["esas_no"]) for x in r["sonuclar"]] == [("aym_bb", "2019/100"), ("aym_bb", "2018/50")]
    assert all(x["teyit"] is False and "id" not in x for x in r["sonuclar"])
    assert r["dilim"]["alt_kume"] == ["aym_bb", "aym_norm"] and r["dilim"]["satir"] == 2
    assert any("Anayasa" in n for n in r["notlar"])
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="veriseti", daire="AYM bireysel", yil=2021)
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2019/100"]
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü", kaynak="veriseti", yil=2021)
    assert "aym_bb" not in {x["alt_kume"] for x in r["sonuclar"]}  # yalniz yil: AYM ayrica secilir
