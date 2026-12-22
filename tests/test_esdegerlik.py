"""tools/esdegerlik_olc.py (TASARIM 10). Ag yok: sahte upstream (conftest FakeBedesten; 100001 ve 100002 metinli)."""
import importlib.util
import json
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("esdegerlik_olc", KOK / "tools" / "esdegerlik_olc.py")
eo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eo)

GERCEK = "Haklı sebeple ortaklıktan çıkarma, ancak son çare olarak başvurulabilecek bir yoldur."


async def _metin(server, bid):
    from fastmcp import Client

    async with Client(server) as c:
        return await eo._tam_metin(c, eo._Sayac(), bid)


def test_bozuk_alinti_ortadaki_kelimeyi_siler():
    assert eo.bozuk_alinti("bir iki üç dört beş") == "bir üç dört beş"  # orta "üç" 2 harf: en yakin 3+ harfli
    assert eo.bozuk_alinti("kısa alıntı") is None
    b = eo.bozuk_alinti(GERCEK)
    assert b != GERCEK and len(b.split()) == len(GERCEK.split()) - 1


def test_siki_bosluk_haric_gevsek_isaret_haric():
    assert eo.siki("a  b\nc") == eo.siki("abc") and eo.siki("a*b") != eo.siki("ab")
    assert eo.gevsek("**a** “b”") == eo.gevsek("a b")


async def test_kunye_alinti_sorgu_ve_rapor_metinsiz(server, fake, tmp_path):
    import html
    import re

    from tests.conftest import DOC_100001

    assert await _metin(server, "100001")
    duz = html.unescape(re.sub(r"<[^>]+>", "\n", DOC_100001.decode("utf-8").split("<body>")[1]))  # veri seti gibi duz metin
    (tmp_path / "ref1.txt").write_text(duz.replace(" ", "  ") + "\n", encoding="utf-8")  # bosluk farki: esit
    (tmp_path / "ref2.txt").write_text("Bambaska bir metin.", encoding="utf-8")
    girdi = {
        "kunyeler": [{"daire": "11. Hukuk Dairesi", "esas_no": "2021/35162", "karar_no": "2021/9017", "beklenen_id": "100001",
                      "referans_metin": "ref1.txt"},
                     {"daire": "H11", "esas_no": "2021/35162", "beklenen_id": "100001", "referans_metin": "ref2.txt"}],
        "alintilar": [{"belge_id": "100001", "alinti": GERCEK}],
        "sorgular": [{"sorgu": "ortaklıktan çıkarma GIZLI4711", "kritik": ["100001", "999999"]}],
    }
    r = await eo.calistir(server, girdi, kok=tmp_path, boz=5, dayanik=3, yaz=lambda *_: None)
    assert r["durus"] is None
    k1, k2 = r["kunyeler"]
    assert k1["bulunan_id"] == "100001" and k1["dogru_id"] and k1["metin_esit"] is True and k1["gecti"]
    assert k2["metin_esit"] is False and not k2["gecti"]
    gercek, bozuk = r["alintilar"]
    assert gercek["sonuc"] == "TEYIT_EDILDI" and gercek["gecti"] and bozuk["bozuk"] and bozuk["beklenen"] == "HATALI"
    assert bozuk["sonuc"] == "HATALI" and bozuk["gecti"] and r["ozet"]["alinti"]["yanlis_pozitif"] == 0
    s = r["sorgular"][0]
    assert s["kritik"] == 2 and s["bulunan"] == 1 and s["eksik"] == ["999999"] and r["ozet"]["sorgu"]["gecti"] is False
    assert r["dayaniklilik"] == {"istenen": 3, "yapilan": 3, "basarili": 3, "durus": None, "oturum_koptu": False}
    assert r["ozet"]["kunye"] == {"n": 2, "istenen": 2, "gecen": 1, "gecti": False} and r["ozet"]["tam_olcek"] is False
    duz = json.dumps(r, ensure_ascii=False)
    assert "GIZLI4711" not in duz and "son çare" not in duz and "Haklı" not in duz


async def test_429da_durur_kalani_istemez(server, fake, tmp_path):
    fake.script = [429]
    girdi = {"kunyeler": [{"daire": "H11", "esas_no": "2021/35162"}, {"daire": "H11", "esas_no": "2019/100"}],
             "alintilar": [{"belge_id": "100001", "alinti": GERCEK}]}
    r = await eo.calistir(server, girdi, kok=tmp_path, yaz=lambda *_: None)
    assert r["durus"] == "rate_limit" and fake.search_calls == 1 and fake.doc_calls == 0
    assert "alintilar" not in r and r["ozet"].get("kunye") is None


