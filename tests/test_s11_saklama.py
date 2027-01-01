"""S11 saklama karari (kullanici, 2026-12-19): uclu, FTS5 dis icerikli.

Markdown ve sikistirilmis ham bayt decision_doc'ta kalir; arama dizini metnin ikinci kopyasini TUTMAZ
(icerksiz FTS5, rowid = decision_doc.rowid). Sema 3; v2 dosyasi ilk acilista yerinde donusur.
"""
import hashlib
import sqlite3

from hukuk_mcp.store import SCHEMA_VERSION, Store, fts_fold

METIN_A = "Tahliye taahhüdü kira sözleşmesiyle aynı anda alınmışsa geçersizdir."
METIN_B = "Kıdem tazminatı hesabında giydirilmiş ücret esas alınır."


def _tablolar(st):
    return {r[0] for r in st._db.execute("SELECT name FROM sqlite_master")}


def test_yeni_depo_icerksiz_dizin_ve_arama(tmp_path):
    st = Store(tmp_path / "h.sqlite3")
    assert SCHEMA_VERSION == 3 and st._db.execute("PRAGMA user_version").fetchone()[0] == 3
    st.put_doc("1", "text/html", b"<p>a</p>", METIN_A, "u1")
    st.put_doc("2", "text/html", b"<p>b</p>", METIN_B, "u2")
    assert "decision_fts_content" not in _tablolar(st)  # metin dizinde ikinci kez yok
    assert st.fts_bicimi == "icerksiz"
    assert [r["doc_id"] for r in st.fts_search("tahliye taahhüdü")] == ["1"]
    assert [r["doc_id"] for r in st.fts_search("giydirilmiş")] == ["2"]
    assert "Tahliye" in st.fts_search("tahliye")[0]["parca"]
    st.close()


def test_guncelleme_eski_terimi_dizinden_siler(tmp_path):
    st = Store(tmp_path / "h.sqlite3")
    st.put_doc("1", "text/html", b"x", METIN_A, "u1")
    st.put_doc("1", "text/html", b"y", METIN_B, "u1")
    assert st.fts_search("tahliye") == [] and [r["doc_id"] for r in st.fts_search("kıdem")] == ["1"]
    assert st._db.execute("SELECT count(*) FROM decision_fts").fetchone()[0] == 1
    st.close()


def _v2_dosyasi(yol):
    db = sqlite3.connect(yol)
    db.executescript("""
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE decision_doc(doc_id TEXT PRIMARY KEY, mime TEXT, markdown TEXT, raw_z BLOB,
      raw_sha256 TEXT, md_sha256 TEXT, fetched_at TEXT, source_url TEXT);
    CREATE VIRTUAL TABLE decision_fts USING fts5(doc_id UNINDEXED, markdown, tokenize='unicode61 remove_diacritics 0');
    """)
    for did, md in (("10", METIN_A), ("11", METIN_B)):
        db.execute("INSERT INTO decision_doc VALUES(?,?,?,?,?,?,?,?)", (did, "text/html", md, b"", "s", hashlib.sha256(md.encode()).hexdigest(), "t", "u"))
        db.execute("INSERT INTO decision_fts VALUES(?,?)", (did, fts_fold(md)))
    db.execute("INSERT INTO meta VALUES('schema_version','2')")
    db.execute("PRAGMA user_version=2")
    db.commit()
    db.close()


def test_v2_dosyasi_yerinde_donusur_veri_kaybolmaz(tmp_path):
    yol = tmp_path / "h.sqlite3"
    _v2_dosyasi(yol)
    st = Store(yol)
    assert st._db.execute("PRAGMA user_version").fetchone()[0] == 3 and st.fts_bicimi == "icerksiz"
    assert "decision_fts_content" not in _tablolar(st)
    assert [r["doc_id"] for r in st.fts_search("tahliye")] == ["10"]
    assert [r["doc_id"] for r in st.fts_search("tazminatı")] == ["11"]
    assert st.get_doc("10").markdown == METIN_A
    st.close()
    st2 = Store(yol)  # ikinci acilis: tekrar donusturmez, ayni sonuc
    assert [r["doc_id"] for r in st2.fts_search("tahliye")] == ["10"]
    st2.close()


def test_icerksiz_desteklenmezse_metinli_dizine_duser(tmp_path, monkeypatch):
    monkeypatch.setattr(Store, "ICERIKSIZ_DENE", False)
    st = Store(tmp_path / "h.sqlite3")
    st.put_doc("1", "text/html", b"x", METIN_A, "u1")
    st.put_doc("1", "text/html", b"y", METIN_B, "u1")
    assert st.fts_bicimi == "metinli" and st.fts_search("tahliye") == []
    assert [r["doc_id"] for r in st.fts_search("kıdem")] == ["1"]
    st.close()


def test_vacuum_sonrasi_esleme_bozulmaz(tmp_path):
    st = Store(tmp_path / "h.sqlite3")
    for i in range(30):  # araya silinen/guncellenen satirlar: rowid bosluklari olussun
        st.put_doc(f"z{i}", "text/html", b"x", f"dolgu metni {i}", "u")
    st._db.execute("DELETE FROM decision_doc WHERE doc_id LIKE 'z1%'")
    st._db.commit()
    st.put_doc("hedef", "text/html", b"x", METIN_A, "u")
    st._db.execute("VACUUM")
    assert [r["doc_id"] for r in st.fts_search("tahliye")] == ["hedef"]
    st.put_doc("hedef", "text/html", b"y", METIN_B, "u")
    assert st.fts_search("tahliye") == [] and [r["doc_id"] for r in st.fts_search("kıdem")] == ["hedef"]
    st.close()
