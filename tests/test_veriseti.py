"""S10b: veri seti baglantisi (TASARIM 17 S10b, 17.1). Kunye dizini yalniz kunye sutunlarindan kurulur; manifest hash'i
tutmazsa kurulmaz; sunucu dizini salt-okunur acar, dosyalar degismisse kapali kalir; kopru (belge_id) 20 kararlik
karsilastirma gecmeden kapalidir; veri seti sonucu hicbir zaman teyit degildir."""
import ast
import base64
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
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

KOK = Path(__file__).resolve().parent.parent
SATIRLAR = {
    "yargitay": [
        ("1200912600", "Hukuk Genel Kurulu", "2017/1258", "2025/693", "2025-11-05"),
        ("300001", "11. Hukuk Dairesi", "2021/35162", "2021/9017", "2021-10-05"),
        ("300003", "Hukuk Genel Kurulu", "2007/5-859", "2007/987", "2007-12-12"),
        ("500001", "3. Hukuk Dairesi", "2020/100", "2021/5", "2021-01-10"),
        ("500002", "4. Hukuk Dairesi", "2020/100", "2021/7", "2021-02-10"),
        ("1198050700", "10. Ceza Dairesi", "2019/2350", "2025/12221", "2025-11-25"),
    ],
    "danistay": [("400001", "8. Daire", "2022/3157", "2023/4001", "2023-03-01")],
    "emsal": [("1187503400", "Antalya 2. Asliye Ticaret Mahkemesi", "2012/162", "2026/34", "2026-01-13")],
    "aym_norm": [("e50a9288-6a5b-b920-e04e-43e88f8586ad", None, "1962/18", "1962/7", "1962-09-05")],
}


def _parquet_yaz(kok: Path) -> dict:
    dosyalar = []
    for kaynak, satirlar in SATIRLAR.items():
        yol = f"data/{kaynak}/train-00000-of-00001.parquet"
        p = kok / yol
        p.parent.mkdir(parents=True, exist_ok=True)
        tablo = pa.table({
            "id": [f"{kaynak}:{s[0]}" for s in satirlar], "source": [kaynak] * len(satirlar),
            "document_id": [s[0] for s in satirlar], "court": [s[1] for s in satirlar],
            "esas_no": [s[2] for s in satirlar], "karar_no": [s[3] for s in satirlar],
            "karar_tarihi": [s[4] for s in satirlar],
            "year": pa.array([int(s[4][:4]) for s in satirlar], pa.int16()),
            "month": pa.array([int(s[4][5:7]) for s in satirlar], pa.int8()),
            "text": [f"{s[1]} {s[2]} E. , {s[3]} K. metin" for s in satirlar],
            "text_len": pa.array([10] * len(satirlar), pa.int32()), "masked_count": pa.array([0] * len(satirlar), pa.int16()),
            "raw_sha256": ["sha256:" + hashlib.sha256(s[0].encode()).hexdigest() for s in satirlar],
        })
        pq.write_table(tablo, p, row_group_size=2)
        veri = p.read_bytes()
        dosyalar.append({"path": yol, "size": len(veri), "sha256": hashlib.sha256(veri).hexdigest()})
    return {"dataset": "mrfg/turkish-court-decisions", "commit": vs.SABIT_COMMIT, "dosya_sayisi": len(dosyalar), "dosyalar": dosyalar}


@pytest.fixture
def veri(tmp_path):
    kok = tmp_path / "veriseti"
    manifest = _parquet_yaz(kok)
    db = tmp_path / "home" / "veriseti.sqlite3"
    db.parent.mkdir()
    return kok, manifest, db


@pytest.fixture
def kurulu(veri):
    kok, manifest, db = veri
    vs.indeks_kur(kok, db, manifest, log=lambda *_: None)
    return kok, manifest, db


def _kopru_yaz(yol: Path, **degisen):
    rapor = {"commit": vs.SABIT_COMMIT, "n": 20, "kunye_uyumlu": 19, "kimlik_kanitli": 20, "kimlik_celisen": 0,
             "olcut_surumu": 2, "gecti": True} | degisen
    yol.write_text(json.dumps(rapor), encoding="utf-8")


# ------------------------------------------------------------------ dizin kurma

