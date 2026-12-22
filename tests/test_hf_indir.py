"""tools/hf_veri_seti_indir.py: yalniz https + HF alan adlari, her yonlendirme adimi denetlenir, sabit commit,
sha256 denetimi, kalinan yerden devam, 401/403/429'da durus, token yok. Ag yok: httpx.MockTransport."""
import hashlib
import importlib.util
from pathlib import Path

import httpx
import pytest

_yol = Path(__file__).resolve().parent.parent / "tools" / "hf_veri_seti_indir.py"
_spec = importlib.util.spec_from_file_location("hf_veri_seti_indir", _yol)
hfi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hfi)

COMMIT = "e9062174adcdee8386b94cebd01df7264268e86b"
A = b"parquet-a" * 1000
B = b"parquet-b" * 300


def _manifest(*dosyalar):
    return {"dataset": "mrfg/turkish-court-decisions", "commit": COMMIT, "dosya_sayisi": len(dosyalar),
            "dosyalar": [{"path": p, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()} for p, b in dosyalar]}


class Sunucu:
    """HF resolve -> CDN yonlendirmesi; Range destekli."""

    def __init__(self, icerik: dict[str, bytes], cdn="https://cas-bridge.xethub.hf.co"):
        self.icerik, self.cdn, self.istekler = icerik, cdn, []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.istekler.append(req)
        u = req.url
        if u.host == "huggingface.co":
            yol = u.path.split(f"/resolve/{COMMIT}/", 1)[1]
            return httpx.Response(302, headers={"Location": f"{self.cdn}/blob/{yol}?sig=x"})
        yol = u.path.split("/blob/", 1)[1]
        veri = self.icerik[yol]
        rng = req.headers.get("Range")
        if rng:
            bas = int(rng.split("=")[1].split("-")[0])
            return httpx.Response(206, content=veri[bas:])
        return httpx.Response(200, content=veri)


def _calistir(tmp_path, manifest, isleyici):
    with httpx.Client(transport=httpx.MockTransport(isleyici)) as c:
        return hfi.indir(manifest, tmp_path, c, log=lambda *_: None)


def test_yonlendirme_ile_indirir_hash_denetler_kucukten_baslar(tmp_path):
    s = Sunucu({"data/a.parquet": A, "data/b.parquet": B})
    r = _calistir(tmp_path, _manifest(("data/a.parquet", A), ("data/b.parquet", B)), s)
    assert r["eslesen"] == ["data/b.parquet", "data/a.parquet"] and not r["durdu"]
    assert (tmp_path / "data/a.parquet").read_bytes() == A and not list(tmp_path.rglob("*.part"))
    ilk = s.istekler[0]
    assert str(ilk.url) == f"https://huggingface.co/datasets/mrfg/turkish-court-decisions/resolve/{COMMIT}/data/b.parquet"
    for q in s.istekler:
        assert "authorization" not in {k.lower() for k in q.headers} and "hukuk-mcp" in q.headers["User-Agent"]


@pytest.mark.parametrize("hedef", ["http://cas-bridge.xethub.hf.co", "https://kotu.example.com", "https://hf.co.kotu.com",
                                   "https://user:pw@cdn-lfs.hf.co", "https://cdn-lfs.hf.co:8443"])
def test_izinsiz_yonlendirme_reddedilir_dosya_yazilmaz(tmp_path, hedef):
    s = Sunucu({"data/a.parquet": A}, cdn=hedef)
    r = _calistir(tmp_path, _manifest(("data/a.parquet", A)), s)
    assert r["durdu"] and r["eslesen"] == [] and not (tmp_path / "data/a.parquet").exists()
    assert len(s.istekler) == 1  # izinsiz hedefe istek gitmez


@pytest.mark.parametrize("kod", [401, 403, 429])
def test_engel_kodunda_durur_baska_istek_gitmez(tmp_path, kod):
    istekler = []

    def isleyici(req):
        istekler.append(req)
        return httpx.Response(kod, headers={"Retry-After": "60"})

    r = _calistir(tmp_path, _manifest(("data/a.parquet", A), ("data/b.parquet", B)), isleyici)
    assert r["durdu"] and str(kod) in r["sebep"] and len(istekler) == 1


def test_kalinan_yerden_devam_eder(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/a.parquet.part").write_bytes(A[:4000])
    s = Sunucu({"data/a.parquet": A})
    r = _calistir(tmp_path, _manifest(("data/a.parquet", A)), s)
    assert r["eslesen"] == ["data/a.parquet"] and (tmp_path / "data/a.parquet").read_bytes() == A
    assert s.istekler[-1].headers["Range"] == "bytes=4000-"


def test_range_desteklenmezse_bastan_yazar(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/a.parquet.part").write_bytes(b"bozuk-onek")

    class RangeYok(Sunucu):
        def __call__(self, req):
            req.headers.pop("Range", None)
            return super().__call__(req)

    r = _calistir(tmp_path, _manifest(("data/a.parquet", A)), RangeYok({"data/a.parquet": A}))
    assert r["eslesen"] == ["data/a.parquet"] and (tmp_path / "data/a.parquet").read_bytes() == A


def test_hash_farkinda_parca_silinir_son_dosya_olusmaz(tmp_path):
    m = _manifest(("data/a.parquet", A))
    s = Sunucu({"data/a.parquet": A[:-1] + b"X"})
    r = _calistir(tmp_path, m, s)
    assert r["hash_farkli"] == ["data/a.parquet"] and not (tmp_path / "data/a.parquet").exists()
    assert not list(tmp_path.rglob("*.part"))


def test_fazla_bayt_gelirse_kesilir(tmp_path):
    r = _calistir(tmp_path, _manifest(("data/a.parquet", A)), Sunucu({"data/a.parquet": A + b"fazla"}))
    assert r["boyut_farkli"] == ["data/a.parquet"] and not (tmp_path / "data/a.parquet").exists()


def test_hazir_dosya_icin_istek_gitmez(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/a.parquet").write_bytes(A)
    s = Sunucu({"data/a.parquet": A})
    r = _calistir(tmp_path, _manifest(("data/a.parquet", A)), s)
    assert r["eslesen"] == ["data/a.parquet"] and s.istekler == []


def test_manifest_yolu_klasor_disina_cikamaz(tmp_path):
    m = _manifest(("../kacak.parquet", A))
    r = _calistir(tmp_path / "hedef", m, Sunucu({}))
    assert r["durdu"] and not (tmp_path / "kacak.parquet").exists()