async def test_ardisik_404de_durur(server, fake, tmp_path):
    girdi = {"alintilar": [{"belge_id": str(900000 + i), "alinti": GERCEK} for i in range(8)]}
    r = await eo.calistir(server, girdi, kok=tmp_path, boz=0, yaz=lambda *_: None)
    assert r["durus"] == "ardisik_bulunamadi" and fake.doc_calls == eo.ARDISIK_404_SINIRI


async def test_kunye_bulma_veri_setine_bakmaz(server, fake, tmp_path, monkeypatch):
    """Referans veri seti oldugu icin kimlik veri setinden cozulurse olcum dongusel olur: kunye yalniz Bedesten'den."""
    cagrilar = []
    asil = eo._cagir

    async def kayit(c, ad, **a):
        cagrilar.append((ad, a))
        return await asil(c, ad, **a)

    monkeypatch.setattr(eo, "_cagir", kayit)
    girdi = {"kunyeler": [{"daire": "H11", "esas_no": "2021/35162", "karar_no": "2021/9017", "beklenen_id": "100001"}]}
    r = await eo.calistir(server, girdi, kok=tmp_path, yaz=lambda *_: None)
    dogrula = [a for ad, a in cagrilar if ad == "ictihat_dogrula"]
    assert dogrula and all(a.get("kaynak") == "yerel" for a in dogrula)
    assert r["kunyeler"][0]["dogru_id"] is True and fake.search_calls == 1


async def test_sorgu_suzgecleri_gecer_ve_kaynak_toplami_yazilir(server, fake, tmp_path):
    girdi = {"sorgular": [{"sorgu": "ortaklıktan GIZLI4712", "daire": "H11", "tarih_baslangic": "2021-01-01",
                           "tarih_bitis": "2021-12-31", "kritik": ["100001"]}]}
    r = await eo.calistir(server, girdi, kok=tmp_path, yaz=lambda *_: None)
    s = r["sorgular"][0]
    assert fake.last_search_payload["data"]["birimAdi"] == "11. Hukuk Dairesi"
    assert s["bulunan"] == 1 and s["ilk20_sayisi"] == 1 and s["kaynak_toplam"] == 2  # 2020 karari istemci suzgecinde elendi
    assert s["suzgec"] == {"daire": "H11", "tarih_baslangic": "2021-01-01", "tarih_bitis": "2021-12-31"}
    assert r["ozet"]["sorgu"]["gecti"] is True and "GIZLI4712" not in json.dumps(r, ensure_ascii=False)


async def test_sahte_kunyeler_teyit_edilmez(server, fake, tmp_path):
    """Uydurma (var olmayan numara) ve karisik (A'nin esasi + B'nin karari) kunye: TEYIT_EDILDI yanlis-pozitiftir."""
    girdi = {"sahte_kunyeler": [
        {"daire": "H11", "esas_no": "2021/99999", "karar_no": "2021/88888", "tur": "uydurma"},
        {"daire": "H11", "esas_no": "2021/35162", "karar_no": "2020/50", "tur": "karisik"}]}
    r = await eo.calistir(server, girdi, kok=tmp_path, yaz=lambda *_: None)
    assert [(x["tur"], x["sonuc"]) for x in r["sahte_kunyeler"]] == [("uydurma", "BELIRSIZ"), ("karisik", "BELIRSIZ")]
    assert all(x["gecti"] and not x["yanlis_pozitif"] for x in r["sahte_kunyeler"])
    assert r["ozet"]["sahte"] == {"n": 2, "yanlis_pozitif": 0, "gecti": True}


async def test_suzgecli_sorgu_sonraki_sayfaya_gecer(server, fake, tmp_path, monkeypatch):
    """ictihat_ara cagri basina en cok 10 sonuc verir; ilk 20 icin arac sonraki sayfadan devam eder (olcum esdegerlik-1)."""
    from tests import conftest
    ek = [conftest._dec(str(200000 + i), "YARGITAYKARARI", "11. Hukuk Dairesi", 2020, 500 + i, 2021, 700 + i,
                        f"2021-05-{i + 1:02d}T00:00:00.000+00:00", f"{i + 1:02d}.05.2021") for i in range(11)]
    monkeypatch.setattr(conftest, "DECISIONS", conftest.DECISIONS + ek)
    kritik = [d["documentId"] for d in ek] + ["100001"]
    girdi = {"sorgular": [{"sorgu": "ortaklik", "daire": "H11", "tarih_baslangic": "2021-01-01", "tarih_bitis": "2021-12-31",
                           "kritik": kritik}]}
    r = await eo.calistir(server, girdi, kok=tmp_path, yaz=lambda *_: None)
    s = r["sorgular"][0]
    assert s["kaynak_toplam"] == 13 and s["ilk20_sayisi"] == 12 and s["bulunan"] == 12 and s["eksik"] == []


