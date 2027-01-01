"""tools/aday_olc.py: aday havuzu olcumunun ozetleme, siniflama ve gerileme karari (ag ve arsiv gerekmez)."""
import importlib.util
import pathlib

import pytest

_s = importlib.util.spec_from_file_location("aday_olc", pathlib.Path(__file__).parent.parent / "tools" / "aday_olc.py")
ao = importlib.util.module_from_spec(_s)
_s.loader.exec_module(ao)


def _k(kimlik, sira, **ek):
    return {"kimlik": kimlik, "sira": sira, "daire_secildi": True, "vektor": True, **ek}


def test_ozet_her_havuz_boyunda_bulunani_sayar():
    o = ao.ozetle([_k("a", 1), _k("b", 190), _k("c", 191), _k("d", None)])
    assert o["bulunan"] == {"190": 2, "260": 3, "400": 3, "600": 3, "1000": 3} and o["soru"] == 4


@pytest.mark.parametrize("kayit,sinif", [
    (_k("a", 190), "aday"), (_k("a", 191), "sirada_geride"), (_k("a", None), "ilk_1000_disinda"),
    (_k("a", None, daire_secildi=False), "daire_secilmedi"), (_k("a", 700, daire_secildi=False), "daire_secilmedi"),
    (_k("a", None, vektor=False), "vektoru_yok"), (_k("a", None, arsivde=False), "arsivde_yok")])
def test_kayip_sinifi(kayit, sinif):
    assert ao.sinif(kayit) == sinif


def test_gerileme_bulunan_azalinca_ya_da_soru_kumesi_degisince_soylenir():
    taban = {"sorular": [_k("a", 5), _k("b", 200), _k("c", 90)]}
    assert ao.gerileme(taban, [_k("a", 80), _k("b", 150), _k("c", 100)]) == []
    assert ao.gerileme(taban, [_k("a", 191), _k("b", 150), _k("c", 100)]) == [], "biri dustu biri girdi: sayi ayni"
    assert "3 yerine" not in "".join(ao.gerileme(taban, [_k("a", 5), _k("b", 200), _k("c", 90)]))
    assert ao.gerileme(taban, [_k("a", 191), _k("b", 200), _k("c", 90)]) == ["190 adayda bulunan 2 yerine 1; yitirilen: a"]
    assert ao.gerileme(taban, [_k("a", 5)]) == ["soru kumesi tabanla ayni degil"]
