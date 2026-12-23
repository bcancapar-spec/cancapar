"""Maddenin belli bir tarihteki hali: belge sonundaki yururluk tablosu, dipnotlar ve metin ici isaretler. Sentetik metin."""
from datetime import date

import pytest

from hukuk_mcp import mevzuat_madde as mm
from hukuk_mcp import mevzuat_zaman as mz

BAS = """DENEME SÖZLEŞMELER KANUNU
Kanun Numarası : 9901
Kabul Tarihi : 11/1/2011
Yayımlandığı R. Gazete : Tarih : 4/2/2011 Sayı : 27836
"""
GOVDE = """Amaç
MADDE 1 - Bu Kanunun amacı sözleşmeleri düzenlemektir.
Bedel[1]
MADDE 2 - Bedel, tüketici endeksindeki değişime göre belirlenir.
Taraflar bedeli [2] serbestçe artırabilir.
MADDE 3 - (Değişik: 5/3/2020-7300/4 md.) Yeni hüküm uygulanır.
MADDE 4 - Bu maddede değişiklik yoktur ve metin aynıdır.
MADDE 5 - Beşinci maddenin hükmü burada yazar.
Yürürlük
MADDE 6 - Bu Kanun 1/7/2012 tarihinde yürürlüğe girer.
GEÇİCİ MADDE 1 - Geçiş hükmü burada yazar.
9901 SAYILI KANUNA EK VE DEĞİŞİKLİK GETİREN MEVZUATIN VEYA
ANAYASA MAHKEMESİ KARARLARININ YÜRÜRLÜĞE GİRİŞ
TARİHLERİNİ GÖSTERİR TABLO
"""
BASLIK = ("Değiştiren Kanunun/ KHK’nin veya İptal Eden Anayasa Mahkemesi Kararının Numarası | "
          "9901 Sayılı Kanunun Değişen veya İptal Edilen Maddeleri | Yürürlüğe Giriş Tarihi\n")
SATIRLAR = """7161 | 2 | 1/1/2019 tarihinden geçerli olmak üzere yayımı tarihinde
7300 | 3, Geçici Madde 1 | 10/3/2020
6217 | İşlenemeyen Hüküm | 14/4/2011
"""
DIPNOT = """[1] 17/1/2019 tarihli ve 7161 sayılı Kanunun 56 ncı maddesiyle, bu maddenin birinci fıkrasında yer alan “üretici endeksindeki artışa” ibaresi “tüketici endeksindeki değişime” şeklinde değiştirilmiştir.
[2] 17/1/2019 tarihli ve 7161 sayılı Kanunun 56 ncı maddesiyle bu fıkraya “serbestçe” ibaresi eklenmiştir."""


def belge(satirlar=SATIRLAR, govde=GOVDE, bas=BAS, baslik=BASLIK, dipnot=DIPNOT):
    return bas + govde + baslik + satirlar + dipnot


def sor(madde, tarih, metin=None):
    metin = metin or belge()
    durum, m, _ = mm.madde_bul(mm.maddelere_bol(metin), mm.etiket_coz(madde))
    assert durum == "bulundu"
    return mz.tarihte(m, mz.belge_oku(metin), tarih)


def test_belge_yururluk_tarihi_ve_tablo_okunur():
    b = mz.belge_oku(belge())
    assert b.yururluk == date(2012, 7, 1) and b.rg_tarihi == date(2011, 2, 4) and b.tablo_var and b.okunamayan == 0
    assert [(s.kaynak, s.maddeler, s.tarih, s.gecmise_etkili) for s in b.satirlar] == [
        ("7161", ("ana:2",), date(2019, 1, 1), True), ("7300", ("ana:3", "gecici:1"), date(2020, 3, 10), False),
        ("6217", (), date(2011, 4, 14), False)]


def test_yayimi_tarihinde_yururluk_resmi_gazete_tarihinden():
    b = mz.belge_oku(belge(govde=GOVDE.replace("1/7/2012 tarihinde yürürlüğe", "yayımı tarihinde yürürlüğe")))
    assert b.yururluk == date(2011, 2, 4)


def test_degismemis_madde_ayni():
    s = sor("4", date(2015, 1, 1))
    assert s["durum"] == "AYNI" and s["sonraki_degisiklikler"] == []


