"""Programla gelen veriler: resmi mevzuat listesi ve arsiv-resmi site karsilastirmasi. Yeni kurulumda ilk aciliste yerine konur;
kullanicinin kendi aldigi liste ve kendi yaptigi karsilastirma ezilmez."""
import json

from hukuk_mcp import yerlesik
from hukuk_mcp.config import Settings
from hukuk_mcp.sources.mevzuat import MevzuatKaydi
from hukuk_mcp.store import Store
from hukuk_mcp.veriseti import KOPRU_ESIGI, SABIT_COMMIT


def test_bos_kurulumda_liste_gelir_ve_kanunlar_adiyla_bulunur(tmp_path):
    ayar = Settings(home=tmp_path)
    store = Store(ayar.db_path)
    yerlesik.yerlestir(ayar, store)
    d = store.mevzuat_katalog_durum("KANUN")
    assert d["tamam"] and d["kayit"] > 900
    assert store.mevzuat_no_bul("6098", "KANUN")[0]["ad"] == "TÜRK BORÇLAR KANUNU"
    assert store.mevzuat_no_bul("818", "MULGA")  # yururlukten kalkmis kanunlar da listede
    assert store.mevzuat_katalog_durum("KHK")["tamam"]
    assert d["guncelleme"].startswith("2026-12-")  # listenin alindigi gun; kurulum gunu degil


def test_kullanicinin_kendi_listesi_ezilmez(tmp_path):
    ayar = Settings(home=tmp_path)
    store = Store(ayar.db_path)
    k = MevzuatKaydi(mevzuat_id="103273", no="6098", ad="YENI AD", tur="KANUN", mukerrer=False, rg_tarihi=None, rg_sayisi=None, tertip=None,
                     guncelleme=None)
    store.mevzuat_katalog_yaz("KANUN", [k], toplam=1, tamam=True)
    yerlesik.yerlestir(ayar, store)
    assert store.mevzuat_no_bul("6098", "KANUN")[0]["ad"] == "YENI AD"
    assert store.mevzuat_katalog_durum("KANUN")["toplam"] == 1
    assert store.mevzuat_katalog_durum("KHK")["tamam"]  # hic alinmamis tur yine gelir


def test_ikinci_acilis_bir_sey_yazmaz(tmp_path):
    ayar = Settings(home=tmp_path)
    store = Store(ayar.db_path)
    assert yerlesik.yerlestir(ayar, store) > 1500
    assert yerlesik.yerlestir(ayar, store) == 0


def test_karsilastirma_raporu_yoksa_konur_varsa_kalir(tmp_path):
    ayar = Settings(home=tmp_path)
    store = Store(ayar.db_path)
    yerlesik.yerlestir(ayar, store)
    r = json.loads(ayar.kopru_path.read_text(encoding="utf-8"))
    assert r["commit"] == SABIT_COMMIT and r["gecti"] is True and r["kimlik_kanitli"] == r["n"] >= KOPRU_ESIGI
    ayar.kopru_path.write_text("{}", encoding="utf-8")
    yerlesik.yerlestir(ayar, store)
    assert ayar.kopru_path.read_text(encoding="utf-8") == "{}"


def test_arsiv_klasoru_ayar_verilmeden_bulunur(tmp_path, monkeypatch):
    monkeypatch.setenv("HUKUK_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("HUKUK_VERISETI_DIR", raising=False)
    assert Settings.from_env().veriseti_dir == tmp_path / "veriseti"
    monkeypatch.setenv("HUKUK_VERISETI_DIR", str(tmp_path / "baska"))
    assert Settings.from_env().veriseti_dir == tmp_path / "baska"


def test_genelge_ve_kurum_yonetmeligi_adlari_da_gelir_eksik_teblig_listesi_tam_sayilmaz(tmp_path):
    ayar = Settings(home=tmp_path)
    store = Store(ayar.db_path)
    yerlesik.yerlestir(ayar, store)
    assert store.mevzuat_katalog_durum("CB_GENELGE")["tamam"] and store.mevzuat_katalog_durum("KKY")["kayit"] > 4000
    assert not (store.mevzuat_katalog_durum("TEBLIGLER") or {}).get("tamam")
