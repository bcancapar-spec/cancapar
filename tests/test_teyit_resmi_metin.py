"""Daire ve karar tarihi de resmi metinden denetlenir (kullanici karari, 2026-12-22: "Evet, ekle").

Olcum (veri setinden 30.000 rastgele karar): kayittaki tarih ile kararin kendi metnindeki tarih Yargitay'da %1-2,
istinaf ve ilk derecede %7 farkli. Kayitla uyum tek basina teyit degildir; metinde okunamayan alan da teyit edilmis sayilmaz.
"""
import pytest

pytest.importorskip("pyarrow")

from hukuk_mcp.normalize import canonical_birim  # noqa: E402
from hukuk_mcp.verify import metin_karar_tarihleri, metin_mahkemesi_ayni  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_veriseti import _kopru_yaz, kurulu, veri, vs_server  # noqa: E402,F401

BASLIK = "11. Hukuk Dairesi 2021/35162 E. , 2021/9017 K."


# ------------------------------------------------------------------ karar tarihi yeri (gercek metinlerden kisaltilmis bicimler)
@pytest.mark.parametrize("metin,beklenen", [
    ("harcın iadesine, 24.04.2012 gününde oybirliği ile karar verildi.", ["2012-04-24"]),
    ("gelir kaydedilmesine27.04.2015 gününde oybirliğiyle karar verildi.", ["2015-04-27"]),  # bosluksuz
    ("ONANMASINA, 02.07.2018 tarihinde, üye ...’in karşıoyu ve oyçokluğuyla karar verildi.\n\nKARŞI OY:\nSanık 01.01.2010 tarihinde "
     "yakalanmış, oybirliğiyle karar verildi.", ["2018-07-02"]),  # karsi oydaki tarih sayilmaz
    ("oybirliğiyle karar verildi. 05.02.2008 (Salı)", ["2008-02-05"]),
    ("Dairemizin 10.3.2010 tarihinde oybirliğiyle karar verildi. Bu kez\n5 . 4 . 2012 tarihinde oy çokluğu ile karar verildi.", ["2012-04-05"]),
    ("ESAS NO : 2018/841 Esas\nDAVA TARİHİ : 13/09/2018\nKARAR TARİHİ : 30/06/2021\n\nDava 13/09/2018 tarihinde açıldı.", ["2021-06-30"]),
    ("KARAR TARİHİ : 13/11/2025\nKesin olmak üzere oybirliği ile karar verildi.14/01/2026", ["2025-11-13", "2026-01-14"]),  # ikisi de bildirilir
    ("verilen karar açıkça okunup usulen anlatıldı. 12/04/2022\nKatip Hakim", ["2022-04-12"]),
    ("23.01.2020 tarihinde sistem üzerinden devrine karar verilmiştir. Bu nedenle esasının kapatılmasına karar verildi.", []),
    ("BOZULMASINA, .../.../2013 gününde oybirliğiyle karar verildi.", []),
    ("Davacı 27.02.2012 tarihli dilekçesiyle dava açmıştır.", []),
    ("İNCELENEN KARARIN\nMAHKEMESİ : İZMİR 1. ASLİYE TİCARET MAHKEMESİ\nTARİHİ : 27.02.2018\n", []),  # alt mahkemenin tarihi
    ("45.13.2012 gününde oybirliği ile karar verildi.", []),
    ("", []),
])
def test_metin_karar_tarihleri(metin, beklenen):
    assert metin_karar_tarihleri(metin) == beklenen


