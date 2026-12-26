"""Resmi link (kaynak_url) ve yalniz belge numarasiyla verilen kararin kunyesi (kullanici, 2026-12-22).

Avukat dilekcede https://mevzuat.adalet.gov.tr/ictihat/<numara> linkini kullanir. Numarayla verilen karar daha once
aranmamissa kunye once yerel veri setinden (kopru aciksa), yoksa Bedesten metninin basligindan okunur.
"""

import pytest

pytest.importorskip("pyarrow")

from hukuk_mcp.verify import baslik_kunyesi  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_veriseti import _kopru_yaz, kurulu, veri, vs_server  # noqa: E402,F401

LINK = "https://mevzuat.adalet.gov.tr/ictihat/"


# ------------------------------------------------------------------ baslik
@pytest.mark.parametrize("bas,beklenen", [
    ("**Danıştay 6. Daire Başkanlığı 2020/2341 E. , 2024/550 K.**\n\n**\"İçtihat Metni\"**",
     ("Danıştay 6. Daire Başkanlığı", "D6", "2020/2341", "2024/550", "DANISTAYKARAR")),
    ("**3. Hukuk Dairesi 2023/5801 E. , 2024/3516 K.**", ("3. Hukuk Dairesi", "H3", "2023/5801", "2024/3516", "YARGITAYKARARI")),
    ("**(Kapatılan)16. Hukuk Dairesi 2006/1308 E. , 2006/4038 K.**", ("16. Hukuk Dairesi", "H16", "2006/1308", "2006/4038", "YARGITAYKARARI")),
    ("**Hukuk Genel Kurulu 2007/8-145 E., 2007/176 K.**", ("Hukuk Genel Kurulu", "HGK", "2007/8-145", "2007/176", "YARGITAYKARARI")),
    ("**9. Daire 2000/1835 E. , 2002/3812 K.**", ("9. Daire", "D9", "2000/1835", "2002/3812", "DANISTAYKARAR")),
    ("Ankara Bölge Adliye Mahkemesi 5. Hukuk Dairesi 2020/1 E. , 2021/2 K.",
     ("Ankara Bölge Adliye Mahkemesi 5. Hukuk Dairesi", "H5", "2020/1", "2021/2", "")),  # kod mahkemeyi ayirt etmez
])
def test_baslik_kunyesi_gercek_bicimler(bas, beklenen):
    b = baslik_kunyesi(bas)
    assert (b["birim_adi"], b["birim_kodu"], b["esas_no"], b["karar_no"], b["item_type"]) == beklenen
    assert b["karar_tarihi"] is None


@pytest.mark.parametrize("bas", ["", "T.C. YARGITAY 11. HUKUK DAİRESİ", "Taraflar arasındaki dava. " * 20 + "3. Hukuk Dairesi 2023/1 E. , 2024/2 K.",
                                 "MAHKEMESİ : Asliye Hukuk Mahkemesi SAYISI : 2014/280 E., 2016/383 K."])
def test_baslik_kunyesi_yalniz_belge_basindaki_baslik(bas):
    assert baslik_kunyesi(bas) is None  # metnin icindeki atif ya da alt mahkeme numarasi kunye sayilmaz


# ------------------------------------------------------------------ numarayla verilen karar
async def test_getir_veri_setinden_kunye_ve_link(vs_server):
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    r = await call(srv, "ictihat_getir", belge_id="300001")
    assert "E. 2021/35162" in r["kunye"] and "05.10.2021" in r["kunye"] and r["kunye_kaynagi"] == "veriseti"
    assert r["kimlik_capraz_kontrol"]["durum"] == "eslesti" and r["kaynak_url"] == LINK + "300001"


async def test_getir_kopru_kapaliyken_kunye_baslikdan(vs_server):
    srv, *_ = vs_server
    r = await call(srv, "ictihat_getir", belge_id="300001")
    assert "11. Hukuk Dairesi" in r["kunye"] and "K. 2021/9017" in r["kunye"] and r["kunye_kaynagi"] == "metin_basligi"


async def test_dogrula_yalniz_numarayla_verilen_karar(vs_server):
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    r = await call(srv, "ictihat_dogrula", belge_id="300001", daire="H11", esas_no="2021/35162", karar_no="2021/9017", tarih="05.10.2021")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kunye_kaynagi"] == "veriseti" and r["kaynak_url"] == LINK + "300001"
    r = await call(srv, "ictihat_dogrula", belge_id="300001", daire="H11", esas_no="2021/35163", karar_no="2021/9017")
    assert r["sonuc"] == "HATALI" and r["alanlar"]["esas_no"]["uyumlu"] is False
    assert up.belge_istekleri == ["300001"]  # metin bir kez cekilir


