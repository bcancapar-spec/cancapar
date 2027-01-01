"""Karar arsivinin tek islemle kurulmasi: on kosullar, adim sirasi, kaldigi yerden surme, durum bildirimi. Ag yok, buyuk dosya yok."""
import json
import os
import sqlite3
import subprocess
import sys
import time
from concurrent.futures.process import BrokenProcessPool

import httpx
import pytest

from hukuk_mcp import arsiv_kur as ak
from hukuk_mcp.config import Settings
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.store import Store
from tests.test_faz1b import _nosleep, call


@pytest.fixture
def ayar(tmp_path):
    return Settings(home=tmp_path, veriseti_dir=tmp_path / "veriseti")


@pytest.fixture
def genis(monkeypatch):
    monkeypatch.setattr(ak, "toplam_bellek_gb", lambda: 16.0)
    monkeypatch.setattr(ak, "bos_disk_gb", lambda p: 500.0)


def _adimlar(iz, hazir=(), bozuk=None):
    def yap(ad):
        def f(log):
            iz.append(ad)
            log("3/12 grup, 5 karar, 1 sn")
            if ad == bozuk:
                raise ak.ArsivHatasi("Disk doldu.")
        return f
    return [ak.Adim(ad, ad.upper(), (lambda ad=ad: ad in hazir or ad in iz), yap(ad)) for ad in ("indirme", "kunye", "kelime")]


def test_adimlar_sirayla_yurur_hazir_olan_atlanir(ayar, genis):
    iz = []
    assert ak.calistir(ayar, adimlar=_adimlar(iz, hazir=("kunye",)), log=lambda m: None) == 0
    assert iz == ["indirme", "kelime"]
    d = ak.durum(ayar)
    assert d["durum"] == "bitti" and d["yuzde"] == 100 and d["bitis"]


def test_hata_kullaniciya_yazilir_ve_ikinci_kosu_kaldigi_yerden_surer(ayar, genis):
    iz = []
    assert ak.calistir(ayar, adimlar=_adimlar(iz, bozuk="kunye"), log=lambda m: None) == 1
    d = ak.durum(ayar)
    assert d["durum"] == "durdu" and "Disk doldu." in d["aciklama"] and d["adim"] == "2/3"
    iz.remove("kunye")
    assert ak.calistir(ayar, adimlar=_adimlar(iz), log=lambda m: None) == 0
    assert iz == ["indirme", "kunye", "kelime"]


def test_adim_isini_bitirmeden_donerse_bitti_denmez(ayar, genis):
    a = ak.Adim("kunye", "Kunye", lambda: False, lambda log: None)
    assert ak.calistir(ayar, adimlar=[a], log=lambda m: None) == 1
    assert ak.durum(ayar)["durum"] == "durdu"


def test_beklenmeyen_hata_da_durum_dosyasina_duser(ayar, genis):
    def patla(log):
        raise KeyError("x")
    assert ak.calistir(ayar, adimlar=[ak.Adim("k", "K", lambda: False, patla)], log=lambda m: None) == 1
    assert "Beklenmeyen hata (KeyError)" in ak.durum(ayar)["aciklama"]


@pytest.mark.parametrize("bellek, disk, soz", [(7.9, 500.0, "bellek"), (16.0, 12.0, "disk")])
def test_yetersiz_bilgisayarda_baslamaz(ayar, monkeypatch, bellek, disk, soz):
    monkeypatch.setattr(ak, "toplam_bellek_gb", lambda: bellek)
    monkeypatch.setattr(ak, "bos_disk_gb", lambda p: disk)
    baslatilan = []
    d = ak.baslat(ayar, ac=lambda a: baslatilan.append(a))
    assert d["durum"] == "baslamadi" and soz in d["aciklama"].lower() and not baslatilan


def test_inen_dosya_disk_ihtiyacindan_dusulur(ayar):
    tam = ak.gereken_disk_gb(ayar)
    (ayar.veriseti_dir).mkdir()
    (ayar.veriseti_dir / "a.parquet").write_bytes(b"x" * 1_000_000)
    assert tam - ak.gereken_disk_gb(ayar) == pytest.approx(0.001, abs=1e-6)