def test_sabit_commit_manifestle_ayni():
    m = json.loads((KOK / "src" / "hukuk_mcp" / "arsiv_dosyalari.json").read_text(encoding="utf-8"))
    assert vs.SABIT_COMMIT == m["commit"]


def test_modul_ust_duzeyde_pyarrow_yuklemez():
    agac = ast.parse((KOK / "src" / "hukuk_mcp" / "veriseti.py").read_text(encoding="utf-8"))
    ust = [n for n in agac.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    adlar = {a.name for n in ust for a in n.names} | {n.module for n in ust if isinstance(n, ast.ImportFrom)}
    assert not any(a and a.startswith("pyarrow") for a in adlar)  # sunucu pyarrow olmadan acilir; yalniz kurucu kullanir


def test_dizin_yalniz_kunye_sutunlarini_okur(veri, monkeypatch):
    kok, manifest, db = veri
    okunan = []
    asil = pq.ParquetFile.read_row_group

    def izle(self, i, columns=None, **kw):
        okunan.append(tuple(columns or ()))
        return asil(self, i, columns=columns, **kw)

    monkeypatch.setattr(pq.ParquetFile, "read_row_group", izle)
    r = vs.indeks_kur(kok, db, manifest, log=lambda *_: None)
    assert r["satir"] == sum(len(v) for v in SATIRLAR.values()) and r["dosya"] == len(SATIRLAR)
    assert okunan and all(c and "text" not in c for c in okunan)


@pytest.mark.parametrize("bozma", ["hash", "boyut", "eksik", "commit"])
def test_manifest_tutmazsa_dizin_kurulmaz(veri, bozma):
    kok, manifest, db = veri
    if bozma == "hash":
        manifest["dosyalar"][0]["sha256"] = "0" * 64
    elif bozma == "boyut":
        manifest["dosyalar"][0]["size"] += 1
    elif bozma == "eksik":
        manifest["dosyalar"].append({"path": "data/yok/x.parquet", "size": 1, "sha256": "0" * 64})
    else:
        manifest["commit"] = "baska"
    with pytest.raises(vs.VerisetiHatasi):
        vs.indeks_kur(kok, db, manifest, log=lambda *_: None)
    assert not db.exists() and not list(db.parent.glob("*.tmp"))


def test_manifest_yolu_kok_disina_cikamaz(veri):
    kok, manifest, db = veri
    manifest["dosyalar"][0]["path"] = "../disari.parquet"
    with pytest.raises(vs.VerisetiHatasi):
        vs.indeks_kur(kok, db, manifest, log=lambda *_: None)


# ------------------------------------------------------------------ acma ve kapali sebepleri

def test_acma_kapali_sebepleri(kurulu, tmp_path):
    kok, manifest, db = kurulu
    kopru = db.parent / "veriseti_kopru.json"
    v, sebep = vs.Veriseti.ac(None, db, kopru)
    assert v is None and "HUKUK_VERISETI_DIR" in sebep
    v, sebep = vs.Veriseti.ac(kok, tmp_path / "yok.sqlite3", kopru)
    assert v is None and "arsiv_kur=true" in sebep
    v, sebep = vs.Veriseti.ac(tmp_path / "baska_kok", db, kopru)
    assert v is None and "klasor" in sebep
    v, sebep = vs.Veriseti.ac(kok, db, kopru)
    assert v is not None and sebep == ""
    v.close()
    hedef = kok / manifest["dosyalar"][0]["path"]
    hedef.write_bytes(hedef.read_bytes() + b"x")  # dosya degisti: ucuz denetim (boyut/zaman) yakalar
    v, sebep = vs.Veriseti.ac(kok, db, kopru)
    assert v is None and "degismis" in sebep


def test_dizin_salt_okunur_acilir(kurulu):
    kok, _, db = kurulu
    v, _ = vs.Veriseti.ac(kok, db, db.parent / "k.json")
    with pytest.raises(Exception):
        v._db.execute("DELETE FROM kunye")
    v.close()


# ------------------------------------------------------------------ kunye arama

@pytest.fixture
def acik(kurulu):
    kok, _, db = kurulu
    v, sebep = vs.Veriseti.ac(kok, db, db.parent / "veriseti_kopru.json")
    assert v, sebep
    yield v
    v.close()


def test_kunye_bul_esas_karar_ve_daire(acik):
    r = acik.kunye_bul(esas_no="2021/35162")
    assert [x["document_id"] for x in r] == ["300001"]
    x = r[0]
    assert x["kaynak"] == "veriseti" and x["teyit"] is False and x["birim_kodu"] == "H11"
    assert x["karar_tarihi"] == "05.10.2021" and x["alt_kume"] == "yargitay"
    assert [x["document_id"] for x in acik.kunye_bul(karar_no=" 2007 / 987 ")] == ["300003"]
    assert [x["birim_kodu"] for x in acik.kunye_bul(esas_no="2007/5-859")] == ["HGK"]
    assert {x["document_id"] for x in acik.kunye_bul(esas_no="2020/100")} == {"500001", "500002"}
    assert [x["document_id"] for x in acik.kunye_bul(birim_kodu="H4", esas_no="2020/100")] == ["500002"]
    assert acik.kunye_bul(birim_kodu="H5", esas_no="2020/100") == []
    assert [x["birim_kodu"] for x in acik.kunye_bul(esas_no="2022/3157")] == ["D8"]  # Danistay dairesi D, H degil
    assert [x["birim_kodu"] for x in acik.kunye_bul(esas_no="2012/162")] == [None]  # yerel mahkeme: kod tahmini yok
    assert acik.kunye_bul(esas_no="2099/1") == []
    with pytest.raises(ValueError):
        acik.kunye_bul()


def test_kopru_yalniz_gecen_karsilastirmayla_acilir(acik):
    yol = acik.kopru_yolu
    assert acik.kopru_durumu()["acik"] is False
    for degisen in ({"gecti": False}, {"commit": "baska"}, {"n": 19, "kimlik_kanitli": 19}, {"kimlik_kanitli": 19},
                    {"kimlik_celisen": 1}, {"olcut_surumu": 1}, {"kimlik_kanitli": None}):
        _kopru_yaz(yol, **degisen)
        assert acik.kopru_durumu()["acik"] is False, degisen
    yol.write_text("{bozuk", encoding="utf-8")
    assert acik.kopru_durumu()["acik"] is False
    _kopru_yaz(yol)
    assert acik.kopru_durumu()["acik"] is True


def test_bedesten_kimlik_alani_yalniz_bedesten_alt_kumeleri(acik):
    assert acik.kunye_bul(esas_no="1962/18")[0]["bedesten_kimligi_olabilir"] is False
    assert acik.kunye_bul(esas_no="2012/162")[0]["bedesten_kimligi_olabilir"] is True


# ------------------------------------------------------------------ sunucu

DOC_300001 = ("<html><body><b>11. Hukuk Dairesi 2021/35162 E. , 2021/9017 K.</b>"
              "<p>Haklı sebeple ortaklıktan çıkarma, ancak son çare olarak başvurulabilecek bir yoldur.</p>"
              "<p>05.10.2021 tarihinde oybirliğiyle karar verildi.</p></body></html>").encode()


class Upstream:
    def __init__(self, fake):
        self.fake, self.belge_istekleri, self.arama_istekleri = fake, [], 0
        self.belgeler: dict[str, bytes] = {"300001": DOC_300001}
        self.belge_hata: list[int] = []  # siradaki belge istekleri icin HTTP durum kodu (503, 429, 403)

    def __call__(self, req: httpx.Request):
        if req.url.path.endswith("/getDocumentContent"):
            did = json.loads(req.content)["data"]["documentId"]
            self.belge_istekleri.append(did)
            if self.belge_hata:
                return httpx.Response(self.belge_hata.pop(0), headers={"Retry-After": "30"}, text="hata")
            if did in self.belgeler:
                return httpx.Response(200, json={"data": {"content": base64.b64encode(self.belgeler[did]).decode(),
                                                          "mimeType": "text/html", "version": 1}, "metadata": {}})
        if req.url.path.endswith("/searchDocuments"):
            self.arama_istekleri += 1
        return self.fake.handler(req)


@pytest.fixture
def vs_server(kurulu, tmp_path, fake):
    kok, _, db = kurulu
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0,
                    retries=2, page_chars=200)
    up = Upstream(fake)
    st = Store(ayar.db_path)
    cl = BedestenClient(ayar, transport=httpx.MockTransport(up), sleep=_nosleep)
    yield create_server(ayar, store=st, client=cl), up, ayar
    st.close()


