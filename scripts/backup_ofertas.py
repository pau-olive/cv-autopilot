#!/usr/bin/env python3
"""Copia diaria de data/ofertas.db a data/backups/ (API de backup de SQLite, coherente en caliente). 7 días de rotación."""
import datetime, sqlite3
from pathlib import Path
D = Path(__file__).resolve().parent.parent / "data"
B = D / "backups"; B.mkdir(exist_ok=True)
dst = B / f"ofertas-{datetime.date.today():%Y-%m-%d}.db"
src = sqlite3.connect(D / "ofertas.db"); out = sqlite3.connect(dst)
src.backup(out); out.close(); src.close()
for old in sorted(B.glob("ofertas-*.db"))[:-7]:
    old.unlink()
print("ok", dst)
