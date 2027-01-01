import aiosqlite
from datetime import datetime
from db.base import DB_PATH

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
