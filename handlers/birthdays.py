import asyncio
import html
import logging
import re
from datetime import date, datetime

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, KOSTYA_ID, VIKA_ID
from database import (
    add_gift_idea,
    get_gift_ideas,
    get_gift_ideas_counts_map,
    toggle_gift_idea_chosen,
    delete_gift_idea,
    set_gift_budget,
    get_gift_budget,
    delete_gift_data_for_event,
    cleanup_past_lists,
    get_category_limit,
    get_credit_cards,
    get_credit_card_by_id,
    charge_credit_card,
)
from gcal import gcal_client
from notifier import notify_partner
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

PAYMENT_METHODS = [
    "Банковская карта",
    "Кредитная карта",
    "Наличные",
    "СБП / Перевод",
]

RU_MONTHS_PARSE = {
    "янв": 1, "января": 1, "январь": 1,
    "фев": 2, "февраля": 2, "февраль": 2,
    "мар": 3, "марта": 3, "март": 3,
    "апр": 4, "апреля": 4, "апрель": 4,
    "май": 5, "мая": 5,
    "июн": 6, "июня": 6, "июнь": 6,
    "июл": 7, "июля": 7, "июль": 7,
    "авг": 8, "августа": 8, "август": 8,
    "сен": 9, "сент": 9, "сентября": 9, "сентябрь": 9,
    "окт": 10, "октября": 10, "октябрь": 10,
    "ноя": 11, "ноября": 11, "ноябрь": 11,
    "дек": 12, "декабря": 12, "декабрь": 12,
}

PAGE_SIZE = 10

# Короткий кэш bkey -> gcal_event_id (Telegram ограничивает callback_data 64 байтами).
# При промахе (например, после перезапуска бота) автоматически перечитывает список из Google Календаря.
_BDAY_ID_CACHE: dict[str, str] = {}


class BirthdaysFSM(StatesGroup):
    add_name = State()
    add_date = State()
    add_budget = State()

    edit_name = State()
    edit_date = State()

    idea_text = State()
    set_budget = State()

    exp_amount = State()
    exp_payment = State()
    exp_cc = State()


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def plural_years(age: int) -> str:
    n = abs(int(age)) % 100
    n1 = n % 10
    if 11 <= n <= 19:
        return "лет"
    if n1 == 1:
        return "год"
    if 2 <= n1 <= 4:
        return "года"
    return "лет"


def format_days_left(days_left: int) -> str:
    if days_left == 0:
        return "🎉 <b>СЕГОДНЯ!</b>"
    if days_left == 1:
        return "🔴 <b>завтра</b>"
    if days_left <= 3:
        return f"🟠 через {days_left} дн."
    if days_left <= 14:
        return f"🟡 через {days_left} дн."
    return f"через {days_left} дн."


def parse_birthday_date(raw: str) -> tuple[int, int, int | None] | None:
    """Парсит '15.05', '15.05.1990', '15.05.90', '15 мая', '15 мая 1990' -> (day, month, birth_year|None)."""
    s = (raw or "").strip().lower().replace("ё", "е")
    cur_y = date.today().year

    # 1. Числовой формат ДД.ММ[.ГГГГ]
    m_num = re.match(r"^(\d{1,2})[./\-](\d{1,2})(?:[./\-](\d{2}|\d{4}))?$", s)
    if m_num:
        d, m = int(m_num.group(1)), int(m_num.group(2))
        y_raw = m_num.group(3)
        by = None
        if y_raw:
            y = int(y_raw)
            if y < 100:
                y = (2000 + y) if y <= (cur_y % 100) else (1900 + y)
            if not (1900 <= y <= cur_y):
                return None
            by = y
        try:
            check_y = by if by else 2024
            date(check_y, m, d)
        except ValueError:
            return None
        return d, m, by

    # 2. Текстовый формат "15 мая [1990]"
    m_txt = re.match(r"^(\d{1,2})\s+([а-я]+)(?:\s+(\d{4}))?(?:\s*г\.?)?$", s)
    if m_txt:
        d = int(m_txt.group(1))
        mon_word = m_txt.group(2).strip(".")
        m = RU_MONTHS_PARSE.get(mon_word)
        if not m:
            return None
        by = int(m_txt.group(3)) if m_txt.group(3) else None
        if by is not None and not (1900 <= by <= cur_y):
            return None
        try:
            check_y = by if by else 2024
            date(check_y, m, d)
        except ValueError:
            return None
        return d, m, by

    return None


def parse_positive_amount(raw: str, allow_zero: bool = False) -> float | None:
    cleaned = (raw or "").strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
    cleaned = re.sub(r"[^\d.]", "", cleaned)
    if not cleaned or cleaned.count(".") > 1:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if val < 0 or (not allow_zero and val == 0):
        return None
    return val


async def fetch_birthdays_cached() -> list[dict]:
    items = await asyncio.to_thread(gcal_client.list_birthdays)
    for b in items:
        _BDAY_ID_CACHE[b["bkey"]] = b["id"]
    return items


