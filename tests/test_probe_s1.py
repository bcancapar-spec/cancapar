"""S1: probe genisletmesi (TASARIM 17 S1, risk 8 a-h, 15.4). Ag yok; sahte upstream FakeBedesten + yerel sarmalayici."""
import argparse
import importlib.util
import json
import pathlib
import re

import httpx

from tests.conftest import DECISIONS

PROBE_YOLU = pathlib.Path(__file__).parent.parent / "tools" / "probe_endpoints.py"
SPEC = importlib.util.spec_from_file_location("probe_s1", PROBE_YOLU)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)

S1_ADALET = ("S1_kimlik", "S1_numara_tipi", "S1_fmty", "S1_sayfa_boyutu", "S1_tirnak", "S1_mevzuat_tur", "S1_etag")
S1_HEPSI = S1_ADALET + ("S1_portal",)
HUKUMLER = {"DESTEKLENDI", "DESTEKLENMEDI", "OLCULDU", "BELIRSIZ", "OLCULEMEDI"}
YASAK = re.compile("[\u00e2\u00ee\u00fb\u00c2\u00ce\u00db\u2013\u2014]")  # sapkali harf ve uzun/orta tire
ALANLAR = ("esasNoYil", "esasNoSira", "kararNoYil", "kararNoSira")
IZINLI_HOSTLAR = {"bedesten.adalet.gov.tr", "mevzuat.adalet.gov.tr", "karararama.yargitay.gov.tr"}


class Kayit:
    """Her istegi kaydeder; `ozel` None donerse FakeBedesten'e devreder (conftest'e dokunmadan)."""

    def __init__(self, fake, ozel=None):
        self.fake, self.ozel, self.istekler = fake, ozel, []

    def handler(self, request: httpx.Request) -> httpx.Response:
        govde = None
        if request.content:
            try:
                govde = json.loads(request.content)
            except ValueError:
                govde = request.content
        self.istekler.append({"method": request.method, "host": request.url.host, "path": request.url.path,
                              "headers": {k.lower(): v for k, v in request.headers.items()}, "govde": govde})
        if self.ozel is not None:
            r = self.ozel(request, govde)
            if r is not None:
                return r
        return self.fake.handler(request)


async def kos(tmp_path, fake, ozel=None, burst=False):
    k = Kayit(fake, ozel)
    args = argparse.Namespace(out=str(tmp_path / "r.json"), interval=0.0, burst=burst)
    rep = await probe.amain(args, transport=httpx.MockTransport(k.handler))
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    return saved, k, rep


def yeni_probe(fake, ozel=None):
    k = Kayit(fake, ozel)
    return probe.Probe(httpx.MockTransport(k.handler), 0.0), k


def emsal_aramalari(k):
    return [i for i in k.istekler if i["path"] == "/emsal-karar/searchDocuments" and isinstance(i["govde"], dict)]


# --------------------------------------------------------------------------- genel


