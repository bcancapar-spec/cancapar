"""Olay anlatimiyla arama (TASARIM 15.2 aday havuzu; kullanici karari 2026-12-21): kelimeyle aday, anlamla siralama.

Avukat anahtar kelime degil olay anlatir. Iki girdi birlikte kullanilir: anlatimin kendisi (`olay`) ve sohbetteki modelin
anlatimdan cikardigi hukuki terimler (`terimler`). Dilimdeki kararlar ucuz bir kelime puaniyla (BM25, kelime basi 5 harf)
elenir; kalan adaylarin olay ve gerekce parcalari yerel gomme modeliyle anlatima yakinligina gore siralanir ve bu sira
kelime sirasiyla birlestirilir (RRF, anlam iki kat).

- Olcum (2026-12-21, docs/olay-seti.json, 24 soru; aranan karar ilk 10'da): birlesik 16, yalniz anlam 12, yalniz kelime 9.
  Ilk 12 soruda yalniz anlam onde gorunmustu; ikinci 12 soru bunu dogrulamadi.
- Sonuc her zaman "en yakin" karardir; "ilgili karar yok" demez. Listeyi sohbetteki model okuyup eler: her satirda olay
  bolumu ve anlatima en yakin gerekce parcasi bunun icindir. Teyit degildir, yalniz adaydir.
- Metin dizinlenmez (17.1 kural 4). Vektorler yalniz bellekte tutulur. Anlatim loglanmaz ve disari gitmez.
- numpy, pyarrow, onnxruntime ve tokenizers yalniz kullanilinca yuklenir.
"""
from __future__ import annotations

import math
import os
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from types import MappingProxyType
from typing import Any, Callable, Mapping, Optional, Sequence

from .parca import parcala

ADAY = 120  # uc kelime listesinin her birinden ADAY/2; birlesim tekillestirilir
ONEK = 5
PARCA_BOYU = 1200
EN_COK_GEREKCE = 4
SERI_ESIGI = 0.99  # olcum: bu esigin ustundeki ciftlerde metin en az %80 ayni (seri dosya)
RRF_K, ANLAM_AGIRLIGI = 60, 2.0
VEKTOR_TAVANI = 8_000_000  # model basina bellekte tutulan vektor sayisi x boyut (~32 MB)
YENIDEN = 40  # buyuk modelin yeniden siraladigi karar; olcum: butun adaylari siralamakla ayni isabet (29/48), daha kisa sure
# Son siralama: iki modelin puani birlikte (buyuk + ILK_PAYI x kucuk) ve bulunus sirasinin sozu ilk asamadakinin yarisi. Olcum
# (2026-12-26; dogru karar ilk 1/5/10/25): terimleri verilen 72 olayda 9/21/24/27 -> 12/21/23/27, terimsiz 355 dilekce ve dava
# sorusunda 3/15/28/42 -> 3/26/41/59. Pay 3 ikincide 48'e cikiyor ama birincide ilk sirayi 7'ye dusuruyordu; 1-2 arasi yakin.
ILK_PAYI, SON_AGIRLIK = 1.5, 4.0
YENIDEN_BELLEK_GB = 5.0  # BILGE acikken olculen ek kullanim ~3,4 GB; ustu bilgisayarin geri kalanina
BOSTA_SN = 600.0

BAGLAC = frozenset({"ve", "ile", "bir", "bu", "da", "de", "ki", "için", "olarak", "olan", "gibi", "veya", "ya", "mi", "mu",
                    "en", "her", "ne", "o", "şu", "daha", "ise", "ancak", "ama", "sonra", "kadar", "hiç", "çok"})
_OLAY_BASI = tuple(re.compile(p) for p in (
    r"\bI\. ?DAVA\b", r"Dava konusu istem ?:", r"Davacı(?:-[^ ]+ davalı)? vekili", r"Davacı .{0,40}dava dilekçesinde"))


