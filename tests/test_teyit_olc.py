"""Alinti olcum araci: sayimi dogru mu ve bozuk bir sinama yakalanir mi. Sentetik metin, ag yok."""
from hukuk_mcp import kanit as kn
from tools import teyit_olc as to

METIN = "DENEME KANUNU\n" + "\n".join(
    f"Madde {i} – " + " ".join(f"{a}{i}" for a in ("kiraci kiraya veren bedel sure sozlesme taraf bildirim fesih tahliye teminat aidat onarim "
                                                 "teslim ayip ihbar zarar tazminat faiz temerrut ifa kusur sorumluluk devir alt kira aile konut "
                                                 "isyeri depozito kefil").split()) + f" ve {i + 40} gun icinde odenir." for i in range(1, 9))


def test_saglam_sinamada_yanlis_yok():
    s = to.belge_olc(METIN, False, 8, 1)
    assert s["dogru", "dogru"] == s["bozuk", "dogru"] == 8 and s["baska", "dogru"] >= 5
    assert not [k for k in s if k[1] == "yanlis"]


def test_her_seye_evet_diyen_sinama_yakalanir(monkeypatch):
    monkeypatch.setattr(kn, "madde_sonucu", lambda *a, **k: ("TEYIT_EDILDI", ""))
    s = to.belge_olc(METIN, False, 8, 1)
    assert s["bozuk", "yanlis"] == 8 and s["baska", "yanlis"] >= 5


def test_veritabani_yoksa_ne_yapilacagi_soylenir(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HUKUK_MCP_HOME", str(tmp_path / "bos"))
    assert to.main([]) == 2 and "mevzuat_besle" in capsys.readouterr().out