def test_ayni_anda_iki_kurulum_calismaz(ayar, genis):
    with ak.Kilit(ayar) as k:
        assert k.alindi
        ak.durum_yaz(ayar, durum="suruyor", adim="1/6", yapilan="Indiriliyor", yuzde=4)
        baslatilan = []
        d = ak.baslat(ayar, ac=lambda a: baslatilan.append(a))
        assert d["durum"] == "suruyor" and d["yuzde"] == 4 and not baslatilan
        assert ak.calistir(ayar, adimlar=[], log=lambda m: None) == 2
    assert ak.Kilit(ayar).__enter__().alindi


def _eskit(ayar):
    p = ak.durum_yolu(ayar)
    d = json.loads(p.read_text(encoding="utf-8"))
    d["epoch"] -= 3600
    p.write_text(json.dumps(d), encoding="utf-8")


def test_yarida_kalan_kurulum_sunucu_acilinca_surer(ayar, genis):
    baslatilan = []
    ak.surdur(ayar, ac=lambda a: baslatilan.append(a))
    assert baslatilan == []  # hic istenmemis kurulum kendiliginden baslamaz
    ak.durum_yaz(ayar, durum="suruyor", adim="1/6", yapilan="Indiriliyor", yuzde=4)
    _eskit(ayar)
    assert ak.durum(ayar)["durum"] == "yarim"
    ak.surdur(ayar, ac=lambda a: baslatilan.append(a))
    assert baslatilan == [ayar]
    ak.durum_yaz(ayar, durum="durdu", adim="1/6", yapilan="Indiriliyor", yuzde=4, sebep="Site 429 verdi.")
    _eskit(ayar)
    ak.surdur(ayar, ac=lambda a: baslatilan.append(a))
    assert len(baslatilan) == 1  # sitenin ya da kullanicinin durdurdugu is kendiliginden yeniden baslamaz


def test_ayni_adimda_surekli_kesilen_kurulum_birakilir(ayar, genis):
    baslatilan = []
    for _ in range(ak.AZAMI_SURDURME + 3):
        ak.durum_yaz(ayar, durum="suruyor", adim="3/6", yapilan="Kelime dizini", yuzde=10)
        _eskit(ayar)
        ak.surdur(ayar, ac=lambda a: baslatilan.append(a))
    assert len(baslatilan) == ak.AZAMI_SURDURME
    assert ak.durum(ayar)["durum"] == "durdu"


def test_baglanti_kopunca_beklenip_surer_engelde_durur(tmp_path):
    veri = b"parca" * 1000
    import hashlib
    m = {"model": "a/b", "commit": "c", "dosyalar": [{"path": "onnx/m.bin", "size": len(veri), "sha256": hashlib.sha256(veri).hexdigest()}]}
    cevaplar = [httpx.ConnectError("kopuk"), httpx.ReadTimeout("gec"), 200]
    istekler, beklenen = [], []

    def isle(req):
        istekler.append(str(req.url))
        c = cevaplar.pop(0)
        if isinstance(c, Exception):
            raise c
        return httpx.Response(c, content=veri if c == 200 else b"")

    def istemci():
        return httpx.Client(transport=httpx.MockTransport(isle))
    ak.dosyalari_indir(m, tmp_path, log=lambda m: None, istemci=istemci, bekle=beklenen.append)
    assert (tmp_path / "onnx" / "m.bin").read_bytes() == veri and len(beklenen) == 2
    assert istekler[0] == "https://huggingface.co/a/b/resolve/c/onnx/m.bin"
    (tmp_path / "onnx" / "m.bin").unlink()
    cevaplar[:] = [429, 200]
    with pytest.raises(ak.ArsivHatasi, match="429"):
        ak.dosyalari_indir(m, tmp_path, log=lambda m: None, istemci=istemci, bekle=beklenen.append)
    assert cevaplar == [200]  # engelden sonra istek gitmez


def test_yarim_parca_indirme_bitti_sayilmaz(tmp_path):
    m = {"dosyalar": [{"path": "a.bin", "size": 4}]}
    (tmp_path / "a.bin.part").write_bytes(b"1234")
    assert not ak._yerinde(m, tmp_path) and ak._indirme_yuzdesi(m, tmp_path) == 100
    (tmp_path / "a.bin.part").rename(tmp_path / "a.bin")
    assert ak._yerinde(m, tmp_path)


def test_her_sey_hazirsa_surec_acilmaz(ayar, genis, monkeypatch):
    monkeypatch.setattr(ak, "adimlari", lambda a: _adimlar([], hazir=("indirme", "kunye", "kelime")))
    baslatilan = []
    assert ak.baslat(ayar, ac=lambda a: baslatilan.append(a))["durum"] == "bitti" and not baslatilan


