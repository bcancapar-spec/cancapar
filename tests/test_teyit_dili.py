"""Kesin teyit dili: arac hangi durumda "teyit edildi" diyebilir, hangi durumda diyemez (inceleme 2026-12-26, eksen 3).

Ilke: yanlis-pozitif, yanlis-negatiften pahalidir. Ust katman (sohbet modeli, Ortak Avukat) yalniz `kesin_teyit` alanina bakarak
"teyitli" yazabilmeli; alan False ise nedeni `teyit_engelleri` icindedir.
"""
import dataclasses
import json
import pathlib

import httpx
import pytest

from hukuk_mcp import envelope as ev
from hukuk_mcp import mevzuat_zaman as mz
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from tests.conftest import _nosleep
from tests.test_faz1b import call
from tests.test_mevzuat_araclari import K, Up

SOZLESME = json.loads((pathlib.Path(__file__).parent.parent / "docs" / "arac-sozlesmesi.json").read_text(encoding="utf-8"))

# Kalkmis kanun: yururluk tablosu okunabilen gercek ornekler 1086, 4077, 3167 (yerel resmi belgeler, 2026-12-26).
ESKI = """<html><body><p>ESKİ KANUN</p><p>Kanun Numarası : {no}</p>
<p>Yayımlandığı R.Gazete : Tarih : 8/3/1995 Sayı : 22221</p>
<p>MADDE 1 – Taraflar, dürüstlük kuralına uymakla yükümlüdür.</p>
<p>MADDE 2 – Bu Kanun yayımı tarihinde yürürlüğe girer.</p>
<p>EK MADDE 1 – Ek hüküm metni burada yazılıdır.</p>
<p>GEÇİCİ MADDE 1 – Geçiş hükmünün ilk metni.</p>
<p>GEÇİCİ MADDE 1 – (Ek: 4/12/2003-5020/5 md.) Geçiş hükmünün ikinci metni.</p>
<p>{no} SAYILI KANUNA EK VE DEĞİŞİKLİK GETİREN MEVZUATIN YÜRÜRLÜĞE GİRİŞ TARİHİNİ GÖSTERİR LİSTE</p>
<table><tr><td>Değiştiren Kanunun Numarası</td><td>Değişen Maddeler</td><td>Yürürlüğe Giriş Tarihi</td></tr>
<tr><td>5020</td><td>Geçici Madde 1</td><td>26/12/2003</td></tr></table></body></html>"""


def _sunucu(settings, store, kayitlar, belge):
    for tur in {k.tur for k in kayitlar}:
        ks = [k for k in kayitlar if k.tur == tur]
        store.mevzuat_katalog_yaz(tur, ks, toplam=len(ks), tamam=True)
    up = Up(belge)
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(up), sleep=_nosleep)), up


@pytest.fixture(params=[("818", "MULGA"), ("765", "MULGA"), ("556", "MULGA_KHK"), ("1086", "MULGA")], ids=lambda p: p[0])
def kalkmis(request, settings, store):
    no, tur = request.param
    srv, _ = _sunucu(settings, store, [dataclasses.replace(K, mevzuat_id="555" + no, no=no, tur=tur, ad="ESKİ KANUN")], ESKI.format(no=no).encode())
    return srv, f"mevzuat:555{no}"


# ------------------------------------------------------------------ kalkmis mevzuat: 818, 765, 556, 1086
async def test_kalkmis_mevzuat_makine_okunur_kod_tasir(kalkmis):
    srv, mid = kalkmis
    for arac, ek in (("mevzuat_getir", {}), ("mevzuat_durum", {}), ("mevzuat_getir", {"alinti": "dürüstlük kuralına uymakla yükümlüdür"})):
        r = await call(srv, arac, mevzuat=mid, madde="1", **ek)
        assert "mevzuat_mulga" in r["uyari_kodlari"] and r["yururlukte"] == "hayir" and r["kesin_teyit"] is False, arac


