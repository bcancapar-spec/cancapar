"""TASARIM 15.2: altin set ile yalniz GETIRME olcumu. Donmus set hash'i, ne sayilir kurali (karar duzeyinde
tekillestirme), recall@k / MRR, cevapsiz dogrulugu, kira 4/5 olcutu, karsilastirma kapisi, kosulardan zorluk.
Ag yok: sahte getiriciler duz Python siniflari; bir test gercek Store ile (tmp dizin)."""
import ast
import hashlib
import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from hukuk_mcp import degerlendirme as d
from hukuk_mcp.config import Settings
from hukuk_mcp.store import Store

KOK = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("altin_set_olc", KOK / "tools" / "altin_set_olc.py")
olc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(olc)

NE = "Ayni karardan ikinci parca sirayi ilerletmez."
KIRA_SORGU = "kira sözleşmesinde tahliye taahhüdünün geçerlilik şartları"
KIRA_IDLER = ["1019816300", "1187870600", "605738600", "1159099800", "580725100"]


def _soru(ad, kategori="kavram", beklenen=("a",), sorgu=None, **ek):
    s = {"ad": ad, "sorgu": sorgu or f"sorgu {ad}", "kategori": kategori, "beklenen": list(beklenen)}
    s.update(ek)
    return s


def _set_yaz(tmp_path, sorular, ne_sayilir=NE, dosya="set.json", **ust):
    veri = {"surum": 1, "ne_sayilir": ne_sayilir, "sorular": sorular, **ust}
    if ne_sayilir is None:
        del veri["ne_sayilir"]
    p = tmp_path / dosya
    p.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


class Sahte:
    """Sorgu -> sabit kimlik listesi. Liste ayni kararin birden cok parcasini (tekrar eden kimlik) icerebilir."""

    def __init__(self, cevaplar, ad="sahte", surum="1", koleksiyon="kol1"):
        self.cevaplar, self.ad, self.surum, self.koleksiyon = cevaplar, ad, surum, koleksiyon
        self.cagrilar = []

    def getir(self, sorgu, k, filtre):
        self.cagrilar.append((sorgu, k, filtre))
        return list(self.cevaplar.get(sorgu, []))


def _soru_sonucu(sonuc, ad):
    return next(s for s in sonuc["sorular"] if s["ad"] == ad)


# ------------------------------------------------------------------ set yukleme ve hash
def test_set_hash_dosya_baytlarindan_ve_tek_baytta_degisir(tmp_path):
    p = _set_yaz(tmp_path, [_soru("q1", beklenen=["a"])])
    s1 = d.load_set(p)
    assert s1.set_sha256 == hashlib.sha256(p.read_bytes()).hexdigest()
    b = bytearray(p.read_bytes())
    i = b.index(b"sorgu q1") + len(b"sorgu q")
    b[i:i + 1] = b"2"  # tek bayt: "sorgu q1" -> "sorgu q2"
    p.write_bytes(bytes(b))
    s2 = d.load_set(p)
    assert s2.set_sha256 != s1.set_sha256
    assert s2.set_sha256 == hashlib.sha256(bytes(b)).hexdigest()


def test_set_alanlari_yuklenir(tmp_path):
    p = _set_yaz(tmp_path, [_soru("q1", beklenen=["a", "b"], filtre={"daire": "H3"}, **{"not": "aciklama"}),
                            _soru("c1", kategori="cevapsiz", beklenen=[])])
    s = d.load_set(p)
    assert s.ne_sayilir == NE and s.surum == 1
    assert [q.ad for q in s.sorular] == ["q1", "c1"]
    q1 = s.sorular[0]
    assert q1.beklenen == ("a", "b") and q1.filtre == {"daire": "H3"} and q1.notu == "aciklama"
    assert s.sorular[1].filtre is None and s.sorular[1].beklenen == ()


