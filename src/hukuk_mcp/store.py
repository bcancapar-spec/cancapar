"""SQLite onbellek + FTS5 + teyit defteri (ledger).

Ilkeler:
- Karar metni documentId ile degismez -> kalici onbellek.
- Ham bayt (HTML/PDF) sikistirilip saklanir; hash ham bayttan hesaplanir (upstream'in ne dondurdugunun kaniti).
- Defter (ledger) yalniz-ekleme: guncelleme/silme yok.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from .errors import SchemaTooNew
from .kayit_dosyasi import ac_ya_da_yenile, kenardakiler
from .normalize import ascii_katla, fold_with_map, parse_date

SCHEMA_VERSION = 3  # 2: mevzuat tablolari (S12); 3: icerksiz FTS5 (S11). Eski dosya ilk acilista yerinde yukselir


def fts_fold(s: str) -> str:
    """FTS icin ANDIRICI (recall odakli) katlama: TR buyuk/kucuk harf + i/ı/İ/I -> i. Diger diyakritikler korunur.

    FTS yalniz ADAY bulur; kesinlik ictihat_icinde_ara / ictihat_dogrula'nin kendi (daha sikı) katlamasiyla saglanir.
    """
    return fold_with_map(s, "full")[0].replace("ı", "i")

_DDL = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS decision_meta(
  doc_id TEXT PRIMARY KEY, item_type TEXT, birim_adi TEXT, birim_kodu TEXT,
  esas_no TEXT, karar_no TEXT, karar_tarihi TEXT, karar_tarihi_str TEXT,
  karar_turu TEXT, kesinlesme TEXT, seen_at TEXT);
CREATE INDEX IF NOT EXISTS ix_meta_no ON decision_meta(birim_kodu, esas_no, karar_no);
CREATE TABLE IF NOT EXISTS decision_doc(
  doc_id TEXT PRIMARY KEY, mime TEXT, markdown TEXT, raw_z BLOB,
  raw_sha256 TEXT, md_sha256 TEXT, fetched_at TEXT, source_url TEXT);
CREATE TABLE IF NOT EXISTS search_cache(key TEXT PRIMARY KEY, response TEXT, fetched_at REAL);
CREATE TABLE IF NOT EXISTS ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, action TEXT, kind TEXT,
  ref TEXT, source_url TEXT, sha256 TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_ledger_ref ON ledger(ref);
CREATE TABLE IF NOT EXISTS mevzuat_katalog(
  mevzuat_id TEXT PRIMARY KEY, mevzuat_no TEXT, ad TEXT, ad_katli TEXT, tur TEXT, mukerrer INTEGER,
  rg_tarihi TEXT, rg_tarihi_iso TEXT, rg_sayisi TEXT, tertip TEXT, guncelleme TEXT, goruldu TEXT);
CREATE INDEX IF NOT EXISTS ix_mk_no ON mevzuat_katalog(mevzuat_no);
CREATE TABLE IF NOT EXISTS mevzuat_katalog_durum(tur TEXT PRIMARY KEY, toplam INTEGER, tamam INTEGER, guncelleme TEXT);
CREATE TABLE IF NOT EXISTS mevzuat_doc(
  id INTEGER PRIMARY KEY AUTOINCREMENT, mevzuat_id TEXT NOT NULL, raw_z BLOB NOT NULL, raw_sha256 TEXT NOT NULL,
  kodlama TEXT, ilk_gozlem TEXT NOT NULL, son_gozlem TEXT NOT NULL, gozlem_no INTEGER NOT NULL,
  UNIQUE(mevzuat_id, raw_sha256));
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_hex(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@dataclass
class StoredDoc:
    doc_id: str
    mime: str
    markdown: str
    raw_sha256: str
    md_sha256: str
    fetched_at: str
    source_url: str


def secure_permissions(home: Path) -> dict:
    """Veri dizinini yalniz sahibine ac: dizin 0700, sqlite dosyalari 0600 (POSIX).

    Windows'ta POSIX izinleri yoktur; ACL'e otomatik dokunulmaz (kullanici sistemi), durum `kaynak_durumu`'nda bildirilir.
    """
    home = Path(home)
    if os.name != "posix":
        return {"durum": "uygulanamadi",
                "sebep": "Windows: POSIX izinleri yok, ACL otomatik degistirilmez. Dizine yalniz kendi kullaniciniz erissin (icacls komutu: README, 'Veri dizini ve izinler'); disk sifrelemesi (BitLocker) onerilir."}
    try:
        os.chmod(home, 0o700)
        for f in home.iterdir():
            if f.is_file() and ".sqlite3" in f.name:
                os.chmod(f, 0o600)
        return {"durum": "uygulandi", "dizin": "0700", "dosya": "0600"}
    except OSError as e:
        return {"durum": "uygulanamadi", "sebep": f"izin verilemedi ({type(e).__name__})"}


_FTS_TOKEN = "tokenize='unicode61 remove_diacritics 0'"


class Store:
    # S11 (kullanici karari 2026-12-19): uclu saklama, FTS5 dis icerikli. Dizin metnin ikinci kopyasini tutmaz;
    # FTS rowid'i decision_fts_kimlik.no'dur (acik INTEGER PRIMARY KEY: VACUUM'da degismez; decision_doc.rowid degisebilir).
    ICERIKSIZ_DENE = True
    kenara_konan: list[str] = []  # bozuk bulunup adi degistirilen eski kayit dosyalari

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            self._ac()
        except BaseException:
            self._db.close()  # acik kalan baglanti Windows'ta bozuk dosyanin kenara konmasini engeller
            raise

    @classmethod
    def ac(cls, path: Path | str) -> "Store":
        """Sunucunun acilisi: dosya bozuksa kenara konur ve bos dosyayla devam edilir; kaynak_durumu bunu soyler."""
        yol = Path(path)
        s, ad = ac_ya_da_yenile(yol, lambda: cls(yol))
        if ad:
            s.ledger_add(action="kayit_dosyasi_yenilendi", kind="sunucu", ref=ad)
        s.kenara_konan = kenardakiler(yol)
        return s

    def _ac(self) -> None:
        with self._lock:
            self._check_schema()  # once: daha yeni semali dosyaya tek bayt yazilmadan reddet
            self._db.execute("PRAGMA busy_timeout=5000")
            if self.path != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(_DDL)
            self._db.execute("INSERT INTO meta(key,value) VALUES('schema_version',?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(SCHEMA_VERSION),))
            self._db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            self.fts = self._init_fts()
            self._karar_gunlerini_duzelt()
            # Defter alinti metnini tutmaz (kullanici karari 2026-12-19): eski surumlerin yazdigi alan silinir.
            self._db.execute("UPDATE ledger SET detail=json_remove(detail, '$.alinti_ilk80') "
                             "WHERE detail LIKE '%alinti_ilk80%' AND json_valid(detail)")
            self._db.commit()
        self.izinler = secure_permissions(Path(self.path).parent) if self.path != ":memory:" else {"durum": "bellek"}

    def _karar_gunlerini_duzelt(self) -> None:
        """Her acilista, tek UPDATE: 2026-12-21 oncesi kod karar_tarihi'ni UTC damgasinin gun kismindan yaziyordu (bir gun
        erken). Eski surumle calisan baska bir surec (Desktop, yeniden baslatilmadan) hala oyle yazabilir; bu yuzden bayrakla
        bir kez degil her acilista calisir. Kaynagin GG.AA.YYYY gun metni olan satir ondan duzeltilir; olmayana dokunulmaz."""
        self._db.execute(
            "UPDATE decision_meta SET karar_tarihi = substr(karar_tarihi_str,7,4)||'-'||substr(karar_tarihi_str,4,2)||'-'||"
            "substr(karar_tarihi_str,1,2) WHERE karar_tarihi_str GLOB '[0-3][0-9].[01][0-9].[12][0-9][0-9][0-9]' AND "
            "karar_tarihi IS NOT substr(karar_tarihi_str,7,4)||'-'||substr(karar_tarihi_str,4,2)||'-'||substr(karar_tarihi_str,1,2)")

    def _check_schema(self) -> None:
        uv = int(self._db.execute("PRAGMA user_version").fetchone()[0])
        legacy = 0
        try:
            r = self._db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            legacy = int(r[0]) if r and str(r[0]).isdigit() else 0
        except sqlite3.OperationalError:
            pass  # meta tablosu yok: yeni dosya
        if max(uv, legacy) > SCHEMA_VERSION:
            self._db.close()
            raise SchemaTooNew(
                f"Veritabani sema surumu {max(uv, legacy)}, bu sunucu {SCHEMA_VERSION} bekliyor. Dosya acilmadi ve degistirilmedi; "
                "sunucuyu guncelleyin ya da HUKUK_MCP_HOME ile baska dizin verin.")

    # ------------------------------------------------------------------ FTS
    def _init_fts(self) -> bool:
        self.fts_bicimi: Optional[str] = None
        try:
            sutunlar = [r[1] for r in self._db.execute("PRAGMA table_info(decision_fts)").fetchall()]
            if not sutunlar:
                if self.ICERIKSIZ_DENE and self._icerksiz_kur("decision_fts"):
                    self.fts_bicimi = "icerksiz"
                else:
                    self._metinli_kur()
                    self.fts_bicimi = "metinli"
            elif "doc_id" in sutunlar:  # v2 bicimi: metni de saklayan dizin
                self.fts_bicimi = "icerksiz" if self.ICERIKSIZ_DENE and self._icerksize_donustur() else "metinli"
            else:
                self.fts_bicimi = "icerksiz"
            return True
        except sqlite3.OperationalError:
            return False  # FTS5 yok: LIKE ile yedek

    def _metinli_kur(self) -> None:
        self._db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS decision_fts USING fts5(doc_id UNINDEXED, markdown, {_FTS_TOKEN})")

    def _icerksiz_kur(self, ad: str) -> bool:
        try:
            self._db.execute(f"CREATE VIRTUAL TABLE {ad} USING fts5(markdown, content='', contentless_delete=1, {_FTS_TOKEN})")
        except sqlite3.OperationalError:
            return False  # eski SQLite (contentless_delete 3.43+): metinli dizinle devam
        self._db.execute("CREATE TABLE IF NOT EXISTS decision_fts_kimlik(no INTEGER PRIMARY KEY, doc_id TEXT NOT NULL UNIQUE)")
        return True

    def _icerksize_donustur(self) -> bool:
        """v2 metinli dizini icerksiz dizine cevirir; metin decision_doc'tan yeniden katlanir. Tek islem."""
        self._db.execute("DROP TABLE IF EXISTS decision_fts_yeni")
        if not self._icerksiz_kur("decision_fts_yeni"):
            return False
        for (did, md) in self._db.execute("SELECT doc_id, markdown FROM decision_doc ORDER BY doc_id").fetchall():
            no = self._kimlik_no(did)
            self._db.execute("INSERT INTO decision_fts_yeni(rowid, markdown) VALUES(?,?)", (no, fts_fold(md or "")))
        self._db.execute("DROP TABLE decision_fts")
        self._db.execute("ALTER TABLE decision_fts_yeni RENAME TO decision_fts")
        self._db.commit()
        if self.path != ":memory:":
            self._db.execute("VACUUM")  # eski dizinin metin kopyasinin yerini geri ver
        return True

    def _kimlik_no(self, doc_id: str) -> int:
        self._db.execute("INSERT OR IGNORE INTO decision_fts_kimlik(doc_id) VALUES(?)", (doc_id,))
        return int(self._db.execute("SELECT no FROM decision_fts_kimlik WHERE doc_id=?", (doc_id,)).fetchone()[0])

    @staticmethod
    def _fts_query(q: str) -> str:
        """Kullanici sorgusunu guvenli FTS5 ifadesine cevirir: "tirnakli ifade" korunur, kalanlar AND. Son sozcuk ek almis olabilir
        ("tahliye taahhüdü" -> taahhüdüne): dort harften uzun sozcukte onek aranir; sayida ve kisa sozcukte aranmaz."""
        parts: list[str] = []
        for m in re.finditer(r'"([^"]+)"|(\S+)', q):
            tok = fts_fold((m.group(1) or m.group(2)).replace('"', " ")).strip()
            if tok:
                son = re.search(r"[^\W\d_]*$", tok)[0]
                parts.append('"' + tok + '"' + (" *" if len(son) >= 4 else ""))
        return " AND ".join(parts)

    # ------------------------------------------------------------------ meta
    def upsert_meta(self, *, doc_id: str, item_type: str, birim_adi: str, birim_kodu: str | None,
                    esas_no: str, karar_no: str, karar_tarihi: str | None, karar_tarihi_str: str,
                    karar_turu: str | None, kesinlesme: str | None) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO decision_meta VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(doc_id) DO UPDATE SET item_type=excluded.item_type, birim_adi=excluded.birim_adi, "
                "birim_kodu=excluded.birim_kodu, esas_no=excluded.esas_no, karar_no=excluded.karar_no, "
                "karar_tarihi=excluded.karar_tarihi, karar_tarihi_str=excluded.karar_tarihi_str, "
                "karar_turu=excluded.karar_turu, kesinlesme=excluded.kesinlesme, seen_at=excluded.seen_at",
                (doc_id, item_type, birim_adi, birim_kodu, esas_no, karar_no, karar_tarihi,
                 karar_tarihi_str, karar_turu, kesinlesme, now_iso()),
            )
            self._db.commit()

    def get_meta(self, doc_id: str) -> Optional[dict]:
        with self._lock:
            r = self._db.execute("SELECT * FROM decision_meta WHERE doc_id=?", (doc_id,)).fetchone()
        return dict(r) if r else None

    def find_meta(self, birim_kodu: str | None, esas_no: str | None, karar_no: str | None) -> list[dict]:
        """Onbellekteki kunyelerde ara (no'lar katlanmis karsilastirilir)."""
        from .normalize import esas_uyumu, no_equal

        with self._lock:
            if birim_kodu:
                rows = self._db.execute("SELECT * FROM decision_meta WHERE birim_kodu=?", (birim_kodu,)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM decision_meta").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            if esas_no and esas_uyumu(esas_no, d["esas_no"], d["birim_kodu"]) is False:
                continue
            if karar_no and not no_equal(d["karar_no"], karar_no):
                continue
            out.append(d)
        return out

    # ------------------------------------------------------------------ doc
    def get_doc(self, doc_id: str) -> Optional[StoredDoc]:
        with self._lock:
            r = self._db.execute("SELECT * FROM decision_doc WHERE doc_id=?", (doc_id,)).fetchone()
        if not r or not self._saglam("ictihat", doc_id, r["markdown"].encode("utf-8"), r["md_sha256"]):
            return None
        return StoredDoc(r["doc_id"], r["mime"], r["markdown"], r["raw_sha256"], r["md_sha256"], r["fetched_at"], r["source_url"])

    def _saglam(self, tur: str, ref: str, icerik: bytes, beklenen: str) -> bool:
        """Saklanan metin kendi ozetini tutuyor mu. Tutmuyorsa kullanilmaz (yok sayilir, resmi site yeniden okunur) ve deftere yazilir:
        kanitta yazan SHA-256, sinanan metnin ozeti olmak zorundadir."""
        if (bulunan := sha256_hex(icerik)) == beklenen:
            return True
        self.ledger_add(action="ozet_uyusmazligi", kind=tur, ref=ref, sha256=beklenen, detail={"bulunan": bulunan})
        return False

    def put_doc(self, doc_id: str, mime: str, raw: bytes, markdown: str, source_url: str) -> StoredDoc:
        raw_sha = sha256_hex(raw)
        md_sha = sha256_hex(markdown.encode("utf-8"))
        ts = now_iso()
        with self._lock:
            self._db.execute(
                "INSERT INTO decision_doc VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(doc_id) DO UPDATE SET mime=excluded.mime, markdown=excluded.markdown, raw_z=excluded.raw_z, "
                "raw_sha256=excluded.raw_sha256, md_sha256=excluded.md_sha256, fetched_at=excluded.fetched_at, source_url=excluded.source_url",
                (doc_id, mime, markdown, zlib.compress(raw, 6), raw_sha, md_sha, ts, source_url),
            )
            if self.fts and self.fts_bicimi == "icerksiz":
                no = self._kimlik_no(doc_id)
                self._db.execute("DELETE FROM decision_fts WHERE rowid=?", (no,))
                self._db.execute("INSERT INTO decision_fts(rowid, markdown) VALUES(?,?)", (no, fts_fold(markdown)))
            elif self.fts:
                self._db.execute("DELETE FROM decision_fts WHERE doc_id=?", (doc_id,))
                self._db.execute("INSERT INTO decision_fts(doc_id, markdown) VALUES(?,?)", (doc_id, fts_fold(markdown)))
            self._db.commit()
        return StoredDoc(doc_id, mime, markdown, raw_sha, md_sha, ts, source_url)

    def get_raw(self, doc_id: str) -> Optional[bytes]:
        with self._lock:
            r = self._db.execute("SELECT raw_z FROM decision_doc WHERE doc_id=?", (doc_id,)).fetchone()
        return zlib.decompress(r["raw_z"]) if r and r["raw_z"] else None

    def fts_search(self, query: str, limit: int = 10) -> list[dict]:
        limit = max(1, min(int(limit), 50))
        with self._lock:
            if self.fts:
                q = self._fts_query(query)
                if not q:
                    return []
                if self.fts_bicimi == "icerksiz":
                    ids = [r[0] for r in self._db.execute(
                        "SELECT k.doc_id FROM (SELECT rowid AS no, rank FROM decision_fts WHERE decision_fts MATCH ? "
                        "ORDER BY rank LIMIT ?) f JOIN decision_fts_kimlik k ON k.no = f.no "
                        "JOIN decision_doc d ON d.doc_id = k.doc_id ORDER BY f.rank", (q, limit)).fetchall()]
                else:
                    ids = [r["doc_id"] for r in self._db.execute(
                        "SELECT doc_id FROM decision_fts WHERE decision_fts MATCH ? ORDER BY rank LIMIT ?", (q, limit)).fetchall()]
            else:
                like = "%" + query.replace("%", "").strip() + "%"
                ids = [r["doc_id"] for r in self._db.execute(
                    "SELECT doc_id FROM decision_doc WHERE markdown LIKE ? LIMIT ?", (like, limit)).fetchall()]
            first = re.search(r'"([^"]+)"|(\S+)', query)
            needle = fts_fold((first.group(1) or first.group(2)) if first else query)
            out = []
            for did in ids:
                md = self._db.execute("SELECT markdown FROM decision_doc WHERE doc_id=?", (did,)).fetchone()["markdown"]
                ft, tmap = fold_with_map(md, "full")
                ft = ft.replace("ı", "i")
                i = ft.find(needle)
                if i >= 0:
                    a, b = tmap[i], tmap[min(i + len(needle), len(tmap)) - 1] + 1
                    parca = ("... " if a > 80 else "") + md[max(0, a - 80): b + 160].replace("\n", " ") + " ..."
                else:
                    parca = md[:200].replace("\n", " ")
                out.append({"doc_id": did, "parca": parca})
            return out

    # ------------------------------------------------------------------ search cache
    def get_search(self, key: str, ttl_s: int) -> Optional[dict]:
        with self._lock:
            r = self._db.execute("SELECT response, fetched_at FROM search_cache WHERE key=?", (key,)).fetchone()
        if not r or (time.time() - r["fetched_at"]) > ttl_s:
            return None
        return json.loads(r["response"])

    def put_search(self, key: str, response: dict) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO search_cache VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET response=excluded.response, fetched_at=excluded.fetched_at",
                (key, json.dumps(response, ensure_ascii=False), time.time()),
            )
            self._db.commit()

    # ------------------------------------------------------------------ ledger (yalniz ekleme)
    def ledger_add(self, *, action: str, kind: str, ref: str, source_url: str = "", sha256: str = "", detail: Any = None) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO ledger(ts,action,kind,ref,source_url,sha256,detail) VALUES(?,?,?,?,?,?,?)",
                (now_iso(), action, kind, ref, source_url, sha256, json.dumps(detail, ensure_ascii=False) if detail is not None else ""),
            )
            self._db.commit()
            return int(cur.lastrowid)

    def ledger_list(self, ref: str = "", limit: int = 20) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with self._lock:
            if ref:
                rows = self._db.execute("SELECT * FROM ledger WHERE ref=? ORDER BY id DESC LIMIT ?", (ref, limit)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM ledger ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            if d.get("detail"):
                try:
                    d["detail"] = json.loads(d["detail"])
                except ValueError:
                    pass
            out.append(d)
        return out

    # ------------------------------------------------------------------ mevzuat (S12)
    def mevzuat_katalog_yaz(self, tur: str, kayitlar: list, *, toplam: int, tamam: bool) -> int:
        """Katalog satirlarini ekler/gunceller (silmez). `tamam`: bu tur icin tum sayfalar alindi mi."""
        simdi = now_iso()
        with self._lock:
            self._katalog_satirlari_yaz(kayitlar, simdi)
            self._db.execute(
                "INSERT INTO mevzuat_katalog_durum VALUES(?,?,?,?) ON CONFLICT(tur) DO UPDATE SET toplam=excluded.toplam, "
                "tamam=excluded.tamam, guncelleme=excluded.guncelleme", (tur, int(toplam), int(bool(tamam)), simdi))
            self._db.commit()
        return len(kayitlar)

    def mevzuat_kayit_ekle(self, kayitlar: list) -> int:
        """Sitede tek tek bulunan kayitlar: sonraki sorguda yerelden cozulur. Tur durumu yazilmaz; o turun listesi tam degildir."""
        with self._lock:
            self._katalog_satirlari_yaz(kayitlar, now_iso())
            self._db.commit()
        return len(kayitlar)

    def _katalog_satirlari_yaz(self, kayitlar: list, simdi: str) -> None:
        for k in kayitlar:
            rg = parse_date(k.rg_tarihi)
            self._db.execute(
                "INSERT INTO mevzuat_katalog VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(mevzuat_id) DO UPDATE SET "
                "mevzuat_no=excluded.mevzuat_no, ad=excluded.ad, ad_katli=excluded.ad_katli, tur=excluded.tur, "
                "mukerrer=excluded.mukerrer, rg_tarihi=excluded.rg_tarihi, rg_tarihi_iso=excluded.rg_tarihi_iso, "
                "rg_sayisi=excluded.rg_sayisi, tertip=excluded.tertip, guncelleme=excluded.guncelleme, goruldu=excluded.goruldu",
                (k.mevzuat_id, k.no, k.ad, ascii_katla(k.ad), k.tur, int(k.mukerrer), k.rg_tarihi,
                 rg.isoformat() if rg else None, k.rg_sayisi, k.tertip, k.guncelleme, simdi))

    def mevzuat_listesi_yukle(self, durum: list[dict], kayitlar: list[dict]) -> int:
        """Programla gelen resmi liste (yerlesik.py). Var olan kayit ve tur durumu degismez; alinma tarihi listenin kendisinindir."""
        with self._lock:
            once = self._db.total_changes
            for k in kayitlar:
                rg = parse_date(k["rg_tarihi"])
                self._db.execute("INSERT OR IGNORE INTO mevzuat_katalog VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                    k["mevzuat_id"], k["mevzuat_no"], k["ad"], ascii_katla(k["ad"]), k["tur"], k["mukerrer"], k["rg_tarihi"],
                    rg.isoformat() if rg else None, k["rg_sayisi"], k["tertip"], k["guncelleme"], k["goruldu"]))
            yazilan = self._db.total_changes - once
            for d in durum:
                self._db.execute("INSERT OR IGNORE INTO mevzuat_katalog_durum VALUES(?,?,1,?)", (d["tur"], d["toplam"], d["guncelleme"]))
            self._db.commit()
        return yazilan

    @staticmethod
    def _katalog_satiri(r: sqlite3.Row) -> dict:
        return {"mevzuat_id": r["mevzuat_id"], "mevzuat_no": r["mevzuat_no"], "ad": r["ad"], "tur": r["tur"],
                "mukerrer": bool(r["mukerrer"]), "rg_tarihi": r["rg_tarihi"], "rg_sayisi": r["rg_sayisi"],
                "tertip": r["tertip"]}

    def mevzuat_katalog_ara(self, sorgu: str, tur: str = "", limit: int = 20) -> list[dict]:
        """Adda aday arama: katlanmis her kelime addaki bir kelimenin BASINDA gecmeli (VE; ek almis bicim de eslesir).

        Sira: tam kelime eslesmesi cok olan, sonra kisa (ozgul) ad, esit adda buyuk numara. RG tarihine gore siralanmaz:
        kaynakta 182 KANUN kaydinda tarih bos (TBK, TCK, 4857 dahil) ve sona dusuyordu (canli katalog 2026-12-19)."""
        kelimeler = [w for w in re.findall(r"\w+", ascii_katla(sorgu)) if w]
        if not kelimeler:
            return []
        kosul = " AND ".join(["ad_katli LIKE ? ESCAPE '\\'"] * len(kelimeler))
        args: list[Any] = ["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for w in kelimeler]
        if tur:
            kosul += " AND tur=?"
            args.append(tur)
        with self._lock:
            rows = self._db.execute(f"SELECT * FROM mevzuat_katalog WHERE {kosul}", args).fetchall()
        adaylar = []
        for r in rows:  # LIKE kaba suzgec; kelime basi kosulu ve siralama burada
            ad_kelimeleri = re.findall(r"\w+", r["ad_katli"] or "")
            if not all(any(a.startswith(w) for a in ad_kelimeleri) for w in kelimeler):
                continue
            tam = sum(1 for w in kelimeler if w in ad_kelimeleri)
            no = int(r["mevzuat_no"]) if str(r["mevzuat_no"] or "").isdigit() else 0
            adaylar.append(((-tam, len(r["ad_katli"] or ""), -no, r["mevzuat_id"]), r))
        adaylar.sort(key=lambda x: x[0])
        return [self._katalog_satiri(r) for _, r in adaylar[:max(1, min(int(limit), 100))]]

    def mevzuat_adlari(self, turler) -> list[tuple[str, str]]:
        """(mevzuat_id, katlanmis ad): ek ve sira farkini esneten arama icin (mevzuat_arama.uyanlar)."""
        turler = list(turler)
        with self._lock:
            return [(r[0], r[1] or "") for r in self._db.execute(
                f"SELECT mevzuat_id, ad_katli FROM mevzuat_katalog WHERE tur IN ({','.join('?' * len(turler))})", turler)]

    def mevzuat_no_bul(self, no: str, tur: str = "") -> list[dict]:
        with self._lock:
            if tur:
                rows = self._db.execute("SELECT * FROM mevzuat_katalog WHERE mevzuat_no=? AND tur=? ORDER BY mevzuat_id",
                                        (str(no), tur)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM mevzuat_katalog WHERE mevzuat_no=? ORDER BY mevzuat_id", (str(no),)).fetchall()
        return [self._katalog_satiri(r) for r in rows]

    def mevzuat_katalog_kaydi(self, mevzuat_id: str) -> Optional[dict]:
        with self._lock:
            r = self._db.execute("SELECT * FROM mevzuat_katalog WHERE mevzuat_id=?", (mevzuat_id,)).fetchone()
        return self._katalog_satiri(r) if r else None

    def mevzuat_katalog_durumlari(self) -> list[dict]:
        """Listesi alinmis (tam ya da yarim) her tur; KANUN once, sonra ada gore. Sitede tek tek bulunan kayitlar liste sayilmaz."""
        with self._lock:
            turler = {r[0] for r in self._db.execute("SELECT tur FROM mevzuat_katalog_durum")}
        return [self.mevzuat_katalog_durum(t) for t in sorted(turler, key=lambda t: (t != "KANUN", t))]

    def mevzuat_katalog_durum(self, tur: str) -> dict:
        with self._lock:
            n = self._db.execute("SELECT COUNT(*) FROM mevzuat_katalog WHERE tur=?", (tur,)).fetchone()[0]
            d = self._db.execute("SELECT * FROM mevzuat_katalog_durum WHERE tur=?", (tur,)).fetchone()
        return {"tur": tur, "kayit": int(n), "toplam": int(d["toplam"]) if d else None, "tamam": bool(d["tamam"]) if d else False,
                "guncelleme": d["guncelleme"] if d else None}

    def mevzuat_doc_kaydet(self, mevzuat_id: str, raw: bytes, kodlama: str) -> dict:
        """15.1: ham bayt saklanir; raw_sha256 degisince YENI surum satiri, eski silinmez. ilk_gozlem hukuki yururluk degildir."""
        h, simdi = sha256_hex(raw), now_iso()
        with self._lock:
            no = self._db.execute("SELECT COALESCE(MAX(gozlem_no), 0) + 1 FROM mevzuat_doc").fetchone()[0]
            var = self._db.execute("SELECT ilk_gozlem FROM mevzuat_doc WHERE mevzuat_id=? AND raw_sha256=?", (mevzuat_id, h)).fetchone()
            if var:
                self._db.execute("UPDATE mevzuat_doc SET son_gozlem=?, gozlem_no=?, raw_z=? WHERE mevzuat_id=? AND raw_sha256=?",
                                 (simdi, no, zlib.compress(raw, 6), mevzuat_id, h))
                ilk = var["ilk_gozlem"]
            else:
                self._db.execute("INSERT INTO mevzuat_doc(mevzuat_id, raw_z, raw_sha256, kodlama, ilk_gozlem, son_gozlem, gozlem_no) "
                                 "VALUES(?,?,?,?,?,?,?)", (mevzuat_id, zlib.compress(raw, 6), h, kodlama, simdi, simdi, no))
                ilk = simdi
            self._db.commit()
        return {"mevzuat_id": mevzuat_id, "raw_sha256": h, "yeni_surum": not var, "ilk_gozlem": ilk, "son_gozlem": simdi}

    def mevzuat_doc_son(self, mevzuat_id: str) -> Optional[dict]:
        with self._lock:
            r = self._db.execute("SELECT * FROM mevzuat_doc WHERE mevzuat_id=? ORDER BY gozlem_no DESC LIMIT 1", (mevzuat_id,)).fetchone()
        if not r:
            return None
        try:
            raw = zlib.decompress(r["raw_z"])
        except zlib.error:
            raw = b""
        if not self._saglam("mevzuat", f"mevzuat:{mevzuat_id}", raw, r["raw_sha256"]):
            return None
        return {"mevzuat_id": mevzuat_id, "raw": raw, "raw_sha256": r["raw_sha256"], "kodlama": r["kodlama"],
                "ilk_gozlem": r["ilk_gozlem"], "son_gozlem": r["son_gozlem"]}

    def mevzuat_doc_ozetleri(self) -> list[tuple[str, str]]:
        """Her mevzuatin en son gozlenen belgesi: (mevzuat_id, raw_sha256). Ham metin okunmaz."""
        with self._lock:
            return [(r[0], r[1]) for r in self._db.execute(
                "SELECT mevzuat_id, raw_sha256 FROM mevzuat_doc d WHERE gozlem_no=(SELECT MAX(gozlem_no) FROM mevzuat_doc "
                "WHERE mevzuat_id=d.mevzuat_id) ORDER BY mevzuat_id")]

    def mevzuat_surum_sayisi(self, mevzuat_id: str) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM mevzuat_doc WHERE mevzuat_id=?", (mevzuat_id,)).fetchone()[0])

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict:
        with self._lock:
            c = lambda t: self._db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
            size = Path(self.path).stat().st_size / 1e6 if self.path != ":memory:" and Path(self.path).exists() else 0.0
            return {
                "yol": self.path,
                "belge": c("decision_doc"),
                "kunye": c("decision_meta"),
                "arama_onbellegi": c("search_cache"),
                "defter_kaydi": c("ledger"),
                "fts5": self.fts,
                "fts_bicimi": self.fts_bicimi,
                "boyut_mb": round(size, 2),
                "sema_surumu": SCHEMA_VERSION,
                "izinler": self.izinler,
            }

    def close(self) -> None:
        with self._lock:
            self._db.close()
