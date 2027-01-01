import aiosqlite
from datetime import datetime

import os
from config import DATA_DIR

DB_PATH = os.path.join(DATA_DIR, "bot_data.db")


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute("PRAGMA synchronous=NORMAL;")
        await db.execute("PRAGMA busy_timeout=5000;")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS wishes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_name TEXT NOT NULL,
                initiator TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_reminded_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active'
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payment_reminders (
                reminder_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        await db.commit()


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


async def init_notes_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS calendar_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gcal_event_id TEXT,
                title TEXT NOT NULL,
                event_dt TEXT NOT NULL,
                is_all_day INTEGER NOT NULL DEFAULT 0,
                creator_id INTEGER NOT NULL,
                notify_both INTEGER NOT NULL DEFAULT 1,
                reminded_before INTEGER NOT NULL DEFAULT 0,
                reminded_at INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active'
            )
        """)
        await db.commit()


async def add_calendar_note(
    gcal_event_id: str,
    title: str,
    event_dt_iso: str,
    is_all_day: bool,
    creator_id: int,
    notify_both: bool,
) -> int:
    await init_notes_table()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO calendar_notes (gcal_event_id, title, event_dt, is_all_day, creator_id, notify_both)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (gcal_event_id, title.strip(), event_dt_iso, int(is_all_day), creator_id, int(notify_both)),
        )
        await db.commit()
        return cur.lastrowid


async def get_due_calendar_notes() -> list[dict]:
    await init_notes_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM calendar_notes WHERE status = 'active'")
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def update_note_reminder_flags(note_id: int, before: bool = False, at_time: bool = False, close: bool = False):
    await init_notes_table()
    async with aiosqlite.connect(DB_PATH) as db:
        if before:
            await db.execute("UPDATE calendar_notes SET reminded_before = 1 WHERE id = ?", (note_id,))
        if at_time:
            await db.execute("UPDATE calendar_notes SET reminded_at = 1 WHERE id = ?", (note_id,))
        if close:
            await db.execute("UPDATE calendar_notes SET status = 'done' WHERE id = ?", (note_id,))
        await db.commit()


async def delete_note_by_gcal_id(gcal_event_id: str):
    await init_notes_table()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE calendar_notes SET status = 'deleted' WHERE gcal_event_id = ?",
            (gcal_event_id,),
        )
        await db.commit()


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
        await db.execute(
            "UPDATE credit_cards SET spent = ? WHERE id = ?",
            (new_spent, card_id),
        )
        await db.commit()
    return await get_credit_card_by_id(card_id), actual_repaid


async def update_credit_card_settings(
    card_id: int, new_limit: float | None = None, new_spent: float | None = None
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


async def init_todo_notes_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS todo_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                creator_id INTEGER NOT NULL,
                notify_both INTEGER NOT NULL DEFAULT 0,
                last_reminded_date TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                completed_at TEXT,
                completed_by INTEGER
            )
        """)
        await db.commit()


async def add_todo_note(title: str, creator_id: int, notify_both: bool) -> int:
    await init_todo_notes_table()
    now = datetime.now()
    # Ставим сегодняшнюю дату в last_reminded_date, чтобы первое ежедневное
    # напоминание пришло завтра в 10:00, а не через минуту после создания
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO todo_notes (title, creator_id, notify_both, last_reminded_date, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (title.strip(), creator_id, int(notify_both), now.date().isoformat(), now.isoformat()),
        )
        await db.commit()
        return cur.lastrowid


async def get_active_todo_notes(for_user_id: int | None = None) -> list[dict]:
    await init_todo_notes_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if for_user_id is None:
            cur = await db.execute(
                "SELECT * FROM todo_notes WHERE status = 'active' ORDER BY id ASC"
            )
        else:
            cur = await db.execute(
                """
                SELECT * FROM todo_notes
                WHERE status = 'active' AND (notify_both = 1 OR creator_id = ?)
                ORDER BY id ASC
                """,
                (for_user_id,),
            )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]


async def get_todo_note_by_id(note_id: int) -> dict | None:
    await init_todo_notes_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM todo_notes WHERE id = ?", (note_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def complete_todo_note(note_id: int, completed_by: int) -> dict | None:
    await init_todo_notes_table()
    note = await get_todo_note_by_id(note_id)
    if not note or note["status"] != "active":
        return None
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE todo_notes
            SET status = 'done', completed_at = ?, completed_by = ?
            WHERE id = ?
            """,
            (now_iso, completed_by, note_id),
        )
        await db.commit()
    return await get_todo_note_by_id(note_id)


async def delete_todo_note(note_id: int) -> dict | None:
    await init_todo_notes_table()
    note = await get_todo_note_by_id(note_id)
    if not note or note["status"] != "active":
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE todo_notes SET status = 'deleted' WHERE id = ?",
            (note_id,),
        )
        await db.commit()
    return note


async def mark_todo_note_reminded(note_id: int, date_iso: str):
    await init_todo_notes_table()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE todo_notes SET last_reminded_date = ? WHERE id = ?",
            (date_iso, note_id),
        )
        await db.commit()


async def init_medicines_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS medicines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Другое',
                qty REAL NOT NULL DEFAULT 1,
                unit TEXT NOT NULL DEFAULT 'шт.',
                low_threshold REAL NOT NULL DEFAULT 2,
                expiry_date TEXT,
                expiry_label TEXT,
                note TEXT,
                created_by INTEGER,
                updated_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS med_shopping (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_id INTEGER,
                name TEXT NOT NULL,
                qty_note TEXT,
                note TEXT,
                added_by INTEGER,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS med_alerts (
                alert_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        cur_cols = await db.execute("PRAGMA table_info(medicines)")
        existing_cols = {row[1] for row in await cur_cols.fetchall()}
        if "opened_at" not in existing_cols:
            await db.execute("ALTER TABLE medicines ADD COLUMN opened_at TEXT")
        if "open_shelf_days" not in existing_cols:
            await db.execute("ALTER TABLE medicines ADD COLUMN open_shelf_days INTEGER")
        if "open_expiry_date" not in existing_cols:
            await db.execute("ALTER TABLE medicines ADD COLUMN open_expiry_date TEXT")
        if "for_whom" not in existing_cols:
            await db.execute("ALTER TABLE medicines ADD COLUMN for_whom TEXT NOT NULL DEFAULT 'Общее'")
        if "active_substance" not in existing_cols:
            await db.execute("ALTER TABLE medicines ADD COLUMN active_substance TEXT")
        await db.commit()


async def add_medicine(
    name: str,
    category: str,
    qty: float,
    unit: str,
    expiry_date: str | None,
    expiry_label: str | None,
    note: str,
    created_by: int,
    for_whom: str = "Общее",
    active_substance: str = "",
) -> int:
    await init_medicines_tables()
    low_thr = 0.0 if unit.lower().startswith("мл") else 2.0
    now_iso = datetime.now().isoformat()
    profile = (for_whom or "Общее").strip() or "Общее"
    subst = (active_substance or "").strip() or None
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO medicines
                (name, category, for_whom, active_substance, qty, unit, low_threshold, expiry_date, expiry_label, note, created_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name.strip(),
                category.strip() or "Другое",
                profile,
                subst,
                max(0.0, float(qty)),
                unit.strip() or "шт.",
                low_thr,
                expiry_date,
                expiry_label,
                note.strip(),
                created_by,
                now_iso,
            ),
        )
        await db.commit()
        return cur.lastrowid


async def get_medicines(search: str | None = None, for_whom: str | None = None) -> list[dict]:
    await init_medicines_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM medicines ORDER BY id DESC")
        rows = [dict(r) for r in await cur.fetchall()]

    for r in rows:
        if not r.get("for_whom"):
            r["for_whom"] = "Общее"

    if for_whom and for_whom != "all":
        target_p = for_whom.strip().lower()
        rows = [r for r in rows if (r.get("for_whom") or "Общее").strip().lower() == target_p]

    if search:
        tokens = [t.lower() for t in search.strip().split() if t.strip()]
        rows = [
            r for r in rows
            if all(
                tok in f"{r['name']} {r.get('active_substance') or ''} {r['category']} {r.get('for_whom', '')} {r['note'] or ''}".lower()
                for tok in tokens
            )
        ]
    return rows


async def get_medicine_by_id(med_id: int) -> dict | None:
    await init_medicines_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM medicines WHERE id = ?", (med_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def adjust_medicine_qty(med_id: int, delta: float) -> dict | None:
    med = await get_medicine_by_id(med_id)
    if not med:
        return None
    new_qty = max(0.0, round(float(med["qty"]) + float(delta), 2))
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE medicines SET qty = ?, updated_at = ? WHERE id = ?",
            (new_qty, now_iso, med_id),
        )
        await db.commit()
    return await get_medicine_by_id(med_id)


async def update_medicine_fields(
    med_id: int,
    qty: float | None = None,
    unit: str | None = None,
    expiry_date: str | None = None,
    expiry_label: str | None = None,
    update_expiry: bool = False,
    note: str | None = None,
    reset_opened: bool = False,
    for_whom: str | None = None,
    active_substance: str | None = None,
) -> dict | None:
    med = await get_medicine_by_id(med_id)
    if not med:
        return None

    new_qty = max(0.0, float(qty)) if qty is not None else med["qty"]
    new_unit = (unit.strip() or med["unit"]) if unit is not None else med["unit"]
    new_exp_date = expiry_date if update_expiry else med["expiry_date"]
    new_exp_label = expiry_label if update_expiry else med["expiry_label"]
    new_note = note.strip() if note is not None else (med["note"] or "")
    new_for_whom = (for_whom.strip() or "Общее") if for_whom is not None else (med.get("for_whom") or "Общее")
    if active_substance is not None:
        new_substance = active_substance.strip() or None
    else:
        new_substance = med.get("active_substance")
    new_low_thr = 0.0 if new_unit.lower().startswith("мл") else 2.0
    now_iso = datetime.now().isoformat()

    if reset_opened:
        new_opened_at = None
        new_open_days = None
        new_open_exp = None
    else:
        new_opened_at = med.get("opened_at")
        new_open_days = med.get("open_shelf_days")
        new_open_exp = med.get("open_expiry_date")

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE medicines
            SET qty = ?, unit = ?, low_threshold = ?, expiry_date = ?, expiry_label = ?,
                note = ?, for_whom = ?, active_substance = ?,
                opened_at = ?, open_shelf_days = ?, open_expiry_date = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_qty, new_unit, new_low_thr, new_exp_date, new_exp_label,
                new_note, new_for_whom, new_substance,
                new_opened_at, new_open_days, new_open_exp, now_iso, med_id,
            ),
        )
        await db.commit()
    return await get_medicine_by_id(med_id)


async def delete_medicine(med_id: int) -> dict | None:
    med = await get_medicine_by_id(med_id)
    if not med:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM medicines WHERE id = ?", (med_id,))
        await db.commit()
    return med


# --- Список покупок лекарств ---

async def add_med_shopping_item(
    name: str,
    added_by: int,
    qty_note: str = "",
    note: str = "",
    medicine_id: int | None = None,
) -> tuple[int, bool]:
    """Возвращает (id, создано_ли_заново). Если позиция уже есть в активном списке, дубль не создаёт."""
    await init_medicines_tables()
    target = name.strip().lower()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT id, name FROM med_shopping WHERE status = 'active'")
        for r in await cur.fetchall():
            if str(r["name"]).strip().lower() == target:
                return int(r["id"]), False

        cur = await db.execute(
            """
            INSERT INTO med_shopping (medicine_id, name, qty_note, note, added_by, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'active', ?)
            """,
            (medicine_id, name.strip(), qty_note.strip(), note.strip(), added_by, datetime.now().isoformat()),
        )
        await db.commit()
        return cur.lastrowid, True


async def get_active_med_shopping() -> list[dict]:
    await init_medicines_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM med_shopping WHERE status = 'active' ORDER BY id ASC")
        return [dict(r) for r in await cur.fetchall()]


async def get_med_shopping_by_id(item_id: int) -> dict | None:
    await init_medicines_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM med_shopping WHERE id = ?", (item_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_med_shopping_status(item_id: int, status: str) -> dict | None:
    item = await get_med_shopping_by_id(item_id)
    if not item or item["status"] != "active":
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE med_shopping SET status = ? WHERE id = ?", (status, item_id))
        await db.commit()
    return item


# --- Дедупликация уведомлений по сроку годности ---

async def is_med_alert_sent(alert_key: str) -> bool:
    await init_medicines_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM med_alerts WHERE alert_key = ?", (alert_key,))
        return (await cur.fetchone()) is not None


async def mark_med_alert_sent(alert_key: str):
    await init_medicines_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO med_alerts (alert_key, sent_at) VALUES (?, ?)",
            (alert_key, datetime.now().isoformat()),
        )
        await db.commit()


async def set_medicine_opened(med_id: int, opened_at_iso: str, shelf_days: int) -> dict | None:
    from datetime import date, timedelta
    await init_medicines_tables()
    med = await get_medicine_by_id(med_id)
    if not med:
        return None
    open_dt = date.fromisoformat(opened_at_iso)
    open_exp_dt = open_dt + timedelta(days=int(shelf_days))
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE medicines
            SET opened_at = ?, open_shelf_days = ?, open_expiry_date = ?, updated_at = ?
            WHERE id = ?
            """,
            (open_dt.isoformat(), int(shelf_days), open_exp_dt.isoformat(), now_iso, med_id),
        )
        await db.commit()
    return await get_medicine_by_id(med_id)


async def update_medicine_opened_date(med_id: int, opened_at_iso: str) -> dict | None:
    med = await get_medicine_by_id(med_id)
    if not med or not med.get("open_shelf_days"):
        return None
    return await set_medicine_opened(med_id, opened_at_iso, int(med["open_shelf_days"]))


async def clear_medicine_opened(med_id: int) -> dict | None:
    await init_medicines_tables()
    med = await get_medicine_by_id(med_id)
    if not med:
        return None
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE medicines
            SET opened_at = NULL, open_shelf_days = NULL, open_expiry_date = NULL, updated_at = ?
            WHERE id = ?
            """,
            (now_iso, med_id),
        )
        await db.commit()
    return await get_medicine_by_id(med_id)


async def init_med_courses_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS med_courses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_id INTEGER,
                med_name TEXT NOT NULL,
                dose_qty REAL NOT NULL DEFAULT 1,
                dose_label TEXT NOT NULL DEFAULT '1 шт.',
                times_csv TEXT NOT NULL,
                total_days INTEGER,
                start_date TEXT NOT NULL,
                end_date TEXT,
                recipient_id INTEGER NOT NULL DEFAULT 0,
                recipient_label TEXT NOT NULL,
                creator_id INTEGER NOT NULL,
                note TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS med_course_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER NOT NULL,
                scheduled_date TEXT NOT NULL,
                scheduled_time TEXT NOT NULL,
                reminded_at TEXT,
                taken_at TEXT,
                taken_by INTEGER,
                skipped INTEGER NOT NULL DEFAULT 0,
                deducted_qty REAL NOT NULL DEFAULT 0,
                UNIQUE(course_id, scheduled_date, scheduled_time)
            )
        """)
        await db.commit()


