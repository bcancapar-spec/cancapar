"""Avukat kanunu numarasiyla degil adiyla ya da kisaltmasiyla yazar: "TMK", "Turk Medeni Kanunu", "657 sayili Kanun"."""
import pytest

from hukuk_mcp.errors import GecersizGirdi
from hukuk_mcp.ids import KISALTMALAR, parse_mevzuat_ref
from hukuk_mcp.server import create_server

from tests.test_mevzuat_araclari import MevzuatKaydi, call

KATALOG = [("1", "4721", "TÜRK MEDENİ KANUNU", "KANUN"), ("2", "4721", "TÜRK MEDENİ KANUNUN YÜRÜRLÜKTEN KALDIRILMIŞ HÜKÜMLERİ", "MULGA"),
           ("3", "657", "DEVLET MEMURLARI KANUNU", "KANUN"), ("4", "657", "HARİTA GENEL MÜDÜRLÜĞÜ İLE İLGİLİ BAZI DÜZENLEMELER HAKKINDA KANUN", "KANUN"),
           ("5", "4857", "İŞ KANUNU", "KANUN"), ("6", "1475", "İŞ KANUNU", "KANUN"), ("7", "6098", "TÜRK BORÇLAR KANUNU", "KANUN"),
           ("8", "818", "BORÇLAR KANUNUNUN YÜRÜRLÜKTEN KALDIRILMIŞ HÜKÜMLERİ", "MULGA"), ("9", "193", "GELİR VERGİSİ KANUNU (GVK)", "KANUN"),
           ("10", "6502", "TÜKETİCİNİN KORUNMASI HAKKINDA KANUN", "KANUN"), ("11", "4077", "TÜKETİCİNİN KORUNMASI HAKKINDA KANUN", "MULGA"),
           ("12", "765", "TÜRK CEZA KANUNUNUN YÜRÜRLÜKTEN KALDIRILMIŞ HÜKÜMLERİ", "MULGA"), ("13", "375", "MEMUR AYLIKLARI HAKKINDA KHK", "KHK"),
           ("14", "556", "MARKALARIN KORUNMASI HAKKINDA KANUN HÜKMÜNDE KARARNAME", "MULGA_KHK")]


@pytest.fixture
def srv(settings, store):
    for tur in ("KANUN", "KHK", "MULGA", "MULGA_KHK"):
        k = [MevzuatKaydi(mid, no, ad, t, False, None, None, "5", None) for mid, no, ad, t in KATALOG if t == tur]
        store.mevzuat_katalog_yaz(tur, k, toplam=len(k), tamam=True)
    for mid, _, ad, _ in KATALOG:
        store.mevzuat_doc_kaydet(mid, f"<html><body><p>{ad}</p><p>Madde 2 – Metin {mid}.</p></body></html>".encode(), "utf-8")
    return create_server(settings, store=store)


async def _bul(srv, ad):
    d = await call(srv, "mevzuat_getir", mevzuat=ad, madde="2")
    return d.get("metin") and d["metin"].split("Metin ")[1].rstrip("."), d


@pytest.mark.parametrize("ad,mid", [
    ("TMK", "1"), ("tmk", "1"), ("Türk Medeni Kanunu", "1"), ("TÜRK MEDENÎ KANUNU", "1"), ("DMK", "3"), ("Devlet Memurları Kanunu", "3"),
    ("4721 sayılı Kanun", "1"), ("4721 sayılı Türk Medeni Kanunu", "1"), ("657 sayılı Devlet Memurları Kanunu", "3"), ("GVK", "9"),
    ("4721 sayılı Medeni Kanun", "1"), ("T.B.K.", "7"), ("TKHK", "10"), ("Tüketicinin Korunması Hakkında Kanun", "10"), ("4857 s. İş Kanunu", "5")])
async def test_ad_ya_da_kisaltma_tek_kanunu_gosteriyorsa_madde_gelir(srv, ad, mid):
    metin, d = await _bul(srv, ad)
    assert metin == mid, d


