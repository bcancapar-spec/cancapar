"""Karar arsivini tek islemle kurar: indirme, kunye ve kelime dizinleri, metin deposu, kok listesi, kucuk model, temel kanunlar,
buyuk siralama modeli.

Iki yoldan baslar: sohbette kullanici isteyince `kaynak_durumu(arsiv_kur=true)` ya da `python -m hukuk_mcp.arsiv_kur`. Is
sunucudan ayri bir surecte, dusuk oncelikle yurur; Claude kapatilsa da surer. Durum tek dosyada tutulur (arsiv_kurulum.json),
sunucu oradan okur. Biten adim yeniden yapilmaz; bilgisayar kapanip acilirsa is sunucunun acilisinda kaldigi yerden surer.
Kaynak site durdurursa (401/403/429) durulur ve kendiliginden yeniden denenmez (CLAUDE.md kural 1); internet kesilirse ya da
kaynak ariza verirse is yarim sayilir, sonraki acilista surer.
"""
from __future__ import annotations

import argparse
import dataclasses
import errno
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import BrokenExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import httpx

from .config import Settings
from .indir import indir

MANIFEST = Path(__file__).with_name("arsiv_dosyalari.json")
EN_AZ_BELLEK_GB = 12.0  # 16 GB'lik bilgisayar 15,x gorunur
# Arsiv 24,5 GB, anlam dizini 2,7 GB, modeller 1,8 GB; kok listesi kurulurken gecici 4 GB daha ister. Pay birakildi.
TOPLAM_DISK_GB = 33.0
AZAMI_SURDURME = 5  # ayni adimda ust uste bu kadar kesilen kurulum kendiliginden yeniden baslatilmaz
TAZE_SN = 45.0  # yeni acilan surec kilidi alana kadar "suruyor" sayilir
AG_BEKLEME_SN, AZAMI_BOS_DENEME = 30.0, 20  # baglanti kopunca; ilerleme oldukca sayac sifirlanir
ARAMA_ADIMLARI = 6  # olay aramasi bu adimlar bitince acilir; sonrasi (temel kanunlar, BILGE) aramayi bekletmez
EKSIK_KANUN = 10  # kaynagin o an veremedigi birkac kanun kurulumu durdurmaz; gerekince mevzuat_getir alir

TANITIM = ("Karar arşivi bu bilgisayarda kurulu değil; karar ve mevzuat araması şimdi yalnız resmi siteden yapılır. Arşiv kurulunca olay "
           "anlatımına yakın kararlar yaklaşık 11 milyon karar içinde aranır. Yaklaşık 10 GB indirilir, 33 GB boş disk ve en az 16 GB bellek "
           "ister, arka planda yürür. Intel grafik birimi varsa TÜBİTAK BİLGE modelinin çevrilmiş hali de iner (Bilge ile geliştirilmiştir; "
           "kuran, lisansını kabul eder: https://bilge.gov.tr/license). Kullanıcı isterse: kaynak_durumu(arsiv_kur=true).")


class ArsivHatasi(RuntimeError):
    """Kurulum durdu; mesaj kullaniciya gosterilir."""


class GeciciHata(ArsivHatasi):
    """Kendiliginden duzelebilecek kesinti (internet, kaynak arizasi): is yarim sayilir, Claude'un sonraki acilisinda surer."""


@dataclass(frozen=True)
class Adim:
    ad: str
    baslik: str
    hazir: Callable[[], bool]
    yap: Callable[[Callable[[str], None]], Any]
    olc: Optional[Callable[[], int]] = None  # indirmelerde diskteki bayttan yuzde


# ------------------------------------------------------------------ bilgisayar
def toplam_bellek_gb() -> Optional[float]:
    import ctypes

    try:
        if os.name != "nt":
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9
        kb = ctypes.c_ulonglong()
        return kb.value * 1024 / 1e9 if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb)) else None
    except (AttributeError, OSError, ValueError):
        return None


def bos_disk_gb(yol: Path) -> float:
    return shutil.disk_usage(yol).free / 1e9


