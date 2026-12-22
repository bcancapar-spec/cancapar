import argparse
import importlib.util
import json
import pathlib

import httpx

SPEC = importlib.util.spec_from_file_location("probe", pathlib.Path(__file__).parent.parent / "tools" / "probe_endpoints.py")
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


async def test_probe_runs_against_fake_and_writes_report(tmp_path, fake):
    args = argparse.Namespace(out=str(tmp_path / "r.json"), interval=0.0, burst=True)
    rep = await probe.amain(args, transport=httpx.MockTransport(fake.handler))
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert saved["A_search_basic"]["item_count"] == 3
    assert saved["B_date_filter"]["honored"] is False  # fake upstream tarih filtresini yok sayar -> yakalanmali
    assert saved["C_number_search"]["quoted"]["target_in_results"] is True
    assert saved["E_document"]["mimeType"] == "text/html" and saved["E_document"]["utf8_strict_ok"] is True
    assert saved["F_mevzuat_discovery"]["site"]["status"] == 404
    assert all(c["maybe_exists"] is False for c in saved["F_mevzuat_discovery"]["bedesten_candidates"])
    assert saved["G_burst"]["sent"] == 15 and saved["G_burst"]["first_429_at"] is None
    assert "Tarih filtresi" in probe.summarize(rep)
    h = saved["H_bulk"]
    assert h["mevzuat_list"]["total"] == 1 and h["mevzuat_list"]["item_keys"] == ["mevzuatAdi", "mevzuatId", "mevzuatNo"]
    assert h["mevzuat_content"]["has_madde_marker"] is True and h["mevzuat_content"]["decoded_bytes"] > 0
    assert set(h["emsal_page_size"]) == {"100", "500"} and "status" in h["minimal_headers"]
    assert len(h["emsal_multi_id"]) == 2  # iki alan adi denendi; sonuc ne olursa olsun kayda gecti
    assert saved["G2_mevzuat_1_1s"]["first_429_at"] is None
    assert "Mevzuat tam metin" in probe.summarize(rep)


def test_hf_manifest_dogrulama(tmp_path):
    import hashlib

    spec = importlib.util.spec_from_file_location("hfv", pathlib.Path(__file__).parent.parent / "tools" / "hf_veri_seti_dogrula.py")
    hfv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hfv)
    real = json.loads(hfv.MANIFEST.read_text(encoding="utf-8"))
    assert real["dosya_sayisi"] == len(real["dosyalar"]) == 30 and all(len(f["sha256"]) == 64 for f in real["dosyalar"])
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.parquet").write_bytes(b"merhaba")
    (tmp_path / "a" / "y.parquet").write_bytes(b"degisti")
    m = {"dosyalar": [
        {"path": "a/x.parquet", "size": 7, "sha256": hashlib.sha256(b"merhaba").hexdigest()},
        {"path": "a/y.parquet", "size": 7, "sha256": hashlib.sha256(b"orijinal").hexdigest()},
        {"path": "a/z.parquet", "size": 1, "sha256": "0" * 64},
    ]}
    r = hfv.verify(tmp_path, m, log=lambda *_: None)
    assert r["eslesen"] == ["a/x.parquet"] and r["hash_farkli"] == ["a/y.parquet"] and r["eksik"] == ["a/z.parquet"]
    assert hfv.verify(tmp_path, m, size_only=True, log=lambda *_: None)["eslesen"] == ["a/x.parquet", "a/y.parquet"]
