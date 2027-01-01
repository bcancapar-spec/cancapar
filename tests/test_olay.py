"""Olay anlatimiyla arama (S14, kullanici karari 2026-12-21): kelimeyle aday, anlam yakinligiyla siralama.

Gercek model testte kullanilmaz: sahte kodlayici es anlamli kelimeleri ayni eksene koyar. Ag yok.
"""
import json

import httpx
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import olay as ol  # noqa: E402
from hukuk_mcp import veriseti as vs  # noqa: E402
from hukuk_mcp.config import Settings  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient  # noqa: E402
from hukuk_mcp.store import Store  # noqa: E402
from tests import test_veriseti_dilim as dl  # noqa: E402
from tests.conftest import _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402

_EKSEN = [("kira", "kiracı", "ev sahibi", "dükkan"), ("boşalt", "tahliye", "çıkmıyor"), ("maaş", "ücret", "kıdem"),
          ("soyad", "velayet"), ("polis", "sanık", "ceza")]


class Anlam:
    """Es anlamlilari ayni eksene koyan sahte kodlayici; kac metin kodladigini sayar."""
    kimlik, boyut = "anlam@1", len(_EKSEN) + 1

    def __init__(self):
        self.belge = 0

    def kodla(self, metinler, tur):
        self.belge += len(metinler) if tur == "belge" else 0
        out = np.full((len(metinler), self.boyut), 0.01, np.float32)
        for i, m in enumerate(metinler):
            k = ol.katla(m)
            for e, kelimeler in enumerate(_EKSEN):
                out[i, e] += sum(k.count(ol.katla(w)) > 0 for w in kelimeler)
        return out / np.linalg.norm(out, axis=1, keepdims=True)


SATIRLAR = [  # document_id, daire, esas, karar, tarih, metin
    ("700001", "3. Hukuk Dairesi", "2020/1", "2021/1", "2021-03-01",
     "I. DAVA Davacı vekili; kiracının taahhüde rağmen kira konusu yeri tahliye etmediğini ileri sürmüştür. II. CEVAP Red."),
    ("700002", "3. Hukuk Dairesi", "2020/2", "2021/2", "2021-04-01",
     "I. DAVA Davacı vekili; adam çalıştırılan işyerinde kıdem ve ücret alacağının ödenmediğini ileri sürmüştür."),
    ("700003", "3. Hukuk Dairesi", "2019/3", "2020/3", "2020-05-01",
     "I. DAVA Davacı vekili; adam yazılı söz vermesine rağmen kira yerini tahliye etmemiştir."),
    ("700004", "4. Hukuk Dairesi", "2020/4", "2021/4", "2021-06-01", "I. DAVA Davacı vekili; adam trafik kazası geçirmiştir."),
]
OLAY = "Adam dükkanı boşaltacağına dair yazı verdi ama çıkmıyor, ev sahibi ne yapabilir?"


@pytest.fixture
def osrv(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(dl, "SATIRLAR", SATIRLAR)
    kok, db = dl._kur(tmp_path)
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2)
    st = Store(ayar.db_path)
    cl = BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep)
    k = Anlam()
    yield create_server(ayar, store=st, client=cl, kodlayici=lambda: k), k, fake, (ayar, st, cl)
    st.close()


# ---------------------------------------------------------------- kelime puani
def test_kokler_ek_ve_harf_farkini_gormez():
    assert ol.kokler("Kiracının İŞYERİ için ve KİRACI") == ["kirac", "işyer"]  # baglac yok, tekrar yok, i/ı ayni
    assert ol.kokler("ve ile 12") == []


def test_kelime_sirasi_ender_kelimeyi_one_alir_ve_kelime_basindan_arar():
    metin = ["davacı davacı tahliye istemiştir", "davacı ücret istemiştir", "davacı alacak istemiştir", "antahliye davacı"]
    s = ol.kelime_sirala(metin, [ol.kokler("davacı tahliye"), ol.kokler("zzzzz")], 10)
    assert s[0][0] == 0
    assert s[1] == []  # hic gecmeyen kelime aday uretmez
    assert ol.kelime_sirala(metin, [ol.kokler("tahliye")], 10)[0] == [0]  # 'antahliye' kelime basi degil