async def add_med_course(
    medicine_id: int | None,
    med_name: str,
    dose_qty: float,
    dose_label: str,
    times_list: list[str],
    total_days: int | None,
    recipient_id: int,
    recipient_label: str,
    creator_id: int,
    note: str = "",
) -> int:
    from datetime import date, timedelta
    await init_med_courses_tables()
    now = datetime.now()
    start_dt = date.today()
    end_iso = (
        (start_dt + timedelta(days=int(total_days) - 1)).isoformat()
        if total_days
        else None
    )
    times_csv = ",".join(sorted(set(times_list)))

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO med_courses (
                medicine_id, med_name, dose_qty, dose_label, times_csv,
                total_days, start_date, end_date, recipient_id, recipient_label,
                creator_id, note, status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                medicine_id,
                med_name.strip(),
                float(dose_qty),
                dose_label.strip(),
                times_csv,
                int(total_days) if total_days else None,
                start_dt.isoformat(),
                end_iso,
                int(recipient_id),
                recipient_label.strip(),
                int(creator_id),
                note.strip(),
                now.isoformat(),
            ),
        )
        await db.commit()
        return cur.lastrowid


async def get_med_courses(include_finished: bool = False) -> list[dict]:
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if include_finished:
            cur = await db.execute(
                "SELECT * FROM med_courses WHERE status != 'deleted' ORDER BY id DESC"
            )
        else:
            cur = await db.execute(
                "SELECT * FROM med_courses WHERE status IN ('active', 'paused') ORDER BY id DESC"
            )
        return [dict(r) for r in await cur.fetchall()]


async def get_med_course_by_id(course_id: int) -> dict | None:
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM med_courses WHERE id = ?", (course_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def set_med_course_status(course_id: int, status: str) -> dict | None:
    await init_med_courses_tables()
    course = await get_med_course_by_id(course_id)
    if not course:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE med_courses SET status = ? WHERE id = ?",
            (status, course_id),
        )
        await db.commit()
    return await get_med_course_by_id(course_id)


async def unlink_courses_for_medicine(medicine_id: int):
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE med_courses SET medicine_id = NULL WHERE medicine_id = ?",
            (medicine_id,),
        )
        await db.commit()


async def get_med_course_stats(course_id: int) -> dict:
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT
                SUM(CASE WHEN taken_at IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN skipped = 1 THEN 1 ELSE 0 END),
                MAX(taken_at)
            FROM med_course_logs
            WHERE course_id = ?
            """,
            (course_id,),
        )
        row = await cur.fetchone()
        return {
            "taken": int(row[0] or 0),
            "skipped": int(row[1] or 0),
            "last_taken_at": row[2],
        }


async def create_or_get_course_log(
    course_id: int, scheduled_date: str, scheduled_time: str
) -> dict:
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute(
            """
            INSERT OR IGNORE INTO med_course_logs (course_id, scheduled_date, scheduled_time)
            VALUES (?, ?, ?)
            """,
            (course_id, scheduled_date, scheduled_time),
        )
        await db.commit()
        cur = await db.execute(
            """
            SELECT * FROM med_course_logs
            WHERE course_id = ? AND scheduled_date = ? AND scheduled_time = ?
            """,
            (course_id, scheduled_date, scheduled_time),
        )
        return dict(await cur.fetchone())


async def mark_course_log_reminded(log_id: int):
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE med_course_logs SET reminded_at = ? WHERE id = ?",
            (datetime.now().isoformat(), log_id),
        )
        await db.commit()


async def get_course_log_by_id(log_id: int) -> dict | None:
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM med_course_logs WHERE id = ?", (log_id,))
        row = await cur.fetchone()
        return dict(row) if row else None


async def take_course_log(log_id: int, user_id: int) -> tuple[dict | None, dict | None, bool]:
    """Атомарно отмечает приём и списывает dose_qty из аптечки.
    Возвращает (log, updated_med, success)."""
    await init_med_courses_tables()
    await init_medicines_tables()
    now_iso = datetime.now().isoformat()
    med_id = None

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            UPDATE med_course_logs
            SET taken_at = ?, taken_by = ?
            WHERE id = ? AND taken_at IS NULL AND skipped = 0
            """,
            (now_iso, user_id, log_id),
        )
        if cur.rowcount == 0:
            cur_ex = await db.execute("SELECT * FROM med_course_logs WHERE id = ?", (log_id,))
            ex = await cur_ex.fetchone()
            return (dict(ex) if ex else None), None, False

        cur_log = await db.execute("SELECT * FROM med_course_logs WHERE id = ?", (log_id,))
        log_row = dict(await cur_log.fetchone())

        cur_c = await db.execute("SELECT * FROM med_courses WHERE id = ?", (log_row["course_id"],))
        course_row = await cur_c.fetchone()
        if course_row and course_row["medicine_id"] and float(course_row["dose_qty"]) > 0:
            med_id = int(course_row["medicine_id"])
            dose = float(course_row["dose_qty"])
            cur_m = await db.execute(
                "UPDATE medicines SET qty = MAX(0, ROUND(qty - ?, 2)), updated_at = ? WHERE id = ?",
                (dose, now_iso, med_id),
            )
            if cur_m.rowcount > 0:
                await db.execute(
                    "UPDATE med_course_logs SET deducted_qty = ? WHERE id = ?",
                    (dose, log_id),
                )
        await db.commit()

        cur_log2 = await db.execute("SELECT * FROM med_course_logs WHERE id = ?", (log_id,))
        final_log = dict(await cur_log2.fetchone())

    updated_med = await get_medicine_by_id(med_id) if med_id else None
    return final_log, updated_med, True


async def skip_course_log(log_id: int) -> tuple[dict | None, bool]:
    await init_med_courses_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            UPDATE med_course_logs
            SET skipped = 1
            WHERE id = ? AND taken_at IS NULL AND skipped = 0
            """,
            (log_id,),
        )
        await db.commit()
        cur_log = await db.execute("SELECT * FROM med_course_logs WHERE id = ?", (log_id,))
        row = await cur_log.fetchone()
        return (dict(row) if row else None), (cur.rowcount > 0)


async def record_manual_course_intake(course_id: int, user_id: int) -> tuple[dict | None, dict | None]:
    """Внеочередная отметка приёма прямо из карточки курса с автосписанием."""
    await init_med_courses_tables()
    await init_medicines_tables()
    course = await get_med_course_by_id(course_id)
    if not course:
        return None, None

    now = datetime.now()
    slot_date = now.date().isoformat()
    slot_time = f"m{now.strftime('%H%M%S')}"
    now_iso = now.isoformat()
    med_id = int(course["medicine_id"]) if course.get("medicine_id") else None
    deducted = 0.0

    async with aiosqlite.connect(DB_PATH) as db:
        if med_id and float(course["dose_qty"]) > 0:
            dose = float(course["dose_qty"])
            cur_m = await db.execute(
                "UPDATE medicines SET qty = MAX(0, ROUND(qty - ?, 2)), updated_at = ? WHERE id = ?",
                (dose, now_iso, med_id),
            )
            if cur_m.rowcount > 0:
                deducted = dose

        cur = await db.execute(
            """
            INSERT INTO med_course_logs
                (course_id, scheduled_date, scheduled_time, reminded_at, taken_at, taken_by, deducted_qty)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (course_id, slot_date, slot_time, now_iso, now_iso, user_id, deducted),
        )
        await db.commit()
        log_id = cur.lastrowid

    log_obj = await get_course_log_by_id(log_id)
    updated_med = await get_medicine_by_id(med_id) if med_id else None
    return log_obj, updated_med


async def init_med_photos_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS medicine_photos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medicine_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_type TEXT NOT NULL DEFAULT 'photo',
                kind TEXT NOT NULL DEFAULT 'box',
                caption TEXT,
                added_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.commit()


async def add_medicine_photo(
    medicine_id: int,
    file_id: str,
    file_type: str,
    kind: str,
    caption: str,
    added_by: int,
) -> int:
    await init_med_photos_table()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO medicine_photos (medicine_id, file_id, file_type, kind, caption, added_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(medicine_id),
                file_id.strip(),
                file_type.strip(),
                kind.strip(),
                (caption or "").strip(),
                int(added_by),
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return cur.lastrowid


async def get_medicine_photos(medicine_id: int) -> list[dict]:
    await init_med_photos_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM medicine_photos WHERE medicine_id = ? ORDER BY id ASC",
            (int(medicine_id),),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_medicine_photo_by_id(photo_id: int) -> dict | None:
    await init_med_photos_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM medicine_photos WHERE id = ?",
            (int(photo_id),),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_med_photo_count(medicine_id: int) -> int:
    await init_med_photos_table()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM medicine_photos WHERE medicine_id = ?",
            (int(medicine_id),),
        )
        return int((await cur.fetchone())[0])


async def delete_medicine_photo(photo_id: int) -> dict | None:
    await init_med_photos_table()
    photo = await get_medicine_photo_by_id(photo_id)
    if not photo:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM medicine_photos WHERE id = ?", (int(photo_id),))
        await db.commit()
    return photo


async def delete_medicine_photos(medicine_id: int):
    await init_med_photos_table()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM medicine_photos WHERE medicine_id = ?",
            (int(medicine_id),),
        )
        await db.commit()


async def init_travel_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS travel_trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_sig TEXT UNIQUE NOT NULL,
                member TEXT,
                plan TEXT,
                dates TEXT,
                days TEXT,
                note TEXT,
                force_sea INTEGER NOT NULL DEFAULT 0,
                packed_csv TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
        """)
        await db.commit()


async def get_or_create_travel_trip(trip: dict) -> dict:
    await init_travel_tables()
    sig = trip["trip_sig"]
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM travel_trips WHERE trip_sig = ?", (sig,))
        row = await cur.fetchone()
        if row:
            await db.execute(
                """
                UPDATE travel_trips
                SET member = ?, plan = ?, dates = ?, days = ?, note = ?, force_sea = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(trip.get("member") or ""),
                    str(trip.get("plan") or ""),
                    str(trip.get("dates") or ""),
                    str(trip.get("days") or ""),
                    str(trip.get("note") or ""),
                    int(bool(trip.get("force_sea"))),
                    now_iso,
                    row["id"],
                ),
            )
            await db.commit()
            cur2 = await db.execute("SELECT * FROM travel_trips WHERE id = ?", (row["id"],))
            return dict(await cur2.fetchone())

        cur = await db.execute(
            """
            INSERT INTO travel_trips (trip_sig, member, plan, dates, days, note, force_sea, packed_csv, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)
            """,
            (
                sig,
                str(trip.get("member") or ""),
                str(trip.get("plan") or ""),
                str(trip.get("dates") or ""),
                str(trip.get("days") or ""),
                str(trip.get("note") or ""),
                int(bool(trip.get("force_sea"))),
                now_iso,
            ),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM travel_trips WHERE id = ?", (cur.lastrowid,))
        return dict(await cur2.fetchone())


async def get_travel_trip_by_id(trip_id: int) -> dict | None:
    await init_travel_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM travel_trips WHERE id = ?", (int(trip_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


def _parse_packed_csv(csv_str: str | None) -> set[str]:
    return {k.strip() for k in (csv_str or "").split(",") if k.strip()}


async def toggle_travel_packed_key(trip_id: int, item_key: str) -> set[str] | None:
    trip = await get_travel_trip_by_id(trip_id)
    if not trip:
        return None
    packed = _parse_packed_csv(trip.get("packed_csv"))
    if item_key in packed:
        packed.remove(item_key)
    else:
        packed.add(item_key)
    new_csv = ",".join(sorted(packed))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE travel_trips SET packed_csv = ?, updated_at = ? WHERE id = ?",
            (new_csv, datetime.now().isoformat(), int(trip_id)),
        )
        await db.commit()
    return packed


async def set_travel_packed_keys(trip_id: int, keys: list[str]) -> set[str] | None:
    trip = await get_travel_trip_by_id(trip_id)
    if not trip:
        return None
    packed = {k.strip() for k in keys if k.strip()}
    new_csv = ",".join(sorted(packed))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE travel_trips SET packed_csv = ?, updated_at = ? WHERE id = ?",
            (new_csv, datetime.now().isoformat(), int(trip_id)),
        )
        await db.commit()
    return packed


async def init_travel_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS travel_trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_sig TEXT UNIQUE NOT NULL,
                member TEXT,
                plan TEXT,
                dates TEXT,
                days TEXT,
                note TEXT,
                force_sea INTEGER NOT NULL DEFAULT 0,
                packed_csv TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
        """)
        await db.commit()


async def get_or_create_travel_trip(trip: dict) -> dict:
    await init_travel_tables()
    sig = trip["trip_sig"]
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM travel_trips WHERE trip_sig = ?", (sig,))
        row = await cur.fetchone()
        if row:
            await db.execute(
                """
                UPDATE travel_trips
                SET member = ?, plan = ?, dates = ?, days = ?, note = ?, force_sea = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(trip.get("member") or ""),
                    str(trip.get("plan") or ""),
                    str(trip.get("dates") or ""),
                    str(trip.get("days") or ""),
                    str(trip.get("note") or ""),
                    int(bool(trip.get("force_sea"))),
                    now_iso,
                    row["id"],
                ),
            )
            await db.commit()
            cur2 = await db.execute("SELECT * FROM travel_trips WHERE id = ?", (row["id"],))
            return dict(await cur2.fetchone())

        cur = await db.execute(
            """
            INSERT INTO travel_trips (trip_sig, member, plan, dates, days, note, force_sea, packed_csv, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)
            """,
            (
                sig,
                str(trip.get("member") or ""),
                str(trip.get("plan") or ""),
                str(trip.get("dates") or ""),
                str(trip.get("days") or ""),
                str(trip.get("note") or ""),
                int(bool(trip.get("force_sea"))),
                now_iso,
            ),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM travel_trips WHERE id = ?", (cur.lastrowid,))
        return dict(await cur2.fetchone())


async def get_travel_trip_by_id(trip_id: int) -> dict | None:
    await init_travel_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM travel_trips WHERE id = ?", (int(trip_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


def _parse_packed_csv(csv_str: str | None) -> set[str]:
    return {k.strip() for k in (csv_str or "").split(",") if k.strip()}


async def toggle_travel_packed_key(trip_id: int, item_key: str) -> set[str] | None:
    trip = await get_travel_trip_by_id(trip_id)
    if not trip:
        return None
    packed = _parse_packed_csv(trip.get("packed_csv"))
    if item_key in packed:
        packed.remove(item_key)
    else:
        packed.add(item_key)
    new_csv = ",".join(sorted(packed))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE travel_trips SET packed_csv = ?, updated_at = ? WHERE id = ?",
            (new_csv, datetime.now().isoformat(), int(trip_id)),
        )
        await db.commit()
    return packed


async def set_travel_packed_keys(trip_id: int, keys: list[str]) -> set[str] | None:
    trip = await get_travel_trip_by_id(trip_id)
    if not trip:
        return None
    packed = {k.strip() for k in keys if k.strip()}
    new_csv = ",".join(sorted(packed))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE travel_trips SET packed_csv = ?, updated_at = ? WHERE id = ?",
            (new_csv, datetime.now().isoformat(), int(trip_id)),
        )
        await db.commit()
    return packed


async def init_health_docs_table():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS health_docs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                year INTEGER NOT NULL,
                doc_date TEXT,
                doc_type TEXT NOT NULL DEFAULT 'receipt',
                patient TEXT NOT NULL DEFAULT 'Общее',
                title TEXT,
                amount REAL,
                file_id TEXT NOT NULL,
                file_type TEXT NOT NULL DEFAULT 'photo',
                sheet_row INTEGER,
                added_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.commit()