async def test_s1_bolumleri_hipotez_etiketli_ve_ozette(tmp_path, fake):
    saved, k, rep = await kos(tmp_path, fake, burst=True)
    for key in S1_HEPSI:
        s = saved[key]
        assert s["hipotez"] == "dogrulanmamis", key
        assert s["iddia"].strip() and s["kaynak"].strip(), key
        assert s["hukum"] in HUKUMLER and s["aciklama"].strip(), key
        assert not YASAK.search(json.dumps({x: s[x] for x in ("iddia", "kaynak", "hukum", "aciklama")}, ensure_ascii=False)), key
    ozet = probe.summarize(rep)
    for etiket in ("S1.1", "S1.2", "S1.3", "S1.4", "S1.5", "S1.6a", "S1.6b", "S1.7", "S1.8", "Durdurma"):
        assert etiket in ozet, etiket
    assert not YASAK.search(ozet)
    assert saved["meta"]["durdurma"] == {} and saved["meta"]["ua"] == probe.DURUST_UA
    # sahte upstream bilinen davranisi -> beklenen hukumler
    assert saved["S1_kimlik"]["hukum"] == "DESTEKLENDI" and saved["S1_kimlik"]["onerilen"] == "durust_ua_tek_basina"
    # sahte upstream gercek kaynagin olculen davranisini taklit eder (probe 2026-12-18): alan dize de sayi da olsa uygulanir
    assert saved["S1_numara_tipi"]["hukum"] == "DESTEKLENMEDI"
    assert saved["S1_numara_tipi"]["dize"]["durum"] == saved["S1_numara_tipi"]["sayi"]["durum"] == "filtre_uygulandi"
    assert saved["S1_numara_tipi"]["tarih_filtresi_B"] is False
    assert saved["S1_fmty"]["normal"]["FMTY"] == "OK" and set(saved["S1_fmty"]["bozuk"]) == {"bos_data", "gecersiz_tur"}
    assert saved["S1_fmty"]["gozlem_ozeti"]  # tum kosu boyunca gorulen FMTY degerleri
    assert saved["S1_sayfa_boyutu"]["hukum"] == "BELIRSIZ"  # toplam (3) sayfa boyutundan kucuk
    assert saved["S1_tirnak"]["hukum"] == "DESTEKLENMEDI"
    assert saved["S1_mevzuat_tur"]["hukum"] == "BELIRSIZ" and saved["S1_mevzuat_tur"]["mukerrer_hukum"] == "BELIRSIZ"
    assert saved["S1_etag"]["hukum"] == "DESTEKLENMEDI"
    assert not any("if-none-match" in i["headers"] or "if-modified-since" in i["headers"] for i in k.istekler)
    assert saved["S1_portal"]["hukum"] == "BELIRSIZ"


async def test_durust_ua_tarayici_taklidi_yok_tls_acik(tmp_path, fake):
    saved, k, _ = await kos(tmp_path, fake, burst=True)
    assert re.fullmatch(r"hukuk-mcp-probe/[\w.]+ \(yerel, kisisel kullanim\)", probe.DURUST_UA)
    assert k.istekler and all(i["headers"].get("user-agent") == probe.DURUST_UA for i in k.istekler)
    kaynak = PROBE_YOLU.read_text(encoding="utf-8")
    assert "Mozilla" not in kaynak and "Chrome/" not in kaynak and "Safari/" not in kaynak
    assert "verify=False" not in kaynak
    assert {i["host"] for i in k.istekler} <= IZINLI_HOSTLAR


async def test_mevcut_rapor_anahtarlari_korunur(tmp_path, fake):
    saved, _, _ = await kos(tmp_path, fake, burst=True)
    for key in ("meta", "A_search_basic", "B_date_filter", "C_number_search", "D_birim_and_sort", "E_document",
                "F_mevzuat_discovery", "H_bulk", "G_burst", "G2_mevzuat_1_1s"):
        assert key in saved, key
    h = saved["H_bulk"]
    assert set(h["emsal_page_size"]) == {"100", "500"} and all("total" in v for v in h["emsal_page_size"].values())
    assert h["minimal_headers"]["status"] == 200  # H5 artik S1_kimlik tek basina olcumunden dolar (ayri istek yok)
    assert "data_keys" in h["mevzuat_content"]


# --------------------------------------------------------------------------- S1.1 kimlik


async def test_s1_kimlik_iki_varyant_basliklar_ve_govde(tmp_path, fake):
    saved, k, _ = await kos(tmp_path, fake)
    aramalar = emsal_aramalari(k)
    minimal = [i for i in aramalar if "applicationName" not in i["govde"]]
    assert len(minimal) == 1  # yalniz S1.1 (1) varyanti; H5'in eski ayri istegi kalkti
    assert not ({"origin", "referer", "adaletapplicationname"} & set(minimal[0]["headers"]))
    tam = [i for i in aramalar if "applicationName" in i["govde"]]
    assert tam and all(i["headers"].get("origin") == "https://mevzuat.adalet.gov.tr"
                       and i["headers"].get("referer") == "https://mevzuat.adalet.gov.tr/"
                       and i["headers"].get("adaletapplicationname") == "UyapMevzuat" for i in tam)
    s = saved["S1_kimlik"]
    assert s["durust_ua_arti_kimlik"]["status"] == 200 and s["durust_ua_arti_kimlik"]["calisti"] is True
    assert s["durust_ua_tek_basina"]["status"] == 200 and s["durust_ua_tek_basina"]["item_count"] == 3
    # once tam kimlik, hemen ardindan ayni govdeyle tek basina (403 gelirse onceki olcumler kaybolmasin)
    idx = aramalar.index(minimal[0])
    onceki = aramalar[idx - 1]["govde"]
    assert idx > 0 and onceki.get("applicationName") == "UyapMevzuat"
    assert onceki["data"] == minimal[0]["govde"]["data"]


