"""Faz 2 arama eklentileri (TASARIM 11, 11.2 madde 1): ictihat_ara snippet_butcesi ve ictihat_ara_coklu.

Sahte upstream ifadeyi yok sayar: YARGITAY aramasi her zaman 100001, 100002, 100003 doner (tarih sirasi).
Belge metni yalniz 100001 ve 100002 icin var; 100003 -> 404.
"""
import json

from fastmcp import Client

from hukuk_mcp.server import arama_parcasi


async def call(server, name, **args):
    async with Client(server) as c:
        r = await c.call_tool(name, args, raise_on_error=False)
    return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)


# --- arama_parcasi (saf islev) ---

def test_parca_tirnakli_ifade_once_ve_turkce_katlama():
    metin = "Giris. Haklı sebeple ortaklıktan çıkarma, ANCAK SON ÇARE olarak başvurulabilecek bir yoldur. Son."
    p = arama_parcasi(metin, '+ortaklık "son çare" -tahliye', baglam=20)
    assert "SON ÇARE" in p and p.startswith("...")
    assert "SON ÇARE" in arama_parcasi(metin, "\u201cson çare\u201d olarak", baglam=5)  # akilli tirnak


def test_parca_operator_ve_haric_terim_kullanilmaz():
    metin = "Bu metinde yalniz tahliye ve AND kelimesi gecer."
    assert arama_parcasi(metin, "kira AND -tahliye") is None
    assert arama_parcasi(metin, "kira OR NOT") is None


def test_parca_bitisik_ifade_sonra_en_uzun_kelime():
    metin = "Birinci kisim: temyiz. Ikinci kisim: temyiz isteminin reddine karar verildi."
    p = arama_parcasi(metin, "temyiz reddine", baglam=5)
    assert "reddine" in p and "Birinci" not in p


def test_parca_bulunamazsa_none():
    assert arama_parcasi("hicbir eslesme yok", '"muris muvazaasi"') is None


# --- ictihat_ara snippet_butcesi ---

async def test_snippet_butcesi_sifir_yalniz_onbellekteki_metin(server, fake):
    await call(server, "ictihat_getir", belge_id="100001")
    assert fake.doc_calls == 1
    r = await call(server, "ictihat_ara", phrase='"son çare"')
    by = {x["id"]: x for x in r["sonuclar"]}
    assert "son çare" in by["100001"]["parca"]
    assert "parca" not in by["100002"] and "parca" not in by["100003"]
    assert fake.doc_calls == 1  # butce 0: ag yok
    assert any("teyit degildir" in n for n in r["notlar"])


async def test_snippet_butcesi_ilk_n_onbellekte_olmayan_sonucu_ceker(server, fake):
    r = await call(server, "ictihat_ara", phrase="temyiz reddine", snippet_butcesi=2)
    by = {x["id"]: x for x in r["sonuclar"]}
    assert fake.doc_calls == 2
    assert "reddine" in by["100002"]["parca"] and by["100002"]["onbellekte"] is True
    assert by["100001"]["parca"] is None  # metin var, ifade yok
    assert "parca" not in by["100003"]  # butce bitti
    led = await call(server, "teyit_defteri", ref="100002")
    assert led["kayit_sayisi"] == 1  # cekilen metin deftere yazilir (ictihat_getir ile ayni yol)


async def test_snippet_butcesi_404_atlanir_digerine_gecilir(server, fake):
    await call(server, "ictihat_getir", belge_id="100001")
    await call(server, "ictihat_getir", belge_id="100002")
    r = await call(server, "ictihat_ara", phrase="temyiz", snippet_butcesi=1)
    by = {x["id"]: x for x in r["sonuclar"]}
    assert "parca" not in by["100003"] and r["uyari_kodlari"] == ["eski_karar"] and "kismi_sonuc" not in r["uyari_kodlari"]


async def test_snippet_butcesi_429da_durur_kismi_sonuc(server, fake):
    fake.script = [None, 429]  # arama normal, ilk belge 429
    r = await call(server, "ictihat_ara", phrase="temyiz", snippet_butcesi=3)
    assert len(r["sonuclar"]) == 3 and fake.doc_calls == 1
    assert all("parca" not in x for x in r["sonuclar"])
    assert "kismi_sonuc" in r["uyari_kodlari"] and any("alinamadi" in n for n in r["notlar"])


# --- ictihat_ara_coklu ---

async def test_coklu_birlestirir_tekrari_atar_onbellekten_tekrar(server, fake):
    r = await call(server, "ictihat_ara_coklu", sorgular=["kira tahliye", "  ", "tahliye taahhudu", "kira tahliye"])
    assert r["sorgu_sayisi"] == 2 and fake.search_calls == 2
    assert [s["sira"] for s in r["sorgular"]] == [1, 2] and all(s["durum"] == "sonuc_var" for s in r["sorgular"])
    assert [x["id"] for x in r["sonuclar"]] == ["100001", "100002", "100003"]
    assert all(x["eslesen_sorgular"] == [1, 2] for x in r["sonuclar"])
    r2 = await call(server, "ictihat_ara_coklu", sorgular=["kira tahliye", "tahliye taahhudu"])
    assert fake.search_calls == 2 and r2["sonuclar"] == r["sonuclar"]


async def test_coklu_on_sorgu_hiz_sinirinda_tamamlanir(server, fake):
    r = await call(server, "ictihat_ara_coklu", sorgular=[f"ifade {i}" for i in range(10)])
    assert r["sorgu_sayisi"] == 10 and len(r["sorgular"]) == 10 and fake.search_calls == 10
    assert "kismi_sonuc" not in r["uyari_kodlari"]


async def test_coklu_ortada_429_kismi_sonuc(server, fake):
    fake.script = [None, 429]
    r = await call(server, "ictihat_ara_coklu", sorgular=["bir", "iki", "uc"])
    assert len(r["sorgular"]) == 1 and r["sonuc_sayisi"] == 3
    assert "kismi_sonuc" in r["uyari_kodlari"] and any("Sorgu 2" in n for n in r["notlar"])


async def test_coklu_ilk_sorguda_429_hata(server, fake):
    fake.script = [429]
    r = await call(server, "ictihat_ara_coklu", sorgular=["bir", "iki"])
    assert r["hata"] == "rate_limit"


async def test_coklu_gecersiz_girdi_aga_gitmez(server, fake):
    assert (await call(server, "ictihat_ara_coklu", sorgular=["  "]))["hata"] == "gecersiz_girdi"
    assert (await call(server, "ictihat_ara_coklu", sorgular=["x"], mahkeme="MARS"))["hata"] == "gecersiz_girdi"
    r = await call(server, "ictihat_ara_coklu", sorgular=["temiz", "12345678950 numarali"])
    assert r["hata"] and fake.search_calls == 0  # kisisel veri iceren sorgu varsa hicbiri gitmez
