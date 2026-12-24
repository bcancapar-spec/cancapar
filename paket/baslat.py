"""Claude Desktop uzantisinin giris noktasi: kaynak klasorunu yola ekler ve sunucuyu acar."""
import os
import sys
from pathlib import Path

KAYNAK = str(Path(__file__).resolve().parent / "src")
sys.path.insert(0, KAYNAK)
# Model ve arsiv surecleri ayri acilir (python -P -m hukuk_mcp....); ayni kaynagi gorsunler.
os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (KAYNAK, os.environ.get("PYTHONPATH")) if p)

if __name__ == "__main__":
    from hukuk_mcp.server import main

    main()