async def test_s1_kimlik_403_kurumu_durdurur_yeniden_deneme_yok(tmp_path, fake):
    def ozel(req, govde):
        if req.url.path.endswith("/searchDocuments") and "origin" not in req.headers:
            return httpx.Response(403, text="yasak")
        return None

    saved, k, _ = await kos(tmp_path, fake, ozel, burst=True)
    s = saved["S1_kimlik"]
    assert s["durust_ua_tek_basina"]["status"] == 403 and s["durust_ua_tek_basina"]["calisti"] is False
    assert s["hukum"] == "DESTEKLENMEDI" and s["onerilen"] == "durust_ua_arti_kimlik"
    d = saved["meta"]["durdurma"]["adalet.gov.tr"]
    assert d["sebep"] == "403" and d["bolum"] == "S1_kimlik"
    adalet = [i for i in k.istekler if i["host"].endswith("adalet.gov.tr")]
    yasakli = [i for i in adalet if "origin" not in i["headers"]]
    assert len(yasakli) == 1  # 403 sonrasi tekrar yok
    assert adalet[-1] is yasakli[0]  # burst dahil kuruma baska istek gitmedi
    assert saved["G_burst"]["sent"] == 0 and saved["G_burst"].get("atlandi") is True
    assert any(i["host"] == "karararama.yargitay.gov.tr" for i in k.istekler)  # baska kurum etkilenmez
    assert saved["H_bulk"]["minimal_headers"]["status"] == 403


# --------------------------------------------------------------------------- durdurma / yonlendirme


async def test_429_sonrasi_ayni_kuruma_istek_gitmez(tmp_path, fake):
    fake.script = [429]
    saved, k, _ = await kos(tmp_path, fake, burst=True)
    adalet = [i for i in k.istekler if i["host"].endswith("adalet.gov.tr")]
    assert len(adalet) == 1
    d = saved["meta"]["durdurma"]["adalet.gov.tr"]
    assert d["sebep"] == "429" and d["bolum"] == "A_search_basic" and d["status"] == 429
    for key in S1_ADALET:
        assert saved[key]["hukum"] == "OLCULEMEDI", key
    assert saved["meta"]["requests_sent"] == len(k.istekler)  # atlanan istek sayilmaz
    assert "adalet.gov.tr" in probe.summarize(saved)


async def test_dis_hosta_yonlendirme_izlenmez_ve_durdurur(tmp_path, fake):
    def ozel(req, govde):
        if req.url.host == "mevzuat.adalet.gov.tr" and req.url.path == "/":
            return httpx.Response(302, headers={"Location": "https://baska.example.com/x"})
        return None

    saved, k, _ = await kos(tmp_path, fake, ozel)
    assert not any(i["host"] == "baska.example.com" for i in k.istekler)
    assert saved["meta"]["durdurma"]["adalet.gov.tr"]["sebep"] == "yonlendirme_dis_host"
    assert saved["F_mevzuat_discovery"]["site"]["yonlendirme"][0]["konum"].startswith("https://baska.example.com")


async def test_ayni_kurum_icinde_yonlendirme_izlenir_ve_kaydedilir(tmp_path, fake):
    def ozel(req, govde):
        if req.url.host == "mevzuat.adalet.gov.tr" and req.url.path == "/":
            return httpx.Response(302, headers={"Location": "/anasayfa"})
        if req.url.host == "mevzuat.adalet.gov.tr" and req.url.path == "/anasayfa":
            return httpx.Response(200, html="<html><body>ana</body></html>")
        return None

    saved, _, _ = await kos(tmp_path, fake, ozel)
    site = saved["F_mevzuat_discovery"]["site"]
    assert site["status"] == 200
    assert site["yonlendirme"] == [{"status": 302, "konum": "https://mevzuat.adalet.gov.tr/anasayfa"}]
    assert saved["meta"]["durdurma"] == {}


