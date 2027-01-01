import aiosqlite
from datetime import datetime
from db.base import DB_PATH

async def add_wish_record(item_name: str, initiator: str) -> int:
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """
            INSERT INTO wishes (item_name, initiator, created_at, last_reminded_at, status)
            VALUES (?, ?, ?, ?, 'active')
            """,
            (item_name.strip(), initiator, now_iso, now_iso),
        )
        await db.commit()
        return cursor.lastrowid


async def get_wish_by_id(wish_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM wishes WHERE id = ?", (wish_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None


async def get_active_wishes() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM wishes WHERE status = 'active'")
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def find_active_wish_by_name(item_name: str) -> dict | None:
    target = item_name.strip().lower()
    active = await get_active_wishes()
    for w in active:
        if w["item_name"].strip().lower() == target:
            return w
    return None


async def update_last_reminded(wish_id: int):
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE wishes SET last_reminded_at = ? WHERE id = ?",
            (now_iso, wish_id),
        )
        await db.commit()


async def close_wish(wish_id: int, status: str = "closed"):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE wishes SET status = ? WHERE id = ?",
            (status, wish_id),
        )
        await db.commit()


async def is_payment_reminder_sent(reminder_key: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "SELECT 1 FROM payment_reminders WHERE reminder_key = ?",
            (reminder_key,),
        )
        row = await cursor.fetchone()
        return row is not None


async def mark_payment_reminder_sent(reminder_key: str):
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO payment_reminders (reminder_key, sent_at) VALUES (?, ?)",
            (reminder_key, now_iso),
        )
        await db.commit()


async def init_payment_events_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payment_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                item_name TEXT NOT NULL,
                subtitle TEXT,
                amount REAL NOT NULL,
                due_date TEXT NOT NULL,
                paid_at TEXT,
                logged_expense INTEGER NOT NULL DEFAULT 0
            )
        """)
        await db.commit()


async def get_or_create_payment_event(
    kind: str, item_name: str, subtitle: str, amount: float, due_date_iso: str
) -> dict:
    await init_payment_events_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM payment_events WHERE kind = ? AND item_name = ? AND due_date = ?",
            (kind, item_name.strip(), due_date_iso),
        )
        row = await cur.fetchone()
        if row:
            return dict(row)

        cur = await db.execute(
            """
            INSERT INTO payment_events (kind, item_name, subtitle, amount, due_date)
            VALUES (?, ?, ?, ?, ?)
            """,
            (kind, item_name.strip(), subtitle, float(amount), due_date_iso),
        )
        await db.commit()
        cur = await db.execute("SELECT * FROM payment_events WHERE id = ?", (cur.lastrowid,))
        return dict(await cur.fetchone())


async def get_payment_event_by_id(event_id: int) -> dict | None:
    await init_payment_events_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM payment_events WHERE id = ?", (event_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_payment_event_paid(event_id: int):
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE payment_events SET paid_at = ? WHERE id = ?",
            (now_iso, event_id),
        )
        await db.commit()


async def set_payment_event_logged(event_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE payment_events SET logged_expense = 1 WHERE id = ?",
            (event_id,),
        )
        await db.commit()


async def init_limits_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS category_limits (
                category TEXT PRIMARY KEY,
                monthly_limit REAL NOT NULL
            )
        """)
        await db.commit()


async def set_category_limit(category: str, limit_amount: float):
    await init_limits_table()
    async with aiosqlite.connect(DB_PATH) as db:
        if limit_amount <= 0:
            await db.execute("DELETE FROM category_limits WHERE category = ?", (category,))
        else:
            await db.execute(
                """
                INSERT INTO category_limits (category, monthly_limit)
                VALUES (?, ?)
                ON CONFLICT(category) DO UPDATE SET monthly_limit = excluded.monthly_limit
                """,
                (category, float(limit_amount)),
            )
        await db.commit()


async def get_category_limit(category: str) -> float | None:
    await init_limits_table()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT monthly_limit FROM category_limits WHERE category = ?",
            (category,),
        )
        row = await cur.fetchone()
        return float(row[0]) if row else None


async def get_all_category_limits() -> dict[str, float]:
    await init_limits_table()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT category, monthly_limit FROM category_limits ORDER BY category")
        rows = await cur.fetchall()
        return {str(r[0]): float(r[1]) for r in rows}


