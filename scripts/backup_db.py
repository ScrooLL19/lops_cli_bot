"""Бэкап БД SQLite (WAL-safe) через встроенный backup API.

Использование:
    python scripts/backup_db.py [источник] [каталог_бэкапов]
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path


def backup(src: str = "data/lops.db", dst_dir: str = "backups") -> Path:
    src_path = Path(src)
    if not src_path.exists():
        raise FileNotFoundError(f"БД не найдена: {src_path}")

    dst_path = Path(dst_dir)
    dst_path.mkdir(parents=True, exist_ok=True)
    target = dst_path / f"lops_backup_{datetime.now():%Y%m%d_%H%M%S}.db"

    source = sqlite3.connect(str(src_path))
    dest = sqlite3.connect(str(target))
    try:
        with dest:
            source.backup(dest)
    finally:
        dest.close()
        source.close()
    return target


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "data/lops.db"
    dst = sys.argv[2] if len(sys.argv) > 2 else "backups"
    print(backup(src, dst))
