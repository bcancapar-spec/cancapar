"""Yerel HF veri seti baglantisi (TASARIM 17 S10b ve 17.1). Salt-okunur; yalniz kunye dizini.

- Parquet klasorune yazilmaz. Kunye dizini (`veriseti.sqlite3`) ayri dosyadir ve tek seferlik kurulur
  (`tools/veriseti_indeksle.py`): once manifestteki tum dosyalar boyut + sha256 ile dogrulanir, tutmazsa dizin KURULMAZ.
  Metin sutunu okunmaz.
- Sunucu dizini salt-okunur acar. Her acilista dosyalarin boyut ve degisim zamani dizindeki kayitla karsilastirilir
  (ucuz denetim); farkliysa kaynak kapali kalir ve sebep yazilir.
- Veri seti sonucu hicbir zaman teyit degildir (`teyit: false`); metin islenmistir. Teyit yalniz Bedesten metniyle yapilir.
- Kopru (veri seti `document_id` = Bedesten `documentId`) iddiadir. 20 rastgele kararin Bedesten karsilastirmasi
  (`tools/veriseti_karsilastir.py`) gecmeden kopru kapalidir ve belge kimligi dondurulmez (17.1 kural 3).
- pyarrow dizin kurulurken ve dilim taramasinda gerekir (istege bagli bagimlilik); sunucu onsuz calisir.
- Dilim taramasi (17.1 kural 4): metin dizinlenmez. Kunye dizininden daire/yil dilimi secilir, yalniz o satir
  gruplarinin metni okunur ve kelimeler alt dize olarak aranir. Dilim DILIM_SATIR_TAVANI'ni asarsa tarama yapilmaz.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sqlite3
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from itertools import zip_longest
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional, Sequence

from . import madde_atif
from .normalize import canonical_birim, fmt_tr, parse_date, parse_no, tr_lower
from .kelime_dizini import KelimeDizini, daire_oyu, dizin_yolu, liste_birlestir
from .anlam_dizini import SON_ELEME, AnlamDizini
from .anlam_dizini import dizin_yolu as anlam_yolu
from .metin_deposu import DepoHatasi, MetinDeposu, depo_yolu
from .olay import ADAY, RRF_K, ModelYok, OlayArayici, ayir, gosterim, kok_listeleri, tekil

SABIT_COMMIT = "e9062174adcdee8386b94cebd01df7264268e86b"  # arsiv_dosyalari.json ile ayni olmali (test)
SEMA_SURUMU = 1
KUNYE_SUTUNLARI = ["document_id", "source", "court", "esas_no", "karar_no", "karar_tarihi"]
# Kimlik alani Bedesten documentId bicimindeki alt kumeler (kopru adayi). AYM alt kumeleri UUID kullanir.
BEDESTEN_ALT_KUMELERI = frozenset({"yargitay", "danistay", "emsal"})
KOPRU_ESIGI = 20
# Tek taramada okunacak en cok karar; asilirsa daire ve yil ile daraltilir. Olcum 2026-12-19 (yerel disk): en buyuk
# daire+yil dilimi C6/2011 49.796 karar 2,5 sn; H9/2023 20.631 karar 3,6 sn. Sure satir grubu sayisiyla artar.
DILIM_SATIR_TAVANI = 50000
PARCA_YARICAP = 90
# Arsivin son aylari toplama aninda henuz yayimlanmamisti. Ay, gecen yilin ayni ayinin bu oraninin altindaysa eksik sayilir.
# Olcum 2026-12-22: Yargitay Aralik 2025 1,02 / Ocak 2026 0,62; Danistay Subat 2025 0,74 / Mart 0,55; emsal Nisan 2026 0,96 / Mayis 0,29.
EKSIK_AY_ORANI, EKSIK_AY_TAVANI = 0.7, 24
# Dairesiz olay aramasi: oylama icin liste basina 300 karar; aday olarak genelden 20, bulunan 4 dairenin her birinden 15.
OY_ADAYI, OY_DAIRESI, GENEL_ADAY, DAIRE_ADAYI = 300, 4, 20, 15
# Kok listesi varken dairesiz olay aramasi: bulunan her dairede uc listenin (ilk 400) birlesiminden 30, genelden 20 aday; kok
# agirligi dairenin kendi kararlarindan. Olcum 2026-12-23 (docs/olay-secim-3.json): ayar 36 olayda ilk 10 9 -> 14; ayri 12 olayda 6 -> 6.
YEREL_DERINLIK, YEREL_RRF, DAIRE_YEREL_ADAY, GENEL_YEREL_ADAY, YEREL_SIRA_RRF = 400, 10, 30, 20, 20
# Anlam dizini aciksa: adaylar dairelerin kendi listeleri, genel liste ve anlam yakinliginin birlesik sirasindan secilir; daireleri
# kelimeler ile anlamca yakin kararlar birlikte belirler. Olcum 2026-12-26 (427 soru): aranan karar kelimelerle 86, anlamdan 60 karar
# eklenince 99, birlesik sirayla 134 kez aday; 260 adayla 146, ama ilk 10 artmiyor. Daire verilmisse 127, 152 ve 205.
HAVUZ_DAIRESI, HAVUZ_DERINLIGI, HAVUZ_RRF, HAVUZ_ADAYI = 5, 1000, 120, 190
_MAHKEME_ONEKI = {"yargitay": "Yargıtay", "danistay": "Danıştay"}


class DilimBuyuk(ValueError):
    def __init__(self, satir: int) -> None:
        super().__init__(f"Dilim {satir} karar; tavan {DILIM_SATIR_TAVANI}. daire ve yil ile daraltin.")
        self.satir = satir


def sorgu_terimleri(sorgu: str) -> list[str]:
    """'kelime "tirnakli ifade"' -> katlanmis terimler (AND). AND/OR/NOT ve sondaki * atilir; 2 harften kisa terim yok."""
    out = []
    for ifade, kelime in re.findall(r'"([^"]+)"|(\S+)', sorgu or ""):
        t = (ifade or kelime).strip().rstrip("*")
        if kelime and t.upper() in ("AND", "OR", "NOT"):
            continue
        t = " ".join(tr_lower(t).split())
        if len(t) >= 2 and t not in out:
            out.append(t)
    return out


AYM_ALT_KUMELERI = ("aym_bb", "aym_norm")
_AYM_ADLARI = {"aym": AYM_ALT_KUMELERI, "anayasa mahkemesi": AYM_ALT_KUMELERI,
               "aym bireysel": ("aym_bb",), "aym bireysel başvuru": ("aym_bb",), "bireysel başvuru": ("aym_bb",),
               "aym norm": ("aym_norm",), "aym norm denetimi": ("aym_norm",), "norm denetimi": ("aym_norm",)}


def daire_sec(kelimeden: Sequence[str], anlamdan: Sequence[str], n: int) -> list[str]:
    """Iki oylamanin daire siralarindan en cok n daire; ikisinde de ustte olan once."""
    oy: Counter = Counter()
    for sira_listesi in (kelimeden, anlamdan):
        for sira, b in enumerate(sira_listesi):
            oy[b] += 1.0 / (3 + sira)
    return [b for b, _ in oy.most_common(n)]


def aym_alt_kumeleri(daire: str) -> Optional[tuple[str, ...]]:
    """'AYM', 'Anayasa Mahkemesi', 'AYM bireysel', 'AYM norm' -> veri setindeki AYM alt kumeleri; degilse None."""
    return _AYM_ADLARI.get(" ".join(tr_lower(daire or "").split()))


def _yil_ifadesi(alt_kumeler: Optional[tuple[str, ...]]) -> str:
    """AYM bireysel basvuruda karar numarasi yok: yil karar tarihinden."""
    return "CAST(substr(karar_tarihi, 1, 4) AS INTEGER)" if alt_kumeler else "karar_yil"


def _terim_deseni(t: str) -> re.Pattern:
    return re.compile(r"\s+".join(re.escape(p) for p in t.split(" ")))


# Guncel karar tercihi (kullanici, 2026-12-26: "guncel kararlar pratikte daha cok isimize yariyor, tercih sebebi"). Yakinligi benzer
# Yargitay ve Danistay kararlarindan yenisi one alinir. Olcum (18 ayar denendi, secim ayni sorularla yapildi): dilekcelerdeki 51 atifta
# dogru karar ilk sirada 3'ten 5'e, ilk 10'da 25'ten 29'a; 133 olayin kurgu bolumunde ilk 10 53'ten 58'e, gercek dava bolumunde ilk 10
# 38'den 42'ye cikti ama ilk 5 34'ten 32'ye, ilk 25 57'den 52'ye indi. Ilk 10'da son alti yilin karari %19'dan %29'a cikti. 0,5'te
# gercek davalarda ilk sira 14'ten 10'a dusuyor. Anlam diziniyle yeniden olculdu (2026-12-26, 150 soru): ilk 1/5/10 8/42/62'den 11/45/66'ya.
GUNCEL_PAY, GUNCEL_YARI_YIL = 0.2, 5.0
ESKI_OLAY_YIL = 10  # bundan eski olayda donemin karari geri itilmez
# Dizilis (kullanici, 2026-12-26: guncellik siniri 8 yil, sira her zaman en yeniden eskiye): model ilgili kararlari secer, son 8 yildan
# olmayanlar arkaya alinir, secilenler onar onar en yeniden eskiye dizilir. Olcum (100 acik soru): ayni emsale dayanan guncel karar ilk
# 10'da 22 yerine 24 soruda; 10 yerine 20 karar birden tarihe dizilirse 19'a, 40'ta 9'a duser.
GUNCEL_YIL, DIZI = 8, 10


def guncellik(alt_kume: str, karar_tarihi: Optional[str], bugun: date) -> float:
    """Siralama puaninin carpani: bir yasina kadar 1 + GUNCEL_PAY, her GUNCEL_YARI_YIL yilda payin yarisi."""
    try:
        yas = (bugun - date.fromisoformat((karar_tarihi or "")[:10])).days / 365.25
    except ValueError:
        return 1.0
    return 1.0 + GUNCEL_PAY * 2 ** (-max(0.0, yas - 1) / GUNCEL_YARI_YIL) if alt_kume in ("yargitay", "danistay") else 1.0


def guncellik_siniri(bugun: date) -> str:
    """Bu gunden (ISO) once verilen karar guncel sayilmaz."""
    return (bugun - timedelta(days=1) if (bugun.month, bugun.day) == (2, 29) else bugun).replace(year=bugun.year - GUNCEL_YIL).isoformat()


def guncel_dizilis(kimlikler: Sequence[str], kunye: Mapping[str, Any], bugun: date, limit: int, *,
                   eskiyi_it: bool = True) -> tuple[list[str], list[str]]:
    """(ilgi sirasiyla secilenler, ayni kararlar gosterilecek sirayla). kimlikler yakinlik sirasindadir. Ictihadi birlestirme karari
    baglayici oldugu icin yasina bakilmadan guncel sayilir; tarihsiz karar guncel sayilmaz ve sona dizilir."""
    sinir = guncellik_siniri(bugun)

    def tarih(k: str) -> str:
        return (kunye[k]["karar_tarihi"] or "")[:10]

    def guncel(k: str) -> bool:
        ad = tr_lower(kunye[k]["mahkeme"] or "")
        return tarih(k) >= sinir or "birleştirme" in ad or "büyük genel kurul" in ad
    secilen = (sorted(kimlikler, key=lambda k: not guncel(k)) if eskiyi_it else list(kimlikler))[:max(0, limit)]
    return secilen, [k for i in range(0, len(secilen), DIZI) for k in sorted(secilen[i:i + DIZI], key=tarih, reverse=True)]


class VerisetiHatasi(RuntimeError):
    """Dizin kurulamadi (manifest tutmadi, dosya eksik, yol disari cikiyor). Mesaj kullanici girdisi tasimaz."""


class DosyaBozuk(VerisetiHatasi):
    """Veri seti dosyasi eksik ya da icerigi manifestle ayni degil; yeniden indirmekle duzelir."""


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while b := f.read(8 * 1024 * 1024):
            h.update(b)
    return h.hexdigest()


def birim_kodu_tahmini(alt_kume: str, mahkeme: Optional[str]) -> Optional[str]:
    """Yargitay/Danistay daire adindan kod; mahkeme oneki eklenir ki '8. Daire' Danistay D8 olsun, Yargitay degil.
    Yerel/istinaf ve AYM icin kod tahmini yapilmaz (None)."""
    onek = _MAHKEME_ONEKI.get(alt_kume)
    return canonical_birim(f"{onek} {mahkeme}") if onek and mahkeme else None


def _dosya_yolu(kok: Path, yol: str) -> Path:
    p = (kok / yol).resolve()
    if not p.is_relative_to(kok.resolve()):
        raise VerisetiHatasi("manifest yolu veri seti klasorunun disina cikiyor")
    return p


_SEMA = """
CREATE TABLE meta(anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL);
CREATE TABLE dosya(yol TEXT PRIMARY KEY, boyut INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, sha256 TEXT NOT NULL,
                   alt_kume TEXT, ilk_rowid INTEGER, son_rowid INTEGER);