def test_temel_kanun_adimi_eksigi_sayar(ayar):
    from hukuk_mcp import yerlesik
    from hukuk_mcp.mevzuat_besle import CEKIRDEK_LISTE, liste_oku, sirala
    st = Store(ayar.db_path)
    yerlesik.yerlestir(ayar, st)
    hedef, yok = sirala(st, liste_oku(CEKIRDEK_LISTE))
    assert len(hedef) > 180 and not yok and not ak._kanunlar_hazir(ayar)
    for k in hedef[ak.EKSIK_KANUN:]:
        st.mevzuat_doc_kaydet(k["mevzuat_id"], b"<p>MADDE 1 - Deneme</p>", "utf-8")
    st.close()
    assert ak._kanunlar_hazir(ayar)


def test_isci_sayisi_kucuk_bilgisayari_bogmaz():
    assert ak.isci_sayisi(10, cekirdek=4, bellek_gb=16) == 2
    assert ak.isci_sayisi(10, cekirdek=22, bellek_gb=32) == 10
    assert ak.isci_sayisi(10, cekirdek=16, bellek_gb=12) == 4
    assert ak.isci_sayisi(4, cekirdek=1, bellek_gb=None) == 1


def test_alt_surec_gercekten_baslar_ve_durum_yazar(ayar, monkeypatch):
    """Ayri surec, sunucunun yorumlayicisiyla ve sunucunun klasoruyle calisir; on kosul tutmuyorsa sebebini yazar."""
    monkeypatch.setenv("HUKUK_ARSIV_EN_AZ_BELLEK_GB", "100000")
    ak.surec_ac(ayar)
    bitis = time.monotonic() + 60
    while time.monotonic() < bitis and (ak.oku(ayar) or {}).get("durum") != "durdu":
        time.sleep(0.2)
    assert "bellek" in ak.durum(ayar)["aciklama"].lower()


def test_uygulama_kapaninca_surmeyecekse_oyle_yazar(ayar, genis):
    assert "Uygulama kapatılabilir" in ak.baslat(ayar, ac=lambda a: True)["aciklama"]
    ak.durum_yolu(ayar).unlink()
    assert "Uygulama açık kaldıkça" in ak.baslat(ayar, ac=lambda a: False)["aciklama"]


def test_surec_acilamazsa_hata_degil_aciklama_doner(ayar, genis):
    def ac(a):
        raise OSError("yok")
    assert ak.baslat(ayar, ac=ac)["durum"] == "baslamadi"


_IS_NESNESI = """
import ctypes, sys
from ctypes import wintypes as w
from hukuk_mcp import arsiv_kur as ak
k = ctypes.windll.kernel32
k.CreateJobObjectW.restype = w.HANDLE
k.GetCurrentProcess.restype = w.HANDLE
bilgi = ctypes.create_string_buffer(144)
ctypes.c_uint32.from_buffer(bilgi, 16).value = int(sys.argv[1], 16)
i = k.CreateJobObjectW(None, None)
assert k.SetInformationJobObject(w.HANDLE(i), 9, bilgi, 144) and k.AssignProcessToJobObject(w.HANDLE(i), w.HANDLE(k.GetCurrentProcess()))
print(ak._kapaninca_biter(), flush=True)
"""


