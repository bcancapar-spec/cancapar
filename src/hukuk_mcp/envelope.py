"""Hata zarfi: kodlar, koda ozgu zorunlu alanlar ve degismezler (TASARIM 5, 15.3).

Degismezler (testle zorlanir):
1. Hata cevabinda sonuc alani yoktur; mesaj islemin tamamlanmadigini ve bunun "sonuc yok" anlamina gelmedigini soyler.
2. Her hata kodunun zorunlu alanlari vardir (ERROR_FIELDS).
3. `bulunamadi` ayri koddur; upstream hatasiyla karismaz.
4. Hata mesaji kullanici girdisini yankilamaz.
5. Hata ve veri ayni cevapta bulunmaz.
"""
from __future__ import annotations

from typing import Any

EK_CUMLE = "Islem tamamlanamadi; bu 'sonuc yok' anlamina gelmez."
EK_BULUNAMADI = ("Bu sonuc kararin yoklugunu kanitlamaz: kaynak, var olan kararlar icin de 404 donebiliyor (olcum 2026-12-19, "
                 "belge servisi arizasi). Kimlik ictihat_ara sonucundan geldiyse sonra tekrar deneyin.")
EK_BULUNAMADI_MEVZUAT = "Bu sonuc mevzuatin yoklugunu kanitlamaz."

ERROR_FIELDS: dict[str, tuple[str, ...]] = {
    "gecersiz_girdi": ("alanlar",),
    "rate_limit": ("retry_after_sn", "kaynak"),
    "upstream": ("gecici",),
    "donusturme": (),
    "beklenmeyen": ("tur",),
    "kaynak_durduruldu": ("tur", "bekleme_sn"),
    "kaynak_degismis": ("gecici",),
    "kisisel_veri_reddedildi": ("turler",),
    "bulunamadi": ("kaynak",),
    "kaynak_kapali": ("kaynak", "sebep"),
}

# Basarili cevaplarin veri alanlari: hata cevabinda bulunamaz.
RESULT_KEYS = frozenset({
    "sonuclar", "metin", "eslesmeler", "kayitlar", "sonuc", "toplam", "toplam_eslesme", "sonuc_sayisi",
    "kayit_sayisi", "adaylar", "baglam", "veritabani", "kunye", "sha256", "kanit",
})

# Yapisal uyari kodlari (serbest metin `notlar`'in makine okunur karsiligi; 15.3).
UYARI_KODLARI: tuple[str, ...] = (
    "filtre_istemci_tarafi",      # suzgec upstream'e guvenilmeden yerelde uygulandi (yalniz taranan sayfalar)
    "filtre_sorgudan_turetildi",  # aday kunyeden turetilen sorguyla bulunup yerelde suzuldu (dogrula kunye yolu)
    "istenmeyen_tur",             # upstream istenmeyen mahkeme turu dondurdu
    "kismi_sonuc",                # bir sayfa alinamadi; kismi sonuc
    "kunye_tekillestirildi",      # ayni kunye birden cok belge kimligiyle geldi; tek satira indirildi
    "veriseti_kopru_kapali",      # veri seti adayi var ama kimlik koprusu dogrulanmadi; belge kimligi verilmedi
    "veriseti_yalniz_numara",     # veri setinde metin sorgusu icin daire/yil dilimi gerekir; verilmedi, sorgu yerelde kaldi
    "mevzuat_katalog_eksik",      # yerel mevzuat katalogu kurulmadi ya da yarim; "sonuc yok" kesin degil
    "mevzuat_tarihsel_surum_yok", # tarih istendi ama kaynak yalniz guncel metni verir; o tarihteki metin iddia edilmez
    "mevzuat_tarih_verilmedi",    # madde degismis, olay tarihi verilmedi: sinanan metin bugunkudur, olay gunundeki degil
    "mevzuat_mulga",              # mevzuat butunuyle yururlukten kalkmis; ancak kendi donemindeki olaya ya da gecis hukmuyle uygulanir
    "mevzuat_dogrulanmadi",       # madde ayristirici gercek belgelerde henuz canli dogrulanmadi
    "mevzuat_uygulama_kaydi",     # maddenin dipnotu uygulanmasini sinirliyor (erteleme, sureyle uygulanmama); dipnotlar alanini okuyun
    "mevzuat_yerel_kopya",        # resmi site o an yanit vermedi; daha once alinmis resmi metin verildi, guncelligi denetlenmedi
    "mevzuat_goruntuden_okundu",  # belge PDF ve sayfasi goruntu; metin yazi okuyucuyla cikarildi, harf hatasi olabilir
    "mevzuat_metin_kesildi",      # madde metni sayfa sinirinda kesildi; fikra/bent ile daraltin
    "anlamsal_aday",              # olay anlatimina en yakin kararlar; ilgili olmayabilir, teyit degildir
    "anlamsal_kapali",            # yerel gomme modeli yok; olay aramasi kelime sirasiyla yapildi
    "madde_onerisi_yok",          # olay aramasinda uygulanacak madde onerisi uretilemedi; kararlar etkilenmez
    "resmi_kol_eksik",            # olay aramasinda resmi siteden yeni kararlar alinamadi ya da yarim kaldi
    "resmi_kol_suruyor",          # resmi siteden yeni kararlarin kalani arka planda okunuyor; ayni arama tekrarlaninca gelir
    "alinti_yarim",               # alinti cumle bitmeden kesilmis, cumlenin devami anlami cevirebilir ("... kabul" + "edilemez")
    "kunye_daire_verilmedi",      # karar yalniz numarasiyla bulundu; ayni numarayi tasiyan baska daire karari olabilir
    "mevzuat_gecici_madde",       # gecici madde yalniz kendi yazdigi donem ve olaylara uygulanir; donem metinden okunur
    "eski_karar",                 # sonuclarda son 8 yildan eski karar var; bilgi verir, teyidi engellemez
    "alinti_gerekce_disinda",     # alinti karari veren dairenin gerekce/sonuc bolumu disinda (taraf, alt mahkeme, karsi oy)
)