async def add_health_doc(
    year: int,
    doc_date: str | None,
    doc_type: str,
    patient: str,
    title: str,
    amount: float | None,
    file_id: str,
    file_type: str,
    added_by: int,
    sheet_row: int | None = None,
) -> int:
    await init_health_docs_table()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO health_docs
                (year, doc_date, doc_type, patient, title, amount, file_id, file_type, sheet_row, added_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(year),
                doc_date,
                (doc_type or "receipt").strip(),
                (patient or "Общее").strip() or "Общее",
                (title or "").strip(),
                float(amount) if (amount is not None and float(amount) > 0) else None,
                file_id.strip(),
                file_type.strip(),
                int(sheet_row) if sheet_row else None,
                int(added_by),
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return cur.lastrowid


async def get_health_docs(
    year: int | None = None,
    doc_type: str | None = None,
) -> list[dict]:
    await init_health_docs_table()
    clauses = []
    params = []
    if year is not None:
        clauses.append("year = ?")
        params.append(int(year))
    if doc_type and doc_type != "all":
        clauses.append("doc_type = ?")
        params.append(doc_type.strip())

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT * FROM health_docs {where_sql} ORDER BY COALESCE(doc_date, created_at) ASC, id ASC",
            tuple(params),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_health_doc_by_id(doc_id: int) -> dict | None:
    await init_health_docs_table()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM health_docs WHERE id = ?", (int(doc_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_health_doc_years() -> list[int]:
    await init_health_docs_table()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT DISTINCT year FROM health_docs ORDER BY year DESC")
        return [int(r[0]) for r in await cur.fetchall() if r[0]]


async def get_health_docs_summary(year: int) -> dict:
    docs = await get_health_docs(year=year)
    by_type = {"receipt": 0, "rx": 0, "cert": 0, "other": 0}
    docs_amount = 0.0
    docs_with_amount = 0
    for d in docs:
        t = d.get("doc_type") or "other"
        by_type[t] = by_type.get(t, 0) + 1
        if d.get("amount") and float(d["amount"]) > 0:
            docs_amount += float(d["amount"])
            docs_with_amount += 1
    return {
        "total_docs": len(docs),
        "by_type": by_type,
        "docs_amount": docs_amount,
        "docs_with_amount": docs_with_amount,
    }


async def delete_health_doc(doc_id: int) -> dict | None:
    await init_health_docs_table()
    doc = await get_health_doc_by_id(doc_id)
    if not doc:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM health_docs WHERE id = ?", (int(doc_id),))
        await db.commit()
    return doc


async def init_goals_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS annual_goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                year INTEGER NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Другое',
                owner TEXT NOT NULL DEFAULT 'Общее',
                note TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                creator_id INTEGER,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                completed_by INTEGER
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS goal_alerts (
                alert_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS goal_progress_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_id INTEGER NOT NULL,
                delta INTEGER NOT NULL DEFAULT 1,
                item_note TEXT,
                logged_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        cur_gcols = await db.execute("PRAGMA table_info(annual_goals)")
        gcols = {row[1] for row in await cur_gcols.fetchall()}
        if "target_count" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN target_count INTEGER")
        if "current_count" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN current_count INTEGER NOT NULL DEFAULT 0")
        if "count_unit" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN count_unit TEXT")
        if "goal_type" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN goal_type TEXT NOT NULL DEFAULT 'standard'")
        if "weekly_target" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN weekly_target INTEGER")
        if "schedule_days" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN schedule_days TEXT")
        if "reminder_time" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN reminder_time TEXT")
        if "session_tags_csv" not in gcols:
            await db.execute("ALTER TABLE annual_goals ADD COLUMN session_tags_csv TEXT")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS goal_rhythm_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_id INTEGER NOT NULL,
                log_date TEXT NOT NULL,
                scheduled_time TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                tag TEXT,
                note TEXT,
                reminded_at TEXT,
                logged_by INTEGER,
                logged_at TEXT,
                UNIQUE(goal_id, log_date, scheduled_time)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS goal_stages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                is_done INTEGER NOT NULL DEFAULT 0,
                done_at TEXT,
                done_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.commit()


async def add_annual_goal(
    year: int,
    title: str,
    category: str = "Другое",
    owner: str = "Общее",
    note: str = "",
    creator_id: int | None = None,
    target_count: int | None = None,
    count_unit: str = "",
    goal_type: str = "standard",
    weekly_target: int | None = None,
    schedule_days: str | None = None,
    reminder_time: str | None = None,
    session_tags_csv: str | None = None,
) -> int:
    await init_goals_tables()
    tgt = int(target_count) if (target_count and int(target_count) > 0) else None
    unit_clean = (count_unit or "").strip() if tgt else ""
    gtype = goal_type if goal_type in ("standard", "rhythm", "project") else "standard"
    wt = max(1, min(7, int(weekly_target))) if (gtype == "rhythm" and weekly_target) else None
    days_clean = (schedule_days or "").strip() if gtype == "rhythm" else None
    rtime_clean = (reminder_time or "").strip() or None if gtype == "rhythm" else None
    tags_clean = (session_tags_csv or "").strip() if gtype == "rhythm" else None
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO annual_goals
                (year, title, category, owner, note, status, creator_id, created_at,
                 target_count, current_count, count_unit,
                 goal_type, weekly_target, schedule_days, reminder_time, session_tags_csv)
            VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(year),
                title.strip(),
                (category or "Другое").strip() or "Другое",
                (owner or "Общее").strip() or "Общее",
                (note or "").strip(),
                creator_id,
                datetime.now().isoformat(),
                tgt,
                unit_clean,
                gtype,
                wt,
                days_clean,
                rtime_clean,
                tags_clean,
            ),
        )
        await db.commit()
        return cur.lastrowid


async def get_annual_goals(
    year: int,
    owner: str | None = None,
    status: str | None = None,
) -> list[dict]:
    await init_goals_tables()
    clauses = ["year = ?", "status != 'deleted'"]
    params: list = [int(year)]

    if owner and owner != "all":
        clauses.append("LOWER(owner) = ?")
        params.append(owner.strip().lower())
    if status in ("active", "done"):
        clauses.append("status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT * FROM annual_goals
            WHERE {where_sql}
            ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, id ASC
            """,
            tuple(params),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_annual_goal_by_id(goal_id: int) -> dict | None:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM annual_goals WHERE id = ? AND status != 'deleted'",
            (int(goal_id),),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_goal_years() -> list[int]:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT DISTINCT year FROM annual_goals WHERE status != 'deleted' ORDER BY year ASC"
        )
        return [int(r[0]) for r in await cur.fetchall() if r[0]]


async def complete_annual_goal(goal_id: int, completed_by: int) -> dict | None:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE annual_goals
            SET status = 'done',
                current_count = CASE
                    WHEN target_count IS NOT NULL AND target_count > 0 AND current_count < target_count
                    THEN target_count
                    ELSE current_count
                END,
                completed_at = ?,
                completed_by = ?
            WHERE id = ? AND status = 'active'
            """,
            (datetime.now().isoformat(), int(completed_by), int(goal_id)),
        )
        await db.commit()
        if cur.rowcount == 0:
            return None
    return await get_annual_goal_by_id(goal_id)


async def reopen_annual_goal(goal_id: int) -> dict | None:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            UPDATE annual_goals
            SET status = 'active', completed_at = NULL, completed_by = NULL
            WHERE id = ? AND status = 'done'
            """,
            (int(goal_id),),
        )
        await db.commit()
        if cur.rowcount == 0:
            return None
    return await get_annual_goal_by_id(goal_id)


async def update_annual_goal_field(goal_id: int, field: str, value: str) -> dict | None:
    if field not in ("title", "category", "owner", "note"):
        return None
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"UPDATE annual_goals SET {field} = ? WHERE id = ? AND status != 'deleted'",
            ((value or "").strip(), int(goal_id)),
        )
        await db.commit()
        if cur.rowcount == 0:
            return None
    return await get_annual_goal_by_id(goal_id)


async def delete_annual_goal(goal_id: int) -> dict | None:
    goal = await get_annual_goal_by_id(goal_id)
    if not goal:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE annual_goals SET status = 'deleted' WHERE id = ?",
            (int(goal_id),),
        )
        await db.commit()
    return goal


async def carry_over_goals_to_year(
    from_year: int, to_year: int, creator_id: int
) -> tuple[int, int]:
    """Копирует невыполненные цели из from_year в to_year без дубликатов (счётчики с 0, этапы проектов переносятся)."""
    await init_goals_tables()
    src_active = await get_annual_goals(from_year, status="active")
    dst_all = await get_annual_goals(to_year)
    existing_titles = {g["title"].strip().lower() for g in dst_all}

    copied = 0
    skipped = 0
    now_iso = datetime.now().isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        for g in src_active:
            key = g["title"].strip().lower()
            if key in existing_titles:
                skipped += 1
                continue
            cur_new = await db.execute(
                """
                INSERT INTO annual_goals
                    (year, title, category, owner, note, status, creator_id, created_at,
                     target_count, current_count, count_unit,
                     goal_type, weekly_target, schedule_days, reminder_time, session_tags_csv)
                VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(to_year),
                    g["title"].strip(),
                    g.get("category") or "Другое",
                    g.get("owner") or "Общее",
                    g.get("note") or "",
                    int(creator_id),
                    now_iso,
                    g.get("target_count"),
                    g.get("count_unit") or "",
                    g.get("goal_type") or "standard",
                    g.get("weekly_target"),
                    g.get("schedule_days"),
                    g.get("reminder_time"),
                    g.get("session_tags_csv"),
                ),
            )
            new_gid = cur_new.lastrowid
            if (g.get("goal_type") or "standard") == "project":
                cur_st = await db.execute(
                    """
                    SELECT title FROM goal_stages
                    WHERE goal_id = ? AND is_done = 0
                    ORDER BY sort_order ASC, id ASC
                    """,
                    (int(g["id"]),),
                )
                rem_stages = await cur_st.fetchall()
                for idx_s, s_row in enumerate(rem_stages, start=1):
                    await db.execute(
                        """
                        INSERT INTO goal_stages (goal_id, title, sort_order, is_done, created_at)
                        VALUES (?, ?, ?, 0, ?)
                        """,
                        (new_gid, s_row[0], idx_s, now_iso),
                    )
            existing_titles.add(key)
            copied += 1
        await db.commit()
    return copied, skipped


async def get_annual_goals_summary(year: int) -> dict:
    all_goals = await get_annual_goals(year)
    proj_ids = [g["id"] for g in all_goals if (g.get("goal_type") or "standard") == "project"]
    if proj_ids:
        st_map = await get_project_stages_stats_map(proj_ids)
        for g in all_goals:
            if g["id"] in st_map:
                g["stage_done"] = st_map[g["id"]]["done"]
                g["stage_total"] = st_map[g["id"]]["total"]
                g["stage_next"] = st_map[g["id"]]["next_title"]

    done_items = [g for g in all_goals if g["status"] == "done"]
    active_items = [g for g in all_goals if g["status"] == "active"]
    done_items.sort(key=lambda x: x.get("completed_at") or "")

    by_owner: dict[str, dict] = {}
    by_category: dict[str, dict] = {}
    for g in all_goals:
        ow = g.get("owner") or "Общее"
        cat = g.get("category") or "Другое"
        by_owner.setdefault(ow, {"done": 0, "total": 0})
        by_owner[ow]["total"] += 1
        by_category.setdefault(cat, {"done": 0, "total": 0})
        by_category[cat]["total"] += 1
        if g["status"] == "done":
            by_owner[ow]["done"] += 1
            by_category[cat]["done"] += 1

    total = len(all_goals)
    done = len(done_items)
    pct = (done / total * 100.0) if total > 0 else 0.0

    return {
        "year": int(year),
        "total": total,
        "done": done,
        "active": len(active_items),
        "pct": pct,
        "by_owner": by_owner,
        "by_category": by_category,
        "done_items": done_items,
        "active_items": active_items,
    }


async def is_goal_alert_sent(alert_key: str) -> bool:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM goal_alerts WHERE alert_key = ?", (alert_key,)
        )
        return (await cur.fetchone()) is not None


async def mark_goal_alert_sent(alert_key: str):
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO goal_alerts (alert_key, sent_at) VALUES (?, ?)",
            (alert_key, datetime.now().isoformat()),
        )
        await db.commit()


async def set_annual_goal_counter(
    goal_id: int,
    target_count: int | None,
    count_unit: str | None = None,
    current_count: int | None = None,
    user_id: int | None = None,
) -> tuple[dict | None, dict]:
    """Задаёт/обновляет/убирает счётчик у цели. Возвращает (updated_goal, meta)."""
    await init_goals_tables()
    meta = {"auto_completed": False, "auto_reopened": False}
    now_iso = datetime.now().isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM annual_goals WHERE id = ? AND status != 'deleted'",
            (int(goal_id),),
        )
        row = await cur.fetchone()
        if not row:
            return None, meta
        g = dict(row)

        if target_count is None or int(target_count) <= 0:
            await db.execute(
                "UPDATE annual_goals SET target_count = NULL, count_unit = '' WHERE id = ?",
                (int(goal_id),),
            )
            await db.commit()
            return await get_annual_goal_by_id(goal_id), meta

        new_target = int(target_count)
        new_unit = (count_unit.strip() if count_unit is not None else (g.get("count_unit") or "")).strip()
        new_cur = max(0, int(current_count)) if current_count is not None else int(g.get("current_count") or 0)

        new_status = g["status"]
        new_comp_at = g.get("completed_at")
        new_comp_by = g.get("completed_by")

        if new_cur >= new_target and g["status"] == "active":
            new_status = "done"
            new_comp_at = now_iso
            new_comp_by = int(user_id) if user_id is not None else g.get("creator_id")
            meta["auto_completed"] = True
        elif new_cur < new_target and g["status"] == "done" and current_count is not None:
            new_status = "active"
            new_comp_at = None
            new_comp_by = None
            meta["auto_reopened"] = True

        await db.execute(
            """
            UPDATE annual_goals
            SET target_count = ?, count_unit = ?, current_count = ?,
                status = ?, completed_at = ?, completed_by = ?
            WHERE id = ?
            """,
            (new_target, new_unit, new_cur, new_status, new_comp_at, new_comp_by, int(goal_id)),
        )
        await db.commit()

    return await get_annual_goal_by_id(goal_id), meta


