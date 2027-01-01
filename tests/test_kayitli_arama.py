"""Kelimeyle arama ve kayitli kararlarda arama (Fable denetimi 2026-12-28): eski karar uyarisiz gelmez, en yeni once gelir, ek almis
sozcuk bulunur, bos sonuc yokluk gibi sunulmaz. Bozuk kayit dosyasi sunucuyu kapatmaz."""
import os
import subprocess
import sys

import pytest

from hukuk_mcp import store as st_mod
from hukuk_mcp.store import Store
from tests import conftest as cf
from tests.test_faz1b import call


def _belge(store, kimlik, ad, metin, tarih=None):
    if tarih:
        g, a, y = tarih.split(".")
        store.upsert_meta(doc_id=kimlik, item_type="YARGITAYKARARI", birim_adi="3. Hukuk Dairesi", birim_kodu="H3", esas_no=f"{y}/1", karar_no=f"{y}/2",
                          karar_tarihi=f"{y}-{a}-{g}", karar_tarihi_str=tarih, karar_turu=None, kesinlesme=None)
    md = f"{ad}\n\n{metin}\n"
    store.put_doc(kimlik, "text/html", md.encode(), md, f"https://mevzuat.adalet.gov.tr/ictihat/{kimlik}")


# ------------------------------------------------------------------ guncellik
async def test_kelimeyle_aramada_eski_karar_soylenir(server):
    r = await call(server, "ictihat_ara", phrase="direnme", daire="HGK")  # 12.12.2007
    assert "eski_karar" in r["uyari_kodlari"] and any("1 karar 8 yildan eski" in n for n in r["notlar"])
    r = await call(server, "ictihat_ara", phrase="direnme", daire="HGK", tarih_bitis="31.12.2010")  # eski donem bilerek istendi
    assert "eski_karar" not in r["uyari_kodlari"]


async def test_coklu_arama_en_yeniden_eskiye_ve_tek_not(server, monkeypatch):
    eski = cf._dec("100010", "YARGITAYKARARI", "3. Hukuk Dairesi", 2009, 1, 2009, 2, "2009-05-05T00:00:00.000+00:00", "05.05.2009", "2009/1", "2009/2")
    monkeypatch.setattr(cf, "DECISIONS", [eski] + cf.DECISIONS)
    r = await call(server, "ictihat_ara_coklu", sorgular=["2009/1", "ortaklık", "2009/2"])  # eski karar uc sorguyla da eslesir
    assert [x["tarih"] for x in r["sonuclar"]] == ["05.10.2021", "10.02.2020", "05.05.2009", "12.12.2007"][:len(r["sonuclar"])]
    assert "eski_karar" in r["uyari_kodlari"] and sum("8 yildan eski" in n for n in r["notlar"]) == 1


# ------------------------------------------------------------------ kayitli kararlarda arama
async def test_ek_almis_sozcuk_bulunur(server, store):
    _belge(store, "800001", "3. Hukuk Dairesi 2022/1 E. , 2022/2 K.", "Tahliye taahhüdüne dayalı takipte itirazın kaldırılması istenmiştir.", "10.01.2022")
    for soru in ("tahliye taahhüdü", '"tahliye taahhüdü"', "itiraz kaldırılma"):
        assert [x["id"] for x in (await call(server, "ictihat_onbellekte_ara", sorgu=soru))["sonuclar"]] == ["800001"], soru
    assert (await call(server, "ictihat_onbellekte_ara", sorgu="taahhüdüne tahliyeler"))["sonuc_sayisi"] == 0


async def test_sayi_ve_kisa_sozcuk_onek_sayilmaz(store):
    _belge(store, "800002", "3. Hukuk Dairesi 2022/35162 E. , 2022/2 K.", "Kiralananın tahliyesi ve onama.", "10.01.2022")
    assert store.fts_search("2022/3516") == [] and store.fts_search("ki") == []
    assert [x["doc_id"] for x in store.fts_search("2022/35162")] == ["800002"]


