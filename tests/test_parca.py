"""parca.py: karar metnini bolum rollerine ayirma (TASARIM 11.2 madde 4, 15.2).

Ilke: yalnis-pozitif pahali. "gerekce" yalniz acik basliktan gelir ve yalniz Yargitay'in kendi
(TEMYIZ altindaki ya da ust duzey) gerekce bolumudur; ISTINAF altindaki "Gerekce" bolge adliyenindir.
"""
import pytest

from hukuk_mcp import parca as p

YENI = """3. Hukuk Dairesi 2022/1 E. , 2023/2 K.

"İçtihat Metni"MAHKEMESİ : Bölge Adliye Mahkemesi
Taraflar arasındaki davadan dolayı yapılan yargılama sonunda verilen karar temyiz edilmiştir.
I. DAVA
Davacı vekili kira sözleşmesinin tahliye taahhüdüne dayandığını ileri sürmüştür.
II. CEVAP
Davalı vekili taahhüdün baskı altında alındığını savunmuştur.
III. İLK DERECE MAHKEMESİ KARARI
İlk Derece Mahkemesince davanın kabulüne karar verilmiştir.
IV. İSTİNAF
1. İstinaf Yoluna Başvuranlar
Davalı vekili istinaf başvurusunda bulunmuştur.
3. Gerekçe ve Sonuç
Bölge Adliye Mahkemesince taahhüdün geçerli olduğu değerlendirilmiştir.
V. TEMYİZ
1. Temyiz Yoluna Başvuranlar
Davalı vekili temyiz isteminde bulunmuştur.
2. Temyiz Nedenleri
Davalı taahhüdün kira sözleşmesiyle aynı gün alındığını ileri sürmüştür.
3. Gerekçe
3.1. Uyuşmazlık ve Hukuki Nitelendirme
Uyuşmazlık tahliye taahhüdünün geçerliliğine ilişkindir.
3.2. İlgili Hukuk
6098 sayılı Türk Borçlar Kanunu'nun 352 nci maddesi.
3.3. Değerlendirme
Kira sözleşmesiyle aynı anda alınan taahhüt geçersizdir.
VI. SONUÇ:
1. Davalının temyiz itirazlarının kabulü ile kararın BOZULMASINA,
2. Dosyanın Bölge Adliye Mahkemesine gönderilmesine, oy birliğiyle karar verildi.
"""


def _roller(metin):
    return [b.rol for b in p.bolumle(metin)]


def _rol_metni(metin, aranan):
    i = metin.index(aranan)
    return p.rol_bul(p.bolumle(metin), i)


def test_yeni_bicim_rolleri_ve_istinaf_gerekcesi_gerekce_sayilmaz():
    assert _roller(YENI) == ["kunye", "surec", "dava", "cevap", "ilk_derece", "istinaf", "temyiz", "gerekce", "sonuc"]
    assert _rol_metni(YENI, "taahhüdün geçerli olduğu değerlendirilmiştir") == "istinaf"
    assert _rol_metni(YENI, "aynı gün alındığını") == "temyiz"
    assert _rol_metni(YENI, "aynı anda alınan taahhüt geçersizdir") == "gerekce"
    assert _rol_metni(YENI, "6098 sayılı") == "gerekce"
    assert _rol_metni(YENI, "BOZULMASINA") == "sonuc"
    assert _rol_metni(YENI, "2022/1 E.") == "kunye"


def test_harfli_alt_baslik_ve_karar_basligi():
    metin = YENI.replace("1. İstinaf Yoluna", "A. İstinaf Yoluna").replace("3. Gerekçe ve Sonuç", "C. Gerekçe ve Sonuç") \
        .replace("1. Temyiz Yoluna", "A. Temyiz Yoluna").replace("2. Temyiz Nedenleri", "B. Temyiz Sebepleri") \
        .replace("3. Gerekçe\n", "C. Gerekçe\n").replace("VI. SONUÇ:", "VI. KARAR")
    assert _roller(metin) == ["kunye", "surec", "dava", "cevap", "ilk_derece", "istinaf", "temyiz", "gerekce", "sonuc"]
    assert _rol_metni(metin, "taahhüdün geçerli olduğu") == "istinaf"


def test_markdown_kalin_basliklar_ayni_sonucu_verir():
    metin = YENI.replace("V. TEMYİZ", "**V. TEMYİZ**").replace("3. Gerekçe\n", "**3. Gerekçe**\n") \
        .replace("I. DAVA", "## I. DAVA").replace("VI. SONUÇ:", "**VI. SONUÇ:**")
    assert _roller(metin) == ["kunye", "surec", "dava", "cevap", "ilk_derece", "istinaf", "temyiz", "gerekce", "sonuc"]