async def test_json_yanitta_captcha_kurumu_durdurur(tmp_path, fake):
    def ozel(req, govde):
        if req.url.path == "/emsal-karar/searchDocuments":
            return httpx.Response(200, json={"data": None, "captchaRequired": True})
        return None

    saved, k, _ = await kos(tmp_path, fake, ozel)
    assert saved["meta"]["durdurma"]["adalet.gov.tr"]["sebep"] == "captcha"
    assert len([i for i in k.istekler if i["host"].endswith("adalet.gov.tr")]) == 1


# --------------------------------------------------------------------------- S1.2 esas/karar dize-sayi


async def test_s1_numara_tipi_dize_calisir_sayi_calismaz(tmp_path, fake):
    def ozel(req, govde):
        if req.url.path != "/emsal-karar/searchDocuments" or not isinstance(govde, dict):
            return None
        d = govde.get("data") or {}
        if "esasNoYil" not in d:
            return None
        if all(isinstance(d[a], str) for a in ALANLAR):
            hit = [x for x in DECISIONS if all(str(x[a]) == d[a] for a in ALANLAR)]
        else:
            hit = []
        return httpx.Response(200, json={"data": {"emsalKararList": hit, "total": len(hit)}, "metadata": {"FMTY": "OK"}})

    saved, k, _ = await kos(tmp_path, fake, ozel)
    s = saved["S1_numara_tipi"]
    assert s["dize"]["durum"] == "filtre_uygulandi" and s["dize"]["hedef_var"] is True
    assert s["sayi"]["durum"] == "bos"
    assert s["hukum"] == "DESTEKLENDI"
    govdeler = [i["govde"]["data"] for i in emsal_aramalari(k) if "esasNoYil" in i["govde"]["data"]]
    assert len(govdeler) == 2
    assert all(isinstance(govdeler[0][a], str) for a in ALANLAR) and all(isinstance(govdeler[1][a], int) for a in ALANLAR)


# --------------------------------------------------------------------------- S1.3 FMTY


async def test_s1_fmty_http_200_icinde_hata(tmp_path, fake):
    def ozel(req, govde):
        if req.url.path == "/emsal-karar/searchDocuments" and isinstance(govde, dict):
            d = govde.get("data") or {}
            if not d or d.get("itemTypeList") != ["YARGITAYKARARI"]:
                return httpx.Response(200, json={"data": None, "metadata": {"FMTY": "ERROR", "FMTE": "Gecersiz istek"}})
        return None

    saved, k, _ = await kos(tmp_path, fake, ozel)
    s = saved["S1_fmty"]
    assert s["normal"]["FMTY"] == "OK"
    assert s["bozuk"]["bos_data"]["status"] == 200 and s["bozuk"]["bos_data"]["FMTY"] == "ERROR"
    assert s["bozuk"]["bos_data"]["FMTE"] == "Gecersiz istek" and s["bozuk"]["bos_data"]["data_null"] is True
    assert s["bozuk"]["gecersiz_tur"]["FMTY"] == "ERROR"
    assert s["hukum"] == "DESTEKLENDI"
    assert {g["FMTY"] for g in s["gozlem_ozeti"]} >= {"OK", "ERROR"}
    assert len([i for i in emsal_aramalari(k) if not i["govde"].get("data")]) == 1  # bozuk istek tekrar edilmez


# --------------------------------------------------------------------------- S1.4 pageSize


def _sentetik(n):
    return [{"documentId": str(900000 + i), "itemType": {"name": "YARGITAYKARARI"}, "birimAdi": "9. Hukuk Dairesi",
             "esasNoYil": 2020, "esasNoSira": i, "kararNoYil": 2021, "kararNoSira": i,
             "kararTarihi": "2021-01-01T00:00:00.000+00:00"} for i in range(n)]