async def test_bos_sonuc_yokluk_gibi_sunulmaz(server):
    r = await call(server, "ictihat_onbellekte_ara", sorgu="hicbiryerdegecmeyensoz")
    assert r["sonuc_sayisi"] == 0 and any("kararin yoklugunu gostermez" in n for n in r["notlar"])


async def test_kayitli_kararlar_en_yeniden_eskiye_ve_kunye_metinden(server, store):
    govde = "Kiralananın tahliyesine ilişkin hüküm. {} tarihinde oybirliğiyle karar verildi."
    _belge(store, "800003", "3. Hukuk Dairesi 2010/1 E. , 2010/2 K.", govde.format("10.01.2010"), "10.01.2010")
    _belge(store, "800004", "6. Hukuk Dairesi 2023/5 E. , 2023/6 K.", govde.format("07.03.2023"))  # kunye kaydi yok
    r = await call(server, "ictihat_onbellekte_ara", sorgu="tahliyesine hüküm")
    assert [x["id"] for x in r["sonuclar"]] == ["800004", "800003"] and "eski_karar" in r["uyari_kodlari"]
    y = r["sonuclar"][0]
    assert "6. Hukuk Dairesi" in y["kunye"] and "2023/5" in y["kunye"] and "07.03.2023" in y["kunye"] and y["kunye_kaynagi"] == "metin_basligi"


# ------------------------------------------------------------------ bozuk kayit dosyasi
def test_bozuk_dosya_kenara_konur_ve_yeniden_kurulur(tmp_path):
    yol = tmp_path / "hukuk.sqlite3"
    yol.write_bytes(b"BOZUK" * 2000)
    s = Store.ac(yol)
    try:
        assert s.stats() and s.kenara_konan and (tmp_path / s.kenara_konan[0]).read_bytes() == b"BOZUK" * 2000  # silinmez
        assert s.ledger_list("", 5)[0]["action"] == "kayit_dosyasi_yenilendi"
    finally:
        s.close()
    s = Store.ac(yol)  # sonraki acilis da soyler
    try:
        assert s.kenara_konan
    finally:
        s.close()


def test_ayni_saniyede_ikinci_bozulma_oncekini_ezmez(tmp_path, monkeypatch):
    from hukuk_mcp import kayit_dosyasi as kd
    monkeypatch.setattr(kd.time, "strftime", lambda b: "20261228-210000")
    yol = tmp_path / "hukuk.sqlite3"
    for icerik in (b"BIRINCI" * 2000, b"IKINCI" * 2000):
        yol.write_bytes(icerik)
        s = Store.ac(yol)
        kenarda = s.kenara_konan
        s.close()
    assert len(kenarda) == 2 and {(tmp_path / a).read_bytes()[:6] for a in kenarda} == {b"BIRINC", b"IKINCI"}


def test_baska_pencerede_acik_bozuk_dosya_beklenir_sonra_acikca_soylenir(tmp_path, monkeypatch):
    from hukuk_mcp import kayit_dosyasi as kd
    yol, deneme = tmp_path / "hukuk.sqlite3", []
    yol.write_bytes(b"BOZUK" * 2000)
    monkeypatch.setattr(kd.time, "sleep", deneme.append)
    asil = kd.Path.rename

    def mesgul(self, hedef):
        if len(deneme) < 3 or kapali:
            raise PermissionError(13, "baska surec kullaniyor")
        return asil(self, hedef)
    kapali = False
    monkeypatch.setattr(kd.Path, "rename", mesgul)
    s = Store.ac(yol)  # oteki pencere dosyayi birakinca acilir
    assert len(deneme) == 3 and s.kenara_konan
    s.close()
    kapali = True
    yol.write_bytes(b"BOZUK" * 2000)
    with pytest.raises(kd.KayitDosyasiMesgul, match="butun uygulamalari kapatin"):
        Store.ac(yol)
    assert yol.read_bytes() == b"BOZUK" * 2000