def test_tarihten_sonra_degisen_madde_eski_ibaresiyle_degismis():
    s = sor("2", date(2018, 6, 1))
    assert s["durum"] == "DEGISMIS" and [d["kaynak"] for d in s["sonraki_degisiklikler"]] == ["7161"]
    assert s["sonraki_degisiklikler"][0]["yururluk"] == "01.01.2019" and s["sonraki_degisiklikler"][0]["gecmise_etkili"] is True
    assert s["eski_ibareler"] == [{"eski": "üretici endeksindeki artışa", "yeni": "tüketici endeksindeki değişime", "dipnot": 1}]


def test_gecmise_etkili_degisiklikte_gecerlilik_tarihi_esas():
    # 7161 sayili Kanun 18.1.2019'da yayimlandi ama 1.1.2019'dan gecerli: 10.1.2019'da bugunku metin uygulanir
    assert sor("2", date(2019, 1, 10))["durum"] == "AYNI" and sor("2", date(2018, 12, 31))["durum"] == "DEGISMIS"


def test_metin_ici_isaret_tabloda_yoksa_belirsiz_ayni_sayilmaz():
    s = sor("3", date(2020, 1, 1), belge(satirlar=SATIRLAR.replace("7300 | 3, Geçici Madde 1", "7300 | Geçici Madde 1")))
    assert s["durum"] == "BELIRSIZ" and "7300" in s["aciklama"]


def test_kanundan_once_yururlukte_degil():
    s = sor("4", date(2012, 6, 30))
    assert s["durum"] == "YURURLUKTE_DEGIL" and "01.07.2012" in s["aciklama"]


def test_tablo_yoksa_ayni_denmez():
    metin = BAS + GOVDE.split("9901 SAYILI")[0]
    assert sor("4", date(2015, 1, 1), metin)["durum"] == "BELIRSIZ"


def test_tabloda_cozulemeyen_madde_ifadesi_belirsiz_ama_islenemeyen_hukum_not():
    s = sor("4", date(2015, 1, 1), belge(satirlar=SATIRLAR + "7400 | muhtelif maddeleri | 1/1/2021\n"))
    assert s["durum"] == "BELIRSIZ" and "7400" in s["aciklama"]
    s = sor("4", date(2015, 1, 1), belge(satirlar=SATIRLAR + "7401 | İşlenemeyen Hüküm | 1/1/2021\n"))
    assert s["durum"] == "AYNI" and any("7401" in n for n in s["notlar"])


def test_tarihi_okunamayan_satir_o_maddede_belirsiz_digerinde_degil():
    metin = belge(satirlar=SATIRLAR + "7500 | 5 | seçimden sonra\n")
    assert sor("5", date(2015, 1, 1), metin)["durum"] == "BELIRSIZ" and sor("4", date(2015, 1, 1), metin)["durum"] == "AYNI"


def test_cok_tarihli_satirda_en_gec_tarih_esas():
    # hangi maddenin hangi tarihte yururluge girdigi yazmiyor: araliktaki tarihte belirsiz
    metin = belge(satirlar=SATIRLAR + "7600 | 4, 5 | 1/1/2021 ve 1/1/2022\n")
    assert sor("4", date(2022, 2, 1), metin)["durum"] == "AYNI"
    assert sor("4", date(2021, 6, 1), metin)["durum"] == "BELIRSIZ" and sor("4", date(2020, 6, 1), metin)["durum"] == "DEGISMIS"


def test_parantezli_tarih_sartli_ifadeden_ustundur():
    metin = belge(satirlar=SATIRLAR + "KHK/700 | 5 | 24/6/2018 tarihinde yapılan seçimler sonucunda göreve başladığı tarihte (9/7/2018)\n")
    assert sor("5", date(2018, 7, 1), metin)["durum"] == "DEGISMIS" and sor("5", date(2018, 7, 9), metin)["durum"] == "AYNI"