async def init_credit_cards_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS credit_cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                credit_limit REAL NOT NULL,
                spent REAL NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 1
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cc_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                card_id INTEGER NOT NULL,
                sheet_row INTEGER,
                date_str TEXT NOT NULL,
                amount REAL NOT NULL,
                desc TEXT,
                created_at TEXT NOT NULL
            )
        """)
        cur_cols = await db.execute("PRAGMA table_info(credit_cards)")
        existing_cols = {r[1] for r in await cur_cols.fetchall()}
        if "grace_due_date" not in existing_cols:
            await db.execute("ALTER TABLE credit_cards ADD COLUMN grace_due_date TEXT")
        if "grace_amount" not in existing_cols:
            await db.execute("ALTER TABLE credit_cards ADD COLUMN grace_amount REAL DEFAULT 0")
        cur = await db.execute("SELECT COUNT(*) FROM credit_cards")
        cnt = (await cur.fetchone())[0]
        if cnt == 0:
            from config import DEFAULT_CREDIT_CARDS
            await db.executemany(
                "INSERT INTO credit_cards (name, credit_limit, spent) VALUES (?, ?, 0)",
                DEFAULT_CREDIT_CARDS,
            )
        await db.commit()


async def get_credit_cards() -> list[dict]:
    await init_credit_cards_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM credit_cards WHERE is_active = 1 ORDER BY id"
        )
        rows = await cur.fetchall()
        res = []
        for r in rows:
            d = dict(r)
            d["available"] = d["credit_limit"] - d["spent"]
            res.append(d)
        return res


async def get_credit_card_by_id(card_id: int) -> dict | None:
    await init_credit_cards_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM credit_cards WHERE id = ?", (card_id,))
        row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["available"] = d["credit_limit"] - d["spent"]
        return d


async def charge_credit_card(
    card_id: int, amount: float, sheet_row: int, date_str: str, desc: str = ""
) -> dict | None:
    await init_credit_cards_table()
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE credit_cards SET spent = spent + ? WHERE id = ?",
            (float(amount), card_id),
        )
        await db.execute(
            """
            INSERT INTO cc_transactions (card_id, sheet_row, date_str, amount, desc, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (card_id, sheet_row, date_str, float(amount), desc, now_iso),
        )
        await db.commit()
    return await get_credit_card_by_id(card_id)


async def refund_credit_card_by_row(
    sheet_row: int, date_str: str, amount: float
) -> dict | None:
    await init_credit_cards_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT * FROM cc_transactions
            WHERE sheet_row = ? AND date_str = ? AND ABS(amount - ?) < 0.01
            ORDER BY id DESC LIMIT 1
            """,
            (sheet_row, date_str, float(amount)),
        )
        tx = await cur.fetchone()
        if not tx:
            return None
        card_id = tx["card_id"]
        await db.execute("DELETE FROM cc_transactions WHERE id = ?", (tx["id"],))
        await db.execute(
            "UPDATE credit_cards SET spent = MAX(0, spent - ?) WHERE id = ?",
            (float(amount), card_id),
        )
        await db.commit()
    return await get_credit_card_by_id(card_id)


async def repay_credit_card(
    card_id: int, repay_amount: float | None = None
) -> tuple[dict | None, float]:
    card = await get_credit_card_by_id(card_id)
    if not card:
        return None, 0.0
    if repay_amount is None:
        actual_repaid = card["spent"]
        new_spent = 0.0
    else:
        actual_repaid = min(card["spent"], float(repay_amount))
        new_spent = max(0.0, card["spent"] - float(repay_amount))

    async with aiosqlite.connect(DB_PATH) as db:
        if new_spent <= 0:
            await db.execute(
                "UPDATE credit_cards SET spent = 0, grace_due_date = NULL, grace_amount = 0 WHERE id = ?",
                (card_id,),
            )
        else:
            await db.execute(
                "UPDATE credit_cards SET spent = ? WHERE id = ?",
                (new_spent, card_id),
            )
        await db.commit()
    return await get_credit_card_by_id(card_id), actual_repaid


async def update_credit_card_settings(
    card_id: int,
    new_limit: float | None = None,
    new_spent: float | None = None,
    grace_due_date: str | None = None,
    grace_amount: float | None = None,
    clear_grace: bool = False,
) -> dict | None:
    await init_credit_cards_table()
    async with aiosqlite.connect(DB_PATH) as db:
        if new_limit is not None:
            await db.execute(
                "UPDATE credit_cards SET credit_limit = ? WHERE id = ?",
                (float(new_limit), card_id),
            )
        if new_spent is not None:
            await db.execute(
                "UPDATE credit_cards SET spent = MAX(0, ?) WHERE id = ?",
                (float(new_spent), card_id),
            )
        if clear_grace:
            await db.execute(
                "UPDATE credit_cards SET grace_due_date = NULL, grace_amount = 0 WHERE id = ?",
                (card_id,),
            )
        else:
            if grace_due_date is not None:
                await db.execute(
                    "UPDATE credit_cards SET grace_due_date = ? WHERE id = ?",
                    (grace_due_date, card_id),
                )
            if grace_amount is not None:
                await db.execute(
                    "UPDATE credit_cards SET grace_amount = MAX(0, ?) WHERE id = ?",
                    (float(grace_amount), card_id),
                )
        await db.commit()
    return await get_credit_card_by_id(card_id)


async def add_credit_card(name: str, credit_limit: float, initial_spent: float = 0.0):
    await init_credit_cards_table()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO credit_cards (name, credit_limit, spent, is_active)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(name) DO UPDATE SET
                credit_limit = excluded.credit_limit,
                spent = excluded.spent,
                is_active = 1
            """,
            (name.strip(), float(credit_limit), max(0.0, float(initial_spent))),
        )
        await db.commit()


