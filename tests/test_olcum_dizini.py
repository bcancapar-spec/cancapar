"""tools/olcum_dizini_kur.py: veri seti metinleriyle AYRI olcum deposu (TASARIM 11.2 madde 0, 15.2, 17.1).

Bedesten onbellegine yazmaz: veri seti metni islenmistir ve teyit yalniz Bedesten metniyle yapilir.
"""
import importlib.util
from pathlib import Path

import pytest

from hukuk_mcp.store import Store
from tests.test_veriseti import kurulu, veri  # noqa: F401  (pytest fiksturleri)

KOK = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("olcum_dizini_kur", KOK / "tools" / "olcum_dizini_kur.py")
od = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(od)


def test_istenen_kimlikler_ayri_depoya_eksikler_raporlanir(kurulu, tmp_path):  # noqa: F811
    kok, _, db = kurulu
    hedef = tmp_path / "olcum" / "olcum.sqlite3"
    r = od.kur(kok, db, ["300001", "500001", "999999", "300001"], hedef, yasak=tmp_path / "home" / "hukuk.sqlite3")
    assert r["istenen"] == 3 and r["yazilan"] == 2 and r["veri_setinde_yok"] == ["999999"]
    st = Store(hedef)
    d = st.get_doc("300001")
    assert d.markdown.startswith("11. Hukuk Dairesi 2021/35162") and d.source_url == "veriseti:300001"
    assert [x["doc_id"] for x in st.fts_search("Hukuk metin", 10)] and st.get_doc("999999") is None
    st.close()


def test_gercek_onbellek_yoluna_yazmaz(kurulu, tmp_path):  # noqa: F811
    kok, _, db = kurulu
    yasak = tmp_path / "home" / "hukuk.sqlite3"
    with pytest.raises(SystemExit):
        od.kur(kok, db, ["300001"], yasak, yasak=yasak)
    assert not yasak.exists()


def test_var_olan_depoya_yazmaz(kurulu, tmp_path):  # noqa: F811
    kok, _, db = kurulu
    hedef = tmp_path / "var.sqlite3"
    hedef.write_bytes(b"")
    with pytest.raises(SystemExit):
        od.kur(kok, db, ["300001"], hedef, yasak=tmp_path / "yok.sqlite3")