@pytest.mark.parametrize("sorular,ne,parca", [
    ([_soru("c1", kategori="cevapsiz", beklenen=["x"])], NE, "cevapsiz"),
    ([_soru("q1")], None, "ne_sayilir"),
    ([_soru("q1"), _soru("q1", beklenen=["b"])], NE, "q1"),
    ([_soru("q1", kategori="bilinmeyen")], NE, "kategori"),
    ([_soru("q1", beklenen=[])], NE, "beklenen"),
    ([_soru("q1", beklenen=["a", "a"])], NE, "beklenen"),
    ([{"ad": "q1", "kategori": "kavram", "beklenen": ["a"]}], NE, "sorgu"),
    ([_soru("q1", filtre="H3")], NE, "filtre"),
    ([_soru("q1", fazla_alan=1)], NE, "fazla_alan"),
    ([_soru("q1", kategori="kira_altin_olcut"), _soru("q2", kategori="kira_altin_olcut")], NE, "kira_altin_olcut"),
    ([], NE, "sorular"),
    ([_soru("q1")], "  ", "ne_sayilir"),
])
def test_sema_ihlali_reddedilir(tmp_path, sorular, ne, parca):
    p = _set_yaz(tmp_path, sorular, ne_sayilir=ne)
    with pytest.raises(d.AltinSetHatasi) as ei:
        d.load_set(p)
    assert isinstance(ei.value, ValueError)
    assert parca in str(ei.value)


def test_bozuk_json_reddedilir(tmp_path):
    p = tmp_path / "set.json"
    p.write_text("{bozuk", encoding="utf-8")
    with pytest.raises(d.AltinSetHatasi):
        d.load_set(p)


def test_sema_hatasi_sorgu_metnini_yankilamaz(tmp_path):
    p = _set_yaz(tmp_path, [_soru("q1", kategori="cevapsiz", beklenen=["x"], sorgu="GIZLIIZ4711 metni")])
    with pytest.raises(d.AltinSetHatasi) as ei:
        d.load_set(p)
    assert "GIZLIIZ4711" not in str(ei.value)


# ------------------------------------------------------------------ ne sayilir: karar duzeyinde tekillestirme
def test_tekillestir_ilk_gorulme_sirasini_korur():
    assert d.tekillestir(["b", "a", "b", "c", "a", "d"]) == ["b", "a", "c", "d"]
    assert d.tekillestir([]) == []


def test_parca_tekrari_digerlerini_ilk_k_disina_itmez_ve_sira_tekillestirmeden_sonra(tmp_path):
    s = d.load_set(_set_yaz(tmp_path, [_soru("q1", beklenen=["b"]), _soru("q2", beklenen=["c"])]))
    g = Sahte({"sorgu q1": ["x", "x", "x", "a", "x", "b", "c"],   # ham sira 6; tekil sira 3
               "sorgu q2": ["x", "x", "x", "a", "x", "b", "c"]})  # c tekil sira 4 > k
    r = d.calistir(s, g, k=3)
    q1, q2 = _soru_sonucu(r, "q1"), _soru_sonucu(r, "q2")
    assert q1["getirilen"] == ["x", "a", "b"]
    assert q1["bulunan"] == ["b"] and q1["ilk_sira"] == 3 and q1["rr"] == pytest.approx(1 / 3)
    assert q1["recall_at_k"] == 1.0
    assert q2["bulunan"] == [] and q2["ilk_sira"] is None and q2["rr"] == 0.0 and q2["recall_at_k"] == 0.0


def test_getirici_k_ve_filtre_ile_cagrilir_kimlikler_dizeye_cevrilir(tmp_path):
    s = d.load_set(_set_yaz(tmp_path, [_soru("q1", beklenen=["7"], filtre={"daire": "H3"})]))
    g = Sahte({"sorgu q1": [7, 8]})
    r = d.calistir(s, g, k=5)
    assert g.cagrilar == [("sorgu q1", 5, {"daire": "H3"})]
    assert _soru_sonucu(r, "q1")["bulunan"] == ["7"]