def test_ayni_anda_okuyanlar_birbirinin_satirini_almaz(kurulu, tmp_path):
    # Tek baglantiyi kilitsiz paylasan iki arama yanlis ya da eksik satir aliyordu (24.12.2026: 13.245 sorguda 202 bozuk sonuc).
    kok, _, db = kurulu
    v, sebep = vs.Veriseti.ac(kok, db, tmp_path / "kopru.json")
    assert v, sebep
    kimlikler = [r[0] for r in sqlite3.connect(db).execute(
        f"SELECT document_id FROM kunye WHERE alt_kume IN ({','.join('?' * len(vs.BEDESTEN_ALT_KUMELERI))}) "
        "GROUP BY document_id HAVING COUNT(*)=1", tuple(vs.BEDESTEN_ALT_KUMELERI))]
    dogru = {k: v.kimlikle_bul(k) for k in kimlikler}
    assert len(kimlikler) >= 2 and all(dogru.values())

    def oku(t: int) -> list[str]:
        bozuk = []
        for i in range(1500):
            k = kimlikler[(i + t) % len(kimlikler)]
            try:
                if v.kimlikle_bul(k) != dogru[k] or v.arsivdekiler([k]) != {k}:
                    bozuk.append("yanlis satir")
            except Exception as e:  # noqa: BLE001 - bozulmanin turu degisir (IndexError, InterfaceError, SystemError)
                bozuk.append(type(e).__name__)
        return bozuk

    with ThreadPoolExecutor(4) as havuz:
        assert [b for liste in havuz.map(oku, range(4)) for b in liste] == []
    v.close()


