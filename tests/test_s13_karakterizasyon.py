"""S13 karakterizasyon testleri: NOTICE kapsamindaki uc parcanin (jeton kovasi, daire esleme listesi, Bedesten
istek/yanit kodu) ozgun koda cevrilmesinden ONCE davranisi altin dosyaya yazilir; cevirmeden SONRA birebir ayni kalir.

Altin dosya: tests/data/s13_karakterizasyon.json (eski koddan bir kez uretildi; elle duzenlenmez).
Yeniden uretmek gerekirse (bilincli davranis degisikligi): `python -m tests.test_s13_karakterizasyon --uret`.
"""
import asyncio
import json
import pathlib
import sys

import httpx

ALTIN = pathlib.Path(__file__).parent / "data" / "s13_karakterizasyon.json"


# ------------------------------------------------------------------ daire esleme
def _birim_girdileri() -> list[str]:
    from hukuk_mcp.normalize import BIRIM_NAMES, tr_lower
    g: list[str] = ["", "   ", "foo", "ALL", "H", "D", "X1", "H0", "H24", "C24", "D18", "D0", "AYIM4"]
    for kod, ad in BIRIM_NAMES.items():
        g += [kod, kod.lower(), f" {kod} ", f"{kod[:1]} {kod[1:]}", ad, ad.upper(), tr_lower(ad), f"  {ad}  ".replace(" ", "  "),
              f"Yargıtay {ad}", f"Danıştay {ad}", f"{ad} Kararı", f"{ad}'nin"]
    for n in range(0, 31):
        g += [f"{n}. HD", f"{n}.HD", f"{n} HD", f"{n}. H.D.", f"{n}.hd", f"{n}. Hukuk D.", f"{n}. Hukuk Daireleri",
              f"{n}. CD", f"{n}. C.D.", f"{n}.cd", f"{n}. Ceza D.", f"{n}. Daire", f"{n} Daire", f"{n}.Daire", f"{n}. daire başkanlığı",
              f"İstanbul Bölge Adliye Mahkemesi {n}. Hukuk Dairesi", f"Ankara BAM {n}. Ceza Dairesi",
              f"İzmir Bölge İdare Mahkemesi {n}. İdari Dava Dairesi", f"Askeri Yüksek İdare Mahkemesi {n}. Daire",
              f"{n}. HDY", f"{n}. HDS", f"{n}. H.D.si", f"{n}. CDE"]
    g += ["Yargıtay HGK", "HGK kararı", "hgk", "Hgk", "Hukuk Genel Kurulu Kararı", "Danıştay Büyük Gen.Kur.", "Büyük Gen. Kur.",
          "Danıştay İdari Dava Daireleri Kurulu", "İDDK", "iddk", "VDDK", "İçtihadı Birleştirme", "İçtihatları Birleştirme Kurulu",
          "Yargıtay İçtihatları Birleştirme Büyük Genel Kurulu", "Askeri Yüksek İdare Mahkemesi", "AYİM 1. Daire", "ayım",
          "Başkanlar Kurulu", "Ceza Daireleri Başkanlar Kurulu", "Hukuk Daireleri Başkanlar Kurulu Kararı", "Büyük Genel Kurulu",
          "İdari İşler Kurulu", "Vergi Dava Daireleri Kurulu", "Askeri Yüksek İdare Mahkemesi Başsavcılığı",
          "Askeri Yüksek İdare Mahkemesi Daireler Kurulu", "HGK/CGK", "CGK-HGK", "11. Hukuk Dairesi 3. Daire",
          "3. Daire 11. Hukuk Dairesi", "Hukuk Genel Kurulu 2. Ceza Dairesi", "11. HDHGK", "Yargıtay 11.HD.", "11 . HD", "11 .Hukuk Dairesi",
          "ON BİRİNCİ HUKUK DAİRESİ", "11. HUKUK DAİRESİ", "11. HUKUK DAIRESI", "11. Hukuk Dairesi (kapatıldı)"]
    seen, out = set(), []
    for x in g:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def ozet_birim() -> dict:
    from hukuk_mcp.normalize import BIRIM_NAMES, birim_full_name, canonical_birim, court_types_for_birim
    kodlar = list(BIRIM_NAMES) + ["", "ALL", "XYZ", "H", "D", "X1", "H99", "AYIMX"]
    return {
        "birim_adlari": dict(BIRIM_NAMES),
        "canonical_birim": [[x, canonical_birim(x)] for x in _birim_girdileri()],
        "court_types_for_birim": [[k, court_types_for_birim(k)] for k in kodlar] + [[None, court_types_for_birim(None)]],
        "birim_full_name": [[k, birim_full_name(k)] for k in kodlar] + [[None, birim_full_name(None)]],
    }