async def resolve_birthday(bkey: str) -> dict | None:
    ev_id = _BDAY_ID_CACHE.get(bkey)
    if ev_id:
        b = await asyncio.to_thread(gcal_client.get_birthday_by_id, ev_id)
        if b:
            _BDAY_ID_CACHE[b["bkey"]] = b["id"]
            return b
    items = await fetch_birthdays_cached()
    return next((x for x in items if x["bkey"] == bkey), None)


def cancel_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="bd:menu")]


# ================= ЭКРАНЫ =================

async def render_birthdays_menu(page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    try:
        items = await fetch_birthdays_cached()
    except Exception as e:
        logging.error(f"Ошибка чтения дней рождения из Google Календаря: {e}")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Повторить", callback_data="bd:menu")],
            [InlineKeyboardButton(text="🧹 Очистить старые списки БД", callback_data="bd:clean")],
        ])
        return (
            "⚠️ <b>Не удалось прочитать Google Календарь.</b>\n"
            "Проверьте <code>GOOGLE_CALENDAR_ID</code> и права сервисного аккаунта.",
            kb,
        )

    lines = [
        "🎂 <b>Дни рождения и идеи подарков</b>",
        "<i>Даты хранятся постоянно в семейном Google Календаре (повтор каждый год). "
        "Списки идей и бюджет удаляются сами через 3 дня после праздника.</i>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []

    if not items:
        lines.append(
            "В Google Календаре пока нет повторяющихся дней рождения.\n"
            "Нажмите <b>➕ Добавить ДР</b> — бот запишет его на постоянку с ежегодным повтором."
        )
    else:
        total_pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = max(0, min(page, total_pages - 1))
        chunk = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
        cnt_map = await get_gift_ideas_counts_map([(b["id"], b["next_date_iso"]) for b in chunk])

        lines.append(f"<b>Ближайшие даты</b> (всего: <b>{len(items)}</b>):")
        for b in chunk:
            age_s = f", {b['turning_age']} {plural_years(b['turning_age'])}" if b.get("turning_age") else ""
            ideas_n = cnt_map.get(b["id"], 0)
            gift_s = f" 🎁{ideas_n}" if ideas_n > 0 else ""
            when_s = format_days_left(b["days_left"])
            lines.append(
                f"• <b>{b['date_num']}</b> — <b>{html.escape(b['name'])}</b>{age_s} "
                f"({when_s}){gift_s}"
            )
            short = b["name"][:20] + ("…" if len(b["name"]) > 20 else "")
            btn_lbl = f"🎂 {b['date_num']} {short}{gift_s}"
            rows.append([InlineKeyboardButton(text=btn_lbl, callback_data=f"bd:v:{b['bkey']}")])

        if total_pages > 1:
            nav = []
            if page > 0:
                nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"bd:list:{page - 1}"))
            nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="bd:noop"))
            if page < total_pages - 1:
                nav.append(InlineKeyboardButton(text="➡️", callback_data=f"bd:list:{page + 1}"))
            rows.append(nav)

    lines.extend([
        "",
        "<i>Быстро добавить идею:</i> <code>идея подарка Мама: мультиварка</code>",
    ])
    rows.append([
        InlineKeyboardButton(text="➕ Добавить ДР", callback_data="bd:add"),
        InlineKeyboardButton(text="🧹 Очистка БД", callback_data="bd:clean"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_birthday_card(b: dict) -> tuple[str, InlineKeyboardMarkup]:
    bkey = b["bkey"]
    ideas = await get_gift_ideas(b["id"], b["next_date_iso"])
    budget = await get_gift_budget(b["id"], b["next_date_iso"])

    age_line = ""
    if b.get("turning_age"):
        by_s = f" (г.р. {b['birth_year']})" if b.get("birth_year") else ""
        age_line = f"\n• Исполняется: <b>{b['turning_age']} {plural_years(b['turning_age'])}</b>{by_s}"
    bud_s = f"<b>{fmt_rub(budget)} ₽</b>" if budget else "<i>не задан</i>"

    lines = [
        f"🎂 <b>{html.escape(b['name'])}</b>",
        "",
        f"• Дата: <b>{b['date_short']}</b> ({format_days_left(b['days_left'])})"
        f"{age_line}",
        f"• Хранение: <b>постоянно в Google Календаре ✅</b>",
        f"• Бюджет на {b['next_date'].year} г.: {bud_s}",
    ]

    if ideas:
        lines.append(f"\n<b>🎁 Идеи подарков на {b['next_date'].year} г. ({len(ideas)}):</b>")
        for idx, it in enumerate(ideas[:15], start=1):
            mark = "⭐" if int(it.get("is_chosen") or 0) == 1 else "•"
            txt = html.escape(it["idea_text"])
            lines.append(f"{idx}. {mark} <b>{txt}</b>" if mark == "⭐" else f"{idx}. {mark} {txt}")
        if len(ideas) > 15:
            lines.append(f"<i>…и ещё {len(ideas) - 15} шт.</i>")
    else:
        lines.append("\n<i>Идей подарков пока нет — добавляйте сюда весь год!</i>")

    rows: list[list[InlineKeyboardButton]] = []
    if ideas:
        rows.append([
            InlineKeyboardButton(text="➕ Идея", callback_data=f"bd:iadd:{bkey}"),
            InlineKeyboardButton(text=f"🎁 Идеи ({len(ideas)})", callback_data=f"bd:ilist:{bkey}"),
        ])
    else:
        rows.append([InlineKeyboardButton(text="➕ Идея подарка", callback_data=f"bd:iadd:{bkey}")])

    rows.extend([
        [
            InlineKeyboardButton(text="💰 Бюджет", callback_data=f"bd:bud:{bkey}"),
            InlineKeyboardButton(text="💸 В «Траты»", callback_data=f"bd:exp:{bkey}"),
        ],
        [
            InlineKeyboardButton(text="✏️ Изменить ДР", callback_data=f"bd:edit:{bkey}"),
            InlineKeyboardButton(text="🗑 Удалить ДР", callback_data=f"bd:del:{bkey}"),
        ],
        [InlineKeyboardButton(text="📋 Все дни рождения", callback_data="bd:menu")],
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_gift_ideas_screen(b: dict) -> tuple[str, InlineKeyboardMarkup]:
    bkey = b["bkey"]
    ideas = await get_gift_ideas(b["id"], b["next_date_iso"])
    lines = [
        f"🎁 <b>Идеи подарков: {html.escape(b['name'])}</b> ({b['next_date'].year} г.)",
        "<i>Нажмите на идею, чтобы отметить её как выбранный подарок ⭐, или 🗑 чтобы удалить.</i>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []
    if not ideas:
        lines.append("Список идей пуст.")
    else:
        for idx, it in enumerate(ideas[:20], start=1):
            chosen = int(it.get("is_chosen") or 0) == 1
            mark = "⭐" if chosen else "⬜"
            short = it["idea_text"][:22] + ("…" if len(it["idea_text"]) > 22 else "")
            lines.append(f"{idx}. {mark} {html.escape(it['idea_text'])}")
            rows.append([
                InlineKeyboardButton(text=f"{mark} {idx}. {short}", callback_data=f"bd:itog:{it['id']}"),
                InlineKeyboardButton(text="🗑", callback_data=f"bd:idel:{it['id']}"),
            ])
    rows.append([
        InlineKeyboardButton(text="➕ Добавить идею", callback_data=f"bd:iadd:{bkey}"),
        InlineKeyboardButton(text="◀️ К карточке", callback_data=f"bd:v:{bkey}"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


# ================= ВХОД И НАВИГАЦИЯ =================

@router.message(Command("birthdays", "bday"))
async def cmd_birthdays(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_birthdays_menu(0)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:др|дни\s+рождения)$"))
async def open_birthdays_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_birthdays_menu(0)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "bd:menu")
async def open_birthdays_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_birthdays_menu(0)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("bd:list:"))
async def birthdays_page_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    page = int(cb.data.split(":")[-1])
    text, kb = await render_birthdays_menu(page)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data == "bd:noop")
async def bday_noop_cb(cb: CallbackQuery):
    await cb.answer()


@router.callback_query(F.data.startswith("bd:v:"))
async def view_birthday_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Событие не найдено в Google Календаре.", show_alert=True)
        return
    text, kb = await render_birthday_card(b)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= ДОБАВЛЕНИЕ ДНЯ РОЖДЕНИЯ В GOOGLE КАЛЕНДАРЬ =================

@router.callback_query(F.data == "bd:add")
async def add_bday_start_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(BirthdaysFSM.add_name)
    await cb.message.edit_text(
        "➕ <b>Новый день рождения (постоянно в Google Календаре)</b>\n\n"
        "Введите имя / кем приходится (например: <i>«Мама»</i>, <i>«Саша (брат)»</i>, <i>«Ребёнок»</i>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(BirthdaysFSM.add_name)
async def add_bday_name_msg(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Введите имя:")
        return
    await state.update_data(bd_name=name[:60])
    await state.set_state(BirthdaysFSM.add_date)
    await message.answer(
        f"🎂 <b>{html.escape(name)}</b>\n\n"
        "Введите дату рождения:\n"
        "• <code>ДД.ММ</code> (например <code>15.05</code> — без года рождения)\n"
        "• <code>ДД.ММ.ГГГГ</code> (например <code>15.05.1990</code> — бот посчитает возраст)\n"
        "• или <code>15 мая</code> / <code>15 мая 1990</code>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )


@router.message(BirthdaysFSM.add_date)
async def add_bday_date_msg(message: Message, state: FSMContext):
    parsed = parse_birthday_date(message.text or "")
    if not parsed:
        await message.answer(
            "Не понял дату. Введите как <code>15.05</code>, <code>15.05.1990</code> или <code>15 мая 1990</code>:",
            parse_mode="HTML",
        )
        return
    d, m, by = parsed
    await state.update_data(bd_day=d, bd_month=m, bd_year=by)
    await state.set_state(BirthdaysFSM.add_budget)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="bd:addskip")],
        cancel_row(),
    ])
    by_s = f".{by}" if by else ""
    await message.answer(
        f"Дата: <b>{d:02d}.{m:02d}{by_s}</b>\n\n"
        "💰 Укажите планируемый бюджет на подарок на ближайший праздник (или нажмите «Пропустить»):",
        reply_markup=kb,
        parse_mode="HTML",
    )


async def _finalize_add_bday(target: Message | CallbackQuery, state: FSMContext, bot: Bot, budget: float | None):
    data = await state.get_data()
    await state.clear()
    name = data.get("bd_name")
    day = data.get("bd_day")
    month = data.get("bd_month")
    by = data.get("bd_year")
    if not (name and day and month):
        msg = "Сессия устарела. Начните заново через «➕ Добавить ДР»."
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(msg)
        else:
            await target.answer(msg)
        return

    try:
        created = await asyncio.to_thread(gcal_client.add_recurring_birthday, name, int(day), int(month), by)
    except Exception as e:
        logging.error(f"Ошибка записи ДР в Google Календарь: {e}")
        err_msg = "⚠️ Не удалось сохранить событие в Google Календарь. Проверьте <code>GOOGLE_CALENDAR_ID</code> и права доступа."
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(err_msg, parse_mode="HTML")
        else:
            await target.answer(err_msg, parse_mode="HTML")
        return

    _BDAY_ID_CACHE[created["bkey"]] = created["id"]
    if budget and budget > 0:
        await set_gift_budget(created["id"], created["next_date_iso"], budget)

    card_text, kb = await render_birthday_card(created)
    header = "✅ <b>День рождения навсегда добавлен в Google Календарь!</b>\n\n"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(header + card_text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(header + card_text, reply_markup=kb, parse_mode="HTML")

    await notify_partner(
        bot,
        target.from_user.id,
        f"🎂 <b>Новый день рождения в семейном календаре:</b>\n"
        f"• <b>{html.escape(created['name'])}</b> — <b>{created['date_short']}</b> (повтор каждый год)",
    )


@router.callback_query(BirthdaysFSM.add_budget, F.data == "bd:addskip")
async def add_bday_skip_budget_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await _finalize_add_bday(cb, state, bot, None)
    await cb.answer("Добавлено!")


@router.message(BirthdaysFSM.add_budget)
async def add_bday_budget_msg(message: Message, state: FSMContext, bot: Bot):
    val = parse_positive_amount(message.text or "", allow_zero=True)
    if val is None:
        await message.answer("Введите число (например: <code>5000</code>) или нажмите «Пропустить»:", parse_mode="HTML")
        return
    await _finalize_add_bday(message, state, bot, val if val > 0 else None)


# ================= РЕДАКТИРОВАНИЕ И УДАЛЕНИЕ ДР =================

@router.callback_query(F.data.startswith("bd:edit:"))
async def edit_bday_menu_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Событие не найдено.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✏️ Имя", callback_data=f"bd:ednm:{bkey}"),
            InlineKeyboardButton(text="📅 Дата / год", callback_data=f"bd:eddt:{bkey}"),
        ],
        [InlineKeyboardButton(text="◀️ К карточке", callback_data=f"bd:v:{bkey}")],
    ])
    await cb.message.edit_text(
        f"✏️ <b>Изменить день рождения: {html.escape(b['name'])}</b>\n"
        f"• Текущая дата: <b>{b['date_num']}</b>" + (f".{b['birth_year']}" if b.get("birth_year") else ""),
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("bd:ednm:"))
async def edit_bday_name_prompt(cb: CallbackQuery, state: FSMContext):
    bkey = cb.data.split(":")[-1]
    await state.set_state(BirthdaysFSM.edit_name)
    await state.update_data(edit_bkey=bkey)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"bd:v:{bkey}")]])
    await cb.message.edit_text("✏️ Введите новое имя:", reply_markup=kb)
    await cb.answer()


