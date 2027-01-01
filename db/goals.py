import aiosqlite
from datetime import datetime
from db.base import DB_PATH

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
