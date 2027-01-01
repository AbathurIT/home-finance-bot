import asyncio
import html
import json
import os
import shutil
import sys
import time
from datetime import date, datetime

import aiosqlite
from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
)

from backup_utils import BASE_DIR, DB_PATH, STATE_PATH, build_full_backup_archive
from config import ALLOWED_USER_IDS
from version import APP_VERSION
from gcal import gcal_client
from loader import LiveLoader
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

_STARTED_AT = datetime.now()


# ================= СПРАВКА /HELP =================

HELP_TEXTS = {
    "all": (
        "📖 <b>Шпаргалка по всем командам бота</b>\n\n"
        "<b>💸 Траты и бюджет</b>\n"
        "• Текстом: <code>обед 400 карта</code> · <code>кофе 350 кк</code>\n"
        "• Кредитки: <code>обед 500 альфа</code> · <code>продукты 2300 тбанк</code>\n"
        "• Перевод / нал: <code>такси 600 нал</code> · <code>продукты 1850 сбп</code>\n"
        "• Голосом: <i>«продукты две триста сбп Пятёрочка»</i>\n"
        "• Фото QR-кода чека — сумма и дата подставятся сами\n"
        "• Поиск: <code>поиск Аптека</code> · <code>найти Озон</code> · <code>поиск 10.2026</code>\n\n"
        "<b>🛒 Список покупок (продукты / дом)</b>\n"
        "• Открыть: <code>/buy</code> · <code>/shop</code> · <code>покупки</code>\n"
        "• Добавить: <code>купить молоко 2 л хлеб сыр</code>\n"
        "• Несколько слов: <code>купить: порошок, яблоки 1.5 кг, яйца</code>\n\n"
        "<b>💊 Лекарства (аптечка)</b>\n"
        "• Поиск дома: <code>аптечка ибупрофен</code> · <code>аптечка аста</code>\n"
        "• Аналоги: <code>аналог нурофен</code> · <code>аналоги цетрин</code>\n\n"
        "<b>🎯 Цели на год</b>\n"
        "• Обычная / счётчик: <code>цель прочитать 12 книг</code>\n"
        "• Ритм (привычка): <code>цель английский 3 раза в неделю</code>\n"
        "• Проект (этапы): <code>цель написать игру</code>\n"
        "• На другой год: <code>цель 2027 50 тренировок</code>\n\n"
        "<b>📝 Заметки, календарь, документы и ДР</b>\n"
        "• Без даты: <code>заметка купить лампочки</code> · <code>задача шкаф</code>\n"
        "• В календарь: <code>напомни 25 декабря в 14:30 врач</code>\n"
        "• Документы / сроки: <code>/docs</code> · <code>/deadlines</code> · <code>документы</code>\n"
        "• Дни рождения: <code>/birthdays</code> · <code>/bday</code> · <code>др</code>\n"
        "• Идея подарка: <code>идея подарка Мама: мультиварка</code>\n\n"
        "<b>💧 Счётчики (ЖКХ)</b>\n"
        "• Меню: <code>/meters</code> · <code>/jkh</code> · <code>счётчики</code>\n"
        "• Быстрый ввод: <code>показания хвс 245.4 гвс 118 свет 1540</code>\n\n"
        "<b>🏠 Быт и семья (v0.4.0)</b>\n"
        "• Дайджест дня: <code>/today</code> · <code>сводка дня</code>\n"
        "• Меню недели: <code>/menu</code> · <code>блюдо Борщ: свёкла, капуста</code>\n"
        "• Паспорт дома: <code>/home</code> · <code>инфо интернет</code> · <code>инфо+ ...</code>\n"
        "• Размеры и ТО: <code>/sizes</code> · <code>размеры</code> · <code>/to</code>\n"
        "• Сборы и гарантии: <code>/pack</code> · <code>/warranty</code>\n\n"
        "<b>🔧 Система</b>\n"
        "• <code>/start</code> — обновить нижние кнопки\n"
        "• <code>/help</code> — эта справка\n"
        "• <code>/status</code> — диагностика систем, БД и бэкапов"
    ),
    "fin": (
        "💸 <b>Финансы, траты и поиск</b>\n\n"
        "<b>Быстрый ввод траты одной строкой:</b>\n"
        "• <code>обед 400 карта</code>\n"
        "• <code>продукты 1850 сбп Пятёрочка</code>\n"
        "• <code>кофе 350 кк</code> — кредитная карта\n"
        "• <code>такси 600 нал</code> — наличные\n"
        "• <code>обед 500 альфа</code> — списание с баланса Альфа-кредитки\n"
        "• <code>продукты 2300 тбанк</code> — списание с баланса Т-Банка\n\n"
        "<b>Голос и фото:</b>\n"
        "• Отправьте голосовое сообщение (<i>«обед четыреста карта»</i>) — бот расшифрует речь и откроет подтверждение.\n"
        "• Отправьте фото QR-кода чека — сумма и дата определятся автоматически.\n\n"
        "<b>Поиск по листам «Траты» и «Архив трат»:</b>\n"
        "• <code>поиск Аптека</code> · <code>найти Озон</code>\n"
        "• <code>поиск обед карта</code> · <code>поиск 10.2026</code>\n\n"
        "<b>Где искать остальное в меню:</b>\n"
        "• <b>📊 Сводка бюджета</b> — лимит на день, кредитки, графики, итоги недели и месяца, лимиты категорий и ручной бэкап.\n"
        "• <b>📅 Календарь платежей</b> — кредиты, ипотека, подписки, досрочное погашение и кнопка <b>💧 Счётчики (ЖКХ)</b>.\n"
        "• <b>🛍 Желаемые покупки</b> — согласование покупок (таймеры 7/30 дн.) и кнопка <b>🛒 Список покупок</b>."
    ),
    "med": (
        "💊 <b>Домашняя аптечка («💊 Лекарства»)</b>\n\n"
        "<b>Быстрые команды в чат:</b>\n"
        "• <code>аптечка ибупрофен</code> — проверка наличия и срока\n"
        "• <code>аптечка аста</code> — фильтр по профилю семьи\n"
        "• <code>аналог нурофен</code> — поиск полных и комбинированных аналогов дома\n\n"
        "<b>Возможности внутри раздела:</b>\n"
        "• Учёт остатков и сроков на коробке + отдельный таймер <b>после вскрытия</b>\n"
        "• <b>⏰ Курсы приёма</b> — напоминания по времени с кнопкой «Выпил(а)» и автосписанием дозы\n"
        "• Профили семьи: <b>Общее / Участник 1 / Участник 2 / Ребёнок</b>\n"
        "• Фото упаковок, рецептов и PDF-инструкций (Telegram <code>file_id</code>)\n"
        "• <b>🧳 В дорогу</b> — проверка аптечки под поездку с листа «Отпуск» (автопуш за 7 дн.)\n"
        "• <b>🧾 Вычет и чеки (НДФЛ)</b> — годовая сводка, архив документов и CSV для Excel"
    ),
    "life": (
        "🎯 <b>Цели, покупки, заметки, ЖКХ, документы и ДР</b>\n\n"
        "<b>Цели на год (<code>🎯 Цели на год</code>):</b>\n"
        "• <code>цель прочитать 12 книг</code> — автоподбор счётчика\n"
        "• <code>цель английский 3 раза в неделю</code> — ритм + пуши по дням\n"
        "• <code>цель написать игру</code> — шаблон этапов проекта\n"
        "• <code>цель 2027 50 тренировок</code> — на указанный год\n"
        "<i>(Напоминания 1-го числа, блок в воскресном отчёте и полная сводка 31 декабря.)</i>\n\n"
        "<b>Общий список покупок:</b>\n"
        "• <code>/buy</code> · <code>/shop</code> · <code>покупки</code>\n"
        "• <code>купить молоко 2 л хлеб сыр</code> · <code>купить: порошок, яйца</code>\n\n"
        "<b>Счётчики (ЖКХ):</b>\n"
        "• <code>/meters</code> · <code>/jkh</code> · <code>счётчики</code> · <code>жкх</code>\n"
        "• <code>показания хвс 245.4 гвс 118 свет 1540</code>\n"
        "<i>(Автонапоминания 20–23 и 24–25 числа.)</i>\n\n"
        "<b>Заметки, сроки и дни рождения (<code>📝 Заметки</code>):</b>\n"
        "• <code>заметка купить лампочки</code> — ежедневный пуш в 10:00\n"
        "• <code>напомни 25 декабря в 14:30 врач</code> — в Google Календарь\n"
        "• <code>/docs</code> · <code>/deadlines</code> · <code>документы</code> — ОСАГО, ТО, паспорта, прививки + сканы\n"
        "• <code>/birthdays</code> · <code>/bday</code> · <code>др</code> — постоянные ДР в Google Календаре\n"
        "• <code>идея подарка Мама: мультиварка</code>"
    ),
    "sys": (
        "🔧 <b>Системные команды и расписание</b>\n\n"
        "<b>Команды в чате:</b>\n"
        "• <code>/start</code> — обновить нижнюю клавиатуру (5 × 2)\n"
        "• <code>/help</code> — эта интерактивная справка\n"
        "• <code>/status</code> — пинг Google Sheets / Calendar, проверка БД, бэкапа и диска\n\n"
        "<b>Что работает в фоне (по времени сервера):</b>\n"
        "• <b>03:00</b> — умный ночной бэкап (полный <code>.zip</code> при правках кода/конфига или только <code>bot_data.db</code>) + очистка прошедших списков\n"
        "• <b>Каждую минуту</b> — заметки календаря, ежедневные задачи в 10:00, курсы лекарств и ритм-привычки\n"
        "• <b>Каждый час (10:00–20:00)</b> — кредиты/подписки (за 3/1/0 дн.), сроки аптечки, отпускная аптечка (за 7 дн.), ЖКХ (20–25 числа), документы (за 30/7/1/0 дн.), ДР (за 14/3/0 дн.), цели (1-го числа и 31 декабря)\n"
        "• <b>Вс 20:00</b> — итоги недели с графиком и блоком целей\n"
        "• <b>1–3 число (11:00–20:00)</b> — итоги прошлого месяца с графиком (только чтение)"
    ),
}


