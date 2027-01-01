"""Olay aramasinin canli kolu (kullanici istegi 2026-12-22): arsivde olmayan kararlar resmi siteden, anlamca siralanarak.

Ag yok: resmi site sahte upstream, model sahte kodlayici (tests/test_olay.py).
"""
import asyncio
import json
import sqlite3
import time
from datetime import date

import httpx
import pytest
from fastmcp import Client

pytest.importorskip("numpy")
pytest.importorskip("pyarrow")

from hukuk_mcp import olay as ol  # noqa: E402
from hukuk_mcp import olay_canli as oc  # noqa: E402
from hukuk_mcp import veriseti as vs  # noqa: E402
from hukuk_mcp.server import create_server  # noqa: E402
from hukuk_mcp.sources.bedesten import BedestenClient, Decision  # noqa: E402
from tests import conftest  # noqa: E402
from tests.conftest import _dec, _nosleep  # noqa: E402
from tests.test_faz1b import call  # noqa: E402
from tests.test_olay import OLAY, osrv  # noqa: E402,F401


# ---------------------------------------------------------------- arsivin sonu
def _satir(db, alt, ay, n):
    db.executemany("INSERT INTO kunye(document_id, alt_kume, karar_yil, karar_tarihi) VALUES (?,?,?,?)",
                   [(f"{alt}{ay}{i}", alt, int(ay[:4]), f"{ay}-15") for i in range(n)])


def test_arsivin_eksik_basladigi_ay_gecen_yilin_ayni_ayiyla_bulunur():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE kunye(document_id, alt_kume, karar_yil, karar_tarihi)")
    for ay, n in {"2024-12": 30, "2025-01": 20, "2025-02": 30, "2025-03": 30, "2025-08": 1, "2025-12": 30, "2026-01": 12, "2026-02": 9}.items():
        _satir(db, "yargitay", ay, n)
    for ay, n in {"2025-05": 10, "2026-04": 9, "2026-05": 10}.items():
        _satir(db, "emsal", ay, n)
    b = vs.eksik_baslangici(db)
    assert b["yargitay"] == "2026-01-01"  # Ocak %60, Subat %30: eksik; Aralik tam
    assert b["emsal"] == "2026-06-01"     # son ay tam: eksik, sonraki aydan baslar
    assert "danistay" not in b            # hic satiri yok


# ---------------------------------------------------------------- canli kol
def _yeni(doc_id, birim, es, ks, gun, tip="YARGITAYKARARI"):
    y, a, g = gun.split("-")
    return _dec(doc_id, tip, birim, 2025, es, 2026, ks, f"{gun}T00:00:00.000+00:00", f"{g}.{a}.{y}", f"2025/{es}", f"2026/{ks}")


def _html(birim, es, ks, metin):
    return f"<html><body><b>{birim} 2025/{es} E. , 2026/{ks} K.</b><p>{metin}</p></body></html>".encode()


YENI = [
    _yeni("800001", "3. Hukuk Dairesi", 10, 20, "2026-05-10"),
    _yeni("800002", "9. Hukuk Dairesi", 11, 21, "2026-06-10"),  # listede once (yeni tarih), anlatima uzak
    _yeni("700001", "3. Hukuk Dairesi", 1, 1, "2026-04-01"),    # numarasi arsivde var
]
METIN = {
    "800001": _html("3. Hukuk Dairesi", 10, 20, "I. DAVA Davacı vekili; kiracının taahhüde rağmen dükkanı tahliye etmediğini ileri sürmüştür."),
    "800002": _html("9. Hukuk Dairesi", 11, 21, "I. DAVA Davacı vekili; kıdem ve ücret alacağının ödenmediğini ileri sürmüştür."),
}


@pytest.fixture
def canli(osrv, monkeypatch):
    srv, k, fake, parca = osrv
    monkeypatch.setattr(conftest, "DECISIONS", YENI)
    fake.belgeler = dict(METIN)
    return srv, k, fake, parca