def test_duz_metin_yalniz_kesin_markdown_isaretini_atar():
    """Olcum esdegerlik-1: veri seti duz metin, bizim cikti Markdown. Kesin isaretler atilir: kalin/italik (kacissiz * _),
    baslik (#), alinti (>), tablo (|, ayirici satir), kacis (\\* -> *). Satir basi tire ve sira numarasi KORUNUR: veri seti
    "1." ve "- KARAR -" yaziyor; Markdown'da liste isaretiyle ayirt edilemez (yanlis-esit yerine esitsizlik)."""
    md = ('**2. Ceza Dairesi 2024/16063 E., 2025/5003 K.**\n\n**"İçtihat Metni"**\n\n* TAŞINMAZ\n# Başlık\n> alıntı\n'
          '| a | b |\n| --- | --- |\n---\n- KARAR -\n1. 2577 sayılı\n \\*Türk Medeni Kanunu 166-1 \\_ a\\\\b')
    duz = ('2. Ceza Dairesi 2024/16063 E., 2025/5003 K.\n"İçtihat Metni"\nTAŞINMAZ\nBaşlık\nalıntı\na b\n- KARAR -\n'
           '1. 2577 sayılı\n*Türk Medeni Kanunu 166-1 _ a\\b')
    assert eo.siki(eo.duz_metin(md)) == eo.siki(duz)
    assert eo.siki(eo.duz_metin("tam kusurludur")) != eo.siki("az kusurludur")


def test_metin_farki_turu():
    assert eo.metin_farki("a b", "ab") is None
    assert eo.metin_farki("**K.**\n- TAPUDA\n- TAŞINMAZ", "K. TAPUDA TAŞINMAZ") == "yalniz_tire"  # <li> maddesi
    assert eo.metin_farki("tam kusurludur", "az kusurludur") == "icerik"


async def test_bolum_secimi_yalniz_istenen_bolumu_calistirir(server, fake, tmp_path):
    girdi = {"kunyeler": [{"daire": "H11", "esas_no": "2020/1", "karar_no": "2021/2"}],
             "alintilar": [{"belge_id": "100001", "alinti": GERCEK}], "sorgular": [{"sorgu": "ortaklik", "kritik": ["100001"]}]}
    r = await eo.calistir(server, girdi, kok=tmp_path, yaz=lambda *_: None, bolumler={"sorgu"})
    assert "sorgular" in r and "kunyeler" not in r and "alintilar" not in r
    assert set(r["ozet"]) <= {"sorgu", "tam_olcek", "bolumler"} and r["ozet"]["bolumler"] == ["sorgu"]


async def test_tekillestirilmis_satirin_kimlikleri_sayilir_ilk20_satirdir(server, tmp_path, monkeypatch):
    """Olcum esdegerlik-1, sorgu 10: ayni kunye iki belge kimligiyle gelir, sunucu tek satir yapar (belge_idleri, 15.3).
    Kritik karar ikinci kimlikse de bulunmustur. Ilk 20 sinir SATIR sayisidir, kimlik sayisi degil."""
    satirlar = [{"id": str(300000 + i)} for i in range(19)] + [{"id": "400000", "belge_idleri": ["400000", "400001"]},
                                                                {"id": "500000"}]

    async def sahte(c, ad, **a):
        return {"durum": "sonuc_var", "toplam": 21, "taranan_sayfa": 3, "sonuclar": satirlar}

    monkeypatch.setattr(eo, "_cagir", sahte)
    girdi = {"sorgular": [{"sorgu": "x", "kritik": ["400001", "500000"]}]}
    r = await eo.calistir(server, girdi, kok=tmp_path, yaz=lambda *_: None, bolumler={"sorgu"})
    s = r["sorgular"][0]
    assert s["ilk20_sayisi"] == 20 and s["bulunan"] == 1 and s["eksik"] == ["500000"]