class ModelYok(RuntimeError):
    """Yerel gomme modeli ya da bagimliligi yok; arama kelime sirasiyla surer."""


def katla(s: str) -> str:
    """Hizli aday katlamasi: kucuk harf, i/ı ayrimi yok. Kesinlik gereken yerde kullanilmaz."""
    return s.replace("İ", "i").replace("I", "i").lower().replace("ı", "i")


def kokler(metin: str) -> list[str]:
    """Kelime baslari (ilk 5 harf), sirali ve tekrarsiz; baglac, sayi ve 3 harften kisa kelime atilir."""
    out: list[str] = []
    for w in re.findall(r"\w+", katla(metin or "")):
        if len(w) >= 3 and not w.isdigit() and w not in BAGLAC and w[:ONEK] not in out:
            out.append(w[:ONEK])
    return out


def kelime_sirala(metinler: Sequence[str], kok_listeleri: Sequence[Sequence[str]], n: int) -> list[list[int]]:
    """Her kok listesi icin BM25 ile en iyi n metnin sira numaralari. Hicbir koku gecmeyen metin aday olmaz."""
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc

    kok = list(dict.fromkeys(k for l in kok_listeleri for k in l))
    if not metinler or not kok:
        return [[] for _ in kok_listeleri]
    dizi = pa.chunked_array([pa.array([katla(m) for m in metinler[i:i + 1024]], pa.large_string())
                             for i in range(0, len(metinler), 1024)])

    def say(k: str):
        return pc.count_substring_regex(dizi, r"(?:^|[^\pL\pN_])" + re.escape(k)).to_numpy().astype(np.float32)

    with ThreadPoolExecutor(min(16, os.cpu_count() or 1)) as havuz:
        tf = dict(zip(kok, havuz.map(say, kok)))
    boy = np.array([len(m) for m in metinler], np.float32)
    norm = 1.2 * (0.25 + 0.75 * boy / max(1.0, float(boy.mean())))
    out = []
    for liste in kok_listeleri:
        puan = np.zeros(len(metinler), np.float32)
        for k in dict.fromkeys(liste):
            gecen = int((tf[k] > 0).sum())
            idf = max(1e-6, math.log((len(metinler) - gecen + 0.5) / (gecen + 0.5)))
            puan += idf * tf[k] * 2.2 / (tf[k] + norm)
        sira = np.argsort(-puan, kind="stable")[:n]
        out.append([int(i) for i in sira if puan[i] > 0])
    return out


def kok_listeleri(olay: str, terimler: str) -> list[list[str]]:
    return [kokler(olay + " " + terimler), kokler(olay), kokler(terimler)]


def tekil(listeler: Sequence[Sequence[int]]) -> list[int]:
    return list(dict.fromkeys(i for l in listeler for i in l))


def _olay_metni(m: str) -> str:
    for p in _OLAY_BASI:
        x = p.search(m)
        if x and x.start() < len(m) * 0.6:
            return m[x.start():x.start() + PARCA_BOYU]
    return m[200:200 + PARCA_BOYU] if len(m) > 400 else m


def parcalar(metin: str) -> list[tuple[str, str]]:
    """[(rol, metin)]: ilk parca olayin anlatildigi bolum ('olay'), sonra en cok 4 gerekce (yoksa basliksiz govde) parcasi."""
    olay = _olay_metni(" ".join((metin or "").split()))
    if not olay:
        return []
    ps = parcala(metin, en_cok=PARCA_BOYU)
    ger = [p for p in ps if p.rol == "gerekce"] or [p for p in ps if p.rol in ("govde", "diger")]
    return [("olay", olay)] + [(p.rol, metin[p.bas:p.son]) for p in ger[:EN_COK_GEREKCE]]


