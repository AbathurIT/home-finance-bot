import asyncio
import html
import logging
from datetime import date, datetime

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, USERS, get_user_recipients
from database import (
    get_digest_setting,
    update_digest_setting,
    get_active_todo_notes,
    get_active_rhythm_goals,
    get_rhythm_week_counts_map,
    get_doc_deadlines,
    get_weekly_menu_entries,
    get_home_to_tasks,
)
from gcal import gcal_client
from loader import LiveLoader
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

WD_RU_FULL = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
MONTHS_GEN = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}

DIGEST_TIME_PRESETS = [
    ("07:30", 7, 30),
    ("08:00", 8, 0),
    ("08:30", 8, 30),
    ("09:00", 9, 0),
    ("09:30", 9, 30),
    ("10:00", 10, 0),
]


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def current_week_key(today: date | None = None) -> str:
    d = today or date.today()
    iso = d.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


async def build_daily_digest_text(user_id: int) -> str:
    today = date.today()
    today_wd = today.weekday()
    date_header = f"{WD_RU_FULL[today_wd]}, {today.day} {MONTHS_GEN[today.month]}"

    async def _get_cal():
        try:
            evs = await asyncio.wait_for(asyncio.to_thread(gcal_client.get_upcoming_events, 1), timeout=8.0)
            return [e for e in evs if e["dt"].date() == today]
        except Exception as e:
            logging.warning(f"Дайджест: ошибка Google Календаря: {e}")
            return []

    async def _get_daily_budget():
        try:
            return await asyncio.wait_for(asyncio.to_thread(sheets_client.get_daily_budget_allowance), timeout=10.0)
        except Exception as e:
            logging.warning(f"Дайджест: ошибка лимита бюджета: {e}")
            return None

    async def _get_payments():
        try:
            pays = await asyncio.wait_for(asyncio.to_thread(sheets_client.get_upcoming_payments), timeout=10.0)
            return [p for p in pays if p["days_left"] <= 1]
        except Exception as e:
            logging.warning(f"Дайджест: ошибка платежей: {e}")
            return []

    async def _get_bdays():
        try:
            bdays = await asyncio.wait_for(asyncio.to_thread(gcal_client.list_birthdays), timeout=8.0)
            return [b for b in bdays if b["days_left"] <= 3]
        except Exception:
            return []

    async def _get_sheets_bundle():
        bud = await _get_daily_budget()
        pays = await _get_payments()
        return bud, pays

    async def _get_gcal_bundle():
        evs = await _get_cal()
        bds = await _get_bdays()
        return evs, bds

    (daily_bud, due_pays), (cal_evs, near_bdays), todos, rh_goals, docs, menu_entries, to_tasks = await asyncio.gather(
        _get_sheets_bundle(),
        _get_gcal_bundle(),
        get_active_todo_notes(for_user_id=user_id),
        get_active_rhythm_goals(),
        get_doc_deadlines(status="active"),
        get_weekly_menu_entries(current_week_key(today)),
        get_home_to_tasks(only_active=True),
    )

    lines = [
        f"☀️ <b>Сводка дня — {date_header}</b>",
        "",
    ]

    # 1. Дневной лимит бюджета
    if daily_bud:
        if daily_bud["remaining_pool"] <= 0:
            lines.append(f"💰 Бюджет на сегодня: <b>0 ₽</b> <i>(лимит месяца исчерпан)</i>")
        else:
            lines.append(
                f"💰 Лимит на сегодня: <b>{fmt_rub(daily_bud['daily_allowance'])} ₽</b> "
                f"<i>(ост. {daily_bud['days_left']} дн.)</i>"
            )

    # 2. Ближайшие списания (сегодня / завтра)
    if due_pays:
        lines.append("\n<b>💳 Платежи сегодня / завтра:</b>")
        for p in due_pays[:5]:
            badge = "🔴 Сегодня" if p["days_left"] == 0 else "🟠 Завтра"
            lines.append(f"• {badge}: <b>{html.escape(p['name'])}</b> — {html.escape(p['amount_str'])}")

    # 3. События календаря на сегодня
    if cal_evs:
        lines.append("\n<b>📅 Google Календарь на сегодня:</b>")
        for ev in cal_evs[:6]:
            t_s = f"<b>{ev['time_disp']}</b> — " if not ev["is_all_day"] else ""
            lines.append(f"• {t_s}{html.escape(ev['title'])}")

    # 4. Ближайшие дни рождения (0–3 дня)
    if near_bdays:
        lines.append("\n<b>🎂 Дни рождения:</b>")
        for b in near_bdays[:4]:
            when_s = "🎉 СЕГОДНЯ" if b["days_left"] == 0 else f"через {b['days_left']} дн."
            lines.append(f"• <b>{html.escape(b['name'])}</b> ({b['date_num']}) — {when_s}")

    # 5. Меню на сегодня
    today_dishes = [m for m in menu_entries if m["day_idx"] == today_wd]
    if today_dishes:
        names = ", ".join(html.escape(m["name"]) for m in today_dishes)
        lines.append(f"\n🍳 <b>В меню сегодня:</b> {names}")

    # 6. Ритм-привычки на сегодня
    my_rhythm = []
    for g in rh_goals:
        if int(g["year"]) != today.year:
            continue
        days = {int(x.strip()) for x in (g.get("schedule_days") or "").split(",") if x.strip().isdigit()}
        if today_wd not in days:
            continue
        recs = get_user_recipients(g.get("owner"))
        if user_id in recs:
            my_rhythm.append(g)

    if my_rhythm:
        w_map = await get_rhythm_week_counts_map([g["id"] for g in my_rhythm], today_date=today)
        lines.append("\n<b>🔄 Привычки по расписанию:</b>")
        for g in my_rhythm[:5]:
            wt = int(g.get("weekly_target") or 1)
            wd = w_map.get(g["id"], 0)
            lines.append(f"• {html.escape(g['title'])} <i>(нед.: {wd}/{wt})</i>")

    # 7. Задачи без срока
    if todos:
        lines.append(f"\n<b>📌 Активные заметки ({len(todos)}):</b>")
        for t in todos[:5]:
            lines.append(f"• {html.escape(t['title'])}")
        if len(todos) > 5:
            lines.append(f"<i>…и ещё {len(todos) - 5} шт.</i>")

    # 8. Срочные документы (<= 7 дней или просрочены)
    urgent_docs = []
    for d in docs:
        try:
            d_left = (date.fromisoformat(d["due_date"]) - today).days
            if d_left <= 7:
                urgent_docs.append((d_left, d))
        except ValueError:
            pass
    if urgent_docs:
        urgent_docs.sort(key=lambda x: x[0])
        lines.append("\n<b>📑 Срочные документы:</b>")
        for d_left, d in urgent_docs[:4]:
            tag = "⚫ просрочено" if d_left < 0 else ("🔴 сегодня" if d_left == 0 else f"🟠 ост. {d_left} дн.")
            lines.append(f"• {html.escape(d['title'])} ({tag})")

    # 9. Срочное бытовое ТО (сегодня или просрочено)
    due_to = []
    for t in to_tasks:
        try:
            dl = (date.fromisoformat(t["next_due_date"]) - today).days
            if dl <= 0:
                due_to.append((dl, t))
        except ValueError:
            pass
    if due_to:
        lines.append("\n<b>🔧 Бытовое ТО:</b>")
        for dl, t in due_to[:4]:
            tag = "🔴 сегодня" if dl == 0 else f"🔴 проср. {abs(dl)} дн."
            lines.append(f"• {t['icon']} {html.escape(t['title'])} ({tag})")

    if len(lines) <= 2:
        lines.append("На сегодня срочных дел, платежей и событий нет — спокойного дня!")

    return "\n".join(lines)


