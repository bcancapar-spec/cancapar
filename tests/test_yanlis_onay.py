"""Bagimsiz denetimin (2026-12-23) buldugu yanlis onaylar: her test, once TEYIT_EDILDI donen gercek ya da kurgu bir atiftir.
Ilke: yanlis onay, eksik onaydan pahalidir."""
import httpx
import pytest

from hukuk_mcp import kanit as kn
from hukuk_mcp import mevzuat_madde as mm
from hukuk_mcp import mevzuat_zaman as mz
from hukuk_mcp.parca import bolumle, rol_bul
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.sources.mevzuat import MevzuatKaydi
from hukuk_mcp.verify import kimlik_capraz_kontrol, locate
from tests.conftest import _nosleep
from tests.test_faz1b import call
from tests.test_mevzuat_araclari import Up


# ------------------------------------------------------------------ 1. yarim sozcuk ve yarim sayi
@pytest.mark.parametrize("metin,alinti,yazan", [
    ("Kişinin iki yıldan oniki yıla kadar hapis cezası", "iki yıla kadar hapis cezası", "oniki"),
    ("Bir hakkın açıkça kötüye kullanılmasını hukuk düzeni korumaz.", "kötüye kullanılmasını hukuk düzeni koru", "korumaz"),
    ("Davalının 120.000 TL ödemesine karar verildi.", "20.000 TL ödemesine karar verildi", "120.000"),
    ("Davalının 20.000.000 TL borcu vardır.", "Davalının 20.000 TL borcu", None),
    ("Toplam bedel 1.250,75 TL olarak hesaplandı ve", "Toplam bedel 1.250", "1.250,75"),
])
def test_yarim_sozcuk_ve_yarim_sayi_metinde_var_sayilmaz(metin, alinti, yazan):
    r = locate(metin, alinti)
    assert r.durum == "yok" and r.kesik == (yazan or "")


def test_tam_sozcukle_biten_ve_ek_almis_alinti_bulunur():
    m = "TBK'nın 344. maddesi uyarınca, \"tüketici fiyat endeksi\"ndeki değişim esas alınır (2021/9017)."
    for q in ("TBK'nın 344. maddesi", "tüketici fiyat endeksi", "değişim esas alınır", "344. maddesi uyarınca,", "esas alınır (2021/9017)"):
        assert locate(m, q).durum == "birebir", q
    # ayni sozcuk once yarim, sonra tam geciyorsa tam olani bulunur
    r = locate("Düzen korumazdı; ama hukuk düzeni koru dedi hakim", "hukuk düzeni koru")
    assert r.durum == "birebir"


# ------------------------------------------------------------------ 2. fikra sayimi
def _madde(govde: str) -> mm.Madde:
    return mm.maddelere_bol(govde).maddeler[0]


def test_yalniz_isaretten_olusan_satir_fikra_sayilmaz():
    m = _madde("Madde 277 – (Değişik: 18/2/1965-538/110 md.)\nİptal davasından maksat 278, 279 ve 280 inci maddelerde yazılı "
               "tasarrufların butlanına hükmettirmektir. Bu davayı aşağıdaki şahıslar açabilirler:\n"
               "1 – Elinde muvakkat yahut kati aciz vesikası bulunan her alacaklı,\n2 – İflas idaresi yahut alacaklılar.")
    d, metin, _ = mm.fikra_bent(m, 1, None)
    assert d == "bulundu" and "İptal davasından maksat" in metin and "İflas idaresi" in metin
    assert mm.fikra_bent(m, 2, None)[0] == "yok"  # "1 –" ile baslayan satir benttir, ucuncu fikra degil
    assert mm.fikra_bent(m, 1, "2")[1].endswith("İflas idaresi yahut alacaklılar.")


def test_bastaki_mulga_fikra_isareti_sayimi_belirsiz_kilar():
    m = _madde("Madde 5 – (Mülga birinci fıkra: 1/1/2000-4444/1 md.)\nKalan ilk paragraf burada yazılıdır.\nİkinci paragraf buradadır.")
    assert mm.fikra_bent(m, 1, None)[0] == "belirsiz"