# Teyitle karistirilabilecek cevaplar `kesin_teyit` tasir: ust katman "teyitli" sozunu yalniz bu alan True ise kullanir.
TEYIT_ARACLARI: tuple[str, ...] = ("ictihat_dogrula", "ictihat_onbellekte_ara", "mevzuat_getir", "mevzuat_durum", "teyit_defteri")
# Bu kodlardan biri varken sonuc TEYIT_EDILDI olsa bile kesin dil kullanilmaz.
TEYIT_ENGELI = frozenset({
    "kismi_sonuc", "alinti_gerekce_disinda", "alinti_yarim", "kunye_daire_verilmedi", "mevzuat_gecici_madde", "mevzuat_tarihsel_surum_yok", "mevzuat_tarih_verilmedi", "mevzuat_mulga",
    "mevzuat_dogrulanmadi", "mevzuat_uygulama_kaydi", "mevzuat_yerel_kopya", "mevzuat_goruntuden_okundu", "resmi_kol_eksik",
    "resmi_kol_suruyor"})


def teyit_alani(arac: str, cevap: dict) -> dict:
    """{"kesin_teyit": bool, "teyit_engelleri": [...]}; teyitle karismayacak aracta bos."""
    if arac not in TEYIT_ARACLARI:
        return {}
    sonuc = cevap.get("sonuc")
    engel = [] if sonuc == "TEYIT_EDILDI" else [f"sonuc_{sonuc.lower()}" if sonuc else "atif_sinanmadi"]
    engel += [k for k in cevap.get("uyari_kodlari", ()) if k in TEYIT_ENGELI]
    return {"kesin_teyit": False, "teyit_engelleri": engel} if engel else {"kesin_teyit": True}


def _ek(kod: str, kaynak: Any = None) -> str:
    if kod == "bulunamadi":
        return EK_BULUNAMADI_MEVZUAT if kaynak == "mevzuat" else EK_BULUNAMADI
    return EK_CUMLE


def hata(kod: str, mesaj: str, **alanlar: Any) -> dict:
    """Zarfa uygun hata cevabi. Bilinmeyen kod ya da eksik zorunlu alan programlama hatasidir (AssertionError)."""
    assert kod in ERROR_FIELDS, kod
    eksik = [f for f in ERROR_FIELDS[kod] if f not in alanlar]
    assert not eksik, (kod, eksik)
    mesaj = mesaj.strip()
    return {"hata": kod, **alanlar, "mesaj": f"{mesaj} {_ek(kod, alanlar.get('kaynak'))}".strip()}


def zarf_ihlalleri(cevap: dict) -> list[str]:
    """Cevabin zarf degismezlerini ihlal ettigi noktalar (bos liste = uygun). Basarili cevapta 'hata' yoksa kontrol yok."""
    if "hata" not in cevap:
        return []
    kod = cevap["hata"]
    if kod not in ERROR_FIELDS:
        return [f"bilinmeyen hata kodu: {kod}"]
    out = [f"{kod}: zorunlu alan yok: {f}" for f in ERROR_FIELDS[kod] if f not in cevap]
    veri = sorted(RESULT_KEYS & set(cevap))
    if veri:
        out.append(f"{kod}: hata cevabinda sonuc alani var: {', '.join(veri)}")
    if _ek(kod) not in str(cevap.get("mesaj", "")):
        out.append(f"{kod}: mesajda sabit aciklama yok")
    return out
