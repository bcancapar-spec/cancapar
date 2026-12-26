"""PDF mevzuat metni: metin katmani olan sayfa dogrudan, goruntu sayfa Windows'un Turkce yazi okuyucusuyla okunur.

Cumhurbaskanligi genelgelerinin ve kararlarinin cogu Resmi Gazete sayfasinin goruntusu olarak yayimlanir (canli olcum 2026-12-26:
2026/9 sayili Genelge; 360 DPI'da bir sayfa 1,4 sn'de okundu). Okuyucu bilgisayardadir: belge disari gonderilmez, ek indirme gerekmez.
Turkce okuyucu yoksa (baska isletim sistemi, dil paketi eksik) sayfa "okunamadi" sayilir; metin uydurulmaz.
"""
from __future__ import annotations

import logging
import re
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple, Optional

from .mevzuat_madde import html_metne

log = logging.getLogger("hukuk_mcp")

PDF_IMZASI = b"%PDF-"
BETIK = Path(__file__).with_suffix(".ps1")
OLCEK = 5  # 72 x 5 = 360 DPI; 3 ve 4'te tek tuk harf hatasi goruldu
EN_COK_SAYFA = 40
AZ_KELIME = 40  # sayfa ust bilgisi, baslik ve imza ~25 kelimedir; altinda kalan ve goruntu tasiyan sayfanin govdesi goruntudur
_SURE_SN = 120
_FORM_GORUNTU = 3  # pdfium: FPDF_PAGEOBJ_IMAGE


class PdfMetni(NamedTuple):
    metin: str
    goruntuden: int  # yazi okuyucuyla okunan sayfa
    okunamayan: int  # goruntu olup okunamayan sayfa


def kodlama(raw: bytes) -> str:
    """Resmi mevzuat belgesinin kodlamasi: 'pdf', 'utf-8' ya da 'cp1254'. Hicbiri degilse ValueError."""
    return "pdf" if raw.startswith(PDF_IMZASI) else html_metne(raw)[1]


def _kelime(s: str) -> int:
    return len(re.findall(r"[^\W\d_]{2,}", s))


def _temizle(s: str) -> str:
    """Bosluklari toplar; tek harflik satirlari (dikey yazi) atar."""
    return "\n".join(x for satir in s.replace("\x0c", "\n").splitlines() if len(x := " ".join(satir.split())) > 1)


def pdf_oku(raw: bytes) -> PdfMetni:
    try:
        import pypdfium2 as pdfium

        belge = pdfium.PdfDocument(raw)
    except Exception as e:  # noqa: BLE001 - bozuk PDF ya da eksik kitaplik: metin yok
        log.warning("PDF acilamadi (%s)", type(e).__name__)
        return PdfMetni("", 0, 1)
    try:
        sayfalar, resimler = [], []
        for i in range(len(belge)):
            sayfa = belge[i]
            metin = _temizle(sayfa.get_textpage().get_text_range())
            goruntu = _kelime(metin) < AZ_KELIME and any(o.type == _FORM_GORUNTU for o in sayfa.get_objects())
            if goruntu and len(resimler) < EN_COK_SAYFA:
                resimler.append((i, sayfa.render(scale=OLCEK).to_pil().convert("L")))
            sayfalar.append((metin, goruntu))
    finally:
        belge.close()
    okunan = dict(zip([i for i, _ in resimler], sayfalari_oku([r for _, r in resimler]) or [])) if resimler else {}
    okunan = {i: t for i, s in okunan.items() if (t := _temizle(s))}
    return PdfMetni("\n".join(x for i, (m, _) in enumerate(sayfalar) if (x := okunan.get(i, m))), len(okunan),
                    sum(1 for i, (_, g) in enumerate(sayfalar) if g and i not in okunan))


def sayfalari_oku(resimler: list) -> Optional[list[str]]:
    """Her goruntunun metni; okuyucu yoksa ya da hata verirse None."""
    if not okuyucu_var():
        return None
    with tempfile.TemporaryDirectory(prefix="hukuk-mcp-") as d:
        yollar = []
        for i, r in enumerate(resimler):
            yollar.append(str(Path(d, f"{i}.png").resolve()))
            r.save(yollar[-1])
        cikti = Path(d, "metin.txt").resolve()
        if _calistir(str(cikti), *yollar) != 0 or not cikti.exists():
            return None
        parcalar = cikti.read_text(encoding="utf-8").split("\x0c")
    return parcalar[:len(resimler)] if len(parcalar) > len(resimler) else None


@lru_cache(maxsize=1)
def okuyucu_var() -> bool:
    return sys.platform == "win32" and BETIK.exists() and _calistir("") == 0


def _calistir(*arg: str) -> int:
    try:
        return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(BETIK), *arg],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=_SURE_SN,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("yazi okuyucu calismadi (%s)", type(e).__name__)
        return -1