async def build_digest_kb(user_id: int) -> InlineKeyboardMarkup:
    st = await get_digest_setting(user_id)
    en = bool(st["enabled"])
    time_s = f"{int(st['hour']):02d}:{int(st['minute']):02d}"
    cfg_lbl = f"⏰ Автопуш: {time_s}" if en else "🔕 Автопуш выкл."
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="dig:show"),
            InlineKeyboardButton(text=cfg_lbl, callback_data="dig:cfg"),
        ],
        [
            InlineKeyboardButton(text="🛒 Покупки", callback_data="shp:menu"),
            InlineKeyboardButton(text="🍳 Меню", callback_data="mnu:home"),
        ],
    ])


@router.message(Command("today", "digest"))
async def cmd_today(message: Message, state: FSMContext):
    await state.clear()
    steps = ["Читаю лимит и платежи (Sheets)", "Проверяю Google Календарь", "Собираю задачи, цели и меню"]
    async with LiveLoader(message, "Собираю сводку дня", steps) as ldr:
        text = await build_daily_digest_text(message.from_user.id)
        kb = await build_digest_kb(message.from_user.id)
        await ldr.finish(text, reply_markup=kb)


@router.message(F.text.regexp(r"(?i)^(?:сводка\s+дня|дайджест|план\s+на\s+день)$"))
async def today_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    steps = ["Читаю лимит и платежи (Sheets)", "Проверяю Google Календарь", "Собираю задачи, цели и меню"]
    async with LiveLoader(message, "Собираю сводку дня", steps) as ldr:
        text = await build_daily_digest_text(message.from_user.id)
        kb = await build_digest_kb(message.from_user.id)
        await ldr.finish(text, reply_markup=kb)


