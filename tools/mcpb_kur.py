#!/usr/bin/env python3
"""Claude Desktop icin tek tikla kurulan uzantiyi (.mcpb) uretir. Ag kullanmaz, hicbir yere yuklemez.

Kullanim:
    python tools/mcpb_kur.py <cikti klasoru>            # hukuk-mcp.mcpb
    python tools/mcpb_kur.py <cikti klasoru> --acik     # ayrica paketlenen klasoru da birakir (denetim icin)

.mcpb bir zip dosyasidir: manifest.json, Python kaynagi, ortam tanimi ve kilit dosyasi. Python'u ve kitapliklari Claude Desktop
kendisi kurar (https://github.com/modelcontextprotocol/mcpb, sunucu turu "uv"). Yalniz git'in izledigi kaynak dosyalari girer.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from hukuk_mcp import __version__

KOK = Path(__file__).resolve().parent.parent
DEPO = "https://github.com/bcancapar-spec/cancapar"
DOSYA = "hukuk-mcp.mcpb"  # ad sabit: belgelerdeki indirme baglantisi her surumde ayni kalir
PAKET = ("baslat.py", "pyproject.toml", "uv.lock", ".python-version")
KISA = "Türk hukuku için karar ve mevzuat araştırması: olayı anlatın, kararı ve maddeyi resmi metinle teyit ettirin."
UZUN = """Yargıtay, Danıştay, istinaf ve yerel mahkeme kararlarını ve mevzuatı resmi siteden (mevzuat.adalet.gov.tr) arar, kararın \
künyesini ve yapılan alıntıyı resmi metinle sınar, bağlantısını verir.

**Kullanım.** Kurduktan sonra yeni bir sohbet açın ve olayı isim vermeden, bir meslektaşınıza anlatır gibi yazın. Örnek:

> Müvekkilimin üst katındaki dairenin banyosundan iki yıldır su sızıyor, tavanı ve parkeleri çürüdü. Üst kat maliki "tesisat eski, bina ortak giderinden yapılsın" diyor, tamir ettirmiyor. \
Hem sızıntının giderilmesini hem zararını istiyoruz. Hangi maddelere dayanabiliriz? Benzer Yargıtay kararlarını bul, kullanacaklarımızı teyit et, bağlantılarını da ver.

**Karar arşivi (isteğe bağlı).** Sohbete "karar arşivini kur" yazın. Yaklaşık 11 milyon karar bilgisayara iner ve olay anlatımıyla aranır \
(yaklaşık 10 GB indirme, 33 GB boş disk, en az 16 GB bellek).

**Sınırlar.** Hukuki görüş vermez; bulunan karar ve madde avukatın denetiminden geçmelidir. Sohbete yazılanlar kullandığınız yapay zeka \
hizmetine gider: müvekkil adı ve kimlik bilgisi yazmayın.

**Lisans.** Program MIT lisanslıdır. Karar arşivi kurulursa Intel grafik birimi olan bilgisayara TÜBİTAK BİLGE modeli de iner. \
Built with Bilge: https://bilge.gov.tr/license"""
ARACLAR = {
    "ictihat_ara": "Resmi sitede karar arar.",
    "ictihat_ara_coklu": "Aynı konuyu birkaç ifadeyle birlikte arar.",
    "ictihat_getir": "Kararın tam metnini getirir.",
    "ictihat_icinde_ara": "Karar metninde ifade arar.",
    "ictihat_dogrula": "Kararın künyesini ve alıntıyı resmi metinle sınar.",
    "ictihat_onbellekte_ara": "Olay anlatımına yakın kararları ve kanun maddelerini bulur.",
    "teyit_defteri": "Yapılan teyitlerin kaydını gösterir.",
    "kaynak_durumu": "Sistemin durumunu gösterir; istenirse karar arşivini kurar.",
    "mevzuat_ara": "Kanunu numarasıyla ya da adıyla bulur.",
    "mevzuat_getir": "Maddeyi yürürlük bilgisiyle getirir, alıntıyı sınar.",
    "mevzuat_durum": "Maddenin yürürlük durumunu ve değişikliklerini gösterir.",
}


def manifest() -> dict:
    return {
        "manifest_version": "0.4", "name": "hukuk-mcp", "display_name": "Hukuk Araştırma (Av. Bayram Can Çapar)", "version": __version__,
        "description": KISA, "long_description": UZUN,
        "author": {"name": "Bayram Can Çapar", "url": "https://github.com/bcancapar-spec"},
        "repository": {"type": "git", "url": DEPO}, "homepage": DEPO, "documentation": f"{DEPO}/blob/main/HUKUKCULAR-ICIN.md",
        "support": f"{DEPO}/issues", "icon": "icon.png", "license": "MIT",
        "keywords": ["hukuk", "içtihat", "mevzuat", "Yargıtay", "Danıştay", "avukat"],
        "server": {"type": "uv", "entry_point": "baslat.py",
                   "mcp_config": {"command": "uv", "args": ["run", "--directory", "${__dirname}", "baslat.py"], "env": {"PYTHONUTF8": "1"}}},
        "tools": [{"name": ad, "description": a} for ad, a in ARACLAR.items()],
        "compatibility": {"platforms": ["win32"], "runtimes": {"python": ">=3.13,<3.14"}},
    }