def test_parcalar_olay_bolumunu_ve_gerekceyi_ayirir():
    m = ("3. Hukuk Dairesi 2022/1 E. , 2023/2 K.\n\nI. DAVA\nDavacı vekili; müvekkilinin evini kiraya verdiğini söylemiştir.\n"
         "V. TEMYİZ\n3. Gerekçe\nTahliye taahhüdü sonradan alınmışsa geçerlidir.\nVI. SONUÇ:\nBozma.\n")
    p = ol.parcalar(m)
    assert p[0][0] == "olay" and p[0][1].startswith("I. DAVA")
    assert any(rol == "gerekce" and "sonradan alınmışsa" in t for rol, t in p[1:])
    assert len(p) <= 1 + ol.EN_COK_GEREKCE
    assert ol.parcalar("") == []


# ---------------------------------------------------------------- arac
async def test_olay_anlatimi_kelimesi_tutmayan_karari_one_alir(osrv):
    srv, k, fake, _ = osrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüdü, kira", olay=OLAY, daire="3. Hukuk Dairesi", yil=2021)
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2020/2", "2020/1"]  # en yeni once
    x = next(x for x in r["sonuclar"] if x["ilgi_sirasi"] == 1)
    assert x["esas_no"] == "2020/1"  # anlatimda 'tahliye' ve 'kiraci' kelimesi yok
    assert x["kaynak"] == "veriseti" and x["teyit"] is False and "id" not in x  # kopru kapali
    assert "tahliye" in x["parca"] and "gerekce" not in x and "govde" not in x  # gerekce yok; govde ayni metin
    assert "anlamsal_aday" in r["uyari_kodlari"] and "veriseti_kopru_kapali" in r["uyari_kodlari"]
    d = r["dilim"]
    assert d["birim_kodu"] == "H3" and d["yillar"] == [2021, 2021] and d["satir"] == 2 and d["siralama"] == "anlam"
    assert any("ilgili olmayabilir" in n for n in r["notlar"]) and r["veri_notu"]
    assert fake.doc_calls == 0  # ag yok


async def test_olay_yilsiz_daire_butun_yillari_tarar(osrv):
    srv, *_ = osrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, daire="H3")
    assert {x["esas_no"] for x in r["sonuclar"] if x["ilgi_sirasi"] <= 2} == {"2020/1", "2019/3"}
    assert [x["karar_tarihi"] for x in r["sonuclar"]] == ["01.04.2021", "01.03.2021", "01.05.2020"]
    assert r["dilim"]["yillar"] == [2020, 2021] and r["dilim"]["kapsam_disi_yil"] == 0


async def test_olay_tavani_asan_dairede_en_yeni_yillar_taranir_ve_soylenir(osrv, monkeypatch):
    srv, *_ = osrv
    monkeypatch.setattr(vs, "DILIM_SATIR_TAVANI", 2)
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, daire="H3")
    assert r["dilim"]["yillar"] == [2021, 2021] and r["dilim"]["kapsam_disi_yil"] == 1
    assert any("eski yil" in n for n in r["notlar"])


async def test_olay_en_eski_yil_dizinsiz_dilimde_de_uygulanir(osrv):
    srv, *_ = osrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, daire="H3", en_eski_yil=2021)
    assert r["dilim"]["yillar"] == [2021, 2021] and r["dilim"]["kapsam_disi_yil"] == 0


async def test_olay_daire_ister(osrv):
    srv, *_ = osrv
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY)
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["daire"]
    assert "dükkan" not in json.dumps(r, ensure_ascii=False)  # girdi yankilanmaz


async def test_vektorler_oturumda_yeniden_hesaplanmaz(osrv):
    srv, k, *_ = osrv
    for _ in range(2):
        await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, daire="H3", yil=2021)
        ilk = k.belge if _ == 0 else ilk
    assert ilk > 0 and k.belge == ilk


