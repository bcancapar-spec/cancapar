"""Avukata gosterilecek kanit: neyin, hangi resmi metinle, ne zaman karsilastirildigi (saf islevler; ag ve disk yok).

Kanit metni sohbet modelinin degistirmeden gosterecegi hazir Turkce metindir. Uc sey ayri tutulur: ne sinandi, resmi metin
ne diyor, kanitin siniri ne. Sonuc sozcugu arac cevabindaki `sonuc` alanindan uretilir; burada yeni hukum verilmez.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from . import mevzuat_madde as mm
from .normalize import fold_with_map
from .envelope import TEYIT_ENGELI
from .verify import QuoteResult, _find, locate

SONUC_ADI = {"TEYIT_EDILDI": "DOĞRULANDI", "KISMI": "KISMEN DOĞRULANDI", "HATALI": "HATALI", "BELIRSIZ": "BELİRSİZ"}
# Sonuc TEYIT_EDILDI iken kesin teyidi engelleyen nedenler, avukat diliyle. Baslik en agir nedene gore yazilir.
ENGEL_SOZU = {
    "alinti_yarim": "alıntı cümlenin ortasında bitiyor, cümlenin devamı anlamı değiştirebilir",
    "alinti_gerekce_disinda": "alıntı kararı veren dairenin kendi gerekçesinden değil",
    "kunye_daire_verilmedi": "daire yazılmadı; aynı numarayı taşıyan başka bir daire kararı olabilir, daireyi yazıp yeniden sınayın",
    "mevzuat_gecici_madde": "geçici madde yalnız kendi yazdığı dönem ve olaylara uygulanır; dönemi metinden okuyun",
    "mevzuat_mulga": "bu mevzuat yürürlükten kalkmış",
    "mevzuat_tarihsel_surum_yok": "olay tarihindeki metin elde yok ya da kesin belirlenemedi",
    "mevzuat_tarih_verilmedi": "madde sonradan değişmiş, olay tarihi verilmediği için bugünkü metin sınandı",
    "mevzuat_uygulama_kaydi": "maddenin uygulanmasını sınırlayan ya da erteleyen kayıt var",
    "mevzuat_yerel_kopya": "resmi site yanıt vermedi, daha önce alınmış metin kullanıldı",
    "mevzuat_goruntuden_okundu": "belge görüntüden okundu, harf hatası olabilir",
    "mevzuat_dogrulanmadi": "maddelere ayırma bu belge türünde canlı denenmedi",
    "kismi_sonuc": "kaynak eksik yanıt verdi",
    "resmi_kol_eksik": "resmi sitedeki yeni kararlar eksik alındı",
    "resmi_kol_suruyor": "resmi sitedeki yeni kararlar henüz okunuyor"}
_ENGEL_BASLIGI = {"alinti_yarim": "ALINTI YARIM, KESİN TEYİT YOK", "alinti_gerekce_disinda": "METİNDE VAR, AMA DAİRENİN GÖRÜŞÜ DEĞİL",
                  "kunye_daire_verilmedi": "KARAR BULUNDU, DAİRESİ SINANMADI"}
assert set(ENGEL_SOZU) == set(TEYIT_ENGELI)
TR_SAATI = timezone(timedelta(hours=3))  # Turkiye saati (2016'dan beri yil boyu UTC+3)
_DIPNOT_REF = re.compile(r"\[\d{1,4}\]")
_UYGULAMA = re.compile(r"uygulan(?:maz|mayacak|maya|ır|acak|ma)|süreyle|ertelen", re.I)
_TIRNAK_ICI = re.compile(r"“[^“”]*”")
_BAGLAM = 160

ALINTI_SOZU = {"birebir": "resmi metinde birebir var",
               "normalize": "resmi metinde var (yalnız büyük/küçük harf, noktalama ya da boşluk farkı)",
               "yok": "resmi metinde yok", "cok_kisa": "sınanamadı (çok kısa)"}
ROL_ADI = {"gerekce": "gerekçe", "sonuc": "sonuç", "dava": "dava (taraf iddiası)", "cevap": "cevap (taraf savunması)",
           "ilk_derece": "ilk derece kararının özeti", "istinaf": "istinaf kararının özeti", "temyiz": "temyiz sebepleri",
           "surec": "yargılama süreci", "karsi_oy": "karşı oy"}


KATALOGSUZ_NOT = "Dikkat: Bu mevzuat yerel katalogda yok; yürürlükten kaldırılmış olup olmadığı denetlenemedi."


def zaman(iso: str | None) -> str:
    try:
        t = datetime.fromisoformat(str(iso))
    except ValueError:
        return "bilinmiyor"
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(TR_SAATI).strftime("%d.%m.%Y %H:%M")


def _engeller(kodlar) -> list[str]:
    return [k for k in ENGEL_SOZU if k in kodlar]


def kanit_basligi(sonuc: str, kodlar) -> str:
    """Kanitin ilk satiri `kesin_teyit` ile ayni seyi soyler: engel varken "DOĞRULANDI" yazmaz."""
    engel = _engeller(kodlar) if sonuc == "TEYIT_EDILDI" else []
    return f"KANIT: {_ENGEL_BASLIGI.get(engel[0], 'METİNDE VAR, KESİN TEYİT YOK') if engel else SONUC_ADI[sonuc]}"


def _engel_satiri(sonuc: str, kodlar) -> str:
    engel = _engeller(kodlar) if sonuc in ("TEYIT_EDILDI", "KISMI") else []
    return f"Kesin teyit verilmedi: {'; '.join(ENGEL_SOZU[k] for k in engel)}." if engel else ""


def _yarim_satiri(devam: str) -> str:
    return f"Dikkat: Alıntı cümlenin ortasında bitiyor. Cümlenin devamı: \"{devam}\" Cümlenin tamamını alıntılayın." if devam else ""


def pasaj(metin: str, qr: QuoteResult) -> str:
    """Resmi metinden alintinin gectigi yer; alinti « » arasinda."""
    if qr.offset is None or qr.durum not in ("birebir", "normalize"):
        return ""
    son = qr.offset + (qr.uzunluk or 0)
    a, b = max(0, qr.offset - _BAGLAM), min(len(metin), son + _BAGLAM)
    s = metin[a:qr.offset] + "«" + metin[qr.offset:son] + "»" + metin[son:b]
    return ("..." if a else "") + " ".join(s.split()) + ("..." if b < len(metin) else "")


# ------------------------------------------------------------------ madde: alintinin sinanmasi

def _isaretsiz(s: str) -> str:
    for bas, son, _ in reversed(mm._isaret_araliklari(s)):
        s = s[:bas] + " " + s[son:]
    return re.sub(r"[ \t]{2,}", " ", s)


@dataclass
class MaddeAlintisi:
    qr: QuoteResult
    metin: str  # karsilastirmanin yapildigi metin (dipnot atiflari ayiklanmis)
    eski: dict | None = None  # {"dipnot", "eski", "yeni"}: alinti maddenin degisiklikten onceki ibaresini tasiyor
    baska_maddede: list[str] = field(default_factory=list)
    onceki: str = ""  # mulga belgede ayni maddenin eski metni alintiyi tasiyorsa o metnin basi


def _isaretler_yerinde(duz: str, soru: str) -> bool:
    """Alintidaki degisiklik notlari metinde de ayni yerde mi? Metnin alintida olmayan notlari atlanir, olanlari yerinde kalir."""
    verilen = {fold_with_map(soru[bas:son], "full")[0] for bas, son, _ in mm._isaret_araliklari(soru)}
    if not verilen:
        return True
    s = duz
    for bas, son, _ in reversed(mm._isaret_araliklari(duz)):
        if fold_with_map(duz[bas:son], "full")[0] not in verilen:
            s = s[:bas] + " " + s[son:]
    return locate(re.sub(r"[ \t]{2,}", " ", s), soru).durum in ("birebir", "normalize")


def maddede_sina(metin: str, alinti: str) -> tuple[QuoteResult, str]:
    """Once dipnot atiflari, bulunmazsa degisiklik isaretleri de ayiklanir: ikisi de kanun metni degil, yayimcinin notudur."""
    duz = _DIPNOT_REF.sub("", metin)
    soru = _DIPNOT_REF.sub("", alinti)
    qr = locate(duz, soru)
    if qr.durum == "yok":
        cok_duz = _isaretsiz(duz)
        notlar_resmi = all(_find(duz, soru[bas:son], "full") for bas, son, _ in mm._isaret_araliklari(soru))  # uydurma not elenir
        if cok_duz != duz and notlar_resmi:
            q2 = locate(cok_duz, _isaretsiz(soru))
            if q2.durum in ("birebir", "normalize") and _isaretler_yerinde(duz, soru):
                q2.durum = "normalize"
                q2.notlar = ["Alinti, metindeki degisiklik isaretleri (orn. 'Degisik ibare: ...') atlanarak eslesti."]
                return q2, cok_duz
    return qr, duz


def eski_ibareli(metin: str, alinti: str, ibareler: list[dict]) -> dict | None:
    """Alinti, dipnotta yazan eski ibareyle kurulan metinde geciyor mu? Eski madde metni kurulmaz, yalniz tek ibare denenir."""
    soru = _DIPNOT_REF.sub("", alinti)
    for x in ibareler:
        if x["yeni"] and x["eski"]:
            aday = metin.replace(x["yeni"], x["eski"])
            if aday == metin:
                konum = _find(metin, x["yeni"], "full", sozcuk=False)
                aday = metin[:konum[0]] + x["eski"] + metin[konum[1]:] if konum else metin
            if aday != metin and locate(aday, soru).durum in ("birebir", "normalize"):
                return x
        if x["eski"] and locate(x["eski"], soru).durum in ("birebir", "normalize"):
            return x
    return None


def onceki_metinde(maddeler: list[mm.Madde], m: mm.Madde, alinti: str) -> str:
    """Mulga kanun belgesindeki eski metin bolumunde ayni madde alintiyi tasiyor mu? Tasiyorsa gectigi yer."""
    for x in maddeler:
        if x.bolge == "eski_metin" and x.etiket == m.etiket:
            qr, duz = maddede_sina(x.metin, alinti)
            if qr.durum in ("birebir", "normalize"):
                return f"{' '.join(duz.split())[:90]}... | {pasaj(duz, qr)}"
    return ""


def baska_maddeler(maddeler: list[mm.Madde], alinti: str, haric: mm.Madde | None, en_cok: int = 3) -> list[str]:
    """Alintinin gectigi oteki ana maddeler: madde numarasi yanlis yazilmis atifi yakalar."""
    soru, out = _DIPNOT_REF.sub("", alinti).strip(), []
    for m in maddeler:
        if m is haric or m.bolge != "ana":
            continue
        if _find(_DIPNOT_REF.sub("", m.metin), soru, "full"):
            out.append(m.etiket.anahtar())
            if len(out) >= en_cok:
                break
    return out


def iptal_etkisi(metin: str, s: MaddeAlintisi, iptaller: list[dict], gun: date) -> tuple[str, list[str]]:
    """(tam onayi engelleyen neden, kanitta gosterilecek dipnotlar). Metinden cikarilmis ibarenin kaydi gosterilmez.
    Engel yalniz iptal `gun` itibariyla yururlukteyse ve alintinin gectigi yere aitse vardir."""
    neden, goster = "", []
    if s.qr.offset is None or s.qr.durum not in ("birebir", "normalize"):
        return neden, goster
    alinti = s.metin[s.qr.offset:s.qr.offset + (s.qr.uzunluk or 0)]
    fikra = next((x for x in metin.split("\n") if _find(_DIPNOT_REF.sub("", x), alinti, "full")), "")
    for k in iptaller:
        duran = [x for x in k["ibareler"] if _find(s.metin, x, "full")]
        if not duran and k["ibareler"] and not k["yonunden"]:
            continue
        goster.append(k["metin"])
        yururlukte = k["yururluk"] is None or k["yururluk"] <= gun
        ayni_yer = not fikra or k["dipnot"] is None or f"[{k['dipnot']}]" in fikra
        if neden or not yururlukte or not ayni_yer:
            continue
        if k["yonunden"]:
            neden = "Alıntı resmi metinde var; ancak bu hüküm Anayasa Mahkemesince belli bir yönden iptal edildi. Olayın iptal kapsamına girip girmediğini dipnottan okuyun."
        elif any(_find(alinti, x, "full") or (len(alinti) >= 12 and _find(x, alinti, "full")) for x in duran):
            neden = "Alıntı resmi belgede yazılı duruyor; ancak içindeki ibare Anayasa Mahkemesince iptal edildi ve iptal yürürlükte."
    return neden, goster


def uygulama_kayitlari(dipnotlar: list[str]) -> list[str]:
    """Maddenin uygulanmasini sinirlayan dipnotlar ('... 8 yil sureyle uygulanmaz'); tirnak ici eski ibare sayilmaz."""
    return [d for d in dipnotlar if _UYGULAMA.search(_TIRNAK_ICI.sub(" ", d))]


def kirp(s: str, n: int) -> str:
    """En cok n karakter, sozcuk sinirinda; kirpildiysa sonuna '(...)' yazilir (yarim cumle tam sanilmaz)."""
    return s if len(s) <= n else s[:n + 1].rpartition(" ")[0].rstrip(" ,;:") + " (...)"


def gecis_hukumleri(maddeler: list[mm.Madde], no: str, dipnotlar: list[str]) -> list[str]:
    """Uygulama kaydi olan maddenin, ayni belgenin sonundaki islenemeyen hukumlerde duran asil metni. Dipnot cogu zaman kapsami
    yazmaz: TBK 344 dipnotu 'bu madde 8 yil uygulanmaz' der, asil hukum yalniz tacir ve tuzel kisi isyeri kiralarini kapsar."""
    if not uygulama_kayitlari(dipnotlar):
        return []
    anan = re.compile(rf"(?<![\d/]){re.escape(no)}(?:\s*(?:,|ve|ila)\s*\d+)*\s*(?:\w{{1,4}}\s+)?madde", re.I)
    return [t for m in maddeler if m.bolge == "islenemeyen" and _UYGULAMA.search(t := " ".join(m.metin.split())) and anan.search(t)]


def madde_sonucu(s: MaddeAlintisi, *, yururlukte: str, bugun: dict | None, tarihte: dict | None, iptal: str = "") -> tuple[str, str]:
    """(sonuc, neden). Alinti bugunku metinde bulunsa bile madde o tarihte ayni degilse tam teyit verilmez."""
    d = s.qr.durum
    if d == "cok_kisa":
        return "BELIRSIZ", "Alıntı ayırt edici olmayacak kadar kısa; en az 12 karakter verin."
    hal = tarihte["durum"] if tarihte else None
    if hal == "YURURLUKTE_DEGIL":
        return "HATALI", f"Madde {tarihte['tarih']} tarihinde yürürlükte değildi."
    if d in ("birebir", "normalize"):
        if hal == "DEGISMIS":
            q = s.metin[s.qr.offset:s.qr.offset + (s.qr.uzunluk or 0)]
            for x in tarihte["eski_ibareler"]:
                if x["yeni"] and (_find(q, x["yeni"], "full", sozcuk=False) or (len(q) >= 12 and _find(x["yeni"], q, "full"))):
                    return "HATALI", f"Bu ibare {tarihte['tarih']} tarihinde yoktu; o tarihte \"{x['eski']}\" yazıyordu."
            return "KISMI", f"Alıntı bugünkü metinde var; ancak madde {tarihte['tarih']} tarihinden sonra değişti, o tarihte de aynı olduğu gösterilemiyor."
        if iptal:
            return "KISMI", iptal
        if hal == "BELIRSIZ" and "yürürlükten kal" in tarihte["aciklama"]:
            return "KISMI", f"Alıntı kaldırılmış mevzuatın resmi metninde var. {tarihte['aciklama']}"
        if hal == "BELIRSIZ":
            return "KISMI", f"Alıntı bugünkü metinde var; maddenin {tarihte['tarih']} tarihinde de aynı olduğu resmi belgeden gösterilemiyor."
        if yururlukte != "evet":
            return "KISMI", ("Alıntı metinde var; ancak madde yürürlükte değil." if yururlukte == "hayir" else
                             "Alıntı metinde var; maddenin yürürlükte olup olmadığı metinden anlaşılamadı.")
        if bugun and bugun["durum"] in ("DEGISMIS", "YURURLUKTE_DEGIL"):
            return "KISMI", "Alıntı metinde var; ancak metin henüz yürürlüğe girmemiş bir değişikliği içeriyor."
        if bugun and bugun["durum"] == "BELIRSIZ":
            if "kademeli" in bugun["aciklama"]:
                return "KISMI", f"Alıntı metinde var; ancak metnin bugün yürürlükte olduğu belgeden gösterilemiyor: {bugun['aciklama']}"
            return "TEYIT_EDILDI", f"Alıntı resmi metinde var. Son değişikliğin yürürlük tarihi belgeden okunamadı: {bugun['aciklama']}"
        if hal == "AYNI" and "geçmişe etkili" in tarihte["aciklama"]:
            return "KISMI", "Alıntı resmi metinde var; ancak metin olay tarihinden sonra yayımlandı ve geçmişe etkili kılındı."
        return "TEYIT_EDILDI", (f"Alıntı resmi metinde var ve madde {tarihte['tarih']} tarihinde de aynıydı." if hal == "AYNI"
                                else "Alıntı resmi metinde var.")
    if s.onceki:
        return "KISMI", "Alıntı maddenin son metninde yok; resmi belgede yazılı eski metninde var. Olay tarihinde hangi metnin geçerli olduğunu denetleyin."
    if s.eski:
        if hal == "DEGISMIS" and any(s.eski["eski"] == x["eski"] for x in tarihte["eski_ibareler"]):
            return "KISMI", (f"Alıntı, maddenin {tarihte['tarih']} tarihindeki ibaresiyle uyumlu (dipnot {s.eski['dipnot']}); "
                             "o tarihteki maddenin tamamı bu belgede yok.")
        return "HATALI", "Alıntı maddenin eski metninden; bugünkü resmi metinde yok."
    if hal in ("DEGISMIS", "BELIRSIZ"):
        kesik = (f" Alıntı sözcüğün ya da sayının ortasından kesilmiş olabilir; bugünkü metinde \"{s.qr.kesik}\" yazıyor, sözcüğü tamamlayıp "
                 "yeniden sınayın." if s.qr.kesik else "")
        return "BELIRSIZ", f"Alıntı bugünkü resmi metinde yok; {tarihte['tarih']} tarihindeki metin elde olmadığı için hüküm verilemez." + kesik
    if s.qr.kesik:
        return "HATALI", f"Alıntı sözcüğün ya da sayının ortasından kesilmiş; resmi metinde \"{s.qr.kesik}\" yazıyor."
    return "HATALI", "Alıntı bu maddenin resmi metninde yok."


# ------------------------------------------------------------------ kanit metinleri

def _satirlar(*s: str) -> str:
    return "\n".join(x for x in s if x)


_MADDE_TURU = {"ana": "madde", "ek": "ek madde", "gecici": "geçici madde", "mukerrer": "mükerrer madde"}


def madde_adi(anahtar: str) -> str:
    """'ana:344' -> 'madde 344'; 'gecici:1' -> 'geçici madde 1'."""
    tur, _, no = anahtar.partition(":")
    return f"{_MADDE_TURU.get(tur, tur + ' madde')} {no}"


def madde_kaniti(out: dict, *, sonuc: str, neden: str, s: MaddeAlintisi | None, dipnotlar: list[str], url: str = "") -> str:
    mv, belge = out["mevzuat"], out.get("belge") or {}
    ad = f"{mv.get('ad') or 'Mevzuat'}" + (f" ({mv['mevzuat_no']})" if mv.get("mevzuat_no") else "")
    yer = ("belgenin sonundaki işlenemeyen hükümler bölümünden, başka bir kanunun " if out.get("bolge") == "islenemeyen" else "") + madde_adi(out["madde"])
    yer += (f" (belgede bu numarayla yazılı metinlerden {out['tekrar_sirasi']}. sıradaki)" if out.get("tekrar_sirasi", 1) > 1 else "") + (f", {out['fikra']}. fıkra" if out.get("fikra") else "") + (f", {out['bent']} bendi" if out.get("bent") else "")
    tr = out.get("tarihteki_hal")
    dikkat = [kirp(d, 600) for d in uygulama_kayitlari(dipnotlar)]
    eski = next((d for d in dipnotlar if s and s.eski and s.eski["dipnot"] and d.startswith(f"[{s.eski['dipnot']}]")), "")
    return _satirlar(
        kanit_basligi(sonuc, out.get("uyari_kodlari", ())),
        _engel_satiri(sonuc, out.get("uyari_kodlari", ())),
        f"Dayanak: {ad}, {yer}",
        f"Alıntı: {ALINTI_SOZU[s.qr.durum]}" if s else "",
        _yarim_satiri(out.get("cumlenin_devami", "")),
        f"Neden: {neden}",
        f"Resmi metinden: {p}" if s and (p := pasaj(s.metin, s.qr)) else "",
        f"Maddenin eski metninden: {s.onceki}" if s and s.onceki else "",
        f"Değişikliği gösteren dipnot: {kirp(eski, 600)}" if eski else "",
        f"Alıntının geçtiği başka madde: {', '.join(madde_adi(x) for x in s.baska_maddede)}" if s and s.baska_maddede else "",
        f"{tr['tarih']} tarihindeki hal: {tr['aciklama']}" if tr else "",
        f"Not: {out['numara_notu']}" if out.get("numara_notu") else "",
        KATALOGSUZ_NOT if out.get("katalogda_yok") else "",
        *(f"Dikkat, uygulama kaydı: {d}" for d in dikkat),
        *(f"Dikkat, iptal kaydı: {kirp(d, 600)}" for d in out.get("iptal_kayitlari", [])),
        *(f"İlgili geçiş hükmü (kapsamı buradan okuyun): {g}" for g in out.get("gecis_hukumleri", [])),
        f"Resmi kaynak: Adalet Bakanlığı mevzuat sistemi{', ' + url if url else ''}; belge {mv['id'].partition(':')[2]}" if mv.get("id") else "",
        f"Metnin alındığı zaman: {zaman(belge.get('son_gozlem'))}" if belge else "",
        f"Resmi belgenin parmak izi (SHA-256): {belge['raw_sha256']}" if belge else "",
        f"Teyit defteri kaydı: {out['defter_no']}" if out.get("defter_no") else "",
        "Sınır: Yalnız metin karşılaştırıldı; kuralın bu olaya uygulanıp uygulanmayacağını ve geçiş hükümlerini ayrıca değerlendirin.")


_ALAN_ADI = {"daire": "daire", "esas_no": "esas no", "karar_no": "karar no", "tarih": "karar tarihi"}
_KUNYE_SOZU = {"uyumlu": "resmi kayıt ve metinle uyumlu", "uyumsuz": "UYUŞMUYOR", "kismi": "kısmen uyumlu", "belirsiz": "doğrulanamadı",
               "bilinmiyor": "doğrulanamadı", "verilmedi": "sınanmadı (künye verilmedi)", "bulunamadi": "bu künyeyle karar bulunamadı",
               "birden_fazla_aday": "bu künyeye uyan birden çok karar var", "veriseti_adayi": "yalnız yerel arşivde aday var, resmi metinle doğrulanmadı"}


def karar_kaniti(out: dict, *, metin: str = "", qr: QuoteResult | None = None, belge_zamani: str | None = None,
                 sha256: str = "", aranan: str = "", bastaki: list[str] | None = None, alinti_verildi: bool = False) -> str:
    """ictihat_dogrula cevabindan kanit. Belge bulunamadiysa da ne arandigi ve neden kanitlanamadigi yazilir."""
    alanlar = out.get("alanlar") or {}
    uyan = [_ALAN_ADI.get(a, a) for a, f in alanlar.items() if f["uyumlu"] is True]
    uymayan = [f"{_ALAN_ADI.get(a, a)}: atıfta {f['beklenen']}, kayıtta {f['kayitli'] or 'yok'}" for a, f in alanlar.items() if f["uyumlu"] is False]
    acik = [_ALAN_ADI.get(a, a) for a, f in alanlar.items() if f["uyumlu"] is None]
    ayrinti = "; ".join(x for x in (f"uyan: {', '.join(uyan)}" if uyan else "", *uymayan,
                                    f"doğrulanamayan: {', '.join(acik)}" if acik else "") if x)
    kunye = _KUNYE_SOZU.get(out.get("kunye_durumu", ""), "")
    if out.get("kunye_durumu") == "uyumlu" and out.get("kimlik_capraz_kontrol") not in (None, "eslesti"):
        kunye = "yalnız resmi kayıtla uyumlu; kararın numaraları metninde okunamadı (silinmiş olabilir)"
    rol = out.get("alinti_parca_rolu")
    p = pasaj(metin, qr) if qr else ""
    celisti = out.get("kimlik_capraz_kontrol") == "celisti" or out.get("baslik_farkli")
    return _satirlar(
        kanit_basligi(out["sonuc"], out.get("uyari_kodlari", ())),
        _engel_satiri(out["sonuc"], out.get("uyari_kodlari", ())),
        f"Karar: {out['kunye']}" if out.get("kunye") else "",
        f"Aranan: {aranan}" if aranan else "",
        f"Künye: {kunye}" + (f" ({ayrinti})" if ayrinti else "") if kunye else "",
        (f"Dikkat: Resmi sayfadaki metnin başında başka numara yazıyor ({', '.join(bastaki or [])}); metin başka bir karara ait olabilir. "
         "Kararı mahkemesinden ya da UYAP'tan teyit edin.") if celisti else "",
        (f"Alıntı: {ALINTI_SOZU[qr.durum]}" + (f"; geçtiği bölüm: {ROL_ADI[rol]}" if rol in ROL_ADI and p else "")) if qr else ("Alıntı: sınanamadı (kararın metni elde edilemedi)" if alinti_verildi else "Alıntı: sınanmadı (alıntı verilmedi)"),
        f"Dikkat: Alıntı sözcüğün ya da sayının ortasından kesilmiş; resmi metinde \"{qr.kesik}\" yazıyor." if qr and qr.kesik else "",
        _yarim_satiri(out.get("cumlenin_devami", "")),
        "Dikkat: Bu bölüm kararı veren dairenin kendi görüşü değildir." if "alinti_gerekce_disinda" in out.get("uyari_kodlari", ()) else "",
        "Dikkat: Kararda bölüm başlığı yok; alıntının mahkemenin görüşü mü, taraf iddiası mı olduğu ayırt edilemedi. Pasajı okuyun."
        if p and rol in ("govde", "diger") else "",
        f"Resmi metinden: {p}" if p else "",
        f"Resmi sayfa: {out['kaynak_url']}" if out.get("kaynak_url") else "",
        f"Metnin alındığı zaman: {zaman(belge_zamani)}" if belge_zamani else ("Kararın resmi metni bu sınamada okunmadı." if out.get("belge_id") else ""),
        f"Resmi belgenin parmak izi (SHA-256): {sha256}" if sha256 else "",
        f"Teyit defteri kaydı: {out['defter_no']}" if out.get("defter_no") else "",
        "Bu atıf teyitsizdir; resmi metni görülmeden dilekçede kullanılmamalı. Bulunamaması kararın olmadığını kanıtlamaz." if aranan and out["sonuc"] == "BELIRSIZ" else
        "Sınır: Yalnız künye ve alıntı karşılaştırıldı; kararın iddiayı desteklediği sınanmadı, kararı okuyun.")
