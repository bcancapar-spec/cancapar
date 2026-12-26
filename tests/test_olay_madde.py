"""Olay anlatimindan uygulanacak maddeye: kararlarin andigi maddeler + maddenin resmi metni (madde_dizini.py, server.py)."""
import base64
import json

import httpx
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import kelime_dizini as kd  # noqa: E402
from hukuk_mcp import madde_atif as ma  # noqa: E402
from hukuk_mcp import madde_dizini as md  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from hukuk_mcp.sources.mevzuat import MevzuatKaydi  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402
from tests import test_veriseti_dilim as dl  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_olay import OLAY, Anlam  # noqa: E402

YENI = """<html><body><p>DENEME BORÇLAR KANUNU</p><p>Kanun Numarası : 9901</p>
<p>Yayımlandığı Resmî Gazete : Tarih : 4/2/2011 Sayı : 27836</p>
<p>Kapsam</p><p>MADDE 1 – Bu Kanun borç ilişkilerini düzenler.</p>
<p>Yazılı tahliye taahhüdü</p><p>MADDE 352 – Kiracı, kiralananı belli bir tarihte boşaltmayı yazılı olarak üstlendiği hâlde boşaltmamışsa kiraya veren icraya başvurabilir.</p>
<p>Yemin</p><p>MADDE 353 – (Mülga: 13/2/2016-6700/34 md.)</p>
<p>MADDE 647 – 22/4/1926 tarihli ve 9818 sayılı Eski Borçlar Kanunu yürürlükten kaldırılmıştır.</p>
<p>MADDE 648 – Bu Kanun 1/7/2012 tarihinde yürürlüğe girer.</p></body></html>""".encode()
ESKI_METIN = """<html><body><p>ESKİ BORÇLAR KANUNU</p><p>Kanun Numarası : 9818</p>
<p>Yayımlandığı Resmî Gazete : Tarih : 8/5/1926 Sayı : 366</p>
<p>Tahliye taahhüdü</p><p>Madde 7 – Mecuru tahliye etmeyi taahhüt eden müstecir taahhüdü ile bağlıdır.</p></body></html>""".encode()
DEGISEN = YENI.replace("icraya başvurabilir.".encode(), "icraya veya mahkemeye başvurabilir.".encode())
KATALOG = [MevzuatKaydi("777001", "9901", "DENEME BORÇLAR KANUNU", "KANUN", False, "04.02.2011", "27836", "5", None),
           MevzuatKaydi("777009", "9902", "DENEME İCRA KANUNU", "KANUN", False, "19.06.1932", "2128", "3", None),
           MevzuatKaydi("777010", "9903", "DENEME HARÇ KANUNU", "KANUN", False, "17.07.1964", "11756", "5", None)]
ESKI = MevzuatKaydi("777818", "9818", "ESKİ BORÇLAR KANUNU", "MULGA", False, "08.05.1926", "366", "3", None)

_K = "I. DAVA Davacı vekili; kiracının taahhüde rağmen kira konusu yeri tahliye etmediğini ileri sürmüştür. "
SATIRLAR = [
    ("700001", "3. Hukuk Dairesi", "2020/1", "2021/1", "2021-03-01", _K + "9901 sayılı Kanun'un 352. maddesi uyarınca tahliye gerekir."),
    ("700002", "3. Hukuk Dairesi", "2020/2", "2021/2", "2021-04-01", _K + "9901 sayılı Kanun'un 352. maddesi ve 9902 sayılı Kanun'un 272. maddesi."),
    ("700003", "3. Hukuk Dairesi", "2010/3", "2011/3", "2011-05-01", _K + "9818 sayılı Kanun'un 7. maddesi uygulanır."),
    ("700004", "4. Hukuk Dairesi", "2020/4", "2021/4", "2021-06-01", "I. DAVA Davacı vekili; adam trafik kazası geçirmiştir."),
]


def _doldur(st):
    st.mevzuat_katalog_yaz("KANUN", KATALOG, toplam=3, tamam=True)
    st.mevzuat_katalog_yaz("MULGA", [ESKI], toplam=1, tamam=True)
    st.mevzuat_doc_kaydet("777001", YENI, "utf-8")
    st.mevzuat_doc_kaydet("777818", ESKI_METIN, "utf-8")


@pytest.fixture
def depo(tmp_path):
    st = Store(tmp_path / "h.sqlite3")
    _doldur(st)
    yield st
    st.close()


