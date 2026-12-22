"""Mevzuat madde adresleme (TASARIM 15.1). Saf islevler; ag yok. Fiksturler mevzuat.gov.tr Word 'filtered' HTML
duzenini taklit eden sentetik metinlerdir (gercek kanun metni degildir)."""
import pytest

from hukuk_mcp.mevzuat_madde import (BolmeSonucu, Isaret, Madde, MaddeEtiketi, degisiklik_zinciri, etiket_coz,
                                     fikra_bent, html_metne, isaretleri_cikar, madde_bul, maddelere_bol,
                                     yururluk_tahmini)

# ------------------------------------------------------------------ fiksturler

YENI_USUL = """ÖRNEK SÖZLEŞMELER KANUNU[3]
Kanun Numarası : 9901
Kabul Tarihi : 11/1/2011
BİRİNCİ KISIM
Genel Hükümler
BİRİNCİ BÖLÜM
Amaç, Kapsam ve Tanımlar
Amaç
MADDE 1 – (1) Bu Kanunun amacı, sözleşme ilişkilerini düzenlemektir.
Kapsam
MADDE 2 - (1) Bu Kanun, tüm sözleşmeleri kapsar. Madde 5'te sayılanlar saklıdır.
(2) (Değişik: 4/12/2019-7186/5 md.) Tüketici sözleşmeleri ayrıca özel kanuna tabidir.
(3) Aşağıdaki sözleşmeler bu Kanunun kapsamı dışındadır:
a) Kamu ihale sözleşmeleri,
b) (Ek: 28/2/2008-5741/1 md.) Uluslararası anlaşmalar,
c) Mülga bent yerine geçen hükümler.
Tanımlar
MADDE 3 — (1) Bu Kanunda geçen;
a) Kanun: Örnek Sözleşmeler Kanununu,
b) Taraf: Sözleşmenin taraflarını,
ifade eder.
İKİNCİ BÖLÜM
Sözleşmenin Kurulması
Öneri ve kabul
MADDE 4 (1) Sözleşme, tarafların iradelerini karşılıklı ve birbirine uygun olarak açıklamalarıyla kurulur.[1]
Sözleşmenin kurulması
MADDE 5 – (1) Sözleşme kurulur.
MADDE 5/A – (Ek: 1/7/2020-7247/5 md.)
(1) Elektronik ortamda kurulan sözleşmeler de geçerlidir.
MADDE 6 – (Mülga: 13/2/2011-6111/34 md.)
Şekil
MADDE 7 – (1) Sözleşmeler şekle bağlı değildir.
(2) (Mülga: 13/2/2011-6111/34 md.)
(3) (İptal: Anayasa Mahkemesinin 14/1/2016 tarihli ve E.: 2015/1, K.: 2016/2 sayılı Kararı ile.)
MADDE 8 –
EK MADDE 3 – (Ek: RG-30/6/2017-30110 - KHK-694/1 md.) (1) Ek madde hükmü.
Geçiş hükmü
GEÇİCİ MADDE 1 – (1) Geçici hüküm.
Geçici Madde 2 - (1) İkinci geçici hüküm.
MÜKERRER MADDE 257 – (1) Mükerrer hüküm.
[1] 1/7/2020 tarihli ve 7247 sayılı Kanunun 5 inci maddesiyle bu fıkra değiştirilmiştir.
[2] Bu dipnot hiçbir yerde anılmamıştır.
[3] Kanun başlığına ilişkin dipnot."""

ESKI_USUL = """ESKİ USUL KANUNU
Kanun Numarası : 1086
Birinci Bap
Umumi Hükümler
A. Vazife
I. Umumi olarak
Madde 1 - Mahkemelerin vazifesi kanunla tayin olunur.
Vazife kamu nizamındandır.
Hakim vazifesizliğe kendiliğinden karar verir.
Madde 2 – Asliye mahkemeleri şunlara bakar:
a) Şahsa ait davalar;
b) Ayni davalar.
Bu madde hükmü saklıdır.
II. Sulh mahkemeleri
Madde 3 - (Değişik: 5/4/1983 - 2812/1 md.) Sulh mahkemeleri şunlara bakar.
İkinci paragraf.
Madde 4 – Birinci paragraf.
(Değişik ikinci fıkra: 2/7/2012-6352/99 md.) İkinci paragraf değişti.
Üçüncü paragraf.
Madde 68/a - (Ek: 6/2/1985-3150/1 md.) Ek madde metni.
Madde 69 – Dönem
devam eden satır küçük harfle başlıyor.
Ek Madde 1 - (Ek: 3/4/2002 – 4757/8 md.) Ek hüküm.
Geçici Madde 1 - Geçici hüküm.
Mükerrer Madde 257 - Mükerrer hüküm."""