async def change_annual_goal_progress(
    goal_id: int,
    delta: int,
    user_id: int,
    item_note: str = "",
) -> tuple[dict | None, dict]:
    """Атомарно увеличивает/уменьшает счётчик цели и при наличии подписи добавляет позицию в историю."""
    await init_goals_tables()
    now_iso = datetime.now().isoformat()
    meta = {"auto_completed": False, "auto_reopened": False, "prev_count": 0, "new_count": 0}

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM annual_goals WHERE id = ? AND status != 'deleted'",
            (int(goal_id),),
        )
        row = await cur.fetchone()
        if not row:
            return None, meta
        g = dict(row)

        target = g.get("target_count")
        prev_cnt = int(g.get("current_count") or 0)
        new_cnt = max(0, prev_cnt + int(delta))
        meta["prev_count"] = prev_cnt
        meta["new_count"] = new_cnt

        new_status = g["status"]
        new_comp_at = g.get("completed_at")
        new_comp_by = g.get("completed_by")

        if target and int(target) > 0:
            if new_cnt >= int(target) and g["status"] == "active":
                new_status = "done"
                new_comp_at = now_iso
                new_comp_by = int(user_id)
                meta["auto_completed"] = True
            elif new_cnt < int(target) and g["status"] == "done" and int(delta) < 0:
                new_status = "active"
                new_comp_at = None
                new_comp_by = None
                meta["auto_reopened"] = True

        await db.execute(
            """
            UPDATE annual_goals
            SET current_count = ?, status = ?, completed_at = ?, completed_by = ?
            WHERE id = ?
            """,
            (new_cnt, new_status, new_comp_at, new_comp_by, int(goal_id)),
        )

        clean_note = (item_note or "").strip()
        if int(delta) > 0 and clean_note:
            await db.execute(
                """
                INSERT INTO goal_progress_logs (goal_id, delta, item_note, logged_by, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (int(goal_id), int(delta), clean_note, int(user_id), now_iso),
            )
        await db.commit()

    return await get_annual_goal_by_id(goal_id), meta


async def get_goal_progress_logs(goal_id: int, limit: int = 30) -> list[dict]:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT * FROM goal_progress_logs
            WHERE goal_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (int(goal_id), int(limit)),
        )
        return [dict(r) for r in await cur.fetchall()]


async def delete_goal_progress_log(log_id: int) -> tuple[dict | None, dict | None]:
    """Удаляет закрытую позицию из истории и уменьшает счётчик цели."""
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM goal_progress_logs WHERE id = ?",
            (int(log_id),),
        )
        row = await cur.fetchone()
        if not row:
            return None, None
        entry = dict(row)
        gid = int(entry["goal_id"])
        delta = int(entry.get("delta") or 1)

        await db.execute("DELETE FROM goal_progress_logs WHERE id = ?", (int(log_id),))

        cur_g = await db.execute("SELECT * FROM annual_goals WHERE id = ?", (gid,))
        g_row = await cur_g.fetchone()
        if g_row:
            g = dict(g_row)
            new_cnt = max(0, int(g.get("current_count") or 0) - delta)
            target = g.get("target_count")
            new_status = g["status"]
            new_comp_at = g.get("completed_at")
            new_comp_by = g.get("completed_by")
            if target and int(target) > 0 and new_cnt < int(target) and new_status == "done":
                new_status = "active"
                new_comp_at = None
                new_comp_by = None
            await db.execute(
                """
                UPDATE annual_goals
                SET current_count = ?, status = ?, completed_at = ?, completed_by = ?
                WHERE id = ?
                """,
                (new_cnt, new_status, new_comp_at, new_comp_by, gid),
            )
        await db.commit()
    return entry, await get_annual_goal_by_id(gid)


async def set_goal_rhythm(
    goal_id: int,
    weekly_target: int,
    schedule_days: str,
    reminder_time: str | None,
    session_tags_csv: str | None = None,
) -> dict | None:
    await init_goals_tables()
    wt = max(1, min(7, int(weekly_target)))
    days_clean = (schedule_days or "").strip()
    rtime_clean = (reminder_time or "").strip() or None
    async with aiosqlite.connect(DB_PATH) as db:
        if session_tags_csv is not None:
            await db.execute(
                """
                UPDATE annual_goals
                SET goal_type = 'rhythm', weekly_target = ?, schedule_days = ?,
                    reminder_time = ?, session_tags_csv = ?
                WHERE id = ? AND status != 'deleted'
                """,
                (wt, days_clean, rtime_clean, session_tags_csv.strip(), int(goal_id)),
            )
        else:
            await db.execute(
                """
                UPDATE annual_goals
                SET goal_type = 'rhythm', weekly_target = ?, schedule_days = ?,
                    reminder_time = ?
                WHERE id = ? AND status != 'deleted'
                """,
                (wt, days_clean, rtime_clean, int(goal_id)),
            )
        await db.commit()
    return await get_annual_goal_by_id(goal_id)


async def update_goal_rhythm_field(goal_id: int, field: str, value) -> dict | None:
    if field not in ("weekly_target", "schedule_days", "reminder_time", "session_tags_csv"):
        return None
    await init_goals_tables()
    if field == "weekly_target":
        val = max(1, min(7, int(value)))
    elif field == "reminder_time":
        val = (value or "").strip() or None
    else:
        val = (value or "").strip()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE annual_goals SET {field} = ? WHERE id = ? AND status != 'deleted'",
            (val, int(goal_id)),
        )
        await db.commit()
    return await get_annual_goal_by_id(goal_id)


async def clear_goal_rhythm(goal_id: int) -> dict | None:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE annual_goals
            SET goal_type = 'standard', weekly_target = NULL, schedule_days = NULL,
                reminder_time = NULL, session_tags_csv = NULL
            WHERE id = ? AND status != 'deleted'
            """,
            (int(goal_id),),
        )
        await db.commit()
    return await get_annual_goal_by_id(goal_id)


async def get_active_rhythm_goals() -> list[dict]:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT * FROM annual_goals
            WHERE goal_type = 'rhythm' AND status = 'active'
            ORDER BY id ASC
            """
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_rhythm_week_counts_map(goal_ids: list[int], today_date=None) -> dict[int, int]:
    from datetime import date, timedelta
    if not goal_ids:
        return {}
    await init_goals_tables()
    if today_date is None:
        today_date = date.today()
    w_start = (today_date - timedelta(days=today_date.weekday())).isoformat()
    w_end = (today_date + timedelta(days=6 - today_date.weekday())).isoformat()
    placeholders = ",".join("?" for _ in goal_ids)
    params = [int(g) for g in goal_ids] + [w_start, w_end]
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            f"""
            SELECT goal_id, COUNT(*) FROM goal_rhythm_logs
            WHERE goal_id IN ({placeholders})
              AND status = 'done'
              AND log_date BETWEEN ? AND ?
            GROUP BY goal_id
            """,
            tuple(params),
        )
        return {int(r[0]): int(r[1]) for r in await cur.fetchall()}


async def get_goal_rhythm_stats(goal_id: int, weekly_target: int = 1, today_date=None) -> dict:
    from datetime import date, timedelta
    await init_goals_tables()
    if today_date is None:
        today_date = date.today()
    wt = max(1, int(weekly_target or 1))
    w_start = today_date - timedelta(days=today_date.weekday())
    w_end = w_start + timedelta(days=6)

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM goal_rhythm_logs WHERE goal_id = ? ORDER BY log_date DESC, id DESC",
            (int(goal_id),),
        )
        rows = [dict(r) for r in await cur.fetchall()]

    week_done = 0
    week_tags: dict[str, int] = {}
    total_done = 0
    total_skipped = 0
    total_tags: dict[str, int] = {}
    by_week: dict[tuple[int, int], int] = {}

    for r in rows:
        st = r.get("status")
        if st == "skipped":
            total_skipped += 1
            continue
        if st != "done":
            continue
        total_done += 1
        tag_val = (r.get("tag") or "").strip()
        if tag_val:
            total_tags[tag_val] = total_tags.get(tag_val, 0) + 1
        try:
            d_obj = date.fromisoformat(r["log_date"])
        except Exception:
            continue
        wk_key = d_obj.isocalendar()[:2]
        by_week[wk_key] = by_week.get(wk_key, 0) + 1
        if w_start <= d_obj <= w_end:
            week_done += 1
            if tag_val:
                week_tags[tag_val] = week_tags.get(tag_val, 0) + 1

    # Серия успешных недель подряд
    streak = 0
    cur_wk = today_date.isocalendar()[:2]
    if by_week.get(cur_wk, 0) >= wt:
        streak += 1
    probe = w_start - timedelta(days=7)
    while by_week.get(probe.isocalendar()[:2], 0) >= wt:
        streak += 1
        probe -= timedelta(days=7)

    done_rows = [r for r in rows if r.get("status") == "done"]
    return {
        "week_done": week_done,
        "weekly_target": wt,
        "week_tags": week_tags,
        "total_done": total_done,
        "total_skipped": total_skipped,
        "total_tags": total_tags,
        "streak_weeks": streak,
        "recent_done": done_rows[:30],
    }


async def record_manual_rhythm_log(
    goal_id: int,
    user_id: int,
    tag: str = "",
    note: str = "",
) -> tuple[dict | None, dict | None, dict]:
    """Записывает внеочередное занятие, увеличивает current_count и проверяет target_count."""
    await init_goals_tables()
    now = datetime.now()
    log_date = now.date().isoformat()
    slot_time = f"m{now.strftime('%H%M%S%f')[:10]}"
    now_iso = now.isoformat()
    meta = {"auto_completed": False}

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur_g = await db.execute(
            "SELECT * FROM annual_goals WHERE id = ? AND status != 'deleted'",
            (int(goal_id),),
        )
        g_row = await cur_g.fetchone()
        if not g_row:
            return None, None, meta
        g = dict(g_row)

        cur = await db.execute(
            """
            INSERT INTO goal_rhythm_logs
                (goal_id, log_date, scheduled_time, status, tag, note, reminded_at, logged_by, logged_at)
            VALUES (?, ?, ?, 'done', ?, ?, ?, ?, ?)
            """,
            (
                int(goal_id), log_date, slot_time,
                (tag or "").strip() or None,
                (note or "").strip() or None,
                now_iso, int(user_id), now_iso,
            ),
        )
        log_id = cur.lastrowid

        new_cnt = int(g.get("current_count") or 0) + 1
        target = g.get("target_count")
        new_status = g["status"]
        new_comp_at = g.get("completed_at")
        new_comp_by = g.get("completed_by")
        if target and int(target) > 0 and new_cnt >= int(target) and new_status == "active":
            new_status = "done"
            new_comp_at = now_iso
            new_comp_by = int(user_id)
            meta["auto_completed"] = True

        await db.execute(
            """
            UPDATE annual_goals
            SET current_count = ?, status = ?, completed_at = ?, completed_by = ?
            WHERE id = ?
            """,
            (new_cnt, new_status, new_comp_at, new_comp_by, int(goal_id)),
        )
        await db.commit()

        cur_l = await db.execute("SELECT * FROM goal_rhythm_logs WHERE id = ?", (log_id,))
        log_obj = dict(await cur_l.fetchone())

    return log_obj, await get_annual_goal_by_id(goal_id), meta


async def create_or_get_rhythm_reminder_log(
    goal_id: int, log_date: str, scheduled_time: str
) -> dict:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute(
            """
            INSERT OR IGNORE INTO goal_rhythm_logs (goal_id, log_date, scheduled_time, status)
            VALUES (?, ?, ?, 'pending')
            """,
            (int(goal_id), log_date, scheduled_time),
        )
        await db.commit()
        cur = await db.execute(
            """
            SELECT * FROM goal_rhythm_logs
            WHERE goal_id = ? AND log_date = ? AND scheduled_time = ?
            """,
            (int(goal_id), log_date, scheduled_time),
        )
        return dict(await cur.fetchone())


async def has_rhythm_done_on_date(goal_id: int, log_date: str) -> bool:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM goal_rhythm_logs WHERE goal_id = ? AND log_date = ? AND status = 'done' LIMIT 1",
            (int(goal_id), log_date),
        )
        return (await cur.fetchone()) is not None


async def mark_rhythm_log_reminded(log_id: int, status: str | None = None):
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        if status:
            await db.execute(
                "UPDATE goal_rhythm_logs SET reminded_at = ?, status = ? WHERE id = ?",
                (datetime.now().isoformat(), status, int(log_id)),
            )
        else:
            await db.execute(
                "UPDATE goal_rhythm_logs SET reminded_at = ? WHERE id = ?",
                (datetime.now().isoformat(), int(log_id)),
            )
        await db.commit()


async def get_rhythm_log_by_id(log_id: int) -> dict | None:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM goal_rhythm_logs WHERE id = ?", (int(log_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def complete_rhythm_reminder_log(
    log_id: int, user_id: int, tag: str = ""
) -> tuple[dict | None, dict | None, bool, dict]:
    """Атомарно отмечает занятие по напоминанию как выполненное."""
    await init_goals_tables()
    now_iso = datetime.now().isoformat()
    meta = {"auto_completed": False}

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            UPDATE goal_rhythm_logs
            SET status = 'done', tag = ?, logged_by = ?, logged_at = ?
            WHERE id = ? AND status = 'pending'
            """,
            ((tag or "").strip() or None, int(user_id), now_iso, int(log_id)),
        )
        if cur.rowcount == 0:
            cur_ex = await db.execute("SELECT * FROM goal_rhythm_logs WHERE id = ?", (int(log_id),))
            ex = await cur_ex.fetchone()
            return (dict(ex) if ex else None), None, False, meta

        cur_l = await db.execute("SELECT * FROM goal_rhythm_logs WHERE id = ?", (int(log_id),))
        log_row = dict(await cur_l.fetchone())
        gid = int(log_row["goal_id"])

        cur_g = await db.execute("SELECT * FROM annual_goals WHERE id = ?", (gid,))
        g_row = await cur_g.fetchone()
        if g_row:
            g = dict(g_row)
            new_cnt = int(g.get("current_count") or 0) + 1
            target = g.get("target_count")
            new_status = g["status"]
            new_comp_at = g.get("completed_at")
            new_comp_by = g.get("completed_by")
            if target and int(target) > 0 and new_cnt >= int(target) and new_status == "active":
                new_status = "done"
                new_comp_at = now_iso
                new_comp_by = int(user_id)
                meta["auto_completed"] = True
            await db.execute(
                """
                UPDATE annual_goals
                SET current_count = ?, status = ?, completed_at = ?, completed_by = ?
                WHERE id = ?
                """,
                (new_cnt, new_status, new_comp_at, new_comp_by, gid),
            )
        await db.commit()

    return log_row, await get_annual_goal_by_id(gid), True, meta