# ------------------------------------------------------------------ jeton kovasi
def ozet_kova() -> dict:
    from hukuk_mcp.ratelimit import RateLimited, TokenBucket

    class _Dongu(Exception):
        pass

    async def senaryo(kapasite, aralik, adimlar):
        # Saat 0 tabanli, araliklar ve ilerlemeler ikinin kuvveti kesirleri: aritmetik kesin, sahte saatte dongu yok.
        t = [0.0]
        iz: list = []
        uyku = [0]

        async def sleep(s):
            uyku[0] += 1
            if uyku[0] > 200:
                raise _Dongu()
            iz.append(["uyku", round(s, 4)])
            t[0] += s

        b = TokenBucket(kapasite, aralik, clock=lambda: t[0], sleep=sleep)
        for ad, arg in adimlar:
            if ad == "al":
                try:
                    await b.acquire(max_wait=arg)
                    iz.append(["alindi", round(t[0], 4)])
                except RateLimited as e:
                    iz.append(["red", round(e.retry_after, 4), e.source, str(e)])
                except _Dongu:
                    iz.append(["sonsuz_dongu"])
                    return iz
            elif ad == "ilerle":
                t[0] += arg
            elif ad == "ceza":
                b.penalize(arg)
                iz.append(["ceza", round(t[0], 4)])
            elif ad == "dondur":
                b.freeze(arg, "x")
            elif ad == "durum":
                s = b.snapshot()
                iz.append(["durum", s["kapasite"], s["mevcut_jeton"], s["durdurulmus_sn"], s["son_429_epoch"] is not None])
        return iz

    al = lambda w=None: ("al", w)  # noqa: E731
    senaryolar = {
        "tek_jeton": (1, 4.0, [al(), al(), al(), ("durum", 0), al(0.0), al(1.0), ("ilerle", 1.25), ("durum", 0), al(5.0)]),
        "uc_jeton_patlama": (3, 0.5, [("durum", 0), al(), al(), al(), ("durum", 0), al(), al(0.1), ("ilerle", 0.75), ("durum", 0),
                                      al(0), al(0), al(None), ("ilerle", 10), ("durum", 0)]),
        "ceza_alt_ust_sinir": (1, 4.0, [("ceza", 0.2), ("durum", 0), al(0.5), al(1.0), al(None), ("ceza", 30), al(5), ("ceza", 9999),
                                        ("durum", 0), al(59), al(61), al(None), ("durum", 0)]),
        "ceza_sonrasi_dolu": (2, 1.0, [al(), al(), ("ceza", 5), ("ilerle", 5.25), ("durum", 0), al(0), al(0), al(0.4), al(None)]),
        "dondur": (1, 4.0, [("dondur", 120), al(5), ("dondur", 10), ("durum", 0), al(130), ("dondur", 0.5), al(0.1), al(None)]),
        "ceza_ve_dondur": (1, 2.0, [("dondur", 3), ("ceza", 1), al(2), ("ilerle", 1.0), al(2.6), al(None), ("durum", 0)]),
    }
    out = {}
    for ad, (k, r, adimlar) in senaryolar.items():
        out[ad] = asyncio.run(senaryo(k, r, adimlar))
    return out


# ------------------------------------------------------------------ Bedesten istek/yanit
SATIRLAR = [
    {"documentId": "100001", "itemType": {"name": "YARGITAYKARARI"}, "birimAdi": "11. Hukuk Dairesi", "esasNoYil": 2021,
     "esasNoSira": 35162, "kararNoYil": 2021, "kararNoSira": 9017, "esasNo": "2021/35162", "kararNo": "2021/9017",
     "kararTarihi": "2021-10-05T00:00:00.000+00:00", "kararTarihiStr": "05.10.2021", "kararTuru": "Bozma", "kesinlesmeDurumu": "Kesinlesti"},
    {"documentId": "100002", "itemType": "DANISTAYKARAR", "birimAdi": "8. Daire", "esasNoYil": "2020", "esasNoSira": "12",
     "kararNoYil": None, "kararNoSira": None, "esasNo": "", "kararNo": None, "kararTarihi": None, "kararTarihiStr": "01.02.2020"},
    {"documentId": "100003", "itemType": {}, "birimAdi": None, "kararTarihi": "bozuk", "kararTarihiStr": ""},
    {"documentId": "100004", "itemType": {"name": "ISTINAFHUKUK"}, "birimAdi": "İstanbul Bölge Adliye Mahkemesi 5. Hukuk Dairesi",
     "esasNo": " 2019/1-2 ", "kararNo": "2019/3", "kararTarihi": "2019-12-31T21:00:00.000+00:00"},
    {"documentId": "100005", "itemType": {"name": "KYB"}, "birimAdi": "Hukuk Genel Kurulu", "esasNoYil": 2007, "esasNoSira": 0,
     "kararNoYil": 2007, "kararNoSira": 987, "esasNo": "2007/5-859", "kararTarihiStr": "07.11.2007", "kararTuru": None},
]