# ------------------------------------------------------------------ 3. baska mahkemenin dairesi
@pytest.mark.parametrize("daire", ["Ankara BAM 11. Hukuk Dairesi", "Ankara Bölge Adliye Mahkemesi 11. Hukuk Dairesi",
                                   "Ankara 11. Hukuk Dairesi", "Sayıştay 11. Daire", "AİHM 11. Daire"])
async def test_baska_mahkemenin_dairesi_yargitay_karariyla_onaylanmaz(server, daire):
    await call(server, "ictihat_ara", phrase="x")
    for ek in ({"belge_id": "100001"}, {}):
        r = await call(server, "ictihat_dogrula", daire=daire, esas_no="2021/35162", karar_no="2021/9017", **ek)
        assert r.get("sonuc") in ("BELIRSIZ", "HATALI"), (daire, ek, r)


async def test_yargitayin_kendi_yazimlari_onaylanir(server):
    await call(server, "ictihat_ara", phrase="x")
    for daire in ("11. Hukuk Dairesi", "Yargıtay 11. HD", "T.C. Yargıtay 11. Hukuk Dairesi Başkanlığı", "11 HD.", "H11", "YARGITAY 11.HUKUK DAİRESİ"):
        r = await call(server, "ictihat_dogrula", belge_id="100001", daire=daire, esas_no="2021/35162", karar_no="2021/9017")
        assert r["sonuc"] == "TEYIT_EDILDI", (daire, r)


# ------------------------------------------------------------------ 4. metin okunmadan ve baska numarayla onay
async def test_yalniz_numara_verilse_de_metin_okunur(server, fake):
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", esas_no="2021/35162", karar_no="2021/9017")
    assert fake.doc_calls == 1 and r["sonuc"] == "TEYIT_EDILDI" and "okunmadı" not in r["kanit"]


async def test_metindeki_numara_baskaysa_ya_da_bossa_onay_yok(server, fake):
    bas = "<html><body><p>11. Hukuk Dairesi         {} E.  ,  {} K.</p><p>Davanın reddine karar verildi.</p><p>{}</p></body></html>"
    await call(server, "ictihat_ara", phrase="x")
    for did, (e, k, ek) in {"a": ("2021/35162", "2021/9018", ""),  # karar no bir farkli
                            "b": ("2022/11", "2022/12", "Dairemizin 2021/35162 E., 2021/9017 K. sayılı kararı gibi")}.items():
        fake.belgeler["100001"] = bas.format(e, k, ek).encode()
        srv_store_temizle(server)
        r = await call(server, "ictihat_dogrula", belge_id="100001", esas_no="2021/35162", karar_no="2021/9017")
        assert r["sonuc"] == "BELIRSIZ", (did, r["sonuc"], r["kimlik_capraz_kontrol"])


def srv_store_temizle(server):
    server._test_store._db.execute("DELETE FROM decision_doc")


@pytest.fixture(autouse=True)
def _store_bagla(request):
    if "server" in request.fixturenames:
        request.getfixturevalue("server")._test_store = request.getfixturevalue("store")


async def test_numarasi_silinmis_metin_tam_onay_almaz(server, fake):
    fake.belgeler["100001"] = "<html><body><p>T.C. YARGITAY 11. HUKUK DAİRESİ ESAS NO : KARAR NO : Davanın reddine karar verildi.</p></body></html>".encode()
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", belge_id="100001", esas_no="2021/35162", karar_no="2021/9017")
    assert r["sonuc"] == "KISMI" and "okunamadı" in r["kanit"] and "metinle uyumlu" not in r["kanit"]


def test_basliktaki_kunye_govdedeki_atiftan_ustundur():
    m = "11. Hukuk Dairesi         2022/11 E.  ,  2022/12 K.\nDairemizin 2021/35162 E., 2021/9017 K. sayılı kararı"
    assert kimlik_capraz_kontrol(m, "2021/35162", "2021/9017")["durum"] == "celisti"
    m = "11. Hukuk Dairesi         2021/35162 E.  ,  2021/9018 K.\nmetin"
    r = kimlik_capraz_kontrol(m, "2021/35162", "2021/9017")
    assert r["durum"] == "kismi" and r["baslik_farkli"]  # esas ayni, karar baska: teyit yine verilmez
    m = "11. Hukuk Dairesi         2021/35162 E.  ,  2021/9017 K.\nmetin"
    assert kimlik_capraz_kontrol(m, "2021/35162", "2021/9017")["durum"] == "eslesti"