@pytest.mark.parametrize("bas,ad,beklenen", [
    ("T.C.\nİSTANBUL\n12. ASLİYE TİCARET MAHKEMESİ\n\nESAS NO : 2019/558", "İstanbul 12. Asliye Ticaret Mahkemesi", True),
    ("T.C. Ankara Bölge Adliye Mahkemesi 21.Hukuk Dairesi 2020/396 Esas", "Ankara Bölge Adliye Mahkemesi 21. Hukuk Dairesi", True),
    ("Ankara Bölge Adliye Mahkemesi BAM 31. HUKUK DAİRESİ Esas-Karar No:", "Ankara Bölge Adliye Mahkemesi 31. Hukuk Dairesi", True),
    ("T.C. YARGITAY 11. HUKUK DAİRESİ", "11. Hukuk Dairesi", True),
    ("T.C. YARGITAY 11. HUKUK DAİRESİ", "1. Hukuk Dairesi", False),
    ("T.C.\nİSTANBUL\nBÖLGE ADLİYE MAHKEMESİ\n3. HUKUK DAİRESİ\nİNCELENEN KARARIN\nMAHKEMESİ: BAKIRKÖY 6. ASLİYE TİCARET MAHKEMESİ",
     "Bakırköy 6. Asliye Ticaret Mahkemesi", False),  # denetlenen alt mahkeme, karari veren degil
    ("T.C. ... 6. ASLİYE TİCARET MAHKEMESİ", "Ankara 6. Asliye Ticaret Mahkemesi", False),  # sehir maskeli
    ("T.C. İSTANBUL 12. ASLİYE TİCARET MAHKEMESİ", "", False),
])
def test_metin_mahkemesi_ayni(bas, ad, beklenen):
    assert metin_mahkemesi_ayni(bas, ad) is beklenen


def test_iddk_kararin_kendi_yazimiyla_taninir():
    assert canonical_birim("DANIŞTAY İDARİ DAVA DAİRELERİ KURULU") == canonical_birim("İdare Dava Daireleri Kurulu") == "IDDK"


# ------------------------------------------------------------------ arac
def _belge(up, bas=BASLIK, son="05.10.2021 tarihinde oybirliğiyle karar verildi.", kimlik="300001"):
    up.belgeler[kimlik] = f"<html><body><b>{bas}</b><p>Ortaklıktan çıkarma son çaredir.</p><p>{son}</p></body></html>".encode()


KUNYE = dict(daire="11. Hukuk Dairesi", esas_no="2021/35162", karar_no="2021/9017")


@pytest.fixture
def ortam(vs_server):
    srv, up, ayar = vs_server
    _kopru_yaz(ayar.kopru_path)
    return srv, up


async def test_daire_ve_tarih_metinde_de_ayniysa_teyit(ortam):
    srv, up = ortam
    _belge(up)
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih="05.10.2021")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kunye_durumu"] == "uyumlu"
    assert r["alanlar"]["tarih"]["metinde"] == ["05.10.2021"] and r["alanlar"]["daire"]["metinde"] == "11. Hukuk Dairesi"


async def test_metinde_tarih_yoksa_kismi(ortam):
    srv, up = ortam
    _belge(up, son=".../.../2021 tarihinde oybirliğiyle karar verildi.")
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih="05.10.2021")
    assert r["sonuc"] == "KISMI" and r["kunye_durumu"] == "kismi"
    assert r["alanlar"]["tarih"]["uyumlu"] is None and r["alanlar"]["esas_no"]["uyumlu"] is True
    assert any("tarih" in n and "okunamadi" in n for n in r["notlar"])
    r = await call(srv, "ictihat_dogrula", **KUNYE)  # tarih sorulmadiysa eksik degildir
    assert r["sonuc"] == "TEYIT_EDILDI"


@pytest.mark.parametrize("yazilan", ["05.10.2021", "15.10.2021"])
async def test_kayit_ile_metin_farkliysa_ikisi_de_soylenir(ortam, yazilan):
    srv, up = ortam
    _belge(up, son="15.10.2021 tarihinde oybirliğiyle karar verildi.")
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih=yazilan)
    assert r["sonuc"] == "KISMI" and r["alanlar"]["tarih"]["uyumlu"] is None
    assert any("15.10.2021" in n and "05.10.2021" in n for n in r["notlar"])


async def test_ne_kayitta_ne_metinde_olan_tarih_hatali(ortam):
    srv, up = ortam
    _belge(up)
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih="06.10.2021")
    assert r["sonuc"] == "HATALI" and r["alanlar"]["tarih"]["uyumlu"] is False