def isci_sayisi(azami: int, cekirdek: Optional[int] = None, bellek_gb: Optional[float] = None) -> int:
    """Cekirdeklerin yarisini asmaz, isci basina 3 GB bellek arar: kurulum surerken bilgisayar kullanilabilir kalir."""
    cekirdek = cekirdek or os.cpu_count() or 1
    return max(1, min(azami, cekirdek // 2, int(bellek_gb // 3) if bellek_gb else azami))


def _dizin_dosyalari(ayar: Settings) -> list[Path]:
    from . import anlam_dizini
    from .kelime_dizini import dizin_yolu
    from .kok_listesi import liste_yolu
    from .metin_deposu import depo_yolu

    db = ayar.veriseti_db
    return [db, dizin_yolu(db), depo_yolu(db), liste_yolu(dizin_yolu(db)), anlam_dizini.dizin_yolu(db),
            anlam_dizini.ince_yolu(db)]


def _toplam_gb(dosyalar: Iterable[Path]) -> float:
    return sum(p.stat().st_size for p in dosyalar if p.is_file()) / 1e9


def gereken_disk_gb(ayar: Settings) -> float:
    return max(5.0, TOPLAM_DISK_GB - _toplam_gb([*_dizin_dosyalari(ayar), *ayar.veriseti_dir.rglob("*")]))


def engel(ayar: Settings) -> str:
    """Kurulumun baslamamasi icin sebep; yoksa bos."""
    en_az = float(os.environ.get("HUKUK_ARSIV_EN_AZ_BELLEK_GB") or EN_AZ_BELLEK_GB)
    b = toplam_bellek_gb()
    if b is not None and b < en_az:
        return f"Arşiv için bellek yetersiz: bilgisayarda {b:.0f} GB var, en az 16 GB gerekir. Resmi siteden arama ve teyit bu bilgisayarda da çalışır."
    ayar.home.mkdir(parents=True, exist_ok=True)
    # Kesilen adimin gecici dosyasi, o adim yeniden baslarken silinir: yeri bos sayilir.
    bos = bos_disk_gb(ayar.home) + _toplam_gb(p.with_name(p.name + ".tmp") for p in _dizin_dosyalari(ayar))
    gerek = gereken_disk_gb(ayar)
    if bos < gerek:
        return f"Arşiv için disk alanı yetersiz: {bos:.0f} GB boş, {gerek:.0f} GB gerekli."
    return ""


# ------------------------------------------------------------------ durum
BAGLI_KODU, BAGLI_DEGISKENI = 3, "HUKUK_ARSIV_BAGLI"  # kurulum Claude ile birlikte kapanabilir


def durum_yolu(ayar: Settings) -> Path:
    return ayar.home / "arsiv_kurulum.json"


def oku(ayar: Settings) -> Optional[dict]:
    try:
        d = json.loads(durum_yolu(ayar).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and "durum" in d else None
    except (OSError, ValueError):
        return None


def durum_yaz(ayar: Settings, **alanlar: Any) -> None:
    onceki = oku(ayar) or {}
    ayni = onceki.get("adim") == alanlar.get("adim")
    # surdurme_yuzde: bu adimda kesilen kosularin vardigi en ileri yer. Onun otesine gecen kurulum ilerliyordur, sayac sifirlanir.
    n, ileri = (onceki.get("surdurme", 0), onceki.get("surdurme_yuzde", 0)) if ayni else (0, 0)
    d = {"surdurme": 0 if alanlar.get("yuzde", 0) > ileri else n, "surdurme_yuzde": ileri, **alanlar,
         **({"bagli": True} if os.environ.get(BAGLI_DEGISKENI) else {}), "epoch": time.time(),
         "zaman": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
    ayar.home.mkdir(parents=True, exist_ok=True)
    yol = durum_yolu(ayar)
    gecici = yol.with_name(f"{yol.name}.{os.getpid()}.tmp")
    gecici.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    for _ in range(20):  # Windows: dosya o an okunuyorsa degistirme reddedilir
        try:
            return os.replace(gecici, yol)
        except PermissionError:
            time.sleep(0.05)
    gecici.unlink(missing_ok=True)


class Kilit:
    """Ayni anda tek kurulum. Isletim sistemi kilidi: surec cokerse kendiliginden birakilir."""

    def __init__(self, ayar: Settings) -> None:
        self._yol, self.alindi = ayar.home / "arsiv_kurulum.kilit", False

    def __enter__(self) -> "Kilit":
        self._yol.parent.mkdir(parents=True, exist_ok=True)
        self._f = self._yol.open("a+b")
        try:
            self._f.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self._f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.alindi = True
        except OSError:
            self._f.close()
        return self

    def __exit__(self, *_: Any) -> None:
        if self.alindi:
            self._f.close()  # kilit dosya kapaninca birakilir
            self.alindi = False


def _calisiyor(ayar: Settings) -> bool:
    with Kilit(ayar) as k:
        return not k.alindi


def durum(ayar: Settings, bagli: bool = False) -> Optional[dict]:
    """Kullaniciya gosterilen durum; kurulum hic istenmediyse None."""
    d = oku(ayar)
    if d is None:
        return None
    ad, yuzde = d["durum"], d.get("yuzde", 0)
    if ad == "suruyor" and time.time() - d.get("epoch", 0) > TAZE_SN and not _calisiyor(ayar):
        ad = "yarim"
    acik_kalsin = ("Uygulama açık kaldıkça sürer; kapanırsa" if bagli or d.get("bagli") else
                   "Uygulama kapatılabilir; bilgisayar açık kaldıkça sürer, kapanırsa")
    aciklama = {
        "suruyor": f"Karar arşivi kuruluyor, adım {d.get('adim', '')}: {d.get('yapilan', '')} (yüzde {yuzde}). {acik_kalsin} "
                   "sonraki açılışta kaldığı yerden devam eder. Bu sırada resmi siteden arama çalışır.",
        "yarim": f"Karar arşivi kurulumu yarıda kaldı, adım {d.get('adim', '')}: {d.get('yapilan', '')}. "
                 f"{'Sebep: ' + d['sebep'] + ' ' if d.get('sebep') else ''}Uygulamanın sonraki açılışında kendiliğinden sürer; hemen sürdürmek için: "
                 "kaynak_durumu(arsiv_kur=true).",
        "durdu": f"Karar arşivi kurulumu durdu, adım {d.get('adim', '')}: {d.get('yapilan', '')}. Sebep: {d.get('sebep', '')} "
                 "Kullanıcı isterse kaldığı yerden sürer: kaynak_durumu(arsiv_kur=true).",
        "bitti": "Karar arşivi hazır. Olay anlatımıyla arama açık.",
    }.get(ad, "")
    if ad != "bitti" and _sira(d) > ARAMA_ADIMLARI:
        aciklama = "Olay anlatımıyla arama açık. " + aciklama
    return {"durum": ad, "adim": d.get("adim", ""), "yapilan": d.get("yapilan", ""), "yuzde": yuzde, "aciklama": aciklama,
            "zaman": d.get("zaman", ""), **({"bitis": d["bitis"]} if d.get("bitis") else {})}


def _sira(d: dict) -> int:
    return int(str(d.get("adim") or "0").partition("/")[0])


def arama_bekler(d: Optional[dict]) -> bool:
    """Kurulum surerken yari kurulu arsivde olay aranmaz: sonuc eksik ve yavas olur."""
    return bool(d) and d["durum"] == "suruyor" and _sira(d) <= ARAMA_ADIMLARI


# ------------------------------------------------------------------ baslatma
def _komut(*ek: str) -> list[str]:
    return [sys.executable, "-P", "-m", "hukuk_mcp.arsiv_kur", *ek]


def surec_ac(ayar: Settings) -> bool:
    """Kurulumu ayri surecte, pencere acmadan baslatir. True: sunucu ya da Claude kapaninca da surer.

    Claude sunucuyu alt surecleriyle birlikte kapatabilir (taskkill /T, is nesnesi). Bu yuzden asil surec, hemen kapanan bir ara
    surecten acilir: ust sureci kalmadigi icin agacta gorunmez. Is nesnesi ayrilmaya izin vermiyorsa bagli acilir ve bu bildirilir."""
    env = {**os.environ, "HUKUK_MCP_HOME": str(ayar.home), "HUKUK_VERISETI_DIR": str(ayar.veriseti_dir)}
    ortak: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": env,
                             "cwd": str(ayar.home)}
    if os.name != "nt":
        subprocess.Popen(_komut(), start_new_session=True, **ortak)
        return True
    ara = subprocess.run(_komut("--ayril"), creationflags=subprocess.CREATE_NO_WINDOW, timeout=60, **ortak)
    if ara.returncode not in (0, BAGLI_KODU):
        raise ArsivHatasi("Kurulum süreci açılamadı; uygulama yeniden açılınca sürer.")
    return ara.returncode == 0


def _kapaninca_biter() -> bool:
    """Bu surec, sahibi kapaninca Windows'un kapatacagi bir is nesnesinde mi (KILL_ON_JOB_CLOSE)?"""
    if os.name != "nt":
        return False
    import ctypes

    bilgi = ctypes.create_string_buffer(144)  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION (x64); LimitFlags 16. baytta
    tamam = ctypes.windll.kernel32.QueryInformationJobObject(None, 9, bilgi, len(bilgi), None)
    return bool(tamam) and bool(int.from_bytes(bilgi.raw[16:20], "little") & 0x2000)


def _is_nesnesinde(surec: "subprocess.Popen") -> bool:
    import ctypes
    from ctypes import wintypes

    sonuc = wintypes.BOOL()
    return not ctypes.windll.kernel32.IsProcessInJob(wintypes.HANDLE(int(surec._handle)), None, ctypes.byref(sonuc)) or bool(sonuc.value)


def _ayril(ayar: Settings) -> int:
    """Ara surec: asil kurulumu acar ve kapanir. Kurulumun ciktisi arsiv_kurulum.log dosyasina gider."""
    bayrak = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NEW_PROCESS_GROUP
    yol = ayar.home / "arsiv_kurulum.log"
    kip = "ab" if yol.is_file() and yol.stat().st_size < 1_000_000 else "wb"
    with yol.open(kip) as g:
        ortak: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": g, "stderr": subprocess.STDOUT, "cwd": str(ayar.home)}
        try:
            # Ic ice is nesnelerinde ayrilma yalniz icteki kutudan cikarir: surec hala bir kutudaysa kesin soz verilmez,
            # kurulum sureci kendi durumunu olcup yazar (calistir).
            return BAGLI_KODU if _is_nesnesinde(subprocess.Popen(_komut(), creationflags=bayrak | subprocess.CREATE_BREAKAWAY_FROM_JOB, **ortak)) else 0
        except OSError:
            subprocess.Popen(_komut(), creationflags=bayrak, env={**os.environ, BAGLI_DEGISKENI: "1"}, **ortak)
            return BAGLI_KODU


def baslat(ayar: Settings, ac: Optional[Callable[[Settings], Any]] = None) -> dict:
    """Kullanici isteyince: calisan kurulum varsa durumunu, yoksa baslatip ilk durumu doner."""
    d = durum(ayar)
    if d and d["durum"] == "suruyor":
        return d
    adimlar = adimlari(ayar)
    if all(a.hazir() for a in adimlar):
        durum_yaz(ayar, durum="bitti", adim=f"{len(adimlar)}/{len(adimlar)}", yapilan="Arşiv hazır", yuzde=100, bitis=time.time())
        return durum(ayar) or {}
    if sebep := engel(ayar):
        return {"durum": "baslamadi", "aciklama": sebep}
    d = d if d and d["durum"] != "bitti" else {}  # biten arsivin onarimi bastan sayilir
    durum_yaz(ayar, durum="suruyor", adim=d.get("adim") or f"1/{len(adimlar)}", yapilan=d.get("yapilan") or "Karar arşivi indiriliyor",
              yuzde=d.get("yuzde", 0), surdurme=0, surdurme_yuzde=0)
    try:
        bagli = (ac or surec_ac)(ayar) is False
    except (ArsivHatasi, OSError, subprocess.SubprocessError) as e:
        return {"durum": "baslamadi", "aciklama": str(e) if isinstance(e, ArsivHatasi) else f"Kurulum süreci açılamadı ({type(e).__name__})."}
    return durum(ayar, bagli=bagli) or {}


def _sonra(sn: float, is_: Callable[[], None]) -> None:
    import threading

    t = threading.Timer(sn, is_)
    t.daemon = True
    t.start()


def surdur(ayar: Settings, ac: Optional[Callable[[Settings], Any]] = None,
           sonra: Optional[Callable[[float, Callable[[], None]], None]] = _sonra) -> None:
    """Sunucu acilisinda: istenmis ve yarida kesilmis kurulumu surdurur. Az once kesilen is henuz "suruyor" gorunur; bir kez daha bakilir."""
    d = oku(ayar)
    ad = (durum(ayar) or {}).get("durum")
    if ad == "suruyor" and sonra:  # rastgele pay: ayni anda acilan pencereler isi birlikte surdurmeye kalkmasin
        sonra(TAZE_SN + random.uniform(1, 10), partial(surdur, ayar, ac, None))
    if not d or ad != "yarim":
        return
    n = int(d.get("surdurme", 0)) + 1
    alanlar = {k: d[k] for k in ("adim", "yapilan", "yuzde") if k in d}
    if n > AZAMI_SURDURME:
        durum_yaz(ayar, durum="durdu", **alanlar, sebep=f"Bu adım {AZAMI_SURDURME} kez yarıda kesildi.")
        return
    durum_yaz(ayar, durum="suruyor", **alanlar, surdurme=n, surdurme_yuzde=max(d.get("surdurme_yuzde", 0), d.get("yuzde", 0)))
    try:
        (ac or surec_ac)(ayar)
    except (ArsivHatasi, OSError, subprocess.SubprocessError):
        pass  # sunucunun acilisi engellenmez; durum "yarim" olarak gorunur


# ------------------------------------------------------------------ adimlar
def _istemci() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(120.0, connect=20.0), verify=True, trust_env=False)


def _inen(manifest: dict, hedef: Path) -> int:
    """Diskteki bayt: biten dosyalar ve yarim parcalar."""
    n = 0
    for f in manifest["dosyalar"]:
        p = hedef / f["path"]
        for aday in (p, p.with_name(p.name + ".part")):
            if aday.is_file():
                n += min(aday.stat().st_size, f["size"])
                break
    return n


def _indirme_yuzdesi(manifest: dict, hedef: Path) -> int:
    return 100 * _inen(manifest, hedef) // sum(f["size"] for f in manifest["dosyalar"])


def dosyalari_indir(manifest: dict, hedef: Path, log: Callable[[str], None], *, istemci: Callable[[], httpx.Client] = _istemci,
                    bekle: Callable[[float], None] = time.sleep) -> None:
    bos, onceki = 0, -1
    while True:
        with istemci() as c:
            r = indir(manifest, hedef, c, log=log)
        if len(r["eslesen"]) == len(manifest["dosyalar"]):
            return
        if r["hash_farkli"] or r["boyut_farkli"]:
            raise ArsivHatasi("İnen dosya beklenen dosyayla aynı değil; kullanılmadı.")
        if r["sunucu_arizasi"]:  # istek yinelenmez; is yarim kalir
            raise GeciciHata(f"Kaynak site şu an hata veriyor: {r['sebep']}.")
        if not r["gecici_hata"]:
            raise ArsivHatasi(f"Kaynak site indirmeyi durdurdu: {r['sebep']}.")
        inen = _inen(manifest, hedef)
        bos, onceki = (0 if inen > onceki else bos + 1), inen
        if bos >= AZAMI_BOS_DENEME:
            raise GeciciHata("İnternet bağlantısı kurulamadı.")
        bekle(AG_BEKLEME_SN)


def _yerinde(manifest: dict, hedef: Path) -> bool:
    """Butun dosyalar son adiyla ve tam boyuyla duruyor; ozet denetimi indirme aninda ve kunye dizini kurulurken yapilir."""
    return all((p := hedef / f["path"]).is_file() and p.stat().st_size == f["size"] for f in manifest["dosyalar"])


def _model_manifesti() -> dict:
    """Hukuk icin egitilmis E5; anlam dizini bu modelle kurulur, bu yuzden asil E5'i olan bilgisayara da iner."""
    from .gomme import E5_HUKUK

    boy = {"model.onnx": 470268510, "tokenizer.json": 17082730}
    return {"model": "Cancapar/cancapar", "commit": "v2",
            "dosyalar": [{"path": f"e5-hukuk/{ad}", "size": boy[ad], "sha256": h} for ad, h in E5_HUKUK.dosyalar.items()]}


def _bilge_manifesti() -> dict:
    """Cevrilmis BILGE; lisansi geregi lisans, bildirim ve marka metniyle birlikte iner."""
    return {"model": "Cancapar/cancapar", "commit": "v1", "dosyalar": [{"path": ad, "size": boy, "sha256": h} for ad, boy, h in (
        ("int8.bin", 1269688488, "79137c5b7502930bf7c7369c3ba854e7091a1771da8654caceea0cf29e11781d"),
        ("int8.xml", 1249540, "3526ca328017593b188e8d1d8fad305f3256b3f75d2ab3527b60870e5ef7870c"),
        ("tokenizer.json", 10857680, "14c464852f93d493f7a0814a28c62f3fecedfcc987ee2e6a3714266fb72cff88"),
        ("donusum.json", 561, "19ce6f861327c53ac92cc7d79c283407035b8ba1614e7a64382a065ac2c6c9fe"),
        ("LICENSE", 21631, "0911928bed66a7f6e1961ae61c55db611468006add1e6855fccc7b5677fd2531"),
        ("NOTICE", 708, "0706bdc938ac952cf80910b6063ef43dfd03fadc5d51629df0dd4385b06452b7"),
        ("TRADEMARK.md", 5644, "6e37d1786cd14142b469ed01714ca2794d91755752eef0a4e30dbde75f738fba"))]}


def _anlam_manifesti() -> dict:
    """Her kararin anlam vektoru; bu projede uretildi (tools/anlam_dizini_kur.py)."""
    return {"dataset": "Cancapar/cancapar", "commit": "v2", "dosyalar": [{"path": ad, "size": boy, "sha256": h} for ad, boy, h in ANLAM_DOSYALARI]}


ANLAM_DOSYALARI: tuple[tuple[str, int, str], ...] = (  # (ad, boy, ozet); bosken kurulum adimi yoktur
    ("veriseti_anlam.bin", 530164080, "b864a53202cd2427b4b09844ca68a15136f63bc80da658fb0b7538f9b109cdc0"),
    ("veriseti_anlam_ince.bin", 2120656320, "1b1d90e22f4e025f426423257cfb29169710c6cb95af880046db0199fbaa60b4"),
    ("veriseti_anlam.json", 20395, "ab253a75a7736de30bc45ad180a945fa3ece1a5cedc5911728ccb008bdbe5169"))
MODEL_GECICI, BILGE_GECICI, ANLAM_GECICI = "e5-indirme", "bilge-indirme", "anlam-indirme"


def _kanunlari_al(ayar: Settings, log: Callable[[str], None]) -> None:
    from .mevzuat_besle import CEKIRDEK_LISTE, cekirdegi_al, liste_oku, sirala
    from .store import Store

    liste, store = liste_oku(CEKIRDEK_LISTE), Store(ayar.db_path)
    try:
        baslanmis = any(store.mevzuat_doc_son(k["mevzuat_id"]) is not None for k in sirala(store, liste)[0])
    finally:
        store.close()
    if baslanmis:  # kaynagin o an veremedigi iki kanun her denemede ust uste gelip isi durdurmasin
        random.shuffle(liste)
    r = cekirdegi_al(ayar, liste, log=log)
    if r["durdu"]:
        raise (GeciciHata if r["gecici"] else ArsivHatasi)(f"Resmi site kanun metinlerini vermedi: {r['sebep']}")


def _kanunlar_hazir(ayar: Settings) -> bool:
    from .mevzuat_besle import CEKIRDEK_LISTE, liste_oku, sirala
    from .store import Store

    store = Store(ayar.db_path)
    try:
        hedef, _ = sirala(store, liste_oku(CEKIRDEK_LISTE))
        return bool(hedef) and sum(store.mevzuat_doc_son(k["mevzuat_id"]) is None for k in hedef) <= EKSIK_KANUN
    finally:
        store.close()


def _model_hazir() -> bool:
    from .gomme import E5_HUKUK, GommeHatasi, model_dizini_bul, model_dogrula

    if (dizin := model_dizini_bul()) is None:
        return False
    try:
        model_dogrula(dizin, E5_HUKUK)
        return True
    except GommeHatasi:
        return False


def _model_kur(log: Callable[[str], None]) -> None:
    from .gomme import E5_HUKUK, MODELLER

    gecici = MODELLER / MODEL_GECICI
    dosyalari_indir(_model_manifesti(), gecici, log)
    hedef = MODELLER / f"{E5_HUKUK.ad}-{E5_HUKUK.surum[:7]}"
    hedef.mkdir(parents=True, exist_ok=True)
    for ad in E5_HUKUK.dosyalar:
        os.replace(gecici / "e5-hukuk" / ad, hedef / ad)
    shutil.rmtree(gecici, ignore_errors=True)  # yalniz bu islevin actigi klasor


def _bilge_hazir() -> bool:
    """Model kurulu ya da bu bilgisayarda kullanilamaz (yalniz Intel grafik biriminde calisir)."""
    from . import gomme

    if (dizin := gomme.bilge_dizini_bul()) is not None:
        try:
            gomme.donusum_dogrula(dizin, gomme.BILGE_1B)
            return True
        except (gomme.GommeHatasi, OSError, ValueError):
            pass
    return not gomme.grafik_birimi_var()


def _bilge_kur(log: Callable[[str], None]) -> None:
    from .gomme import BILGE_1B, MODELLER

    gecici, hedef = MODELLER / BILGE_GECICI, MODELLER / f"{BILGE_1B.ad}-{BILGE_1B.surum[:7]}-int8"
    dosyalari_indir(_bilge_manifesti(), gecici, log)
    hedef.mkdir(parents=True, exist_ok=True)
    for f in _bilge_manifesti()["dosyalar"]:
        os.replace(gecici / f["path"], hedef / f["path"])
    shutil.rmtree(gecici, ignore_errors=True)  # yalniz bu islevin actigi klasor


def _anlam_kur(ayar: Settings, log: Callable[[str], None]) -> None:
    from . import anlam_dizini

    gecici, db = ayar.veriseti_db.with_name(ANLAM_GECICI), ayar.veriseti_db
    dosyalari_indir(_anlam_manifesti(), gecici, log)
    # Eski kunye once silinir, yenisi en son konur: yarida kesilirse iki surumun dosyalari birlikte acilmaz.
    anlam_dizini.kunye_yolu(db).unlink(missing_ok=True)
    for hedef in (anlam_dizini.ince_yolu(db), anlam_dizini.dizin_yolu(db), anlam_dizini.kunye_yolu(db)):
        os.replace(gecici / hedef.name, hedef)
    shutil.rmtree(gecici, ignore_errors=True)  # yalniz bu islevin actigi klasor


def adimlari(ayar: Settings) -> list[Adim]:
    from . import kelime_dizini, kok_listesi, metin_deposu, veriseti
    from .gomme import MODELLER
    from .veriseti import Veriseti

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    kok, db, bellek = ayar.veriseti_dir, ayar.veriseti_db, toplam_bellek_gb()

    def acik(sor: Callable[[Veriseti], bool]) -> bool:
        v, _ = Veriseti.ac(kok, db, ayar.kopru_path)
        if v is None:
            return False
        try:
            return sor(v)
        finally:
            v.close()

    def kur(islev: Callable, azami: int, log: Callable[[str], None]) -> None:
        islev(kok, db, isci=isci_sayisi(azami, bellek_gb=bellek), log=log)

    def kunye_kur(log: Callable[[str], None]) -> None:
        try:
            veriseti.indeks_kur(kok, db, manifest, log=log)
        except veriseti.DosyaBozuk as e:  # elektrik kesintisinde boyu tam ama icerigi bozuk kalan dosya: yalniz o yeniden iner
            log(f"onariliyor: {e}")
            dosyalari_indir(manifest, kok, log)
            veriseti.indeks_kur(kok, db, manifest, log=log)

    kunye = partial(acik, lambda v: True)
    return [
        Adim("indirme", "Karar arşivi indiriliyor", lambda: kunye() or _yerinde(manifest, kok),
             lambda log: dosyalari_indir(manifest, kok, log), partial(_indirme_yuzdesi, manifest, kok)),
        Adim("kunye", "Künye dizini hazırlanıyor", kunye, kunye_kur),
        Adim("kelime", "Kelime dizini hazırlanıyor", partial(acik, lambda v: v.kelime is not None), partial(kur, kelime_dizini.kur, 10)),
        Adim("metin", "Karar metinleri hazırlanıyor", partial(acik, lambda v: v.depo is not None), partial(kur, metin_deposu.kur, 4)),
        Adim("kok", "Hızlı arama listesi hazırlanıyor",
             partial(acik, lambda v: v.kelime is not None and v.kelime.hizli is not None), partial(kur, kok_listesi.kur, 6)),
        Adim("model", "Türkçe anlam modeli indiriliyor", _model_hazir, _model_kur,
             partial(_indirme_yuzdesi, _model_manifesti(), MODELLER / MODEL_GECICI)),
        *([Adim("anlam", "Kararların anlam dizini indiriliyor",
                partial(acik, lambda v: v.anlam is not None), partial(_anlam_kur, ayar),
                partial(_indirme_yuzdesi, _anlam_manifesti(), ayar.veriseti_db.with_name(ANLAM_GECICI)))] if ANLAM_DOSYALARI else []),
        Adim("kanun", "Temel kanunlar resmi siteden alınıyor", partial(_kanunlar_hazir, ayar), partial(_kanunlari_al, ayar)),
        Adim("bilge", "İkinci sıralama modeli (BİLGE) indiriliyor", _bilge_hazir, _bilge_kur,
             partial(_indirme_yuzdesi, _bilge_manifesti(), MODELLER / BILGE_GECICI)),
    ]


def _yuzde_okuyucu(ad: str) -> Callable[[str], Optional[int]]:
    """Adimin gunluk satirindan adim yuzdesi."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    boy, gorulen = {f["path"]: f["size"] for f in manifest["dosyalar"]}, set()

    def oku_(satir: str) -> Optional[int]:
        if ad == "kunye" and satir.startswith("dizinlendi"):
            gorulen.update(y for y in boy if f" {y} " in satir)
            return 100 * sum(boy[y] for y in gorulen) // sum(boy.values())
        m = re.match(r"(\d+)/(\d+) ", satir)
        return 100 * int(m[1]) // max(1, int(m[2])) if m else None

    return oku_


def _izle(olc: Optional[Callable[[], int]], yaz: Callable[[int], None]) -> Callable[[], None]:
    """Indirme surerken yuzdeyi 5 sn'de bir yazar; donen islev izlemeyi bitirir."""
    import threading

    if olc is None:
        return lambda: None
    dur = threading.Event()

    def dongu() -> None:
        while not dur.wait(5.0):
            yaz(olc())

    t = threading.Thread(target=dongu, daemon=True)
    t.start()

    def bitir() -> None:
        dur.set()
        t.join()

    return bitir


def _uyanik_tut() -> None:
    """Kurulum surerken bilgisayar bosta kaldi diye uyumasin; surec bitince kendiliginden kalkar."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)


def _sebep(e: BaseException) -> str:
    """Hatanin kullaniciya yazilan sebebi."""
    if isinstance(e, BrokenExecutor):
        return "Hazırlama süreci beklenmedik biçimde kapandı; bilgisayar kapanmış ya da bellek yetmemiş olabilir."
    if isinstance(e, MemoryError):
        return "Bellek yetmedi; öteki programları kapatıp yeniden deneyin."
    if (isinstance(e, OSError) and (e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112))) or "disk is full" in str(e):
        return "Disk doldu; yer açıp yeniden deneyin."
    if isinstance(e, PermissionError):
        return "Dosyaya yazılamadı; antivirüs ya da başka bir program dosyayı kullanıyor olabilir."
    if isinstance(e, (ArsivHatasi, ValueError, RuntimeError)) and str(e):
        return str(e).rstrip(".") + "."
    return f"Beklenmeyen hata ({type(e).__name__})."


def calistir(ayar: Settings, adimlar: Optional[list[Adim]] = None, log: Callable[[str], None] = print) -> int:
    """0 bitti, 1 durdu, 2 baska bir kurulum suruyor."""
    with Kilit(ayar) as k:
        if not k.alindi:
            log("Kurulum zaten suruyor.")
            return 2
        gercek = adimlar is None
        adimlar = adimlari(ayar) if adimlar is None else adimlar
        d = oku(ayar) or {"durum": "bitti"}
        yer, baslik, yuzde = f"1/{len(adimlar)}", adimlar[0].baslik if adimlar else "", 0
        if d["durum"] != "bitti":  # on kosul tutmazsa kaldigi yer unutulmaz
            yer, baslik, yuzde = d.get("adim") or yer, d.get("yapilan") or baslik, d.get("yuzde", 0)
        try:
            if gercek:
                if _kapaninca_biter():
                    os.environ[BAGLI_DEGISKENI] = "1"
                if sebep := engel(ayar):
                    raise ArsivHatasi(sebep)
                _uyanik_tut()
            for i, a in enumerate(adimlar, 1):
                yer, baslik, yuzde = f"{i}/{len(adimlar)}", a.baslik, 0
                if a.hazir():
                    log(f"{yer} {a.baslik}: hazir")
                    continue
                oku_ = _yuzde_okuyucu(a.ad)

                def yaz(y: int) -> None:
                    nonlocal yuzde
                    yuzde = max(0, min(100, y))
                    durum_yaz(ayar, durum="suruyor", adim=yer, yapilan=baslik, yuzde=yuzde)

                def satir(m: str) -> None:
                    log(f"{yer} {m}")
                    if (y := oku_(m)) is not None:
                        yaz(y)

                yaz(0)
                bitir = _izle(a.olc, yaz)
                try:
                    a.yap(satir)
                finally:
                    bitir()
                if not a.hazir():
                    raise ArsivHatasi("Adım tamamlandı görünüyor ama denetimden geçmedi.")
            durum_yaz(ayar, durum="bitti", adim=f"{len(adimlar)}/{len(adimlar)}", yapilan="Arşiv hazır", yuzde=100, bitis=time.time())
            log("Arsiv hazir.")
            return 0
        except BaseException as e:  # noqa: BLE001  sebep her durumda kullaniciya yazilir
            durum_yaz(ayar, durum="yarim" if isinstance(e, (GeciciHata, BrokenExecutor)) else "durdu", adim=yer, yapilan=baslik, yuzde=yuzde,
                      sebep=_sebep(e))
            log(f"DURDU ({yer}): {type(e).__name__}: {e}")
            if not isinstance(e, Exception):
                raise
            return 1


def main(argv: list[str] | None = None) -> int:
    for akis in (sys.stdout, sys.stderr):  # cikti bir programa aktarilinca Turkce harf bozulmasin
        if akis is not None and hasattr(akis, "reconfigure"):
            akis.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m hukuk_mcp.arsiv_kur", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--durum", action="store_true", help="kurulumu baslatmaz, yalniz nerede oldugunu yazar")
    ap.add_argument("--arka-planda", action="store_true", help="kurulumu ayri surecte baslatir ve hemen doner")
    ap.add_argument("--ayril", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    ayar = Settings.from_env()
    if a.ayril:
        return _ayril(ayar)
    if a.durum:
        print((durum(ayar) or {"aciklama": TANITIM})["aciklama"])
        return 0
    from .store import Store
    from .yerlesik import yerlestir

    store = Store(ayar.db_path)
    yerlestir(ayar, store)  # kanun listesi ve resmi baglanti kaydi arsivle birlikte gerekir
    store.close()
    if a.arka_planda:
        d = baslat(ayar)
        print(d["aciklama"])
        return 1 if d["durum"] == "baslamadi" else 0
    return calistir(dataclasses.replace(ayar), log=lambda m: print(m, flush=True))


if __name__ == "__main__":
    sys.exit(main())
