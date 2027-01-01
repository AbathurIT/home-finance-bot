import aiosqlite
from datetime import datetime
from db.base import DB_PATH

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