# ------------------------------------------------------------------ recall@k, MRR, cevapsiz
def test_recall_ve_mrr_degerleri_ve_kategori_kirilimi(tmp_path):
    s = d.load_set(_set_yaz(tmp_path, [
        _soru("q1", beklenen=["a", "b"]),
        _soru("q2", kategori="dava_tipi", beklenen=["c"]),
        _soru("c1", kategori="cevapsiz", beklenen=[]),
    ]))
    g = Sahte({"sorgu q1": ["z", "a", "y", "b"], "sorgu q2": ["c"], "sorgu c1": []})
    r = d.calistir(s, g, k=3)
    q1, q2 = _soru_sonucu(r, "q1"), _soru_sonucu(r, "q2")
    assert (q1["bulunan"], q1["ilk_sira"], q1["recall_at_k"], q1["rr"]) == (["a"], 2, 0.5, 0.5)
    assert (q2["bulunan"], q2["ilk_sira"], q2["recall_at_k"], q2["rr"]) == (["c"], 1, 1.0, 1.0)
    assert q1["kategori"] == "kavram" and q1["dogru"] is None
    t = r["toplam"]
    assert t["recall_at_k"] == pytest.approx(0.75) and t["mrr"] == pytest.approx(0.75)  # cevapsiz ortalamaya girmez
    assert t["cevapsiz_dogruluk"] == 1.0 and t["soru"] == 3
    assert r["kategori"]["kavram"]["recall_at_k"] == 0.5 and r["kategori"]["kavram"]["mrr"] == 0.5
    assert r["kategori"]["dava_tipi"]["recall_at_k"] == 1.0
    assert r["kategori"]["cevapsiz"]["dogruluk"] == 1.0 and r["kategori"]["cevapsiz"]["recall_at_k"] is None
    assert r["kira_olcutu"] is None


def test_cevapsiz_yalniz_bos_sonucta_dogru(tmp_path):
    s = d.load_set(_set_yaz(tmp_path, [_soru("c1", kategori="cevapsiz", beklenen=[]),
                                       _soru("c2", kategori="cevapsiz", beklenen=[])]))
    r = d.calistir(s, Sahte({"sorgu c1": [], "sorgu c2": ["x", "x"]}), k=10)
    c1, c2 = _soru_sonucu(r, "c1"), _soru_sonucu(r, "c2")
    assert c1["dogru"] is True and c2["dogru"] is False
    assert c1["recall_at_k"] is None and c1["rr"] is None and c2["getirilen"] == ["x"]
    assert r["toplam"]["cevapsiz_dogruluk"] == 0.5
    assert r["toplam"]["recall_at_k"] is None and r["toplam"]["mrr"] is None