async def test_s1_sayfa_boyutu_tavan_h_olcumunu_yeniden_kullanir(fake):
    havuz = _sentetik(500)

    def ozel(req, govde):
        if req.url.path == "/emsal-karar/searchDocuments" and isinstance(govde, dict) and govde.get("data"):
            size = govde["data"].get("pageSize", 10)
            return httpx.Response(200, json={"data": {"emsalKararList": havuz[:min(size, 50)], "total": 500}, "metadata": {"FMTY": "OK"}})
        return None

    p, k = yeni_probe(fake, ozel)
    await p.part_h([])
    await p.part_s1_sayfa_boyutu()
    await p.http.aclose()
    s = p.report["S1_sayfa_boyutu"]
    assert set(s["olcumler"]) == {"10", "50", "100", "500"}
    assert s["olcumler"]["100"]["returned"] == 50 and s["olcumler"]["10"]["returned"] == 10
    assert s["tavan"] == 50 and s["hukum"] == "OLCULDU"
    assert set(p.report["H_bulk"]["emsal_page_size"]) == {"100", "500"}
    boyutlar = [i["govde"]["data"]["pageSize"] for i in emsal_aramalari(k)]
    assert boyutlar.count(100) == 1 and boyutlar.count(500) == 1  # H olcumu tekrar edilmedi


# --------------------------------------------------------------------------- S1.5 tirnak


async def test_s1_tirnakli_ifade_tam_eslesme(fake):
    toplam = {'"kıdem tazminatı"': 100, "kıdem tazminatı": 400, '"tazminatı kıdem"': 2}

    def ozel(req, govde):
        if req.url.path == "/emsal-karar/searchDocuments" and isinstance(govde, dict) and govde.get("data"):
            ph = govde["data"].get("phrase")
            if ph in toplam:
                return httpx.Response(200, json={"data": {"emsalKararList": DECISIONS[:3], "total": toplam[ph]}, "metadata": {"FMTY": "OK"}})
        return None

    p, k = yeni_probe(fake, ozel)
    await p.part_a()
    await p.part_s1_tirnak()
    await p.http.aclose()
    s = p.report["S1_tirnak"]
    assert (s["tirnakli"]["total"], s["tirnaksiz"]["total"], s["tirnakli_ters_sira"]["total"]) == (100, 400, 2)
    assert s["hukum"] == "DESTEKLENDI"
    assert len(emsal_aramalari(k)) == 3  # tirnakli toplam A'dan; yalniz 2 yeni istek


# --------------------------------------------------------------------------- S1.6 MULGA / mukerrer


async def test_s1_mevzuat_mulga_ve_mukerrer(fake):
    def ozel(req, govde):
        if req.url.path == "/mevzuat/mevzuatTypes":
            return httpx.Response(200, json={"data": [{"name": "KANUN", "description": "Kanun"}, {"name": "MULGA", "description": "Mulga"}],
                                             "metadata": {"FMTY": "SUCCESS"}})
        if req.url.path == "/mevzuat/searchDocuments" and (govde or {}).get("data", {}).get("mevzuatTurList") == ["MULGA"]:
            return httpx.Response(200, json={"data": {"mevzuatList": [{"mevzuatId": 7, "mevzuatNo": "1", "mevzuatAdi": "Eski",
                                                                       "mevzuatTur": {"name": "MULGA"}, "mukerrer": False}],
                                                      "total": 1}})
        return None

    p, k = yeni_probe(fake, ozel)
    await p.part_h([])
    await p.part_s1_mevzuat_tur()
    await p.http.aclose()
    s = p.report["S1_mevzuat_tur"]
    assert "MULGA" in s["tur_listesi"]["kodlar"] and s["hukum"] == "DESTEKLENDI"
    assert s["mulga_aramasi"]["tur_degerleri"] == ["MULGA"]
    assert any("mukerrer" in y for y in s["mukerrer_alanlari"]) and s["mukerrer_hukum"] == "DESTEKLENDI"