async def _bedesten_kaydi() -> dict:
    from dataclasses import asdict

    from hukuk_mcp.config import Settings
    from hukuk_mcp.ratelimit import TokenBucket
    from hukuk_mcp.sources.bedesten import BedestenClient, parse_decision
    import base64
    import tempfile

    govdeler: list = []
    basliklar: list = []

    def handler(req):
        govdeler.append([req.method, req.url.path, json.loads(req.content)])
        basliklar.append({k: v for k, v in req.headers.items() if k in ("accept", "accept-language", "adaletapplicationname",
                                                                       "content-type", "origin", "referer")})
        if req.url.path.endswith("/searchDocuments"):
            return httpx.Response(200, json={"data": {"emsalKararList": SATIRLAR, "total": 5}})
        return httpx.Response(200, json={"data": {"content": base64.b64encode(b"<p>x</p>").decode(), "mimeType": "text/html"}})

    async def nosleep(_):
        return None

    with tempfile.TemporaryDirectory() as d:
        c = BedestenClient(Settings(home=pathlib.Path(d)), transport=httpx.MockTransport(handler),
                           bucket=TokenBucket(1, 0.001, sleep=nosleep), sleep=nosleep)
        sayfalar = []
        for args, kw in [
            (("kira", ["YARGITAYKARARI"]), {}),
            (('"muris muvazaasi"', ["YARGITAYKARARI", "DANISTAYKARAR"]), {"birim_full_name": "11. Hukuk Dairesi", "page": 3}),
            (("x", ["ISTINAFHUKUK"]), {"date_start_iso": "2021-01-01T00:00:00.000Z", "date_end_iso": "2021-12-31T23:59:59.999Z"}),
            (("y", []), {"birim_full_name": "", "page": 1}),
        ]:
            sp = await c.search(*args, **kw)
            sayfalar.append({"kararlar": [asdict(x) for x in sp.decisions], "toplam": sp.total, "sayfa": sp.page_number,
                             "boyut": sp.page_size, "uyarilar": sp.uyarilar, "kodlar": sp.uyari_kodlari})
        doc = await c.fetch_document("100001")
        await c.aclose()
    return {"govdeler": govdeler, "basliklar": basliklar, "sayfalar": sayfalar,
            "belge": [doc.doc_id, doc.content.decode(), doc.mime],
            "parse_decision": [asdict(parse_decision(r)) for r in SATIRLAR],
            "kunye": [parse_decision(r).kunye() for r in SATIRLAR]}


def ozet_bedesten() -> dict:
    return asyncio.run(_bedesten_kaydi())


def ozet() -> dict:
    return {"birim": ozet_birim(), "kova": ozet_kova(), "bedesten": ozet_bedesten()}


def _altin() -> dict:
    return json.loads(ALTIN.read_text(encoding="utf-8"))


def _json(o):
    return json.loads(json.dumps(o, ensure_ascii=False))


# ------------------------------------------------------------------ testler (senkron: asyncio.run kendi dongusunu kurar)
def test_daire_esleme_davranisi_degismedi():
    # Girdi listesi BIRIM_NAMES sirasindan uretilir; sira davranis degil. Girdi -> cikti eslemesi karsilastirilir.
    yeni, eski = _json(ozet_birim()), _altin()["birim"]
    assert yeni["birim_adlari"] == eski["birim_adlari"]
    for k in ("canonical_birim", "court_types_for_birim", "birim_full_name"):
        a, b = {json.dumps(x): y for x, y in eski[k]}, {json.dumps(x): y for x, y in yeni[k]}
        assert a == b, k


def test_jeton_kovasi_davranisi_degismedi():
    assert _json(ozet_kova()) == _altin()["kova"]


def test_bedesten_istek_yanit_davranisi_degismedi():
    assert _json(ozet_bedesten()) == _altin()["bedesten"]


def test_altin_dosya_kapsami():
    a = _altin()
    assert len(a["birim"]["canonical_birim"]) > 1000 and len(a["birim"]["birim_adlari"]) == 80
    assert sum(1 for _, v in a["birim"]["canonical_birim"] if v) > 600  # tanima yollarinin cogu gercekten calisiyor
    assert len(a["bedesten"]["govdeler"]) == 5 and len(a["kova"]) == 6


if __name__ == "__main__" and "--uret" in sys.argv:
    ALTIN.parent.mkdir(exist_ok=True)
    ALTIN.write_text(json.dumps(_json(ozet()), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("yazildi:", ALTIN)