BOLGELI = """ÖRNEK TEŞKİLAT KANUNU
Amaç
MADDE 1 – (1) Amaç hükmü.
GEÇİCİ MADDE 1 – (1) Ana gövdedeki geçici madde.
GEÇİCİ MADDE 2 – (1) İkinci geçici madde.
Yürütme
MADDE 2 – (1) Bu Kanun hükümlerini Cumhurbaşkanı yürütür.
(1) SAYILI CETVEL
KURUM ADI | KADRO SAYISI
Genel Müdürlük | 10
EK-1
Madde 1 – Ek içindeki madde.
İŞLENEMEYEN HÜKÜMLER
7186 SAYILI KANUNUN İŞLENEMEYEN HÜKÜMLERİ
Geçici Madde 1 – Değiştiren birinci kanunun geçici maddesi.
7247 SAYILI KANUNUN İŞLENEMEYEN HÜKÜMLERİ
GEÇİCİ MADDE 1 – Değiştiren ikinci kanunun geçici maddesi.
GEÇİCİ MADDE 3 – Yalnız değiştiren kanunda olan madde.
KANUNA EK VE DEĞİŞİKLİK GETİREN MEVZUATIN YÜRÜRLÜĞE GİRİŞ TARİHİNİ GÖSTERİR LİSTE
Değiştiren Kanun | Maddeleri | Yürürlüğe Giriş Tarihi
7186 | Geçici Madde 1 | 19/12/2019"""

# Bolge basligi olmadan ana metinde yeniden baslayan numaralama (degistiren kanun hukumleri ayrilamamis).
TEKRARLI = """ÖRNEK KANUN
MADDE 1 – (1) Birinci madde.
GEÇİCİ MADDE 1 – (1) Asıl geçici madde.
GEÇİCİ MADDE 2 – (1) Asıl ikinci geçici madde.
MADDE 2 – (1) Yürürlük maddesi.
Geçici Madde 1 – Değiştiren kanundan gelen geçici madde.
Geçici Madde 3 – Yalnız değiştiren kanunda bulunan madde.
EK GEÇİCİ MADDE 1 – Tanınmayan başlık metni."""

WORD_HTML = """<html><head>
<meta http-equiv=Content-Type content="text/html; charset=Windows-1254">
<title>Örnek Başlık</title>
<style>p.MsoNormal {margin:0cm; font-family:"Times New Roman"}</style>
<!--[if gte mso 9]><xml><o:shapedefaults v:ext="edit" spidmax="1026"/></xml><![endif]-->
</head>
<body lang=TR style='tab-interval:35.4pt'>
<div class=WordSection1>
<p class=MsoNormal align=center><b><span style='font-size:12.0pt'>ÖRNEK KANUN</span></b></p>
<p class=MsoNormal><b><span>Amaç</span></b></p>
<p class=MsoNormal><b>MADDE 1 &#8211;</b><span> (1) Bu Kanunun amacı&nbsp;&nbsp; düzenlemektir.<a
href="#_ftn1" name="_ftnref1" title=""><span class=MsoFootnoteReference><span>[1]</span></span></a></span></p>
<p class=MsoNormal>&nbsp;</p>
<p class=MsoNormal><b>Yürürlük</b></p>
<p class=MsoNormal><b>MADDE 2 – </b>(1) Bu Kanun yayımı tarihinde yürürlüğe girer.</p>
<table class=MsoNormalTable border=1>
<tr><td><p class=MsoNormal>Kurum</p></td><td><p class=MsoNormal>Sayı</p></td></tr>
<tr><td><p class=MsoNormal>Genel &amp; Müdürlük</p></td><td><p class=MsoNormal>10</p></td></tr>
</table>
</div>
<div style='mso-element:footnote-list'><br clear=all><hr align=left size=1 width="33%">
<div style='mso-element:footnote' id=ftn1>
<p class=MsoFootnoteText><a href="#_ftnref1" name="_ftn1" title=""><span
class=MsoFootnoteReference><span>[1]</span></span></a> 1/7/2020 tarihli ve 7247 sayılı Kanunun
5 inci maddesiyle değiştirilmiştir.</p>
<p class=MsoFootnoteText>İkinci dipnot paragrafı.</p>
</div>
</div>
</body></html>"""

WORD_BEKLENEN = [
    "ÖRNEK KANUN",
    "Amaç",
    "MADDE 1 – (1) Bu Kanunun amacı düzenlemektir.[1]",
    "Yürürlük",
    "MADDE 2 – (1) Bu Kanun yayımı tarihinde yürürlüğe girer.",
    "Kurum | Sayı",
    "Genel & Müdürlük | 10",
    "[1] 1/7/2020 tarihli ve 7247 sayılı Kanunun 5 inci maddesiyle değiştirilmiştir. İkinci dipnot paragrafı.",
]