def test_sira_numarali_genis_tablo_sutunlari_basliktan_bulunur():
    baslik = ("Kanun/KHK No. | Kanun/KHK Resmî Gazete Tarihi | Kanun/KHK Yürürlüğe Giriş Tarihi | "
              "Anayasa Mahkemesi Kararı Tarih/ No. | 9901 Sayılı Kanunun Değiştirilen Maddeleri\n")
    b = mz.belge_oku(belge(baslik=baslik, satirlar="1. | 7161 | 18/1/2019 | 1/1/2019 | - | 2, 86,87, Ek Madde 1\n"))
    assert [(s.kaynak, s.maddeler, s.tarih) for s in b.satirlar] == [("7161", ("ana:2", "ana:86", "ana:87", "ek:1"), date(2019, 1, 1))]


@pytest.mark.parametrize("tablo,beklenen", [
    ("183/A, 186", ("ana:183/A", "ana:186")), ("GEÇİCİ MADDE 3", ("gecici:3",)), ("Mükerrer 257", ("mukerrer:257",)),
    ("341, 362 ve 373", ("ana:341", "ana:362", "ana:373"))])
def test_madde_listesi_yazimlari(tablo, beklenen):
    b = mz.belge_oku(belge(satirlar=f"7700 | {tablo} | 1/1/2021\n"))
    assert b.satirlar[0].maddeler == beklenen and not b.satirlar[0].cozulemeyen


# --------------------------------------------------------------------------- canli belgelerde gorulen yazimlar
@pytest.mark.parametrize("hucre,beklenen", [
    ("Geçici Madde 7 15 inci fıkra altıncı cümle", ("gecici:7",)),
    ("54 üncü maddenin (1) numaralı fıkrasının (a) bendinin (3) numaralı alt bendi", ("ana:54",)),
    ("101 inci maddenin son fıkrasında yer alan “Cumhurbaşkanı seçilenin, varsa partisi ile” ibaresinin ilgası bakımından, "
     "114 üncü maddenin birinci, dördüncü ve yedinci fıkralarının ilgası bakımından", ("ana:101", "ana:114")),
    ("46 10, Ek Madde 28", ("ana:46", "ana:10", "ek:28")), ("172, 175,176.183,285", ("ana:172", "ana:175", "ana:176", "ana:183", "ana:285")),
    ("395/A401, 339/Ç", ("ana:395/A", "ana:401", "ana:339/Ç")), ("Sekizinci bölüm Geçici madde 1, 339", ("gecici:1", "ana:339")),
    ("15 ila 17", ("ana:15", "ana:16", "ana:17"))])
def test_canli_madde_yazimlari(hucre, beklenen):
    s = mz.belge_oku(belge(satirlar=f"7700 | {hucre} | 1/1/2021\n")).satirlar[0]
    assert set(beklenen) <= set(s.maddeler) and not s.cozulemeyen


@pytest.mark.parametrize("hucre", ["Yedinci Ayırım, 5", "(I) sayılı Cetvel, 5", "Ekli (I) Sayılı Liste, 5", "BAŞLANGIÇ hükmü, 5",
                                   "Altıncı Kısım İkinci Bölüm Başlığı, 5"])
def test_madde_disi_degisiklik_not_olur_supheye_dusurmez(hucre):
    s = sor("4", date(2015, 1, 1), belge(satirlar=SATIRLAR + f"7700 | {hucre} | 1/1/2021\n"))
    assert s["durum"] == "AYNI" and any("7700" in n for n in s["notlar"])


def test_kapsami_belirsiz_ibare_degisikligi_butun_maddelerde_supheli():
    assert sor("4", date(2015, 1, 1), belge(satirlar=SATIRLAR + "7700 | ibare değişiklikleri | 1/1/2021\n"))["durum"] == "BELIRSIZ"


def test_numarasiz_ek_madde_yalniz_ek_maddeleri_supheli_yapar():
    metin = belge(satirlar=SATIRLAR + "7700 | 5, Ek Madde | 1/1/2021\n", govde=GOVDE.replace("GEÇİCİ MADDE 1", "EK MADDE 3 - Ek hüküm burada yazar.\nGEÇİCİ MADDE 1"))
    assert sor("4", date(2015, 1, 1), metin)["durum"] == "AYNI" and sor("ek 3", date(2015, 1, 1), metin)["durum"] == "BELIRSIZ"


