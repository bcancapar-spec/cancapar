"""Defter alintinin metnini tutmaz, yalniz SHA-256 ozetini (kullanici karari 2026-12-19).

Alinti muvekkil adi ya da dosya bilgisi icerebilir; teyit defteri kalici oldugu icin metin yazilmaz.
Eski satirlardaki alinti_ilk80 alani ilk acilista silinir.
"""
import hashlib
import json
import sqlite3

from fastmcp import Client

from hukuk_mcp.store import Store

ALINTI = "Kira sözleşmesiyle aynı anda alınan tahliye taahhüdü geçersizdir."
METIN = "3. Hukuk Dairesi 2022/1 E. , 2023/2 K.\n\nV. TEMYİZ\n3. Gerekçe\n" + ALINTI + "\nVI. SONUÇ:\nBozma.\n"


async def test_dogrula_defterine_alinti_metni_yazilmaz(server, store):
    store.upsert_meta(doc_id="700002", item_type="YARGITAYKARARI", birim_adi="3. Hukuk Dairesi", birim_kodu="H3",
                      esas_no="2022/1", karar_no="2023/2", karar_tarihi="2023-01-10", karar_tarihi_str="10.01.2023",
                      karar_turu=None, kesinlesme=None)
    store.put_doc("700002", "text/html", METIN.encode(), METIN, "https://mevzuat.adalet.gov.tr/ictihat/700002")
    async with Client(server) as c:
        r = await c.call_tool("ictihat_dogrula", {"belge_id": "700002", "alinti": ALINTI}, raise_on_error=False)
    out = r.structured_content
    satir = store.ledger_list("700002")[0]
    assert satir["id"] == out["defter_no"]
    assert "alinti_ilk80" not in satir["detail"]
    assert satir["detail"]["alinti_sha256"] == hashlib.sha256(ALINTI.encode()).hexdigest()
    ham = store._db.execute("SELECT detail FROM ledger WHERE id=?", (satir["id"],)).fetchone()[0]
    assert "Kira" not in ham and "taahh" not in ham


def test_eski_satirdaki_alinti_ilk80_silinir(tmp_path):
    yol = tmp_path / "h.sqlite3"
    st = Store(yol)
    st.ledger_add(action="dogrula", kind="ictihat", ref="1", detail={"sonuc": "TEYIT_EDILDI", "alinti_sha256": "ab", "alinti_ilk80": "Müvekkil Ali"})
    st.ledger_add(action="getir", kind="ictihat", ref="1", detail={"sayfa": 1})
    st.close()
    st2 = Store(yol)
    d = [json.loads(r[0]) for r in st2._db.execute("SELECT detail FROM ledger ORDER BY id")]
    assert d == [{"sonuc": "TEYIT_EDILDI", "alinti_sha256": "ab"}, {"sayfa": 1}]
    st2.close()