async def test_vektor_bellegi_dilimler_arasinda_karismaz(osrv):
    srv, *_ = osrv
    await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, daire="H3", yil=2021)
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye", olay=OLAY, daire="H3", yil=2020)
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2019/3"] and "yazılı söz" in r["sonuclar"][0]["parca"]


async def test_model_yoksa_kelimeyle_siralar_ve_soyler(osrv):
    _, _, _, (ayar, st, cl) = osrv

    def yok():
        raise ol.ModelYok("model dosyasi bulunamadi")

    srv = create_server(ayar, store=st, client=cl, kodlayici=yok)
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="tahliye taahhüde, kira", olay=OLAY, daire="H3", yil=2021)
    assert {x["esas_no"]: x["ilgi_sirasi"] for x in r["sonuclar"]}["2020/1"] == 1 and r["dilim"]["siralama"] == "kelime"
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2020/2", "2020/1"]  # model olmasa da en yeni once
    assert "anlamsal_kapali" in r["uyari_kodlari"] and "anlamsal_aday" not in r["uyari_kodlari"]


async def test_seri_dosyalar_tek_satira_iner(tmp_path, fake, monkeypatch):
    ayni = "I. DAVA Davacı vekili; kiracının kira yerini tahliye etmediğini ileri sürmüştür."
    s = [(f"71000{i}", "3. Hukuk Dairesi", f"2020/{i}", f"2021/{i}", "2021-03-01", ayni) for i in range(1, 5)]
    s.append(("710009", "3. Hukuk Dairesi", "2020/9", "2021/9", "2021-03-01",
              "I. DAVA Davacı vekili; kira ve ücret alacağı ile tahliye istemiştir."))
    monkeypatch.setattr(dl, "SATIRLAR", s)
    kok, db = dl._kur(tmp_path)
    v, sebep = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    r = v.olay_tara(kok, OLAY, "tahliye", ol.OlayArayici(lambda: Anlam()), birim_kodu="H3", yil=2021, limit=10)
    assert len(r["sonuclar"]) == 2
    assert r["sonuclar"][0]["benzer_karar_sayisi"] == 3 and "benzer_karar_sayisi" not in r["sonuclar"][1]
    v.close()


def test_siralama_anlam_ve_kelime_sirasini_birlestirir():
    """Anlam iki kat agirlikli; kelime sirasinda onde olan karar yakin puanda one gecer (24 soruluk olcum)."""
    assert ol.birlestir(["a", "b", "c"], ["c", "b", "a"]) == ["a", "b", "c"]
    assert ol.birlestir(["x", "a", "b", "c"], ["b"]) == ["b", "x", "a", "c"]  # kelime sirasinda olmayan dusmez
    assert ol.birlestir(["a"], []) == ["a"]


# ------------------------------------------------------------------ guncel karar tercihi (kullanici 2026-12-26)
def test_yakinligi_benzer_kararlardan_guncel_olan_one_gecer():
    assert ol.birlestir(["eski", "yeni"], [], tercih={"yeni": 1.2}) == ["yeni", "eski"]
    anlam = [f"k{i}" for i in range(60)]
    assert ol.birlestir(anlam, [], tercih={"k59": 1.2})[0] == "k0"  # cok uzaktaki karar yalniz yeni diye basa gecmez


def test_guncellik_carpani_yasla_azalir_ve_yalniz_yargitay_danistayda():
    from datetime import date
    b = date(2026, 12, 26)
    y = [vs.guncellik("yargitay", t, b) for t in ("2026-06-01", "2021-12-26", "2016-12-26", "1999-01-01")]
    assert y[0] == 1 + vs.GUNCEL_PAY and y == sorted(y, reverse=True) and 1 < y[-1] < 1.01
    assert vs.guncellik("danistay", "2026-06-01", b) == y[0] and vs.guncellik("emsal", "2026-06-01", b) == 1.0
    assert vs.guncellik("yargitay", None, b) == 1.0 and vs.guncellik("yargitay", "bozuk", b) == 1.0