async def skip_rhythm_reminder_log(log_id: int, user_id: int) -> tuple[dict | None, bool]:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            UPDATE goal_rhythm_logs
            SET status = 'skipped', logged_by = ?, logged_at = ?
            WHERE id = ? AND status = 'pending'
            """,
            (int(user_id), datetime.now().isoformat(), int(log_id)),
        )
        await db.commit()
        cur_l = await db.execute("SELECT * FROM goal_rhythm_logs WHERE id = ?", (int(log_id),))
        row = await cur_l.fetchone()
        return (dict(row) if row else None), (cur.rowcount > 0)


async def delete_rhythm_log(log_id: int) -> tuple[dict | None, dict | None]:
    """Удаляет занятие из журнала и уменьшает current_count, если оно было 'done'."""
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM goal_rhythm_logs WHERE id = ?", (int(log_id),))
        row = await cur.fetchone()
        if not row:
            return None, None
        entry = dict(row)
        gid = int(entry["goal_id"])
        was_done = (entry.get("status") == "done")

        await db.execute("DELETE FROM goal_rhythm_logs WHERE id = ?", (int(log_id),))

        if was_done:
            cur_g = await db.execute("SELECT * FROM annual_goals WHERE id = ?", (gid,))
            g_row = await cur_g.fetchone()
            if g_row:
                g = dict(g_row)
                new_cnt = max(0, int(g.get("current_count") or 0) - 1)
                target = g.get("target_count")
                new_status = g["status"]
                new_comp_at = g.get("completed_at")
                new_comp_by = g.get("completed_by")
                if target and int(target) > 0 and new_cnt < int(target) and new_status == "done":
                    new_status = "active"
                    new_comp_at = None
                    new_comp_by = None
                await db.execute(
                    """
                    UPDATE annual_goals
                    SET current_count = ?, status = ?, completed_at = ?, completed_by = ?
                    WHERE id = ?
                    """,
                    (new_cnt, new_status, new_comp_at, new_comp_by, gid),
                )
        await db.commit()
    return entry, await get_annual_goal_by_id(gid)


async def get_goal_stages(goal_id: int) -> list[dict]:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM goal_stages WHERE goal_id = ? ORDER BY sort_order ASC, id ASC",
            (int(goal_id),),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_project_stages_stats_map(goal_ids: list[int]) -> dict[int, dict]:
    if not goal_ids:
        return {}
    await init_goals_tables()
    placeholders = ",".join("?" for _ in goal_ids)
    out = {int(gid): {"done": 0, "total": 0, "next_title": None} for gid in goal_ids}
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT goal_id, title, is_done FROM goal_stages
            WHERE goal_id IN ({placeholders})
            ORDER BY sort_order ASC, id ASC
            """,
            tuple(int(gid) for gid in goal_ids),
        )
        for r in await cur.fetchall():
            gid = int(r["goal_id"])
            st = out[gid]
            st["total"] += 1
            if int(r["is_done"] or 0) == 1:
                st["done"] += 1
            elif st["next_title"] is None:
                st["next_title"] = str(r["title"]).strip()
    return out


async def add_goal_stages_bulk(goal_id: int, titles: list[str]) -> int:
    clean = [t.strip()[:90] for t in titles if t and t.strip()]
    if not clean:
        return 0
    await init_goals_tables()
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM goal_stages WHERE goal_id = ?",
            (int(goal_id),),
        )
        order = int((await cur.fetchone())[0] or 0)
        for title in clean:
            order += 1
            await db.execute(
                """
                INSERT INTO goal_stages (goal_id, title, sort_order, is_done, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (int(goal_id), title, order, now_iso),
            )
        await db.commit()
    return len(clean)


async def set_goal_project_mode(
    goal_id: int,
    stages: list[str] | None = None,
) -> dict | None:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE annual_goals
            SET goal_type = 'project', weekly_target = NULL, schedule_days = NULL,
                reminder_time = NULL, session_tags_csv = NULL
            WHERE id = ? AND status != 'deleted'
            """,
            (int(goal_id),),
        )
        await db.commit()

    if stages:
        existing = await get_goal_stages(goal_id)
        if not existing:
            await add_goal_stages_bulk(goal_id, stages)
    return await get_annual_goal_by_id(goal_id)


async def clear_goal_project_mode(goal_id: int) -> dict | None:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE annual_goals SET goal_type = 'standard' WHERE id = ? AND status != 'deleted'",
            (int(goal_id),),
        )
        await db.commit()
    return await get_annual_goal_by_id(goal_id)


async def toggle_goal_stage(
    stage_id: int,
    user_id: int,
) -> tuple[dict | None, dict | None, dict]:
    """Переключает статус этапа и автоматически завершает/возобновляет проектную цель."""
    await init_goals_tables()
    now_iso = datetime.now().isoformat()
    meta = {"auto_completed": False, "auto_reopened": False}

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM goal_stages WHERE id = ?", (int(stage_id),))
        row = await cur.fetchone()
        if not row:
            return None, None, meta
        st = dict(row)
        gid = int(st["goal_id"])
        new_done = 0 if int(st.get("is_done") or 0) == 1 else 1

        if new_done == 1:
            await db.execute(
                "UPDATE goal_stages SET is_done = 1, done_at = ?, done_by = ? WHERE id = ?",
                (now_iso, int(user_id), int(stage_id)),
            )
        else:
            await db.execute(
                "UPDATE goal_stages SET is_done = 0, done_at = NULL, done_by = NULL WHERE id = ?",
                (int(stage_id),),
            )

        cur_cnt = await db.execute(
            "SELECT COUNT(*), SUM(CASE WHEN is_done = 1 THEN 1 ELSE 0 END) FROM goal_stages WHERE goal_id = ?",
            (gid,),
        )
        total_st, done_st = await cur_cnt.fetchone()
        total_st = int(total_st or 0)
        done_st = int(done_st or 0)

        cur_g = await db.execute(
            "SELECT * FROM annual_goals WHERE id = ? AND status != 'deleted'",
            (gid,),
        )
        g_row = await cur_g.fetchone()
        if g_row and total_st > 0:
            g_status = g_row["status"]
            if done_st == total_st and g_status == "active":
                await db.execute(
                    "UPDATE annual_goals SET status = 'done', completed_at = ?, completed_by = ? WHERE id = ?",
                    (now_iso, int(user_id), gid),
                )
                meta["auto_completed"] = True
            elif done_st < total_st and g_status == "done":
                await db.execute(
                    "UPDATE annual_goals SET status = 'active', completed_at = NULL, completed_by = NULL WHERE id = ?",
                    (gid,),
                )
                meta["auto_reopened"] = True

        await db.commit()
        cur_st2 = await db.execute("SELECT * FROM goal_stages WHERE id = ?", (int(stage_id),))
        updated_st = dict(await cur_st2.fetchone())

    return updated_st, await get_annual_goal_by_id(gid), meta


async def move_goal_stage(stage_id: int, direction: int) -> dict | None:
    """direction: -1 (вверх), +1 (вниз). Нормализует sort_order и меняет местами соседей."""
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM goal_stages WHERE id = ?", (int(stage_id),))
        row = await cur.fetchone()
        if not row:
            return None
        gid = int(row["goal_id"])
        cur_all = await db.execute(
            "SELECT * FROM goal_stages WHERE goal_id = ? ORDER BY sort_order ASC, id ASC",
            (gid,),
        )
        stages = [dict(r) for r in await cur_all.fetchall()]
        pos = next((i for i, s in enumerate(stages) if s["id"] == int(stage_id)), None)
        if pos is None:
            return None
        new_pos = pos + int(direction)
        if not (0 <= new_pos < len(stages)):
            return await get_annual_goal_by_id(gid)
        stages[pos], stages[new_pos] = stages[new_pos], stages[pos]
        for idx, s in enumerate(stages, start=1):
            await db.execute(
                "UPDATE goal_stages SET sort_order = ? WHERE id = ?",
                (idx, int(s["id"])),
            )
        await db.commit()
    return await get_annual_goal_by_id(gid)


async def delete_goal_stage(stage_id: int) -> tuple[dict | None, dict | None]:
    await init_goals_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM goal_stages WHERE id = ?", (int(stage_id),))
        row = await cur.fetchone()
        if not row:
            return None, None
        st = dict(row)
        gid = int(st["goal_id"])
        await db.execute("DELETE FROM goal_stages WHERE id = ?", (int(stage_id),))
        await db.commit()
    return st, await get_annual_goal_by_id(gid)


async def get_weekly_goals_digest(today_date=None) -> dict:
    """Собирает краткую сводку активных ритм-целей и проектов за текущий год для воскресного отчёта."""
    from datetime import date
    if today_date is None:
        today_date = date.today()
    cur_year = today_date.year
    goals = await get_annual_goals(cur_year, status="active")

    rhythm_out = []
    project_ids = []
    project_goals = []

    for g in goals:
        gtype = g.get("goal_type") or "standard"
        if gtype == "rhythm":
            wt = int(g.get("weekly_target") or 1)
            st = await get_goal_rhythm_stats(g["id"], wt, today_date=today_date)
            rhythm_out.append({
                "title": g["title"],
                "owner": g.get("owner") or "Общее",
                "week_done": st["week_done"],
                "weekly_target": wt,
                "week_tags": st["week_tags"],
                "streak_weeks": st["streak_weeks"],
            })
        elif gtype == "project":
            project_ids.append(g["id"])
            project_goals.append(g)

    projects_out = []
    if project_ids:
        st_map = await get_project_stages_stats_map(project_ids)
        for g in project_goals:
            info = st_map.get(g["id"], {"done": 0, "total": 0, "next_title": None})
            projects_out.append({
                "title": g["title"],
                "owner": g.get("owner") or "Общее",
                "done": info["done"],
                "total": info["total"],
                "next_title": info["next_title"],
            })

    return {
        "year": cur_year,
        "rhythm": rhythm_out,
        "projects": projects_out,
        "has_items": bool(rhythm_out or projects_out),
    }


async def init_shopping_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS shopping_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Разное',
                status TEXT NOT NULL DEFAULT 'active',
                added_by INTEGER,
                checked_by INTEGER,
                created_at TEXT NOT NULL,
                checked_at TEXT,
                archived_at TEXT
            )
        """)
        await db.commit()


async def add_shopping_items_bulk(
    items: list[tuple[str, str]],
    added_by: int,
) -> tuple[list[dict], list[dict], list[str]]:
    """Добавляет список (name, category).
    Возвращает (добавленные, возвращённые_из_отмеченных, дубликаты_уже_в_списке).
    """
    await init_shopping_tables()
    now_iso = datetime.now().isoformat()
    added: list[dict] = []
    restored: list[dict] = []
    duplicates: list[str] = []

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM shopping_items WHERE status IN ('active', 'checked')"
        )
        existing = {
            str(r["name"]).strip().lower(): dict(r) for r in await cur.fetchall()
        }

        for raw_name, raw_cat in items:
            name = raw_name.strip()
            if not name:
                continue
            key = name.lower()
            cat = (raw_cat or "Разное").strip() or "Разное"

            if key in existing:
                ex = existing[key]
                if ex["status"] == "checked":
                    await db.execute(
                        """
                        UPDATE shopping_items
                        SET status = 'active', checked_by = NULL, checked_at = NULL, added_by = ?
                        WHERE id = ?
                        """,
                        (int(added_by), int(ex["id"])),
                    )
                    ex["status"] = "active"
                    restored.append(ex)
                else:
                    duplicates.append(ex["name"])
                continue

            cur_ins = await db.execute(
                """
                INSERT INTO shopping_items (name, category, status, added_by, created_at)
                VALUES (?, ?, 'active', ?, ?)
                """,
                (name, cat, int(added_by), now_iso),
            )
            new_row = {
                "id": cur_ins.lastrowid,
                "name": name,
                "category": cat,
                "status": "active",
                "added_by": int(added_by),
                "created_at": now_iso,
            }
            existing[key] = new_row
            added.append(new_row)

        await db.commit()
    return added, restored, duplicates


async def get_shopping_items(include_checked: bool = True) -> list[dict]:
    await init_shopping_tables()
    where_sql = "status IN ('active', 'checked')" if include_checked else "status = 'active'"
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"""
            SELECT * FROM shopping_items
            WHERE {where_sql}
            ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, category ASC, id ASC
            """
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_shopping_item_by_id(item_id: int) -> dict | None:
    await init_shopping_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM shopping_items WHERE id = ?",
            (int(item_id),),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def toggle_shopping_item(item_id: int, user_id: int) -> dict | None:
    item = await get_shopping_item_by_id(item_id)
    if not item or item["status"] not in ("active", "checked"):
        return None
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        if item["status"] == "active":
            await db.execute(
                """
                UPDATE shopping_items
                SET status = 'checked', checked_by = ?, checked_at = ?
                WHERE id = ?
                """,
                (int(user_id), now_iso, int(item_id)),
            )
        else:
            await db.execute(
                """
                UPDATE shopping_items
                SET status = 'active', checked_by = NULL, checked_at = NULL
                WHERE id = ?
                """,
                (int(item_id),),
            )
        await db.commit()
    return await get_shopping_item_by_id(item_id)


async def delete_shopping_item(item_id: int) -> dict | None:
    item = await get_shopping_item_by_id(item_id)
    if not item or item["status"] not in ("active", "checked"):
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM shopping_items WHERE id = ?", (int(item_id),))
        await db.commit()
    return item


async def archive_checked_shopping_items() -> list[dict]:
    await init_shopping_tables()
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM shopping_items WHERE status = 'checked' ORDER BY id ASC"
        )
        checked = [dict(r) for r in await cur.fetchall()]
        if checked:
            await db.execute(
                """
                UPDATE shopping_items
                SET status = 'archived', archived_at = ?
                WHERE status = 'checked'
                """,
                (now_iso,),
            )
            await db.commit()
    return checked


async def clear_all_active_shopping_items() -> int:
    await init_shopping_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "DELETE FROM shopping_items WHERE status IN ('active', 'checked')"
        )
        await db.commit()
        return int(cur.rowcount or 0)


async def get_frequent_shopping_items(limit: int = 12) -> list[dict]:
    """Топ часто покупаемых товаров, которых сейчас нет в активном списке."""
    await init_shopping_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur_act = await db.execute(
            "SELECT LOWER(TRIM(name)) FROM shopping_items WHERE status IN ('active', 'checked')"
        )
        active_names = {str(r[0]) for r in await cur_act.fetchall()}

        cur = await db.execute(
            """
            SELECT MAX(id) AS sample_id,
                   name,
                   category,
                   COUNT(*) AS cnt,
                   MAX(archived_at) AS last_at
            FROM shopping_items
            WHERE status = 'archived'
            GROUP BY LOWER(TRIM(name))
            ORDER BY cnt DESC, last_at DESC
            LIMIT 40
            """
        )
        rows = [dict(r) for r in await cur.fetchall()]

    out = []
    for r in rows:
        if str(r["name"]).strip().lower() in active_names:
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


async def init_meters_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS utility_meters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE,
                name TEXT NOT NULL,
                short_name TEXT NOT NULL,
                icon TEXT NOT NULL DEFAULT '📟',
                unit TEXT NOT NULL DEFAULT 'м³',
                tariff REAL NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS utility_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meter_id INTEGER NOT NULL,
                period TEXT NOT NULL,
                reading_date TEXT NOT NULL,
                value REAL NOT NULL,
                prev_value REAL,
                consumption REAL,
                tariff_used REAL NOT NULL DEFAULT 0,
                amount REAL NOT NULL DEFAULT 0,
                added_by INTEGER,
                created_at TEXT NOT NULL,
                UNIQUE(meter_id, period)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS utility_alerts (
                alert_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        cur = await db.execute("SELECT COUNT(*) FROM utility_meters")
        cnt = int((await cur.fetchone())[0] or 0)
        if cnt == 0:
            await db.executemany(
                """
                INSERT INTO utility_meters
                    (code, name, short_name, icon, unit, tariff, is_active, sort_order)
                VALUES (?, ?, ?, ?, ?, 0, 1, ?)
                """,
                [
                    ("cold", "Холодная вода (ХВС)", "ХВС", "💧", "м³", 1),
                    ("hot", "Горячая вода (ГВС)", "ГВС", "🔥", "м³", 2),
                    ("elec", "Электричество", "Свет", "⚡️", "кВт·ч", 3),
                ],
            )
        await db.commit()


async def get_utility_meters(include_inactive: bool = False) -> list[dict]:
    await init_meters_tables()
    where_sql = "" if include_inactive else "WHERE is_active = 1"
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT * FROM utility_meters {where_sql} ORDER BY sort_order ASC, id ASC"
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_utility_meter_by_id(meter_id: int) -> dict | None:
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM utility_meters WHERE id = ?", (int(meter_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def add_utility_meter(
    name: str,
    short_name: str,
    unit: str,
    icon: str = "📟",
    code: str | None = None,
    tariff: float = 0.0,
) -> tuple[int, bool]:
    """Добавляет счётчик. Если код уже существует (был скрыт) — включает обратно."""
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if code:
            cur_ex = await db.execute("SELECT * FROM utility_meters WHERE code = ?", (code,))
            ex = await cur_ex.fetchone()
            if ex:
                await db.execute(
                    "UPDATE utility_meters SET is_active = 1 WHERE id = ?",
                    (int(ex["id"]),),
                )
                await db.commit()
                return int(ex["id"]), False

        cur_ord = await db.execute("SELECT COALESCE(MAX(sort_order), 0) FROM utility_meters")
        next_ord = int((await cur_ord.fetchone())[0] or 0) + 1
        cur_ins = await db.execute(
            """
            INSERT INTO utility_meters
                (code, name, short_name, icon, unit, tariff, is_active, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                code,
                name.strip(),
                short_name.strip()[:16],
                icon.strip() or "📟",
                unit.strip()[:12] or "ед.",
                max(0.0, float(tariff)),
                next_ord,
            ),
        )
        await db.commit()
        return int(cur_ins.lastrowid), True