async def test_kayittaki_daire_metindekiyle_celisirse_teyit_yok(ortam):
    srv, up = ortam
    _belge(up, bas="12. Hukuk Dairesi 2021/35162 E. , 2021/9017 K.")
    r = await call(srv, "ictihat_dogrula", **KUNYE)
    assert r["sonuc"] == "KISMI" and r["alanlar"]["daire"]["uyumlu"] is None
    assert any("12. Hukuk Dairesi" in n for n in r["notlar"])


async def test_alinti_tutsa_da_eksik_kunye_teyit_olmaz(ortam):
    srv, up = ortam
    _belge(up, son="tarihsiz")
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih="05.10.2021", alinti="Ortaklıktan çıkarma son çaredir.")
    assert r["alinti_durumu"] == "birebir" and r["sonuc"] == "KISMI"


async def test_kayit_yokken_tarih_metinden_teyit_edilir(vs_server):
    srv, up, _ = vs_server  # kopru kapali: veri setinde olmayan yeni karar gibi
    _belge(up)
    r = await call(srv, "ictihat_dogrula", belge_id="300001", **KUNYE, tarih="05.10.2021")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kunye_kaynagi"] == "metin_basligi"
    r = await call(srv, "ictihat_dogrula", belge_id="300001", **KUNYE, tarih="06.10.2021")
    assert r["sonuc"] == "HATALI" and any("05.10.2021" in n for n in r["notlar"])


async def test_ilk_derece_karari_kendi_basligiyla_teyit(ortam):
    srv, up = ortam
    _belge(up, kimlik="1187503400", bas="T.C.<br>ANTALYA<br>2. ASLİYE TİCARET MAHKEMESİ<br>ESAS NO : 2012/162 Esas<br>KARAR NO : 2026/34",
           son="KARAR TARİHİ : 13/01/2026")
    r = await call(srv, "ictihat_dogrula", esas_no="2012/162", karar_no="2026/34", tarih="13.01.2026")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["alanlar"]["tarih"]["metinde"] == ["13.01.2026"]


async def test_metinde_iki_farkli_tarih_varsa(ortam, vs_server):
    srv, up = ortam
    _belge(up, bas=BASLIK + "<br>KARAR TARİHİ : 01.09.2021")
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih="05.10.2021")
    assert r["sonuc"] == "TEYIT_EDILDI"  # kayit ile hukum cumlesi ayni
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih="01.09.2021")
    assert r["sonuc"] == "KISMI" and any("01.09.2021 ve 05.10.2021" in n for n in r["notlar"])  # metindeki satirdan yazilmis atif


# ------------------------------------------------------------------ kunye aramadan (yerel kayit)
async def test_arama_kaydi_da_metinle_denetlenir(server, fake):
    await call(server, "ictihat_ara", phrase="x")
    fake.belgeler["100001"] = f"<p>{BASLIK}</p><p>09.10.2021 tarihinde oybirliğiyle karar verildi.</p>".encode()
    r = await call(server, "ictihat_dogrula", belge_id="100001", **KUNYE, tarih="05.10.2021")
    assert r["sonuc"] == "KISMI" and r["kunye_kaynagi"] == "yerel" and fake.doc_calls == 1
    r = await call(server, "ictihat_dogrula", belge_id="100001", **KUNYE, tarih="05.10.2021")
    assert fake.doc_calls == 1  # metin bir kez cekilir


async def test_arama_kaydiyla_celisen_atif_icin_metin_istenmez(server, fake):
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire="H11", esas_no="2021/99999", tarih="05.10.2021")
    assert r["sonuc"] == "HATALI" and fake.doc_calls == 0


async def test_metin_alinamazsa_arama_kaydi_tek_basina_teyit_degil(server, fake):
    await call(server, "ictihat_ara", phrase="x", mahkeme="DANISTAY")
    r = await call(server, "ictihat_dogrula", belge_id="100004", daire="Danıştay 8. Daire", esas_no="2022/3157", tarih="01.03.2023")
    assert r["sonuc"] == "KISMI" and any("metni alinamadi" in n for n in r["notlar"])


