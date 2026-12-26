"""mevzuat.adalet.gov.tr'deki butun mevzuat: site linki, sitede ad aramasi, yonetmelik ve teblig metni, PDF belge (kullanici istegi 2026-12-26).

Sahte site, 2026-12-26'da olculen davranisi taklit eder: ad, kaydin adinda AYNEN ve bitisik gecmelidir (buyuk kucuk harf fark etmez,
kelime sirasi ve sapka fark eder); sayfa en cok 20 satirdir, daha buyugu FMTY=ERROR doner; genelge ve kararlar PDF'tir."""
import base64
import dataclasses
import io
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageDraw, ImageFont

from hukuk_mcp import goruntu_oku
from hukuk_mcp import mevzuat_arama as ma
from hukuk_mcp import mevzuat_madde as mm
from hukuk_mcp.errors import GecersizGirdi
from hukuk_mcp.olay import ModelYok
from hukuk_mcp.ids import parse_mevzuat_ref
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.sources.mevzuat import MevzuatKaydi
from tests.conftest import _nosleep
from tests.test_mevzuat_araclari import call

YONETMELIK = """<html><body><p>DENEME ALANLAR YAPI YÖNETMELİĞİ</p>
<p>Amaç</p><p>MADDE 1 – (1) Bu Yönetmeliğin amacı denemedir.</p>
<p>Çekme mesafesi</p><p>MADDE 23 – (1) Ön bahçe mesafesi en az 5 metredir.</p></body></html>""".encode()
# Resmi Gazete sayfa duzeni: butun metin tek tablo hucresinde (teblig 107572'nin bicimi).
TEBLIG = """<html><body><table><tr><td><p>DENEME SİCİLİ HAKKINDA TEBLİĞ</p><p>Amaç</p><p>MADDE 1 – (1) Bu Tebliğin amacı denemedir.</p>
<p>Kuruluş</p><p>MADDE 2 – (1) Müdürlük odada kurulur.</p><p>a) Merkezde,</p><p>b) şubede.</p></td></tr></table></body></html>""".encode()


def pdf(satirlar):
    """Metin katmani olan en kucuk PDF (yalniz ASCII)."""
    ic = "BT /F1 11 Tf 40 780 Td 14 TL " + " ".join(f"({s}) Tj T*" for s in satirlar) + " ET"
    nes = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
           "<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
           f"<</Length {len(ic)}>>\nstream\n{ic}\nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, yer = "%PDF-1.4\n", []
    for i, n in enumerate(nes, 1):
        yer.append(len(out))
        out += f"{i} 0 obj\n{n}\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(nes) + 1}\n0000000000 65535 f \n" + "".join(f"{y:010d} 00000 n \n" for y in yer)
    return (out + f"trailer\n<</Size {len(nes) + 1}/Root 1 0 R>>\nstartxref\n{x}\n%%EOF").encode()


GENELGE = pdf(["GENELGE", "Konu: Deneme tedbirleri"] + [f"Kurumlar bu genelgede sayilan {i} numarali tedbiri gecikmeden uygulayacak ve raporlayacaktir." for i in range(12)])


def goruntu_pdf(satirlar, yazi=None):
    """Sayfasi goruntu olan PDF: genelge ve kararlarin cogu boyle yayimlanir."""
    im = Image.new("L", (1700, 700), 255)
    ciz = ImageDraw.Draw(im)
    for i, s in enumerate(satirlar):
        ciz.text((80, 60 + i * 80), s, fill=0, font=yazi or ImageFont.load_default(size=48))
    b = io.BytesIO()
    im.save(b, "PDF", resolution=200)
    return b.getvalue()


