"""Muvekkil verisinin resmi sunucuya sizmasini onleyen sorgu denetimi.

Arama ifadesi Adalet Bakanligi sunucusuna gider ve oradaki gunluklerde kalabilir. T.C. kimlik no, e-posta, cep
telefonu ve IBAN iceren sorgu hic gonderilmez; hata mesaji girdiyi YANKILAMAZ (log/ekranda ikinci kopya olusmasin).
Tespit bilerek dar: TCKN icin sade 11 hane degil, TCKN sag-toplam kuralini da saglayan sayilar sayilir.
"""
from __future__ import annotations

import re

from .errors import QueryRejected

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<!\d)(?:\+?90[\s.\-]?|0)?\(?5\d{2}\)?[\s.\-]?\d{3}[\s.\-]?\d{2}[\s.\-]?\d{2}(?!\d)")
_IBAN = re.compile(r"\bTR\s?\d{2}(?:\s?\d{4}){5}\s?\d{2}\b", re.I)
_ELEVEN = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")


def is_valid_tckn(s: str) -> bool:
    if len(s) != 11 or not s.isdigit() or s[0] == "0":
        return False
    d = [int(c) for c in s]
    if ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10 != d[9]:
        return False
    return sum(d[:10]) % 10 == d[10]


def check_query(text: str) -> None:
    """Kisisel veri kalibi varsa QueryRejected firlatir (mesaj girdiyi icermez)."""
    kinds = []
    if any(is_valid_tckn(m.group(0)) for m in _ELEVEN.finditer(text)):
        kinds.append("TCKN")
    if _EMAIL.search(text):
        kinds.append("e-posta")
    if _PHONE.search(text):
        kinds.append("telefon")
    if _IBAN.search(text):
        kinds.append("IBAN")
    if kinds:
        raise QueryRejected(
            f"Sorgu kisisel veri kalibi iceriyor ({', '.join(kinds)}); resmi sunucuya gonderilmedi. "
            "Kisisel veriyi cikarip konu/kelime ile yeniden arayin.",
            turler=kinds,
        )
