"""Faz 1 sertlestirme: sert durus siniflari, surecler-arasi hiz ayari, kisisel veri denetimi, sema dogrulama,
kimlik capraz kontrolu ve arama durum kodlari. (Desenler kendi tasarimimizdir; ucuncu taraf kodu kopyalanmadi.)"""
import base64
import json
from datetime import datetime, timezone

import httpx
import pytest
from fastmcp import Client

from hukuk_mcp.config import Settings
from hukuk_mcp.errors import HardStop, QueryRejected, SourceChanged
from hukuk_mcp.guard import classify, parse_retry_after
from hukuk_mcp.pacer import SharedPacer
from hukuk_mcp.privacy import check_query, is_valid_tckn
from hukuk_mcp.ratelimit import RateLimited
from hukuk_mcp.server import create_server
from hukuk_mcp.sources.bedesten import BedestenClient
from hukuk_mcp.store import Store
from hukuk_mcp.verify import kimlik_capraz_kontrol


async def call(server, name, **args):
    async with Client(server) as c:
        r = await c.call_tool(name, args)
        return r.structured_content if r.structured_content is not None else r.data


async def _nosleep(_):
    return None


# ------------------------------------------------------------------ guard
def test_classify_hard_stops():
    assert classify(403, b"x").kind == "yasak_403"
    assert classify(302, b"").kind == "yonlendirme"
    assert classify(200, b"<html>bakim</html>").kind == "json_degil"
    assert classify(200, b'{"data":{"isDisplayCaptcha":true}}').kind == "captcha"
    assert classify(200, b'{"metadata":{"FMTE":"x"},"error":"Captcha gerekli"}').kind == "captcha"
    assert classify(200, b'<div class="g-recaptcha" data-sitekey="abc"></div>').kind == "captcha"
    assert classify(200, b'<script src="https://challenges.cloudflare.com/x.js"></script>').kind == "captcha"


def test_classify_does_not_trip_on_normal_or_retryable():
    assert classify(200, b'{"data":{"emsalKararList":[]}}') is None
    assert classify(200, b'{"data":{"isDisplayCaptcha":false}}') is None
    assert classify(429, b"slow down") is None  # kendi yolu var
    assert classify(503, b"<html>") is None  # gecici ariza: tekrar denenir
    assert classify(404, b"<html>yok</html>") is None  # kalici ama engel degil
    # karar metni 'robot degilim' gecse bile yanit sekli JSON ise tetiklenmez
    assert classify(200, json.dumps({"data": {"content": base64.b64encode("ben robot degilim".encode()).decode()}}).encode()) is None


def test_parse_retry_after_formats():
    now = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)
    assert parse_retry_after("30") == 30
    assert parse_retry_after("0") == 1.0  # sifir aralik kisaltmaz
    assert parse_retry_after("99999", cap=300) == 300
    assert parse_retry_after("Fri, 18 Dec 2026 12:01:30 GMT", now=now) == 90
    assert parse_retry_after("Fri, 18 Dec 2026 11:00:00 GMT", now=now) == 1.0  # gecmis tarih
    assert parse_retry_after(None, default=60) == 60 and parse_retry_after("saçma", default=45) == 45


# ------------------------------------------------------------------ pacer (surecler-arasi)
async def test_shared_pacer_spaces_two_processes(tmp_path):
    t = [1000.0]
    slept: list[float] = []

    async def sleep(s):
        slept.append(s)
        t[0] += s

    a = SharedPacer(tmp_path / "r.sqlite3", interval_s=3.5, clock=lambda: t[0], sleep=sleep)
    b = SharedPacer(tmp_path / "r.sqlite3", interval_s=3.5, clock=lambda: t[0], sleep=sleep)  # ikinci "surec"
    await a.acquire()
    await b.acquire()  # a'nin ayirdigi aralikten SONRA gelmeli
    await a.acquire()
    assert slept == [3.5, 3.5]


