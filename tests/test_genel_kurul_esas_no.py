"""Genel Kurul esas numarasi: kararin metni daire numarasiyla yazar (2011/1-43), kayit yalniz sirayla (2011/43).

Uygulama icindeki denemede bulundu (CGK 2011/43 E., 2011/93 K., belge 77075500): dort alan da uyumluyken sonuc BELIRSIZ'di.
Olcum 2026-12-22, veri setindeki 43.970 Genel Kurul karari: 11.586'sinda metin ile kayit boyle ayrisiyor. Ayni yil ve sirada iki ayri
daire numarasi yalniz 27 cift, hicbirinde karar numarasi ayni degil; bu yuzden esas ile karar numarasi birlikte aranir.
"""
import pytest

pytest.importorskip("pyarrow")

from hukuk_mcp.normalize import esas_uyumu  # noqa: E402
from hukuk_mcp.verify import anilan_kararlari_cikar, kimlik_capraz_kontrol, kurul_esas_no  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_teyit_resmi_metin import _belge, ortam  # noqa: E402,F401
from tests.test_veriseti import kurulu, veri, vs_server  # noqa: E402,F401

HGK = dict(daire="HGK", karar_no="2025/693")
BAS = "Hukuk Genel Kurulu         2017/11-1258 E.  ,  2025/693 K."
SON = "05.11.2025 tarihinde oybirliğiyle karar verildi."


# ------------------------------------------------------------------ karsilastirma kurali
@pytest.mark.parametrize("yazilan,kayitli,kod,beklenen", [
    ("2011/43", "2011/1-43", "CGK", True),      # daire numarasini yazmamak yanlis degildir
    ("2011/1-43", "2011/1-43", "CGK", True),
    ("2011/1-43", "2011/43", "CGK", None),      # kayitta daire numarasi yok: metinden denetlenir
    ("2011/6-43", "2011/1-43", "CGK", False),
    ("2011/1-43", "2011/44", "CGK", False),
    ("2011/1-43", "2012/43", "CGK", False),
    ("2011/1-43", "2011/143", "CGK", False),
    ("2011/1-43", "2011/43", "C1", False),      # kural yalniz Hukuk ve Ceza Genel Kurulu icindir
    ("2011/43", "2011/1-43", None, False),
    ("2011/43", "-", "CGK", False),
])
def test_esas_uyumu(yazilan, kayitli, kod, beklenen):
    assert esas_uyumu(yazilan, kayitli, kod) is beklenen


@pytest.mark.parametrize("bas,beklenen", [
    ("**Ceza Genel Kurulu         2011/1-43 E.  ,  2011/93 K.**", "2011/1-43"),
    ("Hukuk Genel Kurulu 2005/16HD-32 E., 2005/1 K.", "2005/16-32"),
    ("Ceza Genel Kurulu 2004/4.MD-187 E., 2005/9 K.", "2004/4-187"),
    ("Ceza Genel Kurulu 2005/17 HD-109 E., 2005/105 K.", "2005/17-109"),
    ("Hukuk Genel Kurulu 2012/1–1017 E. , 2013/5 K.", "2012/1-1017"),
    ("Ceza Genel Kurulu 2004/YYB-111 E., 2004/120 K.", "2004/YYB-111"),
    ("Ceza Genel Kurulu 2020/227 E. , 2021/591 K.", None),
    ("1. Ceza Dairesi 2011/1-43 E. , 2011/93 K.", None),
    ("Mahkemece Ceza Genel Kurulu 2011/1-43 E. , 2011/93 K. kararına uyulmuştur.", None),  # yalniz kendi basligi
])
def test_kurul_esas_no(bas, beklenen):
    assert kurul_esas_no(bas) == beklenen


def test_kimlik_daire_numarasini_fark_saymaz_ama_karar_numarasini_ister():
    bas = "**Ceza Genel Kurulu 2011/1-43 E. , 2011/93 K.** İçtihat Metni"
    assert kimlik_capraz_kontrol(bas, "2011/43", "2011/93")["durum"] == "eslesti"
    assert kimlik_capraz_kontrol(bas, "2011/43", "2011/94")["durum"] == "celisti"
    assert kimlik_capraz_kontrol(bas, "2011/44", "2011/93")["durum"] == "kismi"
    assert kimlik_capraz_kontrol(bas, "2011/6-43", "2011/93")["durum"] == "kismi"
    assert kimlik_capraz_kontrol("1. Ceza Dairesi 2011/1-43 E. , 2011/93 K.", "2011/43", "2011/93")["durum"] == "kismi"


