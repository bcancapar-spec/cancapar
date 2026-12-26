"""Kararin dayandigi mevzuat karardan sonra kalkti mi, degisti mi (kullanici onayi 2026-12-26). Yalniz uyarir; karari elemez."""
from datetime import date

import pytest

from hukuk_mcp import mevzuat_madde as mm
from hukuk_mcp import mevzuat_uyari as mu
from hukuk_mcp import mevzuat_zaman as mz
from tests.test_mevzuat_zaman import belge

BUGUN = date(2026, 12, 26)
METIN = belge()  # 9901: yururluk 01.07.2012; m.2 01.01.2019'da (7161), m.3 10.03.2020'de (7300) degisti; m.4 hic degismedi
KALKAN = {"9818": {"yeni": "9901", "tarih": "2012-07-01"}, "9570": {"yeni": None, "tarih": None}}
BELGE = (mm.maddelere_bol(METIN), mz.belge_oku(METIN))


def uyar(maddeler, karar="01.03.2015", olay=None, belgeler=None):
    g = lambda s: date(*map(int, reversed(s.split(".")))) if s else None  # noqa: E731
    belgeler = {"9901": BELGE} | (belgeler or {})

    def kaynak(no):
        b = belgeler.get(no)
        return b if isinstance(b, mu.Kaynak) else mu.Kaynak(kalkan=KALKAN.get(no), belge=b, neden="" if b else "metni yerelde yok")

    return mu.uyar(maddeler if isinstance(maddeler, dict) else {m: 1 for m in maddeler}, g(karar), g(olay), BUGUN, kaynak)


def test_kalkan_kanuna_dayanan_karar_soylenir():
    u = uyar(["9818:7"], "01.03.2011")
    assert u["durum"] == "ESKI_KANUN" and "9818 sayılı Kanun" in u["aciklama"] and "01.07.2012" in u["aciklama"] and "9901" in u["aciklama"]
    assert "yenisini de" in uyar(["9818:7", "9901:4"], "01.03.2013")["aciklama"]


def test_kalktigi_tarih_okunamayan_kanunda_tarih_uydurulmaz():
    u = uyar(["9570:7"], "01.03.2011")
    assert u["durum"] == "ESKI_KANUN" and "tarihi" in u["aciklama"] and "None" not in u["aciklama"]


def test_karardan_sonra_degisen_madde_kaynagi_ve_tarihiyle():
    u = uyar(["9901:2"], "01.03.2015")
    assert u["durum"] == "MADDE_DEGISTI" and all(x in u["aciklama"] for x in ("m.2", "7161 sayılı Kanun", "01.01.2019", "geçmişe etkili"))
    assert uyar(["9901:2"], "01.03.2021")["durum"] == "DEGISIKLIK_BULUNMADI"


def test_hicbir_durumda_guncel_denmez():
    for u in (uyar(["9901:4"]), uyar(["9901:2"], "01.03.2021"), uyar([])):
        assert "guncel" not in str(u).lower() and "güncel" not in str(u).lower()


@pytest.mark.parametrize("maddeler,karar", [
    ([], "01.03.2015"),                # kararda esasa iliskin madde okunamadi
    (["9901:2"], ""),                  # karar tarihi yok
    (["9907:1"], "01.03.2015"),        # kanunun metni yerelde yok
    (["9901:99"], "01.03.2015"),       # madde metinde bulunamadi
    (["9901:2"], "01.03.2011"),        # karar, andigi kanun yururluge girmeden once: okuma suphelidir
])
def test_emin_olunmayan_durum_belirlenemedi(maddeler, karar):
    assert uyar(maddeler, karar)["durum"] == "BELIRLENEMEDI"


def test_bilinen_degisiklik_okunamayan_maddenin_golgesinde_kalmaz():
    assert uyar(["9907:1", "9901:2"])["durum"] == "MADDE_DEGISTI"
    u = uyar(["9907:1", "9901:4"])
    assert u["durum"] == "BELIRLENEMEDI" and "9907" in u["aciklama"]