@pytest.mark.parametrize("ad,nolar", [("İş Kanunu", {"4857", "1475"}), ("Borçlar Kanunu", {"6098", "818"}), ("BK", {"6098", "818"}),
                                      ("657", {"657"}), ("Tüketicinin Korunması", {"6502", "4077"})])
async def test_ad_birden_cok_kanuna_uyuyorsa_secim_avukata_kalir(srv, ad, nolar):
    _, d = await _bul(srv, ad)
    assert d["durum"] == "BELIRSIZ" and {a["mevzuat_no"] for a in d["adaylar"]} == nolar


# canli deneme 2026-12-24: numarasi ve adi dogru yazilan eski kanun, tek kayit varken BELIRSIZ donuyordu
@pytest.mark.parametrize("ad,mid", [
    ("818 sayılı Borçlar Kanunu", "8"), ("mülga 818 sayılı Borçlar Kanunu", "8"), ("765 sayılı TCK", "12"), ("765 sayılı Türk Ceza Kanunu", "12"),
    ("Kanun 818", "8"), ("818 sayılı mülga Kanun", "8"), ("mülga 765 sayılı TCK", "12"),
    ("556 sayılı KHK", "14"), ("KHK 556", "14"), ("Mülga KHK 556", "14"), ("556 sayılı mülga KHK", "14"), ("KHK 375", "13")])
async def test_yururlukten_kalkmis_mevzuat_yazildigi_gibi_bulunur(srv, ad, mid):
    metin, d = await _bul(srv, ad)
    assert metin == mid and (mid == "13" or any("yururlukten kaldirilmis" in n for n in d["notlar"])), d


@pytest.mark.parametrize("ad,beklenen", [
    ("Mülga 556", [("556", "MULGA_KHK")]), ("mülga Borçlar Kanunu", [("818", "MULGA")])])
async def test_mulga_yaziminda_tur_ya_da_numara_eksikse_aday_gosterilir(srv, ad, beklenen):
    _, d = await _bul(srv, ad)
    assert d["durum"] == "BELIRSIZ" and [(a["mevzuat_no"], a["tur"]) for a in d["adaylar"]] == beklenen


@pytest.mark.parametrize("ad", ["KHK 818", "818 sayılı KHK", "Kanun 556", "mülga 375 sayılı KHK"])
async def test_yazilan_tur_baska_turle_karsilanmaz(srv, ad):
    _, d = await _bul(srv, ad)
    assert d.get("hata") == "bulunamadi", d


async def test_numara_ile_ad_ayni_kanunu_gostermiyorsa_reddedilir(srv):
    _, d = await _bul(srv, "6098 sayılı Türk Medeni Kanunu")
    assert d["hata"] == "gecersiz_girdi" and "ayni" in d["mesaj"]


async def test_katalog_kurulmadiysa_ad_yok_denmez(settings, store):
    d = await call(create_server(settings, store=store), "mevzuat_getir", mevzuat="TBK", madde="1")
    assert d["hata"] == "kaynak_kapali"


async def test_bilinmeyen_ad_tahmin_edilmez(srv):
    _, d = await _bul(srv, "Uzay Kanunu")
    assert d["hata"] == "bulunamadi"


@pytest.mark.parametrize("ifade,ilk", [("TMK", "4721"), ("T.B.K.", "6098"), ("DMK", "657"), ("4721 sayılı Kanun", "4721"), ("medeni", "4721")])
async def test_mevzuat_ara_kisaltmayi_ve_sayili_yazimini_anlar(srv, ifade, ilk):
    d = await call(srv, "mevzuat_ara", ifade=ifade)
    assert d["sonuclar"][0]["mevzuat_no"] == ilk


def test_kisaltmalar_resmi_ada_cevrilir():
    assert parse_mevzuat_ref("İYUK").deger == "idari yargilama usulu kanunu" and parse_mevzuat_ref("i.i.k.").deger == "icra ve iflas kanunu"
    assert all(v == v.lower() and v.isascii() for v in KISALTMALAR.values())
    with pytest.raises(GecersizGirdi) as e:
        parse_mevzuat_ref("TBK 344")
    assert "madde" in str(e.value)
