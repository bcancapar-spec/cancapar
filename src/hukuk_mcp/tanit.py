"""Sunucuyu Claude disindaki uygulamalara tanitir: python -m hukuk_mcp.tanit chatgpt | antigravity | gemini-cli

Neden: bu uygulamalar bilgisayardaki sunucuyu kendi ayar dosyasindan okur; dosyayi yapay zekaya elle duzelttirmek oteki ayarlari bozabilir.
Kural: dosyada yazili hicbir ayar degismez; yalniz eksik olan eklenir. Once yedek alinir; yazilacak metin yeniden okunur ve beklenen sonucu vermiyorsa dosyaya
dokunulmaz, eklenecek bolum ekrana yazilir. Onay pencereleri kullanicinin yerine kapatilmaz. Adsiz cagri yalniz durumu gosterir. Ag yok.

Ayar yerleri ve sure sinirlari (resmi belgeler, 2026-12-26): learn.chatgpt.com/docs/extend/mcp (ChatGPT masaustu, Codex komut satiri ve
editor eklentisi ayni dosyayi kullanir), antigravity.google/docs/mcp, gemini-cli docs/tools/mcp-server.md.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import re
import shutil
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

AD = "hukuk"
# Codex varsayilani 10 sn acilis, 60 sn arac; Antigravity 180 sn. Soguk acilistaki ilk olay aramasi bunlari asabilir.
ACILIS_SN, ARAC_SN = 60, 600
# Codex, istege bagli sunuculari uygulama acildiktan sonraki ilk mesajda yalniz 1 sn bekler; sunucu ~2,3 sn'de acilir ve o mesajda araclar
# gorunmuyordu (olculdu: codex 0.180.0, 2026-12-26). required=true da cozer ama sunucu bozulursa hicbir sohbet acilmaz: kullanilmaz.
BEKLEME, BEKLEME_MS = "mcp_optional_startup_grace_ms", 15_000
# Codex arac sonucunu modele gore ~10.000 jetonda ortasindan keser; on kararlik olay aramasi ~10.600, elli kararlik ~30.000 jetondur.
CIKTI_JETON, UZUN_CIKTI = 40_000, ("ictihat_onbellekte_ara", "ictihat_ara_coklu", "ictihat_getir", "mevzuat_getir")
_ORTAM = ("HUKUK_MCP_HOME", "HUKUK_VERISETI_DIR")

UYGULAMALAR: dict[str, dict[str, Any]] = {
    "chatgpt": {"ad": "ChatGPT masaüstü ve Codex", "bicim": "toml", "yol": (".codex", "config.toml"), "komut": "codex",
                "ek": {"startup_timeout_sec": ACILIS_SN, "tool_timeout_sec": ARAC_SN}},
    "antigravity": {"ad": "Google Antigravity", "bicim": "json", "yol": (".gemini", "config", "mcp_config.json"), "komut": "agy",
                    "ek": {"timeoutSeconds": ARAC_SN}},
    "gemini-cli": {"ad": "Gemini CLI", "bicim": "json", "yol": (".gemini", "settings.json"), "komut": "gemini",
                   "ek": {"timeout": ARAC_SN * 1000}},
}


class ElleGerek(Exception):
    """Dosya guvenle degistirilemiyor; kullaniciya eklenecek bolum gosterilir."""


def _komut() -> tuple[str, list[str]]:
    kardes = Path(sys.executable).with_name("hukuk-mcp.exe" if os.name == "nt" else "hukuk-mcp")
    return (str(kardes), []) if kardes.is_file() else (sys.executable, ["-m", "hukuk_mcp"])


def _dosya(uygulama: str, ev: Path) -> Path:
    if uygulama == "chatgpt" and (kok := os.environ.get("CODEX_HOME")):
        return Path(kok) / "config.toml"
    return ev.joinpath(*UYGULAMALAR[uygulama]["yol"])


def _tanim(uygulama: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """(hep yazilan alanlar, yalniz yoksa yazilan alanlar)."""
    komut, args = _komut()
    zorunlu: dict[str, Any] = {"command": komut, "args": args}
    if ortam := {k: os.environ[k] for k in _ORTAM if os.environ.get(k)}:
        zorunlu["env"] = ortam
    return zorunlu, dict(UYGULAMALAR[uygulama]["ek"])


def _birlesik(eski: dict[str, Any], uygulama: str) -> dict[str, Any]:
    zorunlu, ek = _tanim(uygulama)
    yeni = {**zorunlu, **ek, **eski, **zorunlu}  # ilk siradaki yalniz yazim sirasi icin
    if isinstance(eski.get("env"), dict):
        yeni["env"] = {**eski["env"], **zorunlu.get("env", {})}
    if not zorunlu["args"] and "args" not in eski:
        del yeni["args"]
    if UYGULAMALAR[uygulama]["bicim"] == "toml":
        araclar = eski.get("tools", {})
        if not isinstance(araclar, dict) or not all(isinstance(a, dict) for a in araclar.values()):
            raise ElleGerek("araç ayarları beklenen biçimde değil")
        yeni["tools"] = {**araclar, **{a: {"output_token_limit": CIKTI_JETON, **araclar.get(a, {})} for a in UZUN_CIKTI}}
    return yeni


# ------------------------------------------------------------------ TOML (Codex)
def _baslik(yol: tuple[str, ...]) -> re.Pattern[str]:
    parca = r"[ \t]*\.[ \t]*".join(rf"""(?:{re.escape(p)}|"{re.escape(p)}"|'{re.escape(p)}')""" for p in yol)
    return re.compile(rf"^[ \t]*\[[ \t]*{parca}[ \t]*\][ \t]*(?:\#.*)?$")


def _toml_deger(v: Any) -> str:
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {_toml_deger(x)}" for k, x in v.items()) + " }"
    return json.dumps(v, ensure_ascii=False)  # metin, sayi, mantiksal ve dizi icin iki bicim ayni yazilir


def _toml_oku(metin: str) -> dict[str, Any]:
    try:
        return tomllib.loads(metin)
    except tomllib.TOMLDecodeError as e:
        raise ElleGerek("dosya okunamadı (yazım hatası var)") from e


def _toml_tablo(metin: str, yol: tuple[str, ...], alanlar: dict[str, Any], eski: Optional[dict[str, Any]]) -> str:
    """Tek tabloyu yazar: yoksa sona ekler, varsa yalniz degisen satirlara dokunur."""
    nl = "\r\n" if "\r\n" in metin else "\n"
    if eski is None:
        govde = metin if not metin or metin.endswith("\n") else metin + nl
        blok = [f"[{'.'.join(yol)}]", *(f"{k} = {_toml_deger(v)}" for k, v in alanlar.items())]
        return govde + (nl if govde.strip() else "") + nl.join(blok) + nl
    satirlar, desen = metin.splitlines(keepends=True), _baslik(yol)
    bas = next((i for i, s in enumerate(satirlar) if desen.match(s.rstrip("\r\n"))), None)
    for k, v in alanlar.items():
        if k in eski and eski[k] == v:
            continue
        if bas is None:
            raise ElleGerek("sunucu tanımı alışılmadık biçimde yazılmış")
        son = next((i for i in range(bas + 1, len(satirlar)) if satirlar[i].lstrip().startswith("[")), len(satirlar))
        satir = f"{k} = {_toml_deger(v)}{nl}"
        yer = next((i for i in range(bas + 1, son) if re.match(rf"[ \t]*{re.escape(k)}[ \t]*=", satirlar[i])), None)
        if yer is not None:
            satirlar[yer] = satir
        elif k in eski:
            raise ElleGerek("sunucu tanımı alışılmadık biçimde yazılmış")
        else:
            if not satirlar[bas].endswith("\n"):
                satirlar[bas] += nl
            satirlar.insert(bas + 1, satir)
    return "".join(satirlar)


def _toml_yaz(metin: str, tanim: dict[str, Any], eski: Optional[dict[str, Any]]) -> str:
    kok = ("mcp_servers", AD)
    metin = _toml_tablo(metin, kok, {k: v for k, v in tanim.items() if k != "tools"}, eski)
    for arac, alanlar in tanim.get("tools", {}).items():
        metin = _toml_tablo(metin, (*kok, "tools", arac), alanlar, (eski or {}).get("tools", {}).get(arac))
    return metin


# ------------------------------------------------------------------ JSON (Antigravity, Gemini CLI)
def _json_oku(metin: str) -> dict[str, Any]:
    if not metin.strip():
        return {}
    try:
        v = json.loads(metin)
    except ValueError as e:
        raise ElleGerek("dosya okunamadı (yazım hatası ya da açıklama satırı var)") from e
    if not isinstance(v, dict):
        raise ElleGerek("dosya beklenen biçimde değil")
    return v


def _json_yaz(ayar: dict[str, Any], metin: str) -> str:
    out = json.dumps(ayar, ensure_ascii=False, indent=2) + "\n"
    return out.replace("\n", "\r\n") if "\r\n" in metin else out


# ------------------------------------------------------------------ ortak
def _bolum(uygulama: str) -> str:
    """Elle eklenecek metin."""
    tanim = _birlesik({}, uygulama)
    if UYGULAMALAR[uygulama]["bicim"] == "toml":
        return _toml_yaz("", tanim, None).rstrip()
    return json.dumps({"mcpServers": {AD: tanim}}, ensure_ascii=False, indent=2)


def _oku(uygulama: str, metin: str) -> tuple[dict[str, Any], Optional[dict[str, Any]], str]:
    """(butun ayar, eski tanim, sunucularin durdugu anahtar)."""
    toml = UYGULAMALAR[uygulama]["bicim"] == "toml"
    ayar, anahtar = (_toml_oku(metin), "mcp_servers") if toml else (_json_oku(metin), "mcpServers")
    sunucular = ayar.get(anahtar, {})
    if not isinstance(sunucular, dict) or not isinstance(sunucular.get(AD, {}), dict):
        raise ElleGerek("sunucu listesi beklenen biçimde değil")
    return ayar, sunucular.get(AD), anahtar


def _kapali(tanim: dict[str, Any]) -> bool:
    return tanim.get("disabled") is True or tanim.get("enabled") is False


def _kaydet(p: Path, ham: Optional[bytes], yeni: bytes) -> str:
    """Yedek alir, yeni dosyayi tek hamlede yerine koyar; yedegin yolunu doner."""
    p.parent.mkdir(parents=True, exist_ok=True)
    yedek = ""
    if ham is not None:
        y = p.with_name(f"{p.name}.yedek-{datetime.now():%Y%m%d-%H%M%S-%f}")
        y.write_bytes(ham)
        yedek = str(y)
    gecici = p.with_name(f"{p.name}.{os.getpid()}.yeni")
    try:
        gecici.write_bytes(yeni)
        os.replace(gecici, p)
    finally:
        gecici.unlink(missing_ok=True)
    return yedek


def tanit(uygulama: str, ev: Optional[Path] = None) -> dict[str, Any]:
    p = _dosya(uygulama, ev or Path.home())
    sonuc: dict[str, Any] = {"uygulama": uygulama, "dosya": str(p), "yedek": "", "kapali": False}
    try:
        try:
            p = p.resolve() if p.is_symlink() else p  # baglantinin kendisi degil gosterdigi dosya yazilir
            ham = p.read_bytes() if p.exists() else None
            metin = (ham or b"").decode("utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise ElleGerek("dosya okunamadı") from e
        bom, metin = metin[:1] == "\ufeff", metin.lstrip("\ufeff")
        ayar, eski, anahtar = _oku(uygulama, metin)
        tanim = _birlesik(eski or {}, uygulama)
        sonuc["kapali"] = _kapali(tanim)
        beklenen = copy.deepcopy(ayar)
        beklenen.setdefault(anahtar, {})[AD] = tanim
        toml = anahtar == "mcp_servers"
        if toml:
            beklenen.setdefault(BEKLEME, BEKLEME_MS)
        if beklenen == ayar:
            return {**sonuc, "durum": "zaten_tanitili"}
        yeni = _toml_yaz(metin, tanim, eski) if toml else _json_yaz(beklenen, metin)
        if toml and BEKLEME not in ayar:  # dosyanin basi her zaman ust duzeydir; sona eklenen satir son tabloya girerdi
            yeni = f"{BEKLEME} = {BEKLEME_MS}" + ("\r\n" if "\r\n" in yeni else "\n") + yeni
        if _oku(uygulama, yeni)[0] != beklenen:
            raise ElleGerek("dosyanın biçimi güvenle değiştirilemiyor")
        try:
            sonuc["yedek"] = _kaydet(p, ham, (("\ufeff" if bom else "") + yeni).encode("utf-8"))
        except OSError as e:
            raise ElleGerek("dosyaya yazılamadı") from e
        return {**sonuc, "durum": "guncellendi" if eski else "tanitildi"}
    except ElleGerek as e:
        return {**sonuc, "durum": "elle", "neden": f"{p}: {e}", "eklenecek": _bolum(uygulama)}


def durum(uygulama: str, ev: Optional[Path] = None) -> dict[str, Any]:
    """Yalniz okur: uygulama bu bilgisayarda gorunuyor mu, sunucu tanitilmis mi."""
    ev = ev or Path.home()
    p, u = _dosya(uygulama, ev), UYGULAMALAR[uygulama]
    try:
        eski = _oku(uygulama, p.read_text(encoding="utf-8-sig"))[1] if p.exists() else None
        tanitili: Optional[bool] = eski is not None
    except (ElleGerek, OSError, UnicodeDecodeError):
        eski, tanitili = None, None
    return {"uygulama": uygulama, "ad": u["ad"], "var": p.parent.exists() or shutil.which(u["komut"]) is not None, "tanitili": tanitili,
            "kapali": _kapali(eski or {})}


def dene(sn: float = 180) -> tuple[int, float]:
    """Sunucuyu uygulamanin yapacagi gibi acar ve arac sayisini doner. Ilk acilisin hazirligi (derleme, liste) burada biter; yoksa uygulamanin
    ilk mesajindaki bekleme suresini asabilir."""
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    async def ac() -> int:
        with open(os.devnull, "w", encoding="utf-8") as bos:
            async with Client(StdioTransport(*_komut(), env=dict(os.environ), keep_alive=False, log_file=bos)) as c:
                return len(await c.list_tools())

    bas = time.monotonic()
    n = asyncio.run(asyncio.wait_for(ac(), sn))
    return n, time.monotonic() - bas


def main(argv: Optional[list[str]] = None, ev: Optional[Path] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # kurulumu yapan arac ciktiyi UTF-8 okur
    a = argparse.ArgumentParser(prog="python -m hukuk_mcp.tanit", description="hukuk-mcp'yi bir sohbet uygulamasına tanıtır.")
    a.add_argument("uygulama", nargs="?", choices=list(UYGULAMALAR), help="yazılmazsa yalnız durum gösterilir")
    s = a.parse_args(argv)
    if not s.uygulama:
        for u in UYGULAMALAR:
            d = durum(u, ev)
            hal = {True: "tanıtılmış" + (", uygulamada kapatılmış" if d["kapali"] else ""), False: "tanıtılmamış", None: "ayar dosyası okunamadı"}
            print(f"{u}: {d['ad']}, {'bu bilgisayarda görünüyor' if d['var'] else 'bu bilgisayarda görünmüyor'}, {hal[d['tanitili']]}")
        return 0
    r = tanit(s.uygulama, ev)
    ad = UYGULAMALAR[s.uygulama]["ad"]
    if r["durum"] == "elle":
        print(f"TANITILMADI. {r['neden']}. Dosyaya dokunulmadı. "
              f"Yazma izni verilmediyse komutu izin vererek yineleyin; değilse şu bölümü elle ekleyin:\n\n{r['eklenecek']}")
        return 1
    print({"tanitildi": f"TANITILDI: {ad}.", "guncellendi": f"TANIM GÜNCELLENDİ: {ad}.", "zaten_tanitili": f"ZATEN TANITILI: {ad}."}[r["durum"]])
    print(f"Ayar dosyası: {r['dosya']}" + (f"\nÖnceki hali: {r['yedek']}" if r["yedek"] else ""))
    if r["kapali"]:
        print("Sunucu uygulamanın ayarında kapatılmış; kullanıcı isterse oradan açar.")
    try:
        n, sure = dene()
    except Exception as e:  # noqa: BLE001  acilmayan sunucu icin "kuruldu" denmez
        print(f"SUNUCU AÇILMADI ({type(e).__name__}): {_komut()[0]}. Programı yeniden kurun, sonra bu komutu yineleyin.")
        return 1
    print(f"DENEME: sunucu {sure:.0f} saniyede açıldı, {n} araç hazır.")
    print("Uygulamayı kapatıp açın ve yeni bir sohbet başlatın.\nhukuk-mcp © 2026 Av.Bayram Can ÇAPAR (MIT LİSANSI), https://github.com/bcancapar-spec/cancapar")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
