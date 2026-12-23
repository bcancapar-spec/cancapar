import httpx
import pytest
from fastmcp import Client

from hukuk_mcp.ratelimit import RateLimited
from hukuk_mcp.sources.bedesten import UpstreamError, filter_by_date, parse_decision
from hukuk_mcp.normalize import parse_date
from tests.conftest import DECISIONS, DOC_100003


async def call(server, name, **args):
    async with Client(server) as c:
        r = await c.call_tool(name, args)
        return r.structured_content if r.structured_content is not None else r.data


# ----------------------------------------------------------------- adaptor
async def test_search_parses_and_composes_numbers(client):
    sp = await client.search('"muvazaa"', ["YARGITAYKARARI"])
    assert sp.total == 3 and sp.decisions[0].doc_id == "100001"
    d2 = next(d for d in sp.decisions if d.doc_id == "100002")
    assert d2.esas_no == "2019/100" and d2.birim_kodu == "H11" and d2.karar_tarihi == "2020-02-10"


async def test_retry_on_503_then_success(client, fake):
    fake.script = [503, 503]
    sp = await client.search("x", ["YARGITAYKARARI"])
    assert sp.total == 3 and fake.search_calls == 3


async def test_data_none_is_transient_not_empty(client, fake):
    fake.script = ["bos"]  # isaretsiz bos govde: gecici sayilir, yeniden denenir
    sp = await client.search("x", ["YARGITAYKARARI"])
    assert fake.search_calls == 2 and sp.total == 3


async def test_fmty_error_is_not_retried(client, fake):
    # probe 2026-12-18 (S1.3): upstream parametre reddini HTTP 200 + metadata.FMTY=ERROR ile bildirir; deterministiktir,
    # yeniden denemek yalniz hiz butcesini yer (429 riski). Tek istek, kalici hata, sonuc yok sayilmaz.
    fake.script = ["none"]
    with pytest.raises(UpstreamError) as ei:
        await client.search("x", ["YARGITAYKARARI"])
    assert fake.search_calls == 1 and not ei.value.retryable and "FMTY" in str(ei.value)


async def test_exhausted_retries_raise_upstream_error(client, fake):
    fake.script = [503, 503, 503]
    with pytest.raises(UpstreamError) as ei:
        await client.search("x", ["YARGITAYKARARI"])
    assert ei.value.retryable


async def test_429_pauses_bucket_and_raises(client, fake):
    fake.script = [429]
    with pytest.raises(RateLimited) as ei:
        await client.search("x", ["YARGITAYKARARI"])
    assert ei.value.retry_after == 30
    with pytest.raises(RateLimited):  # kova dondu: ikinci istek upstream'e GITMEZ
        await client.search("x", ["YARGITAYKARARI"])
    assert fake.search_calls == 1


async def test_client_side_date_filter():
    ds = [parse_decision(d) for d in DECISIONS]
    kept, out = filter_by_date(ds, parse_date("2020-01-01"), parse_date("2022-01-01"))
    assert {d.doc_id for d in kept} == {"100001", "100002"} and out == 2
    kept, out = filter_by_date(ds, None, None)
    assert len(kept) == 4 and out == 0


# ----------------------------------------------------------------- sunucu araclari
async def test_ictihat_ara_basic_and_cache(server, fake):
    r = await call(server, "ictihat_ara", phrase='"muris muvazaasi"')
    assert r["toplam"] == 3 and len(r["sonuclar"]) == 3 and r["onbellekten"] is False
    assert r["sonuclar"][0]["kunye"] == "Yargıtay 11. Hukuk Dairesi, E. 2021/35162, K. 2021/9017, T. 05.10.2021"
    n = fake.search_calls
    r2 = await call(server, "ictihat_ara", phrase='"muris muvazaasi"')
    assert r2["onbellekten"] is True and fake.search_calls == n  # ag yok


