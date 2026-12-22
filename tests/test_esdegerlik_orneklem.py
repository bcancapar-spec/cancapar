"""tools/esdegerlik_orneklem_kur.py: veri setinden esdegerlik orneklemi (ag yok). Secim kurallari saf fonksiyonlarda."""
import importlib.util
import random
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("esdegerlik_orneklem_kur", KOK / "tools" / "esdegerlik_orneklem_kur.py")
ok = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ok)

BAS = "YARGITAY 3. HUKUK DAIRESI 2023/1 E. 2024/2 K. " * 3
CUMLE = ("Davaci vekili, kiralananin sozlesme suresi sona ermeden tahliye edildigini ve kira bedelinin tahsili gerektigini "
         "ileri surerek davanin kabulunu istemistir.")


def test_alinti_sec_uygun_cumleyi_secer_ve_tekrarlanabilir():
    metin = BAS + "Kisa cumle. " + 'Tirnakli "ifade" iceren uzun bir cumle burada yer alir ve secilmemelidir cunku tirnak vardir. ' \
        + CUMLE + " " + "**Kalin** isaretli bu cumle de uzun olsa bile secilmemesi gereken bir cumle olarak burada durur."
    a = ok.alinti_sec(metin, random.Random(1))
    assert a == CUMLE and a == ok.alinti_sec(metin, random.Random(7))  # tek uygun aday
    assert ok.ALINTI_EN_AZ_KELIME <= len(a.split()) <= ok.ALINTI_EN_COK_KELIME


def test_alinti_sec_uygun_cumle_yoksa_none():
    assert ok.alinti_sec("Kisa. Metin.", random.Random(1)) is None
    assert ok.alinti_sec("", random.Random(1)) is None


def test_ay_dilimi_az_sonuclu_ayi_secer():
    sonuclar = [{"document_id": str(i), "karar_tarihi": t} for i, t in enumerate(
        ["03.02.2022", "17.02.2022", "20.02.2022"] + [f"{g:02d}.05.2022" for g in range(1, 21)] + ["09.07.2022"])]
    d = ok.ay_dilimi_sec(sonuclar, yil=2022)
    assert d == {"tarih_baslangic": "2022-02-01", "tarih_bitis": "2022-02-28", "kritik": ["0", "1", "2"]}
    assert ok.ay_dilimi_sec([{"document_id": "1", "karar_tarihi": "09.07.2022"}], yil=2022) is None  # tek karar: olcut zayif
    assert ok.ay_dilimi_sec([{"document_id": "1", "karar_tarihi": "09.07.2021"},
                             {"document_id": "2", "karar_tarihi": "10.07.2021"}], yil=2022) is None  # yil disi sayilmaz


def test_sahte_kunye_uretimi_var_olani_uretmez():
    ornekler = [{"birim_kodu": "H3", "esas_no": "2022/100", "karar_no": "2023/200"},
                {"birim_kodu": "H3", "esas_no": "2021/5", "karar_no": "2022/7"},
                {"birim_kodu": "D6", "esas_no": "2020/1", "karar_no": "2021/2"}]

    def var(daire, esas, karar):
        return (esas, karar) == ("2022/100", "2022/7")  # bu karisim gercekte varmis gibi davranir

    s = ok.sahte_kunyeler(ornekler, var, uydurma=2, karisik=2, rng=random.Random(1))
    assert all(not var(x["daire"], x["esas_no"], x["karar_no"]) for x in s)
    assert sum(x["tur"] == "uydurma" for x in s) == 2
    karisik = [x for x in s if x["tur"] == "karisik"]
    assert [(x["daire"], x["esas_no"], x["karar_no"]) for x in karisik] == [("H3", "2021/5", "2023/200")]
    for x in s:
        if x["tur"] == "uydurma":
            assert int(x["esas_no"].split("/")[1]) >= ok.UYDURMA_SIRA_TABANI
