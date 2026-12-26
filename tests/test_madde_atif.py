"""Kararlarin dayandigi kanun maddeleri: olaydan uygulanacak maddeye giden yol. Bicimler gercek kararlardan (2026-12-23 orneklemi)."""
import pytest

from hukuk_mcp import madde_atif as ma


@pytest.mark.parametrize("metin,beklenen", [
    ("6098 sayılı Türk Borçlar Kanunu'nun 344. maddesi uyarınca", {"6098:344"}),
    ("5237 sayılı TCK'nın 87/3. maddesinde yapılan", {"5237:87"}),
    ("HUMK.nun 440. maddesinde sayılan nedenlerden", {"1086:440"}),
    ("istinaf başvurusunun HMK.nın 353/1.b-1.maddesi gereğince", {"6100:353"}),
    ("HMK'nın 107'nci maddesine dayalı olarak", {"6100:107"}),
    ("6100 Sayılı HMK'nun 361/1 ve 362/1-a maddeleri uyarınca", {"6100:361", "6100:362"}),
    ("5237 sayılı TCK 157/1, 52/2, 51 maddeleri gereğince", {"5237:157", "5237:52", "5237:51"}),
    ("2918 sayılı Karayolları Trafik Kanununun 84.maddesini ihlal ettiğinden, anılan Kanunun 52/1-a maddesini", {"2918:84", "2918:52"}),
    ("2004 sayılı İcra ve İflas Kanunu’nun (“İİK”) 297. maddesinin 2. fıkrası uyarınca", {"2004:297"}),
    ("TBK m. 49 ve TMK madde 24", {"6098:49", "4721:24"}),
    ("4857 sayılı İş Kanunu'nun 17 ve 41. maddeleri", {"4857:17", "4857:41"}),
    ("İİK'nın 269/a maddesi uyarınca", {"2004:269/a"}),
    ("5510 sayılı Kanunun geçici 7. maddesi ile ek 5. maddesi", {"5510:gecici 7", "5510:ek 5"}),
    ("Anayasa'nın 36. maddesinde", {"2709:36"}),
    ("6098 SAYILI TÜRK BORÇLAR KANUNU'NUN 49. MADDESİ", {"6098:49"}),
])
def test_gercek_yazim_bicimleri(metin, beklenen):
    assert set(ma.cikar(metin)) == beklenen


@pytest.mark.parametrize("metin", [
    "29961 sayılı Resmi Gazete'de yayımlanan 5. madde",               # gazete sayisi kanun degildir
    "sözleşmenin 3.maddesinde sözleşmenin süresi",                    # sozlesme maddesi
    "Avukatlık Asgari Ücret Tarifesinin 7/3. maddesinin",             # tarife
    "Yazı İşleri Yönetmeliğinin 203. maddesi uyarınca",               # yonetmelik
    "TTK'nın 20. maddesi",                                            # 6102 mi 6762 mi belli degil
    "BK'nın 41. maddesi",                                             # 818 mi 6098 mi belli degil
    "2015/808 sayılı Kararın 3. maddesi",
    "6098 sayılı Kanun yürürlüktedir. Sözleşmenin 5. maddesi",
])
def test_belirsiz_ya_da_kanun_olmayan_atif_alinmaz(metin):
    assert ma.cikar(metin) == {}


def test_belirsiz_kisaltma_ayni_kararda_yazan_numarayla_cozulur():
    m = "6762 sayılı TTK hükümleri uygulanır. TTK'nın 20. maddesi basiretli tacir ölçütünü"
    assert set(ma.cikar(m)) == {"6762:20"}
    iki = "6762 sayılı TTK ile 6102 sayılı TTK karşılaştırıldı. TTK'nın 20. maddesi"
    assert ma.cikar(iki) == {}  # iki kanun da gecen kararda hangisi oldugu soylenemez


def test_degistiren_kanunun_maddesi_dayanak_sayilmaz():
    m = "6545 sayılı Kanun'un 81. maddesi ile değişik 5237 sayılı TCK'nın 106. maddesi; 6110 sayılı Yasa'nın 8.maddesi ile değişik 2797 sayılı Yargıtay Kanunu'nun 14.maddesi"
    assert set(ma.cikar(m)) == {"5237:106", "2797:14"}