def yerel_kodlayici() -> Any:
    """Diskteki dogrulanmis E5 modeli; grafik birimi calisiyorsa orada, yoksa islemcide. Model yoksa ModelYok; indirme yok."""
    from . import gomme

    dizin = gomme.model_dizini_bul()
    if dizin is None:
        raise ModelYok("gomme modeli bu bilgisayarda yok")
    try:
        bilgi = gomme.model_tani(dizin)
    except (gomme.GommeHatasi, OSError):
        raise ModelYok("model dosyalari dogrulanamadi") from None
    try:
        k = gomme.OvKodlayici(dizin, bilgi, "model.onnx", gomme.GRAFIK_ONBELLEGI)
        k.kodla(["deneme"], "sorgu")
        return k
    except Exception:  # noqa: BLE001  # paket, cihaz ya da surucu: islemci yolu ayni sonucu yavas verir
        pass
    try:
        return gomme.E5Kodlayici(dizin, bilgi)
    except ImportError as e:
        raise ModelYok(f"eksik paket: {e.name}") from None
    except (gomme.GommeHatasi, OSError):
        raise ModelYok("model dosyalari dogrulanamadi") from None


def yerel_yeniden() -> Any:
    """Ilk adaylari yeniden siralayan BILGE modeli. Yalniz grafik biriminde (islemcide arama basina dakikalar surer) ve yeterli
    bos bellek varsa acilir; acilamazsa ModelYok ve arama ilk siralamayla surer."""
    from . import gomme

    dizin = gomme.bilge_dizini_bul()
    if dizin is None:
        raise ModelYok("BILGE modeli kurulu degil")
    bos = gomme.bos_bellek_gb()
    if bos is not None and bos < YENIDEN_BELLEK_GB:
        raise ModelYok(f"bos bellek az ({bos:.1f} GB; {YENIDEN_BELLEK_GB:.0f} GB gerekir)")
    try:
        gomme.donusum_dogrula(dizin, gomme.BILGE_1B)
        return gomme.OvKodlayici(dizin, gomme.BILGE_1B, gomme.BILGE_DOSYASI, gomme.GRAFIK_ONBELLEGI)
    except ImportError as e:
        raise ModelYok(f"eksik paket: {e.name}") from None
    except gomme.GrafikBirimiYok as e:
        raise ModelYok(str(e)) from None
    except (gomme.GommeHatasi, OSError, ValueError):
        raise ModelYok("BILGE model dosyalari dogrulanamadi") from None
    except RuntimeError:
        raise ModelYok("BILGE grafik biriminde acilamadi") from None


def durum() -> dict:
    """Modeli yuklemeden yetenek durumu."""
    from importlib.util import find_spec

    from .gomme import model_dizini_bul

    eksik = [p for p in ("numpy", "pyarrow", "onnxruntime", "tokenizers") if find_spec(p) is None]
    if eksik:
        return {"durum": "kapali", "sebep": "eksik paket: " + ", ".join(eksik)}
    if model_dizini_bul() is None:
        return {"durum": "kapali", "sebep": "gomme modeli yok; olay aramasi kelime sirasiyla calisir"}
    return {"durum": "acik"}


def yeniden_on_durumu() -> dict:
    """Modeli ve OpenVINO'yu yuklemeden BILGE'nin kurulum durumu."""
    from importlib.util import find_spec

    from .gomme import bilge_dizini_bul

    if find_spec("openvino") is None:
        return {"durum": "kapali", "sebep": "eksik paket: openvino"}
    if bilge_dizini_bul() is None:
        return {"durum": "kapali", "sebep": "BILGE modeli kurulu degil"}
    return {"durum": "acik", "sebep": "grafik birimi ve bos bellek ilk aramada denetlenir"}