def simge(yol: Path) -> None:
    """Lacivert zemin uzerinde altin renkli terazi; yazi tipi gerektirmez."""
    from PIL import Image, ImageDraw

    n, altin = 1024, (233, 196, 106, 255)
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    c = ImageDraw.Draw(im)
    c.rounded_rectangle((0, 0, n - 1, n - 1), radius=224, fill=(20, 33, 61, 255))
    c.rounded_rectangle((44, 44, n - 45, n - 45), radius=188, outline=(201, 162, 39, 255), width=14)
    c.ellipse((476, 196, 548, 268), fill=altin)
    c.rounded_rectangle((494, 250, 530, 770), radius=10, fill=altin)
    c.rounded_rectangle((232, 306, 792, 340), radius=16, fill=altin)
    c.rounded_rectangle((352, 762, 672, 806), radius=20, fill=altin)
    for x in (252, 772):
        c.line((x, 324, x - 104, 566), fill=altin, width=14)
        c.line((x, 324, x + 104, 566), fill=altin, width=14)
        c.pieslice((x - 126, 460, x + 126, 670), 0, 180, fill=altin)
    im.resize((512, 512), Image.LANCZOS).save(yol)


def _kaynaklar() -> list[str]:
    """Git deposunda yalniz izlenen dosyalar; depo zip olarak indirildiyse kaynak ve veri dosyalari."""
    try:
        r = subprocess.run(["git", "ls-files", "-z", "src/hukuk_mcp"], cwd=KOK, capture_output=True)
        izlenen = [ad for ad in r.stdout.decode("utf-8").split("\0") if ad]
    except OSError:
        izlenen = []
    return izlenen or [p.relative_to(KOK).as_posix() for p in (KOK / "src" / "hukuk_mcp").rglob("*") if p.suffix in (".py", ".json", ".txt", ".ps1")]


def klasor_kur(hedef: Path) -> None:
    ciftler = [(KOK / ad, hedef / ad) for ad in _kaynaklar()]
    ciftler += [(KOK / "paket" / ad, hedef / ad) for ad in PAKET]
    lisans = next(p for p in (KOK / "yayin" / "LICENSE", KOK / "LICENSE") if p.is_file())
    ciftler += [(lisans, hedef / "LICENSE"), (KOK / "NOTICE", hedef / "NOTICE")]
    for kaynak, yer in ciftler:
        yer.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(kaynak, yer)
    simge(hedef / "icon.png")
    (hedef / "manifest.json").write_text(json.dumps(manifest(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def paketle(klasor: Path, dosya: Path) -> None:
    """Ayni icerikten ayni dosya: sira ve zaman damgasi sabit."""
    with zipfile.ZipFile(dosya, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(x for x in klasor.rglob("*") if x.is_file()):
            bilgi = zipfile.ZipInfo(p.relative_to(klasor).as_posix(), (2026, 1, 1, 0, 0, 0))
            bilgi.compress_type, bilgi.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(bilgi, p.read_bytes())


def ozet_yaz(dosya: Path) -> Path:
    """Indirenin denetleyecegi ozet; surum sayfasina uzantiyla birlikte yuklenir."""
    yol = dosya.with_name("SHA256SUMS")
    yol.write_text(f"{hashlib.sha256(dosya.read_bytes()).hexdigest()}  {dosya.name}\n", encoding="utf-8", newline="\n")
    return yol


async def sunucu_araclari() -> set[str]:
    from fastmcp import Client
    from hukuk_mcp.config import Settings
    from hukuk_mcp.server import create_server

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as g:
        s = create_server(Settings(home=Path(g)))
        async with Client(s) as c:
            adlar = {t.name for t in await c.list_tools()}
        s._hukuk["store"].close()
    return adlar


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cikti", type=Path)
    ap.add_argument("--acik", action="store_true")
    a = ap.parse_args(argv)
    if asyncio.run(sunucu_araclari()) != set(ARACLAR):
        print("DURDU: arac listesi sunucuyla ayni degil")
        return 1
    a.cikti.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as g:
        klasor = Path(g) / "hukuk-mcp"
        klasor_kur(klasor)
        dosya = a.cikti / DOSYA
        paketle(klasor, dosya)
        ozet = ozet_yaz(dosya)
        if a.acik:
            shutil.copytree(klasor, a.cikti / "acik")
    print(f"HAZIR: {dosya} ({dosya.stat().st_size / 1024:.0f} KB)\n{ozet.read_text(encoding='utf-8').strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