async def test_shared_pacer_freeze_is_seen_by_other_process(tmp_path):
    t = [1000.0]
    a = SharedPacer(tmp_path / "r.sqlite3", interval_s=1, clock=lambda: t[0], sleep=_nosleep)
    b = SharedPacer(tmp_path / "r.sqlite3", interval_s=1, clock=lambda: t[0], sleep=_nosleep)
    a.freeze(300, "captcha")
    with pytest.raises(RateLimited) as ei:
        await b.acquire(max_wait=5)
    assert ei.value.source == "captcha" and ei.value.retry_after == pytest.approx(300)
    snap = b.snapshot()
    assert snap["durdurma_nedeni"] == "captcha" and snap["durdurulmus_sn"] == pytest.approx(300, abs=1)
    t[0] += 301
    await b.acquire(max_wait=5)  # sure doldu


async def test_shared_pacer_429_penalty_is_capped(tmp_path):
    t = [0.0]
    p = SharedPacer(tmp_path / "r.sqlite3", clock=lambda: t[0], sleep=_nosleep)
    p.penalize(9999)
    assert p.snapshot()["durdurulmus_sn"] <= 121 and p.snapshot()["son_429_epoch"] == 0.0


# ------------------------------------------------------------------ istemci: sert durus, tekrar yok, kalici dondurma
def _client(tmp_path, handler, **kw):
    s = Settings(home=tmp_path, rate_refill_s=0.001, rate_max_wait_s=5.0, retry_backoff_s=0.0, retries=2, hardstop_s=300, **kw)
    return s, BedestenClient(s, transport=httpx.MockTransport(handler), sleep=_nosleep)


@pytest.mark.parametrize("resp", [
    httpx.Response(403, text="forbidden"),
    httpx.Response(200, text="<html>Bakimdayiz</html>"),
    httpx.Response(200, json={"data": {"isDisplayCaptcha": True}}),
    httpx.Response(302, headers={"Location": "https://x/login"}),
])
async def test_client_hard_stop_no_retry_and_freezes(tmp_path, resp):
    calls = []

    def handler(req):
        calls.append(1)
        return resp

    s, c = _client(tmp_path, handler)
    with pytest.raises(HardStop):
        await c.search("x", ["YARGITAYKARARI"])
    assert len(calls) == 1  # TEKRAR YOK
    with pytest.raises(RateLimited):  # dondurulmus: ag'a gitmeden
        await c.search("x", ["YARGITAYKARARI"])
    assert len(calls) == 1
    # baska bir surec (yeni istemci, ayni ev dizini) de durur
    c2 = BedestenClient(s, transport=httpx.MockTransport(handler), sleep=_nosleep)
    with pytest.raises(RateLimited):
        await c2.search("x", ["YARGITAYKARARI"])
    assert len(calls) == 1


async def test_client_503_still_retried_not_frozen(tmp_path):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503, text="gecici") if len(calls) < 3 else httpx.Response(200, json={"data": {"emsalKararList": [], "total": 0}})

    _, c = _client(tmp_path, handler)
    sp = await c.search("x", ["YARGITAYKARARI"])
    assert sp.total == 0 and len(calls) == 3


async def test_client_429_http_date_retry_after(tmp_path):
    def handler(req):
        return httpx.Response(429, headers={"Retry-After": "bozuk-deger"}, text="x")

    _, c = _client(tmp_path, handler)
    with pytest.raises(RateLimited) as ei:
        await c.search("x", ["YARGITAYKARARI"])
    assert ei.value.retry_after == 60  # eksik/bozuk baslik: kisa degil, varsayilan 60 sn


# ------------------------------------------------------------------ sema dogrulama (source-changed)
def _row(i, item="YARGITAYKARARI"):
    return {"documentId": str(i), "itemType": {"name": item}, "birimAdi": "11. Hukuk Dairesi", "esasNoYil": 2021,
            "esasNoSira": i, "kararNoYil": 2021, "kararNoSira": i, "kararTarihi": "2021-10-05T00:00:00.000+00:00", "kararTarihiStr": "05.10.2021"}


