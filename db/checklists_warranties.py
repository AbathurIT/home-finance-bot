import aiosqlite
from datetime import datetime
from db.base import DB_PATH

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