def test_usul_ve_bozma_maddeleri_gurultu_yapmaz():
    assert uyar(["1086:428", "6100:353", "2577:49", "5271:308", "9901:4"])["durum"] == "DEGISIKLIK_BULUNMADI"
    assert mu.esas_maddeler({"1086:428": 2, "6100:353": 1, "2004:364": 1, "6102:4": 1, "5521:8": 1}) == {}


def test_ceza_kararinda_her_kararda_gecen_ek_maddeler_ayrica_uyarilmaz():
    assert mu.esas_maddeler({"5237:141": 2, "5237:53": 1, "5237:62": 1, "5237:52": 1}) == {"5237:141": 2}
    assert mu.esas_maddeler({"5237:53": 1}) == {"5237:53": 1}  # tek dayanaksa konu odur


def test_en_cok_anilan_once_ve_kisa():
    u = uyar({"9901:3": 1, "9901:2": 4}, "01.03.2015")
    assert u["aciklama"].index("m.2") < u["aciklama"].index("m.3") and len(u["aciklama"]) < 300


def test_ayni_kanunun_maddeleri_ayni_cumleyi_bir_kez_soyler():
    assert uyar(["9818:7", "9818:8", "9818:9"], "01.03.2011")["aciklama"].count("9818") == 1
    assert uyar(["9907:1", "9907:2"])["aciklama"].count("9907") == 1


def test_metin_verilemezse_nedeni_soylenir():
    u = uyar(["9657:4"], belgeler={"9657": mu.Kaynak(neden="bu numarayı iki kanun taşıyor")})
    assert u["durum"] == "BELIRLENEMEDI" and "iki kanun" in u["aciklama"]


def test_kanun_hukmunde_kararname_kanun_diye_anilmaz():
    k = mu.Kaynak(tur="KHK", kalkan={"yeni": "9901", "tarih": "2017-01-10"})
    assert uyar(["9556:8"], "01.03.2015", None, {"9556": k})["aciklama"].startswith("9556 sayılı KHK 10.01.2017")


def test_bir_kac_maddesi_kalan_eski_kanunda_kalkan_ve_kalan_madde_ayrilir():
    # 1475 sayili Kanunun yalniz 14. maddesi (kidem tazminati), 506'nin birkac maddesi yururluktedir
    k = mu.Kaynak(belge=BELGE, kismi={"yeni": "9857", "tarih": "2013-06-10"})
    assert uyar(["9901:4"], "01.03.2015", None, {"9901": k})["durum"] == "DEGISIKLIK_BULUNMADI"
    u = uyar(["9901:17"], "01.03.2013", None, {"9901": k})
    assert u["durum"] == "ESKI_KANUN" and all(x in u["aciklama"] for x in ("m.17", "10.06.2013", "9857"))
    assert "olay tarihinde yürürlükteydi" in uyar(["9901:17"], "01.03.2013", "01.01.2013", {"9901": k})["aciklama"]


def test_ayni_numara_yeniden_kullanildiysa_ad_aranir():
    # Kanun numaralari 1961'de yeniden 1'den basladi: 6763 hem 1956 tarihli TTK uygulama kanunu hem 2016 tarihli uzlastirma kanunudur
    assert mu.numara_supheli("6763", date(1956, 7, 9), date(2019, 3, 14)) and mu.numara_supheli("6763", None, date(2019, 3, 14))
    assert not mu.numara_supheli("6762", date(1956, 7, 9), date(2010, 1, 1))  # o tarihte yeni seride bu numara yoktu
    assert not mu.numara_supheli("6502", None, date(2019, 1, 1)) and not mu.numara_supheli("818", date(1926, 5, 8), date(2019, 1, 1))
    assert mu.numara_supheli("6183", None, None)  # karar tarihi yoksa da ad aranir


def test_ek_ve_gecici_maddeler_okunur_bicimde_yazilir():
    assert "Kanun geçici m.7" in uyar(["9901:gecici 7"])["aciklama"] and "mükerrer m.35" in uyar(["9901:mukerrer 35"])["aciklama"]


