"""Karar tarihi saat dilimi (olcum 2026-12-21, esdegerlik-1 ve docs/probe-report.json).

Bedesten `kararTarihi` alanini Turkiye gece yarisinin UTC karsiligi olarak yazar: 26.11.2026 tarihli karar
"2026-11-25T21:00:00.000+00:00" gelir (ayni kayitta kararTarihiStr "26.11.2026"). Tarihin yalniz gun kismini almak her
karari bir gun erken kaydeder: tarih suzgecinde araligin ilk gunu duser, bitisten sonraki gun araliga girer; atif
dogrulamada dogru tarih "uyumsuz", bir gun onceki yanlis tarih "uyumlu" olur (yanlis-pozitif).
"""
import sqlite3

import pytest

from hukuk_mcp.sources.bedesten import parse_decision
from hukuk_mcp.store import Store
from tests import conftest
from tests.test_bedesten_and_server import call


@pytest.mark.parametrize("iso,metin,beklenen", [
    ("2021-06-30T21:00:00.000+00:00", "01.07.2021", "2021-07-01"),
    ("2026-11-25T21:00:00.000+00:00", "26.11.2026", "2026-11-26"),  # probe-report.json satiri
    ("2019-12-31T21:00:00.000+00:00", None, "2020-01-01"),  # yalniz damga: Turkiye gunune cevrilir
    ("2007-01-16T22:00:00.000+00:00", None, "2007-01-17"),  # 2016 oncesi kis saati (+02)
    ("2021-10-05T00:00:00.000+00:00", "05.10.2021", "2021-10-05"),  # kaynagin kendi gun metni esastir
    ("2021-10-05", None, "2021-10-05"),
    (None, "07.11.2007", "2007-11-07"),
    ("bozuk", "", None),
])
def test_karar_tarihi_turkiye_gunudur(iso, metin, beklenen):
    d = parse_decision({"documentId": "1", "kararTarihi": iso, "kararTarihiStr": metin})
    assert d.karar_tarihi == beklenen


@pytest.fixture
def gece_yarisi(monkeypatch):
    """100002 karari 10.02.2020 tarihli; damga kaynaktaki gibi bir onceki gunun 21:00 UTC'si."""
    yeni = [dict(d) for d in conftest.DECISIONS]
    for d in yeni:
        if d["documentId"] == "100002":
            d["kararTarihi"], d["kararTarihiStr"] = "2020-02-09T21:00:00.000+00:00", "10.02.2020"
    monkeypatch.setattr(conftest, "DECISIONS", yeni)


async def test_tarih_suzgeci_araligin_ilk_gununu_dusurmez(server, fake, gece_yarisi):
    r = await call(server, "ictihat_ara", phrase="x", daire="H11", tarih_baslangic="2020-02-10", tarih_bitis="2020-02-10")
    assert [x["id"] for x in r["sonuclar"]] == ["100002"] and r["istemci_tarafi_elenen"] == 1  # yalniz 2021 karari elendi
    r = await call(server, "ictihat_ara", phrase="y", daire="H11", tarih_baslangic="2020-02-01", tarih_bitis="2020-02-09")
    assert r["sonuclar"] == []  # bitisten sonraki gunun karari araliga girmez


async def test_atif_tarihi_kaynagin_gunuyle_karsilastirilir(server, fake, gece_yarisi):
    await call(server, "ictihat_ara", phrase="x", daire="H11")
    dogru = await call(server, "ictihat_dogrula", belge_id="100002", tarih="10.02.2020")
    assert dogru["alanlar"]["tarih"]["uyumlu"] is True and dogru["kunye_durumu"] == "uyumlu"
    yanlis = await call(server, "ictihat_dogrula", belge_id="100002", tarih="09.02.2020")
    assert yanlis["alanlar"]["tarih"]["uyumlu"] is False and yanlis["sonuc"] != "TEYIT_EDILDI"


def test_eski_kayitlarin_tarihi_acilista_duzeltilir(tmp_path):
    yol = tmp_path / "h.sqlite3"
    Store(yol).close()
    db = sqlite3.connect(yol)
    db.execute("INSERT INTO decision_meta(doc_id, item_type, birim_adi, birim_kodu, esas_no, karar_no, karar_tarihi, "
               "karar_tarihi_str, karar_turu, kesinlesme, seen_at) VALUES('9','YARGITAYKARARI','12. Daire','D12','2019/502',"
               "'2021/4385','2021-06-30','01.07.2021',NULL,NULL,'2026-12-21T00:00:00+00:00')")
    db.execute("INSERT INTO decision_meta(doc_id, item_type, birim_adi, birim_kodu, esas_no, karar_no, karar_tarihi, "
               "karar_tarihi_str, karar_turu, kesinlesme, seen_at) VALUES('8','YARGITAYKARARI','12. Daire','D12','2019/1',"
               "'2021/1','2021-06-30','x',NULL,NULL,'2026-12-21T00:00:00+00:00')")  # gun metni yoksa dokunulmaz
    db.commit()
    db.close()
    s = Store(yol)
    assert s.get_meta("9")["karar_tarihi"] == "2021-07-01" and s.get_meta("8")["karar_tarihi"] == "2021-06-30"
    s.close()
    db = sqlite3.connect(yol)  # eski surumlu baska surec sonradan yine kaydirilmis yazarsa: sonraki acilis yine duzeltir
    db.execute("UPDATE decision_meta SET karar_tarihi='2021-06-30' WHERE doc_id='9'")
    db.commit()
    db.close()
    s = Store(yol)
    assert s.get_meta("9")["karar_tarihi"] == "2021-07-01"
    s.close()


async def test_eski_onbellek_kaydi_dogru_gunle_okunur(server, fake, store, gece_yarisi):
    """Olcum 2026-12-21: arama onbellegi ayristirilmis karari saklar; eski kodun yazdigi kayitta karar_tarihi bir gun
    erkendi. Onbellek isabeti kaynagin gun metninden (karar_tarihi_str) yeniden hesaplanir: suzgec dusurmez, onarilmis
    kunye kaydi eski tarihle ezilmez."""
    r = await call(server, "ictihat_ara", phrase="x", daire="H11", tarih_baslangic="2020-02-10", tarih_bitis="2020-02-10")
    assert [x["id"] for x in r["sonuclar"]] == ["100002"]
    with store._lock:  # eski surumun yazdigi bicim: gun kismi UTC'den
        for key, resp in store._db.execute("SELECT key, response FROM search_cache").fetchall():
            store._db.execute("UPDATE search_cache SET response=? WHERE key=?",
                              (resp.replace('"karar_tarihi": "2020-02-10"', '"karar_tarihi": "2020-02-09"'), key))
        store._db.commit()
    r = await call(server, "ictihat_ara", phrase="x", daire="H11", tarih_baslangic="2020-02-10", tarih_bitis="2020-02-10")
    assert r["onbellekten"] is True and [x["id"] for x in r["sonuclar"]] == ["100002"]
    assert store.get_meta("100002")["karar_tarihi"] == "2020-02-10"