def test_baska_pencere_dosyayi_kurarken_beklenir(tmp_path, monkeypatch):
    """Uc pencere yeni dosyayi ayni anda kurarken biri 'database is locked' ile dusuyordu; dosyaya dokunmadan beklenir."""
    import sqlite3
    from hukuk_mcp import kayit_dosyasi as kd
    kilit = sqlite3.OperationalError("database is locked")
    kilit.sqlite_errorcode = sqlite3.SQLITE_BUSY
    bekleme, yol = [], tmp_path / "hukuk.sqlite3"
    yol.write_bytes(b"SAGLAM")
    monkeypatch.setattr(kd.time, "sleep", bekleme.append)

    def ac(n):
        if len(bekleme) < n:
            raise kilit
        return "acildi"
    assert kd.ac_ya_da_yenile(yol, lambda: ac(3)) == ("acildi", "") and len(bekleme) == 3
    with pytest.raises(sqlite3.OperationalError):
        kd.ac_ya_da_yenile(yol, lambda: ac(10**6))
    assert yol.read_bytes() == b"SAGLAM"


def test_uc_pencere_ayni_anda_bozuk_dosyayla_acilir(tmp_path):
    for ad in ("hukuk.sqlite3", "rate.sqlite3"):
        (tmp_path / ad).write_bytes(b"BOZUK" * 2000)
    env = dict(os.environ, HUKUK_MCP_HOME=str(tmp_path), HUKUK_VERISETI_DIR=str(tmp_path / "v"))
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-m", "hukuk_mcp"], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE) for _ in range(3)]
    for p in ps:
        hata = p.communicate(timeout=90)[1]
        assert p.returncode == 0, hata.decode("utf-8", "replace")[-400:]


def test_hiz_kaydi_bozulursa_durdurma_kisalmaz(tmp_path):
    from hukuk_mcp.pacer import SharedPacer
    yol = tmp_path / "rate.sqlite3"
    yol.write_bytes(b"BOZUK" * 2000)
    a = SharedPacer(yol)
    b = SharedPacer(yol, host="mevzuat")  # ayni dosyayi kullanan oteki kaynak da durur
    try:
        for p in (a, b):
            d = p.snapshot()
            assert d["durdurulmus_sn"] >= 295 and d["durdurma_nedeni"] == "hiz-kaydi-yenilendi"
    finally:
        a.close(), b.close()


def test_saglam_ve_yeni_semali_dosyaya_dokunulmaz(tmp_path):
    s = Store.ac(tmp_path / "hukuk.sqlite3")
    s.ledger_add(action="deneme", kind="ictihat", ref="1")
    s._db.execute(f"PRAGMA user_version={st_mod.SCHEMA_VERSION + 1}")
    s.close()
    with pytest.raises(st_mod.SchemaTooNew):
        Store.ac(tmp_path / "hukuk.sqlite3")
    assert not list(tmp_path.glob("*bozuk*"))


def test_sunucu_bozuk_dosyayla_acilir(tmp_path):
    for ad in ("hukuk.sqlite3", "rate.sqlite3"):
        (tmp_path / ad).write_bytes(b"BOZUK" * 2000)
    env = dict(os.environ, HUKUK_MCP_HOME=str(tmp_path), HUKUK_VERISETI_DIR=str(tmp_path / "v"))
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", "hukuk_mcp"], env=env, input=b"", capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-400:]


async def test_kaynak_durumu_kenara_konan_dosyayi_ve_kod_ozetini_soyler(server, store):
    r = await call(server, "kaynak_durumu")
    assert len(r["kod_ozeti"]) == 12 and int(r["kod_ozeti"], 16) >= 0 and "bozuk_kayit_dosyalari" not in r
    store.kenara_konan = ["hukuk.sqlite3.bozuk-20261228-210000"]
    assert (await call(server, "kaynak_durumu"))["bozuk_kayit_dosyalari"] == store.kenara_konan