def test_karar_kendini_anilan_karar_saymaz():
    metin = "**Ceza Genel Kurulu 2011/1-43 E. , 2011/93 K.** Kurulun 2010/6-12 E., 2010/50 K. sayılı kararı."
    assert [a["esas_no"] for a in anilan_kararlari_cikar(metin, "2011/43", "2011/93")] == ["2010/6-12"]


# ------------------------------------------------------------------ arac
@pytest.mark.parametrize("bas", [BAS, BAS.replace("11-1258", "11.HD-1258"), BAS.replace("11-1258", "1258")])
async def test_daire_numarasiz_atif_teyit_edilir(ortam, bas):
    srv, up = ortam
    _belge(up, kimlik="1200912600", bas=bas, son=SON)
    r = await call(srv, "ictihat_dogrula", **HGK, esas_no="2017/1258", tarih="05.11.2025")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kimlik_capraz_kontrol"] == "eslesti"
    yazimi = any("2017/11-1258" in n for n in r["notlar"])
    assert yazimi is ("11" in bas.split("E.")[0].split("/")[1])  # basliktaki yazim soylenir


async def test_basliktaki_gibi_yazilan_atif_bulunur_ve_teyit_edilir(ortam):
    srv, up = ortam
    _belge(up, kimlik="1200912600", bas=BAS, son=SON)
    r = await call(srv, "ictihat_dogrula", **HGK, esas_no="2017/11-1258", tarih="05.11.2025")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["belge_id"] == "1200912600"
    assert r["alanlar"]["esas_no"] == {"beklenen": "2017/11-1258", "kayitli": "2017/1258", "uyumlu": True, "metinde": "2017/11-1258"}
    r = await call(srv, "ictihat_dogrula", esas_no="2017/11-1258", karar_no="2025/693")  # daire yazilmasa da
    assert r["sonuc"] == "TEYIT_EDILDI" and r["belge_id"] == "1200912600"


async def test_yanlis_daire_numarasi_hatali(ortam):
    srv, up = ortam
    _belge(up, kimlik="1200912600", bas=BAS, son=SON)
    r = await call(srv, "ictihat_dogrula", **HGK, esas_no="2017/4-1258")
    assert r["sonuc"] == "HATALI" and r["alanlar"]["esas_no"]["uyumlu"] is False
    assert any("2017/11-1258" in n for n in r["notlar"])


async def test_daire_numarasi_metinde_yoksa_kismi(ortam):
    srv, up = ortam
    _belge(up, kimlik="1200912600", bas=BAS.replace("11-1258", "1258"), son=SON)
    r = await call(srv, "ictihat_dogrula", **HGK, esas_no="2017/11-1258")
    assert r["sonuc"] == "KISMI" and r["alanlar"]["esas_no"]["uyumlu"] is None


async def test_dairede_kisa_cizgili_numara_genis_eslesmez(ortam):
    srv, up = ortam
    r = await call(srv, "ictihat_dogrula", daire="11. Hukuk Dairesi", esas_no="2021/1-35162", karar_no="2021/9017")
    assert r["sonuc"] == "BELIRSIZ" and up.belge_istekleri == []


async def test_arama_kaydinda_da_metinden_denetlenir(server, fake, store):
    store.upsert_meta(doc_id="700002", item_type="YARGITAYKARARI", birim_adi="Ceza Genel Kurulu", birim_kodu="CGK", esas_no="2011/43",
                      karar_no="2011/93", karar_tarihi="2011-05-17", karar_tarihi_str="17.05.2011", karar_turu=None, kesinlesme=None)
    fake.belgeler["700002"] = "<p><b>Ceza Genel Kurulu 2011/1-43 E. , 2011/93 K.</b></p><p>17.05.2011 günü oybirliğiyle karar verildi.</p>".encode()
    r = await call(server, "ictihat_dogrula", esas_no="2011/1-43", karar_no="2011/93")  # daire ve tarih sorulmasa da metin istenir
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kunye_kaynagi"] == "yerel"
    r = await call(server, "ictihat_dogrula", esas_no="2011/6-43", karar_no="2011/93")
    assert r["sonuc"] == "HATALI"
    g = await call(server, "ictihat_getir", belge_id="700002")
    assert g["kimlik_capraz_kontrol"]["durum"] == "eslesti" and g["anilan_kararlar"] == []