async def test_aramada_ayni_yakinliktaki_yeni_karar_once_gelir(tmp_path, fake, monkeypatch):
    metin = "I. DAVA Kiracı taahhüde rağmen tahliye etmemiştir. {} GEREKÇE Tahliye gerekir."
    monkeypatch.setattr(dl, "SATIRLAR", [("1", "3. Hukuk Dairesi", "2005/1", "2006/1", "2006-03-01", metin.format("Eski dosya bilirkişi raporu keşif.")),
                                         ("2", "3. Hukuk Dairesi", "2024/2", "2025/2", "2025-04-01", metin.format("Yeni dosya bilirkişi raporu tanık."))])
    kok, db = dl._kur(tmp_path)
    v, _ = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    ara = lambda **ek: [x["esas_no"] for x in v.olay_tara(kok, OLAY, "tahliye", ol.OlayArayici(lambda: Anlam()), birim_kodu="H3", **ek)["sonuclar"]]  # noqa: E731
    from datetime import date
    assert ara() == ["2024/2"]  # ayni metinli kararlardan guncel olan gosterilir, eskisi benzer listesindedir
    assert ara(olay_gunu=date(2024, 1, 1)) == ["2024/2"]
    monkeypatch.setattr(vs, "guncellik", lambda *a: 1 / 0)  # olay eskiyse donemin karari geri itilmez: carpan hic sorulmaz
    ara(olay_gunu=date(2004, 1, 1))


# ------------------------------------------------ dizilis: son 8 yil once, secilenler en yeniden eskiye (kullanici 2026-12-26)
def _kunye(**tarih):
    return {k: {"mahkeme": "3. Hukuk Dairesi", "karar_tarihi": t} for k, t in tarih.items()}


def test_dizilis_sekiz_yildan_eskiyi_arkaya_alir_secileni_en_yeniden_eskiye_dizer():
    from datetime import date
    k = _kunye(a="2012-05-01", b="2020-05-01", c="2025-05-01", d="2018-12-26", e="2018-12-25")
    ilgi, dizi = vs.guncel_dizilis(list("abcde"), k, date(2026, 12, 26), 4)
    assert ilgi == ["b", "c", "d", "a"]  # tam 8 yillik karar guncel, bir gun eskisi degil
    assert dizi == ["c", "b", "d", "a"]


def test_dizilis_ictihadi_birlestirmeyi_eski_saymaz_ve_eski_olayda_donemin_kararini_itmez():
    from datetime import date
    k = _kunye(a="1996-05-01", b="2020-05-01") | {"i": {"mahkeme": "Yargıtay İçtihatları Birleştirme Hukuk Genel Kurulu", "karar_tarihi": "1996-01-01"},
                                                  "g": {"mahkeme": "Büyük Genel Kurulu", "karar_tarihi": "2014-11-21"}, "x": {"mahkeme": None, "karar_tarihi": None}}
    g = date(2026, 12, 26)
    assert vs.guncel_dizilis(["i", "a", "g", "x", "b"], k, g, 5)[0] == ["i", "g", "b", "a", "x"]
    ilgi, dizi = vs.guncel_dizilis(["a", "x", "b"], k, g, 5, eskiyi_it=False)
    assert ilgi == ["a", "x", "b"] and dizi == ["b", "a", "x"]  # tarihsiz karar sona


def test_dizilis_uzun_listede_onar_onar_dizer():
    """Yirmi karar birden tarihe dizilince ilgili karar ilk 10'dan dusuyor (olcum: 24 soru yerine 19)."""
    from datetime import date
    k = _kunye(**{f"k{i:02}": f"2024-01-{i + 1:02}" for i in range(12)})
    dizi = vs.guncel_dizilis(sorted(k), k, date(2026, 12, 26), 12)[1]
    assert dizi == [f"k{i:02}" for i in (*range(9, -1, -1), 11, 10)]