async def test_kalktiktan_sonraki_tarih_icin_ayni_denmez(kalkmis):
    """Canli bulgu: 1086 m.74, tarih=01.06.2020 -> tarihsel_surum=true, 'bu tarihten sonraki bir degisiklik yok' (kanun 2011'de kalkti)."""
    srv, mid = kalkmis
    r = await call(srv, "mevzuat_getir", mevzuat=mid, madde="1", tarih="01.06.2020", alinti="dürüstlük kuralına uymakla yükümlüdür")
    assert r["tarihteki_hal"]["durum"] == "BELIRSIZ" and r["tarihsel_surum"] is False
    assert "mevzuat_tarihsel_surum_yok" in r["uyari_kodlari"] and "yürürlükten kal" in r["tarihteki_hal"]["aciklama"]
    assert r["sonuc"] == "KISMI" and "bugünkü metinde" not in r["kanit"] and "yürürlükten kal" in r["kanit"]


async def test_kalkmadan_onceki_tarihte_okunan_hal_korunur(settings, store):
    srv, _ = _sunucu(settings, store, [dataclasses.replace(K, mevzuat_id="555556", no="556", tur="MULGA_KHK", ad="ESKİ KHK")], ESKI.format(no="556").encode())
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:555556", madde="1", tarih="01.06.2010")  # 556: kalkis 10.01.2017
    assert r["tarihteki_hal"]["durum"] == "AYNI" and r["kalkis"] == {"tarih": "10.01.2017", "yeni": "6769"}


@pytest.mark.parametrize("kalkis,gun,durum", [
    ({"yeni": "6100", "tarih": "2011-10-01"}, "2011-10-01", "BELIRSIZ"),   # kalktigi gun artik "ayni" denmez
    ({"yeni": "6100", "tarih": "2011-10-01"}, "2011-09-30", "AYNI"),
    ({"yeni": None, "tarih": None}, "1990-01-01", "BELIRSIZ"),             # kalkis gunu bilinmiyor
    (None, "1990-01-01", "BELIRSIZ"),
])
def test_kalkmis_hal_sinir_gunu(kalkis, gun, durum):
    from datetime import date
    hal = {"tarih": "x", "durum": "AYNI", "aciklama": "degisiklik yok", "sonraki_degisiklikler": [], "eski_ibareler": [], "notlar": []}
    assert mz.kalkmis_hal(hal, "1086", kalkis, date.fromisoformat(gun))["durum"] == durum
    assert mz.kalkmis_hal(hal | {"durum": "YURURLUKTE_DEGIL"}, "1086", kalkis, date.fromisoformat(gun))["durum"] == "YURURLUKTE_DEGIL"


# ------------------------------------------------------------------ ek ve gecici madde
async def test_tekrarlanan_gecici_madde_tek_metin_gibi_teyit_edilmez(kalkmis):
    srv, mid = kalkmis
    r = await call(srv, "mevzuat_getir", mevzuat=mid, madde="geçici 1")
    assert r["durum"] == "BELIRSIZ" and [t["tekrar_sirasi"] for t in r["tekrarlar"]] == [1, 2] and "metin" not in r
    r = await call(srv, "mevzuat_getir", mevzuat=mid, madde="geçici 1", alinti="Geçiş hükmünün ikinci metni")
    assert r["sonuc"] == "KISMI" and r["kesin_teyit"] is False and "tekrar_sirasi=2" in r["kanit"]


async def test_ek_madde_ana_maddeyle_karismaz(settings, store):
    srv, _ = _sunucu(settings, store, [K], ESKI.format(no="9901").encode())
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="ek 1", alinti="Ek hüküm metni burada yazılıdır")
    assert r["madde"] == "ek:1" and r["sonuc"] == "TEYIT_EDILDI"
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="Ek hüküm metni burada yazılıdır")
    assert r["sonuc"] == "HATALI" and r["baska_maddede"] == ["ek:1"] and r["kesin_teyit"] is False
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="ek 7", alinti="Ek hüküm metni burada yazılıdır")
    assert r["durum"] == "YOK" and r["sonuc"] == "BELIRSIZ" and r["kesin_teyit"] is False