_MEM_STOP_WORDS = {
    "на", "по", "за", "из", "от", "до", "для", "без", "при", "под", "над", "про",
    "карта", "картой", "карту", "кредитка", "кредиткой", "кредитку", "нал", "наличные",
    "сбп", "перевод", "альфа", "тбанк", "тинькофф", "тиньк", "руб", "рублей", "рубля",
    "сегодня", "вчера", "потратил", "потратила", "купил", "купила", "оплатил", "оплатила",
}


async def init_expense_memory_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS expense_category_memory (
                keyword TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                hits INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
        """)
        await db.commit()


def _extract_memory_keys(desc: str) -> list[str]:
    import re
    clean = re.sub(r"[^\wа-яА-ЯёЁ\s-]", " ", (desc or "").lower().replace("ё", "е"))
    tokens = [t.strip("-") for t in clean.split() if len(t.strip("-")) >= 3]
    tokens = [t for t in tokens if not t.isdigit() and t not in _MEM_STOP_WORDS]
    keys = []
    if 1 <= len(tokens) <= 2:
        phrase = " ".join(tokens)
        keys.append(phrase)
    for t in tokens:
        if t not in keys:
            keys.append(t)
    return keys[:5]


async def record_expense_category_memory(desc: str, category: str):
    if not desc or not category:
        return
    keys = _extract_memory_keys(desc)
    if not keys:
        return
    await init_expense_memory_table()
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        for k in keys:
            await db.execute(
                """
                INSERT INTO expense_category_memory (keyword, category, hits, updated_at)
                VALUES (?, ?, 1, ?)
                ON CONFLICT(keyword) DO UPDATE SET
                    category = excluded.category,
                    hits = CASE WHEN expense_category_memory.category = excluded.category
                                THEN expense_category_memory.hits + 1
                                ELSE 1 END,
                    updated_at = excluded.updated_at
                """,
                (k, category.strip(), now_iso),
            )
        await db.commit()


async def guess_category_from_memory(text: str, valid_categories: list[str]) -> str | None:
    keys = _extract_memory_keys(text)
    if not keys or not valid_categories:
        return None
    await init_expense_memory_table()
    valid_set = set(valid_categories)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        placeholders = ",".join("?" for _ in keys)
        cur = await db.execute(
            f"""
            SELECT keyword, category, hits
            FROM expense_category_memory
            WHERE keyword IN ({placeholders})
            ORDER BY LENGTH(keyword) DESC, hits DESC
            """,
            tuple(keys),
        )
        for r in await cur.fetchall():
            if r["category"] in valid_set:
                return str(r["category"])
    return None


async def get_top_expense_categories(valid_categories: list[str], limit: int = 8) -> list[str]:
    if not valid_categories:
        return []
    await init_expense_memory_table()
    valid_set = set(valid_categories)
    ranked: list[str] = []
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT category, SUM(hits) AS total_hits
            FROM expense_category_memory
            GROUP BY category
            ORDER BY total_hits DESC
            """
        )
        for row in await cur.fetchall():
            cat = str(row[0])
            if cat in valid_set and cat not in ranked:
                ranked.append(cat)

    # Добиваем до limit базовыми популярными категориями из списка таблицы
    default_priority = [
        "Продукты питания", "Кафе и обеды", "Транспорт и авто", "Одежда и покупки",
        "Здоровье и аптека", "Дом", "Развлечения и отдых", "Коммунальные платежи",
    ]
    for c in default_priority + valid_categories:
        if c in valid_set and c not in ranked:
            ranked.append(c)
        if len(ranked) >= limit:
            break
    return ranked[:limit]