# ------------------------------------------------------------------ 5. karsi oy ve basliksiz karar
@pytest.mark.parametrize("baslik", ["-KARŞI OY-", "KARŞI DÜŞÜNCE", "AYRIK OY", "(X) GEREKÇEDE KARŞI OY:", "KARŞI OY YAZISI", "(X) KARŞI OY :"])
def test_karsi_oy_basligi_sonuc_sayilmaz(baslik):
    m = f"I. DAVA\nDavacı istemde bulunmuştur.\nIV. SONUÇ\nTemyiz isteminin reddine karar verildi.\n{baslik}\nÇoğunluk görüşüne katılmıyorum, karar bozulmalıdır."
    assert rol_bul(bolumle(m), m.index("katılmıyorum")) == "karsi_oy"


def test_basliksiz_kararda_kanit_uyarir():
    qr = locate("Davacı, sözleşmenin haksız feshedildiğini ileri sürmüştür.", "sözleşmenin haksız feshedildiğini")
    out = {"sonuc": "TEYIT_EDILDI", "kunye": "x", "kunye_durumu": "uyumlu", "alanlar": {}, "alinti_parca_rolu": "govde", "uyari_kodlari": []}
    assert "taraf iddiası" in kn.karar_kaniti(out, metin="Davacı, sözleşmenin haksız feshedildiğini ileri sürmüştür.", qr=qr, alinti_verildi=True)


