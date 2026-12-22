"""S9 lint testleri (TASARIM 15.3, 17): cikti metninde uzun tire ve sapkali harf yok; log ve hata mesajinda
sorgu yok; dis hosta yonlendirme ve izinsiz hosta cikis reddi. Ag yok; sahte upstream."""
import ast
import json
import logging
import pathlib

import httpx
import pytest
from fastmcp import Client

from hukuk_mcp.config import Settings
from hukuk_mcp.ratelimit import TokenBucket
from hukuk_mcp.server import INSTRUCTIONS
from hukuk_mcp.sources.bedesten import BedestenClient
from tests.test_faz1b import _nosleep, _swap, call

KOK = pathlib.Path(__file__).resolve().parents[1]

# ------------------------------------------------------------------ 1: uzun tire / sapkali harf
YASAK = {
    "\u2013": "en tire", "\u2014": "uzun tire", "\u2015": "yatay cizgi",
    "\u00e2": "a sapkali", "\u00ee": "i sapkali", "\u00fb": "u sapkali",
    "\u00c2": "A sapkali", "\u00ce": "I sapkali", "\u00db": "U sapkali",
}
# Girdi katlama tablolari: kaynagin ya da kullanicinin metnindeki tireyi '-'ye ceviren VERI; cikti metni degil.
VERI_TABLOLARI = {"src/hukuk_mcp/normalize.py": {"_DASHES"}}


def yasaklar(s: str) -> list[str]:
    return sorted({YASAK[c] for c in s if c in YASAK})


