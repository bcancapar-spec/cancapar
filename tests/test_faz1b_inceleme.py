"""Bagimsiz inceleme bulgulari (618c934..7a31a0d) icin regresyon testleri. Ag yok; sahte upstream."""
import asyncio
import json

import httpx
import pytest
from fastmcp import Client

from hukuk_mcp.ids import parse_karar_id
from hukuk_mcp.singleflight import SingleFlight
from tests.test_faz1b import _list_handler, _r, _swap, call

GIZLI = "Ahmet Yilmaz 10000000146 kira"


def _counting(server, fake):
    seen = []

    def handler(req):
        seen.append(req.url.path)
        return fake.handler(req)

    _swap(server, handler)
    return seen


# ------------------------------------------------------------------ 1: kunye yolu serbest metni upstream'e ve diske goturmez
@pytest.mark.parametrize("alan", ["esas_no", "karar_no"])
async def test_dogrula_rejects_free_text_case_numbers_before_network(server, fake, settings, alan):
    seen = _counting(server, fake)
    r = await call(server, "ictihat_dogrula", daire="H11", **{alan: GIZLI})
    assert r["hata"] == "gecersiz_girdi" and alan in r["alanlar"]
    assert "Ahmet" not in json.dumps(r, ensure_ascii=False) and "10000000146" not in json.dumps(r)
    assert seen == []  # ag'a gitmedi
    blob = b"".join(f.read_bytes() for f in settings.home.iterdir() if f.is_file())
    assert b"10000000146" not in blob and b"Ahmet" not in blob


async def test_dogrula_kunye_path_still_accepts_real_case_numbers(server):
    r = await call(server, "ictihat_dogrula", daire="HGK", esas_no=" 2007 / 5-859 ", karar_no="2007/987")
    assert r.get("hata") is None


# ------------------------------------------------------------------ 2: farkli mahkemenin ayni numarali karari birlestirilmez
IST = "İstanbul Bölge Adliye Mahkemesi 5. Hukuk Dairesi"
ANK = "Ankara Bölge Adliye Mahkemesi 5. Hukuk Dairesi"


async def test_dedup_keeps_same_numbers_from_different_courts_apart(server):
    rows = [_r("610001", 2021, 5, 2021, 6, item="ISTINAFHUKUK", birim=IST),
            _r("610002", 2021, 5, 2021, 6, item="ISTINAFHUKUK", birim=ANK)]
    _swap(server, _list_handler({1: rows}, 2))
    r = await call(server, "ictihat_ara", phrase="bam", mahkeme="ISTINAF")
    assert [s["id"] for s in r["sonuclar"]] == ["610001", "610002"]
    assert all("belge_idleri" not in s for s in r["sonuclar"]) and "kunye_tekillestirildi" not in r["uyari_kodlari"]


async def test_dogrula_does_not_confirm_istinaf_court_by_daire_code_alone(server, fake, store):
    store.upsert_meta(doc_id="100001", item_type="ISTINAFHUKUK", birim_adi=ANK, birim_kodu="H5", esas_no="2021/5",
                      karar_no="2021/6", karar_tarihi="2021-10-05", karar_tarihi_str="05.10.2021", karar_turu=None, kesinlesme=None)
    fake.belgeler["100001"] = "<p>T.C.<br>ANKARA<br>BÖLGE ADLİYE MAHKEMESİ<br>5. HUKUK DAİRESİ</p><p>ESAS NO : 2021/5<br>KARAR NO : 2021/6</p>".encode()
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire=IST, esas_no="2021/5")
    assert r["sonuc"] != "TEYIT_EDILDI" and r["alanlar"]["daire"]["uyumlu"] is not True
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire="5. Hukuk Dairesi", esas_no="2021/5")
    assert r["sonuc"] != "TEYIT_EDILDI"  # kod tek basina istinafta mahkemeyi ayirt etmez
    r = await call(server, "ictihat_dogrula", belge_id="100001", daire=ANK, esas_no="2021/5")
    assert r["sonuc"] == "TEYIT_EDILDI" and r["alanlar"]["daire"]["uyumlu"] is True