ESKI = """12. Hukuk Dairesi 2020/1 E. , 2020/2 K.

"İçtihat Metni"MAHKEMESİ : Bölge Adliye Mahkemesi

Yukarıda tarih ve numarası yazılı kararın temyizen tetkiki borçlu tarafından istenmiştir.
Alacaklı tarafından tahliye taahhüdüne dayalı takibe başlandığı anlaşılmıştır.
Taahhüdün kira sözleşmesinden sonra verildiği ispatlanamamıştır.
Bu nedenle kararın bozulması gerekmiştir.
SONUÇ : Borçlunun temyiz itirazlarının kabulü ile kararın BOZULMASINA, oy birliğiyle karar verildi.
"""


def test_basliksiz_eski_bicim_govde_ve_sonuc():
    assert _roller(ESKI) == ["kunye", "govde", "sonuc"]
    assert _rol_metni(ESKI, "ispatlanamamıştır") == "govde"
    assert _rol_metni(ESKI, "BOZULMASINA") == "sonuc"
    assert _rol_metni(ESKI, "MAHKEMESİ") == "kunye"


def test_ceza_basligindaki_hukum_satiri_sonuc_sayilmaz():
    metin = ("1. Ceza Dairesi 2019/1 E. , 2020/2 K.\n\n\"İçtihat Metni\"\n\nMAHKEMESİ : Ağır Ceza Mahkemesi\nSUÇ : Kasten yaralama\n"
             "HÜKÜM : Mahkumiyet\nTEBLİĞNAME GÖRÜŞÜ : Onama\n\nGereği düşünüldü: Sanığın eylemi sabittir.\n"
             "Yukarıda açıklanan nedenlerle hükmün ONANMASINA oy birliğiyle karar verildi.\n")
    assert _roller(metin) == ["kunye", "govde"]
    assert _rol_metni(metin, "Mahkumiyet") == "kunye"


def test_metnin_ilk_yarisindaki_sonuc_satiri_sonuc_sayilmaz():
    metin = ("2. Hukuk Dairesi 2019/1 E. , 2020/2 K.\n\nSONUÇ : alıntılanan eski karar sonucu.\n"
             + "Daire gerekçesi uzun bir paragraftır.\n" * 10)
    assert "sonuc" not in _roller(metin)


def test_ust_duzey_gerekce_uyusmazlik_ve_surec_basliklari():
    metin = ("Hukuk Genel Kurulu 2017/1 E. , 2020/2 K.\n\nI. HUKUKÎ SÜREÇ\nDava kira bedelinin tespitine ilişkindir.\n"
             "II. UYUŞMAZLIK\nDirenme yoluyla gelen uyuşmazlık taahhüdün geçerliliğidir.\nIII. GEREKÇE\n"
             "Taahhüt yazılı olmalıdır.\nIV. KARAR\nDirenme kararının BOZULMASINA karar verildi.\n")
    assert _roller(metin) == ["kunye", "surec", "gerekce", "gerekce", "sonuc"]


def test_bilinmeyen_ust_baslik_diger_ve_tek_baslik_yapi_sayilmaz():
    metin = ("1. Hukuk Dairesi 2021/1 E. , 2022/2 K.\n\nI. DAVA\nİstem.\nII. ÖZEL ARA BAŞLIK\nAra metin.\n"
             "III. KARAR\nONANMASINA.\n")
    assert _roller(metin) == ["kunye", "dava", "diger", "sonuc"]
    tek = "1. Hukuk Dairesi 2021/1 E. , 2022/2 K.\n\nI. DAVA\nMetin bir.\nMetin iki.\n"
    assert "dava" not in _roller(tek)


def test_eksik_temyiz_basligi_alt_basliktan_anlasilir():
    metin = ("3. Hukuk Dairesi 2023/1 E. , 2023/2 K.\n\nI. DAVA\nİstem.\nV. BOZMA VE BOZMADAN SONRAKİ YARGILAMA SÜRECİ\n"
             "A. Bozma Kararı\nBozma metni.\nA. Temyiz Yoluna Başvuranlar\nDavalı.\nC. Gerekçe\nDaire gerekçesi.\n"
             "VII. KARAR\nONANMASINA.\n")
    assert _roller(metin) == ["kunye", "dava", "surec", "temyiz", "gerekce", "sonuc"]
    assert _rol_metni(metin, "Bozma metni") == "surec" and _rol_metni(metin, "Daire gerekçesi") == "gerekce"
    ist = metin.replace("A. Temyiz Yoluna", "A. İstinaf Yoluna").replace("V. BOZMA VE BOZMADAN SONRAKİ YARGILAMA SÜRECİ", "IV. İSTİNAF")
    assert "gerekce" not in _roller(ist)