@router.callback_query(F.data == "dig:show")
async def digest_refresh_cb(cb: CallbackQuery):
    await cb.answer()
    steps = ["Обновляю бюджет и платежи", "Проверяю Google Календарь", "Собираю сводку"]
    async with LiveLoader(cb.message, "Обновляю сводку дня", steps, edit_existing=True) as ldr:
        text = await build_daily_digest_text(cb.from_user.id)
        kb = await build_digest_kb(cb.from_user.id)
        await ldr.finish(text, reply_markup=kb)


@router.callback_query(F.data == "dig:cfg")
async def digest_config_cb(cb: CallbackQuery):
    st = await get_digest_setting(cb.from_user.id)
    en = bool(st["enabled"])
    cur_t = f"{int(st['hour']):02d}:{int(st['minute']):02d}"

    rows = []
    for i in range(0, len(DIGEST_TIME_PRESETS), 3):
        rows.append([
            InlineKeyboardButton(
                text=f"{'• ' if (en and lbl == cur_t) else ''}{lbl}",
                callback_data=f"dig:set:{h}:{m}",
            )
            for lbl, h, m in DIGEST_TIME_PRESETS[i:i + 3]
        ])
    toggle_btn = (
        InlineKeyboardButton(text="🔕 Выключить утренний дайджест", callback_data="dig:tog:0")
        if en
        else InlineKeyboardButton(text="🔔 Включить утренний дайджест", callback_data="dig:tog:1")
    )
    rows.append([toggle_btn])
    rows.append([InlineKeyboardButton(text="◀️ К сводке дня", callback_data="dig:show")])

    status_s = f"<b>включён ({cur_t})</b>" if en else "<i>выключен</i>"
    await cb.message.edit_text(
        f"⚙️ <b>Настройка утреннего дайджеста</b>\n\n"
        f"• Сейчас: {status_s}\n\n"
        "Выберите удобное время (настройка личная — у каждого партнёра может быть своё время):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("dig:set:"))
async def digest_set_time_cb(cb: CallbackQuery):
    _, _, h_s, m_s = cb.data.split(":")
    await update_digest_setting(cb.from_user.id, enabled=True, hour=int(h_s), minute=int(m_s))
    await cb.answer(f"Время дайджеста: {int(h_s):02d}:{int(m_s):02d}")
    await digest_config_cb(cb)


@router.callback_query(F.data.startswith("dig:tog:"))
async def digest_toggle_cb(cb: CallbackQuery):
    en = cb.data.split(":")[-1] == "1"
    await update_digest_setting(cb.from_user.id, enabled=en)
    await cb.answer("Включено!" if en else "Выключено")
    await digest_config_cb(cb)