async def test_dogrula_baslikdan_kunye_tarih_bilinmiyorsa_teyit_vermez(vs_server):
    srv, up, _ = vs_server  # kopru kapali: veri setinde olmayan yeni karar gibi
    up.belgeler["300001"] = up.belgeler["300001"].replace("05.10.2021".encode(), b"...")  # tarih metinde silinmis
    r = await call(srv, "ictihat_dogrula", belge_id="300001", daire="H11", esas_no="2021/35162", karar_no="2021/9017")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kunye_kaynagi"] == "metin_basligi"
    r = await call(srv, "ictihat_dogrula", belge_id="300001", esas_no="2021/35162", tarih="05.10.2021")
    assert r["sonuc"] == "KISMI" and r["alanlar"]["tarih"]["uyumlu"] is None  # tarih metinde yok: ne teyit ne aleyhe
    assert any("tarih" in n.lower() for n in r["notlar"])
    r = await call(srv, "ictihat_dogrula", belge_id="300001", karar_no="2021/9018")
    assert r["sonuc"] == "HATALI"


async def test_dogrula_yalniz_numara_kunyeyi_gosterir(vs_server):
    srv, *_ = vs_server
    r = await call(srv, "ictihat_dogrula", belge_id="300001")
    assert r["sonuc"] == "BELIRSIZ" and "2021/35162" in r["kunye"] and r["kunye_durumu"] == "verilmedi"


async def test_dogrula_metni_olmayan_numara(vs_server):
    srv, *_ = vs_server
    r = await call(srv, "ictihat_dogrula", belge_id="999999", esas_no="2021/1")
    assert r["sonuc"] == "BELIRSIZ" and r["kunye_durumu"] == "bilinmiyor" and r["kunye"] is None
    _, up, _ = vs_server
    once = len(up.belge_istekleri)
    r = await call(srv, "ictihat_dogrula", belge_id="999999", alinti="olmayan kararin olmayan cumlesi")
    assert r["hata"] == "bulunamadi" and len(up.belge_istekleri) == once + 1  # olmayan belge iki kez istenmez


# ------------------------------------------------------------------ link her cevapta
async def test_link_aramada_ve_yerel_sonucta(server):
    r = await call(server, "ictihat_ara", phrase="ortaklık")
    assert r["sonuclar"] and all(x["kaynak_url"] == LINK + x["id"] for x in r["sonuclar"])
    await call(server, "ictihat_getir", belge_id="100001")
    r = await call(server, "ictihat_onbellekte_ara", sorgu="ortaklıktan çıkarma")
    assert r["sonuclar"][0]["kaynak_url"] == LINK + "100001"


async def test_link_yalniz_bedesten_kimligi_verilince(vs_server):
    srv, _, ayar = vs_server
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="2021/35162", kaynak="veriseti")
    assert "kaynak_url" not in r["sonuclar"][0]  # kopru kapali: kimlik de link de yok
    _kopru_yaz(ayar.kopru_path)
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="2021/35162", kaynak="veriseti")
    assert r["sonuclar"][0]["kaynak_url"] == LINK + "300001"
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="1962/18", kaynak="veriseti")
    assert "kaynak_url" not in r["sonuclar"][0]  # AYM kimligi bu sitede yok


def test_mahkeme_adi_kunyede_iki_kez_yazilmaz():
    """2026-12-25, Ortak Avukat baglantisi denenirken: basligi 'Danıştay 8. Daire Başkanlığı' olan kararin kunyesi
    'Danıştay Danıştay 8. Daire Başkanlığı' cikiyordu. Kunye dilekceye boyle gecerdi."""
    from hukuk_mcp.server import _kunye
    from hukuk_mcp.verify import baslik_kunyesi

    assert _kunye(baslik_kunyesi("**Danıştay 8. Daire Başkanlığı         2024/6323 E.  ,  2026/722 K.**\n")) == (
        "Danıştay 8. Daire Başkanlığı, E. 2024/6323, K. 2026/722")
    assert _kunye({"item_type": "YARGITAYKARARI", "birim_adi": "3. Hukuk Dairesi"}) == "Yargıtay 3. Hukuk Dairesi"
    assert _kunye({"item_type": "YARGITAYKARARI", "birim_adi": "Yargıtay"}) == "Yargıtay"
    assert _kunye({"item_type": "KYB", "birim_adi": ""}) == "Yargıtay KYB"
