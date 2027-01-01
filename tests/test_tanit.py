"""Sunucuyu ChatGPT masaustu / Codex, Antigravity ve Gemini CLI'ye tanitma: kullanicinin ayar dosyasindaki baska hicbir sey degismez."""
import json
import tomllib

import pytest

from hukuk_mcp import tanit

KOMUT = r"D:\Kullanıcı\Ayşe O'Neil\.venvs\hukuk-mcp\Scripts\hukuk-mcp.exe"


@pytest.fixture
def ev(tmp_path, monkeypatch):
    for ad in ("CODEX_HOME", "HUKUK_MCP_HOME", "HUKUK_VERISETI_DIR"):
        monkeypatch.delenv(ad, raising=False)
    monkeypatch.setattr(tanit, "_komut", lambda: (KOMUT, []))
    monkeypatch.setattr(tanit.shutil, "which", lambda ad: None)
    monkeypatch.setattr(tanit, "dene", lambda: (11, 2.3))
    return tmp_path


def yaz(p, metin, kod="utf-8"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(metin.encode(kod))
    return p


def yedekler(p):
    return sorted(p.parent.glob(p.name + ".yedek-*"))


# --- ChatGPT masaustu ve Codex: config.toml

def test_codex_dosyasi_yoksa_olusturulur(ev):
    s = tanit.tanit("chatgpt", ev)
    p = ev / ".codex" / "config.toml"
    kayit = tomllib.loads(p.read_text(encoding="utf-8"))["mcp_servers"]["hukuk"]
    assert s["durum"] == "tanitildi" and s["dosya"] == str(p) and s["yedek"] == ""
    assert kayit["command"] == KOMUT
    # Codex'in varsayilani 10 sn acilis, 60 sn arac suresidir; olay aramasi soguk acilista bunu asabilir (2026-12-26 belgesi).
    assert kayit["startup_timeout_sec"] >= 60 and kayit["tool_timeout_sec"] >= 300


def test_codex_ayarinin_geri_kalani_harfi_harfine_kalir(ev):
    eski = '# benim notum\r\nmodel = "x"\r\n\r\n[mcp_servers.baska]\r\ncommand = "npx"\r\nargs = [\r\n  "-y",\r\n]\r\n\r\n[desktop]\r\ntema = "koyu"\r\n'
    p = yaz(ev / ".codex" / "config.toml", eski)
    s = tanit.tanit("chatgpt", ev)
    yeni = p.read_bytes().decode("utf-8")
    assert "\n" not in yeni.replace("\r\n", "")
    assert yeni.replace(f"mcp_optional_startup_grace_ms = {tanit.BEKLEME_MS}\r\n", "").startswith(eski)
    assert yedekler(p)[0].read_bytes().decode("utf-8") == eski and s["yedek"] == str(yedekler(p)[0])
    v = tomllib.loads(yeni)
    assert v["mcp_servers"]["baska"]["args"] == ["-y"] and v["desktop"] == {"tema": "koyu"}


def test_codex_ikinci_kez_dosyaya_dokunmaz(ev):
    tanit.tanit("chatgpt", ev)
    p = ev / ".codex" / "config.toml"
    once = p.read_bytes()
    assert tanit.tanit("chatgpt", ev)["durum"] == "zaten_tanitili"
    assert p.read_bytes() == once and not yedekler(p)


def test_codex_eski_yol_duzelir_kullanicinin_izinleri_kalir(ev):
    p = yaz(ev / ".codex" / "config.toml", (
        '[mcp_servers.hukuk]\ncommand = "C:\\\\eski\\\\hukuk-mcp.exe"  # eski\nstartup_timeout_sec = 90\nenabled = true\n\n'
        '[mcp_servers.hukuk.tools.ictihat_ara]\napproval_mode = "approve"\n\n[mcp_servers.sonraki]\ncommand = "x"\n'))
    assert tanit.tanit("chatgpt", ev)["durum"] == "guncellendi"
    v = tomllib.loads(p.read_text(encoding="utf-8"))["mcp_servers"]
    assert v["hukuk"]["command"] == KOMUT and v["hukuk"]["enabled"] is True
    assert v["hukuk"]["startup_timeout_sec"] == 90  # kullanicinin degeri
    assert v["hukuk"]["tools"]["ictihat_ara"]["approval_mode"] == "approve" and v["sonraki"] == {"command": "x"}


@pytest.mark.parametrize("icerik", [
    'model = "x\n[bozuk',  # okunamayan dosya
    'mcp_servers = { hukuk = { command = "eski" } }\n',  # satir ici tablo: metin ekleyerek degistirilemez
    'mcp_servers = { baska = { command = "x" } }\n',
])
def test_codex_guvenle_degistirilemeyen_dosyaya_dokunulmaz(ev, icerik):
    p = yaz(ev / ".codex" / "config.toml", icerik)
    s = tanit.tanit("chatgpt", ev)
    assert s["durum"] == "elle" and p.read_bytes().decode("utf-8") == icerik and not yedekler(p)
    assert "[mcp_servers.hukuk]" in s["eklenecek"] and str(p) in s["neden"]


def test_codex_bom_ve_codex_home(ev, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(ev / "baska"))
    p = yaz(ev / "baska" / "config.toml", '\ufeffmodel = "x"')  # son satirda satir sonu da yok
    assert tanit.tanit("chatgpt", ev)["durum"] == "tanitildi"
    ham = p.read_bytes()
    assert ham.startswith(b"\xef\xbb\xbf") and tomllib.loads(ham.decode("utf-8-sig"))["model"] == "x"


def test_codex_ilk_mesajda_araclar_hazir_olsun_diye_bekler(ev):
    """Olculdu (codex 0.180.0, 2026-12-26): varsayilan bekleme 1 sn, sunucu 2,3 sn'de acilir; uygulamanin acilisindaki ilk mesajda arac
    yoktu. required=true da cozer ama sunucu bozulursa hicbir sohbet acilmaz; o yuzden yazilmaz."""
    p = yaz(ev / ".codex" / "config.toml", '# not\nmodel = "x"\n[desktop]\ntema = "koyu"\n')
    tanit.tanit("chatgpt", ev)
    v = tomllib.loads(p.read_text(encoding="utf-8"))
    assert v["mcp_optional_startup_grace_ms"] >= 10_000 and v["model"] == "x" and v["desktop"] == {"tema": "koyu"}
    assert "required" not in v["mcp_servers"]["hukuk"]


@pytest.mark.parametrize("deger", [0, 500, 30000])
def test_codex_kullanicinin_bekleme_ayari_degismez(ev, deger):
    p = yaz(ev / ".codex" / "config.toml", f"mcp_optional_startup_grace_ms = {deger}\n")
    tanit.tanit("chatgpt", ev)
    assert tomllib.loads(p.read_text(encoding="utf-8"))["mcp_optional_startup_grace_ms"] == deger


def test_codex_eski_tanitim_bekleme_ayarini_da_alir(ev):
    tanit.tanit("chatgpt", ev)
    p = ev / ".codex" / "config.toml"
    satirlar = [s for s in p.read_text(encoding="utf-8").splitlines(True) if "grace_ms" not in s]
    p.write_text("".join(satirlar), encoding="utf-8")
    assert tanit.tanit("chatgpt", ev)["durum"] == "guncellendi"
    assert "grace_ms" in p.read_text(encoding="utf-8")


def test_codex_uzun_sonucu_ortasindan_kesmesin(ev):
    """Olculdu (2026-12-26): olay aramasinin on kararlik sonucu ~10.600 jeton, Codex'in siniri 10.000; tasan bolum ortadan siliniyordu."""
    tanit.tanit("chatgpt", ev)
    araclar = tomllib.loads((ev / ".codex/config.toml").read_text("utf-8"))["mcp_servers"]["hukuk"]["tools"]
    assert {"ictihat_onbellekte_ara", "ictihat_getir", "mevzuat_getir", "ictihat_ara_coklu"} <= set(araclar)
    assert all(a["output_token_limit"] >= 40_000 for a in araclar.values())


def test_codex_arac_ayari_varsa_yalniz_eksigi_eklenir(ev):
    p = yaz(ev / ".codex" / "config.toml", (
        '[mcp_servers.hukuk]\ncommand = "eski"\n\n[mcp_servers.hukuk.tools.ictihat_getir]\napproval_mode = "approve"\n\n'
        '[mcp_servers.hukuk.tools.mevzuat_getir]\noutput_token_limit = 5000\n\n[desktop]\ntema = "koyu"\n'))
    assert tanit.tanit("chatgpt", ev)["durum"] == "guncellendi"
    v = tomllib.loads(p.read_text("utf-8"))
    a = v["mcp_servers"]["hukuk"]["tools"]
    assert a["ictihat_getir"] == {"approval_mode": "approve", "output_token_limit": tanit.CIKTI_JETON}
    assert a["mevzuat_getir"] == {"output_token_limit": 5000} and v["desktop"] == {"tema": "koyu"}
    assert tanit.tanit("chatgpt", ev)["durum"] == "zaten_tanitili"


def test_uzun_cikti_araclari_gercek_arac_adlaridir():
    sozlesme = json.loads((tanit.Path(__file__).parents[1] / "docs/arac-sozlesmesi.json").read_text("utf-8"))
    assert all(f'"{ad}"' in json.dumps(sozlesme) for ad in tanit.UZUN_CIKTI)


# --- Antigravity ve Gemini CLI: JSON

@pytest.mark.parametrize("uygulama, yol", [("antigravity", ".gemini/config/mcp_config.json"), ("gemini-cli", ".gemini/settings.json")])
def test_json_ayarina_eklenir(ev, uygulama, yol):
    p = yaz(ev / yol, '{\n  "tema": "Koyu ğ",\n  "mcpServers": {"baska": {"command": "npx"}}\n}\n')
    assert tanit.tanit(uygulama, ev)["durum"] == "tanitildi"
    metin = p.read_text(encoding="utf-8")
    v = json.loads(metin)
    assert v["tema"] == "Koyu ğ" and "ğ" in metin and v["mcpServers"]["baska"] == {"command": "npx"}
    assert v["mcpServers"]["hukuk"]["command"] == KOMUT and len(yedekler(p)) == 1
    assert "trust" not in v["mcpServers"]["hukuk"]  # onay penceresi kullanicinin yerine kapatilmaz
    assert tanit.tanit(uygulama, ev)["durum"] == "zaten_tanitili" and len(yedekler(p)) == 1


def test_antigravity_sure_siniri_ve_bos_dosya(ev):
    p = yaz(ev / ".gemini/config/mcp_config.json", "")  # uygulama dosyayi bos acar
    assert tanit.tanit("antigravity", ev)["durum"] == "tanitildi"
    assert json.loads(p.read_text(encoding="utf-8"))["mcpServers"]["hukuk"]["timeoutSeconds"] >= 300  # varsayilan 180


@pytest.mark.parametrize("icerik", ['{ // not\n "a": 1 }', "[1]", '{"mcpServers": []}', '{"mcpServers": {"hukuk": 3}}'])
def test_json_guvenle_degistirilemeyen_dosyaya_dokunulmaz(ev, icerik):
    p = yaz(ev / ".gemini/settings.json", icerik)
    s = tanit.tanit("gemini-cli", ev)
    assert s["durum"] == "elle" and p.read_text(encoding="utf-8") == icerik and not yedekler(p) and "hukuk" in s["eklenecek"]


def test_kullanicinin_kapattigi_sunucu_acilmaz(ev):
    p = yaz(ev / ".gemini/config/mcp_config.json", json.dumps({"mcpServers": {"hukuk": {"command": "eski", "disabled": True}}}))
    s = tanit.tanit("antigravity", ev)
    v = json.loads(p.read_text(encoding="utf-8"))["mcpServers"]["hukuk"]
    assert v["disabled"] is True and v["command"] == KOMUT and s["kapali"] is True


def test_ozel_veri_klasoru_tanima_girer(ev, monkeypatch):
    """Codex sunucuya butun ortami vermez; baska klasordeki arsiv tanimda yazmazsa bulunmaz."""
    monkeypatch.setenv("HUKUK_VERISETI_DIR", r"D:\arsiv")
    for u in tanit.UYGULAMALAR:
        tanit.tanit(u, ev)
    assert tomllib.loads((ev / ".codex/config.toml").read_text("utf-8"))["mcp_servers"]["hukuk"]["env"] == {"HUKUK_VERISETI_DIR": r"D:\arsiv"}
    assert json.loads((ev / ".gemini/settings.json").read_text("utf-8"))["mcpServers"]["hukuk"]["env"] == {"HUKUK_VERISETI_DIR": r"D:\arsiv"}


# --- komut

def test_adsiz_cagri_yalniz_gosterir(ev, capsys):
    (ev / ".codex").mkdir()
    assert tanit.main([], ev) == 0
    cikti = capsys.readouterr().out
    assert "chatgpt" in cikti and "antigravity" in cikti and "gemini-cli" in cikti and "tanıtılmamış" in cikti
    assert not (ev / ".codex/config.toml").exists() and not (ev / ".gemini").exists()


def test_komut_sonucu_ve_yapimciyi_soyler(ev, capsys):
    assert tanit.main(["antigravity"], ev) == 0
    cikti = capsys.readouterr().out
    assert "Av.Bayram Can ÇAPAR" in cikti and "yeni" in cikti and str(ev / ".gemini") in cikti
    assert "11 araç" in cikti  # kurulumu yapan arac, sunucunun acildigini ayni sohbette gosterebilir


def test_sunucu_acilmiyorsa_kurulum_basarili_denmez(ev, capsys, monkeypatch):
    def bozuk():
        raise OSError("yok")
    monkeypatch.setattr(tanit, "dene", bozuk)
    assert tanit.main(["antigravity"], ev) == 1
    assert "AÇILMADI" in capsys.readouterr().out


def test_deneme_gercek_sunucuyu_acar(tmp_path, monkeypatch):
    monkeypatch.setenv("HUKUK_MCP_HOME", str(tmp_path))
    monkeypatch.setenv("HUKUK_VERISETI_DIR", str(tmp_path / "veriseti"))
    n, sn = tanit.dene()
    assert n == 11 and sn < 60


def test_iletiler_tek_uygulamayi_anmaz():
    """Program Claude, ChatGPT, Antigravity ve Gemini CLI'de calisir; kullaniciya giden ileti birinin adini vermez."""
    import ast
    for p in sorted(tanit.Path(tanit.__file__).parent.glob("*.py")):
        agac = ast.parse(p.read_text("utf-8"))
        belge = {id(d.body[0].value) for d in ast.walk(agac) if isinstance(d, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                 and d.body and isinstance(d.body[0], ast.Expr)}
        for d in ast.walk(agac):
            if isinstance(d, ast.Constant) and isinstance(d.value, str) and id(d) not in belge:
                assert "Claude" not in d.value, (p.name, d.lineno)


def test_elle_gereken_durumda_cikis_kodu_sifir_degildir(ev, capsys):
    yaz(ev / ".gemini/settings.json", "{ bozuk")
    assert tanit.main(["gemini-cli"], ev) == 1
    assert "mcpServers" in capsys.readouterr().out


def test_bilinmeyen_uygulama(ev, capsys):
    with pytest.raises(SystemExit):
        tanit.main(["bilinmeyen"], ev)


def test_komut_kurulu_programin_yanindadir():
    komut, args = tanit._komut()
    assert komut.lower().endswith(("hukuk-mcp.exe", "hukuk-mcp")) and args == [] or args == ["-m", "hukuk_mcp"]