async def ara(srv, **k):
    return await call(srv, "ictihat_onbellekte_ara", **({"sorgu": "tahliye taahhüdü, kira", "olay": OLAY, "daire": ""} | k))


async def test_arsivde_olmayan_karar_resmi_siteden_gelir_ve_anlamca_siralanir(canli, monkeypatch):
    srv, _, fake, _ = canli
    r = await ara(srv, daire="Y")
    assert r["hata"] == "gecersiz_girdi" and fake.search_calls == 0  # gecersiz girdide istek gitmez
    r = await ara(srv, daire="H3")
    x = r["resmi"]
    assert x["durum"] == "tamam" and x["siralama"] == "anlam"
    assert [s["id"] for s in x["sonuclar"]] == ["800001"]  # H9 satiri daire suzgecinde, arsivdeki numarada elendi
    s = x["sonuclar"][0]
    assert s["kaynak"] == "bedesten" and s["teyit"] is False and s["kaynak_url"].endswith("/800001")
    assert (s["esas_no"], s["karar_no"], s["karar_tarihi"], s["birim_kodu"]) == ("2025/10", "2026/20", "2026-05-10", "H3")
    assert "tahliye" in s["parca"]
    assert {s["esas_no"] for s in r["sonuclar"] if s["ilgi_sirasi"] <= 2} == {"2020/1", "2019/3"}  # arsiv kolu ayni


async def test_anlatim_disari_gitmez_arama_ilgi_sirasiyla_ve_arsivin_sonundan_baslar(canli):
    srv, _, fake, _ = canli
    await ara(srv, daire="H3", sorgu="tahliye taahhüdü, kira; TAHLİYE m.352")
    d = fake.last_search_payload["data"]
    assert d["phrase"] == "tahliye taahhüdü kira 352"  # tekrar, noktalama ve tek harf yok
    assert "sortFields" not in d and "sortDirection" not in d and d["pageSize"] == 100
    assert d["kararTarihiStart"] == "2021-07-01T00:00:00.000Z" and d["birimAdi"] == "3. Hukuk Dairesi"
    assert d["itemTypeList"] == ["YARGITAYKARARI"]
    assert "boşalt" not in json.dumps(fake.last_search_payload, ensure_ascii=False)


async def test_ayni_arama_ikinci_kez_aga_cikmaz(canli):
    srv, _, fake, _ = canli
    a = await ara(srv, daire="H3")
    n = (fake.search_calls, fake.doc_calls)
    b = await ara(srv, daire="H3")
    assert (fake.search_calls, fake.doc_calls) == n == (1, 1)  # okunacak yeni karar kalmadi
    assert a["resmi"]["sonuclar"] == b["resmi"]["sonuclar"]


async def test_ilgi_sirali_arama_onbellegi_tarih_sirali_aramayla_karismaz(canli):
    srv, _, fake, _ = canli
    await ara(srv, daire="H3", sorgu="tahliye", yil=2026)
    await call(srv, "ictihat_ara", phrase="tahliye", daire="H3", tarih_baslangic="2026-01-01", tarih_bitis="2026-12-31")
    assert fake.search_calls == 2 and "sortFields" in fake.last_search_payload["data"]


async def test_resmi_false_aga_cikmaz_ve_arsivin_sonunu_soyler(canli):
    srv, _, fake, _ = canli
    r = await ara(srv, daire="H3", resmi=False)
    assert fake.search_calls == fake.doc_calls == 0
    assert r["resmi"] == {"durum": "kapali", "sebep": "resmi=false", "sonuclar": []}
    assert any("2021-07" in n for n in r["notlar"])


@pytest.mark.parametrize("ek,parca", [({"yil": 2020}, "arsiv"), ({"daire": "AYM"}, "AYM"),
                                      ({"sorgu": "kira 10000000146"}, "TCKN"), ({"sorgu": "!!"}, "terim")])