# ------------------------------------------------------------------ 6. madde: iptal kaydi, kaynak kanun, eski ibare zinciri
IPTALLI = """<html><body><p>DENEME KANUNU</p><p>Kanun Numarası : 9902</p>
<p>Yayımlandığı Resmî Gazete : Tarih : 4/2/2011 Sayı : 27836</p>
<p>MADDE 1 – Taraf, malî gücü oranında süresiz olarak nafaka isteyebilir.[1]</p>
<p>MADDE 2 – Personel, çalıştırıldıkları teşkilat ve birimde istihdam edilir.[2]</p><p>Kadro başka birime aktarılamaz.</p>
<p>MADDE 3 – Çocuk hakkında bir yıllık süre işler.</p><p>Süre geçtikten sonra bir ay içinde dava açılabilir.[3]</p>
<p>MADDE 4 – Bilgisayarlarda arama yapılmasına hâkim karar verir.[4]</p>
<p>MADDE 5 – Aylık 23.552 Türk lirasından az olamaz.[5][6][7]</p>
<p>MADDE 6 – Aile yurtlarına dair hükümler saklıdır.</p><p>4 – Paranın paylaştırılması:</p><p>Zamanı ve masraflar:</p>
<p>MADDE 7 – Satış bedeli alacaklılara hisselerine göre paylaştırılır.</p>
<p>MADDE 8 – (Değişik birinci fıkra: 1/2/2015-6600/1 md.) Başvuru yazılı olarak ilgili birime yapılır.</p><p>Karar otuz gün içinde ilgiliye tebliğ edilir.</p>
<p>MADDE 9 – Bu Kanun 1/7/2012 tarihinde yürürlüğe girer.</p>
<p>GEÇİCİ MADDE 1 – (Ek: 21/12/2021-7346/3 md.) Kooperatifler hakkındaki hüküm uygulanır, istisnası yoktur.</p>
<p>9902 SAYILI KANUNA İŞLENEMEYEN HÜKÜMLER</p>
<p>1) 31/3/2011 tarihli ve 6217 sayılı Kanunun hükmüdür:</p>
<p>GEÇİCİ MADDE 2 – Kiracının tacir olduğu işyeri kiralarında bu hükümler sekiz yıl uygulanmaz.</p>
<p>9902 SAYILI KANUNA EK VE DEĞİŞİKLİK GETİREN MEVZUATIN YÜRÜRLÜĞE GİRİŞ TARİHLERİNİ GÖSTERİR TABLO</p>
<table><tr><td>Değiştiren Kanunun Numarası</td><td>9902 Sayılı Kanunun Değişen Maddeleri</td><td>Yürürlüğe Giriş Tarihi</td></tr>
<tr><td>7417</td><td>5</td><td>5/7/2022</td></tr><tr><td>7573</td><td>5</td><td>29/1/2026</td></tr>
<tr><td>6600</td><td>8</td><td>10/2/2015</td></tr>
<tr><td>7346</td><td>Geçici Madde 1</td><td>26/10/2021 tarihinden itibaren geçerli olmak üzere yayımı tarihinde (25/12/2021)</td></tr></table>
<p>[1] Anayasa Mahkemesinin 4/6/2026 tarihli ve E.: 2025/156, K.: 2026/131 sayılı Kararı ile bu fıkrada yer alan “…süresiz olarak…” ibaresi iptal edilmiştir. Kararın Resmî Gazete’de yayımlanmasından başlayarak dokuz ay sonra (30/6/2099) yürürlüğe gireceği hüküm altına alınmıştır.</p>
<p>[2] Anayasa Mahkemesinin 26/11/2025 tarihli ve E.: 2025/100, K.: 2025/242 sayılı Kararı ile bu fıkranın birinci cümlesinde yer alan “çalıştırıldıkları teşkilat ve birimde” ibaresi iptal edilmiştir. Bu Karar Resmî Gazete’de yayımlanmasından başlayarak dokuz ay sonra (9/12/2025) yürürlüğe girer.</p>
<p>[3] Anayasa Mahkemesinin 15/3/2012 tarihli ve E.: 2011/116, K.: 2012/39 sayılı Kararı ile bu fıkra “çocuk” yönünden iptal edilmiş olup, Kararın Resmi Gazete’de yayımlandığı 21/7/2012 tarihinden başlayarak bir yıl sonra yürürlüğe girmesi hüküm altına alınmıştır.</p>
<p>[4] Anayasa Mahkemesinin 12/2/2026 tarihli ve E: 2023/128, K: 2026/36 sayılı Kararı ile bu madde iptal edilmiştir. Kararın Resmî Gazete’de yayımlanmasından başlayarak dokuz ay sonra (25/2/2099) yürürlüğe gireceği hüküm altına alınmıştır.</p>
<p>[5] 1/7/2022 tarihli ve 7417 sayılı Kanunun 16 ncı maddesiyle bu fıkrada yer alan “2.500” ibaresi “3.500” şeklinde değiştirilmiştir.</p>
<p>[6] 12/1/2023 tarihli ve 7431 sayılı Kanunun 3 üncü maddesiyle bu fıkrada yer alan “3.500” ibaresi “20.000” şeklinde değiştirilmiştir.</p>
<p>[7] 23/1/2026 tarihli ve 7573 sayılı Kanunun 7 nci maddesiyle bu fıkrada yer alan “20.000” ibaresi “23.552” şeklinde değiştirilmiştir.</p>
</body></html>"""
K2 = MevzuatKaydi("777002", "9902", "DENEME KANUNU", "KANUN", False, "04.02.2011", "27836", "5", None)


@pytest.fixture
def isrv(settings, store):
    store.mevzuat_katalog_yaz("KANUN", [K2], toplam=1, tamam=True)
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(IPTALLI.encode())), sleep=_nosleep))


async def _sina(srv, madde, alinti, **ek):
    return await call(srv, "mevzuat_getir", **({"mevzuat": "9902", "madde": madde, "alinti": alinti} | ek))


async def test_ileri_tarihli_iptal_kanitta_gorunur(isrv):
    r = await _sina(isrv, "1", "malî gücü oranında süresiz olarak nafaka isteyebilir")
    assert r["sonuc"] == "TEYIT_EDILDI" and "iptal kaydı" in r["kanit"] and "30/6/2099" in r["kanit"]
    r = await _sina(isrv, "4", "Bilgisayarlarda arama yapılmasına hâkim karar verir")
    assert r["sonuc"] == "TEYIT_EDILDI" and "25/2/2099" in r["kanit"]


