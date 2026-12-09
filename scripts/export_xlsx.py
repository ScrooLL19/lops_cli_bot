"""CLI-экспорт отчёта за месяц в .xlsx.

Использование:
    python scripts/export_xlsx.py <user_id> [YYYY-MM] [out.xlsx]
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.database import get_db, init_database  # noqa: E402
from modules import finance  # noqa: E402


async def _run(user_id: int, month: str | None, out: str) -> None:
    await init_database()
    try:
        data = await finance.build_month_xlsx(user_id, month)
        Path(out).write_bytes(data)
        print(f"Сохранено: {out}")
    finally:
        await get_db().close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Использование: python scripts/export_xlsx.py <user_id> [YYYY-MM] [out.xlsx]")
        raise SystemExit(1)
    user_id = int(sys.argv[1])
    month = sys.argv[2] if len(sys.argv) > 2 else None
    out_path = sys.argv[3] if len(sys.argv) > 3 else "report.xlsx"
    asyncio.run(_run(user_id, month, out_path))