def test_sonuc_kaydi_ust_alanlari_ve_sorgu_metni_tasimaz(tmp_path):
    p = _set_yaz(tmp_path, [_soru("q1", beklenen=["a"], sorgu="GIZLIIZ4711 sorgu")])
    s = d.load_set(p)
    r = d.calistir(s, Sahte({"GIZLIIZ4711 sorgu": ["a"]}, ad="g", surum="2", koleksiyon="kolX"), k=10)
    assert r["set_sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()
    assert r["getirici"] == {"ad": "g", "surum": "2"} and r["koleksiyon"] == "kolX" and r["k"] == 10
    assert datetime.fromisoformat(r["zaman"]).utcoffset() == timedelta(0)
    assert "GIZLIIZ4711" not in json.dumps(r, ensure_ascii=False)


@pytest.mark.parametrize("k", [0, -1, "10", 1.5])
def test_gecersiz_k_reddedilir(tmp_path, k):
    s = d.load_set(_set_yaz(tmp_path, [_soru("q1")]))
    with pytest.raises(ValueError):
        d.calistir(s, Sahte({}), k=k)


# ------------------------------------------------------------------ kira altin olcutu: 5'in en az 4'u ilk 10'da
def _kira_seti(tmp_path):
    return d.load_set(_set_yaz(tmp_path, [_soru("kira", kategori="kira_altin_olcut", beklenen=KIRA_IDLER, sorgu=KIRA_SORGU)]))


DOLGU = [f"f{i}" for i in range(1, 11)]


@pytest.mark.parametrize("liste,bulunan,gecti", [
    (DOLGU[:7] + KIRA_IDLER[:3], 3, False),                          # 3 bulundu: kalir
    (DOLGU[:6] + KIRA_IDLER[:4], 4, True),                           # 4 bulundu (sira 7-10): gecer
    (DOLGU[:7] + KIRA_IDLER[:3] + [KIRA_IDLER[3]], 3, False),        # 4. isabet sira 11: sayilmaz
    (KIRA_IDLER, 5, True),
])
def test_kira_olcutu_sinirda(tmp_path, liste, bulunan, gecti):
    s = _kira_seti(tmp_path)
    r = d.calistir(s, Sahte({KIRA_SORGU: liste}), k=10)
    assert r["kira_olcutu"] == {"bulunan": bulunan, "gecti": gecti}
    assert _soru_sonucu(r, "kira")["kira_olcutu"] == r["kira_olcutu"]


def test_kira_parca_tekrari_kira_isabetini_disari_itmez(tmp_path):
    s = _kira_seti(tmp_path)
    liste = ["f1", "f1", "f1", "f1"] + DOLGU[1:6] + KIRA_IDLER[:4]  # ham 13 oge; tekil: f1..f6 + 4 kira = 10
    r = d.calistir(s, Sahte({KIRA_SORGU: liste}), k=10)
    assert r["kira_olcutu"] == {"bulunan": 4, "gecti": True}


def test_kira_olcutu_k_kucukken_de_ilk_10_uzerinden(tmp_path):
    s = _kira_seti(tmp_path)
    g = Sahte({KIRA_SORGU: DOLGU[:6] + KIRA_IDLER[:4]})
    r = d.calistir(s, g, k=5)
    assert g.cagrilar[0][1] == 10  # kira sorusu icin en az 10 karar istenir
    assert r["kira_olcutu"] == {"bulunan": 4, "gecti": True}
    assert _soru_sonucu(r, "kira")["recall_at_k"] == 0.0  # recall@5 yine ilk 5 uzerinden


# ------------------------------------------------------------------ karsilastir
def _kapi_seti(tmp_path):
    return d.load_set(_set_yaz(tmp_path, [_soru("q1", beklenen=["a"]), _soru("q2", beklenen=["b"]),
                                          _soru("q3", beklenen=["c"]), _soru("c1", kategori="cevapsiz", beklenen=[])]))


def _kosu(s, bulunanlar, cevapsiz_dogru, ad="sahte", koleksiyon="kol1", k=10):
    cev = {"sorgu q1": ["a"] if "q1" in bulunanlar else ["z"],
           "sorgu q2": ["b"] if "q2" in bulunanlar else ["z"],
           "sorgu q3": ["c"] if "q3" in bulunanlar else ["z"],
           "sorgu c1": [] if cevapsiz_dogru else ["z"]}
    return d.calistir(s, Sahte(cev, ad=ad, koleksiyon=koleksiyon), k=k)


@pytest.mark.parametrize("alan,deger", [("set_sha256", "0" * 64), ("koleksiyon", "kol2"), ("k", 5)])
def test_karsilastir_uyusmazlikta_karsilastirilamaz_ve_baska_alan_yok(tmp_path, alan, deger):
    s = _kapi_seti(tmp_path)
    taban = _kosu(s, {"q1"}, True)
    yeni = dict(_kosu(s, {"q1", "q2"}, True))
    yeni[alan] = deger
    r = d.karsilastir(taban, yeni)
    assert set(r) == {"karsilastirilabilir", "sebep"}
    assert r["karsilastirilabilir"] is False and alan in r["sebep"]


def test_karsilastir_farkli_getirici_karsilastirilabilir_iyilesen_kotulesen_adla(tmp_path):
    s = _kapi_seti(tmp_path)
    taban = _kosu(s, {"q1", "q3"}, False, ad="fts5")
    yeni = _kosu(s, {"q2", "q3"}, True, ad="vektor")
    r = d.karsilastir(taban, yeni)
    assert r["karsilastirilabilir"] is True
    assert r["iyilesen"] == ["q2", "c1"] and r["kotulesen"] == ["q1"] and r["degismeyen"] == 1
    assert r["kayip_sayisi"] == 1 and r["kapi_gecti"] is True
    assert r["taban_getirici"]["ad"] == "fts5" and r["yeni_getirici"]["ad"] == "vektor"


def test_kapi_iki_kayipta_kalir_bir_kayipta_gecer(tmp_path):
    s = _kapi_seti(tmp_path)
    taban = _kosu(s, {"q1", "q2", "q3"}, True)
    bir = d.karsilastir(taban, _kosu(s, {"q2", "q3"}, True))
    iki = d.karsilastir(taban, _kosu(s, {"q3"}, True))
    assert bir["kotulesen"] == ["q1"] and bir["kapi_gecti"] is True
    assert iki["kotulesen"] == ["q1", "q2"] and iki["kapi_gecti"] is False
    assert d.karsilastir(taban, _kosu(s, {"q3"}, True), esik_kayip=2)["kapi_gecti"] is True


def test_cevapsiz_bozulmasi_kotulesen_ve_kapiya_sayilir(tmp_path):
    s = _kapi_seti(tmp_path)
    taban = _kosu(s, {"q1", "q2", "q3"}, True)
    r = d.karsilastir(taban, _kosu(s, {"q2", "q3"}, False))
    assert r["kotulesen"] == ["q1", "c1"] and r["kapi_gecti"] is False


# ------------------------------------------------------------------ zorluk: kosulardan turetilir
def test_zorluk_kosulardan_turetilir(tmp_path):
    s = _kapi_seti(tmp_path)
    kosular = [_kosu(s, {"q1", "q2"}, True, ad="g1"),
               _kosu(s, {"q1"}, True, ad="g2"),
               _kosu(s, {"q1"}, False, ad="g3", k=5)]
    assert d.zorluk_etiketle(kosular) == {"q1": "kolay", "q2": "orta", "q3": "zor", "c1": "orta"}
    assert d.zorluk_etiketle(kosular[:2])["c1"] == "kolay"


def test_zorluk_karisik_set_hashinde_hata(tmp_path):
    s = _kapi_seti(tmp_path)
    a = _kosu(s, {"q1"}, True)
    b = dict(_kosu(s, {"q1"}, True))
    b["set_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        d.zorluk_etiketle([a, b])
    with pytest.raises(ValueError):
        d.zorluk_etiketle([])


# ------------------------------------------------------------------ Fts5Getirici: gercek Store
def _depo(yol, belgeler):
    st = Store(yol)
    for did, ham, md in belgeler:
        st.put_doc(did, "text/html", ham, md, f"https://mevzuat.adalet.gov.tr/ictihat/{did}")
    return st


BELGELER = [
    ("200001", b"<p>bir</p>", "Kira sözleşmesinde tahliye taahhüdü yazılı olmalıdır ve kiralananın tesliminden sonra verilmelidir."),
    ("200002", b"<p>iki</p>", "Haklı sebeple ortaklıktan çıkarma ancak son çare olarak başvurulabilecek bir yoldur."),
]


def test_fts5_koleksiyon_kimligi_kararli_icerige_bagli(tmp_path):
    st = _depo(tmp_path / "a" / "h.sqlite3", BELGELER)
    ters = _depo(tmp_path / "b" / "h.sqlite3", list(reversed(BELGELER)))
    try:
        g = d.Fts5Getirici(st)
        k1 = g.koleksiyon
        assert len(k1) == 64 and k1 == g.koleksiyon == d.Fts5Getirici(st).koleksiyon
        assert d.Fts5Getirici(ters).koleksiyon == k1  # ekleme sirasindan bagimsiz
        assert g.ad == "fts5" and isinstance(g.surum, str)
        st.put_doc("200003", "text/html", b"<p>uc</p>", "Yeni karar metni.", "u")
        k2 = g.koleksiyon
        assert k2 != k1
        st.put_doc("200001", "text/html", b"<p>bir, farkli ham bayt</p>", BELGELER[0][2], "u")
        assert g.koleksiyon != k2  # ayni kimlik, farkli raw_sha256
    finally:
        st.close()
        ters.close()


def test_fts5_getirici_filtreyi_yok_sayar_ve_calistir_uctan_uca(tmp_path):
    st = _depo(tmp_path / "h.sqlite3", BELGELER)
    try:
        g = d.Fts5Getirici(st)
        assert g.getir("tahliye taahhüdü", 10, {"daire": "H3"}) == ["200001"]
        assert g.getir("tahliye taahhüdü", 10, None) == ["200001"]
        assert "filtre" in (d.Fts5Getirici.__doc__ or "") and "yok say" in (d.Fts5Getirici.__doc__ or "").lower()
        s = d.load_set(_set_yaz(tmp_path, [
            _soru("tahliye", beklenen=["200001"], sorgu="tahliye taahhüdü", filtre={"daire": "H3"}),
            _soru("cikarma", kategori="dava_tipi", beklenen=["200002"], sorgu="ortaklıktan çıkarma"),
            _soru("bos", kategori="cevapsiz", beklenen=[], sorgu="uzay kooperatifi tasfiyesi"),
        ]))
        r = d.calistir(s, g, k=10)
        assert r["getirici"]["ad"] == "fts5" and r["koleksiyon"] == g.koleksiyon
        assert r["toplam"]["recall_at_k"] == 1.0 and r["toplam"]["mrr"] == 1.0
        assert r["toplam"]["cevapsiz_dogruluk"] == 1.0
    finally:
        st.close()


# ------------------------------------------------------------------ docs/altin-set.json
def test_ilk_donmus_set_icerigi():
    yol = KOK / "docs" / "altin-set.json"
    s = d.load_set(yol)
    ham = json.loads(yol.read_text(encoding="utf-8"))
    assert ham["surum"] == 1 and s.surum == 1
    assert "parça" in s.ne_sayilir and "sıra" in s.ne_sayilir.lower()
    assert ham.get("aciklama") and "kütüphane" in ham["aciklama"]
    kira = [q for q in s.sorular if q.kategori == "kira_altin_olcut"]
    assert len(kira) == 1
    assert kira[0].sorgu == KIRA_SORGU and list(kira[0].beklenen) == KIRA_IDLER
    cevapsiz = [q for q in s.sorular if q.kategori == "cevapsiz"]
    assert len(cevapsiz) == 2 and all(q.beklenen == () for q in cevapsiz)
    assert len(s.sorular) == 3
    assert all(q.notu.strip() for q in s.sorular)
    tum_idler = {i for q in s.sorular for i in q.beklenen}
    assert tum_idler == set(KIRA_IDLER)  # baska kimlik uydurulmadi
    metin = yol.read_text(encoding="utf-8")
    assert not any(c in metin for c in "\u2013\u2014\u2015\u00e2\u00ee\u00fb\u00c2\u00ce\u00db")


# ------------------------------------------------------------------ ag yok
def _importlar(yol):
    adlar = set()
    for n in ast.walk(ast.parse(yol.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            adlar.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            adlar.add(("." * n.level) + (n.module or ""))
    return adlar


@pytest.mark.parametrize("yol", ["src/hukuk_mcp/degerlendirme.py", "src/hukuk_mcp/gomme.py", "tools/altin_set_olc.py"])
def test_ag_istemcisi_import_edilmez(yol):
    adlar = _importlar(KOK / yol)
    yasak = [a for a in adlar if a.split(".")[0] in {"httpx", "requests", "urllib", "socket", "http"}
             or "sources" in a or a.endswith("server")]
    assert yasak == []


# ------------------------------------------------------------------ CLI
def _ag_yasak(monkeypatch):
    from hukuk_mcp.sources.bedesten import BedestenClient

    def boom(*a, **k):
        raise AssertionError("ag istemcisi kuruldu")

    monkeypatch.setattr(httpx.Client, "__init__", boom)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", boom)
    monkeypatch.setattr(BedestenClient, "__init__", boom)


def test_cli_olcum_yerel_depodan_ag_istemcisi_kurmadan(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    monkeypatch.setenv("HUKUK_MCP_HOME", str(home))
    db = Settings.from_env().db_path
    _depo(db, BELGELER).close()
    setp = _set_yaz(tmp_path, [_soru("tahliye", beklenen=["200001"], sorgu="GIZLIIZ4711 tahliye"),
                               _soru("bos", kategori="cevapsiz", beklenen=[], sorgu="uzay kooperatifi")])
    cikti = tmp_path / "sonuc.json"
    _ag_yasak(monkeypatch)
    kod = olc.main(["--set", str(setp), "--getirici", "fts5", "--cikti", str(cikti)])
    assert kod == 0
    r = json.loads(cikti.read_text(encoding="utf-8"))
    st = Store(db)
    try:
        assert r["koleksiyon"] == d.Fts5Getirici(st).koleksiyon
    finally:
        st.close()
    assert r["set_sha256"] == hashlib.sha256(setp.read_bytes()).hexdigest() and r["getirici"]["ad"] == "fts5"
    assert r["toplam"]["cevapsiz_dogruluk"] == 1.0
    out = capsys.readouterr()
    assert "GIZLIIZ4711" not in out.out + out.err + cikti.read_text(encoding="utf-8")


def test_cli_yerel_depo_yoksa_olusturmaz(tmp_path, monkeypatch):
    home = tmp_path / "yok"
    monkeypatch.setenv("HUKUK_MCP_HOME", str(home))
    setp = _set_yaz(tmp_path, [_soru("q1")])
    kod = olc.main(["--set", str(setp), "--getirici", "fts5", "--cikti", str(tmp_path / "s.json")])
    assert kod == 2
    assert not home.exists() and not (tmp_path / "s.json").exists()


def _yaz(p, veri):
    p.write_text(json.dumps(veri, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_cli_karsilastirma_cikis_kodu(tmp_path, capsys):
    s = _kapi_seti(tmp_path)
    taban = _yaz(tmp_path / "taban.json", _kosu(s, {"q1", "q2", "q3"}, True))
    bir = _yaz(tmp_path / "bir.json", _kosu(s, {"q2", "q3"}, True))
    iki = _yaz(tmp_path / "iki.json", _kosu(s, {"q3"}, True))
    baska = _yaz(tmp_path / "baska.json", _kosu(s, {"q3"}, True, koleksiyon="kol2"))
    assert olc.main(["--karsilastir", taban, bir]) == 0
    assert "q1" in capsys.readouterr().out
    assert olc.main(["--karsilastir", taban, iki]) == 1
    out = capsys.readouterr().out
    assert "q1" in out and "q2" in out
    assert olc.main(["--karsilastir", taban, iki, "--esik-kayip", "2"]) == 0
    capsys.readouterr()
    assert olc.main(["--karsilastir", taban, baska]) == 3
    assert "koleksiyon" in capsys.readouterr().out


def test_cli_gomme_modelsiz_durur_indirmez(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    monkeypatch.setenv("HUKUK_MCP_HOME", str(home))
    monkeypatch.setenv("HUKUK_GOMME_MODEL_DIR", str(tmp_path / "bos-model"))
    (tmp_path / "bos-model").mkdir()
    _depo(Settings.from_env().db_path, BELGELER).close()
    setp = _set_yaz(tmp_path, [_soru("q1")])
    _ag_yasak(monkeypatch)
    for g in ("gomme_parca", "karma_rrf"):
        kod = olc.main(["--set", str(setp), "--getirici", g, "--cikti", str(tmp_path / "s.json")])
        assert kod == 2 and "model dosyasi yok" in capsys.readouterr().err
    assert not (tmp_path / "s.json").exists()