async def test_ictihat_ara_daire_and_date_client_filter(server, fake):
    r = await call(server, "ictihat_ara", phrase="x", daire="11. HD", tarih_baslangic="2021-01-01")
    ids = [s["id"] for s in r["sonuclar"]]
    assert ids == ["100001"] and r["istemci_tarafi_elenen"] == 1
    assert any("istemci tarafinda" in n for n in r["notlar"])
    assert fake.last_search_payload["data"]["birimAdi"] == "11. Hukuk Dairesi"


async def test_ictihat_ara_validation_errors(server):
    assert (await call(server, "ictihat_ara", phrase="x", mahkeme="MARS"))["hata"] == "gecersiz_girdi"
    assert (await call(server, "ictihat_ara", phrase="x", daire="99. Daire"))["hata"] == "gecersiz_girdi"
    assert (await call(server, "ictihat_ara", phrase="x", tarih_baslangic="2024-02-31"))["hata"] == "gecersiz_girdi"
    assert (await call(server, "ictihat_ara", phrase="  "))["hata"] == "gecersiz_girdi"


async def test_ictihat_ara_rate_limit_is_structured(server, fake):
    fake.script = [429]
    r = await call(server, "ictihat_ara", phrase="x")
    assert r["hata"] == "rate_limit" and r["retry_after_sn"] == 30


async def test_getir_pages_cache_and_ledger(server, fake):
    r1 = await call(server, "ictihat_getir", belge_id="100001")
    assert r1["onbellekten"] is False and r1["toplam_sayfa"] >= 2 and "ortaklıktan" in r1["metin"] + (await call(server, "ictihat_getir", belge_id="100001", sayfa=2))["metin"]
    r2 = await call(server, "ictihat_getir", belge_id="100001")
    assert r2["onbellekten"] is True and fake.doc_calls == 1 and r1["sha256"] == r2["sha256"]
    led = await call(server, "teyit_defteri", ref="100001")
    assert led["kayit_sayisi"] == 1 and led["kayitlar"][0]["action"] == "getir" and led["kayitlar"][0]["sha256"] == r1["sha256"]


async def test_getir_errors(server):
    assert (await call(server, "ictihat_getir", belge_id="../etc"))["hata"] == "gecersiz_girdi"
    assert (await call(server, "ictihat_getir", belge_id="999999"))["hata"] == "bulunamadi"  # S3: 404 = bulunamadi
    assert (await call(server, "ictihat_getir", belge_id="100001", sayfa=99))["hata"] == "gecersiz_girdi"


# Olcum 2026-12-19 (docs/bedesten-tani-1.json): 2026-12-18'de acilan karar 404 + bu govdeyle dondu.
# 404 kararin yoklugunu gostermez, kimligin yanlisligini da.
GERCEK_404 = {"data": None, "metadata": {"FMTY": "ERROR", "FMC": "ADALET_ERROR", "FMTE": "Hata: cm-service 404 NOT_FOUND",
                                         "FEC": "tr.gov.adalet.core.exception.AdaletHttpNotFoundException", "ESN": "emsal-karar-service"}}


async def test_belge_404_mesaji_ariza_olasiligini_soyler(settings):
    import httpx

    from hukuk_mcp.errors import Bulunamadi
    from hukuk_mcp.sources.bedesten import BedestenClient

    async def _uyu(_):
        return None

    n = {"istek": 0}

    def h(req):
        n["istek"] += 1
        return httpx.Response(404, json=GERCEK_404)

    c = BedestenClient(settings, transport=httpx.MockTransport(h), sleep=_uyu)
    try:
        with pytest.raises(Bulunamadi) as e:
            await c.fetch_document("389958800")
    finally:
        await c.aclose()
    assert n["istek"] == 1  # 404 yeniden denenmez
    m = str(e.value)
    assert "belge servisi" in m and "cm-service" not in m and "389958800" not in m  # kaynak metni ve kimlik yankilanmaz