@pytest.mark.skipif(os.name != "nt", reason="Windows is nesnesi")
@pytest.mark.parametrize("bayrak, beklenen", [("2000", "True"), ("0", "False")])
def test_surec_sahibiyle_kapanacagini_kendisi_olcer(bayrak, beklenen):
    r = subprocess.run([sys.executable, "-c", _IS_NESNESI, bayrak], capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == beklenen, r.stderr


@pytest.mark.parametrize("biter, soz", [(True, "Uygulama açık kaldıkça"), (False, "Uygulama kapatılabilir")])
def test_kurulum_uygulamayla_kapanacaksa_oyle_yazar(ayar, genis, monkeypatch, biter, soz):
    monkeypatch.setenv("HUKUK_ARSIV_BAGLI", "")  # testten sonra eski haline doner
    monkeypatch.setattr(ak, "_kapaninca_biter", lambda: biter)
    gorulen = []
    adim = ak.Adim("k", "Kelime", lambda: bool(gorulen), lambda log: gorulen.append(ak.durum(ayar)["aciklama"]))
    monkeypatch.setattr(ak, "adimlari", lambda a: [adim])
    assert ak.calistir(ayar, log=lambda m: None) == 0
    assert soz in gorulen[0]


# ------------------------------------------------------------------ kesinti ve onarim (bagimsiz inceleme, 24.12.2026)
def _tek(yap):
    return [ak.Adim("k", "Kelime", lambda: False, yap)]


def _kir(e):
    def yap(log):
        raise e
    return yap


@pytest.mark.parametrize("hata, soz", [(ak.GeciciHata("İnternet bağlantısı kurulamadı."), "İnternet"), (BrokenProcessPool("terminated abruptly"), "beklenmedik")])
def test_gecici_kesinti_sonraki_acilista_kendiliginden_surer(ayar, genis, hata, soz):
    assert ak.calistir(ayar, adimlar=_tek(_kir(hata)), log=lambda m: None) == 1
    d = ak.durum(ayar)
    assert d["durum"] == "yarim" and soz in d["aciklama"] and "abruptly" not in d["aciklama"] and "sonraki açılışında" in d["aciklama"]
    baslatilan = []
    ak.surdur(ayar, ac=lambda a: baslatilan.append(a))
    assert baslatilan == [ayar]


@pytest.mark.parametrize("kod, sinif", [(503, "GeciciHata"), (500, "GeciciHata"), (403, "ArsivHatasi"), (429, "ArsivHatasi"), (404, "ArsivHatasi")])
def test_sunucu_arizasinda_istek_yinelenmez_ama_is_yarim_kalir(tmp_path, kod, sinif):
    m = {"model": "a/b", "commit": "c", "dosyalar": [{"path": "m.bin", "size": 5, "sha256": "0" * 64}]}
    istekler = []

    def isle(req):
        istekler.append(1)
        return httpx.Response(kod)
    with pytest.raises(ak.ArsivHatasi, match=str(kod)) as e:
        ak.dosyalari_indir(m, tmp_path, log=lambda m: None, istemci=lambda: httpx.Client(transport=httpx.MockTransport(isle)), bekle=lambda s: None)
    assert type(e.value).__name__ == sinif and len(istekler) == 1


def test_guvenlik_sertifikasi_hatasi_internet_yok_diye_yazilmaz(tmp_path):
    m = {"model": "a/b", "commit": "c", "dosyalar": [{"path": "m.bin", "size": 5, "sha256": "0" * 64}]}

    def isle(req):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")
    with pytest.raises(ak.ArsivHatasi, match="sertifika"):
        ak.dosyalari_indir(m, tmp_path, log=lambda m: None, istemci=lambda: httpx.Client(transport=httpx.MockTransport(isle)), bekle=lambda s: None)


def test_ilerleyen_kurulum_kesinti_sayisi_yuzunden_birakilmaz(ayar, genis):
    baslatilan = []
    for yuzde in range(5, 95, 5):  # her gun kapanan dizustu: her seferinde biraz daha iniyor
        ak.durum_yaz(ayar, durum="suruyor", adim="1/7", yapilan="Indiriliyor", yuzde=yuzde)
        _eskit(ayar)
        ak.surdur(ayar, ac=lambda a: baslatilan.append(a))
    assert len(baslatilan) == 18 and ak.durum(ayar)["durum"] == "suruyor"


def test_kullanici_yeniden_isteyince_kesinti_sayaci_sifirlanir(ayar, genis):
    ak.durum_yaz(ayar, durum="durdu", adim="3/7", yapilan="Kelime", yuzde=10, surdurme=ak.AZAMI_SURDURME, surdurme_yuzde=10, sebep="Bu adım 5 kez yarıda kesildi.")
    baslatilan = []
    ak.baslat(ayar, ac=lambda a: baslatilan.append(a))
    _eskit(ayar)
    ak.surdur(ayar, ac=lambda a: baslatilan.append(a))
    assert len(baslatilan) == 2


def test_yarim_kalan_gecici_dosya_disk_dolu_saydirmaz(ayar, monkeypatch):
    monkeypatch.setattr(ak, "toplam_bellek_gb", lambda: 16.0)
    monkeypatch.setattr(ak, "TOPLAM_DISK_GB", 6.0)
    monkeypatch.setattr(ak, "bos_disk_gb", lambda p: 5.999)
    assert "disk" in ak.engel(ayar)
    (ayar.home / "veriseti_kelime.sqlite3.tmp").write_bytes(b"x" * 2_000_000)  # sonraki kosu bunu silip yeniden kurar
    assert ak.engel(ayar) == ""


def test_on_kosul_tutmazsa_kaldigi_adim_unutulmaz(ayar, monkeypatch):
    monkeypatch.setattr(ak, "toplam_bellek_gb", lambda: 16.0)
    monkeypatch.setattr(ak, "bos_disk_gb", lambda p: 1.0)
    ak.durum_yaz(ayar, durum="suruyor", adim="4/7", yapilan="Karar metinleri hazırlanıyor", yuzde=30)
    assert ak.calistir(ayar, log=lambda m: None) == 1
    d = ak.durum(ayar)
    assert d["durum"] == "durdu" and d["adim"] == "4/7" and "disk" in d["aciklama"]


def test_claude_hemen_yeniden_acilinca_da_surer(ayar, genis):
    baslatilan, ertelenen = [], []
    ak.durum_yaz(ayar, durum="suruyor", adim="2/7", yapilan="Künye", yuzde=4)  # kurulum az once kesildi: durum henuz taze
    ak.surdur(ayar, ac=lambda a: baslatilan.append(a), sonra=lambda sn, is_: ertelenen.append((sn, is_)))
    assert not baslatilan and len(ertelenen) == 1 and ertelenen[0][0] > ak.TAZE_SN
    _eskit(ayar)
    ertelenen[0][1]()
    assert baslatilan == [ayar] and len(ertelenen) == 1


@pytest.mark.parametrize("hata, soz", [(OSError(28, "No space left on device"), "Disk doldu"), (sqlite3.OperationalError("database or disk is full"), "Disk doldu"),
                                       (PermissionError(13, "x"), "antivirüs"), (MemoryError(), "Bellek yetmedi"), (OSError(5, "x"), "OSError")])
def test_hata_sebebi_anlasilir_yazilir(ayar, genis, hata, soz):
    ak.calistir(ayar, adimlar=_tek(_kir(hata)), log=lambda m: None)
    d = ak.durum(ayar)
    assert d["durum"] == "durdu" and soz in d["aciklama"]


def test_bozuk_inen_dosya_yeniden_indirilip_onarilir(tmp_path, monkeypatch):
    from hukuk_mcp import veriseti as vs
    cagri = []

    def kur(kok, db, manifest, log):
        cagri.append("kur")
        if cagri.count("kur") == 1:
            raise vs.DosyaBozuk("sha256 farkli: a.parquet")
    monkeypatch.setattr(vs, "indeks_kur", kur)
    monkeypatch.setattr(ak, "dosyalari_indir", lambda m, h, log: cagri.append("indir"))
    a = next(x for x in ak.adimlari(Settings(home=tmp_path, veriseti_dir=tmp_path / "veriseti")) if x.ad == "kunye")
    a.yap(lambda m: None)
    assert cagri == ["kur", "indir", "kur"]


def test_kanun_adimi_yeniden_denenince_ayni_iki_kanunda_takilmaz(ayar, monkeypatch):
    from hukuk_mcp import mevzuat_besle as mb
    from hukuk_mcp import yerlesik
    st = Store(ayar.db_path)
    yerlesik.yerlestir(ayar, st)
    liste, siralar = mb.liste_oku(mb.CEKIRDEK_LISTE), []
    sonuc = {"durdu": False, "gecici": False, "sebep": ""}
    monkeypatch.setattr(mb, "cekirdegi_al", lambda a, r, log: siralar.append(list(r)) or sonuc)
    ak._kanunlari_al(ayar, print)
    st.mevzuat_doc_kaydet(mb.sirala(st, liste)[0][0]["mevzuat_id"], b"<p>MADDE 1 - Deneme</p>", "utf-8")
    st.close()
    ak._kanunlari_al(ayar, print)
    assert siralar[0] == liste and siralar[1] != liste and sorted(siralar[1]) == sorted(liste)
    sonuc |= {"durdu": True, "gecici": True, "sebep": "ust uste iki kaynak hatasi"}
    with pytest.raises(ak.GeciciHata):
        ak._kanunlari_al(ayar, print)
    sonuc |= {"gecici": False, "sebep": "site 429 verdi"}
    with pytest.raises(ak.ArsivHatasi) as e:
        ak._kanunlari_al(ayar, print)
    assert not isinstance(e.value, ak.GeciciHata)


# ------------------------------------------------------------------ sunucu
@pytest.fixture
def sunucu(ayar, fake, monkeypatch):
    baslatilan = []
    monkeypatch.setattr(ak, "surec_ac", lambda a: baslatilan.append(a))
    st = Store(ayar.db_path)
    cl = BedestenClient(ayar, transport=httpx.MockTransport(fake.handler), sleep=_nosleep)
    yield create_server(ayar, store=st, client=cl), baslatilan
    st.close()


async def test_arsivsiz_kurulumda_ne_yapilacagi_yazar(sunucu, genis):
    srv, baslatilan = sunucu
    r = await call(srv, "kaynak_durumu")
    assert r["karar_arsivi"]["durum"] == "kurulu_degil" and "arsiv_kur=true" in r["karar_arsivi"]["aciklama"] and not baslatilan
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="ayipli mal", olay="Muvekkil ikinci el arac aldi, kilometresi dusurulmus.")
    assert r["hata"] and "ictihat_ara" in r["mesaj"] and "arsiv_kur=true" in r["mesaj"] and "HUKUK_VERISETI_DIR" not in r["mesaj"]