def test_basligi_taninmayan_tablo_yok_sayilmaz():
    metin = belge(satirlar=SATIRLAR + "Kanun No. | Farklı Tarihte Yürürlüğe Giren Maddeler | Yürürlüğe Giriş Tarihi\n7000 | 3, 7 | 1/1/2018\n")
    assert sor("4", date(2015, 1, 1), metin)["durum"] == "BELIRSIZ" and sor("4", date(2019, 1, 1), metin)["durum"] == "AYNI"


def test_alt_baslikli_kararname_tablosu():
    baslik = ("Değiştiren Cumhurbaşkanlığı Kararnamesinin/Anayasa Mahkemesi Kararının | 1 sayılı Cumhurbaşkanlığı Kararnamesinin Değişen "
              "Maddeleri | Değişikliğin Yürürlüğe Giriş Tarihi\nSayısı | Resmî Gazete Tarihi\n")
    b = mz.belge_oku(belge(baslik=baslik, satirlar="4 | 15/7/2018 | 37, 4 | 16/7/2018\n"))
    assert [(s.kaynak, s.maddeler, s.tarih) for s in b.satirlar] == [("4", ("ana:37", "ana:4"), date(2018, 7, 16))]


def test_oran_ve_miktar_cetveli_ile_kaldirilan_hukumler_tablosu():
    ek = ("Değişiklik Yapan Mevzuatın | Yayımlandığı Resmî Gazetenin | Değişiklik Gören Madde\nTarihi | Numarası | Tarihi | Numarası\n"
          "20/5/2024 | 8484 | 21/5/2024 | 32552 | 5\nTebliğ | 412 | 21/12/2020 | 24267 | Ek Md.1\n"
          "Yürürlükten Kaldırılan Kanun veya Kanun Hükümleri | Yürürlükten Kaldıran Mevzuatın\nTarihi | Numarası | Maddesi\n"
          "9901 sayılı Kanunun 4 üncü maddesinin (c) bendi | 1/8/2016 | 6760 | 5\n5434 sayılı Kanunun 1 inci maddesi | 1/8/2022 | 7400 | 5\n")
    metin = belge(satirlar=SATIRLAR + ek)
    assert sor("5", date(2023, 1, 1), metin)["durum"] == "DEGISMIS" and sor("5", date(2024, 6, 1), metin)["durum"] == "AYNI"
    assert sor("4", date(2015, 1, 1), metin)["durum"] == "DEGISMIS" and sor("1", date(2015, 1, 1), metin)["durum"] == "AYNI"


def test_anayasa_mahkemesi_iptali_dipnotta_kesme_isaretiyle():
    dip = "[1] Anayasa Mahkemesi’nin 2/7/2019 tarihli ve E.: 2005/114, K.: 2009/105 sayılı Kararı ile; bu fıkrada yer alan “…ya da…” ibaresi iptal edilmiştir."
    s = sor("2", date(2018, 1, 1), belge(satirlar="", dipnot=dip, govde=GOVDE.replace("[2] ", "")))
    assert s["durum"] == "BELIRSIZ" and "Anayasa Mahkemesi" in s["aciklama"]
    satir = "Anayasa Mahkemesinin 2/7/2019 tarihli ve E: 2005/114, K: 2009/105 sayılı Kararı | 2 | 7/10/2019\n"
    s = sor("2", date(2018, 1, 1), belge(satirlar=satir, dipnot=dip, govde=GOVDE.replace("[2] ", "")))
    assert s["durum"] == "DEGISMIS" and s["eski_ibareler"][0]["eski"] == "…ya da…"


def test_kanun_kabulden_sonra_yururluge_girerse_tablodaki_tarih_esas():
    # iz kanunun kabul tarihini tasir; kanun baska maddeler icin gec yururluge girmisse satiri olmayan madde supheli kalir
    metin = belge(satirlar="7300 | 5 | 1/1/2022\n", dipnot="")
    assert sor("3", date(2021, 1, 1), metin)["durum"] == "BELIRSIZ"


def test_karardan_once_yazilmis_yururluk_tarihi_okunamadi_sayilir():
    # canli 2547: 22/2/2024 tarihli karara 19/1/2024 yururluk yazilmis
    satir = "Anayasa Mahkemesinin 22/2/2024 tarihli ve E: 2023/78, K: 2024/55 sayılı Kararı | 4 | 19/1/2024\n"
    assert sor("4", date(2023, 1, 1), belge(satirlar=SATIRLAR + satir))["durum"] == "BELIRSIZ"


