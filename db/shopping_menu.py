import aiosqlite
from datetime import datetime
from db.base import DB_PATH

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