async def test_gerekmeyen_ya_da_gidemeyecek_arama_atlanir(canli, ek, parca):
    srv, _, fake, _ = canli
    r = await ara(srv, **({"daire": "H3"} | ek))
    assert r["resmi"]["durum"] == "atlandi" and parca in r["resmi"]["sebep"] and "10000000146" not in json.dumps(r)
    assert fake.search_calls == 0 and "sonuclar" in r


async def test_hiz_siniri_arsiv_sonucunu_dusurmez(canli):
    srv, _, fake, _ = canli
    fake.script = [429]
    r = await ara(srv, daire="H3")
    assert r["sonuclar"] and r["resmi"]["durum"] == "alinamadi" and r["resmi"]["sonuclar"] == []
    assert "resmi_kol_eksik" in r["uyari_kodlari"] and any("resmi site" in n.lower() for n in r["notlar"])
    assert fake.search_calls == 1  # tekrarlanmaz


async def test_metin_cekerken_kesilirse_gelen_kadari_doner(canli, monkeypatch):
    srv, _, fake, _ = canli
    monkeypatch.setattr(conftest, "DECISIONS", [_yeni("800001", "3. Hukuk Dairesi", 10, 20, "2026-06-10"), _yeni("800005", "3. Hukuk Dairesi", 12, 22, "2026-05-10")])
    fake.script = [None, None, 429]
    r = await ara(srv, daire="H3")
    assert [s["id"] for s in r["resmi"]["sonuclar"]] == ["800001"] and r["resmi"]["durum"] == "kismi"
    assert "resmi_kol_eksik" in r["uyari_kodlari"]


async def test_metni_bulunamayan_karar_atlanir_sira_sonrakine_gecer(canli, monkeypatch):
    srv, _, fake, _ = canli
    monkeypatch.setattr(conftest, "DECISIONS", [_yeni("800009", "3. Hukuk Dairesi", 13, 23, "2026-06-10"), YENI[0]])
    r = await ara(srv, daire="H3")
    assert all(set(s["mevzuat_uyarisi"]) == {"durum", "aciklama"} for s in r["sonuclar"] + r["resmi"]["sonuclar"])  # canli kolda da var
    assert [s["id"] for s in r["resmi"]["sonuclar"]] == ["800001"] and r["resmi"]["durum"] == "tamam"


async def test_cekilen_metin_sayisi_sinirli(canli, monkeypatch):
    srv, _, fake, _ = canli
    monkeypatch.setattr(oc, "BEKLE_SN", 600.0)  # sayi olculuyor, sure degil: yuklu bilgisayarda 0,5 sn ilerleme olmayinca cevap
    monkeypatch.setattr(oc, "YOKLAMA_SN", 60.0)  # eldekiyle donuyor ve test makine hizina gore dusuyordu; sureyi asagidaki testler olcer
    cok = [_yeni(f"81{i:04}", "3. Hukuk Dairesi", 100 + i, 200 + i, f"2026-05-{i + 1:02}") for i in range(20)]
    monkeypatch.setattr(conftest, "DECISIONS", cok)
    fake.belgeler = {d["documentId"]: _html("3. Hukuk Dairesi", 1, 1, f"Kira tahliye {d['documentId']}") for d in cok}
    r = await ara(srv, daire="H3")
    x = r["resmi"]
    n = x["okunan"]
    assert n == fake.doc_calls == oc.METIN < x["arsivde_olmayan"] == 10  # sahte site 10 satir doner
    assert len(x["sonuclar"]) == 1 and x["sonuclar"][0]["benzer_karar_sayisi"] == n - 1  # ayni metin tek satira iner
    assert any("tekrarla" in m for m in r["notlar"])  # kalanlarin okunabilecegi soylenir
    r = await ara(srv, daire="H3")
    assert r["resmi"]["okunan"] == 10 == fake.doc_calls and not any("tekrarla" in m for m in r["notlar"])


