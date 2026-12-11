"""Доменный модуль финансов LOPS.

Парсинг быстрых сообщений, CRUD транзакций и категорий, лимиты-конверты,
умный дневной бюджет, регулярные платежи/доходы, аналитика (прогноз, тренд),
быстрые шаблоны и экспорт отчёта в Excel.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from openpyxl import Workbook
from openpyxl.styles import Font

from core.database import get_db, utcnow_iso
from core.logging import get_logger
from core.timeutil import days_in_month, get_tz, local_now, month_bounds_utc, parse_month

logger = get_logger(__name__)

EXPENSE = "expense"
INCOME = "income"

FALLBACK_EXPENSE = "Прочее"
FALLBACK_INCOME = "Прочий доход"

CATEGORY_FIELDS = {"name", "icon", "type", "monthly_limit", "keywords", "is_archived"}
RECURRING_FIELDS = {"title", "amount", "category_id", "day_of_month", "remind_days_before", "is_active", "type"}
TRANSACTION_FIELDS = {"type", "category_id", "amount", "comment"}


@dataclass
class ParsedTransaction:
    """Результат парсинга текстового сообщения."""

    type: str
    amount_cents: int
    comment: str = ""
    # Тип задан явно (знак +/− или слово-маркер), а не выбран по умолчанию.
    type_explicit: bool = False
    # Смещение даты в днях (0 — сегодня, −1 — вчера, −2 — позавчера).
    day_offset: int = 0


# Сумма в любом месте строки: «350 кофе» / «кофе 350». Множители «к»/«тыс» учтены.
_AMOUNT_RE = re.compile(
    r"(?P<sign>[+-])?\s*(?P<amount>\d[\d\s_]*(?:[.,]\d{1,2})?)"
    r"(?P<mult>\s?(?:к|k|тыс\.?|тысяч[аи]?))?(?![а-яёa-z])",
    re.IGNORECASE,
)
_MULTIPLIERS = {"к": 1000, "k": 1000, "тыс": 1000, "тыс.": 1000, "тысяча": 1000, "тысячи": 1000}
_CURRENCY_RE = re.compile(r"\bруб\w*\b", re.IGNORECASE)
_DATE_WORDS = {"позавчера": -2, "вчера": -1, "сегодня": 0}

# Слова-маркеры для определения типа, когда нет явного знака +/−.
_INCOME_WORDS = (
    "зарплат", "аванс", "приход", "доход", "получил", "поступлен",
    "вернул", "кэшбэк", "кешбэк", "дивиденд", "процент", "выигр", "перевели",
)
_EXPENSE_WORDS = (
    "купил", "потратил", "оплатил", "заплатил", "расход", "трат", "списал", "перевёл",
)


def _detect_type(sign: str | None, comment: str) -> tuple[str, bool]:
    """Вернуть (тип, был ли тип задан явно: знак +/− или слово-маркер)."""
    if sign == "+":
        return INCOME, True
    if sign == "-":
        return EXPENSE, True
    low = normalize_comment(comment)
    if any(word in low for word in _INCOME_WORDS):
        return INCOME, True
    if any(word in low for word in _EXPENSE_WORDS):
        return EXPENSE, True
    return EXPENSE, False


def parse_transaction(text: str) -> ParsedTransaction | None:
    """Разобрать строку с суммой в любом месте: «350 кофе» / «кофе 350» / «5к такси».

    Поддержаны множители «к»/«тыс», слова-валюты (руб/₽) и относительная дата
    (сегодня/вчера/позавчера). Тип определяется знаком (+/−) или словами-маркерами;
    при отсутствии обоих считается расходом (``type_explicit=False``).
    """
    text = (text or "").strip()
    if not text:
        return None

    match = _AMOUNT_RE.search(text)
    if not match:
        return None

    raw_amount = match.group("amount").replace(" ", "").replace("_", "").replace(",", ".")
    try:
        amount = Decimal(raw_amount)
    except InvalidOperation:
        return None
    if amount <= 0:
        return None

    mult = (match.group("mult") or "").strip().lower()
    if mult in _MULTIPLIERS:
        amount *= _MULTIPLIERS[mult]

    cents = int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))
    # Комментарий — всё, что осталось вне суммы (и её знака/множителя).
    comment = " ".join((text[: match.start()] + " " + text[match.end():]).split())
    comment = _CURRENCY_RE.sub(" ", comment).replace("₽", " ")
    comment = " ".join(token for token in comment.split() if any(c.isalnum() for c in token))

    day_offset = 0
    for word, offset in _DATE_WORDS.items():
        if re.search(rf"\b{word}\b", comment, flags=re.IGNORECASE):
            day_offset = offset
            comment = re.sub(rf"\b{word}\b", " ", comment, flags=re.IGNORECASE)
            comment = " ".join(comment.split())
            break

    tx_type, explicit = _detect_type(match.group("sign"), comment)
    return ParsedTransaction(
        type=tx_type,
        amount_cents=cents,
        comment=comment,
        type_explicit=explicit,
        day_offset=day_offset,
    )


def format_money(cents: int) -> str:
    """Форматировать копейки в строку вида '1 500.50 ₽'."""
    rubles = cents / 100
    return f"{rubles:,.2f}".replace(",", " ").replace(".", ",") + " ₽"


# --------------------------- Категории ---------------------------


async def get_categories(user_id: int, type: str | None = None, include_archived: bool = False) -> list[dict]:
    db = get_db()
    sql = "SELECT * FROM categories WHERE user_id = ?"
    params: list = [user_id]
    if type:
        sql += " AND type = ?"
        params.append(type)
    if not include_archived:
        sql += " AND is_archived = 0"
    sql += " ORDER BY id"
    rows = await db.fetchall(sql, params)
    return [dict(row) for row in rows]


async def get_category(user_id: int, category_id: int) -> dict | None:
    db = get_db()
    row = await db.fetchone(
        "SELECT * FROM categories WHERE id = ? AND user_id = ?", (category_id, user_id)
    )
    return dict(row) if row else None


async def create_category(
    user_id: int,
    name: str,
    type: str = EXPENSE,
    icon: str = "",
    monthly_limit: int | None = None,
    keywords: str = "",
) -> int:
    db = get_db()
    return await db.execute_returning_id(
        "INSERT INTO categories (user_id, name, icon, type, monthly_limit, keywords) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, name, icon, type, monthly_limit, keywords),
    )


async def update_category(user_id: int, category_id: int, **fields) -> None:
    data = {k: v for k, v in fields.items() if k in CATEGORY_FIELDS}
    if not data:
        return
    assignments = ", ".join(f"{key} = ?" for key in data)
    params = list(data.values()) + [category_id, user_id]
    await get_db().execute(
        f"UPDATE categories SET {assignments} WHERE id = ? AND user_id = ?", params
    )


async def archive_category(user_id: int, category_id: int) -> None:
    await update_category(user_id, category_id, is_archived=1)


def normalize_comment(comment: str) -> str:
    """Нормализовать комментарий для сопоставления (регистр + лишние пробелы)."""
    return " ".join((comment or "").lower().split())


async def _category_from_history(user_id: int, comment: str, type: str) -> int | None:
    """Самая частая категория для такого же комментария в прошлых операциях."""
    if not comment:
        return None
    row = await get_db().fetchone(
        """
        SELECT t.category_id AS category_id, COUNT(*) AS cnt
        FROM transactions t
        JOIN categories c ON c.id = t.category_id
        WHERE t.user_id = ? AND t.is_deleted = 0 AND t.type = ?
          AND t.category_id IS NOT NULL AND c.type = ?
          AND LOWER(TRIM(t.comment)) = ?
        GROUP BY t.category_id
        ORDER BY cnt DESC, MAX(t.created_at) DESC
        LIMIT 1
        """,
        (user_id, type, type, comment),
    )
    return int(row["category_id"]) if row else None


async def resolve_category(user_id: int, comment: str, type: str) -> int | None:
    """Определить категорию: ключевые слова → история комментария → системный fallback.

    Ключевые слова матчатся по вхождению в комментарий; при нескольких совпадениях
    выбирается самое длинное (самое специфичное) ключевое слово, а не первая
    подходящая категория — так «бензин» попадёт в «Авто», а не в «Продукты».
    """
    categories = await get_categories(user_id, type=type)
    text = normalize_comment(comment)
    if text:
        # 1. Ключевые слова категорий: побеждает самое длинное совпадение.
        best_id: int | None = None
        best_len = 0
        for category in categories:
            for keyword in (category["keywords"] or "").split(","):
                keyword = keyword.strip().lower()
                if keyword and keyword in text and len(keyword) > best_len:
                    best_len, best_id = len(keyword), int(category["id"])
        if best_id is not None:
            return best_id
        # 2. История: самая частая категория для этого комментария
        history_id = await _category_from_history(user_id, text, type)
        if history_id is not None:
            return history_id
    # 3. Системный fallback
    fallback_name = FALLBACK_INCOME if type == INCOME else FALLBACK_EXPENSE
    for category in categories:
        if category["name"] == fallback_name:
            return int(category["id"])
    return int(categories[0]["id"]) if categories else None


# --------------------------- Транзакции ---------------------------


async def add_transaction(
    user_id: int,
    type: str,
    amount_cents: int,
    category_id: int | None,
    comment: str = "",
    receipt_data: str | None = None,
    created_at: str | None = None,
) -> int:
    db = get_db()
    return await db.execute_returning_id(
        """
        INSERT INTO transactions (user_id, category_id, type, amount, comment, receipt_data, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            category_id,
            type,
            amount_cents,
            comment,
            receipt_data,
            created_at or utcnow_iso(),
        ),
    )