GORUNTU = goruntu_pdf(["MADDE 1 - Kurumlar listesi ektedir."])
SITE = [("300001", 23722, "DENEME ALANLAR YAPI YÖNETMELİĞİ", "KKY", YONETMELIK, "text/html"),
        ("300002", 34192, "DENEME SİCİLİ HAKKINDA TEBLİĞ", "TEBLIGLER", TEBLIG, "text/html"),
        ("300003", 9, "Deneme Tedbirleri ile İlgili", "CB_GENELGE", GENELGE, "application/pdf"),
        ("300004", 11638, "DENEME KARARI", "CB_KARAR", GORUNTU, "application/pdf"),
        ("300005", 46254, "ÖRNEK ÜNİVERSİTESİ DENEME ALANLAR YÖNETMELİĞİ", "UY", YONETMELIK, "text/html")]


def _k(s):
    return s.replace("İ", "i").replace("I", "ı").lower()


class Site:
    def __init__(self):
        self.aramalar, self.belgeler, self.hata = [], [], None

    def __call__(self, req: httpx.Request):
        d = json.loads(req.content)["data"]
        if req.url.path == "/mevzuat/searchDocuments":
            self.aramalar.append(d)
            if self.hata:
                return httpx.Response(self.hata, headers={"Retry-After": "30"})
            if d["pageSize"] > 20:
                return httpx.Response(200, json={"data": None, "metadata": {"FMTY": "ERROR", "FMTE": "hata"}})
            r = [s for s in SITE if s[3] in d["mevzuatTurList"] and _k(d.get("mevzuatAdi", "")) in _k(s[2]) and str(s[1]) == str(d.get("mevzuatNo", s[1]))]
            return httpx.Response(200, json={"data": {"mevzuatList": [
                {"mevzuatId": i, "mevzuatNo": n, "mevzuatAdi": ad, "mevzuatTur": {"name": t}, "mukerrer": 0, "resmiGazeteTarihi": "2017-07-03T11:39:00",
                 "resmiGazeteSayisi": "30113", "mevzuatTertip": 5} for i, n, ad, t, *_ in r], "total": len(r)}, "metadata": {"FMTY": "SUCCESS"}})
        self.belgeler.append(d["id"])
        s = next(x for x in SITE if x[0] == d["id"])
        return httpx.Response(200, json={"data": {"content": base64.b64encode(s[4]).decode(), "mimeType": s[5], "version": 1}, "metadata": {"FMTY": "SUCCESS"}})


K = MevzuatKaydi("777001", "9901", "DENEME YAPI KANUNU", "KANUN", False, "11.01.2011", "27836", "5", None)
T = dataclasses.replace(K, mevzuat_id="777002", no="20135150", ad="DENEME SİCİLİ TÜZÜĞÜ", tur="TUZUK")


@pytest.fixture
def site():
    return Site()


@pytest.fixture
def srv(settings, store, site):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    store.mevzuat_katalog_yaz("TUZUK", [T], toplam=1, tamam=True)
    return _sunucu(settings, store, site, _modelsiz)


def _modelsiz():
    raise ModelYok("testte model yok")


def _sunucu(settings, store, site, kodlayici):
    return create_server(settings, store=store, client=BedestenClient(settings, transport=httpx.MockTransport(site), sleep=_nosleep),
                         kodlayici=kodlayici)


# ------------------------------------------------------------------ link
@pytest.mark.parametrize("link", ["https://mevzuat.adalet.gov.tr/mevzuat/102735", "http://mevzuat.adalet.gov.tr/mevzuat/102735/", "mevzuat.adalet.gov.tr/mevzuat/102735",
                                  "https://www.mevzuat.adalet.gov.tr/mevzuat/102735?searchText=x#m1", " HTTPS://Mevzuat.Adalet.Gov.TR/mevzuat/102735 "])
def test_sitenin_mevzuat_linki_kimliktir(link):
    r = parse_mevzuat_ref(link)
    assert (r.tur, r.deger) == ("id", "102735")


@pytest.mark.parametrize("link", ["https://mevzuat.adalet.gov.tr/ictihat/1051142500", "https://mevzuat.adalet.gov.tr.kotu.com/mevzuat/1", "https://kotu.com/mevzuat.adalet.gov.tr/mevzuat/1",
                                  "https://mevzuat.adalet.gov.tr/mevzuat/", "https://mevzuat.adalet.gov.tr/mevzuat/../x", "https://a" + chr(64) + "mevzuat.adalet.gov.tr/mevzuat/1"])