async def toggle_utility_meter_active(meter_id: int) -> dict | None:
    meter = await get_utility_meter_by_id(meter_id)
    if not meter:
        return None
    new_active = 0 if int(meter.get("is_active") or 0) == 1 else 1
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE utility_meters SET is_active = ? WHERE id = ?",
            (new_active, int(meter_id)),
        )
        await db.commit()
    return await get_utility_meter_by_id(meter_id)


async def update_utility_meter_tariff(meter_id: int, new_tariff: float) -> dict | None:
    """Меняет тариф и пересчитывает сумму в показаниях за текущий месяц (если они уже внесены)."""
    meter = await get_utility_meter_by_id(meter_id)
    if not meter:
        return None
    t_val = max(0.0, round(float(new_tariff), 4))
    cur_period = datetime.now().strftime("%Y-%m")
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute(
            "UPDATE utility_meters SET tariff = ? WHERE id = ?",
            (t_val, int(meter_id)),
        )
        cur_r = await db.execute(
            "SELECT * FROM utility_readings WHERE meter_id = ? AND period = ?",
            (int(meter_id), cur_period),
        )
        r = await cur_r.fetchone()
        if r:
            cons = r["consumption"]
            new_amt = round(float(cons) * t_val, 2) if (cons is not None and t_val > 0) else 0.0
            await db.execute(
                "UPDATE utility_readings SET tariff_used = ?, amount = ? WHERE id = ?",
                (t_val, new_amt, int(r["id"])),
            )
        await db.commit()
    return await get_utility_meter_by_id(meter_id)


async def _recalc_reading_for_period(db, meter_id: int, period: str, fallback_tariff: float):
    cur_r = await db.execute(
        "SELECT * FROM utility_readings WHERE meter_id = ? AND period = ?",
        (int(meter_id), period),
    )
    row = await cur_r.fetchone()
    if not row:
        return
    cur_prev = await db.execute(
        """
        SELECT value FROM utility_readings
        WHERE meter_id = ? AND period < ?
        ORDER BY period DESC, id DESC LIMIT 1
        """,
        (int(meter_id), period),
    )
    p_row = await cur_prev.fetchone()
    prev_val = float(p_row["value"]) if p_row else None
    val = float(row["value"])
    if prev_val is None:
        cons = None
        amt = 0.0
    elif val >= prev_val:
        cons = round(val - prev_val, 3)
        t_use = float(row["tariff_used"] or fallback_tariff or 0)
        amt = round(cons * t_use, 2) if t_use > 0 else 0.0
    else:
        # Новое показание меньше предыдущего (например, замена счётчика)
        cons = 0.0
        amt = 0.0

    await db.execute(
        "UPDATE utility_readings SET prev_value = ?, consumption = ?, amount = ? WHERE id = ?",
        (prev_val, cons, amt, int(row["id"])),
    )


async def get_prev_utility_reading(meter_id: int, before_period: str) -> dict | None:
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT * FROM utility_readings
            WHERE meter_id = ? AND period < ?
            ORDER BY period DESC, id DESC LIMIT 1
            """,
            (int(meter_id), before_period),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def save_utility_reading(
    meter_id: int,
    period: str,
    value: float,
    added_by: int,
    reading_date: str | None = None,
) -> dict | None:
    """Сохраняет/обновляет показание за период (YYYY-MM) и пересчитывает следующий месяц, если он есть."""
    await init_meters_tables()
    meter = await get_utility_meter_by_id(meter_id)
    if not meter:
        return None
    val = round(float(value), 3)
    tariff = float(meter.get("tariff") or 0)
    r_date = reading_date or datetime.now().date().isoformat()
    now_iso = datetime.now().isoformat()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur_prev = await db.execute(
            """
            SELECT value FROM utility_readings
            WHERE meter_id = ? AND period < ?
            ORDER BY period DESC, id DESC LIMIT 1
            """,
            (int(meter_id), period),
        )
        p_row = await cur_prev.fetchone()
        prev_val = float(p_row["value"]) if p_row else None

        if prev_val is None:
            cons = None
            amt = 0.0
        elif val >= prev_val:
            cons = round(val - prev_val, 3)
            amt = round(cons * tariff, 2) if tariff > 0 else 0.0
        else:
            cons = 0.0
            amt = 0.0

        await db.execute(
            """
            INSERT INTO utility_readings
                (meter_id, period, reading_date, value, prev_value, consumption, tariff_used, amount, added_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(meter_id, period) DO UPDATE SET
                reading_date = excluded.reading_date,
                value = excluded.value,
                prev_value = excluded.prev_value,
                consumption = excluded.consumption,
                tariff_used = excluded.tariff_used,
                amount = excluded.amount,
                added_by = excluded.added_by,
                created_at = excluded.created_at
            """,
            (int(meter_id), period, r_date, val, prev_val, cons, tariff, amt, int(added_by), now_iso),
        )

        # Пересчитываем следующий период, если редактировали прошлый (например, базовое показание)
        cur_next = await db.execute(
            """
            SELECT period FROM utility_readings
            WHERE meter_id = ? AND period > ?
            ORDER BY period ASC LIMIT 1
            """,
            (int(meter_id), period),
        )
        n_row = await cur_next.fetchone()
        if n_row:
            await _recalc_reading_for_period(db, meter_id, n_row["period"], tariff)

        await db.commit()
        cur_out = await db.execute(
            "SELECT * FROM utility_readings WHERE meter_id = ? AND period = ?",
            (int(meter_id), period),
        )
        return dict(await cur_out.fetchone())


async def get_meter_readings_history(meter_id: int, limit: int = 12) -> list[dict]:
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT * FROM utility_readings
            WHERE meter_id = ?
            ORDER BY period DESC, id DESC
            LIMIT ?
            """,
            (int(meter_id), int(limit)),
        )
        return [dict(r) for r in await cur.fetchall()]


async def delete_utility_reading(reading_id: int) -> tuple[dict | None, dict | None]:
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM utility_readings WHERE id = ?", (int(reading_id),))
        row = await cur.fetchone()
        if not row:
            return None, None
        entry = dict(row)
        mid = int(entry["meter_id"])
        period = entry["period"]
        await db.execute("DELETE FROM utility_readings WHERE id = ?", (int(reading_id),))

        cur_m = await db.execute("SELECT tariff FROM utility_meters WHERE id = ?", (mid,))
        m_row = await cur_m.fetchone()
        tariff = float(m_row["tariff"] or 0) if m_row else 0.0

        cur_next = await db.execute(
            """
            SELECT period FROM utility_readings
            WHERE meter_id = ? AND period > ?
            ORDER BY period ASC LIMIT 1
            """,
            (mid, period),
        )
        n_row = await cur_next.fetchone()
        if n_row:
            await _recalc_reading_for_period(db, mid, n_row["period"], tariff)
        await db.commit()
    return entry, await get_utility_meter_by_id(mid)


async def get_meters_period_snapshot(period: str) -> list[dict]:
    """Возвращает активные счётчики с текущим и прошлым показаниями для указанного периода (YYYY-MM)."""
    meters = await get_utility_meters(include_inactive=False)
    await init_meters_tables()
    out = []
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        for m in meters:
            mid = int(m["id"])
            cur_r = await db.execute(
                "SELECT * FROM utility_readings WHERE meter_id = ? AND period = ?",
                (mid, period),
            )
            cur_row = await cur_r.fetchone()
            cur_p = await db.execute(
                """
                SELECT * FROM utility_readings
                WHERE meter_id = ? AND period < ?
                ORDER BY period DESC, id DESC LIMIT 1
                """,
                (mid, period),
            )
            prev_row = await cur_p.fetchone()
            out.append({
                "meter": m,
                "current": dict(cur_row) if cur_row else None,
                "previous": dict(prev_row) if prev_row else None,
            })
    return out


async def get_utility_history_by_period(limit_periods: int = 8) -> list[dict]:
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur_p = await db.execute(
            "SELECT DISTINCT period FROM utility_readings ORDER BY period DESC LIMIT ?",
            (int(limit_periods),),
        )
        periods = [r["period"] for r in await cur_p.fetchall()]
        result = []
        for p in periods:
            cur_r = await db.execute(
                """
                SELECT r.*, m.name AS meter_name, m.short_name, m.icon, m.unit
                FROM utility_readings r
                JOIN utility_meters m ON m.id = r.meter_id
                WHERE r.period = ?
                ORDER BY m.sort_order ASC, m.id ASC
                """,
                (p,),
            )
            items = [dict(r) for r in await cur_r.fetchall()]
            total_amt = sum(float(it.get("amount") or 0) for it in items)
            result.append({
                "period": p,
                "items": items,
                "total_amount": round(total_amt, 2),
            })
    return result


async def is_utility_alert_sent(alert_key: str) -> bool:
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM utility_alerts WHERE alert_key = ?", (alert_key,)
        )
        return (await cur.fetchone()) is not None


async def mark_utility_alert_sent(alert_key: str):
    await init_meters_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO utility_alerts (alert_key, sent_at) VALUES (?, ?)",
            (alert_key, datetime.now().isoformat()),
        )
        await db.commit()