async def test_olay_aramasi_en_yeniden_eskiye_dizer_ve_ilgi_sirasini_yazar(tmp_path, fake, monkeypatch):
    s = [("1", "3. Hukuk Dairesi", "2011/1", "2012/1", "2012-03-01", "I. DAVA Kiracı kira yerini taahhüde rağmen tahliye etmemiştir. Kiralanan dükkandır."),
         ("2", "3. Hukuk Dairesi", "2019/2", "2020/2", "2020-03-01", "I. DAVA Kiracı kira yerini tahliye etmemiştir. Bilirkişi raporu alınmış, tanıklar dinlenmiştir."),
         ("3", "3. Hukuk Dairesi", "2024/3", "2025/3", "2025-03-01", "I. DAVA Davacı ücret alacağı ve fazla mesai istemiş, tahliye istemi olmayan dosyada işyeri kayıtları getirtilmiştir.")]
    monkeypatch.setattr(dl, "SATIRLAR", s)
    monkeypatch.setattr(vs, "guncellik", lambda *_: 1.0)  # yalniz dizilis sinanir
    kok, db = dl._kur(tmp_path)
    v, _ = vs.Veriseti.ac(kok, db, tmp_path / "yok.json")
    r = v.olay_tara(kok, OLAY, "tahliye", ol.OlayArayici(lambda: Anlam()), birim_kodu="H3")
    assert [x["esas_no"] for x in r["sonuclar"]] == ["2024/3", "2019/2", "2011/1"]
    assert [x["ilgi_sirasi"] for x in r["sonuclar"]] == [2, 1, 3]
    assert r["yakinlik"][0] >= r["yakinlik"][1]  # canli kol ilgi sirasina gore yerlestirilir
    esas = {k: v._sonuc(dict(v._oku("SELECT * FROM kunye WHERE rowid=?", (int(k),))[0]))["esas_no"] for k in r["gosterilen"]}
    assert [esas[k] for k in r["gosterilen"]] == [x["esas_no"] for x in r["sonuclar"]]  # uyarilar satirlarla ayni sirada eslenir
    v.close()


def test_gerekce_parcasi_olaya_en_yakin_gerekcedir():
    m = ("3. Hukuk Dairesi 2022/1 E. , 2023/2 K.\n\nI. DAVA\nDavacı vekili; kiraya verdiği yeri geri istemiştir.\n"
         "V. TEMYİZ\n3. Gerekçe\n" + "Kiracı tahliye taahhüdü ile bağlıdır. " * 40 + "\n" + "Sanık ceza almıştır. " * 70 + "\n")
    r = ol.OlayArayici(lambda: Anlam()).sirala("ev sahibi kiracı çıkmıyor", [("1", m)])
    assert r[0]["olay"].startswith("I. DAVA") and "tahliye taahhüdü" in r[0]["ek"] and r[0]["ek_rol"] == "gerekce"


async def test_kaynak_durumu_anlamsal_yetenegi_soyler(osrv):
    srv, k, *_ = osrv
    y = (await call(srv, "kaynak_durumu"))["yetenekler"]["anlamsal"]
    assert y["durum"] in ("acik", "kapali") and (y["durum"] == "acik" or y["sebep"])
    assert k.belge == 0  # durum sorgusu modeli yuklemez