# ------------------------------------------------------------------ dizin
def test_dizin_maddeyi_basligindan_ve_metninden_bulur(depo, tmp_path):
    d = md.MaddeDizini(tmp_path / "m.sqlite3")
    assert d.esitle(depo) == 0
    assert d.ara("yazılı tahliye taahhüdü")[0] == "9901:352"
    assert "9901:353" not in d.ara("yemin")  # mulga madde onerilmez
    b = d.bilgi("9901:352")
    assert b["baslik"] == "Yazılı tahliye taahhüdü" and b["metin"].startswith("MADDE 352") and b["yururlukte"] == "evet"
    assert b["mevzuat_id"] == "777001" and d.bilgi("9901:999") is None and d.ara("") == []
    assert "9818:7" not in d.ara("tahliye taahhüdü") and d.bilgi("9818:7") is None  # eski kanun kendiliginden onerilmez
    assert d.bilgi("9818:7", mulga=True)["baslik"] == "Tahliye taahhüdü"
    assert d.kalkanlar()["9818"] == {"yeni": "9901", "tarih": "2012-07-01"}
    d.kapat()


def test_dizin_yalniz_degisen_belgeyi_yeniden_okur(depo, tmp_path, monkeypatch):
    d = md.MaddeDizini(tmp_path / "m.sqlite3")
    d.esitle(depo)
    asil, okunan = md.mm.maddelere_bol, []
    monkeypatch.setattr(md.mm, "maddelere_bol", lambda m: okunan.append(1) or asil(m))
    d.esitle(depo)
    assert okunan == []
    depo.mevzuat_doc_kaydet("777001", DEGISEN, "utf-8")
    d.esitle(depo)
    assert okunan == [1] and "mahkemeye" in d.bilgi("9901:352")["metin"] and d.ara("tahliye taahhüdü").count("9901:352") == 1
    d.kapat()
    yeniden = md.MaddeDizini(tmp_path / "m.sqlite3")  # kapanip acilinca dizin durur
    assert yeniden.ara("tahliye taahhüdü")[0] == "9901:352"
    yeniden.kapat()


def test_sure_dolarsa_kalan_belge_soylenir(depo, tmp_path):
    d = md.MaddeDizini(tmp_path / "m.sqlite3")
    assert d.esitle(depo, sure_sn=0) == 2 and d.esitle(depo) == 0
    d.kapat()


def test_bozuk_dizin_dosyasi_yeniden_kurulur(depo, tmp_path):
    (tmp_path / "m.sqlite3").write_bytes(b"bu bir veritabani degil" * 100)
    d = md.MaddeDizini(tmp_path / "m.sqlite3")
    assert d.esitle(depo) == 0 and d.ara("tahliye taahhüdü")
    d.kapat()


def test_sik_anilan_eski_kanunlarin_kalkis_tarihi_bilinir(depo, tmp_path):
    # Yerine gecen kanun kademeli yururluge girdigi icin tarih belgeden kendiliginden okunamiyordu; maddeler elle okundu (2026-12-26)
    d = md.MaddeDizini(tmp_path / "m.sqlite3")
    d.esitle(depo)
    assert d.kalkan(depo, "765") == {"yeni": "5237", "tarih": "2005-06-01"}
    assert d.kalkan(depo, "6762") == {"yeni": "6102", "tarih": "2012-07-01"}
    assert d.kalkan(depo, "556")["yeni"] == "6769" and d.kalkan(depo, "1475") is None and d.kalkan(depo, "506") is None
    assert md.KISMEN_KALKAN["1475"]["tarih"] == "2003-06-10" and md.KISMEN_KALKAN["506"]["yeni"] == "5510"
    d.kapat()


# ------------------------------------------------------------------ birlestirme
def test_birlestir_avukatin_yazdigi_maddeyi_one_alir():
    r = md.birlestir(oylar=["a:1", "a:2", "a:3"], metinden=["a:3", "a:9"], yazilan=["b:5"])
    assert r[0] in ("b:5", "a:3") and set(r[:2]) == {"b:5", "a:3"} and "a:9" in r


def test_alinti_maddenin_gectigi_yeri_gosterir():
    m = "Birinci cümle uzunca bir açıklamadır. " * 10 + "Somut olayda TBK'nın 344. maddesi uyarınca kira artışı sınırlıdır. " + "Son. " * 80
    x = ma.alinti(m, "6098:344")
    assert "344. maddesi uyarınca" in x and len(x) <= 330 and ma.alinti(m, "6098:49") == ""