async def test_s1_mulga_filtresi_yok_sayilirsa_yanlis_pozitif_yok(fake):
    p, _ = yeni_probe(fake)
    await p.part_h([])
    await p.part_s1_mevzuat_tur()
    await p.http.aclose()
    s = p.report["S1_mevzuat_tur"]
    assert s["mulga_aramasi"]["returned"] == 1  # sahte upstream tur listesini yok sayip KANUN listesini doner
    assert s["hukum"] == "BELIRSIZ"


# --------------------------------------------------------------------------- S1.7 ETag / 304


async def test_s1_etag_304(fake):
    def ozel(req, govde):
        if req.url.path == "/mevzuat/getDocumentContent":
            if req.headers.get("if-none-match") == '"v1"':
                return httpx.Response(304, headers={"ETag": '"v1"'})
            return httpx.Response(200, headers={"ETag": '"v1"'},
                                  json={"data": {"mimeType": "text/html", "content": "PHA+TUFEREUgMTwvcD4="}})
        return None

    p, k = yeni_probe(fake, ozel)
    first = await p.part_a()
    await p.part_e(first)
    await p.part_h(first)
    await p.part_s1_etag()
    await p.http.aclose()
    s = p.report["S1_etag"]
    assert s["mevzuat"]["etag"] == '"v1"' and s["mevzuat"]["kosullu"]["status"] == 304
    assert s["emsal"]["etag"] is None and s["emsal"]["kosullu"] is None  # dogrulayici yoksa kosullu istek yok
    assert s["hukum"] == "DESTEKLENDI"
    assert len([i for i in k.istekler if "if-none-match" in i["headers"]]) == 1


# --------------------------------------------------------------------------- S1.8 yeni Yargitay portali


def _portal(robots, ana):
    def ozel(req, govde):
        if req.url.host != "karararama.yargitay.gov.tr":
            return None
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        if req.url.path == "/":
            return httpx.Response(200, html=ana)
        return httpx.Response(404)

    return ozel


def _portal_istekleri(k):
    return [i for i in k.istekler if i["host"] == "karararama.yargitay.gov.tr"]


async def test_s1_portal_tek_get_captcha_widget_yapisal(fake):
    ana = '<html><head><title>Karar Arama</title></head><body><form><div class="g-recaptcha" data-sitekey="x"></div></form></body></html>'
    p, k = yeni_probe(fake, _portal("User-agent: *\nDisallow: /api/\n", ana))
    await p.part_s1_portal()
    await p.http.aclose()
    s = p.report["S1_portal"]
    istekler = _portal_istekleri(k)
    assert [i["path"] for i in istekler] == ["/robots.txt", "/"]
    assert all(i["method"] == "GET" and i["govde"] is None for i in istekler)
    assert all(not ({"origin", "referer", "adaletapplicationname"} & set(i["headers"])) for i in istekler)
    assert s["robots"]["izin_kok"] is True
    a = s["ana_sayfa"]
    assert a["captcha_widget_var"] is True and a["form_var"] is True and a["baslik"] == "Karar Arama"
    assert s["hukum"] == "BELIRSIZ"  # parametre iddiasi bilerek olculmez


async def test_s1_portal_yalniz_betik_captcha_sayilmaz(fake):
    ana = ('<html><head><script src="https://www.google.com/recaptcha/api.js?render=k"></script></head>'
           "<body><script>grecaptcha.ready(function(){})</script></body></html>")
    p, _ = yeni_probe(fake, _portal("", ana))
    await p.part_s1_portal()
    await p.http.aclose()
    a = p.report["S1_portal"]["ana_sayfa"]
    assert a["captcha_widget_var"] is False and a["captcha_betigi_var"] is True
    assert p.durdurma == {}


async def test_s1_portal_robots_yasaklarsa_ana_sayfa_istenmez(fake):
    p, k = yeni_probe(fake, _portal("User-agent: *\nDisallow: /\n", "<html></html>"))
    await p.part_s1_portal()
    await p.http.aclose()
    s = p.report["S1_portal"]
    assert [i["path"] for i in _portal_istekleri(k)] == ["/robots.txt"]
    assert s["robots"]["izin_kok"] is False and s["ana_sayfa"] is None