def test_tarihi_eksik_satir_kendi_maddelerini_supheli_yapar():
    # canli 6183: "7417 | 10, 85" (tarih hucresi bos); onceki satirin devami sanilmaz
    metin = belge(satirlar=SATIRLAR + "7417 | 5, 4\n")
    assert sor("5", date(2015, 1, 1), metin)["durum"] == sor("4", date(2023, 1, 1), metin)["durum"] == "BELIRSIZ"
    assert sor("1", date(2015, 1, 1), metin)["durum"] == "AYNI"


def test_kararname_tablosunda_iki_hucre_birlesikse_kaynak_ustten_gelir():
    baslik = ("Değiştiren Cumhurbaşkanlığı Kararnamesinin/Anayasa Mahkemesi Kararının | 1 sayılı Cumhurbaşkanlığı Kararnamesinin Değişen "
              "Maddeleri | Değişikliğin Yürürlüğe Giriş Tarihi\nSayısı | Resmî Gazete Tarihi\n")
    b = mz.belge_oku(belge(baslik=baslik, satirlar="59 | 14/4/2020 | 52 | 14//4/2020\n5, 4 | 27/11/2024\n"))
    assert [(s.kaynak, s.maddeler, s.tarih) for s in b.satirlar] == [("59", ("ana:52",), date(2020, 4, 14)),
                                                                    ("59", ("ana:5", "ana:4"), date(2024, 11, 27))]


@pytest.mark.parametrize("hucre,beklenen", [("Geçici Madde 7 4 üncü fıkra, 15 inci fıkra ikinci ve üçüncü cümle", {"gecici:7"}),
                                            ("281, Mükerrer Madde 298’in (A) fıkrasının (2), (5) ve (9) numaralı bentleri", {"ana:281", "mukerrer:298"}),
                                            ("5, Onikinci Bap II., III., IV. Ve V. Bölüm Başlıkları, 309/a", {"ana:5", "ana:309/A"})])
def test_fikra_ve_bent_devamlari_madde_sanilmaz(hucre, beklenen):
    s = mz.belge_oku(belge(satirlar=f"7700 | {hucre} | 1/1/2021\n")).satirlar[0]
    assert set(s.maddeler) == beklenen and not s.cozulemeyen


def test_kapanan_parantezi_kalan_tarih_ve_izleyen_aybasi():
    metin = belge(satirlar=SATIRLAR + "KHK/700 | 5 | 24/6/2018 tarihinde yapılan seçimler sonucunda göreve başladığı tarihte 9/7/2018)\n"
                                      "7061 | 4 | 5/12/2017 tarihini izleyen aybaşında\n")
    assert sor("5", date(2018, 7, 1), metin)["durum"] == "DEGISMIS"
    assert sor("4", date(2017, 12, 20), metin)["durum"] == "BELIRSIZ" and sor("4", date(2018, 3, 1), metin)["durum"] == "AYNI"


def test_tebligle_artirilan_miktar_dipnotu_ayni_dedirtmez():
    # canli 7338: miktarlar her yil tebligle artar, yururluk tablosunda satiri yoktur
    dip = ("[1] Bu bentlerdeki miktarlar, 31/12/2025 tarihli ve 33124 (5. Mükerrer) sayılı Resmî Gazete'de yayımlanan 57 Seri No.'lu Genel Tebliğ "
           "ile 1/1/2026 tarihinden geçerli olmak üzere tespit edilmiştir.")
    metin = belge(satirlar="", dipnot=dip, govde=GOVDE.replace("[2] ", ""))
    assert sor("2", date(2024, 1, 1), metin)["durum"] == "BELIRSIZ" and sor("2", date(2026, 2, 1), metin)["durum"] == "AYNI"


def test_kademeli_yururlukte_en_gec_tarihten_sonra_ayni():
    kademeli = GOVDE.replace("MADDE 6 - Bu Kanun 1/7/2012 tarihinde yürürlüğe girer.",
                             "MADDE 6 - (1) Bu Kanunun;\na) 4 üncü maddesi yayımı tarihinden altı ay sonra,\nb) Diğer maddeleri yayımı tarihinde,\nyürürlüğe girer.")
    metin = belge(govde=kademeli)
    assert sor("4", date(2011, 5, 1), metin)["durum"] == "BELIRSIZ" and sor("4", date(2011, 9, 1), metin)["durum"] == "AYNI"