# ------------------------------------------------------------------ arac
@pytest.fixture
def msrv(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(dl, "SATIRLAR", SATIRLAR)
    monkeypatch.setattr(ma, "paketli_siklik", lambda: ma.Siklik(1000, {}))
    kok, db = dl._kur(tmp_path)
    kd.kur(kok, db, isci=0, log=lambda *_: None)
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2)
    st = Store(ayar.db_path)
    _doldur(st)
    k = Anlam()
    fake.sunucu = lambda: create_server(ayar, store=st, client=BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep),
                                        kodlayici=lambda: k)
    yield fake.sunucu(), fake, st
    st.close()


def _sunucu(m):
    return m[1].sunucu()  # sahte sitenin degisen cevabiyla


async def _ara(srv, **ek):
    return await call(srv, "ictihat_onbellekte_ara", **({"sorgu": "yazılı tahliye taahhüdü, kira", "olay": OLAY, "resmi": False} | ek))


async def test_olay_cevabi_uygulanacak_maddeleri_ve_dayanagini_verir(msrv):
    srv, fake, _ = msrv
    r = await _ara(srv)
    m = r["maddeler"]["oneriler"][0]
    assert (m["kanun_no"], m["madde"], m["kanun"], m["baslik"]) == ("9901", "352", "DENEME BORÇLAR KANUNU", "Yazılı tahliye taahhüdü")
    assert m["karar_sayisi"] == 2 and m["metninden_bulundu"] and m["yururlukte"] == "evet"
    assert "boşaltmayı yazılı olarak üstlendiği" in m["metin"] and m["kaynak_url"].endswith("/777001")
    k = m["kararlar"][0]
    assert k["esas_no"] in ("2020/1", "2020/2") and "352. maddesi" in k["alinti"]
    assert m["sinama"] == {"mevzuat": "9901", "madde": "352"}  # mevzuat_getir'e aynen verilir
    assert fake.search_calls == 0 and fake.doc_calls == 0  # madde onerisi aga cikmaz
    assert "oneridir" in r["maddeler"]["not"]


async def test_metni_yerelde_olmayan_kanun_acikca_soylenir(msrv):
    srv, _, _ = msrv
    m = next(x for x in (await _ara(srv))["maddeler"]["oneriler"] if x["kanun_no"] == "9902")
    assert m["metin"] is None and m["yururlukte"] == "bilinmiyor" and m["kanun"] == "DENEME İCRA KANUNU" and "yerelde yok" in m["not"]


ICRA = """<html><body><p>DENEME İCRA KANUNU</p><p>Kanun Numarası : 9902</p>
<p>Yayımlandığı Resmî Gazete : Tarih : 19/6/1932 Sayı : 2128</p>
<p>Taahhüt sebebiyle tahliye</p><p>Madde 272 – Kiralayan, mukavelenin icra dairesine ibrazı ile tahliyeyi isteyebilir.</p></body></html>""".encode()


def _mevzuat_sitesi(fake, monkeypatch, cevap):
    asil, istenen = fake.handler, []

    def handler(req):
        if req.url.path == "/mevzuat/getDocumentContent":
            istenen.append(json.loads(req.content)["data"]["id"])
            return cevap()
        return asil(req)
    monkeypatch.setattr(fake, "handler", handler)
    return istenen


async def test_metni_yerelde_olmayan_kanun_resmi_aramada_alinir(msrv, monkeypatch):
    _, fake, st = msrv
    istenen = _mevzuat_sitesi(fake, monkeypatch, lambda: httpx.Response(200, json={"data": {
        "content": base64.b64encode(ICRA).decode(), "mimeType": "text/html", "version": 1}, "metadata": {"FMTY": "SUCCESS"}}))
    r = (await _ara(_sunucu(msrv), resmi=True))["maddeler"]
    m = next(x for x in r["oneriler"] if x["kanun_no"] == "9902")
    assert m["metin"].startswith("Madde 272") and m["baslik"] == "Taahhüt sebebiyle tahliye" and m["yururlukte"] == "evet" and "not" not in m
    assert istenen == ["777009"] and st.mevzuat_doc_son("777009") and "1 kanunun metni" in r["not"]
    await _ara(_sunucu(msrv), resmi=True)
    assert istenen == ["777009"]  # bir kez alinir