async def init_docs_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS doc_deadlines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'auto',
                owner TEXT NOT NULL DEFAULT 'Общее',
                due_date TEXT NOT NULL,
                repeat_months INTEGER,
                note TEXT,
                gcal_event_id TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                created_by INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS doc_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_type TEXT NOT NULL DEFAULT 'photo',
                caption TEXT,
                added_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS doc_alerts (
                alert_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        await db.commit()


async def add_doc_deadline(
    title: str,
    category: str,
    owner: str,
    due_date: str,
    repeat_months: int | None,
    note: str,
    created_by: int,
    gcal_event_id: str | None = None,
) -> int:
    await init_docs_tables()
    now_iso = datetime.now().isoformat()
    rep = int(repeat_months) if (repeat_months and int(repeat_months) > 0) else None
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO doc_deadlines
                (title, category, owner, due_date, repeat_months, note, gcal_event_id, status, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
            """,
            (
                title.strip(),
                (category or "auto").strip(),
                (owner or "Общее").strip() or "Общее",
                due_date,
                rep,
                (note or "").strip(),
                (gcal_event_id or "").strip() or None,
                int(created_by),
                now_iso,
                now_iso,
            ),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_doc_deadlines(
    category: str | None = None,
    status: str = "active",
) -> list[dict]:
    await init_docs_tables()
    clauses = ["status != 'deleted'"]
    params: list = []
    if status == "active":
        clauses.append("status = 'active'")
    elif status == "done":
        clauses.append("status = 'done'")
    if category and category not in ("all", "warn", "done"):
        clauses.append("category = ?")
        params.append(category.strip())

    where_sql = " AND ".join(clauses)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT * FROM doc_deadlines WHERE {where_sql} ORDER BY due_date ASC, id ASC",
            tuple(params),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_doc_deadline_by_id(doc_id: int) -> dict | None:
    await init_docs_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM doc_deadlines WHERE id = ? AND status != 'deleted'",
            (int(doc_id),),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def update_doc_deadline_fields(
    doc_id: int,
    title: str | None = None,
    category: str | None = None,
    owner: str | None = None,
    due_date: str | None = None,
    repeat_months: int | None = None,
    update_repeat: bool = False,
    note: str | None = None,
    gcal_event_id: str | None = None,
    update_gcal: bool = False,
    status: str | None = None,
) -> dict | None:
    doc = await get_doc_deadline_by_id(doc_id)
    if not doc:
        return None

    new_title = title.strip() if title is not None else doc["title"]
    new_cat = category.strip() if category is not None else doc["category"]
    new_owner = owner.strip() if owner is not None else doc["owner"]
    new_due = due_date if due_date is not None else doc["due_date"]
    new_rep = (
        (int(repeat_months) if (repeat_months and int(repeat_months) > 0) else None)
        if update_repeat
        else doc.get("repeat_months")
    )
    new_note = note.strip() if note is not None else (doc.get("note") or "")
    new_gcal = (
        ((gcal_event_id or "").strip() or None)
        if update_gcal
        else doc.get("gcal_event_id")
    )
    new_status = status if status in ("active", "done", "deleted") else doc["status"]

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE doc_deadlines
            SET title = ?, category = ?, owner = ?, due_date = ?, repeat_months = ?,
                note = ?, gcal_event_id = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_title, new_cat, new_owner, new_due, new_rep,
                new_note, new_gcal, new_status, datetime.now().isoformat(), int(doc_id),
            ),
        )
        await db.commit()
    return await get_doc_deadline_by_id(doc_id)


async def delete_doc_deadline(doc_id: int) -> dict | None:
    doc = await get_doc_deadline_by_id(doc_id)
    if not doc:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE doc_deadlines SET status = 'deleted', updated_at = ? WHERE id = ?",
            (datetime.now().isoformat(), int(doc_id)),
        )
        await db.execute("DELETE FROM doc_files WHERE doc_id = ?", (int(doc_id),))
        await db.commit()
    return doc


# --- Сканы / PDF документов (Telegram file_id) ---

async def add_doc_file(
    doc_id: int,
    file_id: str,
    file_type: str,
    caption: str,
    added_by: int,
) -> int:
    await init_docs_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO doc_files (doc_id, file_id, file_type, caption, added_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                int(doc_id),
                file_id.strip(),
                file_type.strip(),
                (caption or "").strip(),
                int(added_by),
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_doc_files(doc_id: int) -> list[dict]:
    await init_docs_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM doc_files WHERE doc_id = ? ORDER BY id ASC",
            (int(doc_id),),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_doc_file_by_id(file_row_id: int) -> dict | None:
    await init_docs_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM doc_files WHERE id = ?", (int(file_row_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_doc_files_count(doc_id: int) -> int:
    await init_docs_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM doc_files WHERE doc_id = ?",
            (int(doc_id),),
        )
        return int((await cur.fetchone())[0] or 0)


async def delete_doc_file(file_row_id: int) -> dict | None:
    f_row = await get_doc_file_by_id(file_row_id)
    if not f_row:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM doc_files WHERE id = ?", (int(file_row_id),))
        await db.commit()
    return f_row


# --- Дедупликация уведомлений ---

async def is_doc_alert_sent(alert_key: str) -> bool:
    await init_docs_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM doc_alerts WHERE alert_key = ?", (alert_key,))
        return (await cur.fetchone()) is not None


async def mark_doc_alert_sent(alert_key: str):
    await init_docs_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO doc_alerts (alert_key, sent_at) VALUES (?, ?)",
            (alert_key, datetime.now().isoformat()),
        )
        await db.commit()


async def init_birthdays_temp_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS gift_ideas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gcal_event_id TEXT NOT NULL,
                event_date TEXT NOT NULL,
                idea_text TEXT NOT NULL,
                is_chosen INTEGER NOT NULL DEFAULT 0,
                added_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS gift_budgets (
                gcal_event_id TEXT NOT NULL,
                event_date TEXT NOT NULL,
                budget REAL NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (gcal_event_id, event_date)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS birthday_alerts (
                alert_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS db_maintenance (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        await db.commit()


async def add_gift_idea(
    gcal_event_id: str,
    event_date_iso: str,
    idea_text: str,
    added_by: int,
) -> int:
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO gift_ideas (gcal_event_id, event_date, idea_text, is_chosen, added_by, created_at)
            VALUES (?, ?, ?, 0, ?, ?)
            """,
            (gcal_event_id, event_date_iso, idea_text.strip(), int(added_by), datetime.now().isoformat()),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_gift_ideas(gcal_event_id: str, event_date_iso: str) -> list[dict]:
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT * FROM gift_ideas
            WHERE gcal_event_id = ? AND event_date = ?
            ORDER BY is_chosen DESC, id ASC
            """,
            (gcal_event_id, event_date_iso),
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_gift_ideas_counts_map(pairs: list[tuple[str, str]]) -> dict[str, int]:
    """pairs = [(gcal_event_id, event_date_iso), ...] -> {gcal_event_id: count}."""
    if not pairs:
        return {}
    await init_birthdays_temp_tables()
    out: dict[str, int] = {}
    async with aiosqlite.connect(DB_PATH) as db:
        for ev_id, ev_dt in pairs:
            cur = await db.execute(
                "SELECT COUNT(*) FROM gift_ideas WHERE gcal_event_id = ? AND event_date = ?",
                (ev_id, ev_dt),
            )
            out[ev_id] = int((await cur.fetchone())[0] or 0)
    return out


async def toggle_gift_idea_chosen(idea_id: int) -> dict | None:
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM gift_ideas WHERE id = ?", (int(idea_id),))
        row = await cur.fetchone()
        if not row:
            return None
        new_val = 0 if int(row["is_chosen"] or 0) == 1 else 1
        await db.execute(
            "UPDATE gift_ideas SET is_chosen = ? WHERE id = ?",
            (new_val, int(idea_id)),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM gift_ideas WHERE id = ?", (int(idea_id),))
        return dict(await cur2.fetchone())


async def delete_gift_idea(idea_id: int) -> dict | None:
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM gift_ideas WHERE id = ?", (int(idea_id),))
        row = await cur.fetchone()
        if not row:
            return None
        await db.execute("DELETE FROM gift_ideas WHERE id = ?", (int(idea_id),))
        await db.commit()
        return dict(row)


async def set_gift_budget(gcal_event_id: str, event_date_iso: str, budget: float | None):
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        if budget is None or float(budget) <= 0:
            await db.execute(
                "DELETE FROM gift_budgets WHERE gcal_event_id = ? AND event_date = ?",
                (gcal_event_id, event_date_iso),
            )
        else:
            await db.execute(
                """
                INSERT INTO gift_budgets (gcal_event_id, event_date, budget, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(gcal_event_id, event_date) DO UPDATE SET
                    budget = excluded.budget,
                    updated_at = excluded.updated_at
                """,
                (gcal_event_id, event_date_iso, round(float(budget), 2), datetime.now().isoformat()),
            )
        await db.commit()


async def get_gift_budget(gcal_event_id: str, event_date_iso: str) -> float | None:
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT budget FROM gift_budgets WHERE gcal_event_id = ? AND event_date = ?",
            (gcal_event_id, event_date_iso),
        )
        row = await cur.fetchone()
        return float(row[0]) if row else None


async def delete_gift_data_for_event(gcal_event_id: str):
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM gift_ideas WHERE gcal_event_id = ?", (gcal_event_id,))
        await db.execute("DELETE FROM gift_budgets WHERE gcal_event_id = ?", (gcal_event_id,))
        await db.commit()


async def is_birthday_alert_sent(alert_key: str) -> bool:
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM birthday_alerts WHERE alert_key = ?", (alert_key,))
        return (await cur.fetchone()) is not None


async def mark_birthday_alert_sent(alert_key: str):
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO birthday_alerts (alert_key, sent_at) VALUES (?, ?)",
            (alert_key, datetime.now().isoformat()),
        )
        await db.commit()


async def get_maintenance_value(key: str) -> str | None:
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT value FROM db_maintenance WHERE key = ?", (key,))
        row = await cur.fetchone()
        return str(row[0]) if row else None


async def set_maintenance_value(key: str, value: str):
    await init_birthdays_temp_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO db_maintenance (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        await db.commit()


async def cleanup_past_lists(
    bday_grace_days: int = 3,
    temp_days: int = 30,
    wishes_days: int = 60,
    shopping_days: int = 90,
    alert_days: int = 120,
) -> dict[str, int]:
    """Удаляет прошедшие временные списки и старые служебные ключи напоминаний, не трогая долгосрочную историю."""
    from datetime import date, timedelta

    await init_birthdays_temp_tables()
    today = date.today()
    cut_bday = (today - timedelta(days=bday_grace_days)).isoformat()
    cut_temp = (today - timedelta(days=temp_days)).isoformat()
    cut_wishes = (today - timedelta(days=wishes_days)).isoformat()
    cut_shop = (today - timedelta(days=shopping_days)).isoformat()
    cut_alert = (today - timedelta(days=alert_days)).isoformat()
    cut_goal_alert = (today - timedelta(days=400)).isoformat()

    stats: dict[str, int] = {}
    async with aiosqlite.connect(DB_PATH) as db:
        cur_t = await db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {str(r[0]) for r in await cur_t.fetchall()}

        async def _clean(label: str, table: str, sql: str, params: tuple):
            if table not in tables:
                return
            cur_d = await db.execute(sql, params)
            cnt = int(cur_d.rowcount or 0)
            if cnt > 0:
                stats[label] = stats.get(label, 0) + cnt

        await _clean(
            "Идеи прошедших ДР", "gift_ideas",
            "DELETE FROM gift_ideas WHERE event_date < ?", (cut_bday,),
        )
        await _clean(
            "Бюджеты прошедших ДР", "gift_budgets",
            "DELETE FROM gift_budgets WHERE event_date < ?", (cut_bday,),
        )
        await _clean(
            "Старые пуши ДР", "birthday_alerts",
            "DELETE FROM birthday_alerts WHERE sent_at < ?", (cut_alert,),
        )
        await _clean(
            "Закрытые покупки лекарств (>30 дн.)", "med_shopping",
            "DELETE FROM med_shopping WHERE status IN ('bought', 'deleted') AND created_at < ?",
            (cut_temp,),
        )
        await _clean(
            "Выполненные заметки (>30 дн.)", "todo_notes",
            "DELETE FROM todo_notes WHERE status IN ('done', 'deleted') AND COALESCE(completed_at, created_at) < ?",
            (cut_temp,),
        )
        await _clean(
            "Прошедшие события календаря (>30 дн.)", "calendar_notes",
            "DELETE FROM calendar_notes WHERE status IN ('done', 'deleted') AND event_dt < ?",
            (cut_temp,),
        )
        await _clean(
            "Закрытые желания (>60 дн.)", "wishes",
            "DELETE FROM wishes WHERE status IN ('closed', 'deleted') AND created_at < ?",
            (cut_wishes,),
        )
        await _clean(
            "Архив списка покупок (>90 дн.)", "shopping_items",
            "DELETE FROM shopping_items WHERE status = 'archived' AND COALESCE(archived_at, created_at) < ?",
            (cut_shop,),
        )
        await _clean(
            "Старые пуши аптечки", "med_alerts",
            "DELETE FROM med_alerts WHERE sent_at < ?", (cut_alert,),
        )
        await _clean(
            "Старые пуши сроков док.", "doc_alerts",
            "DELETE FROM doc_alerts WHERE sent_at < ?", (cut_alert,),
        )
        await _clean(
            "Старые пуши ЖКХ", "utility_alerts",
            "DELETE FROM utility_alerts WHERE sent_at < ?", (cut_shop,),
        )
        await _clean(
            "Старые пуши закрытия мес.", "month_close_alerts",
            "DELETE FROM month_close_alerts WHERE sent_at < ?", (cut_shop,),
        )
        await _clean(
            "Старые пуши целей", "goal_alerts",
            "DELETE FROM goal_alerts WHERE sent_at < ?", (cut_goal_alert,),
        )

        await db.commit()
        await db.execute("PRAGMA optimize")

    await set_maintenance_value("last_cleanup_date", today.isoformat())
    return stats


async def get_maintenance_state() -> dict:
    """Возвращает {'enabled': bool, 'kind': str, 'message': str, 'updated_at': str}."""
    enabled = (await get_maintenance_value("maint_enabled")) == "1"
    kind = await get_maintenance_value("maint_kind") or "maintenance"
    message = await get_maintenance_value("maint_message") or ""
    updated_at = await get_maintenance_value("maint_updated_at") or ""
    return {
        "enabled": enabled,
        "kind": kind,
        "message": message,
        "updated_at": updated_at,
    }


async def set_maintenance_state(enabled: bool, kind: str = "maintenance", message: str = ""):
    await set_maintenance_value("maint_enabled", "1" if enabled else "0")
    await set_maintenance_value("maint_kind", kind.strip() or "maintenance")
    await set_maintenance_value("maint_message", message.strip())
    await set_maintenance_value("maint_updated_at", datetime.now().isoformat())


async def get_maintenance_state() -> dict:
    """Возвращает {'enabled': bool, 'kind': str, 'message': str, 'updated_at': str}."""
    enabled = (await get_maintenance_value("maint_enabled")) == "1"
    kind = await get_maintenance_value("maint_kind") or "maintenance"
    message = await get_maintenance_value("maint_message") or ""
    updated_at = await get_maintenance_value("maint_updated_at") or ""
    return {
        "enabled": enabled,
        "kind": kind,
        "message": message,
        "updated_at": updated_at,
    }


async def set_maintenance_state(enabled: bool, kind: str = "maintenance", message: str = ""):
    await set_maintenance_value("maint_enabled", "1" if enabled else "0")
    await set_maintenance_value("maint_kind", kind.strip() or "maintenance")
    await set_maintenance_value("maint_message", message.strip())
    await set_maintenance_value("maint_updated_at", datetime.now().isoformat())


# ================= УТРЕННИЙ ДАЙДЖЕСТ И МЕНЮ НА НЕДЕЛЮ =================

async def init_digest_and_menu_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS digest_settings (
                user_id INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1,
                hour INTEGER NOT NULL DEFAULT 8,
                minute INTEGER NOT NULL DEFAULT 30,
                last_sent_date TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS family_dishes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Ужин',
                ingredients TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                added_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS weekly_menu (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                week_key TEXT NOT NULL,
                day_idx INTEGER NOT NULL DEFAULT -1,
                dish_id INTEGER NOT NULL,
                added_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.commit()


async def get_digest_setting(user_id: int) -> dict:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM digest_settings WHERE user_id = ?",
            (int(user_id),),
        )
        row = await cur.fetchone()
        if row:
            return dict(row)
        await db.execute(
            "INSERT OR IGNORE INTO digest_settings (user_id, enabled, hour, minute) VALUES (?, 1, 8, 30)",
            (int(user_id),),
        )
        await db.commit()
    return {"user_id": int(user_id), "enabled": 1, "hour": 8, "minute": 30, "last_sent_date": None}


async def update_digest_setting(
    user_id: int,
    enabled: bool | None = None,
    hour: int | None = None,
    minute: int | None = None,
) -> dict:
    cur_st = await get_digest_setting(user_id)
    new_en = int(enabled) if enabled is not None else int(cur_st["enabled"])
    new_h = max(5, min(12, int(hour))) if hour is not None else int(cur_st["hour"])
    new_m = max(0, min(59, int(minute))) if minute is not None else int(cur_st["minute"])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE digest_settings
            SET enabled = ?, hour = ?, minute = ?
            WHERE user_id = ?
            """,
            (new_en, new_h, new_m, int(user_id)),
        )
        await db.commit()
    return await get_digest_setting(user_id)


async def mark_digest_sent(user_id: int, date_iso: str):
    await get_digest_setting(user_id)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE digest_settings SET last_sent_date = ? WHERE user_id = ?",
            (date_iso, int(user_id)),
        )
        await db.commit()


# --- Блюда и план меню на неделю ---

async def add_family_dish(
    name: str,
    category: str,
    ingredients: str,
    added_by: int,
    note: str = "",
) -> int:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO family_dishes (name, category, ingredients, note, added_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                name.strip(),
                (category or "Ужин").strip(),
                (ingredients or "").strip(),
                (note or "").strip(),
                int(added_by),
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_family_dishes(category: str | None = None) -> list[dict]:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if category and category != "all":
            cur = await db.execute(
                "SELECT * FROM family_dishes WHERE category = ? ORDER BY name ASC",
                (category,),
            )
        else:
            cur = await db.execute("SELECT * FROM family_dishes ORDER BY category ASC, name ASC")
        return [dict(r) for r in await cur.fetchall()]


async def get_family_dish_by_id(dish_id: int) -> dict | None:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM family_dishes WHERE id = ?", (int(dish_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def update_family_dish_ingredients(dish_id: int, ingredients: str) -> dict | None:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE family_dishes SET ingredients = ? WHERE id = ?",
            ((ingredients or "").strip(), int(dish_id)),
        )
        await db.commit()
    return await get_family_dish_by_id(dish_id)


async def delete_family_dish(dish_id: int) -> dict | None:
    dish = await get_family_dish_by_id(dish_id)
    if not dish:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM weekly_menu WHERE dish_id = ?", (int(dish_id),))
        await db.execute("DELETE FROM family_dishes WHERE id = ?", (int(dish_id),))
        await db.commit()
    return dish


async def add_dish_to_weekly_menu(
    week_key: str,
    dish_id: int,
    added_by: int,
    day_idx: int = -1,
) -> int:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO weekly_menu (week_key, day_idx, dish_id, added_by, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (week_key, int(day_idx), int(dish_id), int(added_by), datetime.now().isoformat()),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_weekly_menu_entries(week_key: str) -> list[dict]:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT w.id AS entry_id, w.week_key, w.day_idx, w.dish_id,
                   d.name, d.category, d.ingredients, d.note
            FROM weekly_menu w
            JOIN family_dishes d ON d.id = w.dish_id
            WHERE w.week_key = ?
            ORDER BY CASE WHEN w.day_idx < 0 THEN 99 ELSE w.day_idx END ASC, w.id ASC
            """,
            (week_key,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def remove_weekly_menu_entry(entry_id: int) -> bool:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("DELETE FROM weekly_menu WHERE id = ?", (int(entry_id),))
        await db.commit()
        return (cur.rowcount or 0) > 0


async def clear_weekly_menu(week_key: str) -> int:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("DELETE FROM weekly_menu WHERE week_key = ?", (week_key,))
        await db.commit()
        return int(cur.rowcount or 0)


# ================= ПАСПОРТ ДОМА, РАЗМЕРЫ СЕМЬИ И БЫТОВОЕ ТО =================

async def init_home_and_to_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS home_info (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL DEFAULT 'home',
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                added_by INTEGER,
                updated_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS family_sizes (
                profile TEXT PRIMARY KEY,
                height TEXT NOT NULL DEFAULT '',
                foot_cm TEXT NOT NULL DEFAULT '',
                clothes TEXT NOT NULL DEFAULT '',
                shoes TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                remind_days INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                last_reminded_at TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS home_to_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                icon TEXT NOT NULL DEFAULT '🔧',
                interval_days INTEGER NOT NULL DEFAULT 60,
                last_done_date TEXT,
                next_due_date TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS home_to_alerts (
                alert_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        await db.commit()


# --- Паспорт дома ---

async def add_home_info(category: str, title: str, content: str, added_by: int) -> int:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO home_info (category, title, content, added_by, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                (category or "home").strip(),
                title.strip()[:80],
                content.strip()[:1000],
                int(added_by),
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_home_info_list(category: str | None = None, search: str | None = None) -> list[dict]:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if category and category != "all":
            cur = await db.execute(
                "SELECT * FROM home_info WHERE category = ? ORDER BY title ASC, id DESC",
                (category,),
            )
        else:
            cur = await db.execute("SELECT * FROM home_info ORDER BY category ASC, title ASC, id DESC")
        rows = [dict(r) for r in await cur.fetchall()]

    if search:
        tokens = [t.lower().replace("ё", "е") for t in search.strip().split() if t.strip()]
        rows = [
            r for r in rows
            if all(
                tok in f"{r['title']} {r['content']}".lower().replace("ё", "е")
                for tok in tokens
            )
        ]
    return rows


async def get_home_info_by_id(info_id: int) -> dict | None:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM home_info WHERE id = ?", (int(info_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def update_home_info_content(info_id: int, content: str) -> dict | None:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE home_info SET content = ?, updated_at = ? WHERE id = ?",
            (content.strip()[:1000], datetime.now().isoformat(), int(info_id)),
        )
        await db.commit()
    return await get_home_info_by_id(info_id)


async def delete_home_info(info_id: int) -> dict | None:
    item = await get_home_info_by_id(info_id)
    if not item:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM home_info WHERE id = ?", (int(info_id),))
        await db.commit()
    return item


# --- Размеры семьи ---

async def get_family_size(profile: str) -> dict | None:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM family_sizes WHERE profile = ?", (profile.strip(),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_all_family_sizes() -> list[dict]:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM family_sizes ORDER BY profile ASC")
        return [dict(r) for r in await cur.fetchall()]


async def upsert_family_size_field(profile: str, field: str, value) -> dict:
    if field not in ("height", "foot_cm", "clothes", "shoes", "note", "remind_days"):
        raise ValueError("Недопустимое поле размера")
    await init_home_and_to_tables()
    now_iso = datetime.now().isoformat()
    cur_rec = await get_family_size(profile)
    async with aiosqlite.connect(DB_PATH) as db:
        if not cur_rec:
            await db.execute(
                "INSERT INTO family_sizes (profile, updated_at) VALUES (?, ?)",
                (profile.strip(), now_iso),
            )
        val = int(value) if field == "remind_days" else str(value or "").strip()[:120]
        await db.execute(
            f"UPDATE family_sizes SET {field} = ?, updated_at = ? WHERE profile = ?",
            (val, now_iso, profile.strip()),
        )
        await db.commit()
    return await get_family_size(profile)


async def mark_size_reminded(profile: str):
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE family_sizes SET last_reminded_at = ? WHERE profile = ?",
            (datetime.now().isoformat(), profile.strip()),
        )
        await db.commit()


# --- Мелкое бытовое ТО ---

async def add_home_to_task(
    title: str,
    interval_days: int,
    created_by: int,
    icon: str = "🔧",
    note: str = "",
    start_from_today: bool = True,
) -> int:
    from datetime import date, timedelta
    await init_home_and_to_tables()
    today = date.today()
    iv = max(1, min(1825, int(interval_days)))
    if start_from_today:
        last_done = today.isoformat()
        next_due = (today + timedelta(days=iv)).isoformat()
    else:
        last_done = None
        next_due = today.isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO home_to_tasks
                (title, icon, interval_days, last_done_date, next_due_date, note, is_active, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                title.strip()[:80],
                (icon or "🔧").strip(),
                iv,
                last_done,
                next_due,
                (note or "").strip()[:200],
                int(created_by),
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_home_to_tasks(only_active: bool = True) -> list[dict]:
    await init_home_and_to_tables()
    where_sql = "WHERE is_active = 1" if only_active else ""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            f"SELECT * FROM home_to_tasks {where_sql} ORDER BY next_due_date ASC, id ASC"
        )
        return [dict(r) for r in await cur.fetchall()]


async def get_home_to_task_by_id(task_id: int) -> dict | None:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM home_to_tasks WHERE id = ?", (int(task_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def complete_home_to_task(task_id: int) -> dict | None:
    """Отмечает ТО выполненным сегодня и сдвигает next_due_date на interval_days от сегодняшней даты."""
    from datetime import date, timedelta
    task = await get_home_to_task_by_id(task_id)
    if not task:
        return None
    today = date.today()
    next_due = (today + timedelta(days=int(task["interval_days"]))).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE home_to_tasks
            SET last_done_date = ?, next_due_date = ?
            WHERE id = ?
            """,
            (today.isoformat(), next_due, int(task_id)),
        )
        await db.commit()
    return await get_home_to_task_by_id(task_id)


async def update_home_to_interval(task_id: int, new_days: int) -> dict | None:
    from datetime import date, timedelta
    task = await get_home_to_task_by_id(task_id)
    if not task:
        return None
    iv = max(1, min(1825, int(new_days)))
    base = date.fromisoformat(task["last_done_date"]) if task.get("last_done_date") else date.today()
    next_due = (base + timedelta(days=iv)).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE home_to_tasks SET interval_days = ?, next_due_date = ? WHERE id = ?",
            (iv, next_due, int(task_id)),
        )
        await db.commit()
    return await get_home_to_task_by_id(task_id)