@pytest.fixture(scope="module")
def yeni():
    return maddelere_bol(YENI_USUL)


@pytest.fixture(scope="module")
def eski():
    return maddelere_bol(ESKI_USUL)


@pytest.fixture(scope="module")
def bolgeli():
    return maddelere_bol(BOLGELI)


@pytest.fixture(scope="module")
def tekrarli():
    return maddelere_bol(TEKRARLI)


def bul(sonuc, sorgu, **kw):
    etiket = etiket_coz(sorgu)
    assert etiket is not None, sorgu
    return madde_bul(sonuc, etiket, **kw)


def madde(sonuc, sorgu, **kw):
    durum, m, aciklama = bul(sonuc, sorgu, **kw)
    assert durum == "bulundu", (sorgu, durum, aciklama)
    return m


# ------------------------------------------------------------------ html_metne

def test_html_cp1254_cozulur_ve_kodlama_bildirilir():
    ham = WORD_HTML.encode("cp1254")
    metin, kodlama = html_metne(ham)
    assert kodlama == "cp1254"
    assert metin.split("\n") == WORD_BEKLENEN


def test_html_utf8_once_denenir():
    metin, kodlama = html_metne(WORD_HTML.encode("utf-8"))
    assert kodlama == "utf-8"
    assert metin.split("\n") == WORD_BEKLENEN


def test_html_utf8_bom_atilir():
    metin, kodlama = html_metne(b"\xef\xbb\xbf<p>Madde metni</p>")
    assert (metin, kodlama) == ("Madde metni", "utf-8")


def test_html_iki_kodlamayla_da_cozulemeyen_bayt_reddedilir():
    with pytest.raises(ValueError):
        html_metne(b"<p>\x81\x8d</p>")


def test_html_sup_dipnot_capasi_ve_br_satiri():
    ham = ('<p>Metin<a href="#_ftn12"><sup>12</sup></a> devam<br>ikinci satir</p>'
           '<div id=ftn12><p><a href="#_ftnref12"><sup>12</sup></a> Dipnot govdesi</p></div>').encode("utf-8")
    metin, _ = html_metne(ham)
    assert metin.split("\n") == ["Metin[12] devam", "ikinci satir", "[12] Dipnot govdesi"]


def test_html_den_bolmeye_uctan_uca():
    metin, _ = html_metne(WORD_HTML.encode("cp1254"))
    sonuc = maddelere_bol(metin)
    m1 = madde(sonuc, "1")
    assert m1.baslik == "Amaç"
    assert m1.dipnotlar == [WORD_BEKLENEN[-1]]
    m2 = madde(sonuc, "2")
    assert m2.baslik == "Yürürlük"
    assert "Kurum | Sayı" in m2.metin  # tablo maddenin icinde kalir
    assert "[1]" not in m2.metin


# ------------------------------------------------------------------ etiket

@pytest.mark.parametrize("sorgu,anahtar", [
    ("5", "ana:5"), ("m. 5", "ana:5"), ("m.5", "ana:5"), ("md. 5", "ana:5"), ("Madde 5", "ana:5"),
    ("MADDE 5", "ana:5"), (" madde  5 ", "ana:5"), ("5/A", "ana:5/A"), ("5/a", "ana:5/A"), ("Madde 5 / a", "ana:5/A"),
    ("Ek Madde 3", "ek:3"), ("ek 3", "ek:3"), ("EK MADDE 3", "ek:3"), ("ek m. 3", "ek:3"),
    ("Geçici Madde 1", "gecici:1"), ("gecici 1", "gecici:1"), ("geçici m. 1", "gecici:1"),
    ("GEÇİCİ MADDE 1", "gecici:1"), ("GECICI MADDE 1", "gecici:1"), ("GEÇICI 1", "gecici:1"),
    ("Mükerrer 257", "mukerrer:257"), ("257 mükerrer", "mukerrer:257"), ("MÜKERRER MADDE 257", "mukerrer:257"),
    ("mukerrer 257", "mukerrer:257"), ("Madde 257 mükerrer", "mukerrer:257"),
])
def test_etiket_coz_kabul(sorgu, anahtar):
    e = etiket_coz(sorgu)
    assert e is not None and e.anahtar() == anahtar


@pytest.mark.parametrize("sorgu", ["abc", "", "   ", "madde", "ek", "geçici", "0", "madde 0", "5/1", "5/1-a",
                                   "EK-1", "ek geçici madde 1", "ek 3 mükerrer", "12345", "madde 5 fıkra 2", "5//A"])
def test_etiket_coz_reddeder(sorgu):
    assert etiket_coz(sorgu) is None