def test_baska_link_reddedilir_ve_yankilanmaz(link):
    with pytest.raises(GecersizGirdi) as e:
        parse_mevzuat_ref(link)
    assert link not in str(e.value) and "kotu" not in str(e.value)


async def test_link_yapistirilinca_madde_gelir(srv, site):
    r = await call(srv, "mevzuat_getir", mevzuat="https://mevzuat.adalet.gov.tr/mevzuat/300001", madde="23")
    assert r["durum"] == "BULUNDU" and "5 metredir" in r["metin"] and r["kaynak_url"].endswith("/mevzuat/300001")


# ------------------------------------------------------------------ sitede arama
async def test_yonetmelik_adiyla_sitede_bulunur_ve_sonra_yerelden_gelir(srv, store, site):
    r = await call(srv, "mevzuat_ara", ifade="Deneme Alanlar Yapı Yönetmeliği")
    assert [(x["id"], x["tur"]) for x in r["sonuclar"]] == [("mevzuat:300001", "KKY")]
    assert r["site"]["durum"] == "arandi" and r["uyari_kodlari"] == [] and len(site.aramalar) == 1
    assert "UY" not in site.aramalar[0]["mevzuatTurList"]  # universite yonetmelikleri yalniz sorulunca
    r = await call(srv, "mevzuat_ara", ifade="Deneme Alanlar Yapı Yönetmeliği")
    assert r["sonuclar"][0]["id"] == "mevzuat:300001" and len(site.aramalar) == 1  # adi tam bilinen kayit icin yeniden gidilmez
    m = await call(srv, "mevzuat_getir", mevzuat="Deneme Alanlar Yapı Yönetmeliği", madde="23")
    assert m["durum"] == "BULUNDU" and m["mevzuat"]["tur"] == "KKY"


async def test_eksik_ya_da_sirasiz_yazilan_ad_da_bulunur(srv, site):
    r = await call(srv, "mevzuat_ara", ifade="deneme alan yapı yönetmelik")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300001"] and 1 < len(site.aramalar) <= 3
    r = await call(srv, "mevzuat_ara", ifade="yapı deneme yönetmeliği")
    assert "mevzuat:300001" in [x["id"] for x in r["sonuclar"]]


@pytest.mark.parametrize("ifade,beklenen", [
    ("ticaret sicili müdürlük tebliği", ["ticaret sicili", "müdürlük"]),  # canli 2026-12-26: tek sozcuk 20'den cok kayit getiriyor, ikili getirmiyor
    ("yapay zekâ genelgesi", ["yapay zekâ", "yapay"]),
    ("Tebligat Kanununun Uygulanmasına Dair Yönetmelik", ["Tebligat"]),
    ("Hakkında Tebliğ", []),
])
def test_yazildigi_gibi_bulunmazsa_once_yan_yana_iki_sozcuk_sorulur(ifade, beklenen):
    assert ma.sorgular(ifade) == [ifade, *beklenen]


async def test_tur_sozu_aramayi_o_ture_yoneltir(srv, site):
    r = await call(srv, "mevzuat_ara", ifade="deneme sicili tebliği")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300002"] and all(a["mevzuatTurList"] == ["TEBLIGLER"] for a in site.aramalar)
    r = await call(srv, "mevzuat_ara", ifade="Örnek Üniversitesi Deneme Alanlar Yönetmeliği")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300005"] and "UY" in site.aramalar[-1]["mevzuatTurList"]


YON = dataclasses.replace(K, mevzuat_id="300001", no="23722", ad="DENEME ALANLAR YAPI YÖNETMELİĞİ", tur="KKY")