@pytest.mark.parametrize("payload,needle", [
    ({"emsalKararList": [_row(1), _row(2)], "total": 1}, "toplam"),
    ({"emsalKararList": [_row(i) for i in range(101)], "total": 500}, "satir"),
    ({"emsalKararList": [dict(_row(1), documentId="<script>")], "total": 1}, "documentId"),
    ({"emsalKararList": [], "total": "yok"}, "total"),
])
async def test_search_schema_violations_raise_source_changed(tmp_path, payload, needle):
    _, c = _client(tmp_path, lambda req: httpx.Response(200, json={"data": payload}))
    with pytest.raises(SourceChanged) as ei:
        await c.search("x", ["YARGITAYKARARI"])
    assert needle in str(ei.value)


async def test_unrequested_type_is_warning_not_error(tmp_path):
    _, c = _client(tmp_path, lambda req: httpx.Response(200, json={"data": {"emsalKararList": [_row(1, "DANISTAYKARAR")], "total": 1}}))
    sp = await c.search("x", ["YARGITAYKARARI"])
    assert sp.decisions and "DANISTAYKARAR" in sp.uyarilar[0]


async def test_source_changed_is_not_cached(server, fake, store):
    # total < satir: upstream bozuk
    orig = fake.handler

    def bad(req):
        if req.url.path.endswith("/searchDocuments"):
            return httpx.Response(200, json={"data": {"emsalKararList": [_row(1), _row(2)], "total": 1}})
        return orig(req)

    server._hukuk["client"].http._transport = httpx.MockTransport(bad)
    r = await call(server, "ictihat_ara", phrase="muvazaa")
    assert r["hata"] == "kaynak_degismis"
    assert store.get_meta("1") is None


# ------------------------------------------------------------------ gizlilik
def test_privacy_detects_personal_data_without_echo():
    assert is_valid_tckn("10000000146") and not is_valid_tckn("12345678901")
    for bad in ["kira bedeli 10000000146", "mail ali.veli@example.com", "ara 0532 123 45 67 kira", "TR33 0006 1005 1978 6457 8413 26", "+90 532 123 45 67"]:
        with pytest.raises(QueryRejected) as ei:
            check_query(bad)
        for frag in ("10000000146", "ali.veli", "532", "TR33"):
            assert frag not in str(ei.value)
    for ok in ["2021/35162", '"muris muvazaasi"', "12345678901", "5237 sayili kanun m.158", "tahliye taahhudu 2019/12512 E."]:
        check_query(ok)


async def test_ictihat_ara_rejects_personal_data_before_network(server, fake):
    r = await call(server, "ictihat_ara", phrase="Ali Veli 10000000146 kira")
    assert r["hata"] == "kisisel_veri_reddedildi" and fake.search_calls == 0
    assert "10000000146" not in json.dumps(r)


# ------------------------------------------------------------------ kimlik capraz kontrolu
def test_kimlik_capraz_kontrol_cases():
    head = "1. Hukuk Dairesi 2009/12512 E., 2010/2978 K. ARİYET SÖZLEŞMESİ " + "x" * 100
    assert kimlik_capraz_kontrol(head, "2009/12512", "2010/2978")["durum"] == "eslesti"
    assert kimlik_capraz_kontrol(head, "2009/12512", "2011/9")["durum"] == "kismi"
    assert kimlik_capraz_kontrol("Daire 2015/1 E., 2016/2 K. karar", "2009/12512", "2010/2978")["durum"] == "celisti"
    assert kimlik_capraz_kontrol("numarasiz govde " * 20, "2009/12512", "2010/2978")["durum"] == "dogrulanamadi"
    assert kimlik_capraz_kontrol(head, None, "")["durum"] == "kunye_yok"
    # basta numara yok, uzakta baska karara atif var: celisti DEGIL (atif yanlis alarm uretmesin)
    assert kimlik_capraz_kontrol("giris " + "a" * 600 + " 2015/1 E.", "2009/12512", "2010/2978")["durum"] == "dogrulanamadi"
    # tire/bosluk bicimleri
    assert kimlik_capraz_kontrol("HGK 2007/5 - 859 E., 2007/987 K.", "2007/5-859", "2007/987")["durum"] == "eslesti"