def test_etiket_coz_eki_ve_geciciyi_ana_saymaz():
    assert etiket_coz("ek 3").tur == "ek"
    assert etiket_coz("geçici 3").tur == "gecici"
    assert etiket_coz("ek 3") != etiket_coz("3")


def test_madde_etiketi_anahtar_ve_dogrulama():
    assert MaddeEtiketi("ana", 5).anahtar() == "ana:5"
    assert MaddeEtiketi("ana", 5, "A").anahtar() == "ana:5/A"
    assert MaddeEtiketi("ek", 3).anahtar() == "ek:3"
    assert MaddeEtiketi("gecici", 1).anahtar() == "gecici:1"
    assert MaddeEtiketi("mukerrer", 257).anahtar() == "mukerrer:257"
    for kotu in (("baska", 1, ""), ("ana", 0, ""), ("ana", 5, "a"), ("ana", 5, "AB")):
        with pytest.raises(ValueError):
            MaddeEtiketi(*kotu)


# ------------------------------------------------------------------ baslik bicimleri

@pytest.mark.parametrize("satir,anahtar", [
    ("MADDE 1 – (1) Metin.", "ana:1"),           # en tire
    ("MADDE 1 — (1) Metin.", "ana:1"),           # uzun tire
    ("MADDE 1 - (1) Metin.", "ana:1"),           # kisa tire
    ("MADDE 1- (1) Metin.", "ana:1"),
    ("MADDE 1 (1) Metin.", "ana:1"),             # tire yok
    ("MADDE 1 Bu Kanunun amacı.", "ana:1"),      # tire yok, buyuk harfle devam
    ("Madde 1 – Metin.", "ana:1"),
    ("MADDE 1 –", "ana:1"),
    ("MADDE 5/A – (1) Metin.", "ana:5/A"),
    ("Madde 68/a - Metin.", "ana:68/A"),
    ("EK MADDE 3 – (1) Metin.", "ek:3"),
    ("Ek Madde 3 - Metin.", "ek:3"),
    ("GEÇİCİ MADDE 1 – (1) Metin.", "gecici:1"),
    ("Geçici Madde 1 - Metin.", "gecici:1"),
    ("MÜKERRER MADDE 257 – (1) Metin.", "mukerrer:257"),
    ("Mükerrer Madde 257 - Metin.", "mukerrer:257"),
    ("Madde 257 mükerrer – Metin.", "mukerrer:257"),
])
def test_baslik_bicimleri(satir, anahtar):
    sonuc = maddelere_bol("ÖNCEKİ METİN SATIRI.\n" + satir)
    assert [m.etiket.anahtar() for m in sonuc.maddeler] == [anahtar]
    assert sonuc.maddeler[0].metin == satir
    assert sonuc.maddeler[0].bolge == "ana"


@pytest.mark.parametrize("satir", [
    "Madde 5'te belirtilen haller saklıdır.",
    "Madde 5 hükmü saklıdır.",
    "Madde 5, 6 ve 7 uyarınca işlem yapılır.",
    "Madde 5/1 uyarınca işlem yapılır.",
    "Madde 5 | 19/12/2019",
])
def test_cumle_icindeki_madde_anisi_baslik_sayilmaz(satir):
    sonuc = maddelere_bol("MADDE 1 – (1) Birinci.\n" + satir)
    assert [m.etiket.anahtar() for m in sonuc.maddeler] == ["ana:1"]
    assert satir in sonuc.maddeler[0].metin


def test_yeni_usul_tum_maddeler_sirasiyla(yeni):
    assert [m.etiket.anahtar() for m in yeni.maddeler] == [
        "ana:1", "ana:2", "ana:3", "ana:4", "ana:5", "ana:5/A", "ana:6", "ana:7", "ana:8", "ek:3", "gecici:1",
        "gecici:2", "mukerrer:257"]
    assert all(m.bolge == "ana" and m.tekrar_sirasi == 1 for m in yeni.maddeler)


def test_eski_usul_tum_maddeler(eski):
    assert [m.etiket.anahtar() for m in eski.maddeler] == [
        "ana:1", "ana:2", "ana:3", "ana:4", "ana:68/A", "ana:69", "ek:1", "gecici:1", "mukerrer:257"]


# ------------------------------------------------------------------ baslik (madde adi) ve yapi basliklari

def test_madde_basligi_sonraki_maddeye_baglanir(yeni):
    m1, m2 = madde(yeni, "1"), madde(yeni, "2")
    assert m1.baslik == "Amaç"
    assert m2.baslik == "Kapsam"
    assert "Kapsam" not in m1.metin
    assert m1.metin == "MADDE 1 – (1) Bu Kanunun amacı, sözleşme ilişkilerini düzenlemektir."
    assert madde(yeni, "5").baslik == "Sözleşmenin kurulması"
    assert madde(yeni, "5/A").baslik is None
    assert madde(yeni, "7").baslik == "Şekil"
    assert madde(yeni, "gecici 1").baslik == "Geçiş hükmü"
    assert "Geçiş hükmü" not in madde(yeni, "ek 3").metin
    assert "Şekil" not in madde(yeni, "6").metin