async def test_sure_dolunca_beklenmez(osrv, monkeypatch):
    _, k, _, (ayar, st, _) = osrv

    async def asili(request):
        await asyncio.sleep(30)

    monkeypatch.setattr(oc, "BEKLE_SN", 0.3)
    cl = BedestenClient(ayar, transport=httpx.MockTransport(asili), sleep=_nosleep)
    srv = create_server(ayar, store=st, client=cl, kodlayici=lambda: k)
    t = time.monotonic()
    r = await ara(srv, daire="H3")
    assert time.monotonic() - t < 10 and r["sonuclar"]
    assert r["resmi"]["durum"] == "suruyor" and r["resmi"]["okunan"] == 0 and r["resmi"]["sonuclar"] == []


def _kapili_site(k, fake, ayar, st, monkeypatch, adet):
    """Karar metnini ancak `srv.kapi` izin verdikce veren site; testler sureye degil izne bakar. Hepsi arsivde yok."""
    cok = [_yeni(f"82{i:04}", "3. Hukuk Dairesi", 100 + i, 200 + i, f"2026-05-{i + 1:02}") for i in range(adet)]
    monkeypatch.setattr(conftest, "DECISIONS", cok)
    monkeypatch.setattr(oc, "BEKLE_SN", 0.1)
    monkeypatch.setattr(oc, "YOKLAMA_SN", 0.02)
    fake.belgeler = {d["documentId"]: _html("3. Hukuk Dairesi", d["esasNoSira"], d["kararNoSira"], f"Kira tahliye {d['documentId']}") for d in cok}
    kapi = asyncio.Semaphore(0)

    async def handler(request):
        if request.url.path.endswith("/getDocumentContent"):
            await kapi.acquire()
        return fake.handler(request)

    cl = BedestenClient(ayar, transport=httpx.MockTransport(handler), sleep=_nosleep)
    srv = create_server(ayar, store=st, client=cl, kodlayici=lambda: k)
    srv.istemci, srv.kapi = cl, kapi
    return srv


def _izin(srv, n):
    for _ in range(n):
        srv.kapi.release()


async def _bekle(kosul, sn=20.0):
    son = time.monotonic() + sn
    while not kosul() and time.monotonic() < son:
        await asyncio.sleep(0.02)
    assert kosul()


async def _kira(c, sorgu="tahliye taahhüdü, kira"):
    return (await c.call_tool("ictihat_onbellekte_ara", {"sorgu": sorgu, "olay": OLAY, "daire": "H3"})).structured_content


async def test_cevap_erken_doner_kalan_kararlar_arkada_okunur(osrv, monkeypatch):
    """Kullanici istegi 2026-12-23 (hiz): arsiv sonucu hazirken resmi sitenin 6 saniyelik araliklari beklenmez."""
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 4)
    async with Client(srv) as c:
        _izin(srv, 2)
        r = await _kira(c)
        x = r["resmi"]
        assert r["sonuclar"] and x["durum"] == "suruyor" and x["okunan"] <= 2
        assert "resmi_kol_suruyor" in r["uyari_kodlari"] and "resmi_kol_eksik" not in r["uyari_kodlari"]
        assert any("arka planda" in n and "ayni aramayi" in n for n in r["notlar"])
        _izin(srv, 2)
        await _bekle(lambda: fake.doc_calls == 4)
        monkeypatch.setattr(oc, "BEKLE_SN", 20.0)
        r = await _kira(c)
        assert r["resmi"]["durum"] == "tamam" and r["resmi"]["okunan"] == 4 == fake.doc_calls and fake.search_calls == 1
        assert not any("arka planda" in n for n in r["notlar"])


async def test_arka_plan_baska_arac_calisirken_siteye_gitmez(osrv, monkeypatch):
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 6)
    basladi, bitsin = asyncio.Event(), asyncio.Event()

    @srv.tool(name="uzun_is")
    async def uzun_is() -> dict:
        basladi.set()
        await bitsin.wait()
        return {}

    async with Client(srv) as c:
        assert (await _kira(c))["resmi"]["durum"] == "suruyor"
        g = asyncio.create_task(c.call_tool("uzun_is", {}))
        await basladi.wait()
        _izin(srv, 10)
        await asyncio.sleep(0.5)
        assert fake.doc_calls <= 1  # yalniz yoldaki istek
        bitsin.set()
        await g
        await _bekle(lambda: fake.doc_calls == 6)