def build_help_kb(active_tab: str) -> InlineKeyboardMarkup:
    tabs = [
        ("all", "📚 Всё"),
        ("fin", "💸 Финансы"),
        ("med", "💊 Аптечка"),
        ("life", "🎯 Цели/быт"),
        ("sys", "🔧 Система"),
    ]
    row1 = [
        InlineKeyboardButton(
            text=f"{'• ' if active_tab == k else ''}{lbl}",
            callback_data=f"sys:help:{k}",
        )
        for k, lbl in tabs[:3]
    ]
    row2 = [
        InlineKeyboardButton(
            text=f"{'• ' if active_tab == k else ''}{lbl}",
            callback_data=f"sys:help:{k}",
        )
        for k, lbl in tabs[3:]
    ]
    row3 = [InlineKeyboardButton(text="🩺 Проверить /status", callback_data="sys:status")]
    return InlineKeyboardMarkup(inline_keyboard=[row1, row2, row3])


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        HELP_TEXTS["all"],
        reply_markup=build_help_kb("all"),
        parse_mode="HTML",
    )


@router.message(F.text.regexp(r"(?i)^(?:помощь|справка|команды|хелп)$"))
async def help_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    await message.answer(
        HELP_TEXTS["all"],
        reply_markup=build_help_kb("all"),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("sys:help:"))