async def get_transaction(user_id: int, transaction_id: int) -> dict | None:
    db = get_db()
    row = await db.fetchone(
        "SELECT * FROM transactions WHERE id = ? AND user_id = ?", (transaction_id, user_id)
    )
    return dict(row) if row else None


async def update_transaction(user_id: int, transaction_id: int, **fields) -> None:
    """Обновить поля операции: тип, категория, сумма, комментарий."""
    data = {k: v for k, v in fields.items() if k in TRANSACTION_FIELDS}
    if not data:
        return
    assignments = ", ".join(f"{key} = ?" for key in data)
    params = list(data.values()) + [transaction_id, user_id]
    await get_db().execute(
        f"UPDATE transactions SET {assignments} WHERE id = ? AND user_id = ?", params
    )


async def soft_delete_transaction(user_id: int, transaction_id: int) -> bool:
    db = get_db()
    row = await db.fetchone(
        "SELECT id FROM transactions WHERE id = ? AND user_id = ? AND is_deleted = 0",
        (transaction_id, user_id),
    )
    if not row:
        return False
    await db.execute(
        "UPDATE transactions SET is_deleted = 1 WHERE id = ? AND user_id = ?",
        (transaction_id, user_id),
    )
    return True


async def repeat_transaction(user_id: int, transaction_id: int) -> int | None:
    """Создать копию операции в текущую дату."""
    original = await get_transaction(user_id, transaction_id)
    if not original or original["is_deleted"]:
        return None
    return await add_transaction(
        user_id,
        original["type"],
        int(original["amount"]),
        original["category_id"],
        original["comment"] or "",
    )