def sabit_ihlalleri(path: pathlib.Path, rel: str) -> list[str]:
    """Dosyadaki her dize sabitini (docstring ve arac aciklamasi dahil) tarar; izinli veri tablolari haric."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    izinli = VERI_TABLOLARI.get(rel, set())
    atla: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            hedefler = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(h, ast.Name) and h.id in izinli for h in hedefler):
                atla.update(id(n) for n in ast.walk(node))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in atla:
            y = yasaklar(node.value)
            if y:
                out.append(f"{rel}:{node.lineno}: {', '.join(y)}")
    return out


def _kaynaklar():
    for kok in ("src/hukuk_mcp", "tools"):
        for f in sorted((KOK / kok).rglob("*.py")):
            yield f, f.relative_to(KOK).as_posix()


def test_kaynak_dizelerinde_uzun_tire_ve_sapkali_harf_yok():
    ihlaller = [i for f, rel in _kaynaklar() for i in sabit_ihlalleri(f, rel)]
    assert ihlaller == []


def test_lint_dedektoru_ihlali_yakalar_ve_izin_dosyaya_ozgu(tmp_path):
    f = tmp_path / "ornek.py"
    f.write_text('A = "a \u2014 b"\nB = "h\u00e2kim"\n_DASHES = {"\u2014": "-"}\n', encoding="utf-8")
    assert len(sabit_ihlalleri(f, "baska/dosya.py")) == 3  # izin yalniz normalize.py'deki tablo icin
    assert len(sabit_ihlalleri(f, "src/hukuk_mcp/normalize.py")) == 2


async def test_arac_yuzeyi_ve_sozlesme_temiz(server):
    async with Client(server) as c:
        tools = await c.list_tools()
    metin = [INSTRUCTIONS]
    for t in tools:
        metin.append(t.description or "")
        metin.append(json.dumps(t.inputSchema, ensure_ascii=False))
    metin.append((KOK / "docs" / "arac-sozlesmesi.json").read_text(encoding="utf-8"))
    assert yasaklar("\n".join(metin)) == []


KENDI_ALANLAR = {"mesaj", "notlar", "veri_notu", "sebep", "not"}


def _kendi_metinler(o, acc):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in KENDI_ALANLAR:
                acc.append(json.dumps(v, ensure_ascii=False))
            _kendi_metinler(v, acc)
    elif isinstance(o, list):
        for v in o:
            _kendi_metinler(v, acc)
    return acc


async def test_dondurulen_kendi_metinlerimiz_temiz(server):
    cevaplar = [
        await call(server, "ictihat_ara", phrase="kira", tarih_baslangic="2021-01-01"),
        await call(server, "ictihat_ara", phrase="kira", mahkeme="YOK"),
        await call(server, "ictihat_getir", belge_id="100001"),
        await call(server, "ictihat_getir", belge_id="karar 1"),
        await call(server, "ictihat_icinde_ara", belge_id="100001", ifade="kira"),
        await call(server, "ictihat_dogrula", belge_id="100001", alinti="olmayan bir alinti metni burada"),
        await call(server, "ictihat_dogrula", daire="H11", esas_no="2099/1"),
        await call(server, "ictihat_onbellekte_ara", sorgu="kira"),
        await call(server, "teyit_defteri"),
        await call(server, "kaynak_durumu"),
    ]
    assert yasaklar("\n".join(_kendi_metinler(cevaplar, []))) == []


# ------------------------------------------------------------------ 2: log ve hata mesajinda sorgu yok
# Kullanici girdisi tasiyan degisken adlari. Log cagrisinin, raise'in ya da hata() cagrisinin argumaninda gecemez.
SORGU_ADLARI = {"phrase", "query", "q", "ifade", "alinti", "sorgu", "metin", "text", "payload", "esas_no", "karar_no",
                "daire", "mahkeme", "tarih", "tarih_baslangic", "tarih_bitis", "belge_id", "ref", "doc_id", "deger", "raw"}
LOG_SEVIYELERI = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}


def sorgu_sizintilari(path: pathlib.Path, rel: str) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        argumanlar, tur = [], ""
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_SEVIYELERI
                and isinstance(node.func.value, ast.Name) and node.func.value.id in {"log", "logger", "logging"}):
            argumanlar, tur = node.args + [k.value for k in node.keywords], "log"
        elif isinstance(node, ast.Raise) and node.exc is not None:
            argumanlar, tur = [node.exc], "raise"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "hata":
            argumanlar, tur = node.args + [k.value for k in node.keywords], "hata"
        for a in argumanlar:
            for n in ast.walk(a):
                if isinstance(n, ast.Name) and n.id in SORGU_ADLARI:
                    out.append(f"{rel}:{node.lineno}: {tur} <- {n.id}")
    return out


def test_log_raise_ve_hata_cagrilari_sorgu_degiskeni_tasimaz():
    ihlaller = [i for f, rel in _kaynaklar() if rel.startswith("src/") for i in sorgu_sizintilari(f, rel)]
    assert ihlaller == []


def test_sizinti_dedektoru_ihlali_yakalar(tmp_path):
    f = tmp_path / "ornek.py"
    f.write_text('def f(phrase, x):\n    log.warning("q=%s", phrase)\n    raise ValueError(f"{x} {ifade}")\n'
                 '    return hata("upstream", "m " + alinti)\n', encoding="utf-8")
    assert sorted(s.split(": ")[1] for s in sorgu_sizintilari(f, "x.py")) == ["hata <- alinti", "log <- phrase", "raise <- ifade"]


IZ = "SORGUIZI7319"


class _Toplayici(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.kayitlar: list[str] = []

    def emit(self, record):
        self.kayitlar.append(f"{record.name} {record.getMessage()} {record.exc_text or ''}")


@pytest.fixture
def toplayici():
    h = _Toplayici()
    adlar = ["", "hukuk_mcp", "fastmcp", "mcp", "httpx"]
    eski = {a: (logging.getLogger(a).level, logging.getLogger(a).propagate) for a in adlar}
    for a in adlar:
        lg = logging.getLogger(a)
        lg.addHandler(h)
        lg.setLevel(logging.DEBUG)
    yield h
    for a, (lv, pr) in eski.items():
        lg = logging.getLogger(a)
        lg.removeHandler(h)
        lg.setLevel(lv)
        lg.propagate = pr


def _senaryo(server, handler):
    server._hukuk["client"].bucket = TokenBucket(1, 0.001, sleep=_nosleep)  # onceki dondurma sonraki senaryoyu kesmesin
    _swap(server, handler)


def _yanit(kod, **kw):
    return lambda req: httpx.Response(kod, **kw)


def _ag_hatasi(req):
    raise httpx.ConnectError("baglanti kurulamadi", request=req)


async def test_sorgu_izi_log_stderr_ve_hata_mesajina_girmez(server, fake, toplayici, capsys, monkeypatch):
    hatalar = []

    async def topla(name, **args):
        r = await call(server, name, **args)
        if isinstance(r, dict) and "hata" in r:
            hatalar.append(r)
        return r

    for i, h in enumerate((fake.handler, _yanit(503, text="bakim"), _yanit(200, json={"data": None}), _ag_hatasi,
              _yanit(200, text="<html>bakim</html>"), _yanit(302, headers={"Location": f"https://dis.example/{IZ}"}),
              _yanit(403, text="yasak"), _yanit(429, headers={"Retry-After": "1"}))):
        _senaryo(server, h)  # her senaryoda farkli ifade: onbellek isabeti upstream yolunu atlamasin
        await topla("ictihat_ara", phrase=f"{IZ} kira {i}")
        await topla("ictihat_ara", phrase=f"{IZ} tarih {i}", tarih_baslangic="2021-01-01", max_sayfa=2)
        await topla("ictihat_dogrula", daire="H11", esas_no=f"2031/{7319 + i}")
    _senaryo(server, fake.handler)
    # gecersiz girdiler: her biri iz tasir
    await topla("ictihat_ara", phrase="kira", mahkeme=IZ)
    await topla("ictihat_ara", phrase="kira", daire=IZ)
    await topla("ictihat_ara", phrase="kira", tarih_baslangic=IZ)
    await topla("ictihat_getir", belge_id=f"{IZ} karar")
    await topla("ictihat_icinde_ara", belge_id="100001", ifade=IZ)
    await topla("ictihat_icinde_ara", belge_id=IZ + "/x", ifade="kira")
    await topla("ictihat_dogrula", belge_id="100001", alinti=f"{IZ} bu alinti belgede yok")
    await topla("ictihat_dogrula", daire="H11", esas_no=IZ)
    await topla("ictihat_onbellekte_ara", sorgu=IZ)
    await topla("teyit_defteri", ref=IZ)
    async with Client(server) as c:  # sema dogrulama yolu (ZarfMiddleware)
        for args in ({"belge_id": "100001", "sayfa": IZ}, {"belge_id": "100001", IZ: 1}):
            r = await c.call_tool("ictihat_getir", args, raise_on_error=False)
            hatalar.append(r.structured_content)
    # beklenmeyen hata yolu: istisna metni izi tasir, gunluge yalniz tur ve konum yazilmali

    def patla(*a, **k):
        raise RuntimeError(f"ic hata {IZ}")

    monkeypatch.setattr(server._hukuk["store"], "get_search", patla)
    await topla("ictihat_ara", phrase=f"{IZ} baska")

    assert {r["hata"] for r in hatalar} >= {"gecersiz_girdi", "upstream", "kaynak_durduruldu", "rate_limit", "beklenmeyen"}
    sizan = [r for r in hatalar if IZ in json.dumps(r, ensure_ascii=False)]
    assert sizan == []
    assert [k for k in toplayici.kayitlar if IZ in k] == []
    assert any("beklenmeyen" in k for k in toplayici.kayitlar)  # toplayici gercekten log goruyor
    cikti = capsys.readouterr()
    assert IZ not in cikti.err and IZ not in cikti.out


# ------------------------------------------------------------------ 3: dis hosta yonlendirme ve izinsiz cikis
@pytest.mark.parametrize("kod", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("arac,args", [("ictihat_ara", {"phrase": "kira"}), ("ictihat_getir", {"belge_id": "100001"})])
async def test_dis_hosta_yonlendirme_izlenmez(server, kod, arac, args):
    hostlar = []

    def handler(req):
        hostlar.append(req.url.host)
        return httpx.Response(kod, headers={"Location": "https://dis-host.example/emsal?iz=1"})

    _senaryo(server, handler)
    r = await call(server, arac, **args)
    assert r["hata"] == "kaynak_durduruldu" and r["tur"] == "yonlendirme"
    assert hostlar == ["bedesten.adalet.gov.tr"]  # tek istek, yeniden deneme ve izleme yok
    assert "dis-host" not in json.dumps(r)


async def test_istemci_yonlendirmeyi_kendisi_izlemez(settings):
    c = BedestenClient(settings, transport=httpx.MockTransport(_yanit(200)), sleep=_nosleep)
    assert c.http.follow_redirects is False
    await c.aclose()


@pytest.mark.parametrize("url", [
    "http://bedesten.adalet.gov.tr",                     # https degil
    "https://dis-host.example",                          # izinli host degil
    "https://bedesten.adalet.gov.tr.dis-host.example",   # sonek hilesi
    "https://kullanici:gizlisifre@bedesten.adalet.gov.tr",  # kullanici bilgisi
    "https://bedesten.adalet.gov.tr:8443",               # port
    "https://bedesten.adalet.gov.tr/baska/yol",          # yol
])
def test_izinsiz_taban_adres_reddedilir(tmp_path, url):
    with pytest.raises(ValueError) as ei:
        BedestenClient(Settings(home=tmp_path, base_url=url), transport=httpx.MockTransport(_yanit(200)), sleep=_nosleep)
    assert "dis-host" not in str(ei.value) and "gizlisifre" not in str(ei.value)


@pytest.mark.parametrize("url", ["https://bedesten.adalet.gov.tr", "https://bedesten.adalet.gov.tr/", "https://BEDESTEN.adalet.gov.tr:443"])
async def test_izinli_taban_adres_kabul(tmp_path, url):
    c = BedestenClient(Settings(home=tmp_path, base_url=url), transport=httpx.MockTransport(_yanit(200)), sleep=_nosleep)
    await c.aclose()