async def help_tab_cb(cb: CallbackQuery):
    tab = cb.data.split(":")[-1]
    if tab not in HELP_TEXTS:
        tab = "all"
    try:
        await cb.message.edit_text(
            HELP_TEXTS[tab],
            reply_markup=build_help_kb(tab),
            parse_mode="HTML",
        )
    except Exception:
        pass
    await cb.answer()


# ================= ДИАГНОСТИКА /STATUS =================

def _fmt_uptime(delta_sec: float) -> str:
    sec = max(0, int(delta_sec))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} дн.")
    if hours or days:
        parts.append(f"{hours} ч.")
    parts.append(f"{mins} мин.")
    return " ".join(parts)


def _fmt_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} Б"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} КБ"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} МБ"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} ГБ"


def _read_rss_mb() -> float | None:
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return kb / 1024.0
    except Exception:
        pass
    return None


def _fmt_iso_dt(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    try:
        return datetime.fromisoformat(iso_str).strftime("%d.%m.%Y %H:%M")
    except Exception:
        return str(iso_str)


def _fmt_iso_date(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    try:
        return date.fromisoformat(iso_str[:10]).strftime("%d.%m.%Y")
    except Exception:
        return str(iso_str)


def _check_sheets_sync() -> dict:
    if hasattr(sheets_client, "health_check"):
        return sheets_client.health_check()
    meta = sheets_client.spreadsheet.fetch_sheet_metadata(
        {"fields": "properties.title,sheets.properties.title"}
    )
    title = (meta.get("properties") or {}).get("title") or "Home Finance"
    sheet_count = len(meta.get("sheets") or [])
    return {"title": title, "sheet_count": sheet_count}


async def _inspect_db() -> dict:
    res = {
        "exists": os.path.exists(DB_PATH),
        "size_bytes": 0,
        "integrity": "файл отсутствует",
        "counts": [],
        "last_cleanup": None,
    }
    if not res["exists"]:
        return res

    res["size_bytes"] = os.path.getsize(DB_PATH)
    async with aiosqlite.connect(DB_PATH) as db:
        cur_chk = await db.execute("PRAGMA quick_check")
        chk_row = await cur_chk.fetchone()
        res["integrity"] = str(chk_row[0]) if chk_row else "unknown"

        cur_t = await db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {str(r[0]) for r in await cur_t.fetchall()}

        probes = [
            ("Аптечка", "medicines", "SELECT COUNT(*) FROM medicines"),
            ("Курсы", "med_courses", "SELECT COUNT(*) FROM med_courses WHERE status = 'active'"),
            ("НДФЛ док.", "health_docs", "SELECT COUNT(*) FROM health_docs"),
            ("Цели (акт.)", "annual_goals", "SELECT COUNT(*) FROM annual_goals WHERE status = 'active'"),
            ("Покупки", "shopping_items", "SELECT COUNT(*) FROM shopping_items WHERE status = 'active'"),
            ("Заметки", "todo_notes", "SELECT COUNT(*) FROM todo_notes WHERE status = 'active'"),
            ("Сроки док.", "doc_deadlines", "SELECT COUNT(*) FROM doc_deadlines WHERE status = 'active'"),
            ("ЖКХ", "utility_readings", "SELECT COUNT(*) FROM utility_readings"),
            ("Идеи ДР", "gift_ideas", "SELECT COUNT(*) FROM gift_ideas"),
        ]
        for label, tbl, sql in probes:
            if tbl in tables:
                cur_c = await db.execute(sql)
                cnt = int((await cur_c.fetchone())[0] or 0)
                res["counts"].append(f"{label}: <b>{cnt}</b>")

        if "db_maintenance" in tables:
            cur_m = await db.execute(
                "SELECT value FROM db_maintenance WHERE key = 'last_cleanup_date'"
            )
            m_row = await cur_m.fetchone()
            if m_row:
                res["last_cleanup"] = str(m_row[0])
    return res


def _read_backup_state() -> dict:
    if not os.path.exists(STATE_PATH):
        return {"exists": False}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["exists"] = True
        return data
    except Exception as e:
        return {"exists": False, "error": str(e)[:80]}


async def _collect_status_report() -> str:
    now = datetime.now()
    uptime_s = _fmt_uptime((now - _STARTED_AT).total_seconds())
    rss_mb = _read_rss_mb()
    disk = shutil.disk_usage(BASE_DIR)

    # Параллельная проверка Google Sheets, Google Calendar и SQLite
    async def _ping_sheets():
        t0 = time.perf_counter()
        try:
            info = await asyncio.wait_for(asyncio.to_thread(_check_sheets_sync), timeout=12.0)
            ms = int((time.perf_counter() - t0) * 1000)
            return True, f"{html.escape(info['title'])} ({info['sheet_count']} л., {ms} мс)"
        except Exception as e:
            return False, html.escape(str(e)[:120] or e.__class__.__name__)

    async def _ping_gcal():
        t0 = time.perf_counter()
        try:
            evs = await asyncio.wait_for(asyncio.to_thread(gcal_client.get_upcoming_events, 7), timeout=12.0)
            ms = int((time.perf_counter() - t0) * 1000)
            return True, f"доступен ({ms} мс, событий на 7 дн.: {len(evs)})"
        except Exception as e:
            return False, html.escape(str(e)[:120] or e.__class__.__name__)

    (sh_ok, sh_msg), (gc_ok, gc_msg), db_info = await asyncio.gather(
        _ping_sheets(),
        _ping_gcal(),
        _inspect_db(),
    )

    bak = _read_backup_state()
    if bak.get("exists"):
        last_chk = bak.get("last_checked_date")
        upd_at = bak.get("updated_at")
        stale_mark = ""
        if last_chk:
            try:
                days_ago = (now.date() - date.fromisoformat(last_chk[:10])).days
                if days_ago >= 2:
                    stale_mark = f" ⚠️ <i>({days_ago} дн. назад)</i>"
            except Exception:
                pass
        bak_line = f"✅ проверка: <b>{_fmt_iso_date(last_chk)}</b>{stale_mark}"
        if upd_at:
            bak_line += f"\n   <i>(обновл.: {_fmt_iso_dt(upd_at)})</i>"
    elif bak.get("error"):
        bak_line = f"⚠️ ошибка чтения состояния: <code>{html.escape(bak['error'])}</code>"
    else:
        bak_line = "ℹ️ файл <code>.backup_state.json</code> ещё не создан (ждёт 03:00)"

    clean_line = (
        f"✅ <b>{_fmt_iso_date(db_info['last_cleanup'])}</b>"
        if db_info.get("last_cleanup")
        else "ℹ️ ещё не запускалась (ночью в 03:00)"
    )

    db_ok = db_info["exists"] and db_info["integrity"].lower() == "ok"
    db_icon = "✅" if db_ok else "❌"
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    ram_part = f" | RAM: <b>{rss_mb:.0f} МБ</b>" if rss_mb is not None else ""

    lines = [
        f"🩺 <b>Статус системы Home Finance Bot (v{APP_VERSION})</b>",
        "",
        "<b>Сервер и процесс:</b>",
        f"• Время сервера: <b>{now.strftime('%d.%m.%Y %H:%M:%S')}</b>",
        f"• Аптайм процесса: <b>{uptime_s}</b> (PID {os.getpid()})",
        f"• Python: <b>{py_ver}</b>{ram_part}",
        f"• Диск: свободно <b>{_fmt_bytes(disk.free)}</b> из {_fmt_bytes(disk.total)}",
        "",
        "<b>Интеграции Google:</b>",
        f"• {'✅' if sh_ok else '❌'} Sheets: {sh_msg}",
        f"• {'✅' if gc_ok else '❌'} Calendar: {gc_msg}",
        "",
        "<b>База данных (SQLite):</b>",
        f"• {db_icon} <code>bot_data.db</code>: <b>{_fmt_bytes(db_info['size_bytes'])}</b> (integrity: {html.escape(db_info['integrity'])})",
    ]
    if db_info["counts"]:
        lines.append("• " + " · ".join(db_info["counts"]))

    lines.extend([
        "",
        "<b>Обслуживание (03:00):</b>",
        f"• Бэкап: {bak_line}",
        f"• Очистка БД: {clean_line}",
    ])
    return "\n".join(lines)


def build_status_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="sys:status"),
            InlineKeyboardButton(text="🛡 Полный бэкап", callback_data="sys:backup"),
        ],
        [
            InlineKeyboardButton(text="🧹 Очистить БД", callback_data="sys:clean"),
            InlineKeyboardButton(text="📖 Справка /help", callback_data="sys:help:all"),
        ],
    ])


