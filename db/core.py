import aiosqlite
from datetime import datetime
from db.base import DB_PATH
from db.utilities import init_birthdays_temp_tables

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