CREATE TABLE kunye(
    document_id TEXT NOT NULL, alt_kume TEXT NOT NULL, mahkeme TEXT, birim_kodu TEXT,
    esas_no TEXT, esas_yil INTEGER, esas_sira TEXT, karar_no TEXT, karar_yil INTEGER, karar_sira TEXT,
    karar_tarihi TEXT, dosya TEXT NOT NULL, satir_grubu INTEGER NOT NULL, satir INTEGER NOT NULL);
"""
_DIZINLER = """
CREATE INDEX kunye_esas ON kunye(esas_yil, esas_sira);
CREATE INDEX kunye_karar ON kunye(karar_yil, karar_sira);
CREATE INDEX kunye_belge ON kunye(document_id);
"""
_BIRIM_INDEKSI = "CREATE INDEX kunye_birim ON kunye(birim_kodu, karar_yil)"
_OKUMA_ISCISI = 8  # olcum 2026-12-21: 62 satir grubu sirali 8,9 sn, paralel 3,0 sn


def birim_indeksi_ekle(db: Path) -> bool:
    """Eskiden kurulmus kunye dizinine daire indeksini yerinde ekler (yeniden kurmadan). Varsa False."""
    if not Path(db).is_file():
        raise VerisetiHatasi("kunye dizini yok")
    con = sqlite3.connect(Path(db), timeout=60)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='kunye_birim'").fetchone():
            return False
        con.execute(_BIRIM_INDEKSI)
        con.commit()
        return True
    except sqlite3.Error as e:
        raise VerisetiHatasi(f"indeks eklenemedi ({type(e).__name__})") from None
    finally:
        con.close()


def indeks_kur(kok: Path, db: Path, manifest: dict, *, hash_dogrula: bool = True, log=print) -> dict:
    """Manifesti dogrular, kunye dizinini gecici dosyada kurar ve atomik olarak yerine koyar."""
    t0 = time.monotonic()
    if manifest.get("commit") != SABIT_COMMIT:
        raise VerisetiHatasi("manifest commit'i sabitlenen surumle ayni degil")
    kok = Path(kok)
    dosyalar = []
    for f in sorted(manifest["dosyalar"], key=lambda x: x["path"]):
        p = _dosya_yolu(kok, f["path"])
        if not p.is_file():
            raise DosyaBozuk(f"dosya eksik: {f['path']}")
        if p.stat().st_size != f["size"]:
            raise DosyaBozuk(f"boyut farkli: {f['path']}")
        if hash_dogrula and _sha256(p) != f["sha256"]:
            raise DosyaBozuk(f"sha256 farkli: {f['path']}")
        dosyalar.append((f, p))
        log(f"dogrulandi   {f['path']}")
    import pyarrow.parquet as pq  # istege bagli bagimlilik: yalniz burada

    db.parent.mkdir(parents=True, exist_ok=True)
    gecici = db.with_name(db.name + ".tmp")
    gecici.unlink(missing_ok=True)
    con = sqlite3.connect(gecici)
    try:
        con.executescript(_SEMA)
        toplam = 0
        for f, p in dosyalar:
            pf = pq.ParquetFile(p)
            ilk = con.execute("SELECT COALESCE(MAX(rowid), 0) + 1 FROM kunye").fetchone()[0]
            alt_kumeler: set[str] = set()
            for rg in range(pf.metadata.num_row_groups):
                satirlar = pf.read_row_group(rg, columns=KUNYE_SUTUNLARI).to_pylist()
                kayitlar = []
                for i, s in enumerate(satirlar):
                    e, k = parse_no(s["esas_no"]), parse_no(s["karar_no"])
                    alt = s["source"] or ""
                    alt_kumeler.add(alt)
                    kayitlar.append((str(s["document_id"]), alt, s["court"], birim_kodu_tahmini(alt, s["court"]),
                                     s["esas_no"], e.year if e else None, e.seq if e else None,
                                     s["karar_no"], k.year if k else None, k.seq if k else None,
                                     s["karar_tarihi"], f["path"], rg, i))
                con.executemany("INSERT INTO kunye VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", kayitlar)
                toplam += len(kayitlar)
            st = p.stat()
            son = con.execute("SELECT COALESCE(MAX(rowid), 0) FROM kunye").fetchone()[0]
            alt_kume = next(iter(alt_kumeler)) if len(alt_kumeler) == 1 else "karisik"
            con.execute("INSERT INTO dosya VALUES (?,?,?,?,?,?,?)",
                        (f["path"], st.st_size, st.st_mtime_ns, f["sha256"], alt_kume, ilk, son))
            log(f"dizinlendi   {f['path']} (toplam {toplam} kunye)")
        con.executescript(_DIZINLER)
        con.execute(_BIRIM_INDEKSI)
        meta = {"sema_surumu": str(SEMA_SURUMU), "commit": SABIT_COMMIT, "kok": str(kok.resolve()),
                "hash_dogrulandi": "1" if hash_dogrula else "0", "satir_sayisi": str(toplam),
                "olusturma": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        con.executemany("INSERT INTO meta VALUES (?,?)", list(meta.items()))
        con.commit()
    except BaseException:
        con.close()
        gecici.unlink(missing_ok=True)
        raise
    con.close()
    os.replace(gecici, db)
    return {"satir": toplam, "dosya": len(dosyalar), "sure_sn": round(time.monotonic() - t0, 1)}


def eksik_baslangici(db: sqlite3.Connection) -> dict[str, str]:
    """{alt kume: ISO gun}: bu gunden sonrasi arsivde eksik ya da yok. Sondan geriye, ilk tam aya kadar gidilir."""
    yil = db.execute("SELECT MAX(karar_yil) FROM kunye WHERE karar_yil <= ?", (date.today().year,)).fetchone()[0] or 0  # bozuk yil var (9009)
    aylar: dict[str, Counter] = {}
    for alt, ay, n in db.execute(
            "SELECT alt_kume, substr(karar_tarihi, 1, 7), COUNT(*) FROM kunye WHERE karar_yil BETWEEN ? AND ? "
            "AND karar_tarihi <= ? GROUP BY 1, 2", (yil - 3, yil, date.today().isoformat())):
        if alt in BEDESTEN_ALT_KUMELERI:
            aylar.setdefault(alt, Counter())[ay] = n
    out = {}
    for alt, say in aylar.items():
        y, a = map(int, max(say).split("-"))
        for _ in range(EKSIK_AY_TAVANI):
            if say[f"{y}-{a:02}"] >= EKSIK_AY_ORANI * say[f"{y - 1}-{a:02}"]:
                break
            y, a = (y, a - 1) if a > 1 else (y - 1, 12)
        y, a = (y, a + 1) if a < 12 else (y + 1, 1)
        out[alt] = f"{y}-{a:02}-01"
    return out


class Veriseti:
    def __init__(self, con: sqlite3.Connection, meta: dict, kopru_yolu: Path):
        self._db, self.meta, self.kopru_yolu = con, meta, Path(kopru_yolu)
        self._kilit = threading.Lock()
        self.kelime: Optional[KelimeDizini] = None
        self.kelime_sebep = ""
        self.depo: Optional[MetinDeposu] = None
        self.depo_sebep = ""
        self.anlam: Optional[AnlamDizini] = None
        self.anlam_sebep = ""
        self._eksik: Optional[dict[str, str]] = None

    def _oku(self, sql: str, deger: Sequence[Any] = ()) -> list[sqlite3.Row]:
        """Baglantinin tek okuma yolu. Ayni anda iki is parcacigi okursa Python'un sqlite3'u satirlari karistirir; sorgu bitene dek tek is."""
        with self._kilit:
            return self._db.execute(sql, deger).fetchall()

    def eksik_baslangici(self) -> dict[str, str]:
        """Arsivin eksik basladigi gun, alt kume basina. Ilk hesap ~10 sn; sonuc veri seti surumuyle dosyada saklanir."""
        if self._eksik is None:
            yol = self.kopru_yolu.with_name("veriseti_eksik_ay.json")
            surum = [self.meta.get("commit"), self.meta.get("satir_sayisi"), EKSIK_AY_ORANI]
            try:
                j = json.loads(yol.read_text(encoding="utf-8"))
                if j["surum"] == surum:
                    self._eksik = dict(j["eksik"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if self._eksik is None:
            dosya = self._oku("PRAGMA database_list")[0]["file"]
            con = sqlite3.connect(f"{Path(dosya).as_uri()}?mode=ro", uri=True)  # ayri baglanti: aramayi bekletmez
            try:
                self._eksik = eksik_baslangici(con)
            finally:
                con.close()
            try:
                yol.write_text(json.dumps({"surum": surum, "eksik": self._eksik}), encoding="utf-8")
            except OSError:
                pass
        return self._eksik

    def arsivdekiler(self, kimlikler: list[str]) -> set[str]:
        """Verilen Bedesten belge numaralarindan arsivde olanlar."""
        if not kimlikler:
            return set()
        return {r["document_id"] for r in self._oku(
            f"SELECT document_id, alt_kume FROM kunye WHERE document_id IN ({','.join('?' * len(kimlikler))})", kimlikler)
            if r["alt_kume"] in BEDESTEN_ALT_KUMELERI}

    @classmethod
    def ac(cls, kok: Optional[Path], db: Path, kopru_yolu: Path) -> tuple[Optional["Veriseti"], str]:
        """(Veriseti, "") ya da (None, kisa sebep). Hicbir durumda istisna atmaz: kaynak yalniz kapali kalir."""
        if kok is None:
            return None, "HUKUK_VERISETI_DIR tanimli degil (S10b)."
        if not Path(db).is_file():
            return None, "Karar arsivi kurulu degil. Kurmak icin: kaynak_durumu(arsiv_kur=true)"
        try:
            con = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
            con.row_factory = sqlite3.Row
            meta = {r["anahtar"]: r["deger"] for r in con.execute("SELECT anahtar, deger FROM meta")}
            dosyalar = con.execute("SELECT yol, boyut, mtime_ns FROM dosya").fetchall()
        except sqlite3.Error:
            return None, "Kunye dizini okunamadi; yeniden kurun: kaynak_durumu(arsiv_kur=true)."
        sebep = ""
        if meta.get("sema_surumu") != str(SEMA_SURUMU):
            sebep = "Kunye dizini baska bir surumle kurulmus; yeniden kurun."
        elif meta.get("commit") != SABIT_COMMIT:
            sebep = "Kunye dizini sabitlenen veri seti surumuyle kurulmamis."
        elif meta.get("hash_dogrulandi") != "1":
            sebep = "Kunye dizini hash dogrulamasi olmadan kurulmus; dogrulamayla yeniden kurun."
        elif meta.get("kok") != str(Path(kok).resolve()):
            sebep = "HUKUK_VERISETI_DIR dizinin kuruldugu klasorle ayni degil."
        else:
            for d in dosyalar:
                p = Path(kok) / d["yol"]
                try:
                    st = p.stat()
                except OSError:
                    sebep = "Veri seti dosyasi eksik; yeniden indirip dizini kurun."
                    break
                if st.st_size != d["boyut"] or st.st_mtime_ns != d["mtime_ns"]:
                    sebep = "Veri seti dosyalari dizin kurulduktan sonra degismis; dogrulayip dizini yeniden kurun."
                    break
        if sebep:
            con.close()
            return None, sebep
        v = cls(con, meta, kopru_yolu)
        v.kelime, v.kelime_sebep = KelimeDizini.ac(dizin_yolu(Path(db)), str(meta.get("commit")), v.kunye_sayisi)
        v.depo, v.depo_sebep = MetinDeposu.ac(depo_yolu(Path(db)), str(meta.get("commit")), v.kunye_sayisi)
        v.anlam, v.anlam_sebep = AnlamDizini.ac(anlam_yolu(Path(db)), str(meta.get("commit")), v.kunye_sayisi)
        if v.anlam is not None and not v.anlam.satirlar_tutuyor(v._oku):
            v.anlam.close()
            v.anlam, v.anlam_sebep = None, "Anlam dizininin satir numaralari bu arsivi tutmuyor; kullanilmadi."
        return v, ""

    def close(self) -> None:
        with self._kilit:  # suren okuma bitsin
            self._db.close()
        if self.kelime is not None:
            self.kelime.close()
        if self.depo is not None:
            self.depo.close()
        if self.anlam is not None:
            self.anlam.close()

    @property
    def kunye_sayisi(self) -> int:
        return int(self.meta.get("satir_sayisi") or 0)

    def kopru_durumu(self) -> dict:
        """Kopru yalniz sabit commit icin, en az KOPRU_ESIGI kararlik, her satirin kimligi kanitli (kunye eslesmesi ya da
        ham bayt esitligi) ve celisen satiri olmayan karsilastirmayla acilir (olcut surumu 2)."""
        try:
            r = json.loads(self.kopru_yolu.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"acik": False, "sebep": "Resmi siteyle karsilastirma kaydi yok; uygulama yeniden acilinca programla gelen kayit yerine konur."}
        except (OSError, ValueError):
            return {"acik": False, "sebep": "Karsilastirma raporu okunamadi."}
        n = r.get("n") if isinstance(r, dict) else None
        if (not isinstance(r, dict) or r.get("commit") != SABIT_COMMIT or r.get("gecti") is not True
                or not isinstance(n, int) or n < KOPRU_ESIGI or r.get("olcut_surumu") != 2
                or r.get("kimlik_kanitli") != n or r.get("kimlik_celisen") != 0):
            return {"acik": False, "sebep": "Karsilastirma raporu kopruyu acmaya yetmiyor (gecmedi, eksik ya da baska surum)."}
        return {"acik": True, "sebep": ""}

    def kunye_bul(self, birim_kodu: Optional[str] = None, esas_no: Optional[str] = None,
                  karar_no: Optional[str] = None, limit: int = 20, uygun=None) -> list[dict]:
        """uygun: satir sozlugunu alip bool donen ek suzgec (orn. tam mahkeme adi); sinirdan once uygulanir."""
        e, k = parse_no(esas_no), parse_no(karar_no)
        if not (e or k):
            raise ValueError("esas_no ya da karar_no gerekli")
        kosul, deger = [], []
        if e and "-" in e.seq:  # Genel Kurul atfi 2011/1-43 diye yazilir, kayitta 2011/43 durur; daire numarasi metinden denetlenir
            kosul.append("esas_yil=? AND esas_sira IN (?,?) AND (esas_sira=? OR birim_kodu IN ('CGK','HGK'))")
            deger += [e.year, e.seq, e.seq.rpartition("-")[2], e.seq]
        elif e:
            kosul.append("esas_yil=? AND esas_sira=?")
            deger += [e.year, e.seq]
        if k:
            kosul.append("karar_yil=? AND karar_sira=?")
            deger += [k.year, k.seq]
        if birim_kodu:
            kosul.append("birim_kodu=?")
            deger.append(birim_kodu)
        satirlar = self._oku(
            f"SELECT * FROM kunye WHERE {' AND '.join(kosul)} ORDER BY karar_tarihi DESC, document_id LIMIT ?",
            (*deger, -1 if uygun else max(1, min(int(limit), 100))))
        sonuc = [self._sonuc(s) for s in satirlar]
        return [s for s in sonuc if uygun(s)][:limit] if uygun else sonuc

    def kimlikle_bul(self, document_id: str) -> Optional[dict]:
        """Bedesten belge numarasinin kunyesi; bu numarayi tasiyan tek satir yoksa None."""
        s = [r for r in self._oku("SELECT * FROM kunye WHERE document_id=? LIMIT 3", (document_id,))
             if r["alt_kume"] in BEDESTEN_ALT_KUMELERI]
        return self._sonuc(s[0]) if len(s) == 1 else None

    def dilim_tara(self, kok: Path, terimler: list[str], *, birim_kodu: Optional[str] = None,
                   yil: Optional[int] = None, limit: int = 10, alt_kumeler: Optional[tuple[str, ...]] = None) -> dict:
        """Dilimdeki (birim_kodu ve/veya karar yili) kararlarin metninde terimlerin hepsi gecenler, yeni tarih once.
        Yalniz dilimin satir gruplari okunur; sure olculur ve raporlanir. Metin ve sorgu loglanmaz."""
        if not (birim_kodu or yil or alt_kumeler):
            raise ValueError("dilim icin daire ya da yil gerekli")
        if not terimler:
            raise ValueError("aranacak terim yok")
        t0 = time.perf_counter()
        satirlar = self._dilim_satirlari(birim_kodu, alt_kumeler, yil)
        if len(satirlar) > DILIM_SATIR_TAVANI:
            raise DilimBuyuk(len(satirlar))
        desenler = [_terim_deseni(t) for t in terimler]
        bulunan = []
        grup_sayisi = len({(s["dosya"], s["satir_grubu"]) for s in satirlar})
        for s, metin in self._dilim_metinleri(kok, satirlar):
            kat = tr_lower(metin)
            ilk = None
            for d in desenler:
                m = d.search(kat)
                if not m:
                    break
                ilk = m.start() if ilk is None else ilk
            else:
                kaynak = metin if len(kat) == len(metin) else kat
                a, b = max(0, ilk - PARCA_YARICAP), ilk + PARCA_YARICAP
                parca = " ".join(kaynak[a:b].split())
                bulunan.append((s, ("..." if a else "") + parca + ("..." if b < len(kaynak) else "")))
        bulunan.sort(key=lambda x: (x[0]["karar_tarihi"] or "", x[0]["document_id"]), reverse=True)
        return {"birim_kodu": birim_kodu, "alt_kume": list(alt_kumeler) if alt_kumeler else None, "yil": yil,
                "satir": len(satirlar), "okunan_grup": grup_sayisi,
                "eslesen": len(bulunan), "sure_sn": round(time.perf_counter() - t0, 3),
                "sonuclar": [self._sonuc(s) | {"parca": p} for s, p in bulunan[:max(0, int(limit))]]}

    def _dilim_kosulu(self, birim_kodu: Optional[str], alt_kumeler: Optional[tuple[str, ...]]) -> tuple[list, list]:
        kosul, deger = [], []
        if birim_kodu:
            kosul.append("birim_kodu=?")
            deger.append(birim_kodu)
        if alt_kumeler:
            # Alt kumenin satirlari dosya basina ardisiktir: satir numarasi araligi, tabloyu bastan taramaz.
            araliklar = self._oku("SELECT ilk_rowid, son_rowid FROM dosya WHERE son_rowid >= ilk_rowid AND alt_kume IN "
                                  f"({','.join('?' * len(alt_kumeler))}) ORDER BY ilk_rowid", alt_kumeler)
            kosul.append("(" + (" OR ".join(["rowid BETWEEN ? AND ?"] * len(araliklar)) or "0") + ")")
            deger += [x for a in araliklar for x in (a["ilk_rowid"], a["son_rowid"])]
        return kosul, deger

    def _dilim_satirlari(self, birim_kodu: Optional[str], alt_kumeler: Optional[tuple[str, ...]], yil: Optional[int],
                         en_eski_yil: Optional[int] = None) -> list[sqlite3.Row]:
        kosul, deger = self._dilim_kosulu(birim_kodu, alt_kumeler)
        if en_eski_yil is not None:
            kosul.append(f"{_yil_ifadesi(alt_kumeler)}>=?")
            deger.append(int(en_eski_yil))
        if yil and alt_kumeler:  # AYM bireysel basvuruda karar numarasi yok: yil karar tarihinden
            kosul.append("substr(karar_tarihi, 1, 4)=?")
            deger.append(f"{int(yil):04d}")
        elif yil:
            kosul.append("karar_yil=?")
            deger.append(int(yil))
        return self._oku(f"SELECT rowid, * FROM kunye WHERE {' AND '.join(kosul)} ORDER BY rowid", deger)

    @staticmethod
    def _dilim_metinleri(kok: Path, satirlar: list[sqlite3.Row]) -> Iterator[tuple[sqlite3.Row, str]]:
        """Yalniz dilimin satir gruplari okunur (paralel); satirlar dosya ve grup sirasiyla doner."""
        import pyarrow.parquet as pq

        gruplar: dict[tuple[str, int], list] = {}
        for s in satirlar:
            gruplar.setdefault((s["dosya"], s["satir_grubu"]), []).append(s)

        def oku(anahtar: tuple[str, int]) -> list:
            with pq.ParquetFile(_dosya_yolu(Path(kok), anahtar[0])) as pf:
                tablo = pf.read_row_group(anahtar[1], columns=["text"], use_threads=False)
            return tablo.column("text").take([s["satir"] for s in gruplar[anahtar]]).to_pylist()

        sira = sorted(gruplar)
        with ThreadPoolExecutor(_OKUMA_ISCISI) as havuz:
            for anahtar, metinler in zip(sira, havuz.map(oku, sira)):
                for s, metin in zip(gruplar[anahtar], metinler):
                    yield s, metin or ""

    def _aday_metinleri(self, kok: Path, satirlar: list[sqlite3.Row]) -> dict[int, tuple[sqlite3.Row, str]]:
        """Daginik tek tek kararlarin metni: varsa metin deposundan, yoksa ya da bozuksa asil dosyalardan. Sonuc aynidir."""
        depo = self.depo
        if depo is not None:
            try:
                metin = depo.oku([s["rowid"] for s in satirlar])
                return {s["rowid"]: (s, metin[s["rowid"]]) for s in satirlar}
            except DepoHatasi as e:
                self.depo = None
                self.depo_sebep = (f"Metin deposu bozuk: {e}. Metinler asil dosyalardan okunuyor; yeniden kurun "
                                   "(kaynak_durumu(arsiv_kur=true)).")
                depo.close()
        return {s["rowid"]: (s, m) for s, m in self._dilim_metinleri(kok, satirlar)}

    def olay_tara(self, kok: Path, olay: str, terimler: str, arayici: OlayArayici, *, birim_kodu: Optional[str] = None,
                  yil: Optional[int] = None, limit: int = 10, alt_kumeler: Optional[tuple[str, ...]] = None,
                  en_eski_yil: Optional[int] = None, olay_gunu: Optional[date] = None) -> dict:
        """Anlatima en yakin kararlar (olay.py). Kelime dizini varsa adaylar butun veri setinden (daire ve yil istege bagli
        suzgec); yoksa daire diliminin metni taranarak bulunur. Model yoksa kelime sirasi doner."""
        t0 = time.perf_counter()
        arayici.isit()
        if self.kelime is not None:
            aday, kapsam = self._dizinden_aday(kok, olay, terimler, birim_kodu, yil, alt_kumeler, en_eski_yil, arayici)
        elif birim_kodu or alt_kumeler:
            aday, kapsam = self._dilimden_aday(kok, olay, terimler, arayici, birim_kodu, yil, alt_kumeler, en_eski_yil)
        else:
            raise ValueError("olay aramasi icin daire gerekli")
        kunye = {str(s["rowid"]): s for s, _ in aday}
        metinler = {str(s["rowid"]): m for s, m in aday}
        siralama, sebep = "anlam", None
        havuz = ThreadPoolExecutor(1)  # madde atiflari, model ayri surecte calisirken okunur
        oylar = havuz.submit(madde_atif.sirala, [(str(s["rowid"]), m) for s, m in aday], madde_atif.paketli_siklik(), 200)
        havuz.shutdown(wait=False)
        bugun = date.today()
        eski_olay = olay_gunu is not None and (bugun - olay_gunu).days > ESKI_OLAY_YIL * 365
        tercih = {} if eski_olay else {
            str(s["rowid"]): guncellik(s["alt_kume"], s["karar_tarihi"], bugun) for s, _ in aday}
        try:
            sirali = arayici.sirala(olay, [(str(s["rowid"]), m) for s, m in aday],
                                    YEREL_SIRA_RRF if kapsam.get("kelime_agirligi") in ("daire_ici", "birlesik") else RRF_K, tercih=tercih)
        except ModelYok as e:
            siralama, sebep = "kelime", str(e)
            sirali = [{"kimlik": str(s["rowid"]), "benzer": []} for s, _ in aday]
        ilgi, dizi = guncel_dizilis([x["kimlik"] for x in sirali], kunye, bugun, int(limit), eskiyi_it=not eski_olay)
        satir = {x["kimlik"]: x for x in sirali}
        sonuclar = []
        for kimlik in dizi:
            x = satir[kimlik] if siralama == "anlam" else ayir(metinler[kimlik]) | satir[kimlik]
            s = self._sonuc(kunye[kimlik]) | {"ilgi_sirasi": ilgi.index(kimlik) + 1} | gosterim(x)
            if x["benzer"]:
                s["benzer_karar_sayisi"] = len(x["benzer"])
                s["benzer_kararlar"] = [f"{b['esas_no']} E., {b['karar_no']} K."
                                        for b in (kunye[i] for i in x["benzer"][:5])]
            sonuclar.append(s)
        out = {"birim_kodu": birim_kodu, "alt_kume": list(alt_kumeler) if alt_kumeler else None, "yil": yil,
               "en_eski_yil": en_eski_yil} | kapsam | {
            "aday": len(aday), "siralama": siralama, "guncel_tercihi": "eski_olay" if eski_olay else "uygulandi",
            "sonuclar": sonuclar, "madde_oylari": oylar.result(),
            "gosterilen": dizi,
            "madde_kararlari": lambda kimlik: (self._sonuc(kunye[kimlik]), metinler[kimlik])}
        out["sure_sn"] = round(time.perf_counter() - t0, 3)
        if sebep:
            out["siralama_sebebi"] = sebep
        else:
            out["yakinlik"] = [satir[k]["puan"] for k in ilgi]  # canli kolun kararlari bu listeye gore yerlestirilir
            out["yeniden_siralama"] = arayici.yeniden_durumu()
        return out

    def _anlam_sorgusu(self, arayici: Optional[OlayArayici], olay: str) -> tuple[Any, dict]:
        """(anlatimin vektoru, dizinin durumu). Dizin ya da model yoksa vektor None: arama kelime adaylariyla surer."""
        if arayici is None:
            return None, {}
        if self.anlam is None:
            return None, {"durum": "kapali", "sebep": self.anlam_sebep}
        try:
            model, q = arayici.sorgu_vektoru(olay)
        except ModelYok as e:
            return None, {"durum": "kapali", "sebep": str(e)}
        if model != self.anlam.model:
            return None, {"durum": "kapali", "sebep": "Anlam dizini baska bir modelle kurulmus; yeniden kurun."}
        return q, {"durum": "acik", "kapsam": self.anlam.kapsam}

    def _anlamdan(self, q: Any, birim_kodu: Optional[str], alt_kumeler: Optional[tuple[str, ...]], kosul: list, deger: list,
                  yil_suzgeci: bool) -> list[int]:
        """Suzgece uyan kararlardan anlatima en yakinlari, yakindan uzaga."""
        if birim_kodu:
            satir = [r[0] for r in self._oku(f"SELECT rowid FROM kunye WHERE {' AND '.join(kosul)}", deger)]
            return self.anlam.ara(q, HAVUZ_DERINLIGI, satirlar=satir)
        aralik = None if not alt_kumeler else [(r[0], r[1]) for r in self._oku(
            f"SELECT ilk_rowid, son_rowid FROM dosya WHERE son_rowid >= ilk_rowid AND alt_kume IN ({','.join('?' * len(alt_kumeler))})",
            alt_kumeler)]
        ids = [] if aralik == [] else self.anlam.ara(q, SON_ELEME if yil_suzgeci else HAVUZ_DERINLIGI, aralik)
        if yil_suzgeci and ids:
            uyan = {r[0] for r in self._oku(f"SELECT rowid FROM kunye WHERE rowid IN ({','.join('?' * len(ids))}) AND "
                                            f"{' AND '.join(kosul)}", [*ids, *deger])}
            ids = [i for i in ids if i in uyan][:HAVUZ_DERINLIGI]
        return ids

    def _birlesik_aday(self, q: Any, kokler: list, birim_kodu: Optional[str], alt_kumeler: Optional[tuple[str, ...]], donem: dict,
                       kosul: list, deger: list) -> tuple[list[int], list[str], int]:
        """(adaylar en iyiden baslayarak, aranan daireler, yalniz anlamdan gelen aday sayisi)."""
        genel = self.kelime.ara(kokler, HAVUZ_DERINLIGI, birim_kodu=birim_kodu, alt_kumeler=alt_kumeler, **donem)
        anlamdan = self._anlamdan(q, birim_kodu, alt_kumeler, kosul, deger, any(donem.values()))
        daireler: list[str] = []
        if not birim_kodu and not alt_kumeler:
            oylar = [*(l[:OY_ADAYI] for l in genel), anlamdan[:OY_ADAYI]]
            hepsi = tekil(oylar)
            birim = dict(self._oku(f"SELECT rowid, birim_kodu FROM kunye WHERE rowid IN ({','.join('?' * len(hepsi))})", hepsi))
            daireler = daire_sec(daire_oyu(oylar[:-1], birim, 10), daire_oyu(oylar[-1:], birim, 10), HAVUZ_DAIRESI)
        aranan = [birim_kodu] if birim_kodu else daireler
        yerel = self.kelime.dairelerde_ara_yerel(kokler, YEREL_DERINLIK, aranan, **donem) if aranan else []
        if yerel is None:
            yerel = self.kelime.dairelerde_ara(kokler, YEREL_DERINLIK, aranan, **donem)
        listeler = [liste_birlestir(l, YEREL_RRF) for l in yerel] + [liste_birlestir(genel, RRF_K)]
        ids = self.anlam.birlesik_sira(q, listeler, anlamdan, HAVUZ_RRF, HAVUZ_ADAYI)
        return ids, daireler, len(set(ids) - set(tekil(listeler)))

    def _dizinden_aday(self, kok: Path, olay: str, terimler: str, birim_kodu: Optional[str], yil: Optional[int],
                       alt_kumeler: Optional[tuple[str, ...]], en_eski_yil: Optional[int],
                       arayici: Optional[OlayArayici] = None) -> tuple[list, dict]:
        """Adaylar kelime dizininden; yalniz adaylarin metni okunur. Daire verilmezse once butun veri setinde aranir, olayin
        yogunlastigi daireler bulunur ve o dairelerde ayrica aranir (olcum: dogru daire ilk 3'te 33/36)."""
        kokler = kok_listeleri(olay, terimler)
        donem = {"yil": yil, "en_eski_yil": en_eski_yil}
        kosul, deger = self._dilim_kosulu(birim_kodu, alt_kumeler)
        if yil or en_eski_yil:
            kosul.append(f"{_yil_ifadesi(alt_kumeler)}{'=' if yil else '>='}?")
            deger.append(int(yil or en_eski_yil))
        daireler: list[str] = []
        yerel = None
        q, anlam_durumu = self._anlam_sorgusu(arayici, olay)
        if q is not None:
            ids, daireler, anlam_durumu["aday"] = self._birlesik_aday(q, kokler, birim_kodu, alt_kumeler, donem, kosul, deger)
        elif birim_kodu or alt_kumeler:
            ids = tekil(self.kelime.ara(kokler, ADAY // 2, birim_kodu=birim_kodu, alt_kumeler=alt_kumeler, **donem))
        else:
            genel = self.kelime.ara(kokler, OY_ADAYI, **donem)
            hepsi = tekil(genel)
            birim = dict(self._oku(f"SELECT rowid, birim_kodu FROM kunye WHERE rowid IN ({','.join('?' * len(hepsi))})", hepsi))
            daireler = daire_oyu(genel, birim, OY_DAIRESI)
            yerel = self.kelime.dairelerde_ara_yerel(kokler, YEREL_DERINLIK, daireler, **donem) if daireler else None
            if yerel is not None:
                secim = [liste_birlestir(l, YEREL_RRF)[:DAIRE_YEREL_ADAY] for l in yerel]
                ids = [i for dilim in zip_longest(*secim) for i in dilim if i is not None] + liste_birlestir(genel, RRF_K)[:GENEL_YEREL_ADAY]
            else:
                gruplar = [[l[:GENEL_ADAY] for l in genel]] + self.kelime.dairelerde_ara(kokler, DAIRE_ADAYI, daireler, **donem)
                # Kelime sirasi: birlesik listelerin ilkleri, sonra ikincileri...; ardindan yalniz anlatim ve yalniz terim listeleri.
                ids = [i for j in range(len(kokler)) for dilim in zip_longest(*(g[j] for g in gruplar)) for i in dilim if i is not None]
            ids = list(dict.fromkeys(ids))
        satirlar = self._oku(f"SELECT rowid, * FROM kunye WHERE rowid IN ({','.join('?' * len(ids))})", ids)
        metin = self._aday_metinleri(kok, satirlar)
        kapsam = (self._oku(f"SELECT COUNT(*) FROM kunye WHERE {' AND '.join(kosul)}", deger)[0][0]
                  if kosul else self.kunye_sayisi)
        dagilim = Counter(s["mahkeme"] or s["alt_kume"] for s in satirlar)
        return [metin[i] for i in ids if i in metin], {
            "kaynak": "kelime_dizini", "satir": kapsam, "kapsam_disi_yil": 0, "aranan_daireler": daireler,
            "kelime_agirligi": "birlesik" if q is not None else "genel" if yerel is None else "daire_ici",
            "anlam_dizini": anlam_durumu,
            "daireler": [{"daire": d, "karar": n} for d, n in dagilim.most_common(6)]}

    def _dilimden_aday(self, kok: Path, olay: str, terimler: str, arayici: OlayArayici, birim_kodu: Optional[str],
                       yil: Optional[int], alt_kumeler: Optional[tuple[str, ...]],
                       en_eski_yil: Optional[int]) -> tuple[list, dict]:
        """Dizin yokken: dilimin butun metni okunur. Yil verilmezse dairenin butun yillari; tavan asilirsa en yeni yillardan
        sigdigi kadari taranir ve kapsam cevapta soylenir."""
        en_eski, disarida = None, 0
        if not yil:
            ifade = _yil_ifadesi(alt_kumeler)
            kosul, deger = self._dilim_kosulu(birim_kodu, alt_kumeler)
            toplam = 0
            for y, n in self._oku(f"SELECT {ifade} y, COUNT(*) FROM kunye WHERE {' AND '.join(kosul)} AND {ifade} >= ? "
                                      "GROUP BY y ORDER BY y DESC", [*deger, int(en_eski_yil or 1)]):
                toplam += n
                if disarida or (toplam > DILIM_SATIR_TAVANI and en_eski is not None):
                    disarida += 1
                else:
                    en_eski = y
        satirlar = self._dilim_satirlari(birim_kodu, alt_kumeler, yil, en_eski)
        if len(satirlar) > DILIM_SATIR_TAVANI:
            raise DilimBuyuk(len(satirlar))
        okunan = list(self._dilim_metinleri(kok, satirlar))
        # Kimlik = kunye satir numarasi: vektor bellegi dilimler arasinda karismaz.
        aday = [okunan[i] for i in arayici.adaylar([m for _, m in okunan], olay, terimler)]
        yillar = [int(y) for y in ((s["karar_tarihi"] or "")[:4] if alt_kumeler else s["karar_yil"] for s in satirlar) if y]
        return aday, {"kaynak": "dilim_taramasi", "yillar": [min(yillar), max(yillar)] if yillar else None,
                      "kapsam_disi_yil": disarida, "satir": len(satirlar)}

    def ornekle(self, dagilim: dict[str, int], tohum: int) -> list[dict]:
        """Alt kume basina tekrarsiz rastgele ornek (tohumla tekrarlanabilir). Yalniz Bedesten kimligi tasiyan alt kumeler.
        Her satir kunye alanlarina ek olarak parquet konumunu (dosya, satir_grubu, satir) tasir."""
        rng = random.Random(tohum)
        out = []
        for alt, n in dagilim.items():
            if alt not in BEDESTEN_ALT_KUMELERI:
                raise ValueError("bu alt kume Bedesten kimligi tasimiyor; orneklenmez")
            araliklar = [(d["ilk_rowid"], d["son_rowid"]) for d in self._oku(
                "SELECT ilk_rowid, son_rowid FROM dosya WHERE alt_kume=? AND son_rowid >= ilk_rowid ORDER BY yol", (alt,))]
            toplam = sum(b - a + 1 for a, b in araliklar)
            for sira in rng.sample(range(toplam), min(max(0, int(n)), toplam)):
                for a, b in araliklar:
                    if sira <= b - a:
                        s = self._oku("SELECT * FROM kunye WHERE rowid=?", (a + sira,))[0]
                        break
                    sira -= b - a + 1
                out.append(self._sonuc(s) | {"dosya": s["dosya"], "satir_grubu": s["satir_grubu"], "satir": s["satir"]})
        return out

    @staticmethod
    def _sonuc(s: sqlite3.Row) -> dict[str, Any]:
        dt = parse_date(s["karar_tarihi"]) if s["karar_tarihi"] else None
        return {"document_id": s["document_id"], "kaynak": "veriseti", "teyit": False, "alt_kume": s["alt_kume"],
                "mahkeme_birim": s["mahkeme"], "birim_kodu": s["birim_kodu"], "esas_no": s["esas_no"],
                "karar_no": s["karar_no"], "karar_tarihi": fmt_tr(dt) if dt else s["karar_tarihi"],
                "bedesten_kimligi_olabilir": s["alt_kume"] in BEDESTEN_ALT_KUMELERI}

    def durum(self) -> dict:
        k = self.kopru_durumu()
        out = {"durum": "acik", "kunye_sayisi": self.kunye_sayisi, "commit": self.meta.get("commit"),
               "dizin_tarihi": self.meta.get("olusturma"), "kopru": "acik" if k["acik"] else "kapali",
               "kelime_dizini": "acik" if self.kelime is not None else "kapali",
               "metin_deposu": "acik" if self.depo is not None else "kapali"}
        if self.kelime is None:
            out["kelime_dizini_sebep"] = self.kelime_sebep
        else:
            out["kok_listesi"] = "acik" if self.kelime.hizli is not None else "kapali"
            if self.kelime.hizli is None:
                out["kok_listesi_sebep"] = self.kelime.hizli_sebep
        if self.depo is None:
            out["metin_deposu_sebep"] = self.depo_sebep
        out["anlam_dizini"] = {"durum": "kapali", "sebep": self.anlam_sebep} if self.anlam is None else {
            "durum": "acik", "kapsam": self.anlam.kapsam, "vektor": self.anlam.bilgi.get("vektor")}
        if not k["acik"]:
            out["kopru_sebep"] = k["sebep"]
        return out