async def test_katalogda_olmayan_kanun_icin_getirme_onerilmez(msrv, monkeypatch):
    # 403 sayili eski Vatandaslik Kanunu resmi katalogda yok (2026-12-23): mevzuat_getir onu bulamaz
    monkeypatch.setattr(ma, "sirala", lambda *_, **__: [{"madde": "403:29", "puan": 9.0, "kararlar": []}])
    m = next(x for x in (await _ara(msrv[0]))["maddeler"]["oneriler"] if x["kanun_no"] == "403")
    assert m["kanun"] is None and "katalogda yok" in m["not"] and "mevzuat_getir" not in m["not"]


async def test_katalogda_olmayan_kanun_bilinenin_onune_gecmez(msrv, monkeypatch):
    # Kararlar degisiklik kanununu da anar (5578, 6537); metni getirilemeyen numara, metni okunabilen maddenin onunde durmaz.
    monkeypatch.setattr(ma, "sirala", lambda *_, **__: [{"madde": "403:29", "puan": 9.0, "kararlar": []}, {"madde": "9902:272", "puan": 1.0, "kararlar": []}])
    m = [x["kanun_no"] for x in (await _ara(msrv[0]))["maddeler"]["oneriler"]]
    assert m.index("403") > m.index("9902") and m[-1] == "403"


async def test_katalog_yerelde_tam_degilse_kanun_yok_denmez(msrv, monkeypatch):
    srv, _, st = msrv
    st.mevzuat_katalog_yaz("KANUN", KATALOG, toplam=900, tamam=False)
    monkeypatch.setattr(ma, "sirala", lambda *_, **__: [{"madde": "403:29", "puan": 9.0, "kararlar": []}])
    m = (await _ara(srv))["maddeler"]["oneriler"]
    x = next(x for x in m if x["kanun_no"] == "403")
    assert "katalogda yok" not in x["not"] and "katalogu yerelde tam degil" in x["not"]


IKIZ = MevzuatKaydi("777020", "9901", "DENEME HARİTA İŞLERİ KANUNU", "KANUN", False, "02.05.1925", "99", "3", None)


async def test_ayni_numarali_iki_kanunda_karar_adini_yazmamissa_secim_yapilmaz(msrv):
    srv, _, st = msrv
    st.mevzuat_katalog_yaz("KANUN", [*KATALOG, IKIZ], toplam=4, tamam=True)
    m = next(x for x in (await _ara(srv))["maddeler"]["oneriler"] if x["madde"] == "352")
    assert m["kanun"] is None and m["metin"] is None and "kaynak_url" not in m and "birden cok mevzuat" in m["not"]
    assert {a["id"] for a in m["adaylar"]} == {"mevzuat:777001", "mevzuat:777020"} and m["kararlar"]


async def test_ayni_numarali_iki_kanundan_adi_yazilan_secilir(msrv):
    srv, _, st = msrv
    st.mevzuat_katalog_yaz("KANUN", [*KATALOG, IKIZ], toplam=4, tamam=True)
    r = await _ara(srv, sorgu="9901 sayılı Deneme Borçlar Kanunu, yazılı tahliye taahhüdü")
    m = next(x for x in r["maddeler"]["oneriler"] if x["madde"] == "352")
    assert m["kanun"] == "DENEME BORÇLAR KANUNU" and "boşaltmayı yazılı" in m["metin"] and m["sinama"]["mevzuat"] == "mevzuat:777001"


async def test_kanun_metni_alinamazsa_arama_surer_ve_ikinci_istek_gitmez(msrv, monkeypatch):
    _, fake, _ = msrv
    istenen = _mevzuat_sitesi(fake, monkeypatch, lambda: httpx.Response(429, headers={"Retry-After": "30"}))
    monkeypatch.setattr(ma, "sirala", lambda *_, **__: [{"madde": k, "puan": 9.0, "kararlar": []} for k in ("9902:272", "9903:1")])
    r = await _ara(_sunucu(msrv), resmi=True)
    m = next(x for x in r["maddeler"]["oneriler"] if x["kanun_no"] == "9902")
    assert r["sonuc_sayisi"] > 0 and m["metin"] is None and "yerelde yok" in m["not"] and set(istenen) == {"777009"}