async def test_ek_gecici_yazimi_ana_madde_diye_tahmin_edilmez(settings, store):
    srv, _ = _sunucu(settings, store, [K], ESKI.format(no="9901").encode())
    assert (await call(srv, "mevzuat_getir", mevzuat="9901", madde="ek geçici 1"))["hata"] == "gecersiz_girdi"


# ------------------------------------------------------------------ ozet uyusmazligi
async def test_onbellekte_degismis_karar_metni_ozetine_guvenilerek_teyit_edilmez(server, store, fake):
    await call(server, "ictihat_ara", phrase="x")
    await call(server, "ictihat_getir", belge_id="100001")
    uydurma = "Davacının tazminat istemi her durumda kabul edilmelidir"
    store._db.execute("UPDATE decision_doc SET markdown = markdown || ? WHERE doc_id='100001'", ("\n\n" + uydurma,))
    r = await call(server, "ictihat_dogrula", belge_id="100001", alinti=uydurma)
    assert r["sonuc"] == "HATALI" and r["kesin_teyit"] is False, "bozuk kopya atilir, resmi metin yeniden okunur"
    assert fake.doc_calls == 2
    assert any(x["action"] == "ozet_uyusmazligi" for x in store.ledger_list("100001"))


async def test_onbellekte_degismis_mevzuat_belgesi_kullanilmaz_ve_onarilir(settings, store):
    import zlib
    srv, up = _sunucu(settings, store, [K], ESKI.format(no="9901").encode())
    await call(srv, "mevzuat_getir", mevzuat="9901", madde="1")
    store._db.execute("UPDATE mevzuat_doc SET raw_z=?", (zlib.compress(ESKI.format(no="9901").replace("dürüstlük", "uydurma").encode()),))
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="2", alinti="yayımı tarihinde yürürlüğe girer")
    assert r["sonuc"] == "TEYIT_EDILDI" and up.belge_cagri == 2 and r["belge"]["onbellekten"] is False
    assert store.mevzuat_doc_son("777001") is not None, "ayni ozetle yeniden inen belge bozuk satirin yerine yazilir"


# ------------------------------------------------------------------ kesin_teyit alani
async def test_kesin_teyit_yalniz_engelsiz_tam_teyitte(server, store):
    await call(server, "ictihat_ara", phrase="x")
    tam = dict(belge_id="100001", daire="H11", esas_no="2021/35162", karar_no="2021/9017", tarih="05.10.2021")
    r = await call(server, "ictihat_dogrula", **tam)
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kesin_teyit"] is True and "teyit_engelleri" not in r
    r = await call(server, "ictihat_dogrula", **tam | {"esas_no": "2021/99999"})
    assert r["sonuc"] == "HATALI" and r["kesin_teyit"] is False and r["teyit_engelleri"] == ["sonuc_hatali"]
    r = await call(server, "ictihat_dogrula", daire="H11", esas_no="2000/1")
    assert r["sonuc"] == "BELIRSIZ" and r["kesin_teyit"] is False
    r = await call(server, "ictihat_getir", belge_id="100001")
    assert "kesin_teyit" not in r, "alan yalniz teyitle karisabilecek araclarda"


async def test_degismis_madde_olay_tarihi_verilmeden_kesin_teyit_sayilmaz(settings, store):
    from tests.test_mevzuat_araclari import BELGE
    srv, _ = _sunucu(settings, store, [K], BELGE)
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="2", alinti="Aşağıdakiler kapsam dışıdır")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kesin_teyit"] is False and r["teyit_engelleri"] == ["mevzuat_tarih_verilmedi"]
    r = await call(srv, "mevzuat_getir", mevzuat="9901", madde="1", alinti="Bu Kanunun amacı denemedir")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kesin_teyit"] is True, "hic degismemis maddede tarih sorulmaz"