async def test_yeni_olay_aramasi_oncekinin_okumasini_birakir(osrv, monkeypatch):
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 8)
    async with Client(srv) as c:
        assert (await _kira(c))["resmi"]["durum"] == "suruyor"
        assert (await _kira(c, "kira 10000000146"))["resmi"]["durum"] == "atlandi"
        _izin(srv, 10)
        await asyncio.sleep(0.5)
        assert fake.doc_calls <= 1


async def test_ayni_anda_yapilan_iki_aramanin_okumasi_da_birakilir(osrv, monkeypatch):
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 8)
    async with Client(srv) as c:
        iki = await asyncio.gather(_kira(c), _kira(c, "tahliye taahhüdü, kira, kiracı"))
        assert [r["resmi"]["durum"] for r in iki] == ["suruyor", "suruyor"]
        assert (await _kira(c, "kira 10000000146"))["resmi"]["durum"] == "atlandi"
        _izin(srv, 20)
        await asyncio.sleep(0.6)
        assert fake.doc_calls <= 2


async def test_tekrar_hazir_kararlari_verir_fazlasi_ancak_yeniden_istenince_okunur(osrv, monkeypatch):
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 12)
    monkeypatch.setattr(oc, "METIN", 3)
    async with Client(srv) as c:
        assert (await _kira(c))["resmi"]["durum"] == "suruyor"
        _izin(srv, 3)
        await _bekle(lambda: fake.doc_calls == 3)
        monkeypatch.setattr(oc, "BEKLE_SN", 20.0)
        r = await _kira(c)  # dorduncu metin kapida beklerken cevap doner
        assert r["resmi"]["durum"] == "tamam" and r["resmi"]["okunan"] == 3 and any("siradakiler" in n for n in r["notlar"])
        _izin(srv, 1)
        await _bekle(lambda: fake.doc_calls == 4)
        _izin(srv, 1)
        await asyncio.sleep(0.5)
        assert fake.doc_calls == 4  # cevaptan sonra fazladan istek yok
        # Dorduncu metnin kaydi bitmeden sorulursa suren okumaya katilinir ve hakki bu arama kullanir: sureye degil kayda bakilir.
        await _bekle(lambda: sum(st.get_doc(i) is not None for i in fake.belgeler) == 4)
        await srv.kapi.acquire()
        r = await _kira(c)
        assert r["resmi"]["durum"] == "suruyor" and r["resmi"]["okunan"] == 4 and any("arka planda" in n for n in r["notlar"])
        _izin(srv, 3)
        await _bekle(lambda: fake.doc_calls == 7)


async def test_arka_plan_hiz_sirasina_girip_one_gecmez(osrv, monkeypatch):
    """Arka plan siteye yalniz sira bosken gider; avukatin bekledigi istek en cok bir aralik bekler."""
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 6)
    kova = {"sonraki_istek_sn": 4.0}
    monkeypatch.setattr(srv.istemci.bucket, "snapshot", lambda: dict(kova))
    async with Client(srv) as c:
        assert (await _kira(c))["resmi"]["durum"] == "suruyor"
        _izin(srv, 10)
        await asyncio.sleep(0.5)
        assert fake.doc_calls <= 1
        kova["sonraki_istek_sn"] = 0.0
        await _bekle(lambda: fake.doc_calls == 6)