def test_ayni_kanun_uzaktaysa_baglanmaz():
    m = "6098 sayılı Türk Borçlar Kanunu uygulanır. " + "Dosya incelendi. " * 60 + "Aynı Kanunun 5. maddesi"
    assert ma.cikar(m) == {}


def test_araya_yonetmelik_girerse_ayni_madde_kanuna_baglanmaz():
    assert ma.cikar("6098 sayılı Türk Borçlar Kanunu ve Kira Yönetmeliği uyarınca aynı Yönetmeliğin 5. maddesi") == {}


def test_sirala_ayirt_edici_maddeyi_one_alir():
    siklik = ma.Siklik(1000, {"6100:353": 600, "6098:344": 5, "6098:49": 60})
    kararlar = [("a", "HMK'nın 353. maddesi, TBK'nın 344. maddesi"), ("b", "HMK'nın 353. maddesi, TBK'nın 344. maddesi"),
                ("c", "HMK'nın 353. maddesi, TBK'nın 49. maddesi")]
    r = ma.sirala(kararlar, siklik)
    assert [x["madde"] for x in r][:2] == ["6098:344", "6098:49"] and r[0]["kararlar"] == ["a", "b"]
    assert r[-1]["madde"] == "6100:353"


def test_ust_mahkemenin_kendi_usul_dayanagi_geride_kalir():
    """Danistay'in bozma dayanagi (IYUK 49) her kararda gecer; olaya uygulanacak kural degildir."""
    karar = "657 sayılı Kanun'un 125. maddesi uyarınca. 2577 sayılı Kanun'un 49. maddesi uyarınca bozulmasına. 6100 sayılı Kanun'un geçici 3. maddesi."
    r = [x["madde"] for x in ma.sirala([(str(i), karar) for i in range(5)], ma.Siklik(100, {"657:125": 9, "2577:49": 3, "6100:gecici 3": 3}))]
    assert r[0] == "657:125" and set(r[1:]) == {"2577:49", "6100:gecici 3"}
    assert ma.kanun_yolu("5271:286") and ma.kanun_yolu("6100:362/a") and not ma.kanun_yolu("5271:141") and not ma.kanun_yolu("6100:gecici 1")


def test_her_karar_bir_oy_tasir():
    siklik = ma.Siklik(1000, {})
    r = ma.sirala([("a", "TBK m. 49 " * 30), ("b", "TBK m. 344"), ("c", "TBK m. 344")], siklik)
    assert r[0]["madde"] == "6098:344" and len(r[0]["kararlar"]) == 2


def test_harfli_madde_ile_bent_resmi_metne_gore_ayrilir():
    siklik = ma.Siklik(1000, {}, frozenset({"2004:269/a"}))
    r = {x["madde"] for x in ma.sirala([("a", "İİK 269/a maddesi, HMK 115/f maddesi")], siklik)}
    assert r == {"2004:269/a", "6100:115"}  # 115/f madde degil benttir


def test_paketli_siklik_okunur_ve_usul_maddesi_geri_duser():
    s = ma.paketli_siklik()
    assert s.n >= 100_000 and s.agirlik("6100:353") < s.agirlik("6098:344")
    assert "2004:269/a" in s.harfli and "6100:115/f" not in s.harfli


def test_madde_sikligi_araci_sayar(tmp_path):
    from tools import madde_sikligi_kur as mk
    d = mk.say(["TBK'nın 344. maddesi", "TBK'nın 344. maddesi, HMK 115/f maddesi", "atıf yok"], frozenset())
    assert d == {"6098:344": 2, "6100:115": 1}


EMNIYET, BORCLANMA = "EMNİYET TEŞKİLAT KANUNU", "YURT DIŞINDA BULUNAN TÜRK VATANDAŞLARININ YURT DIŞINDA GEÇEN SÜRELERİNİN DEĞERLENDİRİLMESİ HAKKINDA KANUN"


