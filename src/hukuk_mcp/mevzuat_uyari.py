"""Kararin dayandigi mevzuat karardan sonra kalkti mi, degisti mi: karar listesinde her kararin yaninda duran kisa uyari.

Kullanici onayi 2026-12-26: yalniz uyarir, karari elemez ve sirasini degistirmez. Esasa iliskin maddelere bakar; usul ve bozma
maddeleri (HUMK 428 gibi) her kararda gectigi icin uyari uretmez. Emin olunmayan hal BELIRLENEMEDI'dir; hicbir hal "guncel" demez,
cunku degisiklik tablosunda gorunmeyen ictihat degisikligi buradan bilinemez. Degisikligin olaya etkisini avukat degerlendirir.
Saf islevdir: belgeleri cagiran verir, aga ve veritabanina cikmaz.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Callable, Mapping, NamedTuple, Optional

from . import madde_atif as ma
from . import mevzuat_madde as mm
from . import mevzuat_zaman as mz

# Yargilama, teskilat, tebligat ve harc kanunlari: karari denetleyen mahkemenin dayanagidir, olayin esasi degildir.
USUL = frozenset({"1086", "6100", "1412", "5271", "5320", "2577", "2797", "2575", "2576", "5235", "492", "5219", "6110", "6723",
                  "5236", "6217", "1136", "7201", "6216", "6384", "5521", "7036"})
USUL_MADDE = frozenset({"2004:363", "2004:364", "2004:365", "2004:366", "6102:4", "6102:5"})  # icrada istinaf, temyiz; ticari davada gorev
# Hemen her mahkumiyette gecen maddeler (hak yoksunlugu, takdiri indirim, adli para, erteleme, tekerrur, hesap); yanlarinda sucun
# maddesi varsa uyari o maddeden verilir.
CEZA_EKI = frozenset({"5237:50", "5237:51", "5237:52", "5237:53", "5237:58", "5237:61", "5237:62", "5237:63"})
CEZA_KANUNLARI = ("5237", "765")
TERIM_UYUMU = "KHK/700"  # 2018 hukumet sistemi uyumu: "Bakanlar Kurulu" gibi sozleri degistirdi, kurali degil
KISA_AD = {"5237": "TCK", "6098": "TBK", "4721": "TMK", "6102": "TTK", "2004": "İİK", "2918": "KTK", "2709": "Anayasa"}
# Kanun numaralari 1961'de yeniden 1'den basladi. Eski seriden 5000 ve ustu numaralar 2003'ten sonra ikinci kez kullanildi (6763: 1956
# TTK uygulama kanunu ve 2016 uzlastirma kanunu). Yeni seride hangi numaraya hangi gun gelindigi (resmi katalogdan, 2026-12-26):
YENI_SERI = ((5000, date(2003, 11, 19)), (5224, date(2004, 7, 21)), (5368, date(2005, 6, 29)), (5570, date(2006, 12, 30)),
             (5734, date(2008, 2, 8)), (6004, date(2010, 7, 13)), (6328, date(2012, 6, 29)), (6663, date(2016, 2, 10)),
             (7072, date(2018, 3, 8)), (7150, date(2018, 11, 3)), (7441, date(2023, 3, 21)))
# Katalogda yayim tarihi yazmayan eski seri kanunlari
ESKI_SERI = frozenset({"5434", "5521", "5590", "5680", "5846", "5953", "6023", "6136", "6183", "6235", "6245", "6343", "6570", "6643",
                       "6762", "6763", "6802", "6831", "6964", "6968", "7258", "7338", "7397"})
EN_COK_MADDE = 12  # bir kararda bakilan madde; cok anilan once
GOSTERILEN = 2  # uyari metninde adi gecen madde



class Kaynak(NamedTuple):
    """Bir kanun numarasi icin cagiranin verdigi bilgi."""
    tur: str = "Kanun"  # Kanun | KHK | Cumhurbaşkanlığı Kararnamesi
    kalkan: Optional[dict] = None  # butunuyle kalkmissa {"yeni", "tarih"}
    kismi: Optional[dict] = None  # bugunku metinde olmayan maddeleri kalkmissa ayni bilgi
    belge: Optional[tuple["mm.BolmeSonucu", "mz.Belge"]] = None
    neden: str = ""  # belge yoksa neden


def esas_maddeler(atiflar: Mapping[str, int]) -> dict[str, int]:
    """Uyariya konu maddeler: usul kanunlari ve kanun yolu maddeleri cikar; sucun maddesi varsa ceza ekleri de cikar."""
    esas = {m: n for m, n in atiflar.items() if m.partition(":")[0] not in USUL and m not in USUL_MADDE and not ma.kanun_yolu(m)}
    asil = {m: n for m, n in esas.items() if m not in CEZA_EKI}
    return asil if any(m.startswith("5237:") for m in asil) else esas


def numara_supheli(no: str, yayim: Optional[date], karar: Optional[date]) -> bool:
    """Eski seri numara, karar tarihinde yeni bir kanuna da verilmis olabilir mi; oyleyse kararda kanunun adi aranir."""
    n = int(no)
    if n < YENI_SERI[0][0] or not (no in ESKI_SERI or yayim and yayim.year < 1962):
        return False
    return karar is None or karar >= max(t for sinir, t in YENI_SERI if sinir <= n)


def _ad(no: str, madde: str = "", tur: str = "Kanun") -> str:
    kisa = KISA_AD.get(no)
    if madde:
        on, _, sayi = madde.rpartition(" ")
        madde = sayi
        if on := {"gecici": "geçici ", "mukerrer": "mükerrer ", "ek": "ek "}.get(on, ""):
            return f"{kisa or f'{no} sayılı {tur}'} {on}m.{sayi}"
        return f"{kisa} m.{madde}" if kisa else f"{no} sayılı {tur} m.{madde}"
    return f"{no} sayılı {tur}"


def _kaynak(ham: str) -> str:
    if re.fullmatch(r"\d+", ham):
        return f"{ham} sayılı Kanun"
    return "Anayasa Mahkemesi kararı" if "anayasa mahkemesi" in ham.replace("İ", "i").lower() else ham


def _gun(iso: Optional[str]) -> Optional[date]:
    return date.fromisoformat(iso) if iso else None


def _kalkan(no: str, ad: str, k: dict, gun: Optional[date], yenisi_de: bool) -> tuple[str, str]:
    tarih = _gun(k.get("tarih"))
    if gun and tarih and gun < tarih:
        return "TEMIZ", (f"{ad} olay tarihinde yürürlükteydi ({mz.tr(tarih)} tarihinde kalktı)"
                         + ("; yeni kanunun lehe olup olmadığına bakın." if no in CEZA_KANUNLARI else "."))
    yer = f", yerine {k['yeni']} sayılı Kanun geldi" if k.get("yeni") else ""
    metin = f"{ad} " + (f"{mz.tr(tarih)} tarihinde yürürlükten kalktı" if tarih else "yürürlükten kalktı, tarihi okunamadı") + yer
    return "ESKI_KANUN", metin + (" (karar yenisini de anıyor)." if yenisi_de else ".")


def _madde(no: str, madde: str, karar: date, gun: Optional[date], bugun: date, k: Kaynak) -> tuple[str, str]:
    """(durum, aciklama) tek madde icin. durum: MADDE_DEGISTI | OLAYDA_YOKTU | TEMIZ | BELIRSIZ."""
    ad = _ad(no, madde, k.tur)
    if k.belge is None:
        return "BELIRSIZ", f"{_ad(no, tur=k.tur)}: {k.neden or 'metni yerelde yok'}"
    bolunmus, zaman = k.belge
    if gun and zaman.yururluk and gun < zaman.yururluk:
        return "OLAYDA_YOKTU", f"{_ad(no, tur=k.tur)} olay tarihinde yürürlükte değildi; {mz.tr(zaman.yururluk)} tarihinde yürürlüğe girdi."
    etiket = mm.etiket_coz(madde)
    m = mm.madde_bul(bolunmus, etiket, bolge="ana", tekrar_sirasi=None)[1] if etiket else None
    if m is None and k.kismi:
        return _kalkan(no, ad, k.kismi, gun, False)
    if m is None:
        return "BELIRSIZ", f"{ad}: bugünkü metinde tek olarak bulunamadı"
    simdi = mz.tarihte(m, zaman, karar)
    if simdi["durum"] == "YURURLUKTE_DEGIL":  # karar henuz olmayan bir kurali anmaz; numara ya da tarih yanlis okunmus olabilir
        return "BELIRSIZ", f"{ad}: karar tarihinde yürürlükte görünmüyor"
    if gun:
        o_gun = mz.tarihte(m, zaman, gun)
        if o_gun["durum"] == "YURURLUKTE_DEGIL":
            return "OLAYDA_YOKTU", f"{ad} olay tarihinde yürürlükte değildi: {o_gun['aciklama'].rstrip('.')}."
        if o_gun["durum"] == "BELIRSIZ":
            return "BELIRSIZ", f"{ad}: olay tarihindeki hali okunamadı"
    if m.yururlukte == "hayir":
        return "MADDE_DEGISTI", f"{ad} bugün yürürlükte değil."
    if simdi["durum"] == "BELIRSIZ":
        iz = simdi["aciklama"].split(";")[0].strip().rstrip(".")
        return "BELIRSIZ", f"{ad}: değişiklik kaydı kesin okunamadı ({iz[:110] + ('...' if len(iz) > 110 else '')})"
    # Iki tarih arasinda ne oldu: olay tarihi yoksa karardan bugune, varsa karar ile olay arasina bakilir.
    sonra = {(d["kaynak"], d["yururluk"]): d for d in simdi["sonraki_degisiklikler"]}
    if gun:
        sonra |= {(d["kaynak"], d["yururluk"]): d for d in o_gun["sonraki_degisiklikler"]}
    ilgili, olaydan_sonra = [], []
    for (kaynak, _), d in sonra.items():
        t = date(*map(int, reversed(d["yururluk"].split("."))))
        if kaynak == TERIM_UYUMU:
            continue
        if t > bugun:
            ilgili.append((t, d, ""))
        elif gun is None or karar < t <= gun:
            ilgili.append((t, d, "karardan sonra"))
        elif t > gun and t <= karar:
            ilgili.append((t, d, "olaydan sonra, karardan önce"))
        elif t > gun and (d["gecmise_etkili"] or no in CEZA_KANUNLARI):
            ilgili.append((t, d, "olaydan sonra"))
        elif t > gun:
            olaydan_sonra.append(f"{_kaynak(kaynak)} ({mz.tr(t)})")
    if ilgili:
        t, d, ne_zaman = max(ilgili, key=lambda x: x[0])
        son = f"{_kaynak(d['kaynak'])} ({mz.tr(t)})"
        ek = (", geçmişe etkili" if d["gecmise_etkili"] else "") + (
            ", lehe hüküm olabilir" if gun and t > gun and no in CEZA_KANUNLARI else "")
        if not ne_zaman:
            return "MADDE_DEGISTI", f"{ad} {mz.tr(t)} tarihinde değişecek: {_kaynak(d['kaynak'])}{ek}."
        kez = f"{len(ilgili)} kez değişti, sonuncusu {son}" if len(ilgili) > 1 else f"değişti: {son}"
        return "MADDE_DEGISTI", f"{ad} {ne_zaman} {kez}{ek}."
    if olaydan_sonra:
        return "TEMIZ", f"{ad} olaydan sonra değişti: {olaydan_sonra[-1]}; olay tarihinde kararın uyguladığı metin yürürlükteydi."
    return "TEMIZ", ""


_ONCELIK = ("ESKI_KANUN", "OLAYDA_YOKTU", "MADDE_DEGISTI")


def uyar(atiflar: Mapping[str, int], karar: Optional[date], gun: Optional[date], bugun: date,
         kaynak: Callable[[str], Kaynak]) -> dict[str, str]:
    """atiflar: madde_atif.cikar ciktisi (sade anahtarlarla). gun: olay tarihi. Doner: {"durum", "aciklama"}."""
    if karar is None:
        return {"durum": "BELIRLENEMEDI", "aciklama": "Karar tarihi okunamadı; mevzuat değişikliği karşılaştırılamadı."}
    esas = sorted(esas_maddeler(atiflar).items(), key=lambda x: -x[1])[:EN_COK_MADDE]
    if not esas:
        return {"durum": "BELIRLENEMEDI", "aciklama": "Kararda esasa ilişkin kanun maddesi okunamadı."}
    kanunlar = {m.partition(":")[0] for m, _ in esas}
    bulgu: dict[str, dict[str, None]] = {}  # ayni kanunun birkac maddesi ayni cumleyi bir kez soyler
    for m, _ in esas:
        no, _, madde = m.partition(":")
        k = kaynak(no)
        if k.kalkan:
            durum, metin = _kalkan(no, _ad(no, tur=k.tur), k.kalkan, gun, k.kalkan.get("yeni") in kanunlar)
        else:
            durum, metin = _madde(no, madde, karar, gun, bugun, k)
        bulgu.setdefault(durum, {})[metin] = None
    var = [d for d in _ONCELIK if d in bulgu]
    if var:
        metinler = [x for d in var for x in bulgu[d]]
        artan = len(metinler) - GOSTERILEN
        return {"durum": var[0], "aciklama": " ".join(metinler[:GOSTERILEN]) + (f" ({artan} madde daha)" if artan > 0 else "")}
    if belirsiz := list(bulgu.get("BELIRSIZ", ())):
        artan = len(belirsiz) - GOSTERILEN
        return {"durum": "BELIRLENEMEDI", "aciklama": "; ".join(belirsiz[:GOSTERILEN]) + (f" ({artan} madde daha)" if artan > 0 else "") + "."}
    aciklama = " ".join(x for x in bulgu["TEMIZ"] if x) or "Anılan maddelerde karardan sonra değişiklik kaydı görünmüyor."
    return {"durum": "DEGISIKLIK_BULUNMADI", "aciklama": aciklama}