async def test_listesi_alinmis_turde_eksik_yazilan_ad_yerelden_bulunur(srv, store, site):
    store.mevzuat_katalog_yaz("KKY", [YON], toplam=1, tamam=True)
    for tur in ("YONETMELIK", "CB_YONETMELIK"):
        store.mevzuat_katalog_yaz(tur, [], toplam=0, tamam=True)
    r = await call(srv, "mevzuat_ara", ifade="yapı alan deneme yönetmelik")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300001"] and "site" not in r and site.aramalar == []


async def test_liste_alindiktan_sonra_cikan_mevzuat_sitede_aranir(srv, store, site):
    store.mevzuat_katalog_yaz("TEBLIGLER", [dataclasses.replace(YON, mevzuat_id="300099", ad="BAŞKA TEBLİĞ", tur="TEBLIGLER")], toplam=1, tamam=True)
    r = await call(srv, "mevzuat_ara", ifade="Deneme Sicili Hakkında Tebliğ")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300002"] and r["site"]["durum"] == "arandi"


async def test_adinda_genelge_yazmayan_genelge_bulunur(srv):
    r = await call(srv, "mevzuat_ara", ifade="deneme tedbirleri genelgesi")  # canli 2026-12-26: genelge adlarinda "genelge" gecmez
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300003"]


async def test_kanun_aramasi_siteye_gitmez(srv, site):
    for q in ("deneme yapı kanunu", "9901", "Deneme Sicili Tüzüğü"):
        r = await call(srv, "mevzuat_ara", ifade=q)
        assert "site" not in r, q
    assert site.aramalar == []


async def test_numara_yerelde_yoksa_sitede_aranir(srv, site):
    r = await call(srv, "mevzuat_ara", ifade="23722")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300001"] and site.aramalar[0]["mevzuatNo"] == "23722"
    r = await call(srv, "mevzuat_ara", ifade="9", tur="CB_GENELGE")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:300003"]


async def test_bulunamayan_ad_yok_diye_sunulmaz(srv, site):
    r = await call(srv, "mevzuat_ara", ifade="hayali yönetmeliği")
    assert r["sonuclar"] == [] and any("resmi ad" in n.lower() for n in r["notlar"])


@pytest.mark.parametrize("kod", [429, 503])
async def test_site_yanit_vermezse_yerel_sonuc_doner_ve_soylenir(srv, site, kod):
    site.hata = kod
    r = await call(srv, "mevzuat_ara", ifade="deneme sicili")
    assert [x["id"] for x in r["sonuclar"]] == ["mevzuat:777002"]
    assert r["site"]["durum"] == "alinamadi" and "mevzuat_katalog_eksik" in r["uyari_kodlari"]
    assert kod != 429 or len(site.aramalar) == 1  # 429'dan sonra yeniden denenmez


async def test_sitede_bulunan_kayit_yerel_listeyi_eksik_gostermez(srv, site):
    await call(srv, "mevzuat_ara", ifade="Deneme Alanlar Yapı Yönetmeliği")
    r = await call(srv, "mevzuat_ara", ifade="deneme yapı kanunu")
    assert r["uyari_kodlari"] == [] and {d["tur"] for d in r["katalog"]} == {"KANUN", "TUZUK"}


# ------------------------------------------------------------------ belge bicimleri
def test_tablo_hucresindeki_teblig_maddelere_bolunur():
    metin, _ = mm.html_metne(TEBLIG)
    b = mm.maddelere_bol(metin)
    assert [(m.etiket.anahtar(), m.baslik) for m in b.maddeler] == [("ana:1", "Amaç"), ("ana:2", "Kuruluş")]
    assert "b) şubede." in b.maddeler[1].metin


def test_maddesi_gorunen_belgede_tablo_bicimi_degismez():
    ham = "<html><body><p>MADDE 1 – Çizelge:</p><table><tr><td><p>MADDE 5 – a</p></td><td><p>b</p></td></tr></table></body></html>".encode()
    assert mm.html_metne(ham)[0] == "MADDE 1 – Çizelge:\nMADDE 5 – a | b"