async def test_guncellik_notu_yalniz_tercih_uygulaninca_yazilir(msrv):
    srv = msrv[0] if isinstance(msrv, tuple) else msrv
    guncel, eski = await _ara(srv), await _ara(srv, olay_tarihi="01.03.2010")
    assert any("one alinmistir" in n for n in guncel["notlar"]) and not any("one alinmistir" in n for n in eski["notlar"])
    assert any("donemin karari" in n for n in eski["notlar"]) and "guncel_tercihi" not in guncel["dilim"]


async def test_kalkan_kanun_ayri_listede_ve_olay_tarihine_gore_yer_degistirir(msrv):
    srv, _, _ = msrv
    r = (await _ara(srv))["maddeler"]
    assert "9818" not in {x["kanun_no"] for x in r["oneriler"]}
    assert r["yururlukten_kalkan_kanunlar"] == [{"kanun_no": "9818", "madde": "7", "karar_sayisi": 1, "yerine": "9901", "tarih": "01.07.2012"}]
    r = (await _ara(srv, olay_tarihi="01.03.2010"))["maddeler"]
    eski = next(x for x in r["oneriler"] if x["kanun_no"] == "9818")
    assert "olay tarihinde yururlukteydi" in eski["not"] and "taahhüt eden müstecir" in eski["metin"] and eski["yururlukte"] == "hayir"
    assert eski["kaynak_url"].endswith("/777818") and eski["sinama"]["mevzuat"] == "Mulga 9818"
    yeni = next(x for x in r["oneriler"] if x["madde"] == "352")
    assert yeni["olay_tarihindeki_hal"]["durum"] == "YURURLUKTE_DEGIL" and yeni["sinama"]["tarih"] == "01.03.2010"
    # Olay tarihinde yururlukte olan once gelir (kullanici karari 2026-12-22); yeni kanunun maddesi uyarisiyla sonda durur
    assert r["oneriler"].index(eski) < r["oneriler"].index(yeni) and "olay tarihinde yururlukte degildi" in yeni["not"]
    assert r["olay_tarihi"] == "01.03.2010"


async def test_ne_zaman_kalktigi_okunamayan_kanun_yururluktekinin_arkasinda_durur(msrv, monkeypatch):
    # Gercek deneme 2026-12-23: 2024 tarihli ise iade olayinda 2822 sayili eski kanun ilk sekizdeydi
    srv, _, st = msrv
    st.mevzuat_katalog_yaz("MULGA", [ESKI, MevzuatKaydi("777822", "9822", "ESKİ GREV KANUNU", "MULGA", False, None, None, "5", None)], toplam=2, tamam=True)
    monkeypatch.setattr(ma, "sirala", lambda *_, **__: [{"madde": k, "puan": 9.0, "kararlar": []} for k in ("9822:9", "9901:352", "9901:1")])
    r = (await _ara(srv, olay_tarihi="01.03.2020"))["maddeler"]["oneriler"]
    assert [x["kanun_no"] for x in r][-1] == "9822" and "okunamadi" in r[-1]["not"]


async def test_dizin_yarim_kaldiysa_soylenir(msrv, monkeypatch):
    import hukuk_mcp.server as sunucu
    monkeypatch.setattr(sunucu, "MADDE_ESITLEME_SN", 0)
    r = (await _ara(msrv[0]))["maddeler"]
    assert r["eksik_belge"] == 2 and "eksik" in r["not"]


async def test_olay_tarihi_bicimi_denetlenir(msrv):
    srv, _, _ = msrv
    for t in ("dün", "01.01.2099"):
        r = await _ara(srv, olay_tarihi=t)
        assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["olay_tarihi"]


async def test_madde_onerisi_bozulursa_karar_aramasi_surer(msrv, monkeypatch):
    srv, _, _ = msrv
    monkeypatch.setattr(md.MaddeDizini, "ara", lambda *_, **__: (_ for _ in ()).throw(RuntimeError("bozuk")))
    r = await _ara(srv)
    assert r["sonuc_sayisi"] > 0 and r["maddeler"]["oneriler"] == [] and "madde_onerisi_yok" in r["uyari_kodlari"]


async def test_yereldeki_kanunda_olmayan_madde_ayri_soylenir(msrv, monkeypatch):
    srv, _, _ = msrv
    monkeypatch.setattr(ma, "sirala", lambda *_, **__: [{"madde": "9901:gecici 2", "puan": 9.0, "kararlar": []}])
    m = next(x for x in (await _ara(srv))["maddeler"]["oneriler"] if x["madde"] == "gecici 2")
    assert m["metin"] is None and "baska bir kanuna islenmis" in m["not"] and m["kaynak_url"].endswith("/777001")


