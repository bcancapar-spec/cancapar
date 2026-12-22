from datetime import date

from hukuk_mcp.normalize import (CaseNo, canonical_birim, compose_no, court_types_for_birim, fold_with_map,
                                 no_equal, parse_date, parse_kunye, parse_no)


def test_parse_no_variants():
    assert parse_no("2021/35162") == CaseNo(2021, "35162")
    assert parse_no("E. 2021 / 35162") == CaseNo(2021, "35162")
    assert parse_no("2007/5-859") == CaseNo(2007, "5-859")
    assert parse_no("2007/5 - 859") == CaseNo(2007, "5-859")
    assert parse_no("yok") is None


def test_no_equal_ignores_spacing_not_value():
    assert no_equal("2021/35162", "2021 / 35162")
    assert not no_equal("2021/35162", "2021/35163")
    assert not no_equal("", "2021/1")


def test_compose_no_fallback_to_year_seq():
    assert compose_no(2019, 100, None) == "2019/100"
    assert compose_no(2019, 100, "2019/100") == "2019/100"
    assert compose_no(None, None, None) == ""


def test_canonical_birim():
    cases = {
        "11. Hukuk Dairesi": "H11", "11. HD": "H11", "H11": "H11", "h11": "H11", "11.hd": "H11",
        "2. Ceza Dairesi": "C2", "3. Daire": "D3", "Hukuk Genel Kurulu": "HGK", "HGK": "HGK",
        "İdare Dava Daireleri Kurulu": "IDDK", "Hukuk Daireleri Başkanlar Kurulu": "HBK",
        "Askeri Yüksek İdare Mahkemesi 2. Daire": "AYIM2", "24. Hukuk Dairesi": None, "foo": None, "": None,
    }
    for text, code in cases.items():
        assert canonical_birim(text) == code, text


def test_court_types_for_birim():
    assert court_types_for_birim("H11") == ["YARGITAYKARARI"]
    assert court_types_for_birim("HGK") == ["YARGITAYKARARI"]
    assert court_types_for_birim("D3") == ["DANISTAYKARAR"]
    assert court_types_for_birim("IDDK") == ["DANISTAYKARAR"]
    assert court_types_for_birim("AYIM1") == ["DANISTAYKARAR"]
    assert court_types_for_birim(None) == []


def test_parse_kunye():
    k = parse_kunye("Yargıtay 11. Hukuk Dairesi, E. 2021/35162, K. 2021/9017, T. 05.10.2021")
    assert (k.birim, str(k.esas), str(k.karar), k.tarih) == ("H11", "2021/35162", "2021/9017", date(2021, 10, 5))
    k = parse_kunye("2007/5-859 E., 2007/987 K. HGK")
    assert (k.birim, str(k.esas), str(k.karar)) == ("HGK", "2007/5-859", "2007/987")
    k = parse_kunye("E.2021/35162 K.2021/9017")
    assert (str(k.esas), str(k.karar)) == ("2021/35162", "2021/9017")


def test_parse_date():
    assert parse_date("2024-03-05") == date(2024, 3, 5)
    assert parse_date("2024-03-05T00:00:00.000Z") == date(2024, 3, 5)
    assert parse_date("05.03.2024") == date(2024, 3, 5)
    assert parse_date("5/3/2024") == date(2024, 3, 5)
    assert parse_date("31.02.2024") is None
    assert parse_date("") is None


def test_fold_turkish_case_and_quotes():
    a, _ = fold_with_map("İNCELEME ISPARTA", "full")
    b, _ = fold_with_map("inceleme ısparta", "full")
    assert a == b
    q, _ = fold_with_map("“tırnak” – tire", "full")
    assert q == '"tırnak" - tire'
    # diyakritik korunur: s != ş
    s1, _ = fold_with_map("sirket", "full")
    s2, _ = fold_with_map("şirket", "full")
    assert s1 != s2


def test_fold_map_points_to_original():
    text = "ab   CD\n\nef"
    folded, m = fold_with_map(text, "ws")
    assert folded == "ab CD ef"
    assert text[m[folded.index("CD")]] == "C"
    assert text[m[folded.index("ef")]] == "e"