async def test_metin_getirmek_ve_durum_sormak_teyit_degildir(settings, store):
    from tests.test_mevzuat_araclari import BELGE
    srv, _ = _sunucu(settings, store, [K], BELGE)
    for arac in ("mevzuat_getir", "mevzuat_durum"):
        r = await call(srv, arac, mevzuat="9901", madde="1")
        assert r["kesin_teyit"] is False and r["teyit_engelleri"][0] == "atif_sinanmadi", arac


def test_kesin_teyit_ancak_teyit_edildi_ile_dogru_olur():
    for sonuc in ("KISMI", "BELIRSIZ", "HATALI", None):
        assert ev.teyit_alani("ictihat_dogrula", {"sonuc": sonuc, "uyari_kodlari": []})["kesin_teyit"] is False
    for kod in ev.TEYIT_ENGELI:
        d = ev.teyit_alani("mevzuat_getir", {"sonuc": "TEYIT_EDILDI", "uyari_kodlari": [kod]})
        assert d == {"kesin_teyit": False, "teyit_engelleri": [kod]}
    assert ev.TEYIT_ENGELI <= set(ev.UYARI_KODLARI)
    assert ev.teyit_alani("ictihat_ara", {"sonuclar": []}) == {}


# ------------------------------------------------------------------ defter
async def test_birden_cok_aday_da_deftere_yazilir(server, store):
    for i, birim in ((1, "11. Hukuk Dairesi"), (2, "12. Hukuk Dairesi")):
        store.upsert_meta(doc_id=f"90000{i}", item_type="YARGITAYKARARI", birim_adi=birim, birim_kodu=f"H1{i}", esas_no="2015/77",
                          karar_no="2016/88", karar_tarihi="2016-01-05", karar_tarihi_str="05.01.2016", karar_turu="KARAR", kesinlesme="")
    r = await call(server, "ictihat_dogrula", esas_no="2015/77", karar_no="2016/88", kaynak="yerel")
    assert r["kunye_durumu"] == "birden_fazla_aday" and r["kesin_teyit"] is False
    assert isinstance(r["defter_no"], int) and f"kaydı: {r['defter_no']}" in r["kanit"]


async def test_defterde_getirme_ile_teyit_ayrilir(server):
    await call(server, "ictihat_ara", phrase="x")
    await call(server, "ictihat_getir", belge_id="100001")
    await call(server, "ictihat_dogrula", belge_id="100001", daire="H11", esas_no="2021/35162", karar_no="2021/9017", tarih="05.10.2021")
    await call(server, "ictihat_dogrula", belge_id="100001", esas_no="2021/99999")
    r = await call(server, "teyit_defteri", ref="100001")
    assert {(x["action"], x["teyit"]) for x in r["kayitlar"]} == {("getir", False), ("dogrula", True), ("dogrula", False)}
    assert r["kesin_teyit"] is False and r["teyit_engelleri"] == ["atif_sinanmadi"]


# ------------------------------------------------------------------ sozlesme
def test_sozlesme_teyit_alanlarini_yazar():
    s = SOZLESME["teyit_dili"]
    assert s["sonuc_degerleri"] == ["TEYIT_EDILDI", "KISMI", "BELIRSIZ", "HATALI"] and s["araclar"] == list(ev.TEYIT_ARACLARI)
    assert sorted(s["engelleyen_kodlar"]) == sorted(ev.TEYIT_ENGELI)


def test_talimat_sohbet_modeline_kesin_dili_yasaklar():
    from hukuk_mcp.server import INSTRUCTIONS
    assert "kesin_teyit false ise teyitli deme" in INSTRUCTIONS and "teyit_engelleri" in INSTRUCTIONS