@router.message(BirthdaysFSM.edit_name)
async def edit_bday_name_save(message: Message, state: FSMContext):
    new_name = (message.text or "").strip()
    if not new_name:
        await message.answer("Введите непустое имя:")
        return
    data = await state.get_data()
    bkey = data.get("edit_bkey")
    await state.clear()
    b = await resolve_birthday(bkey)
    if not b:
        await message.answer("Событие не найдено.")
        return
    upd = await asyncio.to_thread(gcal_client.update_birthday_event, b["id"], name=new_name[:60])
    if not upd:
        await message.answer("⚠️ Не удалось обновить событие в Google Календаре.")
        return
    _BDAY_ID_CACHE[upd["bkey"]] = upd["id"]
    text, kb = await render_birthday_card(upd)
    await message.answer("✅ Имя обновлено в Google Календаре:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("bd:eddt:"))
async def edit_bday_date_prompt(cb: CallbackQuery, state: FSMContext):
    bkey = cb.data.split(":")[-1]
    await state.set_state(BirthdaysFSM.edit_date)
    await state.update_data(edit_bkey=bkey)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"bd:v:{bkey}")]])
    await cb.message.edit_text(
        "📅 Введите новую дату (<code>15.05</code> без года рождения или <code>15.05.1990</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(BirthdaysFSM.edit_date)
async def edit_bday_date_save(message: Message, state: FSMContext):
    parsed = parse_birthday_date(message.text or "")
    if not parsed:
        await message.answer("Введите дату как <code>15.05</code> или <code>15.05.1990</code>:", parse_mode="HTML")
        return
    d, m, by = parsed
    data = await state.get_data()
    bkey = data.get("edit_bkey")
    await state.clear()
    b = await resolve_birthday(bkey)
    if not b:
        await message.answer("Событие не найдено.")
        return
    upd = await asyncio.to_thread(
        gcal_client.update_birthday_event,
        b["id"],
        day=d,
        month=m,
        birth_year=by,
        update_birth_year=True,
    )
    if not upd:
        await message.answer("⚠️ Не удалось обновить событие в Google Календаре.")
        return
    _BDAY_ID_CACHE[upd["bkey"]] = upd["id"]
    text, kb = await render_birthday_card(upd)
    await message.answer("✅ Дата обновлена в Google Календаре:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("bd:del:"))
async def delete_bday_confirm_cb(cb: CallbackQuery):
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"bd:delok:{bkey}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"bd:v:{bkey}"),
        ],
    ])
    await cb.message.edit_text(
        f"Удалить день рождения «<b>{html.escape(b['name'])}</b>» ({b['date_num']}) "
        "из Google Календаря и очистить список идей?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("bd:delok:"))
async def delete_bday_execute_cb(cb: CallbackQuery, bot: Bot):
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    await asyncio.to_thread(gcal_client.delete_event, b["id"])
    await delete_gift_data_for_event(b["id"])
    _BDAY_ID_CACHE.pop(bkey, None)

    text, kb = await render_birthdays_menu(0)
    await cb.message.edit_text(
        f"🗑 Удалён ДР: <s>{html.escape(b['name'])}</s>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Удалено!")
    await notify_partner(bot, cb.from_user.id, f"🗑 <b>Удалён день рождения:</b> {html.escape(b['name'])}")


# ================= ИДЕИ ПОДАРКОВ И БЮДЖЕТ =================

@router.callback_query(F.data.startswith("bd:ilist:"))
async def show_gift_ideas_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Событие не найдено.", show_alert=True)
        return
    text, kb = await render_gift_ideas_screen(b)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("bd:iadd:"))