def test_tarihsiz_satirli_taninmayan_tablo_sonsuza_dek_supheli_yapmaz():
    metin = belge(satirlar=SATIRLAR + "Kanun No. | Farklı Tarihte Yürürlüğe Giren Maddeler | Yürürlüğe Giriş Tarihi\n"
                                      "375 | d) 4, 5 inci maddeleri | Yayımını izleyen aybaşında\n7000 | 3, 7 | 1/1/2015\n")
    assert sor("4", date(2016, 1, 1), metin)["durum"] == "BELIRSIZ" and sor("4", date(2018, 1, 1), metin)["durum"] == "AYNI"


# canli bulgu 2026-12-23: 6502, 5070, 3402 ve 1163'te yururluk "yayimi tarihi" saniliyordu
@pytest.mark.parametrize("cumle,yururluk", [
    ("Bu Kanun yayımı tarihinden itibaren altı ay sonra yürürlüğe girer.", date(2014, 5, 28)),
    ("Bu Kanun yayımı tarihinden altı ay sonra yürürlüğe girer.", date(2014, 5, 28)),
    ("Bu kanun yayımlandığı tarihten 3 ay sonra yürürlüğe girer.", date(2014, 2, 28)),
    ("Bu Kanun yayımı tarihinden bir yıl sonra yürürlüğe girer.", date(2014, 11, 28)),
    ("Bu Kanun yayımı tarihinden itibaren otuz gün sonra yürürlüğe girer.", None),  # okunamayan sure: tarih uydurulmaz
    ("Bu Kanun yayımı tarihinde yürürlüğe girer.", date(2013, 11, 28)),
    ("Bu Kanun yayımını izleyen aybaşında yürürlüğe girer.", None),
])
def test_yayimdan_sureyle_yururluk(cumle, yururluk):
    b = mz.belge_oku(f"DENEME KANUNU\nYayımlandığı R.Gazete : Tarih : 28/11/2013 Sayı : 28835\nMADDE 1 - Bir.\nMADDE 87- (1) {cumle}")
    assert b.yururluk == yururluk


def test_sureyle_yururlukte_sinir_gunu_belirsizdir():
    metin = ("DENEME KANUNU\nYayımlandığı R.Gazete : Tarih : 28/11/2013 Sayı : 28835\nMADDE 1 - (1) Bir hüküm.\n"
             "MADDE 2- (1) Bu Kanun yayımı tarihinden itibaren altı ay sonra yürürlüğe girer.\n" + "9901 SAYILI KANUNA EK VE DEĞİŞİKLİK GETİREN MEVZUATIN YÜRÜRLÜĞE GİRİŞ TARİHLERİNİ GÖSTERİR TABLO\n"
             + BASLIK + "7000 | 2 | 1/1/2020")
    m = next(x for x in mm.maddelere_bol(metin).maddeler if x.etiket.sayi == 1)
    hal = lambda *t: mz.tarihte(m, mz.belge_oku(metin), date(*t))["durum"]  # noqa: E731
    assert [hal(2014, 5, 20), hal(2014, 5, 28), hal(2014, 6, 2)] == ["YURURLUKTE_DEGIL", "BELIRSIZ", "AYNI"]


@pytest.mark.parametrize("baslik", ["Yayımlandğı Resmî Gazete", "Yayımlandığı Resmî Gazete", "Yayımlandığı R.Gazete"])
def test_yayim_tarihi_resmi_sayfadaki_yazim_hatasina_ragmen_okunur(baslik):
    # 634 sayili Kanunun resmi sayfasi "Yayımlandğı" yaziyor (2026-12-23); tarih okunmayinca her soru BELIRSIZ kaliyordu.
    b = mz.belge_oku(f"DENEME KANUNU\n{baslik} : Tarih : 2/7/1965 Sayı : 12038\nMADDE 1 - (1) Bir hüküm.")
    assert b.rg_tarihi == date(1965, 7, 2)