@pytest.mark.parametrize("metin,beklenen", [
    ("3201 sayılı Yurtdışında Bulunan Türk Vatandaşlarının Yurtdışında Geçen Sürelerinin Değerlendirilmesi Hakkında Kanun'un 1. maddesi", 1),
    ("3201 sayılı Emniyet Teşkilatı Kanunu'nun 4. maddesi", 0), ("3201 Sayılı EMNİYET TEŞKİLAT KANUNU 4. madde", 0),
    ("3201 sayılı Kanun'un 1. maddesi", None), ("13201 sayılı Emniyet Teşkilat Kanunu", None),
    ("3201 sayılı Emniyet Teşkilat Kanunu ile 3201 sayılı Yurt Dışında Bulunan Türk Vatandaşlarının", None)])
def test_ayni_numarali_iki_kanundan_karar_metninde_adi_yazan_secilir(metin, beklenen):
    # Resmi katalogda 3201, 657, 4483, 4760 gibi numaralar iki ayri kanundadir (2026-12-23)
    assert ma.adi_yazan([metin], "3201", [("KANUN", EMNIYET), ("KANUN", BORCLANMA)]) == beklenen


@pytest.mark.parametrize("metin,beklenen", [("633 sayılı KHK'nin 3. maddesi", 1), ("633 sayılı Kanun Hükmünde Kararname", 1),
                                            ("633 sayılı Kanun'un 9. maddesi", 0), ("633 sayılı Yasa", 0)])
def test_ayni_numarali_kanun_ve_khk_turunden_ayrilir(metin, beklenen):
    assert ma.adi_yazan([metin], "633", [("KANUN", "DİYANET İŞLERİ BAŞKANLIĞI KURULUŞ VE GÖREVLERİ HAKKINDA KANUN"),
                                         ("KHK", "SOSYAL HİZMETLER ALANINDA BAZI DÜZENLEMELER HAKKINDA KANUN HÜKMÜNDE KARARNAME")]) == beklenen


def test_kaldirilmis_hukumler_belgesinin_adi_kanunun_adiyla_eslesir():
    ad = [("MULGA", "TÜRK TİCARET KANUNUNUN YÜRÜRLÜKTEN KALDIRILAN HÜKÜMLERİ")]
    for metin in ("6762 sayılı Türk Ticaret Kanunu uyarınca", "6762 sayılı TTK'nın 20. maddesi"):
        assert ma.adi_yazan([metin], "6762", ad) == 0
    assert ma.adi_yazan(["6762 sayılı Kanun'un 20. maddesi"], "6762", ad) is None
    assert ma.adi_yazan(["6570 sayılı Gayrimenkul Kiraları Hakkında Kanun'un 7. maddesi"], "6570",
                        [("KANUN", "İSTANBUL TAHKİM MERKEZİ KANUNU"), ("MULGA", "GAYRİMENKUL KİRALARI HAKKINDA KANUNUN YÜRÜRLÜKTEN KALDIRILAN HÜKÜMLERİ")]) == 1


def test_kanunun_adi_metnin_baska_yerinde_de_aranir():
    assert ma.adi_geciyor("5846 sayılı Yasa'nın 1/B maddesi... FSEK kapsamında", "FİKİR VE SANAT ESERLERİ KANUNU")
    assert ma.adi_geciyor("5434 sayılı Kanun ... T.C. Emekli Sandığı Kanunu'nun 105. maddesi", "TÜRKİYE CUMHURİYETİ EMEKLİ SANDIĞI KANUNU")
    uygulama = "TÜRK TİCARET KANUNUNUN MER'İYET VE TATBİK ŞEKLİ HAKKINDA KANUN"
    assert not ma.adi_geciyor("6763 sayılı Kanun ile uzlaştırma; Türk Ticaret Kanununun 20. maddesi", uygulama)
    assert ma.adi_geciyor("6763 sayılı Türk Ticaret Kanununun Mer'iyet ve Tatbik Şekli Hakkında Kanun", uygulama)
