import asyncio

import pytest

from hukuk_mcp.ratelimit import RateLimited, TokenBucket
from hukuk_mcp.store import Store
from hukuk_mcp.verify import locate

TEXT = ("Mahkemece “Taşınmazın  devrinin   gerçek bir satış olmadığı” gerekçesiyle davanın kabulüne karar verilmiştir.\n"
        "İNCELEME: Haklı sebeple ortaklıktan çıkarma, ancak son çare olarak başvurulabilecek bir yoldur.")


def test_verify_birebir_with_whitespace_collapse():
    r = locate(TEXT, "Taşınmazın devrinin gerçek bir satış olmadığı")
    assert r.durum == "birebir" and TEXT[r.offset:].startswith("Taşınmazın")


def test_verify_normalize_case_and_quotes():
    r = locate(TEXT, "haklı sebeple ortaklıktan ÇIKARMA, ancak son çare")
    assert r.durum == "normalize"
    r = locate(TEXT, "inceleme: haklı sebeple")
    assert r.durum == "normalize"


def test_verify_missing_is_not_verified_and_reports_partial():
    r = locate(TEXT, "Haklı sebeple ortaklıktan çıkarma, her zaman başvurulabilecek bir yoldur")
    assert r.durum == "yok"
    assert r.kapsam_orani > 0.3
    assert r.en_uzun_ortak.startswith("haklı sebeple ortaklıktan çıkarma")
    assert "Haklı sebeple" in r.baglam


def test_verify_wrong_diacritics_is_not_match():
    assert locate(TEXT, "Haksiz sebeple ortakliktan cikarma ancak son care").durum == "yok"


def test_verify_too_short():
    assert locate(TEXT, "satış").durum == "cok_kisa"


# --- rate limit
async def test_bucket_waits_then_proceeds():
    t = [0.0]
    async def sleep(s): t[0] += s
    b = TokenBucket(1, 3.5, clock=lambda: t[0], sleep=sleep)
    await b.acquire()
    await b.acquire()  # ikinci jeton icin ~3.5 sn beklemeli
    assert t[0] == pytest.approx(3.5, abs=0.01)


async def test_bucket_raises_when_wait_exceeds_max():
    t = [0.0]
    async def sleep(s): t[0] += s
    b = TokenBucket(1, 3.5, clock=lambda: t[0], sleep=sleep)
    await b.acquire()
    with pytest.raises(RateLimited) as ei:
        await b.acquire(max_wait=1.0)
    assert ei.value.retry_after == pytest.approx(3.5, abs=0.01)


async def test_bucket_penalize_pauses():
    t = [0.0]
    async def sleep(s): t[0] += s
    b = TokenBucket(1, 3.5, clock=lambda: t[0], sleep=sleep)
    b.penalize(30)
    with pytest.raises(RateLimited) as ei:
        await b.acquire(max_wait=5)
    assert ei.value.source == "upstream-429" and ei.value.retry_after > 29


# --- store
def test_store_doc_roundtrip_and_fts(tmp_path):
    s = Store(tmp_path / "x.sqlite3")
    d = s.put_doc("9", "text/html", b"<p>ham</p>", "Haklı sebeple ortaklıktan çıkarma son çaredir", "u")
    assert s.get_doc("9").md_sha256 == d.md_sha256 and s.get_raw("9") == b"<p>ham</p>"
    assert s.fts
    assert s.fts_search("ortaklıktan çıkarma")[0]["doc_id"] == "9"
    assert s.fts_search('"son çaredir"')[0]["doc_id"] == "9"
    assert s.fts_search("olmayankelime") == []
    # kotu niyetli FTS sorgusu patlamamali
    s.fts_search('" OR * ) (')


def test_store_search_cache_ttl(tmp_path):
    s = Store(tmp_path / "x.sqlite3")
    s.put_search("k", {"a": 1})
    assert s.get_search("k", 60) == {"a": 1}
    assert s.get_search("k", -1) is None


def test_store_ledger_append_only_order(tmp_path):
    s = Store(tmp_path / "x.sqlite3")
    a = s.ledger_add(action="getir", kind="ictihat", ref="1", sha256="aa", detail={"x": 1})
    b = s.ledger_add(action="dogrula", kind="ictihat", ref="1")
    rows = s.ledger_list("1")
    assert [r["id"] for r in rows] == [b, a] and rows[1]["detail"] == {"x": 1}


def test_store_find_meta_by_numbers(tmp_path):
    s = Store(tmp_path / "x.sqlite3")
    s.upsert_meta(doc_id="1", item_type="YARGITAYKARARI", birim_adi="11. Hukuk Dairesi", birim_kodu="H11", esas_no="2021/35162",
                  karar_no="2021/9017", karar_tarihi="2021-10-05", karar_tarihi_str="05.10.2021", karar_turu=None, kesinlesme=None)
    assert [m["doc_id"] for m in s.find_meta("H11", "2021 / 35162", None)] == ["1"]
    assert s.find_meta("H12", "2021/35162", None) == []
    assert s.find_meta("H11", "2021/35163", None) == []


def test_fts_turkish_case_insensitive_recall(tmp_path):
    s = Store(tmp_path / "x.sqlite3")
    s.put_doc("1", "text/html", b"x", "ISPARTA ılık İNCELEME VE KARAR şirket", "u")
    for q in ["isparta", "ısparta", "ISPARTA", "inceleme", "İNCELEME", "ILIK", "ılık", "şirket"]:
        assert s.fts_search(q), q
    assert not s.fts_search("sirket")  # ş/s birlestirilmez (diyakritik korunur)
    hit = s.fts_search("inceleme")[0]
    assert "İNCELEME VE KARAR" in hit["parca"]  # parca ORIJINAL metinden gelir

