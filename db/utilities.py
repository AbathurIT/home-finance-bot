import aiosqlite
from datetime import datetime
from db.base import DB_PATH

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