async def test_arama_iptal_edilirse_site_okumasi_da_durur(osrv, monkeypatch):
    _, k, fake, (ayar, st, _) = osrv
    srv = _kapili_site(k, fake, ayar, st, monkeypatch, 8)
    monkeypatch.setattr(oc, "BEKLE_SN", 60.0)
    async with Client(srv) as c:
        g = asyncio.create_task(_kira(c))
        await _bekle(lambda: fake.search_calls == 1)
        await asyncio.sleep(0.7)
        g.cancel()
        with pytest.raises(asyncio.CancelledError):
            await g
        await asyncio.sleep(0.3)
        _izin(srv, 10)
        await asyncio.sleep(0.5)
        assert fake.doc_calls <= 1


async def test_metinler_icin_durma_istegi_kaynaga_gitmeden_uygulanir():
    plan, _ = oc.planla("tahliye taahhüdü, kira", "H3", False, 0, 0, {"yargitay": "2026-01-01"}, date(2026, 12, 22))
    t, cekilen = oc.Toplanan(plan=plan), []

    async def liste(p):
        return [_k(f"a{i}") for i in range(5)]

    async def metin(i):
        cekilen.append(i)
        return "metin " + i, False

    async def eski(ids):
        return set()

    async def sira():
        return len(cekilen) < 2

    await oc.topla(t, liste, metin, eski, sira)
    assert cekilen == ["a0", "a1"] and t.durum == "kismi" and t.kalan == 3 and t.hak == oc.METIN - 2


async def test_model_yoksa_resmi_kararlar_sitenin_sirasiyla_gelir(canli):
    _, _, _, (ayar, st, cl) = canli

    def yok():
        raise ol.ModelYok("model dosyasi bulunamadi")

    r = await ara(create_server(ayar, store=st, client=cl, kodlayici=yok), daire="H3")
    assert r["resmi"]["siralama"] == "kelime" and [s["id"] for s in r["resmi"]["sonuclar"]] == ["800001"]


async def test_resmi_kararin_vektoru_arsiv_satiriyla_karismaz(canli, monkeypatch):
    """Arsivde kimlik satir numarasi (1, 2, ...), resmi kararda belge numarasidir; ikisi ayni sayi olabilir."""
    srv, _, fake, _ = canli
    monkeypatch.setattr(conftest, "DECISIONS", [_yeni(str(i), "3. Hukuk Dairesi", i, i, "2026-05-10") for i in (1, 2, 3)])
    fake.belgeler = {str(i): _html("3. Hukuk Dairesi", i, i, "I. DAVA Davacı vekili; velayet ve soyad.") for i in (1, 2, 3)}
    r = await ara(srv, daire="H3")
    assert r["resmi"]["sonuclar"] and all("velayet" in s["parca"] for s in r["resmi"]["sonuclar"])
    assert all("velayet" not in s["parca"] for s in r["sonuclar"])


# ---------------------------------------------------------------- okuma sirasi
def _k(kimlik):
    return Decision(kimlik, "YARGITAYKARARI", "3. Hukuk Dairesi", "H3", "2025/1", "2026/1", "2026-05-10", "10.05.2026", None, None)


async def _topla(liste, onbellek=frozenset()):
    metinler = []
    plan, _ = oc.planla("tahliye taahhüdü, kira", "H3", False, 0, 0, {"yargitay": "2026-01-01"}, date(2026, 12, 22))

    async def ara_(p):
        return [_k(i) for i in liste]

    async def metin(i):
        metinler.append(i)
        return "metin " + i, i in onbellek

    async def eski(ids):
        return set()

    t = oc.Toplanan(plan=plan)
    await oc.topla(t, ara_, metin, eski)
    return t, metinler


async def test_onbellekteki_metin_haktan_sayilmaz_arama_tekrarlandikca_derinlesir():
    liste = [f"a{i}" for i in range(30)]
    t, ilk = await _topla(liste)
    assert ilk == liste[:oc.METIN] and t.kalan == 30 - oc.METIN
    t, iki = await _topla(liste, onbellek=set(ilk))
    assert iki == liste[:2 * oc.METIN] and len(t.kararlar) == 2 * oc.METIN and t.kalan == 30 - 2 * oc.METIN