def birlestir(anlam: Sequence[str], kelime: Sequence[str], rrf_k: int = RRF_K,
              tercih: Mapping[str, float] = MappingProxyType({}), agirlik: float = ANLAM_AGIRLIGI) -> list[str]:
    """Agirlikli RRF; esitlikte anlam sirasi korunur. Yalniz anlam sirasindaki kimlikler doner. tercih: {karar: carpan}; yakinligi
    benzer kararlardan hangisinin one alinacagi."""
    k = {x: i for i, x in enumerate(kelime)}
    puan = {x: agirlik / (rrf_k + i + 1) + (1.0 / (rrf_k + k[x] + 1) if x in k else 0.0) for i, x in enumerate(anlam)}
    return sorted(anlam, key=lambda x: -puan[x] * tercih.get(x, 1.0))


def _karar_puani(ps: Sequence[tuple], puan: Any) -> dict[str, float]:
    """{karar: en yakin parcasinin puani}"""
    out: dict[str, float] = {}
    for p, x in zip(ps, puan):
        out[p[0]] = max(out.get(p[0], -2.0), float(x))
    return out


def _en_iyi(ps: Sequence[tuple], puan: Any) -> list[str]:
    """Kararlar, en yakin parcalarinin puanina gore."""
    return list(dict.fromkeys(ps[j][0] for j in (-puan).argsort(kind="stable")))