# ------------------------------------------------------------------ 3: bilinmeyen parametre adi yankilanmaz
async def test_unknown_argument_name_is_not_echoed(server):
    async with Client(server) as c:
        r = await c.call_tool("ictihat_getir", {"belge_id": "100001", "Ahmet Yilmaz 12345678950": 1}, raise_on_error=False)
    d = r.structured_content
    assert d["hata"] == "gecersiz_girdi"
    assert "Ahmet" not in json.dumps(d, ensure_ascii=False) and "12345678950" not in json.dumps(d)


# ------------------------------------------------------------------ 4: onbellek isabeti ayni uyarilari verir
async def test_cached_search_keeps_warning_codes(server):
    _swap(server, _list_handler({1: [_r("620001", 2021, 1, 2021, 2, item="DANISTAYKARAR", birim="8. Daire")]}, 1))
    a = await call(server, "ictihat_ara", phrase="onbellek uyari")
    b = await call(server, "ictihat_ara", phrase="onbellek uyari")
    assert b["onbellekten"] is True
    assert "istenmeyen_tur" in a["uyari_kodlari"] and "istenmeyen_tur" in b["uyari_kodlari"]
    assert [n for n in a["notlar"] if "Istenmeyen" in n] == [n for n in b["notlar"] if "Istenmeyen" in n] != []


# ------------------------------------------------------------------ 5: arama satiri kimligi ile getir kimligi tek gramer
async def test_id_from_search_is_accepted_by_getir(server, fake):
    _swap(server, _list_handler({1: [_r("3.5", 2021, 1, 2021, 2)]}, 1))
    r = await call(server, "ictihat_ara", phrase="nokta")
    assert r["sonuclar"][0]["id"] == "3.5"
    _swap(server, fake.handler)
    g = await call(server, "ictihat_getir", belge_id="3.5")
    assert g.get("hata") != "gecersiz_girdi"


@pytest.mark.parametrize("bad", [".", "..", "../1", "a/b"])
def test_dot_only_and_path_ids_still_rejected(bad):
    with pytest.raises(Exception):
        parse_karar_id(bad)


# ------------------------------------------------------------------ 6: takipci kendisi de iptal edildiyse isi yeniden calistirmaz
async def test_singleflight_follower_cancelled_with_leader_does_not_rerun():
    sf, runs, gate = SingleFlight(), [], asyncio.Event()

    async def work():
        runs.append(1)
        await gate.wait()
        return 7

    t1 = asyncio.create_task(sf.do("k", work))
    await asyncio.sleep(0)
    t2 = asyncio.create_task(sf.do("k", work))
    await asyncio.sleep(0)
    t1.cancel()
    t2.cancel()
    await asyncio.sleep(0)
    gate.set()
    res = await asyncio.wait_for(asyncio.gather(t1, t2, return_exceptions=True), 2)
    assert all(isinstance(x, asyncio.CancelledError) for x in res), res
    assert len(runs) == 1 and sf.inflight() == 0


# ------------------------------------------------------------------ 8: daire filtresi donen satirlarda dogrulanir
async def test_daire_filter_is_verified_on_returned_rows(server):
    rows = [_r("630001", 2021, 1, 2021, 2, birim="11. Hukuk Dairesi"), _r("630002", 2021, 3, 2021, 4, birim="3. Hukuk Dairesi")]
    _swap(server, _list_handler({1: rows}, 2))
    r = await call(server, "ictihat_ara", phrase="daire", daire="H11")
    assert [s["id"] for s in r["sonuclar"]] == ["630001"]
    assert r["filtre_kapsami"] == "yalniz_bu_sayfa" and "filtre_istemci_tarafi" in r["uyari_kodlari"]
    assert r["istemci_tarafi_elenen"] == 1 and any("daire" in n.lower() for n in r["notlar"])