async def test_madde_verilmezse_icindekiler_doner(srv):
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300002")
    assert r["durum"] == "BULUNDU" and r["maddeler"] == ["1 Amaç", "2 Kuruluş"] and r["madde_sayisi"] == 2 and "metin" not in r
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300002", tarih="01.01.2020")
    assert r["hata"] == "gecersiz_girdi" and r["alanlar"] == ["madde"]


# ------------------------------------------------------------------ madde numarasi bilinmeden konuya gore (kullanici istegi 2026-12-26)
async def test_konu_yazilinca_yonetmeligin_ilgili_maddesi_bulunur(srv):
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300001", alinti="bahçe mesafeleri kaç metre olmalı")
    assert r["durum"] == "BULUNDU" and r["bulunan_maddeler"][0]["madde"] == "23" and "5 metredir" in r["bulunan_maddeler"][0]["parca"]
    assert "metin" not in r and "maddeler" not in r and any("numarasiyla" in n for n in r["notlar"])


async def test_alintinin_hangi_maddede_oldugu_bulunur(srv):
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300002", alinti="müdürlük odada kurulur")
    assert r["bulunan_maddeler"][0]["madde"] == "2" and r["bulunan_maddeler"][0]["aynen_geciyor"] is True


async def test_konu_belgede_yoksa_madde_uydurulmaz(srv):
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300002", alinti="kıdem tazminatı")
    assert r["durum"] == "YOK" and r["bulunan_maddeler"] == []


class EsAnlam:
    """'kapıcı' ile 'görevli' sozunu ayni eksene koyan sahte model."""
    kimlik, boyut, belge = "es@1", 2, 0

    def kodla(self, metinler, tur):
        np = pytest.importorskip("numpy")
        EsAnlam.belge += len(metinler) if tur == "belge" else 0
        return np.array([[1.0, 0.1] if "mesafe" in m or "uzaklık" in m else [0.1, 1.0] for m in metinler], np.float32)


async def test_kanunun_baska_sozle_anlattigi_konu_anlamla_bulunur(settings, store, site):
    store.mevzuat_katalog_yaz("KANUN", [K], toplam=1, tamam=True)
    srv, EsAnlam.belge = _sunucu(settings, store, site, EsAnlam), 0
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300001", alinti="yola uzaklık")
    assert r["durum"] == "BULUNDU" and r["bulunan_maddeler"][0]["madde"] == "23" and not r["bulunan_maddeler"][0]["aynen_geciyor"]
    assert "gecmiyor" in r["notlar"][0] and "baska mevzuatta" in r["notlar"][0]  # yalniz anlamdan gelen, kesin sonuc gibi sunulmaz
    n = EsAnlam.belge
    await call(srv, "mevzuat_getir", mevzuat="mevzuat:300001", alinti="parsele uzaklık")
    assert EsAnlam.belge == n  # ayni belgenin maddeleri yeniden okutulmaz


async def test_belgede_hic_gecmeyen_soz_soylenir(srv):
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300001", alinti="bahçe mesafesi emekli ikramiyesi")
    assert r["durum"] == "BULUNDU" and any("emekli, ikramiyesi" in n and "baska mevzuatta" in n and "olay=" in n for n in r["notlar"])
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300001", alinti="bahçe mesafeleri")
    assert r["durum"] == "BULUNDU" and not any("hic gecmeyen" in n for n in r["notlar"])


def test_kelime_ve_anlam_siralari_birlesir():
    b = mm.maddelere_bol("MADDE 1 - Bahçe duvarı.\nMADDE 2 - Bahçe mesafesi beş metredir.\nMADDE 3 - Yola uzaklık on metredir.")
    r = [x["madde"] for x in ma.maddelerde_ara(b.maddeler, "bahçe mesafesi", yakinlik=[0.1, 0.8, 0.9])]
    assert r[0] == "2" and set(r) == {"1", "2", "3"} and [x["madde"] for x in ma.maddelerde_ara(b.maddeler, "bahçe mesafesi")] == ["2"]