def test_karsi_oy_yazisi_sonuc_ya_da_gerekce_sayilmaz():
    metin = ESKI + "KARŞI OY YAZISI:\nSayın çoğunluğun görüşüne katılmıyorum, taahhüt geçerlidir.\nSONUÇ : Onanmalıdır.\n"
    assert _roller(metin) == ["kunye", "govde", "sonuc", "karsi_oy"]
    assert _rol_metni(metin, "taahhüt geçerlidir") == "karsi_oy" and _rol_metni(metin, "Onanmalıdır") == "karsi_oy"
    assert _rol_metni(metin, "BOZULMASINA") == "sonuc"
    roma = YENI + "X - KARŞI OY\nAzınlık görüşü.\n"
    assert _roller(roma)[-2:] == ["sonuc", "karsi_oy"] and _rol_metni(roma, "Azınlık görüşü") == "karsi_oy"


@pytest.mark.parametrize("satir", ["(X) KARŞI OY : Temyiz isteminin reddi gerekir.", "(XX)-KARŞI OY:Dava konusu",
                                   "Karşı Oy: Görüşüm farklıdır.", "KARŞI OY YAZISI", "MUHALEFET ŞERHİ",
                                   "KARŞI OY (X) : İstem reddedilmelidir.", "KARŞI OY(XX):"])
def test_karsi_oy_bicimleri(satir):
    metin = ESKI + "Üye (X)\n" + satir + "\nAzınlık metni burada.\n"
    assert _rol_metni(metin, "Azınlık metni") == "karsi_oy"


def test_suc_adindaki_muhalefet_karsi_oy_sayilmaz():
    metin = ESKI.replace("MAHKEMESİ : Bölge Adliye Mahkemesi", "SUÇ : 5607 sayılı Kanuna muhalefet") + \
        "Kanuna muhalefet suçunun unsurları oluşmuştur.\n"
    assert "karsi_oy" not in _roller(metin)


def test_yerel_mahkeme_ve_ozel_kurul_basliklari():
    emsal = ("Antalya 2. Asliye Ticaret Mahkemesi 2012/1 E. , 2026/2 K.\n\nI-İDDİALAR\nDavacı iddia.\nII-SAVUNMALAR\nSavunma.\n"
             "III-TARAFLARIN ANLAŞTIKLARI VE ANLAŞAMADIKLARI\nÇekişme.\nIV-DELİLLERİN DEĞERLENDİRİLMESİ VE GEREKÇE\n"
             "Mahkeme gerekçesi.\nV-HÜKÜM\nKabulüne.\n")
    assert _roller(emsal) == ["kunye", "dava", "cevap", "surec", "gerekce", "sonuc"]
    kurul = ("Ceza Genel Kurulu 2020/1 E. , 2021/2 K.\n\nI. İTİRAZ SEBEPLERİ\nBaşsavcılık itirazı.\nII. OLAYLAR VE OLGULAR\n"
             "Olay.\nIII. UYUŞMAZLIĞIN KAPSAMI VE KONUSU\nKapsam.\nIV. KARAR\nReddine.\n")
    assert _roller(kurul) == ["kunye", "temyiz", "surec", "gerekce", "sonuc"]


def test_sonuc_icindeki_numarali_satirlar_rol_degistirmez():
    roller = [b.rol for b in p.bolumle(YENI)]
    assert roller.count("sonuc") == 1 and roller[-1] == "sonuc"


@pytest.mark.parametrize("metin", [YENI, ESKI, "", "tek satir", "1. Hukuk Dairesi 2021/1 E. , 2022/2 K."])
def test_bolumler_metni_bosluksuz_ortuyor(metin):
    bs = p.bolumle(metin)
    if not metin:
        assert bs == []
        return
    assert bs[0].bas == 0 and bs[-1].son == len(metin)
    assert all(a.son == b.bas for a, b in zip(bs, bs[1:]))
    assert all(b.rol in p.ROLLER for b in bs)


@pytest.mark.parametrize("en_cok", [40, 120, 1500])
def test_parcalar_sinirli_sirali_ve_metni_kapsar(en_cok):
    metin = YENI + ("Uzun bir gerekçe cümlesi " * 30) + "\n"
    ps = p.parcala(metin, en_cok=en_cok)
    assert ps and all(0 < x.son - x.bas <= en_cok for x in ps)
    assert [x.sira for x in ps] == list(range(1, len(ps) + 1)) and all(x.toplam == len(ps) for x in ps)
    assert all(a.son <= b.bas for a, b in zip(ps, ps[1:]))
    kapsanan = "".join(metin[x.bas:x.son] for x in ps)
    assert "".join(kapsanan.split()) == "".join(metin.split())
    bs = p.bolumle(metin)
    assert all(p.rol_bul(bs, x.bas) == x.rol for x in ps)


def test_parca_bolum_sinirini_asmaz_ve_rol_bul_sinirlari():
    ps = p.parcala(YENI, en_cok=10_000)
    assert [x.rol for x in ps] == [b.rol for b in p.bolumle(YENI)]
    bs = p.bolumle(YENI)
    assert p.rol_bul(bs, -1) is None and p.rol_bul(bs, len(YENI)) is None and p.rol_bul([], 0) is None


def test_gecersiz_parca_boyu():
    with pytest.raises(ValueError):
        p.parcala(YENI, en_cok=0)
