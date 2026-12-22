"""TASARIM 15.1 (ortak sorgu cozumleyici) ve 15.2 (anilan_kararlar, ictihat_dogrula siniri)."""
import json

import pytest
from fastmcp import Client

from hukuk_mcp.normalize import fold_with_map
from hukuk_mcp.sorgu import SorguHatasi, coz, mantiksal_mi
from hukuk_mcp.verify import anilan_kararlari_cikar


async def call(server, name, **args):
    async with Client(server) as c:
        r = await c.call_tool(name, args, raise_on_error=False)
    return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)


def _f(s):
    return fold_with_map(s, "full")[0]


# --- sorgu cozumleyici ---

METIN = "Kira sözleşmesi; tahliye taahhüdü ISLAK imza ile verilmiş; kiracı İTİRAZ etti."


@pytest.mark.parametrize("ifade,beklenen", [
    ('"tahliye taahhüdü" AND (imza OR muvafakat)', True),
    ('"tahliye taahhüdü" AND muvafakat', False),
    ("kira OR muvafakat", True),
    ("kira NOT itiraz", False),
    ("kira -kefil", True),
    ("+kira +itiraz", True),
    ("kira kefil", False),            # mantiksal kipte bitisik terimler VE
    ("(imza OR kefil) AND NOT kefil", True),
])
def test_degerlendirme(ifade, beklenen):
    assert coz(ifade).degerlendir(_f(METIN)) is beklenen


def test_olumlu_terimler_haric_terimi_icermez_ve_katlanir():
    q = coz('"Tahliye Taahhüdü" AND (İMZA OR muvafakat) NOT kefil -ipotek')
    assert q.olumlu_terimler() == [_f("tahliye taahhüdü"), _f("imza"), _f("muvafakat")]


@pytest.mark.parametrize("ifade", ["(kira", "kira)", '"acik tirnak', "AND", "kira AND", "kira OR OR imza", "()"])
def test_sozdizimi_hatasi(ifade):
    with pytest.raises(SorguHatasi):
        coz(ifade)


@pytest.mark.parametrize("ifade,beklenen", [
    ("tahliye taahhudu", False), ("2007/5-859", False), ("Mülga - 17/4/2013", False),
    ('"tahliye"', True), ("\u201ctahliye\u201d", True), ("kira AND imza", True), ("kira -kefil", True), ("(kira)", True),
    ("kira and imza", False),  # operator yalniz buyuk harfle (Solr gibi)
])
def test_mantiksal_mi(ifade, beklenen):
    assert mantiksal_mi(ifade) is beklenen


# --- ictihat_icinde_ara ---

async def test_icinde_ara_duz_ifade_eski_davranis_ve_not(server):
    r = await call(server, "ictihat_icinde_ara", belge_id="100001", ifade="son çare")
    assert r["mod"] == "ifade" and r["toplam_eslesme"] == 1 and "eslesme_notu" in r
    r = await call(server, "ictihat_icinde_ara", belge_id="100001", ifade="olmayan ifade")
    assert r["toplam_eslesme"] == 0 and "hukum olmadigini gostermez" in r["eslesme_notu"]


async def test_icinde_ara_mantiksal(server):
    r = await call(server, "ictihat_icinde_ara", belge_id="100001", ifade='"son çare" AND (ortaklık OR kefil) NOT ipotek')
    assert r["mod"] == "mantiksal" and r["sorgu_saglandi"] is True
    assert {h["terim"] for h in r["eslesmeler"]} == {_f("son çare"), _f("ortaklık")}
    konumlar = [h["konum"] for h in r["eslesmeler"]]
    assert konumlar == sorted(konumlar)
    r = await call(server, "ictihat_icinde_ara", belge_id="100001", ifade="ortaklık AND ipotek")
    assert r["sorgu_saglandi"] is False and r["toplam_eslesme"] >= 1  # ortaklik bulunur ama sorgu saglanmaz


async def test_icinde_ara_sozdizimi_hatasi_gecersiz_girdi(server):
    r = await call(server, "ictihat_icinde_ara", belge_id="100001", ifade="(kira AND")
    assert r["hata"] == "gecersiz_girdi"


# --- anilan_kararlar ---

ATIFLI = (
    "T.C. YARGITAY 3. HUKUK DAİRESİ Esas No: 2021/100 Karar No: 2022/200 Tarih: 01.02.2022. "
    "Nitekim Yargıtay Hukuk Genel Kurulunun 12.12.2007 gün ve 2007/5-859 E., 2007/987 K. sayılı kararında da bu ilke "
    "benimsenmiştir. Dairemizin 05.10.2021 tarih ve 2021/35162 Esas, 2021/9017 Karar sayılı ilamında ise farklı bir "
    "durum vardır. Anayasa Mahkemesinin 14/1/2016 tarihli ve E.: 2015/1, K.: 2016/2 sayılı Kararı ile iptal edilmiştir. "
    "Yukarıda anılan HGK 2007/5-859 E., 2007/987 K. kararı tekrar edilir. 2020 yılında 2021/5 sayılı dosya açılmıştır."
)


def test_anilan_kararlar_cikarilir_kendisi_ve_tekrar_atilir():
    r = anilan_kararlari_cikar(ATIFLI, "2021/100", "2022/200")
    assert [(a["esas_no"], a["karar_no"]) for a in r] == [("2007/5-859", "2007/987"), ("2021/35162", "2021/9017"),
                                                         ("2015/1", "2016/2")]
    assert [a["tarih"] for a in r] == ["12.12.2007", "05.10.2021", "14.01.2016"]
    assert "Hukuk Genel Kurulu" in r[0]["baglam"] and "Dairemizin" in r[1]["baglam"]


def test_anilan_kararlar_kendi_numarasi_bilinmezse_bas_bolge_atlanir():
    r = anilan_kararlari_cikar(ATIFLI, None, None)
    assert ("2021/100", "2022/200") not in [(a["esas_no"], a["karar_no"]) for a in r] and len(r) == 3


def test_anilan_kararlar_tek_numara_atif_sayilmaz():
    assert anilan_kararlari_cikar("Davaci 2021/5 sayili dosyada ve 2019/7 esasta taraftir.", None, None) == []


async def test_getir_ilk_sayfada_anilan_kararlar(server):
    r1 = await call(server, "ictihat_getir", belge_id="100001")
    assert r1["anilan_kararlar"] == [] and "anilan_notu" in r1
    r2 = await call(server, "ictihat_getir", belge_id="100001", sayfa=2)
    assert "anilan_kararlar" not in r2


# --- ictihat_dogrula siniri (15.2) ---

async def test_dogrula_aciklamasi_destek_iddiasi_tasimaz(server):
    async with Client(server) as c:
        tools = {t.name: t for t in await c.list_tools()}
    assert "iddiayi destekledigini gostermez" in tools["ictihat_dogrula"].description