def test_eski_usul_cok_satirli_baslik(eski):
    assert madde(eski, "1").baslik == "A. Vazife / I. Umumi olarak"
    assert madde(eski, "3").baslik == "II. Sulh mahkemeleri"
    assert "II. Sulh" not in madde(eski, "2").metin
    assert madde(eski, "2").metin.endswith("Bu madde hükmü saklıdır.")


def test_yapi_basliklari_madde_degildir(yeni, eski):
    tum = "\n".join(m.metin + "\n" + (m.baslik or "") for m in yeni.maddeler + eski.maddeler)
    for yapi in ("BİRİNCİ KISIM", "Genel Hükümler", "BİRİNCİ BÖLÜM", "Amaç, Kapsam ve Tanımlar", "İKİNCİ BÖLÜM",
                 "Sözleşmenin Kurulması", "Birinci Bap", "Umumi Hükümler", "Kanun Numarası"):
        assert yapi not in tum, yapi
    assert madde(yeni, "3").metin.endswith("ifade eder.")
    assert madde(yeni, "4").baslik == "Öneri ve kabul"


# ------------------------------------------------------------------ anahtar ayrimi ve bulma

def test_5_ile_5A_farkli_anahtar(yeni):
    assert etiket_coz("5") != etiket_coz("5/A")
    assert madde(yeni, "5").metin == "MADDE 5 – (1) Sözleşme kurulur."
    assert "Elektronik ortamda" in madde(yeni, "5/A").metin
    assert "Elektronik ortamda" not in madde(yeni, "5").metin


def test_ek_madde_3_ile_madde_3_farkli(yeni):
    assert "Bu Kanunda geçen" in madde(yeni, "3").metin
    assert "Ek madde hükmü" in madde(yeni, "ek 3").metin
    assert "Ek madde hükmü" not in madde(yeni, "3").metin


def test_olmayan_madde_yok_doner(yeni):
    durum, m, aciklama = bul(yeni, "99")
    assert (durum, m) == ("yok", None) and aciklama
    assert bul(yeni, "ek 1")[0] == "yok"  # ek:1 yok; ana:1 ile karistirilmaz
    assert bul(yeni, "mükerrer 258")[0] == "yok"


def test_gecersiz_bolge_reddedilir(yeni):
    with pytest.raises(ValueError):
        madde_bul(yeni, MaddeEtiketi("ana", 1), bolge="baska")


def test_tekrarlanan_gecici_madde_islenemeyen_bolgede_belirsiz(bolgeli):
    durum, m, aciklama = bul(bolgeli, "geçici 1", bolge="islenemeyen")
    assert durum == "belirsiz" and m is None
    assert "tekrar_sirasi" in aciklama
    m2 = madde(bolgeli, "geçici 1", bolge="islenemeyen", tekrar_sirasi=2)
    assert "ikinci kanunun" in m2.metin and m2.tekrar_sirasi == 2
    assert madde(bolgeli, "geçici 1", bolge="islenemeyen", tekrar_sirasi=1).tekrar_sirasi == 1
    assert bul(bolgeli, "geçici 1", bolge="islenemeyen", tekrar_sirasi=3)[0] == "yok"


def test_ana_govdede_tekrar_eden_gecici_madde(tekrarli):
    durum, m, aciklama = bul(tekrarli, "geçici madde 1")
    assert durum == "belirsiz" and m is None and "tekrar_sirasi" in aciklama
    assert "Asıl geçici madde" in madde(tekrarli, "geçici madde 1", tekrar_sirasi=1).metin
    assert "Değiştiren kanundan" in madde(tekrarli, "geçici madde 1", tekrar_sirasi=2).metin
    assert "Asıl ikinci" in madde(tekrarli, "geçici 2").metin  # tekrar oncesi tek gecen etiket


def test_numaralama_yeniden_basladiktan_sonraki_tekil_etiket_belirsiz(tekrarli):
    durum, m, aciklama = bul(tekrarli, "geçici 3")
    assert durum == "belirsiz" and m is None
    m3 = madde(tekrarli, "geçici 3", tekrar_sirasi=1)  # acik sira ile kabul edilir
    assert "Yalnız değiştiren" in m3.metin
    assert "Tanınmayan" not in m3.metin  # taninmayan baslik onceki maddeye eklenmez
    assert any("taninmadi" in u for u in tekrarli.uyarilar)
    assert any("yeniden basliyor" in u for u in tekrarli.uyarilar)


