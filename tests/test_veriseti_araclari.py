"""tools/veriseti_indeksle.py ve tools/veriseti_karsilastir.py (S10). Ag yok: Bedesten httpx.MockTransport ile."""
import base64
import hashlib
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from hukuk_mcp import veriseti as vs  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402

KOK = Path(__file__).resolve().parent.parent


def _arac(ad):
    spec = importlib.util.spec_from_file_location(ad, KOK / "tools" / f"{ad}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


idx = _arac("veriseti_indeksle")
kar = _arac("veriseti_karsilastir")


def _html(daire, esas, karar, govde="Davanin reddine karar verilmistir."):
    return f"<html><body><b>{daire} {esas} E. , {karar} K.</b><p>{govde}</p></body></html>".encode()


# alt_kume -> [(document_id, daire, esas, karar, bedesten_html | None)]
KAYITLAR = {
    "yargitay": [(f"7000{i:02d}", "3. Hukuk Dairesi", f"2020/{100 + i}", f"2021/{200 + i}") for i in range(6)],
    "danistay": [(f"8000{i:02d}", "8. Daire", f"2019/{10 + i}", f"2020/{20 + i}") for i in range(3)],
    "emsal": [(f"9000{i:02d}", "Ankara 1. Asliye Hukuk Mahkemesi", f"2018/{5 + i}", f"2019/{6 + i}") for i in range(3)],
    "aym_bb": [("aaaa-bbbb", None, "2016/1", "2017/1")],
}


def _veri_kur(kok: Path, ham_ayni: set[str] = frozenset()):
    dosyalar = []
    for alt, kay in KAYITLAR.items():
        yol = f"data/{alt}/train-00000-of-00001.parquet"
        p = kok / yol
        p.parent.mkdir(parents=True, exist_ok=True)
        ham = {k[0]: _html(k[1] or "", k[2], k[3]) for k in kay}
        tablo = pa.table({
            "id": [f"{alt}:{k[0]}" for k in kay], "source": [alt] * len(kay), "document_id": [k[0] for k in kay],
            "court": [k[1] for k in kay], "esas_no": [k[2] for k in kay], "karar_no": [k[3] for k in kay],
            "karar_tarihi": ["2021-01-01"] * len(kay),
            "year": pa.array([2021] * len(kay), pa.int16()), "month": pa.array([1] * len(kay), pa.int8()),
            "text": [f"{k[1]} {k[2]} E. , {k[3]} K.\nDavanin reddine karar verilmistir." for k in kay],
            "text_len": pa.array([50] * len(kay), pa.int32()), "masked_count": pa.array([0] * len(kay), pa.int16()),
            "raw_sha256": ["sha256:" + hashlib.sha256(ham[k[0]] if k[0] in ham_ayni else b"baska").hexdigest() for k in kay],
        })
        pq.write_table(tablo, p, row_group_size=2)
        b = p.read_bytes()
        dosyalar.append({"path": yol, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()})
    return {"dataset": "x", "commit": vs.SABIT_COMMIT, "dosya_sayisi": len(dosyalar), "dosyalar": dosyalar}


class Bedesten:
    def __init__(self, bozuk: dict[str, object] | None = None):
        self.bozuk, self.istekler = bozuk or {}, []
        self.ham = {k[0]: _html(k[1] or "", k[2], k[3]) for v in KAYITLAR.values() for k in v}

    def __call__(self, req: httpx.Request):
        did = json.loads(req.content)["data"]["documentId"]
        self.istekler.append(did)
        b = self.bozuk.get(did)
        if b == 404:
            return httpx.Response(404, text="yok")
        if b == 429:
            return httpx.Response(429, headers={"Retry-After": "60"})
        icerik = b if isinstance(b, bytes) else self.ham[did]
        return httpx.Response(200, json={"data": {"content": base64.b64encode(icerik).decode(), "mimeType": "text/html",
                                                  "version": 1}, "metadata": {"FMTY": "SUCCESS"}})


@pytest.fixture
def ortam(tmp_path):
    kok, home = tmp_path / "veriseti", tmp_path / "home"
    home.mkdir()
    manifest = _veri_kur(kok, ham_ayni={"700000", "800000"})
    ayar = Settings(home=home, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=0)
    vs.indeks_kur(kok, ayar.veriseti_db, manifest, log=lambda *_: None)
    v, sebep = vs.Veriseti.ac(kok, ayar.veriseti_db, ayar.kopru_path)
    assert v, sebep
    yield ayar, v
    v.close()


async def _calistir(ayar, v, upstream, dagilim=None, tohum=7):
    cl = BedestenClient(ayar, transport=httpx.MockTransport(upstream), sleep=_nosleep)
    return await kar.karsilastir(v, ayar.veriseti_dir, cl, dagilim or {"yargitay": 4, "danistay": 2, "emsal": 2},
                                 tohum=tohum, log=lambda *_: None)


def test_indeksle_cli_manifestle_kurar(tmp_path, monkeypatch):
    kok, home = tmp_path / "v", tmp_path / "h"
    manifest = _veri_kur(kok)
    mf = tmp_path / "m.json"
    mf.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("HUKUK_MCP_HOME", str(home))
    assert idx.main([str(kok), "--manifest", str(mf)]) == 0
    v, sebep = vs.Veriseti.ac(kok, home / "veriseti.sqlite3", home / "k.json")
    assert v and v.kunye_sayisi == sum(len(x) for x in KAYITLAR.values())
    v.close()
    manifest["dosyalar"][0]["sha256"] = "0" * 64
    mf.write_text(json.dumps(manifest), encoding="utf-8")
    assert idx.main([str(kok), "--manifest", str(mf)]) == 1  # hash tutmazsa kurulmaz, eski dizin bozulmaz
    v, _ = vs.Veriseti.ac(kok, home / "veriseti.sqlite3", home / "k.json")
    assert v
    v.close()


def test_ornekleme_tabakali_tekrarsiz_ve_tohumla_ayni(ortam):
    _, v = ortam
    a = v.ornekle({"yargitay": 4, "danistay": 2, "emsal": 2}, tohum=3)
    b = v.ornekle({"yargitay": 4, "danistay": 2, "emsal": 2}, tohum=3)
    assert [x["document_id"] for x in a] == [x["document_id"] for x in b]
    assert len({x["document_id"] for x in a}) == 8
    assert sorted(x["alt_kume"] for x in a) == ["danistay"] * 2 + ["emsal"] * 2 + ["yargitay"] * 4
    assert all({"dosya", "satir_grubu", "satir"} <= set(x) for x in a)
    assert len(v.ornekle({"danistay": 10}, tohum=1)) == 3  # eldekinden fazlasi istenirse eldeki kadar
    with pytest.raises(ValueError):
        v.ornekle({"aym_bb": 1}, tohum=1)  # Bedesten kimligi tasimayan alt kume orneklenmez


async def test_hepsi_uyarsa_gecer_rapor_yazar(ortam):
    ayar, v = ortam
    r = await _calistir(ayar, v, Bedesten())
    assert r["gecti"] and not r["durdu"] and r["n"] == 8 and r["bulundu"] == 8 and r["kunye_uyumlu"] == 8
    assert r["kimlik_kanitli"] == 8 and r["kimlik_celisen"] == 0 and r["olcut_surumu"] == 2
    assert r["commit"] == vs.SABIT_COMMIT and r["hash_esit"] >= 1  # 700000/800000 ornekte varsa ham bayt ayni
    assert 0.0 <= r["benzerlik"]["min"] <= r["benzerlik"]["medyan"] <= 1.0
    assert {"ham_kb", "md_kb", "zlib_kb", "veriseti_kb"} <= set(r["boyut_ortalama"])
    sat = r["satirlar"][0]
    assert {"document_id", "alt_kume", "bulundu", "kimlik", "hash_esit", "benzerlik"} <= set(sat)
    assert "metin" not in json.dumps(r)  # rapora karar metni yazilmaz
    kar.rapor_yaz(r, ayar.kopru_path)
    assert v.kopru_durumu()["acik"] is False  # n=8 < 20: kopru acilmaz


async def test_metinde_numara_yoksa_ham_bayt_esitligi_kimligi_kanitlar(ortam):
    # Emsal/BAM kararlarinda Bedesten metni numaralari maskeler ("Esas-Karar No: ... - ..."); kimlik metinden
    # dogrulanamaz. Ham bayt veri setindekiyle birebir ayniysa kimlik kanitlidir; degilse gecmez.
    ayar, v = ortam
    ornek = v.ornekle({"yargitay": 4, "danistay": 2, "emsal": 2}, tohum=7)
    maskeli = "<html><body><p>Esas-Karar No: ... - ...</p><p>Davanin reddine.</p></body></html>".encode()
    aday = next(x for x in ornek if x["document_id"] not in {"700000", "800000"})
    up = Bedesten({aday["document_id"]: maskeli})
    r = await _calistir(ayar, v, up)
    assert r["kimlik_kanitli"] == 7 and not r["gecti"]  # metin numarasiz ve hash farkli: kanit yok
    kar_satir = next(s for s in r["satirlar"] if s["document_id"] == aday["document_id"])
    assert kar_satir["kimlik"] == "dogrulanamadi" and kar_satir["kimlik_kaniti"] is None
    r2 = kar.yeniden_degerlendir(r | {"satirlar": [s | ({"hash_esit": True} if s is kar_satir else {}) for s in r["satirlar"]]})
    assert r2["kimlik_kanitli"] == 8 and r2["gecti"] and r2["olcut_surumu"] == 2
    assert next(s for s in r2["satirlar"] if s["document_id"] == aday["document_id"])["kimlik_kaniti"] == "ham_bayt"


async def test_bulunamayan_ya_da_kimligi_celisen_karar_gecirmez(ortam):
    ayar, v = ortam
    ornek = [x["document_id"] for x in v.ornekle({"yargitay": 4, "danistay": 2, "emsal": 2}, tohum=7)]
    r = await _calistir(ayar, v, Bedesten({ornek[0]: 404}))
    assert not r["gecti"] and r["bulundu"] == 7
    r = await _calistir(ayar, v, Bedesten({ornek[1]: _html("3. Hukuk Dairesi", "2011/1", "2012/2")}))
    assert not r["gecti"] and r["kunye_uyumlu"] == 7 and r["kimlik_celisen"] == 1
    # celisen satir ham bayti tutsa bile gecmez: celiski kanittan agir basar
    r3 = kar.yeniden_degerlendir(r | {"satirlar": [s | {"hash_esit": True} for s in r["satirlar"]]})
    assert not r3["gecti"] and r3["kimlik_celisen"] == 1


async def test_429_gelince_durur_baska_istek_gitmez(ortam):
    ayar, v = ortam
    ornek = [x["document_id"] for x in v.ornekle({"yargitay": 4, "danistay": 2, "emsal": 2}, tohum=7)]
    up = Bedesten({ornek[2]: 429})
    r = await _calistir(ayar, v, up)
    assert r["durdu"] and not r["gecti"] and "429" in r["sebep"] and up.istekler == ornek[:3]


async def test_yirmilik_gecen_rapor_kopruyu_acar(tmp_path):
    # Kopru kapisi yalniz >= 20 kararlik gecen raporla acilir: 20 satirlik veri setiyle uc uca
    global KAYITLAR
    eski = KAYITLAR
    KAYITLAR = {"yargitay": [(f"71{i:04d}", "3. Hukuk Dairesi", f"2020/{300 + i}", f"2021/{400 + i}") for i in range(20)]}
    try:
        kok, home = tmp_path / "v", tmp_path / "h"
        home.mkdir()
        m = _veri_kur(kok)
        ayar = Settings(home=home, veriseti_dir=kok, rate_refill_s=0.001, retry_backoff_s=0.0, retries=0)
        vs.indeks_kur(kok, ayar.veriseti_db, m, log=lambda *_: None)
        v, _ = vs.Veriseti.ac(kok, ayar.veriseti_db, ayar.kopru_path)
        r = await _calistir(ayar, v, Bedesten(), dagilim={"yargitay": 20})
        assert r["gecti"] and r["n"] == 20
        kar.rapor_yaz(r, ayar.kopru_path)
        assert v.kopru_durumu()["acik"] is True
        v.close()
    finally:
        KAYITLAR = eski


def test_dilim_olcumu_sayilari_doner_metin_yazmaz(tmp_path):
    olcer = _arac("veriseti_dilim_olc")
    kok = tmp_path / "v"
    _veri_kur(kok)
    r = olcer.olc(kok, tmp_path / "gecici", dosya="data/yargitay/train-00000-of-00001.parquet", satir_grubu=9,
                  sorgular=("reddine", "yok boyle"), toplam_satir=60, katlama_ornek_mb=0.001)
    assert r["dilim"]["satir"] == 6 and r["dilim"]["satir_grubu"] == 3
    assert r["pyarrow_tarama"]["sorgular"]["s1"]["eslesen"] == 6 and r["pyarrow_tarama"]["sorgular"]["s2"]["eslesen"] == 0
    assert r["fts5"]["sorgular"]["s1"]["eslesen"] == 6 and r["fts5"]["sorgular"]["s2"]["eslesen"] == 0
    assert r["fts5"]["disk_mb"] > 0 and r["fts_fold"]["mb_sn"]
    assert r["fts5_icerksiz"]["sorgular"]["s1"]["eslesen"] == 6 and 0 < r["fts5_icerksiz"]["disk_mb"] <= r["fts5"]["disk_mb"]
    assert "Davanin" not in json.dumps(r) and not any((tmp_path / "gecici").iterdir())  # gecici FTS silindi
