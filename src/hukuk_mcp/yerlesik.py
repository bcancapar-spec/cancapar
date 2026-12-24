"""Programla gelen veriler: resmi mevzuat listesi (numara, ad, tur, RG) ve arsiv kararlarini resmi siteye baglayan karsilastirma.

Liste olmadan "TBK 344" cozulemez; yeni kurulan bilgisayar resmi siteye yaklasik 60 istek atmak zorunda kalirdi. Karsilastirma
olmadan arsivden cikan kararin resmi baglantisi verilmez (TASARIM 17.1 kural 3); rapor ayni sabit commit icindir, her bilgisayarda
gecerlidir. Ikisi de yalniz yoksa yazilir: kullanicinin sonradan aldigi liste ve kendi karsilastirmasi ezilmez.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .config import Settings
from .store import Store

LISTE = Path(__file__).with_name("mevzuat_listesi.json")
KARSILASTIRMA = Path(__file__).with_name("kopru_raporu.json")


def yerlestir(ayar: Settings, store: Store) -> int:
    """Eksik olanlari yerine koyar; yazilan liste satiri sayisini doner."""
    if not ayar.kopru_path.exists():
        gecici = ayar.kopru_path.with_name(f"{ayar.kopru_path.name}.{os.getpid()}.tmp")
        gecici.write_bytes(KARSILASTIRMA.read_bytes())
        os.replace(gecici, ayar.kopru_path)
    var = {d["tur"] for d in store.mevzuat_katalog_durumlari()}
    v = json.loads(LISTE.read_text(encoding="utf-8"))
    durum = [d for d in v["durum"] if d["tur"] not in var]
    if not durum:
        return 0
    turler = {d["tur"] for d in durum} | ({"MULGA_KHK", "MULGA_CBK"} if "MULGA" not in var else set())  # MULGA listesi uc turu birden tasir
    return store.mevzuat_listesi_yukle(durum, [dict(zip(v["alanlar"], k)) for k in v["kayitlar"] if k[v["alanlar"].index("tur")] in turler])
