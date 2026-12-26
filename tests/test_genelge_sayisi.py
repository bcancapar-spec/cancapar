"""Genelgeyi sayisiyla bulma ("2026/9 sayili genelge"). Sitenin listesinde yalniz sira sayisi (9) durur, yil yazmaz; yil metnin basindaki
sayidan sinanir. Canli bulgu 2026-12-26: "genelge 2026/9" aramasi bos donuyordu, oysa kayit yerel listedeydi."""
import pytest

import tests.test_mevzuat_sitesi as ms
from hukuk_mcp import mevzuat_arama as ma
from tests.test_mevzuat_araclari import call
from tests.test_mevzuat_sitesi import pdf, site, srv  # noqa: F401


def genelge(sayi):
    return pdf(["GENELGE", sayi, "Konu: Deneme plani"] + [f"Kurumlar bu genelgede sayilan {i} numarali isi gecikmeden yapacak ve raporlayacaktir." for i in range(12)])


@pytest.fixture
def genelgeler(monkeypatch):
    monkeypatch.setattr(ms, "SITE", [
        ("310009", 9, "Deneme Planı ile İlgili", "CB_GENELGE", genelge("2026/9"), "application/pdf"),
        ("310007", 7, "Eski Deneme ile İlgili", "CB_GENELGE", genelge("2022/7"), "application/pdf"),
        ("310013", 13, "2018/7 Sayılı Genelge ile İlgili", "CB_GENELGE", genelge("2019/13"), "application/pdf"),
        ("310005", 5, "Sayısı Okunamayan ile İlgili", "CB_GENELGE", genelge("sayi yok"), "application/pdf")])


@pytest.mark.parametrize("ifade", ["genelge 2026/9", "2026/9 sayılı genelge", "2026/9 sayılı Cumhurbaşkanlığı Genelgesi", "2026 / 9 nolu genelge", "GENELGE NO: 2026/9"])
def test_sayi_yazimlari(ifade):
    assert ma.genelge_sayisi(ifade) == ("2026", "9")


@pytest.mark.parametrize("ifade", ["2026/9", "SGK 2020/20 sayılı genelgesi", "2026/9 sayılı tebliğ", "yapay zeka genelgesi", "2022/7 ve 2026/9 sayılı genelgeler", "31/2026 genelge"])
def test_baska_kurumun_ya_da_belirsiz_ifade_genelge_sayisi_sayilmaz(ifade):
    assert ma.genelge_sayisi(ifade) is None


@pytest.mark.parametrize("metin, sayi", [("GENELGE\nsayı : 33344\nGENELGE\n2026/9\nYapay", "2026/9"), ("Resmî Gazete\nGENELGE 2022/15\n", "2022/15"),
                                         ("GENELGE\n2021/18 sayılı Genelge ile yürürlüğe konulan", ""), ("GENELGE\n" + "x\n" * 900 + "2026/9\n", "")])
def test_metnin_kendi_sayisi(metin, sayi):
    assert ma.genelge_basligi(metin) == sayi


async def test_arama_kaydi_bulur_ve_yilin_listede_yazmadigini_soyler(srv, genelgeler):
    r = await call(srv, "mevzuat_ara", ifade="genelge 2026/9")
    assert [s["id"] for s in r["sonuclar"]] == ["mevzuat:310009"]
    assert any("yili" in n and "2026/9" in n for n in r["notlar"])


async def test_metni_okunmus_genelge_sayisiyla_sinanir(srv, genelgeler):
    await call(srv, "mevzuat_getir", mevzuat="mevzuat:310009")
    r = await call(srv, "mevzuat_ara", ifade="genelge 2026/9")
    assert r["sonuclar"][0]["genelge_sayisi"] == "2026/9" and not any("yili" in n for n in r["notlar"])
    await call(srv, "mevzuat_getir", mevzuat="mevzuat:310007")
    r = await call(srv, "mevzuat_ara", ifade="genelge 2026/7")
    assert r["sonuclar"] == [] and any("2022/7" in n for n in r["notlar"])  # baska yilin genelgesi sonuc diye sunulmaz


async def test_getir_sayiyi_metinden_sinar(srv, genelgeler):
    r = await call(srv, "mevzuat_getir", mevzuat="2026/9 sayılı genelge")
    assert r["durum"] == "BULUNDU" and r["mevzuat"]["id"] == "mevzuat:310009" and "2026/9" in r["metin"]


async def test_getir_baska_yilin_genelgesini_vermez(srv, genelgeler):
    r = await call(srv, "mevzuat_getir", mevzuat="genelge 2026/7")
    assert r["hata"] == "bulunamadi" and "2022/7" in r["mesaj"]


async def test_getir_sayisi_okunamayan_metinde_secimi_birakir(srv, genelgeler):
    r = await call(srv, "mevzuat_getir", mevzuat="genelge 2026/5")
    assert r["durum"] == "BELIRSIZ" and "metin" not in r and "310005" in str(r)


async def test_getir_olmayan_sayi(srv, genelgeler):
    r = await call(srv, "mevzuat_getir", mevzuat="genelge 2026/88")
    assert r["hata"] == "bulunamadi" and "Cumhurbaskanligi" in r["mesaj"]  # bakanlik ve kurum genelgeleri bu kaynakta yok


async def test_adinda_baska_genelge_sayisi_gecen_kayit_da_gosterilir(srv, store, genelgeler):
    store.mevzuat_kayit_ekle([ms.MevzuatKaydi("310013", "13", "2018/7 Sayılı Genelge ile İlgili", "CB_GENELGE", False, None, "31284", "5", None)])  # paketle gelen liste
    r = await call(srv, "mevzuat_ara", ifade="2018/7 sayılı genelge")
    assert "mevzuat:310013" in [s["id"] for s in r["sonuclar"]]