async def test_arsiv_kur_arka_planda_baslatir_ve_ilerlemeyi_bildirir(sunucu, genis, ayar):
    srv, baslatilan = sunucu
    r = await call(srv, "kaynak_durumu", arsiv_kur=True)
    assert baslatilan == [ayar] and r["karar_arsivi"]["durum"] == "suruyor"
    ak.durum_yaz(ayar, durum="suruyor", adim="3/6", yapilan="Kelime dizini hazirlaniyor", yuzde=42)
    r = await call(srv, "kaynak_durumu", arsiv_kur=True)
    assert len(baslatilan) == 1 and r["karar_arsivi"]["yuzde"] == 42
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="ayipli mal", olay="Muvekkil ikinci el arac aldi.")
    assert "yüzde 42" in r["mesaj"]


async def test_biten_arsiv_acilamiyorsa_hazir_denmez(sunucu, genis, ayar):
    srv, _ = sunucu
    ak.durum_yaz(ayar, durum="bitti", adim="7/7", yapilan="Arşiv hazır", yuzde=100)
    r = await call(srv, "kaynak_durumu")
    assert r["karar_arsivi"]["durum"] == "acilamadi" and "arsiv_kur=true" in r["karar_arsivi"]["aciklama"] and "hazır" not in r["karar_arsivi"]["aciklama"]
    r = await call(srv, "ictihat_onbellekte_ara", sorgu="ayipli mal", olay="Muvekkil ikinci el arac aldi.")
    assert "arsiv_kur=true" in r["mesaj"] and "hazır" not in r["mesaj"]
    r = await call(srv, "kaynak_durumu", arsiv_kur=True)  # onarim bastan baslar gorunur, "7/7 hazir" degil
    assert r["karar_arsivi"]["durum"] == "suruyor" and r["karar_arsivi"]["adim"].startswith("1/")


