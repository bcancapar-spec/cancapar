#!/usr/bin/env python3
"""Cekirdek mevzuati yerele alir; is hukuk_mcp.mevzuat_besle icindedir (karar arsivi kurulumunun son adimi da onu kullanir).

Kullanim (CANLI AG: kullanicinin acik onayiyla, CLAUDE.md kural 1):
    python tools/mevzuat_besle.py                       # cekirdek liste, istekler arasi 10 sn, elde olan atlanir
    python tools/mevzuat_besle.py --yenile-gun 30       # 30 gunden eski metinler de tazelenir
    python tools/mevzuat_besle.py 6098 "Mulga 818"      # yalniz verilenler
"""
import sys

from hukuk_mcp.mevzuat_besle import CEKIRDEK_LISTE, besle, liste_oku, main, sirala  # noqa: F401

if __name__ == "__main__":
    sys.exit(main())
