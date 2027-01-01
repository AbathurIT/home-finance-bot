import aiosqlite
from datetime import datetime
from db.base import DB_PATH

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