async def test_bozuk_tarih_ag_oncesi_reddedilir(ortam):
    srv, up = ortam
    r = await call(srv, "ictihat_dogrula", **KUNYE, tarih="dün")
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["tarih"] and up.belge_istekleri == []


# ------------------------------------------------------------------ istinaf ve ilk derece: kod yok, tam ad var (gercek veri 2026-12-22)
ILK = "Antalya 2. Asliye Ticaret Mahkemesi"
ILK_BASLIK = "T.C.<br>ANTALYA<br>2. ASLİYE TİCARET MAHKEMESİ<br>ESAS NO : 2012/162 Esas<br>KARAR NO : 2026/34<br>KARAR TARİHİ : 13/01/2026"


async def test_ilk_derece_mahkemesi_tam_adiyla_teyit(ortam):
    srv, up = ortam
    _belge(up, kimlik="1187503400", bas=ILK_BASLIK, son="Karar verildi.")
    r = await call(srv, "ictihat_dogrula", daire=ILK, esas_no="2012/162", karar_no="2026/34", tarih="13.01.2026")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["alanlar"]["daire"]["metinde"] == ILK
    baska = dict(daire="Antalya 3. Asliye Ticaret Mahkemesi", esas_no="2012/162", karar_no="2026/34")
    r = await call(srv, "ictihat_dogrula", **baska)
    assert r["sonuc"] == "BELIRSIZ" and r["kunye_durumu"] == "bulunamadi"  # ayni numarali baska mahkemenin karari onerilmez
    r = await call(srv, "ictihat_dogrula", belge_id="1187503400", **baska)
    assert r["sonuc"] != "TEYIT_EDILDI" and r["alanlar"]["daire"]["uyumlu"] is not True


async def test_ilk_derece_mahkemesi_adi_metinde_silinmisse_kismi(ortam):
    srv, up = ortam
    _belge(up, kimlik="1187503400", bas=ILK_BASLIK.replace("ANTALYA", "..."), son="Karar verildi.")
    r = await call(srv, "ictihat_dogrula", daire=ILK, esas_no="2012/162", karar_no="2026/34")
    assert r["sonuc"] == "KISMI" and r["alanlar"]["daire"]["uyumlu"] is None


async def test_istinaf_kaydinda_kod_yoksa_tam_ad_yeter(server, fake, store):
    ad = "Ankara Bölge Adliye Mahkemesi 21. Hukuk Dairesi"
    store.upsert_meta(doc_id="700001", item_type="ISTINAFHUKUK", birim_adi=ad, birim_kodu=None, esas_no="2020/396",
                      karar_no="2022/668", karar_tarihi="2022-05-18", karar_tarihi_str="18.05.2022", karar_turu=None, kesinlesme=None)
    fake.belgeler["700001"] = ("<p>T.C. Ankara Bölge Adliye Mahkemesi 21.Hukuk Dairesi 2020/396 Esas 2022/668 Karar</p>"
                               "<p>oybirliğiyle karar verildi. 18/05/2022</p>").encode()
    r = await call(server, "ictihat_dogrula", belge_id="700001", daire=ad, esas_no="2020/396", karar_no="2022/668", tarih="18.05.2022")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["alanlar"]["daire"]["uyumlu"] is True
    r = await call(server, "ictihat_dogrula", belge_id="700001", daire="21. Hukuk Dairesi", esas_no="2020/396")
    assert r["sonuc"] != "TEYIT_EDILDI"  # hangi ilin dairesi oldugu yazilmamis


async def test_taninmayan_daire_yine_reddedilir(ortam):
    srv, up = ortam
    r = await call(srv, "ictihat_dogrula", daire="Bilinmeyen Kurul", esas_no="2021/1")
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["daire"] and up.belge_istekleri == []