def test_son_adimda_arama_acik(ayar, genis):
    ak.durum_yaz(ayar, durum="suruyor", adim="6/7", yapilan="Model", yuzde=5)
    assert ak.arama_bekler(ak.durum(ayar))
    ak.durum_yaz(ayar, durum="suruyor", adim="7/7", yapilan="Temel kanunlar", yuzde=5)
    d = ak.durum(ayar)
    assert not ak.arama_bekler(d) and d["aciklama"].startswith("Olay anlatımıyla arama açık.")


def test_modul_komut_satirindan_yardim_verir():
    r = subprocess.run([sys.executable, "-m", "hukuk_mcp.arsiv_kur", "--help"], capture_output=True, timeout=60,
                       env={**os.environ, "PYTHONUTF8": "1"})
    assert r.returncode == 0 and b"--durum" in r.stdout


def test_komut_ciktisi_programa_aktarilinca_turkce_bozulmaz(tmp_path):
    # Kurulumu yapan arac (orn. Claude Code) ciktiyi UTF-8 okur; Windows'un yerel kod sayfasiyla yazilirsa harfler bozuluyordu.
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")} | {"HUKUK_MCP_HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    r = subprocess.run([sys.executable, "-m", "hukuk_mcp.arsiv_kur", "--durum"], env=env, capture_output=True, timeout=60)
    assert r.returncode == 0 and r.stdout.decode("utf-8").startswith("Karar arşivi bu bilgisayarda kurulu değil")