async def test_yururluge_girmis_iptal_onaylanmaz(isrv):
    r = await _sina(isrv, "2", "çalıştırıldıkları teşkilat ve birimde istihdam edilir")
    assert r["sonuc"] == "KISMI" and "iptal" in r["kanit"].split("Neden:")[1].split("\n")[0]
    # iptalden onceki olay tarihinde ibare gecerliydi; iptal edilmeyen fikra da etkilenmez
    assert (await _sina(isrv, "2", "çalıştırıldıkları teşkilat ve birimde istihdam edilir", tarih="01.03.2020"))["sonuc"] != "HATALI"
    assert (await _sina(isrv, "2", "Kadro başka birime aktarılamaz"))["sonuc"] == "TEYIT_EDILDI"


async def test_belli_yonden_iptal_o_fikrada_tam_onay_vermez(isrv):
    r = await _sina(isrv, "3", "Süre geçtikten sonra bir ay içinde dava açılabilir")
    assert r["sonuc"] == "KISMI" and "yönünden" in r["kanit"]
    r = await _sina(isrv, "3", "Çocuk hakkında bir yıllık süre işler")
    assert r["sonuc"] == "TEYIT_EDILDI" and "iptal kaydı" in r["kanit"]


async def test_islenemeyen_hukum_baska_kanunundur(isrv):
    r = await _sina(isrv, "gecici 2", "Kiracının tacir olduğu işyeri kiralarında", bolge="islenemeyen")
    assert r["sonuc"] == "TEYIT_EDILDI" and "başka bir kanunun" in r["kanit"].split("Dayanak:")[1].split("\n")[0]


async def test_o_tarihteki_ibare_zincirin_basindan_okunur(isrv):
    r = await _sina(isrv, "5", "Aylık 23.552 Türk lirasından", tarih="01.03.2022")
    assert r["sonuc"] == "HATALI" and '"2.500"' in r["kanit"] and '"20.000"' not in r["kanit"].split("Neden:")[1].split("\n")[0]
    r = await _sina(isrv, "5", "Aylık 20.000 Türk lirasından", tarih="01.03.2022")
    assert "tarihindeki ibaresiyle uyumlu" not in r["kanit"]
    r = await _sina(isrv, "5", "Aylık 2.500 Türk lirasından", tarih="01.03.2022")
    assert r["sonuc"] == "KISMI" and "tarihindeki ibaresiyle uyumlu" in r["kanit"]


async def test_sonraki_maddenin_iki_noktali_basligi_onceki_maddede_kalmaz(isrv):
    assert (await _sina(isrv, "6", "Paranın paylaştırılması"))["sonuc"] == "HATALI"
    r = await _sina(isrv, "7", "Satış bedeli alacaklılara hisselerine göre")
    assert r["sonuc"] == "TEYIT_EDILDI" and "masraflar" in r["baslik"]


async def test_geriye_etkili_madde_kanitta_soylenir(isrv):
    r = await _sina(isrv, "gecici 1", "Kooperatifler hakkındaki hüküm uygulanır", tarih="23.11.2021")
    assert "geçmişe etkili" in r["kanit"] and "25.12.2021" in r["kanit"]


async def test_yeri_degistirilmis_degisiklik_notu_onaylanmaz(isrv):
    r = await _sina(isrv, "8", "Başvuru yazılı olarak ilgili birime yapılır. (Değişik birinci fıkra: 1/2/2015-6600/1 md.) Karar otuz gün içinde")
    assert r["sonuc"] == "HATALI"
    r = await _sina(isrv, "8", "(Değişik birinci fıkra: 1/2/2015-6600/1 md.) Başvuru yazılı olarak ilgili birime")
    assert r["sonuc"] == "TEYIT_EDILDI"


async def test_katalogda_olmayan_mevzuat_yururlukte_sayilmaz(settings, store):
    srv = create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(Up(IPTALLI.encode())), sleep=_nosleep))
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:777002", madde="7", alinti="Satış bedeli alacaklılara hisselerine göre")
    assert r["sonuc"] == "KISMI" and "katalog" in r["kanit"]