def _seed(server, doc_id, markdown, esas, karar):
    st = server._hukuk["store"]
    st.upsert_meta(doc_id=doc_id, item_type="YARGITAYKARARI", birim_adi="11. Hukuk Dairesi", birim_kodu="H11", esas_no=esas, karar_no=karar,
                   karar_tarihi="2021-10-05", karar_tarihi_str="05.10.2021", karar_turu="KARAR", kesinlesme=None)
    st.put_doc(doc_id, "text/html", markdown.encode(), markdown, f"https://mevzuat.adalet.gov.tr/ictihat/{doc_id}")


async def test_dogrula_blocks_confirmation_when_identity_conflicts(server):
    q = "Mahkemece davanin kabulune karar verilmistir ve temyiz istemi reddedilmistir."
    _seed(server, "200001", f"Yargitay 2015/1 E., 2016/2 K. {q}", "2021/35162", "2021/9017")
    r = await call(server, "ictihat_dogrula", belge_id="200001", alinti=q, esas_no="2021/35162", karar_no="2021/9017")
    assert r["kimlik_capraz_kontrol"] == "celisti" and r["sonuc"] == "BELIRSIZ"
    g = await call(server, "ictihat_getir", belge_id="200001")
    assert g["kimlik_capraz_kontrol"]["durum"] == "celisti"
    led = await call(server, "teyit_defteri", ref="200001")
    assert led["kayitlar"][0]["detail"]  # defterde iz var


async def test_dogrula_confirms_when_identity_matches(server):
    q = "Mahkemece davanin kabulune karar verilmistir ve temyiz istemi reddedilmistir."
    _seed(server, "200002", f"Yargitay 2021/35162 E., 2021/9017 K. {q}", "2021/35162", "2021/9017")
    r = await call(server, "ictihat_dogrula", belge_id="200002", alinti=q, esas_no="2021/35162", karar_no="2021/9017")
    assert r["kimlik_capraz_kontrol"] == "eslesti" and r["sonuc"] == "TEYIT_EDILDI"


# ------------------------------------------------------------------ arama durum kodlari
async def test_search_status_codes(server):
    ok = await call(server, "ictihat_ara", phrase="muvazaa")
    assert ok["durum"] == "sonuc_var"
    none = await call(server, "ictihat_ara", phrase="1999/1")
    assert none["durum"] == "sonuc_yok" and any("kanitlamaz" in n for n in none["notlar"])
    # kayitlar var ama istenen tarih araliginda degil: 'sonuc yok' DEGIL, 'sayfa_suzgeci_bos'
    f = await call(server, "ictihat_ara", phrase="muvazaa", tarih_baslangic="1990-01-01", tarih_bitis="1990-12-31")
    assert f["durum"] == "sayfa_suzgeci_bos" and f["toplam"] > 0 and f["sonuclar"] == []


def test_varsayilan_aralik_olculen_429a_gore_6_sn(monkeypatch, tmp_path):
    # probe 2026-12-18: 3,6 sn aralikla ~24 istekten sonra 429; 6 ve 8 sn ile 70'i askin istek sorunsuz.
    from hukuk_mcp.config import Settings
    monkeypatch.delenv("HUKUK_RATE_REFILL_S", raising=False)
    monkeypatch.setenv("HUKUK_MCP_HOME", str(tmp_path))
    assert Settings.from_env().rate_refill_s == 6.0 and Settings(home=tmp_path).rate_refill_s == 6.0
    monkeypatch.setenv("HUKUK_RATE_REFILL_S", "3.5")
    assert Settings.from_env().rate_refill_s == 3.5  # bilincli olarak geri alinabilir
