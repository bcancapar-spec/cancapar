"""Modellerin ayri surecte calismasi: olcum (2026-12-22) grafik biriminin ayirdigi bellegin ~2,5 GB'inin surec kapanmadan
geri verilmedigini gosterdi. Testler gercek alt surec acar; model yerine surecin icinde kurulan sahte kodlayici vardir."""
import os
import subprocess
import sys
import time

import pytest

np = pytest.importorskip("numpy")

from hukuk_mcp import olay as ol  # noqa: E402
from hukuk_mcp.model_sureci import SurecKodlayici, SurecHatasi  # noqa: E402

_BAS = """
import sys, time
import numpy as np
from hukuk_mcp.model_sureci import hizmet
from hukuk_mcp.olay import ModelYok
class K:
    kimlik, boyut = "sahte@1", 3
    def kodla(self, metinler, tur):
"""
_UZUNLUK = "        return np.array([[len(m), m.count('ş'), tur == 'sorgu'] for m in metinler], np.float32)\n"


def _komut(govde=_UZUNLUK, kur="K"):
    return [sys.executable, "-c", _BAS + govde + f"\nhizmet({kur})\n"]


def _bekle(kosul, sn=15):
    son = time.monotonic() + sn
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.05)
    return False


def _yasiyor(pid):
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True, errors="replace")
        return f'"{pid}"' in r.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_vektorler_ve_turkce_metin_surec_sinirindan_bozulmadan_gecer():
    k = SurecKodlayici(_komut())
    try:
        assert (k.kimlik, k.boyut) == ("sahte@1", 3)
        v = k.kodla(["şahsın işi\n\"tırnak\"", "a"], "belge")
        assert v.dtype == np.float32 and v.tolist() == [[19.0, 2.0, 0.0], [1.0, 0.0, 0.0]]
        assert k.kodla(["ş"], "sorgu").tolist() == [[1.0, 1.0, 1.0]] and k.kodla([], "belge").shape == (0, 3)
    finally:
        k.kapat()


def test_surecte_ekrana_yazilan_metin_cevabi_bozmaz():
    k = SurecKodlayici(_komut("        print('gurultu', flush=True)\n" + _UZUNLUK))
    try:
        assert k.kodla(["ab"], "belge").tolist() == [[2.0, 0.0, 0.0]]
    finally:
        k.kapat()


@pytest.mark.parametrize("cekirdek, beklenen", [(16, 8), (10, 8), (8, 6), (4, 2), (2, 1), (None, 1)])
def test_islemcide_calisan_model_en_az_iki_cekirdegi_bos_birakir(monkeypatch, cekirdek, beklenen):
    from hukuk_mcp import gomme

    monkeypatch.setattr(gomme.os, "cpu_count", lambda: cekirdek)
    assert gomme.is_parcacigi() == beklenen


def test_model_acilamazsa_sebep_gelir():
    with pytest.raises(ol.ModelYok, match="bos bellek az"):
        SurecKodlayici(_komut() [:2] + [_BAS + _UZUNLUK + "\ndef kur(): raise ModelYok('bos bellek az')\nhizmet(kur)\n"])


def test_kapatilan_surec_gercekten_biter():
    k = SurecKodlayici(_komut())
    pid = k.pid
    assert _yasiyor(pid)
    k.kapat()
    assert _bekle(lambda: not _yasiyor(pid))
    with pytest.raises(SurecHatasi):
        k.kodla(["a"], "belge")
    k.kapat()  # ikinci kez sorunsuz


def test_hata_metni_tasimaz_ve_surec_kapanir():
    k = SurecKodlayici(_komut("        raise ValueError(metinler[0])\n"))
    with pytest.raises(SurecHatasi) as e:
        k.kodla(["gizli anlatim"], "belge")
    assert "ValueError" in str(e.value) and "gizli" not in str(e.value) and _bekle(lambda: not _yasiyor(k.pid))


def test_cevap_vermeyen_surec_sure_dolunca_kapatilir():
    k = SurecKodlayici(_komut("        time.sleep(60)\n"), sure_sn=0.5)
    t = time.monotonic()
    with pytest.raises(SurecHatasi):
        k.kodla(["a"], "belge")
    assert time.monotonic() - t < 15 and _bekle(lambda: not _yasiyor(k.pid))


def test_sunucu_aniden_kapanirsa_model_sureci_yetim_kalmaz():
    kod = ("import os,sys\nfrom hukuk_mcp.model_sureci import SurecKodlayici\n"
           f"k=SurecKodlayici({_komut()!r})\nprint(k.pid,flush=True)\nos._exit(1)\n")
    r = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True, timeout=60)
    pid = int(r.stdout.strip())
    assert _bekle(lambda: not _yasiyor(pid))


def test_bosta_kalan_arayici_sureci_kapatir(monkeypatch):
    monkeypatch.setattr(ol, "ADAY", 0)
    acik = []
    a = ol.OlayArayici(lambda: acik.append(SurecKodlayici(_komut())) or acik[-1])
    assert a.sirala("soru", [("1", "metin")])
    assert a.birak(0) is True and _bekle(lambda: not _yasiyor(acik[0].pid))


def test_calisirken_bozulan_surec_yeniden_acilir(monkeypatch):
    monkeypatch.setattr(ol, "ADAY", 0)
    acik = []
    a = ol.OlayArayici(lambda: acik.append(SurecKodlayici(_komut())) or acik[-1])
    a.sirala("soru", [("1", "metin")])
    acik[0].kapat()  # surucu cokmesi
    assert [x["kimlik"] for x in a.sirala("baska", [("2", "metin")])] == ["2"] and len(acik) == 2
    a.birak(0)


def test_gercek_komut_calisma_klasorundeki_dosyayi_modul_sanmaz(tmp_path, monkeypatch):
    """Sunucu, Claude'un actigi herhangi bir klasorde baslar; oradaki json.py ya da numpy.py calistirilmamali."""
    for ad in ("json.py", "numpy.py", "struct.py"):
        (tmp_path / ad).write_text("raise SystemExit('klasordeki dosya calisti')")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HUKUK_BILGE_MODEL_DIR", str(tmp_path / "yok"))
    with pytest.raises(ol.ModelYok, match="kurulu degil"):
        SurecKodlayici("yeniden")


def test_bos_kalan_model_kendiliginden_kapanir(monkeypatch):
    monkeypatch.setattr(ol, "ADAY", 0)
    monkeypatch.setattr(ol, "BOSTA_SN", 1.0)
    acik = []
    a = ol.OlayArayici(lambda: acik.append(SurecKodlayici(_komut())) or acik[-1])
    a.sirala("soru", [("1", "metin")])
    assert _yasiyor(acik[0].pid) and _bekle(lambda: not _yasiyor(acik[0].pid), 10)
    assert a.sirala("soru", [("2", "metin")]) and len(acik) == 2  # sonraki aramada yeniden acilir
    a.birak(0)
