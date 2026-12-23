"""Gomme modellerini sunucudan ayri bir surecte calistirir.

Neden ayri surec: grafik biriminin ayirdigi bellegin yaklasik 2,5 GB'i model birakilsa da surec kapanmadan geri verilmiyor
(olculdu, 2026-12-22). Bosta kalan model surec kapatilarak birakilir; surucu cokmesi de sunucuyu dusurmez.

Metinler yalniz iki surec arasindaki boruyla gecer; komut satirina, dosyaya ya da gunluge yazilmaz. Boru kapaninca (sunucu
aniden sonlansa da) surec kendiliginden biter. Mesaj: 4 bayt uzunluk + JSON; vektorler JSON basligindan sonra float32 olarak.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import threading
from typing import Any, BinaryIO, Callable, Optional, Sequence

from .olay import ModelYok, yerel_kodlayici, yerel_yeniden

ISLEM_SN = 240.0  # tek kodlama istegi; asan surec takilmis sayilir ve kapatilir
KURUCULAR: dict[str, Callable[[], Any]] = {"ilk": yerel_kodlayici, "yeniden": yerel_yeniden}


class SurecHatasi(RuntimeError):
    """Model sureci cevap vermedi ya da hata bildirdi. Mesaj metin tasimaz."""


def _yaz(f: BinaryIO, nesne: dict, ek: bytes = b"") -> None:
    b = json.dumps(nesne, ensure_ascii=False).encode("utf-8")
    f.write(struct.pack("<I", len(b)) + b + ek)
    f.flush()


def _tam_oku(f: BinaryIO, n: int) -> bytes:
    b = f.read(n)
    if len(b) != n:
        raise EOFError
    return b


def _oku(f: BinaryIO) -> dict:
    return json.loads(_tam_oku(f, struct.unpack("<I", _tam_oku(f, 4))[0]).decode("utf-8"))


def hizmet(kur: Callable[[], Any]) -> None:
    """Alt surecin dongusu: modeli kurar, boru kapanana kadar istekleri cevaplar."""
    import numpy as np

    giris, cikis = sys.stdin.buffer, os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())  # kitapliklarin ekrana yazdigi metin boruya karismasin
    try:
        k = kur()
    except ModelYok as e:
        return _yaz(cikis, {"model_yok": str(e)})
    except Exception as e:  # noqa: BLE001
        return _yaz(cikis, {"model_yok": f"model acilamadi: {type(e).__name__}"})
    _yaz(cikis, {"kimlik": k.kimlik, "boyut": k.boyut})
    while True:
        try:
            istek = _oku(giris)
        except EOFError:
            return
        try:
            v = np.asarray(k.kodla(istek["metinler"], istek["tur"]), np.float32)
        except Exception as e:  # noqa: BLE001
            _yaz(cikis, {"hata": type(e).__name__})
            continue
        _yaz(cikis, {"satir": len(v)}, v.tobytes())


class SurecKodlayici:
    """Kodlayici arayuzu; is alt surecte yapilir. Hata, sure asimi ve kapatma sonrasinda nesne kullanilmaz, yenisi acilir."""

    def __init__(self, ad: str | list[str], sure_sn: float = ISLEM_SN) -> None:
        # -P: calisma klasoru modul yoluna girmez; sunucu Claude'un actigi herhangi bir klasorde baslar.
        komut = [sys.executable, "-P", "-m", "hukuk_mcp.model_sureci", ad] if isinstance(ad, str) else ad
        self._sure = sure_sn
        # Dusuk oncelik verilmez. Olcum (2026-12-23, islemci %70-77 dolu, ayni is ayni anda): normal 2,8-8,8 sn, dusuk oncelikli dort
        # kosunun ucunde 38 sn'de bitmedi. Acilamayan model isabeti dusurur; is zaten grafik biriminde, islemci payi is_parcacigi'nda.
        self._p = subprocess.Popen(komut, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.pid = self._p.pid
        bas = self._sor(None, max(sure_sn, 120.0))[0]  # acilis: hash denetimi ve ilk derleme
        if "model_yok" in bas:
            self.kapat()
            raise ModelYok(bas["model_yok"])
        self.kimlik, self.boyut = bas["kimlik"], int(bas["boyut"])

    def _sor(self, istek: Optional[dict], sure: float) -> tuple[dict, bytes]:
        bekci = threading.Timer(sure, self._p.kill)
        bekci.daemon = True
        bekci.start()
        try:
            if istek is not None:
                _yaz(self._p.stdin, istek)
            bas = _oku(self._p.stdout)
            return bas, _tam_oku(self._p.stdout, bas["satir"] * self.boyut * 4) if bas.get("satir") else b""
        except (OSError, EOFError, ValueError):
            self.kapat()
            raise SurecHatasi("model sureci cevap vermedi") from None
        finally:
            bekci.cancel()

    def kodla(self, metinler: Sequence[str], tur: str) -> Any:
        import numpy as np

        bas, veri = self._sor({"tur": tur, "metinler": list(metinler)}, self._sure)
        if "hata" in bas:
            self.kapat()
            raise SurecHatasi(f"model hatasi: {bas['hata']}")
        return np.frombuffer(veri, np.float32).reshape(-1, self.boyut).copy()

    def kapat(self) -> None:
        for f in (self._p.stdin, self._p.stdout):
            try:
                f.close()
            except OSError:
                pass
        if self._p.poll() is None:
            self._p.kill()
            self._p.wait(10)


if __name__ == "__main__":
    hizmet(KURUCULAR[sys.argv[1]])