async def add_gift_idea_prompt(cb: CallbackQuery, state: FSMContext):
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Событие не найдено.", show_alert=True)
        return
    await state.set_state(BirthdaysFSM.idea_text)
    await state.update_data(idea_bkey=bkey)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"bd:v:{bkey}")]])
    await cb.message.edit_text(
        f"➕ <b>Новая идея подарка: {html.escape(b['name'])}</b> ({b['next_date'].year} г.)\n\n"
        "Напишите идею (можно сразу несколько, каждую с новой строки или через «;»):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(BirthdaysFSM.idea_text)
async def add_gift_idea_save(message: Message, state: FSMContext, bot: Bot):
    raw = (message.text or "").strip()
    parts = [p.strip()[:120] for p in re.split(r"[\r\n;]+", raw) if p.strip()][:10]
    if not parts:
        await message.answer("Напишите хотя бы одну идею подарка:")
        return
    data = await state.get_data()
    bkey = data.get("idea_bkey")
    await state.clear()
    b = await resolve_birthday(bkey)
    if not b:
        await message.answer("Событие не найдено.")
        return

    for p in parts:
        await add_gift_idea(b["id"], b["next_date_iso"], p, message.from_user.id)

    text, kb = await render_birthday_card(b)
    await message.answer(f"✅ Добавлено идей: <b>{len(parts)}</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await notify_partner(
        bot,
        message.from_user.id,
        f"🎁 <b>Идея подарка ({html.escape(b['name'])}):</b>\n"
        + "\n".join(f"• {html.escape(p)}" for p in parts),
    )


@router.callback_query(F.data.startswith("bd:itog:"))
async def toggle_gift_idea_cb(cb: CallbackQuery):
    idea_id = int(cb.data.split(":")[-1])
    updated = await toggle_gift_idea_chosen(idea_id)
    if not updated:
        await cb.answer("Идея не найдена.", show_alert=True)
        return
    b = await asyncio.to_thread(gcal_client.get_birthday_by_id, updated["gcal_event_id"])
    if not b:
        await cb.answer("Обновлено!")
        return
    _BDAY_ID_CACHE[b["bkey"]] = b["id"]
    text, kb = await render_gift_ideas_screen(b)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Выбран подарок ⭐!" if int(updated["is_chosen"]) == 1 else "Отметка снята")


@router.callback_query(F.data.startswith("bd:idel:"))
async def delete_gift_idea_cb(cb: CallbackQuery):
    idea_id = int(cb.data.split(":")[-1])
    deleted = await delete_gift_idea(idea_id)
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    b = await asyncio.to_thread(gcal_client.get_birthday_by_id, deleted["gcal_event_id"])
    if not b:
        await cb.message.edit_text("🗑 Идея удалена.")
        await cb.answer("Удалено")
        return
    _BDAY_ID_CACHE[b["bkey"]] = b["id"]
    text, kb = await render_gift_ideas_screen(b)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")


@router.callback_query(F.data.startswith("bd:bud:"))
async def edit_gift_budget_prompt(cb: CallbackQuery, state: FSMContext):
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Событие не найдено.", show_alert=True)
        return
    cur_bud = await get_gift_budget(b["id"], b["next_date_iso"])
    await state.set_state(BirthdaysFSM.set_budget)
    await state.update_data(bud_bkey=bkey)
    rows = []
    if cur_bud:
        rows.append([InlineKeyboardButton(text="🧹 Убрать бюджет", callback_data=f"bd:budclr:{bkey}")])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data=f"bd:v:{bkey}")])
    cur_s = f"<b>{fmt_rub(cur_bud)} ₽</b>" if cur_bud else "<i>не задан</i>"
    await cb.message.edit_text(
        f"💰 <b>Бюджет подарка: {html.escape(b['name'])}</b> ({b['next_date'].year} г.)\n"
        f"Сейчас: {cur_s}\n\nВведите сумму в рублях (число, без ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("bd:budclr:"))
async def clear_gift_budget_cb(cb: CallbackQuery, state: FSMContext):
    bkey = cb.data.split(":")[-1]
    await state.clear()
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Событие не найдено.", show_alert=True)
        return
    await set_gift_budget(b["id"], b["next_date_iso"], None)
    text, kb = await render_birthday_card(b)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Бюджет убран")


@router.message(BirthdaysFSM.set_budget)
async def save_gift_budget_msg(message: Message, state: FSMContext):
    val = parse_positive_amount(message.text or "", allow_zero=True)
    if val is None:
        await message.answer("Введите корректное число:")
        return
    data = await state.get_data()
    bkey = data.get("bud_bkey")
    await state.clear()
    b = await resolve_birthday(bkey)
    if not b:
        await message.answer("Событие не найдено.")
        return
    await set_gift_budget(b["id"], b["next_date_iso"], val if val > 0 else None)
    text, kb = await render_birthday_card(b)
    await message.answer("✅ Бюджет обновлён:\n\n" + text, reply_markup=kb, parse_mode="HTML")


# ================= БЫСТРЫЙ ВВОД: "идея подарка Мама: мультиварка" =================

@router.message(F.text.regexp(r"(?i)^идея\s+(?:подарка|др)\s+(.+)$"))
async def quick_add_gift_idea_msg(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^идея\s+(?:подарка|др)\s+(.+)$", message.text.strip())
    if not m:
        return
    body = m.group(1).strip()

    try:
        bdays = await fetch_birthdays_cached()
    except Exception:
        await message.answer("⚠️ Не удалось подключиться к Google Календарю.")
        return

    if not bdays:
        await message.answer(
            "В календаре пока нет дней рождения. Добавьте сначала через /birthdays.",
        )
        return

    matched_bday = None
    idea_text = ""

    sep_m = re.match(r"^([^:—\-]+?)\s*[:—\-]\s*(.+)$", body)
    if sep_m:
        q_name = sep_m.group(1).strip().lower()
        idea_text = sep_m.group(2).strip()
        hits = [b for b in bdays if q_name in b["name"].lower()]
        if len(hits) == 1:
            matched_bday = hits[0]
        elif len(hits) > 1:
            rows = [[InlineKeyboardButton(text=f"🎂 {b['name']} ({b['date_num']})", callback_data=f"bd:iadd:{b['bkey']}")] for b in hits[:6]]
            await message.answer(
                f"Найдено несколько совпадений для «{html.escape(q_name)}» — выберите именинника:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
            return
    else:
        body_low = body.lower()
        for b in sorted(bdays, key=lambda x: len(x["name"]), reverse=True):
            n_low = b["name"].lower()
            if body_low.startswith(n_low + " "):
                matched_bday = b
                idea_text = body[len(b["name"]):].strip()
                break

    if not matched_bday or not idea_text:
        await message.answer(
            "Не удалось точно определить именинника или идею.\n"
            "Пример: <code>идея подарка Мама: мультиварка</code>",
            parse_mode="HTML",
        )
        return

    await add_gift_idea(matched_bday["id"], matched_bday["next_date_iso"], idea_text, message.from_user.id)
    text, kb = await render_birthday_card(matched_bday)
    await message.answer(
        f"✅ Идея добавлена к ДР <b>{html.escape(matched_bday['name'])}</b>: <i>{html.escape(idea_text)}</i>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await notify_partner(
        bot,
        message.from_user.id,
        f"🎁 <b>Идея подарка ({html.escape(matched_bday['name'])}):</b> {html.escape(idea_text)}",
    )


# ================= ЗАПИСЬ ПОДАРКА В «ТРАТЫ» =================

@router.callback_query(F.data == "bd:ecancel")
async def cancel_gift_expense_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_birthdays_menu(0)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Отменено")


@router.callback_query(F.data.startswith("bd:exp:"))
async def start_gift_expense_cb(cb: CallbackQuery, state: FSMContext):
    bkey = cb.data.split(":")[-1]
    b = await resolve_birthday(bkey)
    if not b:
        await cb.answer("Событие не найдено.", show_alert=True)
        return
    ideas = await get_gift_ideas(b["id"], b["next_date_iso"])
    chosen = [it["idea_text"] for it in ideas if int(it.get("is_chosen") or 0) == 1]
    budget = await get_gift_budget(b["id"], b["next_date_iso"])

    desc = f"Подарок на ДР: {b['name']}" + (f" ({', '.join(chosen)[:50]})" if chosen else "")
    await state.update_data(bd_exp_bkey=bkey, bd_exp_desc=desc[:120], bd_exp_bud=budget or 0)
    await state.set_state(BirthdaysFSM.exp_amount)

    rows = []
    if budget and budget > 0:
        rows.append([InlineKeyboardButton(text=f"✅ Взять бюджет: {fmt_rub(budget)} ₽", callback_data="bd:expuse")])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="bd:ecancel")])

    await cb.message.edit_text(
        f"💸 <b>Записать подарок в «Траты»</b>\n• Описание: <i>{html.escape(desc)}</i>\n\n"
        "Введите сумму покупки (число, без ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


async def _ask_gift_pay(target: Message | CallbackQuery, state: FSMContext, amt_val):
    await state.update_data(bd_exp_amt=amt_val)
    await state.set_state(BirthdaysFSM.exp_payment)
    rows = [[InlineKeyboardButton(text=pm, callback_data=f"bd:epay:{i}")] for i, pm in enumerate(PAYMENT_METHODS)]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="bd:ecancel")])
    msg = f"Сумма подарка: <b>{amt_val} ₽</b>\n\n💳 Выберите способ оплаты:"
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(BirthdaysFSM.exp_amount, F.data == "bd:expuse")
async def use_gift_budget_amt_cb(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    bud = float(data.get("bd_exp_bud") or 0)
    if bud <= 0:
        await cb.answer("Бюджет не задан.", show_alert=True)
        return
    amt_val = int(bud) if bud.is_integer() else round(bud, 2)
    await _ask_gift_pay(cb, state, amt_val)
    await cb.answer()


@router.message(BirthdaysFSM.exp_amount)
async def input_gift_expense_amt_msg(message: Message, state: FSMContext):
    val = parse_positive_amount(message.text or "", allow_zero=False)
    if val is None:
        await message.answer("Введите положительную сумму:")
        return
    amt_val = int(val) if val.is_integer() else round(val, 2)
    await _ask_gift_pay(message, state, amt_val)


async def _finalize_gift_expense(cb: CallbackQuery, state: FSMContext, bot: Bot, payment: str, cc_card: dict | None = None):
    data = await state.get_data()
    bkey = data.get("bd_exp_bkey")
    await state.clear()

    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    cat = next((c for c in cats if "подар" in c.lower()), cats[-1])
    today_str = datetime.now().strftime("%d.%m.%Y")
    desc = data.get("bd_exp_desc") or "Подарок на ДР"
    amt_val = data["bd_exp_amt"]
    note = "Из раздела Дни рождения"
    if cc_card:
        note = f"{note} [{cc_card['name']}]"

    row = await asyncio.to_thread(sheets_client.add_expense, today_str, cat, desc, amt_val, payment, note)

    cc_line = ""
    if cc_card:
        upd_cc = await charge_credit_card(cc_card["id"], float(amt_val), row, today_str, desc)
        if upd_cc:
            cc_line = f"\n• Остаток по карте <b>{html.escape(upd_cc['name'])}</b>: <b>{fmt_rub(upd_cc['available'])} ₽</b>"

    pay_disp = f"{payment} ({cc_card['name']})" if cc_card else payment
    details = (
        f"• Дата: {today_str}\n"
        f"• Категория: {html.escape(cat)}\n"
        f"• Описание: {html.escape(desc)}\n"
        f"• Сумма: <b>{amt_val} ₽</b>\n"
        f"• Оплата: {html.escape(pay_disp)}\n"
        f"• Примечание: {html.escape(note)}{cc_line}"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="↩️ Отменить запись", callback_data=f"exp:undo:{row}:{today_str}:{amt_val}")],
        [InlineKeyboardButton(text="🎂 К карточке ДР", callback_data=f"bd:v:{bkey}")],
    ])
    await cb.message.edit_text(f"✅ <b>Подарок записан в «Траты»</b> (строка {row})\n{details}", reply_markup=kb, parse_mode="HTML")
    await notify_partner(bot, cb.from_user.id, f"💸 <b>Трата (подарок на ДР)</b>\n{details}")

    limit_val = await get_category_limit(cat)
    if limit_val and limit_val > 0:
        cat_totals = await asyncio.to_thread(sheets_client.get_expenses_by_category)
        spent = cat_totals.get(cat, 0.0)
        pct = (spent / limit_val) * 100
        if pct >= 80:
            head = "🚨 <b>Превышен лимит" if pct >= 100 else "⚠️ <b>Лимит почти исчерпан"
            alert_text = f"{head} по категории «{html.escape(cat)}»!</b>\n• Потрачено: <b>{fmt_rub(spent)} ₽</b> из <b>{fmt_rub(limit_val)} ₽</b> ({pct:.0f}%)"
            for uid in ALLOWED_USER_IDS:
                if uid and uid in ALLOWED_USER_IDS:
                    try:
                        await bot.send_message(uid, alert_text, parse_mode="HTML")
                    except Exception:
                        pass