@router.message(Command("status"))
async def cmd_status(message: Message, state: FSMContext):
    await state.clear()
    steps = ["Пингую Google Таблицы", "Пингую Google Календарь", "Проверяю SQLite, диск и бэкап"]
    async with LiveLoader(message, "Диагностика системы", steps) as ldr:
        text = await _collect_status_report()
        await ldr.finish(text, reply_markup=build_status_kb())


@router.message(F.text.regexp(r"(?i)^(?:статус|диагностика|health)$"))
async def status_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    steps = ["Пингую Google Таблицы", "Пингую Google Календарь", "Проверяю SQLite, диск и бэкап"]
    async with LiveLoader(message, "Диагностика системы", steps) as ldr:
        text = await _collect_status_report()
        await ldr.finish(text, reply_markup=build_status_kb())


@router.callback_query(F.data == "sys:status")
async def status_refresh_cb(cb: CallbackQuery):
    await cb.answer()
    steps = ["Пингую Google Таблицы", "Пингую Google Календарь", "Проверяю SQLite и бэкап"]
    async with LiveLoader(cb.message, "Обновляю диагностику", steps, edit_existing=True) as ldr:
        text = await _collect_status_report()
        await ldr.finish(text, reply_markup=build_status_kb())


@router.callback_query(F.data == "sys:backup")
async def status_run_backup_cb(cb: CallbackQuery):
    await cb.answer("Собираю полный архив...")
    zip_path = None
    try:
        zip_path, filename = await build_full_backup_archive()
        await cb.message.answer_document(
            FSInputFile(zip_path, filename=filename),
            caption=(
                f"🛡 <b>Ручной полный бэкап бота</b>\n"
                f"• Файл: <code>{html.escape(filename)}</code>\n"
                f"• Дата: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
            ),
            parse_mode="HTML",
        )
    except Exception as e:
        await cb.message.answer(
            f"⚠️ Ошибка создания бэкапа: <code>{html.escape(str(e)[:180])}</code>",
            parse_mode="HTML",
        )
    finally:
        if zip_path and os.path.exists(zip_path):
            os.remove(zip_path)


@router.callback_query(F.data == "sys:clean")
async def status_run_cleanup_cb(cb: CallbackQuery):
    try:
        from database import cleanup_past_lists
    except ImportError:
        await cb.answer("Функция очистки не подключена в database.py.", show_alert=True)
        return
    stats = await cleanup_past_lists()
    if not stats:
        await cb.answer("База уже чистая — старых записей нет!", show_alert=True)
    else:
        summary = "\n".join(f"• {html.escape(k)}: −{v}" for k, v in stats.items())
        await cb.message.answer(f"🧹 <b>Очистка прошедших списков выполнена:</b>\n{summary}", parse_mode="HTML")
        await cb.answer("Очищено!")