def test_kayit_belirsizse_izin_kendisi_soylenir():
    m = METIN.replace("Bu maddede değişiklik yoktur ve metin aynıdır.", "(İptal fıkra: Anayasa Mahkemesinin 25/12/2025 tarihli ve E: 2025/1 sayılı Kararı ile.) Metin.")
    u = uyar(["9901:4"], belgeler={"9901": mu.Kaynak(belge=(mm.maddelere_bol(m), mz.belge_oku(m)))})
    assert u["durum"] == "BELIRLENEMEDI" and "25/12/2025" in u["aciklama"]


def test_birkac_kez_degisen_maddede_sayi_ve_sonuncusu():
    m = METIN.replace("7300 | 3, Geçici Madde 1 | 10/3/2020", "7300 | 3 | 10/3/2020\n7400 | 3 | 5/4/2022")
    u = uyar(["9901:3"], "01.03.2015", None, {"9901": mu.Kaynak(belge=(mm.maddelere_bol(m), mz.belge_oku(m)))})
    assert "2 kez değişti" in u["aciklama"] and "sonuncusu 7400 sayılı Kanun (05.04.2022)" in u["aciklama"]


# ------------------------------------------------------------------ olay tarihi verilince
def test_olay_eski_kanun_donemindeyse_eski_kanun_uyari_degildir():
    u = uyar(["9818:7"], "01.03.2011", "01.05.2010")
    assert u["durum"] == "DEGISIKLIK_BULUNMADI" and "olay tarihinde yürürlükteydi" in u["aciklama"]
    assert uyar(["9818:7"], "01.03.2011", "01.05.2014")["durum"] == "ESKI_KANUN"


def test_olay_tarihinde_henuz_olmayan_kanun_soylenir():
    u = uyar(["9901:4"], "01.03.2015", "01.05.2010")
    assert u["durum"] == "OLAYDA_YOKTU" and "01.07.2012" in u["aciklama"]


def test_degisiklik_karar_ile_olay_arasindaysa_uyarir_sonrasindaysa_uyarmaz():
    assert uyar(["9901:3"], "01.03.2015", "01.05.2022")["durum"] == "MADDE_DEGISTI"      # karardan sonra, olaydan once
    u = uyar(["9901:3"], "01.03.2015", "01.05.2018")                                    # ikisinden de sonra
    assert u["durum"] == "DEGISIKLIK_BULUNMADI" and "olaydan sonra" in u["aciklama"] and "10.03.2020" in u["aciklama"]
    u = uyar(["9901:3"], "01.03.2022", "01.05.2018")                                    # olaydan sonra, karardan once
    assert u["durum"] == "MADDE_DEGISTI" and "olaydan sonra, karardan önce" in u["aciklama"]


def test_gecmise_etkili_degisiklik_olaydan_sonra_da_uyarir():
    assert uyar(["9901:2"], "01.03.2015", "01.05.2016")["durum"] == "MADDE_DEGISTI"


def test_ceza_kanununda_sonraki_degisiklik_lehe_olabilir():
    m = METIN.replace("9901", "5237")
    b = {"5237": (mm.maddelere_bol(m), mz.belge_oku(m))}
    u = uyar(["5237:3"], "01.03.2015", "01.05.2018", b)
    assert u["durum"] == "MADDE_DEGISTI" and "lehe" in u["aciklama"] and "TCK m.3" in u["aciklama"]


def test_yalniz_terim_uyumu_getiren_700_sayili_khk_degisiklik_sayilmaz():
    m = METIN.replace("7300 | 3, Geçici Madde 1 | 10/3/2020", "KHK/700 | 4 | 9/7/2018")
    b = {"9901": (mm.maddelere_bol(m), mz.belge_oku(m))}
    assert uyar(["9901:4"], "01.03.2015", None, b)["durum"] == "DEGISIKLIK_BULUNMADI"