def test_belge_ici_arama_basligi_ve_seyrek_sozcugu_one_alir():
    b = mm.maddelere_bol("\n".join(["Genel hüküm", "MADDE 1 – (1) Kiracı ve kiraya veren kira sözleşmesinin tarafıdır.",
                                    "Kiracı", "MADDE 2 – (1) Kiracı kira bedelini öder.",
                                    "Tahliye taahhüdü", "MADDE 3 – (1) Kiracı boşaltmayı yazılı üstlenmişse kiraya veren icraya başvurabilir."]))
    r = ma.maddelerde_ara(b.maddeler, "kiracı tahliye taahhüdünü sonradan inkar etti")
    assert [x["madde"] for x in r][0] == "3"


async def test_maddesiz_pdf_genelgenin_metni_doner(srv):
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300003")
    assert r["durum"] == "BULUNDU" and r["maddeler"] == [] and "gecikmeden uygulayacak" in r["metin"] and r["belge"]["kodlama"] == "pdf"


async def test_okuyucu_yoksa_goruntu_pdf_okunamadi_denir(srv, monkeypatch):
    monkeypatch.setattr(goruntu_oku, "sayfalari_oku", lambda resimler: None)
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300004")
    assert r["durum"] == "BELIRSIZ" and "metin" not in r and r["kaynak_url"].endswith("/300004") and "goruntu" in r["aciklama"]
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300004", madde="1")
    assert r["durum"] == "BELIRSIZ" and "goruntu" in r["aciklama"]  # "madde yok" denmez


async def test_goruntuden_okunan_metin_uyarili_gelir_ve_tek_basina_teyit_sayilmaz(srv, monkeypatch):
    monkeypatch.setattr(goruntu_oku, "sayfalari_oku", lambda resimler: ["MADDE 1 - Kurumlar listesi ektedir ve uygulanir."] * len(resimler))
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300004", madde="1", alinti="Kurumlar listesi ektedir ve uygulanir")
    assert "Kurumlar listesi" in r["metin"] and "mevzuat_goruntuden_okundu" in r["uyari_kodlari"]
    assert r["alinti_durumu"] == "birebir" and r["sonuc"] == "KISMI" and "görüntü" in r["kanit"]
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300004", madde="1", alinti="Kurumlar listesi yayimlanmistir ve kesindir")
    assert r["sonuc"] == "BELIRSIZ"  # harf hatasi olabilecek metinde "alinti yok" da kesin degildir
    r = await call(srv, "mevzuat_getir", mevzuat="mevzuat:300004")
    assert "mevzuat_goruntuden_okundu" in r["uyari_kodlari"] and any("karsilastirin" in n for n in r["notlar"])


async def test_metni_olan_belgenin_goruntu_sayfasi_sessizce_atlanmaz(srv, monkeypatch):
    from pypdfium2 import PdfDocument
    monkeypatch.setattr(goruntu_oku, "sayfalari_oku", lambda resimler: None)
    a, b, c = PdfDocument(GENELGE), PdfDocument(GORUNTU), io.BytesIO()
    a.import_pages(b)
    a.save(c)
    o = goruntu_oku.pdf_oku(c.getvalue())
    assert "gecikmeden" in o.metin and (o.goruntuden, o.okunamayan) == (0, 1)


ARIAL = Path("C:/Windows/Fonts/arial.ttf")


@pytest.mark.skipif(not (goruntu_oku.okuyucu_var() and ARIAL.exists()), reason="Windows'un Turkce yazi okuyucusu bu bilgisayarda yok")
def test_windows_okuyucusu_turkce_metni_okur():
    satirlar = ["GENELGE", "Kamu kurumlarının güvenliği için gereken tedbirler", "gecikmeden alınacak ve bildirilecektir."]
    o = goruntu_oku.pdf_oku(goruntu_pdf(satirlar, ImageFont.truetype(str(ARIAL), 48)))
    assert o.goruntuden == 1 and "güvenliği için gereken tedbirler" in o.metin and "alınacak ve bildirilecektir" in o.metin