def test_bolgeler_ayrilir(bolgeli):
    anahtarlar = {(m.bolge, m.etiket.anahtar(), m.tekrar_sirasi) for m in bolgeli.maddeler}
    assert anahtarlar == {
        ("ana", "ana:1", 1), ("ana", "gecici:1", 1), ("ana", "gecici:2", 1), ("ana", "ana:2", 1),
        ("ek", "ana:1", 1),
        ("islenemeyen", "gecici:1", 1), ("islenemeyen", "gecici:1", 2), ("islenemeyen", "gecici:3", 1),
    }
    assert "Ana gövdedeki" in madde(bolgeli, "geçici 1").metin  # ana bolgede tekil
    assert "Amaç hükmü" in madde(bolgeli, "1").metin
    assert "Ek içindeki" in madde(bolgeli, "1", bolge="ek").metin
    m2 = madde(bolgeli, "2")
    assert "CETVEL" not in m2.metin and "Genel Müdürlük" not in m2.metin
    durum, m, aciklama = bul(bolgeli, "geçici 3")
    assert durum == "yok" and "islenemeyen" in aciklama


# ------------------------------------------------------------------ isaretler

@pytest.mark.parametrize("ham,beklenen", [
    ("(Değişik: 4/12/2019-7186/5 md.)", ("degisik", "04.12.2019", "7186", "5", None)),
    ("(Değişik birinci fıkra: 2/7/2012-6352/99 md.)", ("degisik", "02.07.2012", "6352", "99", "birinci fikra")),
    ("(Ek: 28/2/2008-5741/1 md.)", ("ek", "28.02.2008", "5741", "1", None)),
    ("(Ek fıkra: 1/7/2020-7247/5 md.)", ("ek", "01.07.2020", "7247", "5", "fikra")),
    ("(Mülga: 13/2/2011-6111/34 md.)", ("mulga", "13.02.2011", "6111", "34", None)),
    ("(İptal: Anayasa Mahkemesinin 14/1/2016 tarihli ve E.: 2015/1, K.: 2016/2 sayılı Kararı ile.)",
     ("iptal", "14.01.2016", None, None, None)),
    ("(Ek: RG-30/6/2017-30110 - KHK-694/1 md.)", ("ek", "30.06.2017", "KHK-694", "1", None)),
    ("(Değişik: 4.12.2019 – 7186/5 md.)", ("degisik", "04.12.2019", "7186", "5", None)),
    ("(Değişik: 4/12/2019 — 7186/5 md.)", ("degisik", "04.12.2019", "7186", "5", None)),
    ("(Ek:3/4/2002-4757/8md.)", ("ek", "03.04.2002", "4757", "8", None)),
    ("(Değişik: 21/12/1983 - KHK - 184/1 md.)", ("degisik", "21.12.1983", "KHK-184", "1", None)),
    ("(Mülga)", ("mulga", None, None, None, None)),
    ("(Değişik: 31/2/2019-7186/5 md.)", ("degisik", None, "7186", "5", None)),  # gecersiz tarih uydurulmaz
    # canli belge (TCK m.263, 2026-12-18): ayirici iki nokta degil tire
    ("(Mülga \u2013 17/4/2013-6460/13 md.)", ("mulga", "17.04.2013", "6460", "13", None)),
    ("(Ek fıkra - 1/7/2020-7247/5 md.)", ("ek", "01.07.2020", "7247", "5", "fikra")),
])
def test_isaret_bicimleri(ham, beklenen):
    isaretler = isaretleri_cikar("Önceki metin " + ham + " sonraki metin.")
    assert len(isaretler) == 1
    i = isaretler[0]
    assert (i.tur, i.tarih, i.kanun_no, i.madde_no, i.kapsam) == beklenen
    assert i.ham == ham


@pytest.mark.parametrize("ham", [
    "(Mülga \u2013 bkz. eski metin)",       # tireli ama govde yapili degil: isaret sayilmaz
    "(Ankara - 1/7/2020-7247/5 md.)",       # bilinen tur sozu degil
    "(birinci - ikinci)",
])
def test_tireli_parantez_yalniz_yapili_ana_turde_isaret(ham):
    assert isaretleri_cikar("Metin " + ham + " devam.") == []


def test_cozulemeyen_isaret_ham_tutar_alanlar_bos():
    i, = isaretleri_cikar("(Değişik: tarihi okunamayan bir ibare) metin")
    assert (i.tur, i.tarih, i.kanun_no, i.madde_no, i.kapsam) == ("degisik", None, None, None, None)
    assert i.ham == "(Değişik: tarihi okunamayan bir ibare)"