# ------------------------------------------------------------------ buyuk siralama modeli (BILGE)
@pytest.fixture
def modeller(tmp_path, monkeypatch):
    from hukuk_mcp import gomme
    monkeypatch.setattr(gomme, "MODELLER", tmp_path / "modeller")
    monkeypatch.delenv("HUKUK_BILGE_MODEL_DIR", raising=False)
    monkeypatch.setattr(gomme, "grafik_birimi_var", lambda: True)
    return tmp_path / "modeller"


def _bilge_adimi(ayar):
    a = ak.adimlari(ayar)[-1]
    assert a.ad == "bilge"
    return a


def test_buyuk_model_grafik_birimi_yoksa_inmez(ayar, modeller, monkeypatch):
    from hukuk_mcp import gomme
    assert not _bilge_adimi(ayar).hazir()
    monkeypatch.setattr(gomme, "grafik_birimi_var", lambda: False)
    assert _bilge_adimi(ayar).hazir()  # islemcide arama basina dakikalar surer: indirmenin yarari yok


def test_grafik_birimi_sorusu_openvino_yoksa_hayirdir(monkeypatch):
    from hukuk_mcp import gomme

    def yok():
        raise ImportError("openvino")
    monkeypatch.setattr(gomme, "openvino_ac", yok)
    assert gomme.grafik_birimi_var() is False


def test_buyuk_model_lisansiyla_birlikte_yerine_konur(ayar, modeller, monkeypatch):
    import hashlib
    from hukuk_mcp import gomme
    icerik = {ad: ad.encode() for ad in ("int8.xml", "int8.bin", "tokenizer.json", "LICENSE", "NOTICE", "TRADEMARK.md")}
    icerik["donusum.json"] = json.dumps({"surum": gomme.BILGE_1B.surum, "dosyalar": {
        ad: hashlib.sha256(icerik[ad]).hexdigest() for ad in ("int8.xml", "int8.bin", "tokenizer.json")}}).encode()

    def indir(manifest, hedef, log, **_):
        assert {f["path"] for f in manifest["dosyalar"]} == set(icerik)
        hedef.mkdir(parents=True)
        for ad, b in icerik.items():
            (hedef / ad).write_bytes(b)
    monkeypatch.setattr(ak, "dosyalari_indir", indir)
    a = _bilge_adimi(ayar)
    a.yap(lambda m: None)
    assert a.hazir()
    dizin = gomme.bilge_dizini_bul()
    assert {p.name for p in dizin.iterdir()} == set(icerik) | {"lisans_kaydi.json"} and [p.name for p in modeller.iterdir()] == [dizin.name]


def test_buyuk_modelin_lisansi_kurmadan_once_soylenir():
    assert "https://bilge.gov.tr/license" in ak.TANITIM and "Bilge ile geliştirilmiştir" in ak.TANITIM


# ------------------------------------------------------------------ anlam dizini
def test_anlam_dizini_kunyenin_yanina_iner(ayar, modeller, monkeypatch):
    from hukuk_mcp import anlam_dizini as ad

    monkeypatch.setattr(ak, "ANLAM_DOSYALARI", tuple((x, len(x), "0" * 64) for x in ("veriseti_anlam.bin", "veriseti_anlam_ince.bin", "veriseti_anlam.json")))
    adlar = [a.ad for a in ak.adimlari(ayar)]
    assert adlar.index("anlam") == ak.ARAMA_ADIMLARI  # olay aramasi bu indirmeyi beklemez
    a = ak.adimlari(ayar)[ak.ARAMA_ADIMLARI]
    assert not a.hazir()

    def indir(manifest, hedef, log, **_):
        assert manifest["dataset"] == "Cancapar/cancapar" and len(manifest["dosyalar"]) == 3
        hedef.mkdir(parents=True)
        for f in manifest["dosyalar"]:
            (hedef / f["path"]).write_bytes(f["path"].encode())
    monkeypatch.setattr(ak, "dosyalari_indir", indir)
    ayar.veriseti_db.parent.mkdir(parents=True, exist_ok=True)
    a.yap(lambda m: None)
    assert ad.dizin_yolu(ayar.veriseti_db).read_bytes() == b"veriseti_anlam.bin" and ad.kunye_yolu(ayar.veriseti_db).is_file()
    assert ad.ince_yolu(ayar.veriseti_db).read_bytes() == b"veriseti_anlam_ince.bin"
    assert not (ayar.veriseti_db.parent / ak.ANLAM_GECICI).exists()
    assert not a.hazir()  # dosya yerinde ama dizin acilmiyor: hazir denmez