async def test_dipnot_isareti_oneride_gosterilmez(msrv):
    srv, _, st = msrv
    st.mevzuat_doc_kaydet("777001", YENI.replace("tahliye taahhüdü</p>".encode(), "tahliye taahhüdü[2][3]</p>".encode()), "utf-8")
    m = (await _ara(srv))["maddeler"]["oneriler"][0]
    assert m["baslik"] == "Yazılı tahliye taahhüdü"


# ------------------------------------------------------------------ her kararin yanindaki mevzuat uyarisi (2026-12-26)
def _uyarilar(r):
    return {x["esas_no"]: x["mevzuat_uyarisi"] for x in r["sonuclar"]}


async def test_her_kararin_yaninda_mevzuat_uyarisi_durur(msrv):
    srv, fake, _ = msrv
    r = await _ara(srv)
    assert r["sonuclar"] and all(x["mevzuat_uyarisi"]["durum"] == "BELIRLENEMEDI" for x in r["sonuclar"])  # tablo yok: "degismedi" denmez
    e = _uyarilar(await _ara(srv, yil=2011))["2010/3"]  # ayni metinli kararlar tek satirda gosterilir; eskisi yil suzgeciyle gorunur
    assert e["durum"] == "ESKI_KANUN" and "01.07.2012" in e["aciklama"] and "9901" in e["aciklama"]
    assert any("mevzuat_uyarisi" in n and "elemez" in n for n in r["notlar"])
    assert fake.search_calls == 0 and fake.doc_calls == 0  # uyari aga cikmaz


async def test_mevzuat_uyarisi_olay_tarihine_gore_konusur(msrv):
    srv, _, _ = msrv
    e = _uyarilar(await _ara(srv, yil=2011, olay_tarihi="01.03.2010"))["2010/3"]
    assert e["durum"] == "DEGISIKLIK_BULUNMADI" and "olay tarihinde yürürlükteydi" in e["aciklama"]
    yeni = (await _ara(srv, yil=2021, daire="H3", olay_tarihi="01.03.2010"))["sonuclar"]
    assert yeni and all(x["mevzuat_uyarisi"]["durum"] == "OLAYDA_YOKTU" for x in yeni)


async def test_uyari_siralamayi_ve_listeyi_degistirmez_bozulursa_arama_surer(msrv, monkeypatch):
    srv, _, _ = msrv
    once = [x["esas_no"] for x in (await _ara(srv))["sonuclar"]]

    def boz(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr("hukuk_mcp.mevzuat_uyari.uyar", boz)
    r = await _ara(srv)
    assert [x["esas_no"] for x in r["sonuclar"]] == once and {x["durum"] for x in _uyarilar(r).values()} == {"BELIRLENEMEDI"}


async def test_ayni_numarali_eski_ve_yeni_kanun_karardaki_ada_gore_ayrilir(msrv, monkeypatch):
    # Gercek ornek: 6570 hem kalkmis kira kanunu hem yururlukteki Istanbul Tahkim Merkezi Kanunudur
    srv, _, st = msrv
    st.mevzuat_katalog_yaz("KANUN", [*KATALOG, MevzuatKaydi("777020", "9818", "DENEME TAHKİM MERKEZİ KANUNU", "KANUN", False, None, None, "5", None)],
                           toplam=4, tamam=True)
    assert _uyarilar(await _ara(srv, yil=2011))["2010/3"]["durum"] == "BELIRLENEMEDI"
    monkeypatch.setattr(ma, "adi_yazan", lambda metinler, no, adaylar: next(i for i, (t, _) in enumerate(adaylar) if t == "MULGA"))
    assert _uyarilar(await _ara(srv, yil=2011))["2010/3"]["durum"] == "ESKI_KANUN"


def test_cevap_anahtari_olay_setleriyle_eslesir():
    import json
    from pathlib import Path

    from tools import olay_madde_olc as olc
    x = json.loads((Path(olc.DOCS) / "olay-madde-anahtari.json").read_text(encoding="utf-8"))["olaylar"]
    assert len(x) == 72 and {k["ad"] for k in x} == {ad for s in ("olay-seti.json", "olay-seti-2.json", "olay-seti-3.json") for ad in olc.olaylar(s)}
    assert all(k["esas"] and all(":" in m for m in k["esas"] + k["eski"]) for k in x)