def test_birlesik_isaret_ve_isaret_olmayan_parantez():
    isaretler = isaretleri_cikar("(1) Metin (a) bendi (bkz. tablo) "
                                 "(Değişik: 2/1/2017-KHK-680/6 md.; Aynen kabul: 1/2/2018-7071/6 md.)")
    assert [(i.tur, i.tarih, i.kanun_no, i.madde_no) for i in isaretler] == [
        ("degisik", "02.01.2017", "KHK-680", "6"), ("diger", "01.02.2018", "7071", "6")]


def test_degisiklik_zinciri_metin_sirasinda(yeni):
    zincir = degisiklik_zinciri(madde(yeni, "2"))
    assert zincir == [
        {"tur": "degisik", "tarih": "04.12.2019", "kanun_no": "7186", "madde_no": "5", "kapsam": None,
         "ham": "(Değişik: 4/12/2019-7186/5 md.)"},
        {"tur": "ek", "tarih": "28.02.2008", "kanun_no": "5741", "madde_no": "1", "kapsam": None,
         "ham": "(Ek: 28/2/2008-5741/1 md.)"},
    ]
    assert degisiklik_zinciri(madde(yeni, "1")) == []
    assert [z["tur"] for z in degisiklik_zinciri(madde(yeni, "7"))] == ["mulga", "iptal"]
    assert degisiklik_zinciri(madde(yeni, "ek 3"))[0]["kanun_no"] == "KHK-694"


# ------------------------------------------------------------------ yururluk

def test_yururluk_mulga_madde_hayir(yeni):
    assert madde(yeni, "6").yururlukte == "hayir"


def test_yururluk_yalniz_fikra_mulga_ise_evet(yeni):
    m7 = madde(yeni, "7")
    assert m7.yururlukte == "evet"
    assert [i.tur for i in m7.isaretler] == ["mulga", "iptal"]


def test_yururluk_bos_govde_bilinmiyor(yeni):
    assert madde(yeni, "8").yururlukte == "bilinmiyor"
    assert madde(yeni, "1").yururlukte == "evet"


@pytest.mark.parametrize("govde,beklenen", [
    ("(Mülga: 13/2/2011-6111/34 md.)", "hayir"),
    ("(Mülga: 13/2/2011-6111/34 md.) [4]", "hayir"),
    ("(İptal: Anayasa Mahkemesinin 14/1/2016 tarihli ve E.: 2015/1, K.: 2016/2 sayılı Kararı ile.)", "hayir"),
    ("(Mülga)", "hayir"),
    ("(Mülga \u2013 17/4/2013-6460/13 md.)", "hayir"),
    ("(Mülga birinci fıkra: 13/2/2011-6111/34 md.)", "bilinmiyor"),
    ("(Ek: 1/1/2000-4000/1 md.) (Mülga: 13/2/2011-6111/34 md.)", "bilinmiyor"),
    ("Mülga", "bilinmiyor"),
    ("", "bilinmiyor"),
    ("   [2]  ", "bilinmiyor"),
    ("(1) (Mülga: 13/2/2011-6111/34 md.)", "bilinmiyor"),
    ("(Değişik: 4/12/2019-7186/5 md.) (1) Yürürlükteki hüküm metni.", "evet"),
    ("(1) Hüküm.\n(2) (Mülga: 13/2/2011-6111/34 md.)", "evet"),
])
def test_yururluk_tahmini(govde, beklenen):
    assert yururluk_tahmini(govde) == beklenen


def test_mulga_isaret_satiri_sonraki_maddenin_basligi_sayilmaz():
    sonuc = maddelere_bol("MADDE 12 –\n(Mülga: 13/2/2011-6111/34 md.)\nMADDE 13 – (1) Hüküm.")
    m12, m13 = sonuc.maddeler
    assert m12.yururlukte == "hayir" and m13.baslik is None and m13.isaretler == []


# ------------------------------------------------------------------ fikra / bent

def test_numarali_fikra(yeni):
    durum, metin, _ = fikra_bent(madde(yeni, "2"), 2, None)
    assert durum == "bulundu"
    assert metin == "(2) (Değişik: 4/12/2019-7186/5 md.) Tüketici sözleşmeleri ayrıca özel kanuna tabidir."
    durum, metin, _ = fikra_bent(madde(yeni, "2"), 1, None)
    assert metin == "(1) Bu Kanun, tüm sözleşmeleri kapsar. Madde 5'te sayılanlar saklıdır."
    assert fikra_bent(madde(yeni, "2"), 9, None)[0] == "yok"
    durum, metin, _ = fikra_bent(madde(yeni, "5/A"), 1, None)  # fikra 1 baslik satirindan sonraki satirda
    assert (durum, metin) == ("bulundu", "(1) Elektronik ortamda kurulan sözleşmeler de geçerlidir.")