async def test_kaynak_durumu_veriseti_acik_ve_kopru(vs_server):
    srv, _, ayar = vs_server
    r = await call(srv, "kaynak_durumu")
    v = r["yetenekler"]["veriseti"]
    assert v["durum"] == "acik" and v["kopru"] == "kapali" and v["kunye_sayisi"] == sum(len(x) for x in SATIRLAR.values())
    _kopru_yaz(ayar.kopru_path)
    r = await call(srv, "kaynak_durumu")
    assert r["yetenekler"]["veriseti"]["kopru"] == "acik"


async def test_kaynak_durumu_veriseti_tanimsiz(server):
    r = await call(server, "kaynak_durumu")
    assert r["yetenekler"]["veriseti"]["durum"] == "kapali" and "HUKUK_VERISETI_DIR" in r["yetenekler"]["veriseti"]["sebep"]


async def test_dogrula_kopru_kapaliyken_aday_verir_kimlik_vermez(vs_server):
    srv, up, _ = vs_server
    r = await call(srv, "ictihat_dogrula", daire="H11", esas_no="2021/35162")
    assert r["sonuc"] == "BELIRSIZ" and r["kunye_durumu"] == "veriseti_adayi"
    a = r["adaylar"][0]
    assert a["kaynak"] == "veriseti" and a["teyit"] is False and "id" not in a and "document_id" not in a
    assert "veriseti_kopru_kapali" in r["uyari_kodlari"]
    assert up.belge_istekleri == [] and up.arama_istekleri == 0  # aday bulundu: upstream'e gidilmedi


async def test_dogrula_kopru_acikken_bedesten_metniyle_teyit(vs_server):
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    r = await call(srv, "ictihat_dogrula", daire="11. Hukuk Dairesi", esas_no="2021/35162", karar_no="2021/9017",
                   tarih="05.10.2021", alinti="ancak son çare olarak başvurulabilecek bir yoldur")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["belge_id"] == "300001" and r["kunye_kaynagi"] == "veriseti"
    assert r["kimlik_capraz_kontrol"] == "eslesti" and up.belge_istekleri == ["300001"]


async def test_dogrula_veriseti_kunyesi_bedesten_metninde_dogrulanamazsa_teyit_yok(vs_server, fake):
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    # 500001'in Bedesten metni yok (404): kunye yalniz veri setinden gelir, teyit verilmez
    r = await call(srv, "ictihat_dogrula", daire="H3", esas_no="2020/100")
    assert r["sonuc"] != "TEYIT_EDILDI"