def test_ifadede_kelime_sayisi_sinirli():
    assert len(oc.ifade(" ".join(f"terim{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(40))).split()) == oc.KELIME


# ---------------------------------------------------------------- arsiv listesine gore yeri
def test_arsive_gore_sira_ayni_modelin_puaniyla_bulunur():
    arsiv = [("yeniden", 0.6), ("yeniden", 0.5), ("yeniden", 0.4), ("ilk", 0.9)]  # ilk: kucuk modelin puani, karsilastirilmaz
    assert [oc.arsive_gore_sira(("yeniden", p), arsiv) for p in (0.7, 0.45, 0.4, 0.3)] == [1, 3, 3, None]
    assert oc.arsive_gore_sira(("yeniden", 0.5), [("ilk", 0.9)]) is None and oc.arsive_gore_sira(None, arsiv) is None


async def test_yeni_kararin_arsiv_listesindeki_yeri_yazilir(canli, monkeypatch):
    srv, _, fake, _ = canli
    monkeypatch.setattr(conftest, "DECISIONS", [_yeni("800001", "3. Hukuk Dairesi", 10, 20, "2026-05-10"), _yeni("800003", "3. Hukuk Dairesi", 14, 24, "2026-06-10")])
    fake.belgeler["800001"] = _html("3. Hukuk Dairesi", 10, 20, "I. DAVA Davacı; kira yeri boşaltılmamıştır.")  # iki eksen de: 1,00
    fake.belgeler["800003"] = _html("3. Hukuk Dairesi", 14, 24, "I. DAVA Zeplin hangarı.")                      # hicbiri: 0,58
    r = await ara(srv, daire="H3", limit=2)  # arsiv listesi: 1,00 ve 0,95
    assert len(r["sonuclar"]) == 2
    x = r["resmi"]["sonuclar"]
    assert [s["id"] for s in x] == ["800001", "800003"]  # sitede once gelen uzak karar sona iner
    assert x[0]["arsive_gore_sira"] == 1 and x[1]["arsive_gore_sira"] is None
    assert any("arsive_gore_sira" in n for n in r["notlar"]) and "yakinlik" not in r["dilim"]


async def test_yeni_kararlar_da_en_yeniden_eskiye_dizilir_uzak_olan_yeniyse_de_sonda_kalir(canli, monkeypatch):
    srv, _, fake, _ = canli
    monkeypatch.setattr(conftest, "DECISIONS", [_yeni(f"80000{i}", "3. Hukuk Dairesi", 10 + i, 20 + i, t) for i, t in
                                                ((1, "2026-05-10"), (3, "2026-07-10"), (5, "2026-06-10"))])
    fake.belgeler["800001"] = _html("3. Hukuk Dairesi", 11, 21, "I. DAVA Davacı; kira yeri boşaltılmamıştır.")
    fake.belgeler["800003"] = _html("3. Hukuk Dairesi", 13, 23, "I. DAVA Zeplin hangarı.")
    fake.belgeler["800005"] = _html("3. Hukuk Dairesi", 15, 25, "I. DAVA Davacı; kiracı kira yerini tahliye etmemiştir, tanık dinlenmiştir.")
    x = (await ara(srv, daire="H3", limit=2))["resmi"]["sonuclar"]
    assert [s["id"] for s in x] == ["800005", "800001", "800003"]
    assert sorted(s["ilgi_sirasi"] for s in x[:2]) == [1, 2] and x[2]["ilgi_sirasi"] == 3 and x[2]["arsive_gore_sira"] is None


async def test_modelsiz_sirada_arsive_gore_yer_soylenmez(canli):
    _, _, _, (ayar, st, cl) = canli

    def yok():
        raise ol.ModelYok("model dosyasi bulunamadi")

    r = await ara(create_server(ayar, store=st, client=cl, kodlayici=yok), daire="H3")
    assert "arsive_gore_sira" not in r["resmi"]["sonuclar"][0] and not any("arsive_gore_sira" in n for n in r["notlar"])