def test_bent(yeni):
    m2 = madde(yeni, "2")
    durum, metin, _ = fikra_bent(m2, 3, "b")
    assert (durum, metin) == ("bulundu", "b) (Ek: 28/2/2008-5741/1 md.) Uluslararası anlaşmalar,")
    assert fikra_bent(m2, 3, "b)")[1] == metin
    assert fikra_bent(m2, 3, "B")[1] == metin
    assert fikra_bent(m2, None, "b")[1] == metin  # maddede tek b) var
    assert fikra_bent(m2, 3, "ç")[0] == "yok"
    assert fikra_bent(m2, 1, "a")[0] == "yok"  # bent baska fikrada


def test_ayni_bent_birden_cok_fikrada_belirsiz():
    m = maddelere_bol("MADDE 9 – (1) Birinci:\na) bir,\nb) iki.\n(2) İkinci:\na) uc,\nb) dort.").maddeler[0]
    durum, metin, aciklama = fikra_bent(m, None, "a")
    assert durum == "belirsiz" and metin is None and "fikra" in aciklama
    assert fikra_bent(m, 2, "a") == ("bulundu", "a) uc,", fikra_bent(m, 2, "a")[2])


def test_numarasiz_fikra_sayimi(eski):
    m1 = madde(eski, "1")
    assert fikra_bent(m1, 1, None)[:2] == ("bulundu", "Mahkemelerin vazifesi kanunla tayin olunur.")
    assert fikra_bent(m1, 2, None)[:2] == ("bulundu", "Vazife kamu nizamındandır.")
    assert fikra_bent(m1, 4, None)[0] == "yok"
    # yalniz madde basindaki isaret sayimi bozmaz
    assert fikra_bent(madde(eski, "3"), 2, None)[:2] == ("bulundu", "İkinci paragraf.")


def test_numarasiz_fikra_metin_icinde_isaret_varsa_belirsiz(eski):
    durum, metin, aciklama = fikra_bent(madde(eski, "4"), 2, None)
    assert durum == "belirsiz" and metin is None and aciklama
    assert fikra_bent(madde(eski, "4"), 1, None)[0] == "belirsiz"


def test_numarasiz_fikra_sinir_belirsizse_belirsiz(eski):
    assert fikra_bent(madde(eski, "2"), 1, None)[0] == "belirsiz"  # bentlerden sonra gelen cumle
    assert fikra_bent(madde(eski, "2"), 2, None)[0] == "belirsiz"
    assert fikra_bent(madde(eski, "69"), 1, None)[0] == "belirsiz"  # kucuk harfle baslayan devam satiri
    assert fikra_bent(madde(eski, "69"), 3, None)[0] == "yok"


def test_numarasiz_maddede_son_bent_sonrasi_dahil_edilmez(eski):
    durum, metin, aciklama = fikra_bent(madde(eski, "2"), None, "b")
    assert (durum, metin) == ("bulundu", "b) Ayni davalar.")
    assert aciklama


def test_fikra_bent_gecersiz_girdi(yeni):
    with pytest.raises(ValueError):
        fikra_bent(madde(yeni, "2"), 0, None)
    with pytest.raises(ValueError):
        fikra_bent(madde(yeni, "2"), None, "ab")


# ------------------------------------------------------------------ dipnot

def test_dipnot_anan_maddeye_baglanir(yeni):
    m4 = madde(yeni, "4")
    assert m4.dipnotlar == ["[1] 1/7/2020 tarihli ve 7247 sayılı Kanunun 5 inci maddesiyle bu fıkra değiştirilmiştir."]
    assert yeni.dipnotlar == ["[2] Bu dipnot hiçbir yerde anılmamıştır.", "[3] Kanun başlığına ilişkin dipnot."]
    son = yeni.maddeler[-1]
    assert "[1]" not in son.metin and "[2]" not in son.metin and son.dipnotlar == []
    assert all(m.dipnotlar == [] for m in yeni.maddeler if m is not m4)


def test_birden_cok_maddede_anilan_dipnot_belge_duzeyinde():
    sonuc = maddelere_bol("MADDE 1 – Bir.[5]\nMADDE 2 – İki.[5]\n[5] Ortak dipnot.")
    assert sonuc.dipnotlar == ["[5] Ortak dipnot."]
    assert all(m.dipnotlar == [] for m in sonuc.maddeler)
    assert sonuc.uyarilar


def test_bolme_sonucu_turleri(yeni):
    assert isinstance(yeni, BolmeSonucu)
    assert all(isinstance(m, Madde) for m in yeni.maddeler)
    assert all(isinstance(i, Isaret) for m in yeni.maddeler for i in m.isaretler)


def test_madde_yoksa_uyari():
    sonuc = maddelere_bol("Yalnız düz metin.\nBaşka satır.")
    assert sonuc.maddeler == [] and sonuc.uyarilar