# ------------------------------------------------------------------ hukuk icin egitilmis kucuk model
def test_egitilmis_model_iner_ve_eskisinin_onune_gecer(ayar, modeller, monkeypatch):
    """Eski surumden gelen kullanicida asil E5 kuruludur; anlam dizini egitilmis modelle kuruldugu icin o model de iner."""
    import dataclasses
    import hashlib

    from hukuk_mcp import gomme

    icerik = {"model.onnx": b"egitilmis", "tokenizer.json": b"sozluk"}
    yeni = dataclasses.replace(gomme.E5_HUKUK, dosyalar={ad: hashlib.sha256(b).hexdigest() for ad, b in icerik.items()})
    eski = dataclasses.replace(gomme.E5_SMALL, dosyalar={ad: hashlib.sha256(b"eski" + b).hexdigest() for ad, b in icerik.items()})
    monkeypatch.setattr(gomme, "E5_HUKUK", yeni)
    monkeypatch.setattr(gomme, "ILK_MODELLER", (yeni, eski))
    d = modeller / f"{eski.ad}-{eski.surum[:7]}"
    d.mkdir(parents=True)
    for ad, b in icerik.items():
        (d / ad).write_bytes(b"eski" + b)
    a = next(x for x in ak.adimlari(ayar) if x.ad == "model")
    assert gomme.model_dizini_bul() == d and not a.hazir()

    def indir(manifest, hedef, log, **_):
        assert manifest["model"] == "Cancapar/cancapar" and {f["path"] for f in manifest["dosyalar"]} == {f"e5-hukuk/{ad}" for ad in icerik}
        (hedef / "e5-hukuk").mkdir(parents=True)
        for ad, b in icerik.items():
            (hedef / "e5-hukuk" / ad).write_bytes(b)
    monkeypatch.setattr(ak, "dosyalari_indir", indir)
    a.yap(lambda m: None)
    assert a.hazir() and gomme.model_tani(gomme.model_dizini_bul()) == yeni
    assert {p.name for p in modeller.iterdir()} == {d.name, f"{yeni.ad}-{yeni.surum[:7]}"}  # gecici klasor kalmaz, eski model silinmez


def test_yayimlanan_anlam_dizini_arsivin_butun_satirlarini_ve_kurulan_modeli_karsilar(ayar, modeller):
    from hukuk_mcp import gomme

    boy = {ad: b for ad, b, _ in ak.ANLAM_DOSYALARI}
    satir, boyut = 11_045_085, gomme.E5_HUKUK.boyut
    assert boy["veriseti_anlam.bin"] == satir * boyut // 8 and boy["veriseti_anlam_ince.bin"] == satir * boyut // 2
    assert "veriseti_anlam.json" in boy and all(len(h) == 64 for _, _, h in ak.ANLAM_DOSYALARI)
    assert [a.ad for a in ak.adimlari(ayar)] == ["indirme", "kunye", "kelime", "metin", "kok", "model", "anlam", "kanun", "bilge"]


def test_kurmadan_once_soylenen_indirme_ve_disk_gercek_boylari_karsilar():
    import json

    inen = json.loads(ak.MANIFEST.read_text(encoding="utf-8"))["toplam_bayt"] + sum(
        f["size"] for m in (ak._model_manifesti(), ak._anlam_manifesti(), ak._bilge_manifesti()) for f in m["dosyalar"])
    assert f"Yaklaşık {round(inen / 1e9)} GB indirilir, {ak.TOPLAM_DISK_GB:.0f} GB boş disk" in ak.TANITIM
    assert ak.TOPLAM_DISK_GB >= 24.5 + 4  # arsiv + kok listesinin gecici dosyasi
    assert ak.TOPLAM_DISK_GB >= 24.5 + sum(f["size"] for m in (ak._anlam_manifesti(), ak._bilge_manifesti()) for f in m["dosyalar"]) / 1e9 + 2
