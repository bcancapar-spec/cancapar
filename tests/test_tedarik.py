"""Disaridan inen her sey tek manifestten: depo, tam commit, boyut, SHA-256, lisans (inceleme 2026-12-26, eksen 2)."""
import hashlib
import importlib.util
import json
import pathlib
import re

import pytest

from hukuk_mcp import arsiv_kur as ak
from hukuk_mcp import gomme, indir, olay, tedarik
from hukuk_mcp import veriseti as vs

KOK = pathlib.Path(__file__).parent.parent
TAM = re.compile(r"^[0-9a-f]{40}$")


def _arac(ad):
    s = importlib.util.spec_from_file_location(ad, KOK / "tools" / f"{ad}.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_her_kaynak_tam_commit_ozet_ve_lisans_tasir():
    for ad, k in tedarik.KAYNAKLAR.items():
        assert TAM.match(k["commit"]), f"{ad}: etiket (v1, v2) tasinabilir; tam commit yazilir"
        assert k["depo"].count("/") == 1 and k["tur"] in ("model", "dataset") and k["lisans"]["kimlik"] and k["lisans"]["adres"].startswith("https://"), ad
        for f in k["dosyalar"]:
            assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and f["size"] > 0 and ".." not in f["path"], (ad, f["path"])


def test_indirme_hatti_manifesti_kullanir():
    for islev, ad in ((ak._bilge_manifesti, "bilge"), (ak._model_manifesti, "e5_hukuk"), (ak._anlam_manifesti, "anlam_dizini")):
        m, k = islev(), tedarik.KAYNAKLAR[ad]
        assert m["commit"] == k["commit"] and m["dosyalar"] == k["dosyalar"] and m[k["tur"]] == k["depo"], ad
        assert all(k["commit"] in indir.kaynak_url(m, f["path"]) for f in m["dosyalar"])


def test_koddaki_sabitler_manifestle_ayni():
    bilge = {f["path"]: f["sha256"] for f in tedarik.KAYNAKLAR["bilge"]["dosyalar"]}
    assert gomme.BILGE_1B.dosyalar["tokenizer.json"] == bilge["tokenizer.json"]
    assert {f"e5-hukuk/{a}": h for a, h in gomme.E5_HUKUK.dosyalar.items()} == {f["path"]: f["sha256"] for f in tedarik.KAYNAKLAR["e5_hukuk"]["dosyalar"]}
    cevir = _arac("bilge_cevir")
    assert cevir.SURUM == gomme.BILGE_1B.surum == tedarik.KAYNAKLAR["bilge"]["kaynak_model"]["commit"]
    assert cevir.KAYNAK["tokenizer.json"] == bilge["tokenizer.json"], "cevirme jetonlayiciyi degistirmez"
    arsiv = json.loads(ak.MANIFEST.read_text(encoding="utf-8"))
    assert (arsiv["dataset"], arsiv["commit"]) == (tedarik.KAYNAKLAR["karar_arsivi"]["depo"], tedarik.KAYNAKLAR["karar_arsivi"]["commit"]) and arsiv["commit"] == vs.SABIT_COMMIT


def test_bilge_lisans_bildirim_ve_marka_metniyle_iner():
    k = tedarik.KAYNAKLAR["bilge"]
    assert {"LICENSE", "NOTICE", "TRADEMARK.md", "donusum.json"} <= {f["path"] for f in k["dosyalar"]}
    assert k["lisans"] == {"kimlik": "bilge-community-1.0", "adres": "https://bilge.gov.tr/license", "bildirim": "Built with Bilge"}


@pytest.mark.skipif(not (KOK / "yayin").is_dir(), reason="belge kaynaklari yalniz asil depoda")
def test_kendi_sayfalarimizdaki_lisans_manifestle_ayni():
    for belge, ad in (("HF-README.md", "anlam_dizini"), ("HF-MODEL-README.md", "bilge")):
        bas = (KOK / "yayin" / belge).read_text(encoding="utf-8").split("---")[1]
        yazilan = {s.split(":", 1)[1].strip().lower() for s in bas.splitlines() if s.startswith(("license:", "license_name:"))}
        assert tedarik.KAYNAKLAR[ad]["lisans"]["kimlik"].lower() in yazilan, belge
    assert "2026, MIT lisansı" in (KOK / "yayin" / "HF-E5-README.md").read_text(encoding="utf-8") and tedarik.KAYNAKLAR["e5_hukuk"]["lisans"]["kimlik"] == "MIT"


def test_bildirim_dosyasi_her_kaynagi_anar():
    metin = (KOK / "NOTICE").read_text(encoding="utf-8")
    assert "saidsurucu/yargi-mcp" in metin and "Built with Bilge" in metin and "https://bilge.gov.tr/license" in metin
    for k in tedarik.KAYNAKLAR.values():
        assert k["depo"] in metin and k["lisans"]["kimlik"] in metin and (k.get("kaynak_model") or k)["depo"] in metin, k["depo"]


@pytest.mark.skipif(not (KOK / "yayin").is_dir(), reason="belge kaynaklari yalniz asil depoda")
def test_belgelerdeki_her_ozet_ve_surum_manifestte_var():
    bilinen = json.dumps(tedarik.KAYNAKLAR) + json.dumps(_arac("bilge_cevir").KAYNAK)
    ornek = {"e4692517000746c9fbc707cad2310327fdfdf60173f8857863315fc9eeea33ef"}  # README'deki ornek kanit ciktisi
    for p in sorted((KOK / "yayin").glob("*.md")):
        for h in re.findall(r"\b(?:[0-9a-f]{64}|[0-9a-f]{40})\b", p.read_text(encoding="utf-8")):
            assert h in bilinen or h in ornek, (p.name, h)


@pytest.mark.skipif(not (KOK / "yayin").is_dir(), reason="belge kaynaklari yalniz asil depoda")
@pytest.mark.parametrize("ad", ["README.md", "KURULUM.md", "HF-MODEL-README.md", "HUKUKCULAR-ICIN.md"])
def test_grafik_birimi_yoksa_ne_olacagi_her_belgede_ayni_yazar(ad):
    metin = " ".join((KOK / "yayin" / ad).read_text(encoding="utf-8").split())
    assert "Intel grafik birimi" in metin and "arama küçük modelle" in metin and f"{olay.YENIDEN_BELLEK_GB:.0f} GB boş bellek" in metin


# ------------------------------------------------------------------ acilista donusum.json denetimi
def _model(tmp_path, **degis):
    d = tmp_path / "bilge"
    d.mkdir()
    for ad in ("int8.xml", "int8.bin", "tokenizer.json"):
        (d / ad).write_bytes(ad.encode())
    ozet = {ad: hashlib.sha256(ad.encode()).hexdigest() for ad in ("int8.xml", "int8.bin", "tokenizer.json")}
    (d / "donusum.json").write_text(json.dumps({"surum": gomme.BILGE_1B.surum, "dosyalar": ozet} | degis), encoding="utf-8")
    return d


@pytest.mark.parametrize("degis", [{"dosyalar": {}}, {"dosyalar": None}, {"dosyalar": {"int8.xml": hashlib.sha256(b"int8.xml").hexdigest()}}])
def test_eksik_yazilmis_donusum_kaydi_denetimden_gecmez(tmp_path, degis):
    with pytest.raises(gomme.GommeHatasi, match="donusum.json"):
        gomme.donusum_dogrula(_model(tmp_path, **degis), gomme.BILGE_1B)


def test_donusum_kaydi_bozuksa_arama_kucuk_modelle_surer(tmp_path, monkeypatch):
    (d := _model(tmp_path)).joinpath("donusum.json").write_text(json.dumps({"surum": gomme.BILGE_1B.surum}), encoding="utf-8")
    monkeypatch.setattr(gomme, "bilge_dizini_bul", lambda: d)
    monkeypatch.setattr(gomme, "bos_bellek_gb", lambda: 32.0)
    with pytest.raises(olay.ModelYok, match="dogrulanamadi"):
        olay.yerel_yeniden()


def test_yayimlanan_dosya_ile_yerelde_cevrilen_ayrilir(tmp_path, monkeypatch, caplog):
    d = _model(tmp_path)
    with caplog.at_level("INFO", logger="hukuk_mcp"):
        assert gomme.donusum_dogrula(d, gomme.BILGE_1B) == "yerel_cevirme"
        yayin = [{"path": ad, "size": 1, "sha256": hashlib.sha256(ad.encode()).hexdigest()} for ad in ("int8.xml", "int8.bin")]
        monkeypatch.setitem(tedarik.KAYNAKLAR, "bilge", tedarik.KAYNAKLAR["bilge"] | {"dosyalar": yayin})
        assert gomme.donusum_dogrula(d, gomme.BILGE_1B) == "yayimlanan"
    assert [r.getMessage() for r in caplog.records] == [f"BILGE dogrulandi: kaynak surum fe80faa, int8.bin {hashlib.sha256(b'int8.bin').hexdigest()[:12]}, {k}"
                                                        for k in ("yerel_cevirme", "yayimlanan")]


# ------------------------------------------------------------------ lisans kaydi, uzanti ozeti
def test_bilge_kurulunca_lisans_kaydi_yazilir(tmp_path, monkeypatch):
    monkeypatch.setattr(gomme, "MODELLER", tmp_path)

    def sahte(manifest, hedef, log):
        hedef.mkdir(parents=True)
        for f in manifest["dosyalar"]:
            (hedef / f["path"]).write_bytes(b"x")

    monkeypatch.setattr(ak, "dosyalari_indir", sahte)
    ak._bilge_kur(lambda *_: None)
    k = json.loads(next(tmp_path.glob("*-int8/lisans_kaydi.json")).read_text(encoding="utf-8"))
    b = tedarik.KAYNAKLAR["bilge"]
    assert k["lisans"] == b["lisans"] and k["commit"] == b["commit"] and k["lisans_sha256"] == next(f["sha256"] for f in b["dosyalar"] if f["path"] == "LICENSE")
    assert re.match(r"\d{4}-\d\d-\d\dT", k["zaman"]) and "kabul" in k["aciklama"]


def test_komutla_kurulumda_lisans_bildirimi_indirmeden_once_yazilir(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HUKUK_MCP_HOME", str(tmp_path))
    monkeypatch.setattr("hukuk_mcp.yerlesik.yerlestir", lambda *_: None)
    monkeypatch.setattr(ak, "calistir", lambda ayar, log: log("INDIRME") or 0)
    assert ak.main([]) == 0
    cikti = capsys.readouterr().out
    assert tedarik.KAYNAKLAR["bilge"]["lisans"]["adres"] in cikti.split("INDIRME")[0]


def test_uzanti_dosyasinin_ozeti_yanina_yazilir(tmp_path):
    m = _arac("mcpb_kur")
    (tmp_path / m.DOSYA).write_bytes(b"paket")
    p = m.ozet_yaz(tmp_path / m.DOSYA)
    assert p.name == "SHA256SUMS" and p.read_bytes() == f"{hashlib.sha256(b'paket').hexdigest()}  hukuk-mcp.mcpb\n".encode()
    assert "Built with Bilge" in m.UZUN