async def test_getir_404_zarf_mesaji(server):
    r = await call(server, "ictihat_getir", belge_id="999999")
    assert r["hata"] == "bulunamadi" and r["kaynak"] == "bedesten"
    assert "yoklugunu kanitlamaz" in r["mesaj"] and "tekrar deneyin" in r["mesaj"]
    assert "kimligi ictihat_ara sonucundan alin" not in r["mesaj"]  # ictihat_ara kimligi de 404 donebiliyor (olcum)


async def test_icinde_ara(server):
    r = await call(server, "ictihat_icinde_ara", belge_id="100001", ifade="son ÇARE olarak", baglam=40)
    assert r["toplam_eslesme"] == 1 and "son çare olarak" in r["eslesmeler"][0]["parca"] and r["eslesmeler"][0]["sayfa"] >= 1
    assert (await call(server, "ictihat_icinde_ara", belge_id="100001", ifade="yokboyleifade"))["toplam_eslesme"] == 0


async def test_dogrula_teyit_edildi_with_kunye_and_quote(server):
    await call(server, "ictihat_ara", phrase="x")  # kunyeleri onbellege al
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire="11. Hukuk Dairesi", esas_no="2021/35162",
                   karar_no="2021/9017", tarih="05.10.2021", alinti="Taşınmazın devrinin gerçek bir satış olmadığı")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["kunye_durumu"] == "uyumlu" and r["alinti_durumu"] == "birebir" and r["defter_no"]


async def test_dogrula_wrong_esas_is_hatali(server):
    await call(server, "ictihat_ara", phrase="x")
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire="H11", esas_no="2021/99999")
    assert r["sonuc"] == "HATALI" and r["alanlar"]["esas_no"]["uyumlu"] is False


async def test_dogrula_fabricated_quote_is_hatali_not_verified(server):
    r = await call(server, "ictihat_dogrula", belge_id="100001",
                   alinti="Haklı sebeple ortaklıktan çıkarma, her koşulda uygulanabilecek bir yoldur")
    assert r["sonuc"] == "HATALI" and r["alinti_durumu"] == "yok" and "en_uzun_ortak_parca" in r


async def test_dogrula_case_difference_is_normalize_but_teyit(server):
    r = await call(server, "ictihat_dogrula", belge_id="100001", alinti="HAKLI SEBEPLE ORTAKLIKTAN ÇIKARMA, ANCAK SON ÇARE")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["alinti_durumu"] == "normalize"


async def test_dogrula_unknown_meta_is_kismi(server, fake):
    fake.belgeler["100001"] = ("<html><body><p>Haklı sebeple ortaklıktan çıkarma, ancak son çare olarak başvurulabilecek bir "
                               "yoldur.</p></body></html>").encode()  # kendi kunyesini tasimayan metin
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire="H11", alinti="Haklı sebeple ortaklıktan çıkarma, ancak son çare")
    assert r["kunye_durumu"] == "bilinmiyor" and r["sonuc"] == "KISMI"


async def test_dogrula_by_kunye_only_resolves_via_upstream(server, fake):
    fake.belgeler["100003"] = DOC_100003
    r = await call(server, "ictihat_dogrula", daire="HGK", esas_no="2007/5-859", karar_no="2007/987")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["belge_id"] == "100003" and r["kunye_durumu"] == "uyumlu"


async def test_dogrula_kunye_not_found(server):
    r = await call(server, "ictihat_dogrula", daire="H11", esas_no="2000/1")
    assert r["sonuc"] == "BELIRSIZ" and r["kunye_durumu"] == "bulunamadi"


async def test_dogrula_requires_input(server):
    assert (await call(server, "ictihat_dogrula"))["hata"] == "gecersiz_girdi"


async def test_onbellekte_ara_and_status(server):
    await call(server, "ictihat_getir", belge_id="100001")
    r = await call(server, "ictihat_onbellekte_ara", sorgu='"son çare"')
    assert r["sonuc_sayisi"] == 1 and r["sonuclar"][0]["id"] == "100001"
    s = await call(server, "kaynak_durumu", canli=True)
    assert s["veritabani"]["belge"] == 1 and s["canli"]["ok"] is True and s["veritabani"]["fts5"] is True