@router.callback_query(BirthdaysFSM.exp_payment, F.data.startswith("bd:epay:"))
async def gift_exp_pick_pay_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    payment = PAYMENT_METHODS[int(cb.data.split(":")[-1])]
    if payment == "Кредитная карта":
        cards = await get_credit_cards()
        if cards:
            await state.set_state(BirthdaysFSM.exp_cc)
            rows = [
                [InlineKeyboardButton(text=f"💳 {c['name']} (ост. {fmt_rub(c['available'])} ₽)", callback_data=f"bd:ecc:{c['id']}")]
                for c in cards
            ]
            rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="bd:ecancel")])
            await cb.message.edit_text("💳 Выберите кредитную карту:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
            await cb.answer()
            return
    await _finalize_gift_expense(cb, state, bot, payment)
    await cb.answer("Записано в Траты!")


@router.callback_query(BirthdaysFSM.exp_cc, F.data.startswith("bd:ecc:"))
async def gift_exp_pick_cc_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    card = await get_credit_card_by_id(int(cb.data.split(":")[-1]))
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    await _finalize_gift_expense(cb, state, bot, "Кредитная карта", cc_card=card)
    await cb.answer("Записано в Траты!")


# ================= РУЧНАЯ ОЧИСТКА ПРОШЕДШИХ СПИСКОВ В БД =================

@router.callback_query(F.data == "bd:clean")
async def db_cleanup_info_cb(cb: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧹 Очистить сейчас", callback_data="bd:cleanok")],
        [InlineKeyboardButton(text="◀️ К дням рождения", callback_data="bd:menu")],
    ])
    await cb.message.edit_text(
        "🧹 <b>Автоочистка прошедших списков</b>\n\n"
        "Бот сам выполняет её каждую ночь в 03:00. Удаляются только устаревшие временные записи:\n"
        "• идеи подарков и бюджеты — спустя <b>3 дн.</b> после дня рождения;\n"
        "• выполненные заметки и закрытые покупки лекарств — старше <b>30 дн.</b>;\n"
        "• закрытые желания — старше <b>60 дн.</b>;\n"
        "• архив списка покупок — старше <b>90 дн.</b>;\n"
        "• старые служебные ключи уведомлений — старше <b>90–120 дн.</b>\n\n"
        "<i>Не трогаются: ДР в Google Календаре, аптечка, чеки/рецепты НДФЛ, показания счётчиков, цели на год и кредитки.</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data == "bd:cleanok")
async def db_cleanup_run_cb(cb: CallbackQuery):
    stats = await cleanup_past_lists()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ К дням рождения", callback_data="bd:menu")],
    ])
    if not stats:
        await cb.message.edit_text("✨ База уже чистая — прошедших списков для удаления нет.", reply_markup=kb)
    else:
        lines = ["✅ <b>Очистка выполнена:</b>", ""]
        for lbl, cnt in stats.items():
            lines.append(f"• {html.escape(lbl)}: <b>−{cnt}</b>")
        await cb.message.edit_text("\n".join(lines), reply_markup=kb, parse_mode="HTML")
    await cb.answer("Готово!")