async def _month_range(user_id: int, month: str | None) -> tuple[str, str, str]:
    """Вернуть (tz, start_utc, end_utc) для месяца пользователя."""
    db = get_db()
    row = await db.fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    year, mon = parse_month(month, tz_name)
    start, end = month_bounds_utc(tz_name, year, mon)
    return tz_name, start, end


async def list_transactions(
    user_id: int,
    month: str | None = None,
    category_id: int | None = None,
    type: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    db = get_db()
    sql = (
        "SELECT t.*, c.name AS category_name, c.icon AS category_icon "
        "FROM transactions t LEFT JOIN categories c ON t.category_id = c.id "
        "WHERE t.user_id = ? AND t.is_deleted = 0"
    )
    params: list = [user_id]
    if month:
        _, start, end = await _month_range(user_id, month)
        sql += " AND t.created_at >= ? AND t.created_at < ?"
        params += [start, end]
    if category_id:
        sql += " AND t.category_id = ?"
        params.append(category_id)
    if type:
        sql += " AND t.type = ?"
        params.append(type)
    sql += " ORDER BY t.created_at DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    rows = await db.fetchall(sql, params)
    return [dict(row) for row in rows]


# --------------------------- Аналитика ---------------------------


async def month_totals(user_id: int, month: str | None = None) -> dict:
    """Итоги за месяц: доход, расход, баланс."""
    db = get_db()
    _, start, end = await _month_range(user_id, month)
    rows = await db.fetchall(
        """
        SELECT type, SUM(amount) AS total FROM transactions
        WHERE user_id = ? AND is_deleted = 0 AND created_at >= ? AND created_at < ?
        GROUP BY type
        """,
        (user_id, start, end),
    )
    income = expense = 0
    for row in rows:
        if row["type"] == INCOME:
            income = int(row["total"] or 0)
        else:
            expense = int(row["total"] or 0)
    return {"income": income, "expense": expense, "balance": income - expense}


async def spending_by_category(user_id: int, month: str | None = None) -> list[dict]:
    """Расходы по категориям за месяц (для кольцевой диаграммы)."""
    db = get_db()
    _, start, end = await _month_range(user_id, month)
    rows = await db.fetchall(
        """
        SELECT c.id AS category_id, c.name, c.icon, SUM(t.amount) AS total
        FROM transactions t LEFT JOIN categories c ON t.category_id = c.id
        WHERE t.user_id = ? AND t.is_deleted = 0 AND t.type = 'expense'
          AND t.created_at >= ? AND t.created_at < ?
        GROUP BY t.category_id ORDER BY total DESC
        """,
        (user_id, start, end),
    )
    total = sum(int(row["total"] or 0) for row in rows) or 1
    result = []
    for row in rows:
        amount = int(row["total"] or 0)
        result.append(
            {
                "category_id": row["category_id"],
                "name": row["name"] or "Без категории",
                "icon": row["icon"] or "❔",
                "amount": amount,
                "share": round(amount / total * 100, 1),
            }
        )
    return result


async def check_limits(user_id: int, month: str | None = None) -> list[dict]:
    """Прогресс по лимитам-конвертам (для алертов 80/100 и UI)."""
    db = get_db()
    _, start, end = await _month_range(user_id, month)
    categories = await db.fetchall(
        "SELECT id, name, icon, monthly_limit FROM categories "
        "WHERE user_id = ? AND type = 'expense' AND monthly_limit IS NOT NULL AND is_archived = 0",
        (user_id,),
    )
    result = []
    for category in categories:
        spent_row = await db.fetchone(
            """
            SELECT COALESCE(SUM(amount), 0) AS total FROM transactions
            WHERE user_id = ? AND category_id = ? AND is_deleted = 0 AND type = 'expense'
              AND created_at >= ? AND created_at < ?
            """,
            (user_id, category["id"], start, end),
        )
        spent = int(spent_row["total"] or 0) if spent_row else 0
        limit = int(category["monthly_limit"] or 0)
        percent = round(spent / limit * 100) if limit else 0
        result.append(
            {
                "category_id": category["id"],
                "name": category["name"],
                "icon": category["icon"],
                "limit": limit,
                "spent": spent,
                "remaining": max(limit - spent, 0),
                "percent": percent,
            }
        )
    return result


async def daily_budget(user_id: int, month: str | None = None) -> dict:
    """Умный дневной лимит: остаток месячного бюджета / оставшиеся дни."""
    db = get_db()
    row = await db.fetchone("SELECT timezone, monthly_budget FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    budget = int(row["monthly_budget"] or 0) if row else 0

    now = local_now(tz_name)
    year, mon = parse_month(month, tz_name)
    total_days = days_in_month(year, mon)
    if month and (year, mon) != (now.year, now.month):
        days_left = total_days
    else:
        days_left = total_days - now.day + 1

    totals = await month_totals(user_id, month)
    remaining = budget - totals["expense"]
    per_day = max(remaining, 0) // max(days_left, 1)
    return {
        "budget": budget,
        "spent": totals["expense"],
        "remaining": remaining,
        "days_left": max(days_left, 1),
        "per_day": per_day,
        "percent": round(totals["expense"] / budget * 100) if budget else 0,
    }


async def spending_for(user_id: int, log_date: str) -> dict:
    """Факт операций за указанный локальный день (ISO-дата): расход, доход, количество."""
    db = get_db()
    row = await db.fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    tz = get_tz(tz_name)
    day = date.fromisoformat(log_date)
    start_local = datetime.combine(day, time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(timezone.utc).isoformat()
    end_utc = end_local.astimezone(timezone.utc).isoformat()
    rows = await db.fetchall(
        """
        SELECT type, COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt
        FROM transactions
        WHERE user_id = ? AND is_deleted = 0 AND created_at >= ? AND created_at < ?
        GROUP BY type
        """,
        (user_id, start_utc, end_utc),
    )
    expense = income = count = 0
    for r in rows:
        if r["type"] == INCOME:
            income = int(r["total"] or 0)
        else:
            expense = int(r["total"] or 0)
        count += int(r["cnt"] or 0)
    return {"expense": expense, "income": income, "count": count}


async def today_spending(user_id: int) -> dict:
    """Факт операций за текущий локальный день (обёртка над spending_for)."""
    row = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    return await spending_for(user_id, local_now(tz_name).date().isoformat())


async def forecast(user_id: int, month: str | None = None) -> dict:
    """Прогноз трат до конца месяца (burn rate)."""
    db = get_db()
    row = await db.fetchone("SELECT timezone, monthly_budget FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    budget = int(row["monthly_budget"] or 0) if row else 0

    now = local_now(tz_name)
    year, mon = parse_month(month, tz_name)
    total_days = days_in_month(year, mon)
    is_current = (not month) or (year, mon) == (now.year, now.month)
    elapsed = now.day if is_current else total_days

    totals = await month_totals(user_id, month)
    spent = totals["expense"]
    projected = int(spent / elapsed * total_days) if elapsed else spent
    return {
        "spent": spent,
        "projected": projected,
        "budget": budget,
        "over_budget": projected > budget if budget else False,
        "delta": projected - budget,
    }


async def trend(user_id: int, months: int = 6) -> list[dict]:
    """Тренд доходов/расходов за последние N месяцев."""
    db = get_db()
    row = await db.fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    now = local_now(tz_name)

    result = []
    year, mon = now.year, now.month
    for _ in range(months):
        month_str = f"{year:04d}-{mon:02d}"
        totals = await month_totals(user_id, month_str)
        result.append({"month": month_str, **totals})
        mon -= 1
        if mon == 0:
            mon = 12
            year -= 1
    result.reverse()
    return result


async def set_monthly_budget(user_id: int, amount_cents: int) -> None:
    await get_db().execute(
        "UPDATE users SET monthly_budget = ? WHERE user_id = ?", (amount_cents, user_id)
    )


# --------------------------- Быстрые шаблоны ---------------------------


async def get_templates(user_id: int) -> list[dict]:
    rows = await get_db().fetchall(
        "SELECT * FROM quick_templates WHERE user_id = ? ORDER BY sort, id", (user_id,)
    )
    return [dict(row) for row in rows]


async def create_template(
    user_id: int, title: str, amount_cents: int, category_id: int | None = None, icon: str = ""
) -> int:
    return await get_db().execute_returning_id(
        "INSERT INTO quick_templates (user_id, title, amount, category_id, icon) VALUES (?, ?, ?, ?, ?)",
        (user_id, title, amount_cents, category_id, icon),
    )


async def delete_template(user_id: int, template_id: int) -> None:
    await get_db().execute(
        "DELETE FROM quick_templates WHERE id = ? AND user_id = ?", (template_id, user_id)
    )


# --------------------------- Регулярные платежи ---------------------------


async def get_recurring(user_id: int, active_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM recurring_payments WHERE user_id = ?"
    if active_only:
        sql += " AND is_active = 1"
    sql += " ORDER BY day_of_month"
    rows = await get_db().fetchall(sql, (user_id,))
    return [dict(row) for row in rows]


async def create_recurring(
    user_id: int,
    title: str,
    amount_cents: int,
    category_id: int | None,
    day_of_month: int,
    remind_days_before: int = 2,
    type: str = EXPENSE,
) -> int:
    return await get_db().execute_returning_id(
        """
        INSERT INTO recurring_payments (user_id, title, amount, category_id, day_of_month, remind_days_before, type)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, title, amount_cents, category_id, day_of_month, remind_days_before, type),
    )


async def update_recurring(user_id: int, recurring_id: int, **fields) -> None:
    data = {k: v for k, v in fields.items() if k in RECURRING_FIELDS}
    if not data:
        return
    assignments = ", ".join(f"{key} = ?" for key in data)
    params = list(data.values()) + [recurring_id, user_id]
    await get_db().execute(
        f"UPDATE recurring_payments SET {assignments} WHERE id = ? AND user_id = ?", params
    )


async def delete_recurring(user_id: int, recurring_id: int) -> None:
    await get_db().execute(
        "DELETE FROM recurring_payments WHERE id = ? AND user_id = ?", (recurring_id, user_id)
    )


def _due_day(day_of_month: int, year: int, month: int) -> int:
    """Скорректировать день платежа под длину месяца (31 → последний день)."""
    return min(day_of_month, days_in_month(year, month))


async def upcoming_recurring(user_id: int, days: int = 3) -> list[dict]:
    """Ближайшие регулярные платежи (в пределах N дней)."""
    db = get_db()
    row = await db.fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    now = local_now(tz_name)

    current_month = f"{now.year:04d}-{now.month:02d}"
    items = await get_recurring(user_id, active_only=True)
    result = []
    for item in items:
        if item["last_paid_month"] == current_month:
            continue
        due = _due_day(int(item["day_of_month"]), now.year, now.month)
        delta = due - now.day
        if 0 <= delta <= days:
            result.append({**item, "days_left": delta, "due_day": due})
    result.sort(key=lambda x: x["days_left"])
    return result


async def mark_recurring_paid(user_id: int, recurring_id: int) -> int | None:
    """Отметить платёж оплаченным: создать транзакцию и обновить last_paid_month."""
    db = get_db()
    row = await db.fetchone(
        "SELECT * FROM recurring_payments WHERE id = ? AND user_id = ?", (recurring_id, user_id)
    )
    if not row:
        return None
    item = dict(row)
    user_row = await db.fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = user_row["timezone"] if user_row else "Asia/Krasnoyarsk"
    current_month = local_now(tz_name).strftime("%Y-%m")
    transaction_id = await add_transaction(
        user_id, item["type"], int(item["amount"]), item["category_id"], item["title"]
    )
    await db.execute(
        "UPDATE recurring_payments SET last_paid_month = ? WHERE id = ? AND user_id = ?",
        (current_month, recurring_id, user_id),
    )
    return transaction_id


# --------------------------- Excel-экспорт ---------------------------


async def build_month_xlsx(user_id: int, month: str | None = None) -> bytes:
    """Собрать отчёт за месяц в .xlsx (листы «Операции» и «Сводка»)."""
    tz_name, _, _ = await _month_range(user_id, month)
    year, mon = parse_month(month, tz_name)
    period = f"{year:04d}-{mon:02d}"

    transactions = await list_transactions(user_id, month=period, limit=10000)
    by_category = await spending_by_category(user_id, period)
    totals = await month_totals(user_id, period)

    workbook = Workbook()
    bold = Font(bold=True)

    sheet = workbook.active
    sheet.title = "Операции"
    sheet.append(["Дата", "Тип", "Категория", "Сумма, ₽", "Комментарий"])
    for cell in sheet[1]:
        cell.font = bold
    for tx in transactions:
        sheet.append(
            [
                tx["created_at"],
                "Доход" if tx["type"] == INCOME else "Расход",
                tx.get("category_name") or "—",
                int(tx["amount"]) / 100,
                tx.get("comment") or "",
            ]
        )

    summary = workbook.create_sheet("Сводка")
    summary.append(["Категория", "Потрачено, ₽", "Доля, %"])
    for cell in summary[1]:
        cell.font = bold
    for item in by_category:
        summary.append([item["name"], item["amount"] / 100, item["share"]])
    summary.append([])
    summary.append(["Итого доход, ₽", totals["income"] / 100])
    summary.append(["Итого расход, ₽", totals["expense"] / 100])
    summary.append(["Баланс, ₽", totals["balance"] / 100])

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# --------------------------- Долги ---------------------------

DEBT_OWED_TO_ME = "owed_to_me"
DEBT_I_OWE = "i_owe"
DEBT_FIELDS = {"counterparty", "amount", "direction", "status", "due_date", "note"}


async def get_debts(user_id: int, status: str | None = None) -> list[dict]:
    """Список долгов (по умолчанию все; можно фильтровать по status)."""
    sql = "SELECT * FROM debts WHERE user_id = ?"
    params: list = [user_id]
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY status, (due_date IS NULL), due_date, id"
    rows = await get_db().fetchall(sql, params)
    return [dict(row) for row in rows]


async def upcoming_debts(user_id: int, days: int = 7) -> list[dict]:
    """Открытые долги со сроком ≤ сегодня+days (включая просроченные).

    Для каждого добавляется `days_left` (отрицательный — просрочен).
    """
    db = get_db()
    row = await db.fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "Asia/Krasnoyarsk"
    today = local_now(tz_name).date()
    limit_date = (today + timedelta(days=days)).isoformat()
    rows = await db.fetchall(
        "SELECT * FROM debts WHERE user_id = ? AND status = 'open' "
        "AND due_date IS NOT NULL AND due_date <= ? ORDER BY due_date, id",
        (user_id, limit_date),
    )
    result: list[dict] = []
    for r in rows:
        item = dict(r)
        try:
            due = date.fromisoformat(str(item["due_date"]))
            item["days_left"] = (due - today).days
        except (ValueError, TypeError):
            item["days_left"] = None
        result.append(item)
    return result


async def create_debt(
    user_id: int,
    counterparty: str,
    amount_cents: int,
    direction: str = DEBT_OWED_TO_ME,
    due_date: str | None = None,
    note: str = "",
) -> int:
    """Создать долг. direction: 'owed_to_me' (мне должны) или 'i_owe' (я должен)."""
    if direction not in (DEBT_OWED_TO_ME, DEBT_I_OWE):
        direction = DEBT_OWED_TO_ME
    return await get_db().execute_returning_id(
        """
        INSERT INTO debts (user_id, counterparty, amount, direction, due_date, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, counterparty, amount_cents, direction, due_date, note, utcnow_iso()),
    )


async def update_debt(user_id: int, debt_id: int, **fields) -> None:
    data = {k: v for k, v in fields.items() if k in DEBT_FIELDS}
    if not data:
        return
    assignments = ", ".join(f"{key} = ?" for key in data)
    params = list(data.values()) + [debt_id, user_id]
    await get_db().execute(
        f"UPDATE debts SET {assignments} WHERE id = ? AND user_id = ?", params
    )


async def settle_debt(user_id: int, debt_id: int, closed: bool = True) -> bool:
    """Закрыть (или снова открыть) долг."""
    db = get_db()
    row = await db.fetchone(
        "SELECT id FROM debts WHERE id = ? AND user_id = ?", (debt_id, user_id)
    )
    if not row:
        return False
    await db.execute(
        "UPDATE debts SET status = ?, closed_at = ? WHERE id = ? AND user_id = ?",
        ("closed" if closed else "open", utcnow_iso() if closed else None, debt_id, user_id),
    )
    return True


async def delete_debt(user_id: int, debt_id: int) -> None:
    await get_db().execute(
        "DELETE FROM debts WHERE id = ? AND user_id = ?", (debt_id, user_id)
    )


async def debts_summary(user_id: int) -> dict:
    """Итоги по открытым долгам: мне должны, я должен, сальдо."""
    rows = await get_db().fetchall(
        "SELECT direction, COALESCE(SUM(amount), 0) AS total FROM debts "
        "WHERE user_id = ? AND status = 'open' GROUP BY direction",
        (user_id,),
    )
    owed_to_me = i_owe = 0
    for row in rows:
        if row["direction"] == DEBT_I_OWE:
            i_owe = int(row["total"] or 0)
        else:
            owed_to_me = int(row["total"] or 0)
    return {"owed_to_me": owed_to_me, "i_owe": i_owe, "net": owed_to_me - i_owe}