class OlayArayici:
    """Iki asama: butun adaylar kucuk modelle, one cikan YENIDEN karar buyuk modelle (varsa) siralanir. Modeller ilk
    kullanimda acilir, BOSTA_SN kullanilmazsa bellekten birakilir; parca vektorleri surec boyunca bellekte kalir."""

    def __init__(self, kodlayici_ac: Callable[[], Any] = yerel_kodlayici,
                 yeniden_ac: Optional[Callable[[], Any]] = None) -> None:
        self._ac = {"ilk": kodlayici_ac} | ({"yeniden": yeniden_ac} if yeniden_ac else {})
        self._model: dict[str, Any] = {}
        self._vektor: dict[str, OrderedDict] = {ad: OrderedDict() for ad in self._ac}
        self._kilit, self._son, self._durum = threading.RLock(), 0.0, None
        self._zamanlayici: Optional[threading.Timer] = None

    def adaylar(self, metinler: Sequence[str], olay: str, terimler: str) -> list[int]:
        """Uc listenin birlesimi; anlatim + terim listesi onde (kelime sirasi budur)."""
        return tekil(kelime_sirala(metinler, kok_listeleri(olay, terimler), ADAY // 2))

    # ------------------------------------------------------------ model omru
    def isit(self) -> Optional[threading.Thread]:
        """Modelleri arka planda acar (adaylar aranirken zaman kazandirir). Acilamayan model aramada yeniden denenir."""
        if all(ad in self._model for ad in self._ac):
            return None

        def ac() -> None:
            with self._kilit:
                for ad in self._ac:
                    try:
                        self._acik(ad)
                    except Exception:  # noqa: BLE001  # sebep aramada soylenir
                        pass
                self._son = time.monotonic()
            self._zamanla(BOSTA_SN)

        t = threading.Thread(target=ac, daemon=True, name="hukuk-model-isit")
        t.start()
        return t

    def birak(self, bosta_sn: float) -> bool:
        """Modeller bosta_sn suredir kullanilmadiysa bellekten birakir."""
        with self._kilit:
            if not self._model or time.monotonic() - self._son < bosta_sn:
                return False
            for ad in list(self._model):
                self._kapat(ad)
        return True

    def _kapat(self, ad: str) -> None:
        k = self._model.pop(ad, None)
        if hasattr(k, "kapat"):  # ayri surecte calisan model: bellek ancak surec kapaninca geri gelir
            k.kapat()

    def _zamanla(self, sn: float) -> None:
        def bak() -> None:
            self._zamanlayici = None
            if self._model and not self.birak(BOSTA_SN):
                self._zamanla(max(1.0, BOSTA_SN - (time.monotonic() - self._son)))

        if self._zamanlayici is None:
            self._zamanlayici = threading.Timer(sn, bak)
            self._zamanlayici.daemon = True
            self._zamanlayici.start()

    def yeniden_durumu(self) -> dict:
        """Son aramadaki durum; henuz arama yoksa kurulum durumu (model yuklenmez)."""
        if "yeniden" not in self._ac:
            return {"durum": "kapali", "sebep": "ikinci model tanimli degil"}
        return self._durum or yeniden_on_durumu()

    def _acik(self, ad: str) -> Any:
        if ad not in self._model:
            self._model[ad] = self._ac[ad]()
        return self._model[ad]

    def _kodla(self, ad: str, metinler: Sequence[str], tur: str) -> Any:
        """Calisirken hata veren model bir kez yeniden acilir (uykudan donuste grafik birimi baglami kaybolabilir)."""
        import numpy as np

        for deneme in (1, 2):
            k = self._acik(ad)
            try:
                return np.asarray(k.kodla(metinler, tur), np.float32)
            except Exception as e:  # noqa: BLE001
                self._kapat(ad)
                if deneme == 2:  # mesaj metin tasiyabilir: yalniz tur adi yazilir
                    raise ModelYok(f"model calisirken hata verdi: {type(e).__name__}") from None

    def _puanla(self, ad: str, ps: Sequence[tuple], olay: str) -> tuple[Any, Any]:
        """(parca puanlari, parca vektorleri); vektoru bellekte olan parca yeniden kodlanmaz."""
        import numpy as np

        bellek = self._vektor[ad]
        yeni = sorted((p for p in ps if (p[0], p[1]) not in bellek), key=lambda p: len(p[3]))
        bu = {}
        if yeni:
            for p, v in zip(yeni, self._kodla(ad, [p[3] for p in yeni], "belge")):
                bu[(p[0], p[1])] = v
        V = np.stack([bu[a] if (a := (p[0], p[1])) in bu else bellek[a] for p in ps])
        bellek.update(bu)
        while len(bellek) * V.shape[1] > VEKTOR_TAVANI:
            bellek.popitem(last=False)
        return V @ self._kodla(ad, [olay], "sorgu")[0], V

    def sorgu_vektoru(self, olay: str) -> tuple[str, Any]:
        """(ilk modelin kimligi, anlatimin vektoru); anlam dizininde arama icin. Model yoksa ModelYok."""
        with self._kilit:
            v = self._kodla("ilk", [olay], "sorgu")[0]
            self._son = time.monotonic()
            return str(getattr(self._model["ilk"], "kimlik", "")), v

    def yakin(self, kimlik: str, metinler: Sequence[str], ifade: str, bekle_sn: float = 5.0) -> list[float]:
        """Metinlerin ifadeye anlam yakinligi (kucuk model); kimlik ayni kaldikca metinler yeniden okutulmaz. Model yoksa ya da
        o sirada bir olay aramasinda calisiyorsa ModelYok."""
        if not self._kilit.acquire(timeout=bekle_sn):
            raise ModelYok("model baska bir aramada calisiyor")
        try:
            puan, _ = self._puanla("ilk", [(kimlik, i, "", t) for i, t in enumerate(metinler)], ifade)
            self._son = time.monotonic()
        finally:
            self._kilit.release()
        self._zamanla(BOSTA_SN)
        return [float(p) for p in puan]

    # ------------------------------------------------------------ siralama
    def sirala(self, olay: str, adaylar: Sequence[tuple[str, str]], rrf_k: int = RRF_K,
               tercih: Mapping[str, float] = MappingProxyType({})) -> list[dict]:
        """adaylar: bulunus sirasiyla (kelime ya da birlesik sira) [(kimlik, metin)]; ilk ADAY/2'sinin sirasi puana katilir.
        Donus: {'kimlik', 'olay', 'ek', 'ek_rol', 'puan', 'benzer': [kimlik...]}; ek = anlatima en yakin gerekce (basliksiz
        kararda govde) parcasi; puan = (asama, kararin puani), yalniz ayni asamadakiler karsilastirilir. tercih yalniz son
        siralamada uygulanir; hangi kararin buyuk modele gidecegini degistirmez."""
        kelime = [kim for kim, _ in adaylar[:ADAY // 2]]
        ps = [(kim, i, rol, t) for kim, m in adaylar for i, (rol, t) in enumerate(parcalar(m))]
        if not ps:
            return []
        with self._kilit:
            puan, V = self._puanla("ilk", ps, olay)
            ilk_sira = _en_iyi(ps, puan)
            sira = birlestir(ilk_sira, kelime, rrf_k)
            asama = dict.fromkeys(sira, "ilk")
            en: dict[str, float] = {}
            if "yeniden" in self._ac:
                on = set(sira[:YENIDEN])
                ix = [j for j, p in enumerate(ps) if p[0] in on]
                on_ps = [ps[j] for j in ix]
                try:
                    p2, _ = self._puanla("yeniden", on_ps, olay)
                    buyuk, kucuk = _karar_puani(on_ps, p2), _karar_puani(on_ps, puan[ix])
                    en = {x: buyuk[x] + ILK_PAYI * kucuk[x] for x in buyuk}
                    sira = birlestir(sorted(en, key=lambda x: -en[x]), [k for k in kelime if k in on], rrf_k, tercih, SON_AGIRLIK) + sira[YENIDEN:]
                    puan[ix] = p2  # yalniz ayni kararin parcalari birbiriyle karsilastirilir
                    asama |= dict.fromkeys(on, "yeniden")
                    self._durum = {"durum": "acik", "model": self._model["yeniden"].kimlik}
                except ModelYok as e:
                    self._durum = {"durum": "kapali", "sebep": str(e)}
            if "yeniden" not in asama.values():
                sira = birlestir(ilk_sira, kelime, rrf_k, tercih)
            self._son = time.monotonic()
        self._zamanla(BOSTA_SN)
        ek: dict[str, tuple[str, str]] = {}
        for j in (-puan).argsort(kind="stable"):
            en.setdefault(ps[j][0], float(puan[j]))
            if ps[j][1]:
                ek.setdefault(ps[j][0], (ps[j][3], ps[j][2]))
        ilk = {p[0]: j for j, p in reversed(list(enumerate(ps)))}  # olay parcasinin satiri
        out: list[dict] = []
        for kim in sira:
            for o in out:
                if float(V[ilk[kim]] @ V[ilk[o["kimlik"]]]) >= SERI_ESIGI:
                    o["benzer"].append(kim)
                    break
            else:
                e, rol = ek.get(kim, ("", ""))
                out.append({"kimlik": kim, "olay": ps[ilk[kim]][3], "ek": e, "ek_rol": rol, "puan": (asama[kim], en[kim]), "benzer": []})
        return out


def ayir(metin: str) -> dict:
    """Modelsiz gosterim: olay ve ilk gerekce/govde parcasi."""
    ps = parcalar(metin) + [("", ""), ("", "")]
    return {"olay": ps[0][1], "ek": ps[1][1], "ek_rol": ps[1][0]}


def kisalt(t: str, n: int = 400) -> str:
    t = " ".join(t.split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def gosterim(x: dict) -> dict:
    """Siralanmis kararin (sirala | ayir) sonuc satirindaki parcalari: olay bolumu ve anlatima en yakin gerekce ya da govde."""
    s = {"parca": kisalt(x["olay"])}
    ek = kisalt(x["ek"])
    if ek and ek[:100] not in s["parca"]:  # basliksiz kisa kararda govde olayla ayni metindir
        s["gerekce" if x["ek_rol"] == "gerekce" else "govde"] = ek
    return s


__all__ = ["OlayArayici", "ModelYok", "ayir", "birlestir", "durum", "gosterim", "katla", "kelime_sirala", "kisalt", "kok_listeleri", "kokler", "tekil", "parcalar", "yerel_kodlayici", "yerel_yeniden"]