@pytest.mark.parametrize("hata,beklenen", [(503, "gecici"), (429, "rate_limit"), (403, "kaynak_durduruldu")])
async def test_dogrula_kopru_acik_metin_alinamazsa(vs_server, fake, hata, beklenen):
    # duman testi 2026-12-19: ag yokken kopru acik dogrulama veri seti adayini kaybedip duz hata donuyordu.
    # Gecici ariza: aday korunur, teyit verilmez (BELIRSIZ + kismi_sonuc). 429 ve engel ise hata olarak kalir (durus kurali).
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    up.belge_hata = [hata] * 5
    r = await call(srv, "ictihat_dogrula", daire="11. Hukuk Dairesi", esas_no="2021/35162", karar_no="2021/9017")
    if beklenen == "gecici":
        assert r["sonuc"] == "BELIRSIZ" and r["belge_id"] == "300001" and r["kunye_kaynagi"] == "veriseti"
        assert "kismi_sonuc" in r["uyari_kodlari"] and any("alinamadi" in n for n in r["notlar"])
    else:
        assert r["hata"] == beklenen


async def test_dogrula_birden_fazla_veriseti_adayi(vs_server):
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    r = await call(srv, "ictihat_dogrula", esas_no="2020/100")
    assert r["sonuc"] == "BELIRSIZ" and r["kunye_durumu"] == "birden_fazla_aday" and len(r["adaylar"]) == 2
    assert {a["id"] for a in r["adaylar"]} == {"500001", "500002"} and up.belge_istekleri == []


async def test_dogrula_kaynak_yerel_veriseti_kullanmaz(vs_server):
    srv, up, _ = vs_server
    r = await call(srv, "ictihat_dogrula", daire="H11", esas_no="2021/35162", kaynak="yerel")
    assert r["kunye_durumu"] != "veriseti_adayi"


async def test_dogrula_gecersiz_kaynak(vs_server):
    srv, _, _ = vs_server
    r = await call(srv, "ictihat_dogrula", esas_no="2021/35162", kaynak="internet")
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["kaynak"]


async def test_onbellekte_ara_veriseti_numarayla(vs_server):
    srv, up, _ = vs_server
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="2020/100", kaynak="veriseti")
    assert r["sonuc_sayisi"] == 2 and all(x["kaynak"] == "veriseti" and x["teyit"] is False for x in r["sonuclar"])
    assert all("id" not in x for x in r["sonuclar"])  # kopru kapali
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="haklı sebep", kaynak="veriseti")
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["sorgu", "daire", "yil"]  # dilim verilirse taranir
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="haklı sebep", kaynak="hepsi")
    assert "hata" not in r and "veriseti_yalniz_numara" in r["uyari_kodlari"]
    assert up.arama_istekleri == 0 and up.belge_istekleri == []


async def test_onbellekte_ara_veriseti_kapaliyken(server):
    r = await call(server, "ictihat_onbellekte_ara", sorgu="2020/100", kaynak="veriseti")
    assert r["hata"] == "kaynak_kapali"


async def test_resmi_sayfada_baska_kararin_metni_varsa_belirsiz_ve_numaralar_gosterilir(vs_server):
    # canli bulgu 2026-12-23: Ankara 1. ATM E. 2023/486 kaydinin resmi sayfasinda E. 2023/510, K. 2024/72 metni duruyor.
    # Atif kayitla uyumlu, metin baska karar: ne teyit edilir ne de "atif yanlis" denir.
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    up.belgeler["300001"] = ("<html><body><p>ESAS NO : 2021/510 Esas</p><p>KARAR NO : 2022/72</p>"
                             "<p>Davacının istemi başka bir uyuşmazlığa ilişkindir.</p></body></html>").encode()
    for alinti in ("", "ancak son çare olarak başvurulabilecek bir yoldur"):
        r = await call(srv, "ictihat_dogrula", daire="11. Hukuk Dairesi", esas_no="2021/35162", karar_no="2021/9017", alinti=alinti)
        assert r["sonuc"] == "BELIRSIZ" and r["kimlik_capraz_kontrol"] == "celisti"
        assert "2021/510" in r["kanit"] and "2022/72" in r["kanit"] and "başka bir karara ait" in r["kanit"]
    r = await call(srv, "ictihat_dogrula", daire="11. Hukuk Dairesi", esas_no="2021/35162", karar_no="2021/9999", belge_id="300001")
    assert r["sonuc"] == "HATALI"  # atif kayitla da uyusmuyor