# ---------------------------------------------------------------- olcum araci
def _olc():
    import importlib.util
    from pathlib import Path

    yol = Path(__file__).resolve().parent.parent / "tools" / "olay_olc.py"
    spec = importlib.util.spec_from_file_location("olay_olc", yol)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_olcum_hedefi_satirda_ya_da_benzer_listesinde_sayar():
    o = _olc()
    s = [{"id": "1"}, {"id": "2", "benzer_kararlar": ["2020/7 E., 2021/7 K."]}] + [{"id": str(i)} for i in range(3, 40)]
    assert o.hedef_sirasi(s, "1") == 1 and o.hedef_sirasi(s, "77", "2020/7 E., 2021/7 K.") == 2
    assert o.hedef_sirasi(s, "26") is None and o.hedef_sirasi(s, "yok") is None  # yalniz ilk 25
    z = o.ozetle([{"hedef_sira": 1, "sure_sn": 2.0}, {"hedef_sira": 17, "sure_sn": 4.0}, {"hedef_sira": None, "sure_sn": 3.0}])
    assert z == {"soru": 3, "hedef_ilk25": 2, "hedef_ilk10": 1, "hedef_ilk5": 1, "hedef_ilk1": 1, "en_uzun_sn": 4.0, "ortalama_sn": 3.0}


async def test_olcum_araci_calisan_sunucuya_sorar_ve_metin_yazmaz(osrv):
    srv, _, fake, _ = osrv
    soru = {"ad": "x", "birim": "H3", "yil": 2021, "hedef": "700001", "olay": OLAY, "terimler": ["tahliye", "kira"]}
    o = _olc()
    o._kunye = lambda h: ""
    kayit, _ = await o.calistir([soru], srv, log=lambda *_: None)
    assert kayit[0]["taranan_karar"] == 2 and kayit[0]["siralama"] == "anlam"
    assert fake.search_calls == 0  # olcum arsiv kolunundur; resmi siteye gidilmez
    assert "dükkan" not in json.dumps(kayit, ensure_ascii=False)


def test_olay_seti_donmus_bicimde():
    from pathlib import Path

    d = json.loads((Path(__file__).resolve().parent.parent / "docs" / "olay-seti.json").read_text(encoding="utf-8"))
    for bolum in ("gelistirme", "sinama"):
        assert len(d[bolum]) == 12 and len({s["hedef"] for s in d[bolum]}) == 12
        for s in d[bolum]:
            assert s["olay"] and s["terimler"] and s["hedef"].isdigit() and s["yil"] and s["birim"]


async def test_eski_karar_varsa_guncel_arama_onerilir(tmp_path, fake, monkeypatch):
    """Avukat notu (2026-12-22): "Ama karar eski". Sekiz yildan eski satir sayilir ve en_eski_yil hatirlatilir."""
    kira = "I. DAVA Davacı vekili; kiracının kira yerini tahliye etmediğini ileri sürmüştür. Sayı "
    from datetime import date, timedelta
    yil, sekiz = date.today().year, date.today() - timedelta(days=8 * 365 + 5)  # 8 yili birkac gun gecmis: siralama da uyari da gune bakar
    monkeypatch.setattr(dl, "SATIRLAR", [
        ("720001", "3. Hukuk Dairesi", f"{yil - 12}/1", f"{yil - 11}/1", sekiz.isoformat(), kira + "polis"),
        ("720002", "3. Hukuk Dairesi", f"{yil - 3}/2", f"{yil - 2}/2", f"{yil - 2}-03-01", kira + "ücret")])
    kok, db = dl._kur(tmp_path)
    ayar = Settings(home=db.parent, veriseti_dir=kok, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2)
    st = Store(ayar.db_path)
    srv = create_server(ayar, store=st, client=BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep), kodlayici=Anlam)
    a = dict(sorgu="tahliye", olay=OLAY, daire="H3")
    r = await call(srv, "ictihat_onbellekte_ara", **a)
    assert len(r["sonuclar"]) == 2 and any(n.startswith("1 karar 8 yildan eski") and "en_eski_yil" in n for n in r["notlar"])
    r = await call(srv, "ictihat_onbellekte_ara", **a, olay_tarihi=f"01.03.{yil - 15}")  # donemin karari aranirken guncel arama onerilmez
    assert len(r["sonuclar"]) == 2 and not any("yildan eski" in n for n in r["notlar"])
    r = await call(srv, "ictihat_onbellekte_ara", **a, en_eski_yil=yil - 5)
    assert len(r["sonuclar"]) == 1 and not any("yildan eski" in n for n in r["notlar"])
    st.close()