async def delete_home_to_task(task_id: int) -> dict | None:
    task = await get_home_to_task_by_id(task_id)
    if not task:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM home_to_tasks WHERE id = ?", (int(task_id),))
        await db.commit()
    return task


async def is_home_to_alert_sent(alert_key: str) -> bool:
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM home_to_alerts WHERE alert_key = ?", (alert_key,))
        return (await cur.fetchone()) is not None


async def mark_home_to_alert_sent(alert_key: str):
    await init_home_and_to_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO home_to_alerts (alert_key, sent_at) VALUES (?, ?)",
            (alert_key, datetime.now().isoformat()),
        )
        await db.commit()


# ================= МНОГОРАЗОВЫЕ ЧЕК-ЛИСТЫ И ГАРАНТИИ НА ТЕХНИКУ =================

async def init_checklists_and_warranties_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS checklists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                icon TEXT NOT NULL DEFAULT '🧳',
                created_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS checklist_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                checklist_id INTEGER NOT NULL,
                text TEXT NOT NULL,
                is_checked INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER NOT NULL DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS warranties (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                purchase_date TEXT NOT NULL,
                warranty_months INTEGER NOT NULL DEFAULT 12,
                expiry_date TEXT NOT NULL,
                store TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS warranty_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                warranty_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_type TEXT NOT NULL DEFAULT 'photo',
                caption TEXT NOT NULL DEFAULT '',
                added_by INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS warranty_alerts (
                alert_key TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )
        """)
        await db.commit()


# --- Чек-листы ---

async def create_checklist(title: str, items: list[str], created_by: int, icon: str = "🧳") -> int:
    await init_checklists_and_warranties_tables()
    now_iso = datetime.now().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO checklists (title, icon, created_by, created_at) VALUES (?, ?, ?, ?)",
            (title.strip()[:80], (icon or "🧳").strip(), int(created_by), now_iso),
        )
        cid = int(cur.lastrowid)
        for idx, text in enumerate(items, start=1):
            clean = text.strip()[:90]
            if clean:
                await db.execute(
                    "INSERT INTO checklist_items (checklist_id, text, is_checked, sort_order) VALUES (?, ?, 0, ?)",
                    (cid, clean, idx),
                )
        await db.commit()
        return cid


async def get_checklists_with_counts() -> list[dict]:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            """
            SELECT c.*,
                   COUNT(i.id) AS total_items,
                   SUM(CASE WHEN i.is_checked = 1 THEN 1 ELSE 0 END) AS done_items
            FROM checklists c
            LEFT JOIN checklist_items i ON i.checklist_id = c.id
            GROUP BY c.id
            ORDER BY c.id ASC
            """
        )
        out = []
        for r in await cur.fetchall():
            d = dict(r)
            d["total_items"] = int(d.get("total_items") or 0)
            d["done_items"] = int(d.get("done_items") or 0)
            out.append(d)
        return out


async def get_checklist_by_id(checklist_id: int) -> dict | None:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM checklists WHERE id = ?", (int(checklist_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_checklist_items(checklist_id: int) -> list[dict]:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM checklist_items WHERE checklist_id = ? ORDER BY sort_order ASC, id ASC",
            (int(checklist_id),),
        )
        return [dict(r) for r in await cur.fetchall()]


async def add_checklist_items_bulk(checklist_id: int, texts: list[str]) -> int:
    await init_checklists_and_warranties_tables()
    clean = [t.strip()[:90] for t in texts if t and t.strip()]
    if not clean:
        return 0
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM checklist_items WHERE checklist_id = ?",
            (int(checklist_id),),
        )
        order = int((await cur.fetchone())[0] or 0)
        for t in clean:
            order += 1
            await db.execute(
                "INSERT INTO checklist_items (checklist_id, text, is_checked, sort_order) VALUES (?, ?, 0, ?)",
                (int(checklist_id), t, order),
            )
        await db.commit()
    return len(clean)


async def toggle_checklist_item(item_id: int) -> dict | None:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM checklist_items WHERE id = ?", (int(item_id),))
        row = await cur.fetchone()
        if not row:
            return None
        new_val = 0 if int(row["is_checked"] or 0) == 1 else 1
        await db.execute(
            "UPDATE checklist_items SET is_checked = ? WHERE id = ?",
            (new_val, int(item_id)),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM checklist_items WHERE id = ?", (int(item_id),))
        return dict(await cur2.fetchone())


async def reset_checklist_items(checklist_id: int):
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE checklist_items SET is_checked = 0 WHERE checklist_id = ?",
            (int(checklist_id),),
        )
        await db.commit()


async def delete_checklist_item(item_id: int) -> dict | None:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM checklist_items WHERE id = ?", (int(item_id),))
        row = await cur.fetchone()
        if not row:
            return None
        await db.execute("DELETE FROM checklist_items WHERE id = ?", (int(item_id),))
        await db.commit()
        return dict(row)


async def delete_checklist(checklist_id: int) -> dict | None:
    cl = await get_checklist_by_id(checklist_id)
    if not cl:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM checklist_items WHERE checklist_id = ?", (int(checklist_id),))
        await db.execute("DELETE FROM checklists WHERE id = ?", (int(checklist_id),))
        await db.commit()
    return cl


# --- Гарантии на технику ---

async def add_warranty(
    title: str,
    purchase_date: str,
    warranty_months: int,
    expiry_date: str,
    store: str,
    note: str,
    created_by: int,
) -> int:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO warranties
                (title, purchase_date, warranty_months, expiry_date, store, note, status, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                title.strip()[:90],
                purchase_date,
                max(1, int(warranty_months)),
                expiry_date,
                (store or "").strip()[:80],
                (note or "").strip()[:300],
                int(created_by),
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_warranties(only_active: bool = True) -> list[dict]:
    await init_checklists_and_warranties_tables()
    where_sql = "WHERE status = 'active'" if only_active else "WHERE status != 'deleted'"
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(f"SELECT * FROM warranties {where_sql} ORDER BY expiry_date ASC, id DESC")
        return [dict(r) for r in await cur.fetchall()]


async def get_warranty_by_id(warranty_id: int) -> dict | None:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM warranties WHERE id = ? AND status != 'deleted'",
            (int(warranty_id),),
        )
        row = await cur.fetchone()
        return dict(row) if row else None


async def delete_warranty(warranty_id: int) -> dict | None:
    w = await get_warranty_by_id(warranty_id)
    if not w:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE warranties SET status = 'deleted' WHERE id = ?", (int(warranty_id),))
        await db.execute("DELETE FROM warranty_files WHERE warranty_id = ?", (int(warranty_id),))
        await db.commit()
    return w


async def add_warranty_file(warranty_id: int, file_id: str, file_type: str, caption: str, added_by: int) -> int:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO warranty_files (warranty_id, file_id, file_type, caption, added_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (int(warranty_id), file_id.strip(), file_type.strip(), (caption or "").strip()[:180], int(added_by), datetime.now().isoformat()),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_warranty_files(warranty_id: int) -> list[dict]:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM warranty_files WHERE warranty_id = ? ORDER BY id ASC", (int(warranty_id),))
        return [dict(r) for r in await cur.fetchall()]


async def get_warranty_file_by_id(file_row_id: int) -> dict | None:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM warranty_files WHERE id = ?", (int(file_row_id),))
        row = await cur.fetchone()
        return dict(row) if row else None


async def delete_warranty_file(file_row_id: int) -> dict | None:
    f_row = await get_warranty_file_by_id(file_row_id)
    if not f_row:
        return None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM warranty_files WHERE id = ?", (int(file_row_id),))
        await db.commit()
    return f_row


async def is_warranty_alert_sent(alert_key: str) -> bool:
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM warranty_alerts WHERE alert_key = ?", (alert_key,))
        return (await cur.fetchone()) is not None


async def mark_warranty_alert_sent(alert_key: str):
    await init_checklists_and_warranties_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO warranty_alerts (alert_key, sent_at) VALUES (?, ?)",
            (alert_key, datetime.now().isoformat()),
        )
        await db.commit()


# ================= АВТОПАМЯТЬ КАТЕГОРИЙ ТРАТ (v0.5.0) =================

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


async def update_family_dish_note(dish_id: int, note: str) -> dict | None:
    await init_digest_and_menu_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE family_dishes SET note = ? WHERE id = ?",
            ((note or "").strip()[:1000], int(dish_id)),
        )
        await db.commit()
    return await get_family_dish_by_id(dish_id)


async def search_family_dishes(query: str) -> list[dict]:
    all_dishes = await get_family_dishes()
    tokens = [t.lower().replace("ё", "е") for t in (query or "").strip().split() if t.strip()]
    if not tokens:
        return all_dishes
    res = []
    for d in all_dishes:
        hay = f"{d.get('name', '')} {d.get('category', '')} {d.get('ingredients', '')} {d.get('note', '')}".lower().replace("ё", "е")
        if all(tok in hay for tok in tokens):
            res.append(d)
    return res
