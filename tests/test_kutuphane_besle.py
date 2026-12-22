"""tools/kutuphane_besle.py (TASARIM 11.2 madde 2): konu sorgulariyla yerel kutuphane besleme.

Sahte upstream ifadeyi yok sayar: YARGITAY aramasi 100001, 100002, 100003 doner; metin 100001 ve 100002'de var, 100003 -> 404.
"""
import importlib.util
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("kutuphane_besle", KOK / "tools" / "kutuphane_besle.py")
kb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kb)


async def test_plan_tekillestirir_onbellegi_atlar_404u_sayar(server, fake, store):
    r = await kb.besle(server, [("ilk", 2), ("ikinci", 5)], max_belge=10, yaz=lambda *_: None)
    assert r["durum"] == "tamam" and r["durus"] is None
    assert r["kimlikler"] == ["100001", "100002", "100003"]
    assert [s["alinan"] for s in r["sorgular"]] == [2, 1]  # ikinci sorgu yalniz yeni olani alir
    assert r["cekilen"] == 2 and r["bulunamadi"] == 1 and r["onbellekten"] == 0
    assert store.get_doc("100001") and store.get_doc("100002")
    once = fake.doc_calls
    r2 = await kb.besle(server, [("ilk", 2), ("ikinci", 5)], max_belge=10, yaz=lambda *_: None)
    assert r2["onbellekten"] == 2 and r2["cekilen"] == 0 and fake.doc_calls == once + 1  # yalniz 404 tekrar denenir


async def test_ust_sinir(server, fake):
    r = await kb.besle(server, [("ilk", 50)], max_belge=1, yaz=lambda *_: None)
    assert r["kimlikler"] == ["100001"] and fake.doc_calls == 1


async def test_429da_durur_kalani_cekmez(server, fake):
    fake.script = [None, 429]  # arama normal, ilk belge 429
    r = await kb.besle(server, [("ilk", 3)], max_belge=10, yaz=lambda *_: None)
    assert r["durum"] == "durdu" and r["durus"] == "rate_limit"
    assert fake.doc_calls == 1 and r["cekilen"] == 0


async def test_aramada_429_durur(server, fake):
    fake.script = [429]
    r = await kb.besle(server, [("ilk", 3), ("ikinci", 3)], max_belge=10, yaz=lambda *_: None)
    assert r["durum"] == "durdu" and r["durus"] == "rate_limit" and fake.search_calls == 1 and fake.doc_calls == 0


async def test_ilerleme_satirlarinda_sorgu_metni_yok(server, fake):
    satirlar = []
    await kb.besle(server, [("gizli muvekkil ifadesi", 2)], max_belge=10, yaz=satirlar.append)
    assert satirlar and not any("gizli" in s for s in satirlar)


async def test_onceki_404ler_atlanir_ve_raporlanir(server, fake):
    r = await kb.besle(server, [("ilk", 3)], max_belge=10, yaz=lambda *_: None)
    assert r["bulunamadi_kimlikler"] == ["100003"]
    once = fake.doc_calls
    r2 = await kb.besle(server, [("ilk", 3)], max_belge=10, yaz=lambda *_: None, atla=set(r["bulunamadi_kimlikler"]))
    assert fake.doc_calls == once and r2["atlanan"] == 1 and r2["onbellekten"] == 2


def test_plan_ayristirma():
    assert kb.plan_coz(["a", "b"], [3, 4]) == [("a", 3), ("b", 4)]
    assert kb.plan_coz(["a"], []) == [("a", 360)]


async def test_ardisik_404de_durur(server, fake):
    # Aramanin dondurdugu kimlikler art arda 404: kaynak davranisi degismis ya da ortuk engel olabilir (2026-12-19 kosu 2).
    fake.script = [None, 404, 404]
    r = await kb.besle(server, [("ilk", 3)], max_belge=10, yaz=lambda *_: None, ardisik_404=2)
    assert r["durum"] == "durdu" and r["durus"] == "ardisik_bulunamadi"
    assert fake.doc_calls == 2 and r["bulunamadi"] == 2
