import asyncio
import calendar
import html
import re
from datetime import date, datetime, timedelta

from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, InputMediaPhoto, BufferedInputFile

from config import ALLOWED_USER_IDS, FAMILY_PROFILES, KOSTYA_ID, VIKA_ID, USERS
from database import (
    add_medicine,
    get_medicines,
    get_medicine_by_id,
    adjust_medicine_qty,
    update_medicine_fields,
    delete_medicine,
    set_medicine_opened,
    update_medicine_opened_date,
    clear_medicine_opened,
    add_med_shopping_item,
    get_active_med_shopping,
    get_med_shopping_by_id,
    set_med_shopping_status,
    get_credit_cards,
    get_credit_card_by_id,
    charge_credit_card,
    add_med_course,
    get_med_courses,
    get_med_course_by_id,
    set_med_course_status,
    unlink_courses_for_medicine,
    add_medicine_photo,
    get_medicine_photos,
    get_medicine_photo_by_id,
    get_med_photo_count,
    delete_medicine_photo,
    delete_medicine_photos,
    get_or_create_travel_trip,
    get_travel_trip_by_id,
    toggle_travel_packed_key,
    set_travel_packed_keys,
    add_health_doc,
    get_health_docs,
    get_health_doc_by_id,
    get_health_doc_years,
    get_health_docs_summary,
    delete_health_doc,
    get_med_course_stats,
    get_course_log_by_id,
    take_course_log,
    skip_course_log,
    record_manual_course_intake,
)
from med_analogs import (
    suggest_substance,
    find_analogs_for_query,
    is_usable_stock,
)
from travel_kit import (
    get_upcoming_vacations,
    evaluate_travel_kit,
)
from notifier import notify_partner
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

MED_CATEGORIES = [
    "Обезболивающее / Жар",
    "Простуда и горло",
    "ЖКТ",
    "Аллергия",
    "Антисептики / Перевязка",
    "Витамины и добавки",
    "Детское",
    "Другое",
]

MED_PROFILES = FAMILY_PROFILES
PROFILE_ICON_MAP = {name: icon for name, icon in MED_PROFILES}
PROFILE_BY_KEY = {f"p{i}": name for i, (name, _) in enumerate(MED_PROFILES)}

PAYMENT_METHODS = [
    "Банковская карта",
    "Кредитная карта",
    "Наличные",
    "СБП / Перевод",
]

TIME_PRESETS = {
    "1m": ["09:00"],
    "1e": ["20:00"],
    "2": ["09:00", "21:00"],
    "3": ["09:00", "14:00", "20:00"],
}

NOTE_PRESETS = {
    "skip": "",
    "food": "после еды",
    "empty": "натощак",
    "bed": "перед сном",
}

PAGE_SIZE = 10


class MedFSM(StatesGroup):
    # Добавление в аптечку
    add_name = State()
    add_substance = State()
    add_cat = State()
    add_profile = State()
    add_qty = State()
    add_exp = State()
    add_note = State()

    # Редактирование существующей позиции
    edit_qty = State()
    edit_exp = State()
    edit_note = State()
    edit_substance = State()

    # Срок годности после вскрытия
    open_custom_days = State()
    open_custom_date = State()

    # Фото и инструкции
    photo_upload = State()

    # Курсы приёма
    crs_manual_name = State()
    crs_dose = State()
    crs_times = State()
    crs_duration = State()
    crs_note = State()

    # Поиск по аптечке и аналогам
    search = State()
    analog_query = State()

    # Архив чеков / рецептов и НДФЛ
    tax_title = State()
    tax_amount = State()
    tax_upload = State()

    # Список покупок
    shop_add_name = State()
    shop_add_note = State()

    # Отметка "Куплено" -> обновление аптечки
    buy_qty = State()
    buy_exp = State()

    # Запись покупки в "Траты"
    buy_exp_amount = State()
    buy_exp_pay = State()
    buy_exp_cc = State()


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def fmt_num(val: float) -> str:
    q = float(val)
    return str(int(q)) if q.is_integer() else f"{q:g}"


def fmt_qty(qty: float, unit: str) -> str:
    return f"{fmt_num(qty)} {unit}"


def fmt_profile(for_whom: str | None) -> str:
    name = (for_whom or "Общее").strip() or "Общее"
    icon = PROFILE_ICON_MAP.get(name, "👤")
    return f"{icon} {name}"


def fmt_shelf_days(days: int) -> str:
    if days == 365:
        return "1 год"
    if days % 30 == 0 and days >= 60:
        return f"{days // 30} мес."
    return f"{days} дн."


def parse_quantity(raw: str) -> tuple[float, str] | None:
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*(.*)$", raw.strip())
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    if val < 0:
        return None
    unit = m.group(2).strip() or "шт."
    return round(val, 2), unit


def parse_dose_input(raw: str, default_unit: str) -> tuple[float, str] | None:
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*(.*)$", raw.strip())
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    if val <= 0:
        return None
    val = round(val, 2)
    unit = m.group(2).strip() or default_unit
    return val, f"{fmt_num(val)} {unit}"


def parse_course_times(raw: str) -> list[str] | None:
    tokens = [t for t in re.split(r"[\s,;]+", raw.strip()) if t]
    if not tokens or len(tokens) > 8:
        return None
    result = set()
    for tok in tokens:
        m = re.match(r"^([01]?\d|2[0-3])(?:[:.]?([0-5]\d))?$", tok)
        if not m:
            return None
        hh = int(m.group(1))
        mm = int(m.group(2)) if m.group(2) is not None else 0
        result.add(f"{hh:02d}:{mm:02d}")
    return sorted(result) if result else None


def parse_expiry(raw: str) -> tuple[str, str] | None:
    s = raw.strip()

    m_my = re.match(r"^(\d{1,2})[./-](\d{2}|\d{4})$", s)
    if m_my:
        month = int(m_my.group(1))
        year = int(m_my.group(2))
        if year < 100:
            year += 2000
        if not (1 <= month <= 12 and 2020 <= year <= 2050):
            return None
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, last_day).isoformat(), f"{month:02d}.{year}"

    m_dmy = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})$", s)
    if m_dmy:
        day, month, year = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if year < 100:
            year += 2000
        if not (2020 <= year <= 2050):
            return None
        try:
            dt = date(year, month, day)
        except ValueError:
            return None
        return dt.isoformat(), dt.strftime("%d.%m.%Y")

    m_iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m_iso:
        year, month, day = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if not (2020 <= year <= 2050):
            return None
        try:
            dt = date(year, month, day)
        except ValueError:
            return None
        return dt.isoformat(), dt.strftime("%d.%m.%Y")

    m_ym = re.match(r"^(\d{4})-(\d{1,2})$", s)
    if m_ym:
        year, month = int(m_ym.group(1)), int(m_ym.group(2))
        if not (1 <= month <= 12 and 2020 <= year <= 2050):
            return None
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, last_day).isoformat(), f"{month:02d}.{year}"

    return None


def parse_shelf_period(raw: str) -> int | None:
    s = raw.strip().lower()
    m = re.match(r"^(\d+)\s*([а-яa-z.]*)$", s)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2)
    if n <= 0:
        return None
    if unit.startswith("нед"):
        days = n * 7
    elif unit.startswith("мес"):
        days = n * 30
    elif unit.startswith(("год", "лет", "г")):
        days = n * 365
    elif not unit or unit.startswith(("д", "сут")):
        days = n
    else:
        return None
    return days if 1 <= days <= 3650 else None


def parse_open_date(raw: str, today: date | None = None) -> date | None:
    if today is None:
        today = date.today()
    s = raw.strip().lower()
    if s == "сегодня":
        return today
    if s == "вчера":
        return today - timedelta(days=1)
    if s == "позавчера":
        return today - timedelta(days=2)

    m_dmy = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})$", s)
    if m_dmy:
        day, month, year = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if year < 100:
            year += 2000
        try:
            return date(year, month, day)
        except ValueError:
            return None

    m_dm = re.match(r"^(\d{1,2})[./-](\d{1,2})$", s)
    if m_dm:
        day, month = int(m_dm.group(1)), int(m_dm.group(2))
        try:
            cand = date(today.year, month, day)
        except ValueError:
            return None
        if cand > today:
            try:
                cand = date(today.year - 1, month, day)
            except ValueError:
                return None
        return cand

    return None


def get_effective_expiry_info(med: dict, today: date | None = None) -> dict:
    if today is None:
        today = date.today()
    candidates = []
    if med.get("expiry_date"):
        try:
            b_dt = date.fromisoformat(med["expiry_date"])
            candidates.append(("box", b_dt, (b_dt - today).days))
        except ValueError:
            pass
    if med.get("open_expiry_date"):
        try:
            o_dt = date.fromisoformat(med["open_expiry_date"])
            candidates.append(("open", o_dt, (o_dt - today).days))
        except ValueError:
            pass
    if not candidates:
        return {"source": None, "date": None, "days_left": None}
    src, dt_val, d_left = min(candidates, key=lambda x: x[1])
    return {"source": src, "date": dt_val, "days_left": d_left}


def get_med_status(med: dict, today: date | None = None) -> tuple[str, str, bool, int]:
    if today is None:
        today = date.today()

    eff = get_effective_expiry_info(med, today)
    src = eff["source"]
    days_left = eff["days_left"]
    shelf_days = int(med.get("open_shelf_days") or 0)

    qty = float(med["qty"])
    thr = float(med.get("low_threshold") or 0)

    if days_left is not None and days_left < 0:
        tag = "после вскрытия, " if src == "open" else ""
        return "⚫", f"{tag}ПРОСРОЧЕНО ({abs(days_left)} дн.)", True, 0
    if days_left is not None and days_left == 0:
        tag = "после вскрытия " if src == "open" else ""
        return "🔴", f"{tag}истекает СЕГОДНЯ", True, 1

    if src == "box" and days_left is not None:
        if days_left <= 30:
            return "🔴", f"ост. {days_left} дн.", True, 2
        if days_left <= 60:
            return "🟡", f"ост. {days_left} дн.", True, 3
    elif src == "open" and days_left is not None:
        if days_left <= 3:
            return "🔴", f"после вскрытия ост. {days_left} дн.", True, 2
        if days_left <= 7:
            return "🟠", f"после вскрытия ост. {days_left} дн.", True, 3
        if shelf_days >= 60 and days_left <= 30:
            return "🟡", f"после вскрытия ост. {days_left} дн.", True, 3

    if qty <= 0:
        return "🟠", "закончилось", True, 4
    if thr > 0 and qty <= thr:
        return "🟡", "мало осталось", True, 5
    return "🟢", "в порядке", False, 6


def cancel_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="med:cancel")]


async def render_med_menu() -> tuple[str, InlineKeyboardMarkup]:
    meds = await get_medicines()
    shop = await get_active_med_shopping()
    courses = await get_med_courses(include_finished=False)
    active_crs = sum(1 for c in courses if c["status"] == "active")
    today = date.today()

    warn_cnt = sum(1 for m in meds if get_med_status(m, today)[2])
    expired_cnt = sum(
        1 for m in meds
        if (get_effective_expiry_info(m, today)["days_left"] is not None
            and get_effective_expiry_info(m, today)["days_left"] < 0)
    )
    opened_cnt = sum(1 for m in meds if m.get("open_expiry_date"))

    prof_counts = {name: 0 for name, _ in MED_PROFILES}
    for m in meds:
        p = m.get("for_whom") or "Общее"
        prof_counts[p] = prof_counts.get(p, 0) + 1

    lines = [
        "💊 <b>Домашняя аптечка и курсы приёма</b>",
        "",
        f"• Позиций в аптечке: <b>{len(meds)}</b> (вскрыто: <b>{opened_cnt}</b>)",
        f"• Просрочено: <b>{expired_cnt}</b> | Требуют внимания: <b>{warn_cnt}</b>",
        f"• Активных курсов: <b>{active_crs}</b> | К покупке: <b>{len(shop)}</b>",
        "",
        "<i>В чат:</i> <code>аптечка аста</code> | <code>аналог нурофен</code>",
    ]
    warn_label = f"⚠️ Срок / мало ({warn_cnt})" if warn_cnt else "⚠️ Срок / мало"
    crs_label = f"⏰ Курсы ({active_crs})" if active_crs else "⏰ Курсы приёма"
    shop_label = f"🛒 Купить ({len(shop)})" if shop else "🛒 Купить лекарства"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📦 Вся аптечка", callback_data="med:inv:all:0"),
            InlineKeyboardButton(text=warn_label, callback_data="med:warn"),
        ],
        [
            InlineKeyboardButton(text=f"👨 Участник 1 ({prof_counts.get('Участник 1', 0)})", callback_data="med:inv:p1:0"),
            InlineKeyboardButton(text=f"👩 Участник 2 ({prof_counts.get('Участник 2', 0)})", callback_data="med:inv:p2:0"),
        ],
        [
            InlineKeyboardButton(text=f"👧 Ребёнок ({prof_counts.get('Ребёнок', 0)})", callback_data="med:inv:p3:0"),
            InlineKeyboardButton(text=f"👨‍👩‍👧 Общее ({prof_counts.get('Общее', 0)})", callback_data="med:inv:p0:0"),
        ],
        [
            InlineKeyboardButton(text=crs_label, callback_data="med:crs:list"),
            InlineKeyboardButton(text=shop_label, callback_data="med:shop"),
        ],
        [
            InlineKeyboardButton(text="➕ Добавить лекарство", callback_data="med:add"),
            InlineKeyboardButton(text="🔎 Поиск", callback_data="med:find"),
        ],
        [
            InlineKeyboardButton(text="🔁 Найти аналог дома", callback_data="med:anaq"),
            InlineKeyboardButton(text="🧳 В дорогу", callback_data="med:trip:list"),
        ],
        [InlineKeyboardButton(text="🧾 Вычет и чеки (НДФЛ)", callback_data="med:tax")],
    ])
    return "\n".join(lines), kb


async def render_med_card(med: dict) -> tuple[str, InlineKeyboardMarkup]:
    today = date.today()
    icon, status_text, _, _ = get_med_status(med, today)
    exp_disp = html.escape(med["expiry_label"] or "не указан")
    prof_disp = html.escape(fmt_profile(med.get("for_whom")))
    raw_sub = (med.get("active_substance") or "").strip()
    sub_line = f"\n• Вещество: <b>{html.escape(raw_sub)}</b>" if raw_sub else ""
    photo_cnt = await get_med_photo_count(med["id"])
    photo_line = f"\n• Фото / инстр.: <b>{photo_cnt} шт.</b>" if photo_cnt > 0 else ""
    note_line = f"\n• Примечание: <i>{html.escape(med['note'])}</i>" if med.get("note") else ""

    open_block = ""
    is_opened = bool(med.get("open_expiry_date"))
    if is_opened:
        try:
            opened_dt = date.fromisoformat(med["opened_at"])
            open_exp_dt = date.fromisoformat(med["open_expiry_date"])
            o_left = (open_exp_dt - today).days
            o_tail = (
                f"ост. {o_left} дн."
                if o_left > 0
                else ("истекает сегодня" if o_left == 0 else f"истёк {abs(o_left)} дн. назад")
            )
            open_block = (
                f"\n• Вскрыто: <b>{opened_dt.strftime('%d.%m.%Y')}</b> "
                f"(срок {fmt_shelf_days(int(med.get('open_shelf_days') or 0))})"
                f"\n• После вскрытия до: <b>{open_exp_dt.strftime('%d.%m.%Y')}</b> ({o_tail})"
            )
        except Exception:
            pass

    text = (
        f"{icon} <b>{html.escape(med['name'])}</b>\n\n"
        f"• Категория: {html.escape(med['category'])}\n"
        f"• Кому: <b>{prof_disp}</b>{sub_line}\n"
        f"• Остаток: <b>{html.escape(fmt_qty(med['qty'], med['unit']))}</b>\n"
        f"• Срок на упаковке: <b>{exp_disp}</b> ({status_text})"
        f"{open_block}"
        f"{photo_line}"
        f"{note_line}"
    )
    mid = med["id"]
    open_btn_text = "🧴 После вскрытия" if is_opened else "🧴 Открыли сегодня"
    photo_btn_text = f"📷 Фото ({photo_cnt})" if photo_cnt > 0 else "📷 Фото / инстр."
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="➖ 1", callback_data=f"med:adj:{mid}:-1"),
            InlineKeyboardButton(text="➕ 1", callback_data=f"med:adj:{mid}:+1"),
            InlineKeyboardButton(text="✏️ Остаток", callback_data=f"med:qty:{mid}"),
        ],
        [
            InlineKeyboardButton(text="📅 Срок коробки", callback_data=f"med:exp:{mid}"),
            InlineKeyboardButton(text=open_btn_text, callback_data=f"med:open:{mid}"),
        ],
        [
            InlineKeyboardButton(text="🧪 Вещество", callback_data=f"med:sub:{mid}"),
            InlineKeyboardButton(text="🔁 Аналоги", callback_data=f"med:ana:{mid}"),
        ],
        [
            InlineKeyboardButton(text="👤 Кому", callback_data=f"med:who:{mid}"),
            InlineKeyboardButton(text="⏰ Курс приёма", callback_data=f"med:crs:from:{mid}"),
        ],
        [
            InlineKeyboardButton(text=photo_btn_text, callback_data=f"med:ph:list:{mid}"),
            InlineKeyboardButton(text="🛒 В покупки", callback_data=f"med:toshop:{mid}"),
        ],
        [
            InlineKeyboardButton(text="💬 Заметка", callback_data=f"med:note:{mid}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"med:del:{mid}"),
        ],
        [
            InlineKeyboardButton(text="📦 К списку", callback_data="med:inv:all:0"),
            InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu"),
        ],
    ])
    return text, kb


# ================= ГЛАВНОЕ МЕНЮ =================

@router.message(F.text == "💊 Лекарства")
async def open_medicines_menu(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_med_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "med:menu")
async def medicines_menu_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_med_menu()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "med:cancel")
async def cancel_med_fsm(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_med_menu()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Отменено")


# ================= ТРЕКЕР КУРСА ПРИЁМА =================

def format_course_progress(course: dict, today: date | None = None) -> str:
    if today is None:
        today = date.today()
    start_dt = date.fromisoformat(course["start_date"])
    if course.get("end_date") and course.get("total_days"):
        end_dt = date.fromisoformat(course["end_date"])
        day_num = max(1, min(int(course["total_days"]), (today - start_dt).days + 1))
        return f"день {day_num} из {course['total_days']} (до {end_dt.strftime('%d.%m.%Y')})"
    return f"постоянный приём (с {start_dt.strftime('%d.%m.%Y')})"


def next_scheduled_hint(times_list: list[str], now: datetime | None = None) -> str:
    if now is None:
        now = datetime.now()
    for t_str in sorted(times_list):
        hh, mm = map(int, t_str.split(":"))
        slot = datetime(now.year, now.month, now.day, hh, mm)
        if slot > now:
            return f"сегодня в {t_str}"
    return f"завтра в {sorted(times_list)[0]}"


async def render_courses_list() -> tuple[str, InlineKeyboardMarkup]:
    courses = await get_med_courses(include_finished=False)
    if not courses:
        text = (
            "⏰ <b>Курсы приёма лекарств</b>\n\n"
            "Активных курсов сейчас нет.\n"
            "Создайте напоминание — бот будет писать по расписанию с кнопкой <b>✅ Выпил(а)</b> "
            "и сам списывать дозу из аптечки."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Новый курс", callback_data="med:crs:add")],
            [InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu")],
        ])
        return text, kb

    lines = [f"⏰ <b>Курсы приёма</b> ({len(courses)} шт.)", ""]
    buttons = []
    today = date.today()
    for c in courses:
        badge = "▶️" if c["status"] == "active" else "⏸"
        times_str = c["times_csv"].replace(",", ", ")
        prog = format_course_progress(c, today)
        lines.append(
            f"{badge} <b>{html.escape(c['med_name'])}</b> — {html.escape(c['dose_label'])}\n"
            f"   {times_str} | {html.escape(c['recipient_label'])} | {prog}"
        )
        short = c["med_name"][:22] + ("…" if len(c["med_name"]) > 22 else "")
        buttons.append([InlineKeyboardButton(
            text=f"{badge} {short} ({times_str})",
            callback_data=f"med:crs:view:{c['id']}",
        )])

    buttons.append([
        InlineKeyboardButton(text="➕ Новый курс", callback_data="med:crs:add"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="med:menu"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


async def render_course_card(course: dict) -> tuple[str, InlineKeyboardMarkup]:
    stats = await get_med_course_stats(course["id"])
    status_disp = {
        "active": "🟢 Активен",
        "paused": "⏸ На паузе",
        "done": "🏁 Завершён",
        "deleted": "🗑 Удалён",
    }.get(course["status"], course["status"])
    times_disp = course["times_csv"].replace(",", ", ")
    prog = format_course_progress(course)
    note_line = f"\n• Примечание: <i>{html.escape(course['note'])}</i>" if course.get("note") else ""

    stock_line = ""
    if course.get("medicine_id"):
        med = await get_medicine_by_id(course["medicine_id"])
        if med:
            stock_line = f"\n• Остаток в аптечке: <b>{html.escape(fmt_qty(med['qty'], med['unit']))}</b>"

    text = (
        f"⏰ <b>Курс: {html.escape(course['med_name'])}</b>\n\n"
        f"• Статус: <b>{status_disp}</b>\n"
        f"• Доза: <b>{html.escape(course['dose_label'])}</b>\n"
        f"• Время: <b>{times_disp}</b>\n"
        f"• Срок: {prog}\n"
        f"• Кому напоминать: <b>{html.escape(course['recipient_label'])}</b>"
        f"{stock_line}{note_line}\n\n"
        f"• Отмечено приёмов: <b>{stats['taken']}</b> | Пропущено: <b>{stats['skipped']}</b>"
    )
    cid = course["id"]
    rows = []
    if course["status"] in ("active", "paused"):
        rows.append([InlineKeyboardButton(
            text="✅ Отметить приём сейчас",
            callback_data=f"med:crs:take:{cid}",
        )])
        if course["status"] == "active":
            rows.append([
                InlineKeyboardButton(text="⏸ Пауза", callback_data=f"med:crs:pause:{cid}"),
                InlineKeyboardButton(text="🏁 Завершить", callback_data=f"med:crs:finish:{cid}"),
            ])
        else:
            rows.append([
                InlineKeyboardButton(text="▶️ Возобновить", callback_data=f"med:crs:resume:{cid}"),
                InlineKeyboardButton(text="🏁 Завершить", callback_data=f"med:crs:finish:{cid}"),
            ])

    if course.get("medicine_id"):
        rows.append([
            InlineKeyboardButton(text="💊 Карточка лекарства", callback_data=f"med:view:{course['medicine_id']}"),
            InlineKeyboardButton(text="🗑 Удалить курс", callback_data=f"med:crs:del:{cid}"),
        ])
    else:
        rows.append([InlineKeyboardButton(text="🗑 Удалить курс", callback_data=f"med:crs:del:{cid}")])

    rows.append([
        InlineKeyboardButton(text="⏰ Все курсы", callback_data="med:crs:list"),
        InlineKeyboardButton(text="🏠 Меню аптечки", callback_data="med:menu"),
    ])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "med:crs:list")
async def show_courses_list(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_courses_list()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("med:crs:view:"))
async def view_course_card(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    cid = int(cb.data.split(":")[-1])
    course = await get_med_course_by_id(cid)
    if not course or course["status"] == "deleted":
        await cb.answer("Курс не найден.", show_alert=True)
        return
    text, kb = await render_course_card(course)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "med:crs:add")
async def course_add_pick_source(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    meds = await get_medicines()
    rows = []
    for m in meds[:12]:
        qty_str = fmt_qty(m["qty"], m["unit"])
        p_icon = PROFILE_ICON_MAP.get(m.get("for_whom") or "Общее", "👤")
        short = m["name"][:20] + ("…" if len(m["name"]) > 20 else "")
        rows.append([InlineKeyboardButton(
            text=f"{p_icon} {short} ({qty_str})",
            callback_data=f"med:crs:pick:{m['id']}",
        )])
    rows.append([InlineKeyboardButton(text="✏️ Ввести название вручную", callback_data="med:crs:manual")])
    rows.append([InlineKeyboardButton(text="◀️ Назад к курсам", callback_data="med:crs:list")])

    hint = "Выберите лекарство из аптечки (чтобы доза списывалась автоматически) или введите название вручную:"
    if not meds:
        hint = "Аптечка пока пуста — можете ввести название препарата вручную (без автосписания остатка):"

    await cb.message.edit_text(
        f"⏰ <b>Новый курс приёма</b>\n\n{hint}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


async def prompt_course_dose(target: Message | CallbackQuery, state: FSMContext, med_name: str, default_unit: str):
    await state.set_state(MedFSM.crs_dose)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"1 {default_unit}", callback_data="med:crs:dset:1"),
            InlineKeyboardButton(text=f"2 {default_unit}", callback_data="med:crs:dset:2"),
        ],
        cancel_row(),
    ])
    msg = (
        f"💊 Курс: <b>{html.escape(med_name)}</b>\n\n"
        f"Сколько принимать за 1 раз? Нажмите кнопку или введите текстом (например: <code>1 таб</code>, <code>0.5 таб</code>, <code>5 мл</code>):"
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:crs:from:"))
async def course_start_from_med_card(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    await state.update_data(
        crs_med_id=med["id"],
        crs_med_name=med["name"],
        crs_default_unit=med["unit"] or "шт.",
    )
    await prompt_course_dose(cb, state, med["name"], med["unit"] or "шт.")
    await cb.answer()


@router.callback_query(F.data.startswith("med:crs:pick:"))
async def course_pick_from_list(cb: CallbackQuery, state: FSMContext):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    await state.update_data(
        crs_med_id=med["id"],
        crs_med_name=med["name"],
        crs_default_unit=med["unit"] or "шт.",
    )
    await prompt_course_dose(cb, state, med["name"], med["unit"] or "шт.")
    await cb.answer()


@router.callback_query(F.data == "med:crs:manual")
async def course_manual_name_prompt(cb: CallbackQuery, state: FSMContext):
    await state.set_state(MedFSM.crs_manual_name)
    await cb.message.edit_text(
        "✏️ Введите название препарата (без привязки к остатку аптечки):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
    )
    await cb.answer()


@router.message(MedFSM.crs_manual_name)
async def course_manual_name_input(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Введите название препарата:")
        return
    await state.update_data(
        crs_med_id=None,
        crs_med_name=name,
        crs_default_unit="шт.",
    )
    await prompt_course_dose(message, state, name, "шт.")


async def prompt_course_times(target: Message | CallbackQuery, state: FSMContext, dose_label: str):
    await state.set_state(MedFSM.crs_times)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="1 р/д — 09:00", callback_data="med:crs:tpreset:1m"),
            InlineKeyboardButton(text="1 р/д — 20:00", callback_data="med:crs:tpreset:1e"),
        ],
        [
            InlineKeyboardButton(text="2 р/д (09:00, 21:00)", callback_data="med:crs:tpreset:2"),
        ],
        [
            InlineKeyboardButton(text="3 р/д (09:00, 14:00, 20:00)", callback_data="med:crs:tpreset:3"),
        ],
        [InlineKeyboardButton(text="✏️ Своё время", callback_data="med:crs:tcust")],
        cancel_row(),
    ])
    msg = (
        f"Доза за приём: <b>{html.escape(dose_label)}</b>\n\n"
        "⏰ Выберите время напоминаний или введите своё (через запятую, например: <code>08:30, 20:30</code>):"
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(MedFSM.crs_dose, F.data.startswith("med:crs:dset:"))
async def course_dose_preset(cb: CallbackQuery, state: FSMContext):
    val = float(cb.data.split(":")[-1])
    data = await state.get_data()
    unit = data.get("crs_default_unit", "шт.")
    dose_label = f"{fmt_num(val)} {unit}"
    await state.update_data(crs_dose_qty=val, crs_dose_label=dose_label)
    await prompt_course_times(cb, state, dose_label)
    await cb.answer()


@router.message(MedFSM.crs_dose)
async def course_dose_input(message: Message, state: FSMContext):
    data = await state.get_data()
    unit = data.get("crs_default_unit", "шт.")
    parsed = parse_dose_input(message.text or "", unit)
    if not parsed:
        await message.answer(
            "Введите положительное число (например: <code>1</code>, <code>0.5</code> или <code>5 мл</code>):",
            parse_mode="HTML",
        )
        return
    dose_qty, dose_label = parsed
    await state.update_data(crs_dose_qty=dose_qty, crs_dose_label=dose_label)
    await prompt_course_times(message, state, dose_label)


async def prompt_course_duration(target: Message | CallbackQuery, state: FSMContext, times_list: list[str]):
    await state.set_state(MedFSM.crs_duration)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="5 дн.", callback_data="med:crs:dur:5"),
            InlineKeyboardButton(text="7 дн.", callback_data="med:crs:dur:7"),
            InlineKeyboardButton(text="10 дн.", callback_data="med:crs:dur:10"),
        ],
        [
            InlineKeyboardButton(text="14 дн.", callback_data="med:crs:dur:14"),
            InlineKeyboardButton(text="30 дн.", callback_data="med:crs:dur:30"),
            InlineKeyboardButton(text="♾ Постоянно", callback_data="med:crs:dur:inf"),
        ],
        cancel_row(),
    ])
    msg = (
        f"Расписание: <b>{', '.join(times_list)}</b>\n\n"
        "📅 Выберите длительность курса или введите число дней вручную (например: <code>21</code>):"
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(MedFSM.crs_times, F.data.startswith("med:crs:tpreset:"))
async def course_times_preset(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":")[-1]
    times_list = TIME_PRESETS[key]
    await state.update_data(crs_times=times_list)
    await prompt_course_duration(cb, state, times_list)
    await cb.answer()


@router.callback_query(MedFSM.crs_times, F.data == "med:crs:tcust")
async def course_times_custom_prompt(cb: CallbackQuery):
    await cb.message.edit_text(
        "⏰ Введите время напоминаний в формате <b>ЧЧ:ММ</b> (можно несколько через запятую или пробел, например: <code>08:30, 14:00, 21:30</code>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.crs_times)
async def course_times_input(message: Message, state: FSMContext):
    parsed = parse_course_times(message.text or "")
    if not parsed:
        await message.answer(
            "Не понял время. Введите, например: <code>09:00</code> или <code>08:30, 20:30</code>:",
            parse_mode="HTML",
        )
        return
    await state.update_data(crs_times=parsed)
    await prompt_course_duration(message, state, parsed)


async def prompt_course_recipient(target: Message | CallbackQuery, total_days: int | None):
    uid = target.from_user.id
    partner_id = VIKA_ID if uid == KOSTYA_ID else KOSTYA_ID
    rows = [[InlineKeyboardButton(text="👤 Только мне", callback_data="med:crs:who:me")]]
    if partner_id and partner_id in ALLOWED_USER_IDS:
        p_name = USERS.get(partner_id, "Партнёру")
        rows.append([InlineKeyboardButton(text=f"👤 {p_name}", callback_data="med:crs:who:partner")])
    rows.append([InlineKeyboardButton(text="👨‍👩‍👧 Обоим (общее)", callback_data="med:crs:who:both")])
    rows.append(cancel_row())

    dur_disp = f"{total_days} дн." if total_days else "Постоянно"
    msg = (
        f"Длительность: <b>{dur_disp}</b>\n\n"
        "🔔 Кому присылать напоминания о приёме?"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(MedFSM.crs_duration, F.data.startswith("med:crs:dur:"))
async def course_duration_preset(cb: CallbackQuery, state: FSMContext):
    raw = cb.data.split(":")[-1]
    total_days = None if raw == "inf" else int(raw)
    await state.update_data(crs_total_days=total_days)
    await prompt_course_recipient(cb, total_days)
    await cb.answer()


@router.message(MedFSM.crs_duration)
async def course_duration_input(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 3650):
        await message.answer("Введите количество дней числом (от 1 до 3650):")
        return
    total_days = int(raw)
    await state.update_data(crs_total_days=total_days)
    await prompt_course_recipient(message, total_days)


@router.callback_query(F.data.startswith("med:crs:who:"))
async def course_pick_recipient(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split(":")[-1]
    uid = cb.from_user.id
    if choice == "me":
        rec_id = uid
        rec_label = USERS.get(uid, "Только мне")
    elif choice == "partner":
        rec_id = VIKA_ID if uid == KOSTYA_ID else KOSTYA_ID
        rec_label = USERS.get(rec_id, "Партнёру")
    else:
        rec_id = 0
        rec_label = "Обоим (общее)"

    await state.update_data(crs_rec_id=rec_id, crs_rec_label=rec_label)
    await state.set_state(MedFSM.crs_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🍽 После еды", callback_data="med:crs:note:food"),
            InlineKeyboardButton(text="💧 Натощак", callback_data="med:crs:note:empty"),
        ],
        [
            InlineKeyboardButton(text="🌙 Перед сном", callback_data="med:crs:note:bed"),
            InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:crs:note:skip"),
        ],
        cancel_row(),
    ])
    await cb.message.edit_text(
        f"Получатель: <b>{html.escape(rec_label)}</b>\n\n"
        "💬 Добавьте примечание к приёму или выберите вариант ниже:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


async def finalize_create_course(target: Message | CallbackQuery, state: FSMContext, bot: Bot, note: str):
    data = await state.get_data()
    await state.clear()

    if "crs_med_name" not in data or "crs_times" not in data:
        msg = "Сессия создания курса устарела. Начните заново через меню «⏰ Курсы приёма»."
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(msg)
        else:
            await target.answer(msg)
        return

    cid = await add_med_course(
        medicine_id=data.get("crs_med_id"),
        med_name=data["crs_med_name"],
        dose_qty=data["crs_dose_qty"],
        dose_label=data["crs_dose_label"],
        times_list=data["crs_times"],
        total_days=data.get("crs_total_days"),
        recipient_id=data["crs_rec_id"],
        recipient_label=data["crs_rec_label"],
        creator_id=target.from_user.id,
        note=note,
    )
    course = await get_med_course_by_id(cid)
    card_text, kb = await render_course_card(course)
    first_hint = next_scheduled_hint(data["crs_times"])
    header = f"✅ <b>Курс приёма создан!</b>\n<i>Первое напоминание: {first_hint}</i>\n\n"

    if isinstance(target, CallbackQuery):
        await target.message.edit_text(header + card_text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(header + card_text, reply_markup=kb, parse_mode="HTML")

    rec_id = data["crs_rec_id"]
    if rec_id == 0 or rec_id != target.from_user.id:
        times_disp = ", ".join(data["crs_times"])
        dur_disp = f"{data['crs_total_days']} дн." if data.get("crs_total_days") else "постоянно"
        note_s = f"\n• Примечание: {html.escape(note)}" if note else ""
        await notify_partner(
            bot,
            target.from_user.id,
            f"⏰ <b>Новый курс приёма:</b> {html.escape(data['crs_med_name'])}\n"
            f"• Доза: <b>{html.escape(data['crs_dose_label'])}</b> | Время: <b>{times_disp}</b>\n"
            f"• Срок: {dur_disp} | Для кого: {html.escape(data['crs_rec_label'])}{note_s}",
        )


@router.callback_query(MedFSM.crs_note, F.data.startswith("med:crs:note:"))
async def course_note_preset_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    key = cb.data.split(":")[-1]
    await finalize_create_course(cb, state, bot, NOTE_PRESETS.get(key, ""))
    await cb.answer("Курс запущен!")


@router.message(MedFSM.crs_note)
async def course_note_text_cb(message: Message, state: FSMContext, bot: Bot):
    await finalize_create_course(message, state, bot, (message.text or "").strip())


# --- Управление существующим курсом ---

def _stock_after_intake_lines(updated_med: dict | None) -> tuple[str, InlineKeyboardMarkup | None]:
    if not updated_med:
        return "", None
    qty_str = html.escape(fmt_qty(updated_med["qty"], updated_med["unit"]))
    line = f"\n• Остаток в аптечке: <b>{qty_str}</b>"
    extra_kb = None
    if float(updated_med["qty"]) <= 0:
        line += "\n🟠 <i>Препарат закончился!</i>"
        extra_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🛒 Добавить в покупки", callback_data=f"med:toshop:{updated_med['id']}")
        ]])
    elif float(updated_med.get("low_threshold") or 0) > 0 and float(updated_med["qty"]) <= float(updated_med["low_threshold"]):
        line += "\n🟡 <i>Осталось мало — пора докупить.</i>"
        extra_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🛒 Добавить в покупки", callback_data=f"med:toshop:{updated_med['id']}")
        ]])
    return line, extra_kb


@router.callback_query(F.data.startswith("med:crs:take:"))
async def course_manual_take_cb(cb: CallbackQuery, bot: Bot):
    cid = int(cb.data.split(":")[-1])
    course = await get_med_course_by_id(cid)
    if not course or course["status"] == "deleted":
        await cb.answer("Курс не найден.", show_alert=True)
        return

    _, updated_med = await record_manual_course_intake(cid, cb.from_user.id)
    stock_line, _ = _stock_after_intake_lines(updated_med)
    who_name = USERS.get(cb.from_user.id, "Семья")
    card_text, kb = await render_course_card(course)

    await cb.message.edit_text(
        f"✅ <b>Приём отмечен</b> ({who_name}, {datetime.now().strftime('%H:%M')}){stock_line}\n\n" + card_text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Приём записан!")

    if course["recipient_id"] == 0:
        await notify_partner(
            bot,
            cb.from_user.id,
            f"✅ <b>Приём по курсу отмечен ({who_name}):</b>\n"
            f"💊 <b>{html.escape(course['med_name'])}</b> — {html.escape(course['dose_label'])}{stock_line}",
        )


@router.callback_query(F.data.startswith("med:crs:pause:"))
async def course_pause_cb(cb: CallbackQuery):
    cid = int(cb.data.split(":")[-1])
    course = await set_med_course_status(cid, "paused")
    if not course:
        await cb.answer("Курс не найден.", show_alert=True)
        return
    text, kb = await render_course_card(course)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Курс поставлен на паузу")


@router.callback_query(F.data.startswith("med:crs:resume:"))
async def course_resume_cb(cb: CallbackQuery):
    cid = int(cb.data.split(":")[-1])
    course = await set_med_course_status(cid, "active")
    if not course:
        await cb.answer("Курс не найден.", show_alert=True)
        return
    text, kb = await render_course_card(course)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Курс возобновлён!")


@router.callback_query(F.data.startswith("med:crs:finish:"))
async def course_finish_cb(cb: CallbackQuery):
    cid = int(cb.data.split(":")[-1])
    course = await set_med_course_status(cid, "done")
    if not course:
        await cb.answer("Курс не найден.", show_alert=True)
        return
    stats = await get_med_course_stats(cid)
    text, kb = await render_courses_list()
    await cb.message.edit_text(
        f"🏁 <b>Курс завершён:</b> {html.escape(course['med_name'])}\n"
        f"<i>Отмечено приёмов: {stats['taken']} | Пропущено: {stats['skipped']}</i>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Курс завершён")


@router.callback_query(F.data.startswith("med:crs:del:"))
async def course_delete_confirm(cb: CallbackQuery):
    cid = int(cb.data.split(":")[-1])
    course = await get_med_course_by_id(cid)
    if not course:
        await cb.answer("Курс не найден.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"med:crs:delok:{cid}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:crs:view:{cid}"),
        ],
    ])
    await cb.message.edit_text(
        f"Удалить курс приёма <b>{html.escape(course['med_name'])}</b>?\n<i>Само лекарство в аптечке останется.</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:crs:delok:"))
async def course_delete_execute(cb: CallbackQuery):
    cid = int(cb.data.split(":")[-1])
    course = await set_med_course_status(cid, "deleted")
    if not course:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_courses_list()
    await cb.message.edit_text(
        f"🗑 Курс удалён: <s>{html.escape(course['med_name'])}</s>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Удалено")


# --- Кнопки из автоматического напоминания о приёме ---

@router.callback_query(F.data.startswith("med:log:take:"))
async def course_log_take_cb(cb: CallbackQuery, bot: Bot):
    log_id = int(cb.data.split(":")[-1])
    log_row, updated_med, ok = await take_course_log(log_id, cb.from_user.id)
    if not log_row:
        await cb.answer("Запись приёма не найдена.", show_alert=True)
        return
    if not ok:
        if log_row.get("taken_at"):
            who = USERS.get(log_row.get("taken_by"), "уже отмечено")
            await cb.answer(f"Этот приём уже отметили ({who})!", show_alert=True)
        else:
            await cb.answer("Этот приём уже был пропущен.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    course = await get_med_course_by_id(log_row["course_id"])
    med_name = html.escape(course["med_name"] if course else "Препарат")
    dose_lbl = html.escape(course["dose_label"] if course else "")
    who_name = USERS.get(cb.from_user.id, "Семья")
    taken_time = datetime.now().strftime("%H:%M")

    stock_line, extra_kb = _stock_after_intake_lines(updated_med)
    deduct_note = f" (списано {dose_lbl})" if log_row.get("deducted_qty", 0) > 0 else ""

    await cb.message.edit_text(
        f"✅ <b>Принято в {taken_time}</b> ({who_name})\n\n"
        f"💊 <b>{med_name}</b> — {dose_lbl}{deduct_note}{stock_line}",
        reply_markup=extra_kb,
        parse_mode="HTML",
    )
    await cb.answer("Приём отмечен!")

    if course and course["recipient_id"] == 0:
        await notify_partner(
            bot,
            cb.from_user.id,
            f"✅ <b>Приём по общему курсу ({who_name}):</b>\n"
            f"💊 <b>{med_name}</b> — {dose_lbl}{stock_line}",
        )


@router.callback_query(F.data.startswith("med:log:skip:"))
async def course_log_skip_cb(cb: CallbackQuery, bot: Bot):
    log_id = int(cb.data.split(":")[-1])
    log_row, ok = await skip_course_log(log_id)
    if not log_row:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    if not ok:
        await cb.answer("Этот приём уже обработан.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    course = await get_med_course_by_id(log_row["course_id"])
    med_name = html.escape(course["med_name"] if course else "Препарат")
    who_name = USERS.get(cb.from_user.id, "Семья")

    await cb.message.edit_text(
        f"⏭ <b>Приём пропущен</b> ({who_name})\n💊 <b>{med_name}</b> ({log_row['scheduled_time']})\n<i>Остаток в аптечке не изменён.</i>",
        parse_mode="HTML",
    )
    await cb.answer("Пропущено")

    if course and course["recipient_id"] == 0:
        await notify_partner(
            bot,
            cb.from_user.id,
            f"⏭ <b>Приём пропущен ({who_name}):</b> {med_name} ({log_row['scheduled_time']})",
        )


# ================= ПРОСМОТР АПТЕЧКИ, ФИЛЬТРЫ ПРОФИЛЕЙ И ПРЕДУПРЕЖДЕНИЯ =================

def _profile_filter_rows(prof_key: str) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton(
                text=f"{'• ' if prof_key == 'all' else ''}Все",
                callback_data="med:inv:all:0",
            ),
            InlineKeyboardButton(
                text=f"{'• ' if prof_key == 'p0' else ''}👨‍👩‍👧 Общее",
                callback_data="med:inv:p0:0",
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"{'• ' if prof_key == 'p1' else ''}👨 Участник 1",
                callback_data="med:inv:p1:0",
            ),
            InlineKeyboardButton(
                text=f"{'• ' if prof_key == 'p2' else ''}👩 Участник 2",
                callback_data="med:inv:p2:0",
            ),
            InlineKeyboardButton(
                text=f"{'• ' if prof_key == 'p3' else ''}👧 Ребёнок",
                callback_data="med:inv:p3:0",
            ),
        ],
    ]


def build_inventory_view(
    meds: list[dict],
    page: int,
    title: str,
    is_warn: bool = False,
    prof_key: str = "all",
) -> tuple[str, InlineKeyboardMarkup]:
    today = date.today()
    meds_sorted = sorted(
        meds,
        key=lambda m: (
            get_med_status(m, today)[3],
            get_effective_expiry_info(m, today)["date"].isoformat()
            if get_effective_expiry_info(m, today)["date"]
            else "9999-99-99",
            m["name"].lower(),
        ),
    )
    buttons: list[list[InlineKeyboardButton]] = []
    if not is_warn:
        buttons.extend(_profile_filter_rows(prof_key))

    if not meds_sorted:
        if is_warn:
            empty_text = "🎉 <b>Всё в порядке!</b>\nПросроченных лекарств, истекающих сроков и заканчивающихся позиций нет."
        elif prof_key != "all":
            p_name = PROFILE_BY_KEY.get(prof_key, "")
            empty_text = f"📦 В профиле «<b>{html.escape(fmt_profile(p_name))}</b>» пока нет лекарств."
        else:
            empty_text = "📦 Аптечка пока пуста. Нажмите <b>➕ Добавить лекарство</b>, чтобы внести первую позицию."
        buttons.append([
            InlineKeyboardButton(text="➕ Добавить лекарство", callback_data="med:add"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="med:menu"),
        ])
        return empty_text, InlineKeyboardMarkup(inline_keyboard=buttons)

    total_pages = max(1, (len(meds_sorted) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = meds_sorted[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    lines = [f"<b>{title}</b> ({len(meds_sorted)} шт.)", ""]
    show_prof_tag = (prof_key == "all") or is_warn
    for m in chunk:
        icon, status_text, _, _ = get_med_status(m, today)
        eff = get_effective_expiry_info(m, today)
        if eff["source"] == "open" and eff["date"]:
            exp_str = f"{eff['date'].strftime('%d.%m.%Y')} 🧴"
        else:
            exp_str = html.escape(m["expiry_label"] or "—")
        qty_str = html.escape(fmt_qty(m["qty"], m["unit"]))
        p_tag = f" <i>({html.escape(fmt_profile(m.get('for_whom')))})</i>" if show_prof_tag else ""
        lines.append(
            f"{icon} <b>{html.escape(m['name'])}</b>{p_tag} — {qty_str} | до <b>{exp_str}</b>"
            + (f" <i>({status_text})</i>" if icon != "🟢" else "")
        )
        short = m["name"][:24] + ("…" if len(m["name"]) > 24 else "")
        p_icon = PROFILE_ICON_MAP.get(m.get("for_whom") or "Общее", "👤") if show_prof_tag else ""
        btn_label = f"{icon} {p_icon} {short}".replace("  ", " ")
        buttons.append([InlineKeyboardButton(text=btn_label, callback_data=f"med:view:{m['id']}")])

    if not is_warn and total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"med:inv:{prof_key}:{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="med:noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton(text="➡️", callback_data=f"med:inv:{prof_key}:{page + 1}"))
        buttons.append(nav)

    buttons.append([
        InlineKeyboardButton(text="➕ Добавить", callback_data="med:add"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="med:menu"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data == "med:noop")
async def noop_cb(cb: CallbackQuery):
    await cb.answer()


@router.callback_query(F.data.startswith("med:inv:"))
async def show_inventory(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = cb.data.split(":")
    if len(parts) == 3:
        prof_key = "all"
        page = int(parts[2])
    else:
        prof_key = parts[2]
        page = int(parts[3])

    if prof_key in PROFILE_BY_KEY:
        prof_name = PROFILE_BY_KEY[prof_key]
        meds = await get_medicines(for_whom=prof_name)
        title = f"📦 Аптечка: {html.escape(fmt_profile(prof_name))}"
    else:
        prof_key = "all"
        meds = await get_medicines()
        title = "📦 Домашняя аптечка (все)"

    text, kb = build_inventory_view(meds, page, title, is_warn=False, prof_key=prof_key)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "med:warn")
async def show_warnings(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    today = date.today()
    meds = [m for m in await get_medicines() if get_med_status(m, today)[2]]
    text, kb = build_inventory_view(meds, 0, "⚠️ Просрочка, истекающие и заканчивающиеся", is_warn=True)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("med:view:"))
async def view_single_med(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    text, kb = await render_med_card(med)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= СМЕНА ПРОФИЛЯ В КАРТОЧКЕ =================

@router.callback_query(F.data.startswith("med:who:"))
async def edit_med_profile_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    current = med.get("for_whom") or "Общее"
    rows = []
    for i in range(0, len(MED_PROFILES), 2):
        row = []
        for j, (name, icon) in enumerate(MED_PROFILES[i:i + 2]):
            mark = "• " if name == current else ""
            row.append(InlineKeyboardButton(
                text=f"{mark}{icon} {name}",
                callback_data=f"med:whoset:{med_id}:{i + j}",
            ))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="◀️ Назад к карточке", callback_data=f"med:view:{med_id}")])
    await cb.message.edit_text(
        f"👤 <b>Для кого это лекарство?</b>\n💊 {html.escape(med['name'])}\nСейчас: <b>{html.escape(fmt_profile(current))}</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:whoset:"))
async def edit_med_profile_save(cb: CallbackQuery):
    _, _, med_id_s, idx_s = cb.data.split(":")
    med_id = int(med_id_s)
    profile_name, _ = MED_PROFILES[int(idx_s)]
    updated = await update_medicine_fields(med_id, for_whom=profile_name)
    if not updated:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    text, kb = await render_med_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Профиль: {profile_name}")


# ================= СРОК ГОДНОСТИ ПОСЛЕ ВСКРЫТИЯ =================

@router.callback_query(F.data.startswith("med:open:"))
async def open_shelf_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return

    rows = [
        [
            InlineKeyboardButton(text="7 дн.", callback_data=f"med:oset:{med_id}:7"),
            InlineKeyboardButton(text="14 дн.", callback_data=f"med:oset:{med_id}:14"),
            InlineKeyboardButton(text="30 дн.", callback_data=f"med:oset:{med_id}:30"),
        ],
        [
            InlineKeyboardButton(text="2 мес.", callback_data=f"med:oset:{med_id}:60"),
            InlineKeyboardButton(text="3 мес.", callback_data=f"med:oset:{med_id}:90"),
            InlineKeyboardButton(text="6 мес.", callback_data=f"med:oset:{med_id}:180"),
        ],
        [
            InlineKeyboardButton(text="1 год", callback_data=f"med:oset:{med_id}:365"),
            InlineKeyboardButton(text="✏️ Другой срок", callback_data=f"med:ocust:{med_id}"),
        ],
    ]
    info_line = "Выберите, сколько препарат годен после вскрытия (датой вскрытия станет <b>сегодня</b>):"
    if med.get("open_expiry_date"):
        opened_dt = date.fromisoformat(med["opened_at"]).strftime("%d.%m.%Y")
        open_exp_dt = date.fromisoformat(med["open_expiry_date"]).strftime("%d.%m.%Y")
        info_line = (
            f"Сейчас: вскрыто <b>{opened_dt}</b>, годно до <b>{open_exp_dt}</b>.\n"
            "Можно выбрать новый срок с сегодняшнего дня, поменять дату вскрытия или сбросить отметку:"
        )
        rows.append([
            InlineKeyboardButton(text="📅 Другая дата вскрытия", callback_data=f"med:odate:{med_id}"),
            InlineKeyboardButton(text="🔒 Сбросить", callback_data=f"med:oclr:{med_id}"),
        ])
    rows.append([InlineKeyboardButton(text="◀️ Назад к карточке", callback_data=f"med:view:{med_id}")])

    await cb.message.edit_text(
        f"🧴 <b>Срок после вскрытия: {html.escape(med['name'])}</b>\n\n{info_line}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


async def apply_opened_and_reply(target: Message | CallbackQuery, bot: Bot, med_id: int, shelf_days: int, opened_iso: str | None = None):
    if opened_iso is None:
        opened_iso = date.today().isoformat()
    updated = await set_medicine_opened(med_id, opened_iso, shelf_days)
    if not updated:
        msg = "Лекарство не найдено."
        if isinstance(target, CallbackQuery):
            await target.answer(msg, show_alert=True)
        else:
            await target.answer(msg)
        return

    open_exp_dt = date.fromisoformat(updated["open_expiry_date"])
    open_exp_disp = open_exp_dt.strftime("%d.%m.%Y")
    warn_box = ""
    if updated.get("expiry_date"):
        try:
            box_dt = date.fromisoformat(updated["expiry_date"])
            if box_dt < open_exp_dt:
                warn_box = f"\n<i>⚠️ Срок на упаковке ({updated['expiry_label']}) заканчивается раньше — ориентируемся на него.</i>"
        except ValueError:
            pass

    card_text, kb = await render_med_card(updated)
    header = f"🧴 <b>Отмечено как вскрытое</b> (годно до {open_exp_disp}){warn_box}\n\n"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(header + card_text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(header + card_text, reply_markup=kb, parse_mode="HTML")

    await notify_partner(
        bot,
        target.from_user.id,
        f"🧴 <b>Вскрыто лекарство:</b> {html.escape(updated['name'])}\n"
        f"• Срок после вскрытия: {fmt_shelf_days(shelf_days)} (до <b>{open_exp_disp}</b>)",
    )


@router.callback_query(F.data.startswith("med:oset:"))
async def open_shelf_preset(cb: CallbackQuery, bot: Bot):
    _, _, med_id_s, days_s = cb.data.split(":")
    await apply_opened_and_reply(cb, bot, int(med_id_s), int(days_s))
    await cb.answer("Таймер вскрытия запущен!")


@router.callback_query(F.data.startswith("med:ocust:"))
async def open_shelf_custom_prompt(cb: CallbackQuery, state: FSMContext):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Не найдено.", show_alert=True)
        return
    await state.update_data(open_med_id=med_id)
    await state.set_state(MedFSM.open_custom_days)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:open:{med_id}")],
    ])
    await cb.message.edit_text(
        f"🧴 <b>{html.escape(med['name'])}</b>\n\n"
        "Введите срок годности после вскрытия (например: <code>45 дн</code>, <code>2 нед</code>, <code>4 мес</code>, <code>1 год</code> или просто число дней):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.open_custom_days)
async def open_shelf_custom_save(message: Message, state: FSMContext, bot: Bot):
    days = parse_shelf_period(message.text or "")
    if not days:
        await message.answer("Не понял срок. Напишите, например: <code>45 дн</code>, <code>3 мес</code> или <code>20</code>:", parse_mode="HTML")
        return
    data = await state.get_data()
    med_id = data["open_med_id"]
    await state.clear()
    await apply_opened_and_reply(message, bot, med_id, days)


@router.callback_query(F.data.startswith("med:odate:"))
async def open_date_custom_prompt(cb: CallbackQuery, state: FSMContext):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med or not med.get("open_shelf_days"):
        await cb.answer("Сначала задайте срок после вскрытия.", show_alert=True)
        return
    await state.update_data(open_med_id=med_id)
    await state.set_state(MedFSM.open_custom_date)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:open:{med_id}")],
    ])
    await cb.message.edit_text(
        f"📅 <b>{html.escape(med['name'])}</b>\n"
        "Введите фактическую дату вскрытия (например: <code>15.12.2026</code>, <code>15.12</code> или <code>вчера</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.open_custom_date)
async def open_date_custom_save(message: Message, state: FSMContext):
    parsed = parse_open_date(message.text or "")
    if not parsed:
        await message.answer("Введите дату в формате <code>ДД.ММ.ГГГГ</code>, <code>ДД.ММ</code> или <code>вчера</code>:", parse_mode="HTML")
        return
    data = await state.get_data()
    med_id = data["open_med_id"]
    await state.clear()
    updated = await update_medicine_opened_date(med_id, parsed.isoformat())
    if not updated:
        await message.answer("Не удалось обновить дату вскрытия.")
        return
    text, kb = await render_med_card(updated)
    await message.answer("✅ Дата вскрытия обновлена:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:oclr:"))
async def open_shelf_clear_cb(cb: CallbackQuery):
    med_id = int(cb.data.split(":")[-1])
    updated = await clear_medicine_opened(med_id)
    if not updated:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    text, kb = await render_med_card(updated)
    await cb.message.edit_text("🔒 Отметка о вскрытии сброшена:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Сброшено")


# ================= ДОБАВЛЕНИЕ ЛЕКАРСТВА =================

@router.callback_query(F.data == "med:add")
async def start_add_med(cb: CallbackQuery, state: FSMContext):
    await state.set_state(MedFSM.add_name)
    await cb.message.edit_text(
        "➕ <b>Новое лекарство в аптечку</b>\n\n"
        "Введите название и дозировку (например: <i>«Ибупрофен 400 мг»</i> или <i>«Нурофен сироп»</i>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


async def ask_med_category(target: Message | CallbackQuery, state: FSMContext, name: str, substance: str = ""):
    await state.set_state(MedFSM.add_cat)
    rows = []
    for i in range(0, len(MED_CATEGORIES), 2):
        rows.append([
            InlineKeyboardButton(text=c, callback_data=f"med:cat:{i + j}")
            for j, c in enumerate(MED_CATEGORIES[i:i + 2])
        ])
    rows.append(cancel_row())
    sub_hint = f"\n• Вещество: <b>{html.escape(substance)}</b>" if substance else ""
    text = f"💊 <b>{html.escape(name)}</b>{sub_hint}\n\nВыберите категорию:"
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(MedFSM.add_name)
async def med_input_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Введите название лекарства:")
        return
    suggested = suggest_substance(name)
    await state.update_data(med_name=name, med_sub_suggest=suggested or "", med_substance="")
    await state.set_state(MedFSM.add_substance)

    if suggested:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"✅ {suggested}", callback_data="med:addsub:use")],
            [
                InlineKeyboardButton(text="✏️ Ввести своё", callback_data="med:addsub:edit"),
                InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:addsub:skip"),
            ],
            cancel_row(),
        ])
        await message.answer(
            f"💊 <b>{html.escape(name)}</b>\n\n"
            f"🧪 Похоже, действующее вещество: <b>{html.escape(suggested)}</b>\n"
            "Сохранить его (поможет искать аналоги дома)?",
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:addsub:skip")],
            cancel_row(),
        ])
        await message.answer(
            f"💊 <b>{html.escape(name)}</b>\n\n"
            "🧪 Введите действующее вещество (например: <code>ибупрофен</code>) или нажмите «Пропустить»:",
            reply_markup=kb,
            parse_mode="HTML",
        )


@router.callback_query(MedFSM.add_substance, F.data == "med:addsub:use")
async def med_add_sub_use(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    subst = data.get("med_sub_suggest", "")
    await state.update_data(med_substance=subst)
    await ask_med_category(cb, state, data["med_name"], subst)
    await cb.answer()


@router.callback_query(MedFSM.add_substance, F.data == "med:addsub:skip")
async def med_add_sub_skip(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.update_data(med_substance="")
    await ask_med_category(cb, state, data["med_name"], "")
    await cb.answer()


@router.callback_query(MedFSM.add_substance, F.data == "med:addsub:edit")
async def med_add_sub_edit_prompt(cb: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:addsub:skip")],
        cancel_row(),
    ])
    await cb.message.edit_text(
        "🧪 Введите действующее вещество вручную (например: <code>Ибупрофен</code> или <code>Ибупрофен + Парацетамол</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.add_substance)
async def med_add_sub_text(message: Message, state: FSMContext):
    subst = (message.text or "").strip()
    data = await state.get_data()
    await state.update_data(med_substance=subst)
    await ask_med_category(message, state, data["med_name"], subst)


@router.callback_query(MedFSM.add_cat, F.data.startswith("med:cat:"))
async def med_pick_cat(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    cat = MED_CATEGORIES[idx]
    await state.update_data(med_cat=cat)
    await state.set_state(MedFSM.add_profile)

    rows = []
    for i in range(0, len(MED_PROFILES), 2):
        rows.append([
            InlineKeyboardButton(text=f"{icon} {name}", callback_data=f"med:addp:{i + j}")
            for j, (name, icon) in enumerate(MED_PROFILES[i:i + 2])
        ])
    rows.append(cancel_row())
    await cb.message.edit_text(
        f"Категория: <b>{html.escape(cat)}</b>\n\n👤 Для кого это лекарство?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(MedFSM.add_profile, F.data.startswith("med:addp:"))
async def med_pick_profile(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    profile_name, icon = MED_PROFILES[idx]
    await state.update_data(med_for_whom=profile_name)
    await state.set_state(MedFSM.add_qty)
    await cb.message.edit_text(
        f"Кому: <b>{icon} {html.escape(profile_name)}</b>\n\n"
        "🔢 Сколько осталось? Напишите число и единицу (например: <code>12 таб</code>, <code>1 флакон</code>, <code>50 мл</code>, <code>2 уп</code>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.add_qty)
async def med_input_qty(message: Message, state: FSMContext):
    parsed = parse_quantity(message.text or "")
    if not parsed:
        await message.answer("Не понял количество. Введите число (например: <code>10 таб</code> или <code>2</code>):", parse_mode="HTML")
        return
    qty, unit = parsed
    await state.update_data(med_qty=qty, med_unit=unit)
    await state.set_state(MedFSM.add_exp)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Без срока годности", callback_data="med:expskip")],
        cancel_row(),
    ])
    await message.answer(
        "📅 Введите срок годности на упаковке:\n• <code>ММ.ГГГГ</code> (например <code>08.2027</code>)\n• или <code>ДД.ММ.ГГГГ</code> (например <code>15.08.2027</code>)",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(MedFSM.add_exp, F.data == "med:expskip")
async def med_skip_exp(cb: CallbackQuery, state: FSMContext):
    await state.update_data(med_exp_date=None, med_exp_label=None)
    await state.set_state(MedFSM.add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:noteskip")],
        cancel_row(),
    ])
    await cb.message.edit_text(
        "💬 Добавьте примечание (например: <i>«хранить в холодильнике»</i>, <i>«после еды»</i>) или нажмите «Пропустить»:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.add_exp)
async def med_input_exp(message: Message, state: FSMContext):
    parsed = parse_expiry(message.text or "")
    if not parsed:
        await message.answer("Неверный формат даты. Введите как <code>08.2027</code> или <code>15.08.2027</code>:", parse_mode="HTML")
        return
    exp_date, exp_label = parsed
    await state.update_data(med_exp_date=exp_date, med_exp_label=exp_label)
    await state.set_state(MedFSM.add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:noteskip")],
        cancel_row(),
    ])
    await message.answer(
        f"Срок годности: <b>{exp_label}</b>\n\n"
        "💬 Добавьте примечание (например: <i>«хранить в холодильнике»</i>, <i>«в дверце шкафа»</i>) или нажмите «Пропустить»:",
        reply_markup=kb,
        parse_mode="HTML",
    )


async def finish_add_med(target: Message | CallbackQuery, state: FSMContext, bot: Bot, note: str):
    data = await state.get_data()
    await state.clear()
    med_id = await add_medicine(
        name=data["med_name"],
        category=data["med_cat"],
        qty=data["med_qty"],
        unit=data["med_unit"],
        expiry_date=data.get("med_exp_date"),
        expiry_label=data.get("med_exp_label"),
        note=note,
        created_by=target.from_user.id,
        for_whom=data.get("med_for_whom", "Общее"),
        active_substance=data.get("med_substance", ""),
    )
    med = await get_medicine_by_id(med_id)
    text, kb = await render_med_card(med)
    header = "✅ <b>Лекарство добавлено в аптечку!</b>\n\n"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(header + text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(header + text, reply_markup=kb, parse_mode="HTML")

    exp_disp = med["expiry_label"] or "не указан"
    await notify_partner(
        bot,
        target.from_user.id,
        f"💊 <b>Добавлено в аптечку:</b> {html.escape(med['name'])}\n"
        f"• Кому: <b>{html.escape(fmt_profile(med.get('for_whom')))}</b>\n"
        f"• Остаток: <b>{html.escape(fmt_qty(med['qty'], med['unit']))}</b>\n"
        f"• Срок годности: <b>{html.escape(exp_disp)}</b>",
    )


@router.callback_query(MedFSM.add_note, F.data == "med:noteskip")
async def med_skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await finish_add_med(cb, state, bot, "")
    await cb.answer("Сохранено!")


@router.message(MedFSM.add_note)
async def med_input_note(message: Message, state: FSMContext, bot: Bot):
    await finish_add_med(message, state, bot, (message.text or "").strip())


# ================= РЕДАКТИРОВАНИЕ КАРТОЧКИ ЛЕКАРСТВА =================

@router.callback_query(F.data.startswith("med:adj:"))
async def adjust_med_qty_cb(cb: CallbackQuery):
    _, _, med_id_s, delta_s = cb.data.split(":")
    med_id = int(med_id_s)
    delta = float(delta_s)
    before = await get_medicine_by_id(med_id)
    if not before:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return

    updated = await adjust_medicine_qty(med_id, delta)
    text, kb = await render_med_card(updated)
    extra = ""
    if updated["qty"] <= 0:
        extra = "\n\n🟠 <i>Закончилось — нажмите «🛒 В покупки», чтобы не забыть докупить.</i>"
    elif updated["low_threshold"] > 0 and updated["qty"] <= updated["low_threshold"] and delta < 0:
        extra = "\n\n🟡 <i>Осталось мало — можно сразу добавить в список покупок.</i>"

    await cb.message.edit_text(text + extra, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Остаток: {fmt_qty(updated['qty'], updated['unit'])}")


@router.callback_query(F.data.startswith("med:qty:"))
async def edit_med_qty_prompt(cb: CallbackQuery, state: FSMContext):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Не найдено.", show_alert=True)
        return
    await state.update_data(edit_med_id=med_id)
    await state.set_state(MedFSM.edit_qty)
    await cb.message.edit_text(
        f"✏️ <b>{html.escape(med['name'])}</b>\nСейчас: <b>{html.escape(fmt_qty(med['qty'], med['unit']))}</b>\n\n"
        "Введите новый остаток (например: <code>8 таб</code> или <code>0</code>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.edit_qty)
async def edit_med_qty_save(message: Message, state: FSMContext):
    parsed = parse_quantity(message.text or "")
    if not parsed:
        await message.answer("Введите корректное число (например: <code>15 таб</code> или <code>0</code>):", parse_mode="HTML")
        return
    qty, unit = parsed
    data = await state.get_data()
    med_id = data["edit_med_id"]
    await state.clear()
    updated = await update_medicine_fields(med_id, qty=qty, unit=unit)
    if not updated:
        await message.answer("Лекарство не найдено.")
        return
    text, kb = await render_med_card(updated)
    await message.answer("✅ Остаток обновлён:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:exp:"))
async def edit_med_exp_prompt(cb: CallbackQuery, state: FSMContext):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Не найдено.", show_alert=True)
        return
    await state.update_data(edit_med_id=med_id)
    await state.set_state(MedFSM.edit_exp)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧹 Убрать срок годности", callback_data="med:expclr")],
        cancel_row(),
    ])
    await cb.message.edit_text(
        f"📅 <b>{html.escape(med['name'])}</b>\n\n"
        "Введите новый срок годности на упаковке (<code>ММ.ГГГГ</code> или <code>ДД.ММ.ГГГГ</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(MedFSM.edit_exp, F.data == "med:expclr")
async def edit_med_exp_clear(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    med_id = data["edit_med_id"]
    await state.clear()
    updated = await update_medicine_fields(med_id, expiry_date=None, expiry_label=None, update_expiry=True)
    text, kb = await render_med_card(updated)
    await cb.message.edit_text("✅ Срок годности убран:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.message(MedFSM.edit_exp)
async def edit_med_exp_save(message: Message, state: FSMContext):
    parsed = parse_expiry(message.text or "")
    if not parsed:
        await message.answer("Введите дату в формате <code>08.2027</code> или <code>15.08.2027</code>:", parse_mode="HTML")
        return
    exp_date, exp_label = parsed
    data = await state.get_data()
    med_id = data["edit_med_id"]
    await state.clear()
    updated = await update_medicine_fields(med_id, expiry_date=exp_date, expiry_label=exp_label, update_expiry=True)
    text, kb = await render_med_card(updated)
    await message.answer("✅ Срок годности обновлён:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:note:"))
async def edit_med_note_prompt(cb: CallbackQuery, state: FSMContext):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Не найдено.", show_alert=True)
        return
    await state.update_data(edit_med_id=med_id)
    await state.set_state(MedFSM.edit_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧹 Очистить примечание", callback_data="med:noteclr")],
        cancel_row(),
    ])
    await cb.message.edit_text(
        f"💬 <b>{html.escape(med['name'])}</b>\nВведите новое примечание:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(MedFSM.edit_note, F.data == "med:noteclr")
async def edit_med_note_clear(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    med_id = data["edit_med_id"]
    await state.clear()
    updated = await update_medicine_fields(med_id, note="")
    text, kb = await render_med_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Примечание очищено")


@router.message(MedFSM.edit_note)
async def edit_med_note_save(message: Message, state: FSMContext):
    data = await state.get_data()
    med_id = data["edit_med_id"]
    await state.clear()
    updated = await update_medicine_fields(med_id, note=(message.text or "").strip())
    text, kb = await render_med_card(updated)
    await message.answer("✅ Примечание сохранено:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:del:"))
async def delete_med_confirm(cb: CallbackQuery):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"med:delok:{med_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:view:{med_id}"),
        ],
    ])
    await cb.message.edit_text(
        f"Удалить <b>{html.escape(med['name'])}</b> из домашней аптечки?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:delok:"))
async def delete_med_execute(cb: CallbackQuery, bot: Bot):
    med_id = int(cb.data.split(":")[-1])
    await unlink_courses_for_medicine(med_id)
    await delete_medicine_photos(med_id)
    deleted = await delete_medicine(med_id)
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_med_menu()
    await cb.message.edit_text(
        f"🗑 Удалено из аптечки: <s>{html.escape(deleted['name'])}</s>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Удалено")
    await notify_partner(bot, cb.from_user.id, f"🗑 <b>Удалено из аптечки:</b> {html.escape(deleted['name'])}")


# ================= ПОИСК ПО АПТЕЧКЕ =================

@router.callback_query(F.data == "med:find")
async def start_med_search(cb: CallbackQuery, state: FSMContext):
    await state.set_state(MedFSM.search)
    await cb.message.edit_text(
        "🔎 Введите название, вещество, назначение или имя (например: <code>ибупрофен</code>, <code>нурофен</code>, <code>аста</code>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.search)
async def handle_med_search_fsm(message: Message, state: FSMContext):
    query = (message.text or "").strip()
    if len(query) < 2:
        await message.answer("Введите хотя бы 2 символа:")
        return
    await state.clear()
    meds = await get_medicines(search=query)
    if not meds:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🛒 Добавить в список покупок", callback_data="med:sadd")],
            [InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu")],
        ])
        await message.answer(
            f"🔎 По запросу «<b>{html.escape(query)}</b>» в аптечке ничего не найдено.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return
    text, kb = build_inventory_view(meds, 0, f"🔎 Поиск: «{html.escape(query)}»", is_warn=True)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(аптечка|лекарство|лекарства)\s+(.+)$"))
async def quick_med_search_cmd(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^(аптечка|лекарство|лекарства)\s+(.+)$", message.text.strip())
    if not m:
        return
    query = m.group(2).strip()
    meds = await get_medicines(search=query)
    if not meds:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🛒 Добавить в покупки", callback_data="med:sadd")],
            [InlineKeyboardButton(text="🏠 Меню аптечки", callback_data="med:menu")],
        ])
        await message.answer(
            f"🔎 По запросу «<b>{html.escape(query)}</b>» в аптечке ничего не найдено.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return
    text, kb = build_inventory_view(meds, 0, f"🔎 Поиск: «{html.escape(query)}»", is_warn=True)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


# ================= СПИСОК ПОКУПОК ЛЕКАРСТВ =================

async def render_shopping_list() -> tuple[str, InlineKeyboardMarkup]:
    items = await get_active_med_shopping()
    if not items:
        text = "🛒 <b>Список покупок лекарств пуст!</b>\nВсё нужное уже дома."
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить к покупке", callback_data="med:sadd")],
            [InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu")],
        ])
        return text, kb

    lines = [f"🛒 <b>Что нужно купить из лекарств</b> ({len(items)} шт.):", ""]
    buttons = []
    for idx, it in enumerate(items, start=1):
        extra = f" — <i>{html.escape(it['qty_note'])}</i>" if it.get("qty_note") else ""
        note_s = f"\n   <i>{html.escape(it['note'])}</i>" if it.get("note") else ""
        lines.append(f"{idx}. <b>{html.escape(it['name'])}</b>{extra}{note_s}")
        short = it["name"][:22] + ("…" if len(it["name"]) > 22 else "")
        buttons.append([
            InlineKeyboardButton(text=f"✅ {idx}. {short}", callback_data=f"med:sask:{it['id']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"med:sdel:{it['id']}"),
        ])

    buttons.append([
        InlineKeyboardButton(text="➕ Добавить ещё", callback_data="med:sadd"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="med:menu"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data == "med:shop")
async def show_med_shopping(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_shopping_list()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("med:toshop:"))
async def copy_med_to_shopping(cb: CallbackQuery, bot: Bot):
    med_id = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(med_id)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    _, created = await add_med_shopping_item(
        name=med["name"],
        added_by=cb.from_user.id,
        qty_note="",
        note="Пополнение аптечки",
        medicine_id=med["id"],
    )
    if not created:
        await cb.answer("Эта позиция уже есть в списке покупок!", show_alert=True)
        return

    await cb.answer("Добавлено в список покупок!")
    await notify_partner(
        bot,
        cb.from_user.id,
        f"🛒 <b>Нужно купить лекарство:</b> {html.escape(med['name'])}",
    )


@router.callback_query(F.data == "med:sadd")
async def shop_add_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(MedFSM.shop_add_name)
    await cb.message.edit_text(
        "🛒 <b>Добавить в список покупок лекарств</b>\n\n"
        "Введите название (например: <i>«Пластырь бактерицидный»</i> или <i>«Нурофен сироп»</i>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.shop_add_name)
async def shop_add_name_step(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Введите название лекарства:")
        return
    await state.update_data(shop_name=name)
    await state.set_state(MedFSM.shop_add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:snoteskip")],
        cancel_row(),
    ])
    await message.answer(
        f"🛒 <b>{html.escape(name)}</b>\n\n"
        "Укажите количество / дозировку / примечание (например: <i>«2 уп., 400 мг»</i>) или нажмите «Пропустить»:",
        reply_markup=kb,
        parse_mode="HTML",
    )


async def finish_shop_add(target: Message | CallbackQuery, state: FSMContext, bot: Bot, qty_note: str):
    data = await state.get_data()
    name = data["shop_name"]
    await state.clear()

    _, created = await add_med_shopping_item(name=name, added_by=target.from_user.id, qty_note=qty_note)
    analog_hint = ""
    if created:
        all_meds = await get_medicines()
        found_ana = find_analogs_for_query(name, all_meds)
        usable = [m for m in (found_ana["exact"] + found_ana["partial"]) if is_usable_stock(m)]
        if usable:
            sample = ", ".join(
                f"<b>{html.escape(m['name'])}</b> ({html.escape(fmt_qty(m['qty'], m['unit']))})"
                for m in usable[:3]
            )
            analog_hint = f"💡 <i>Дома уже есть возможный аналог:</i> {sample}\n\n"
    text, kb = await render_shopping_list()
    prefix = (
        f"✅ Добавлено к покупке: <b>{html.escape(name)}</b>\n\n{analog_hint}"
        if created
        else f"ℹ️ <b>{html.escape(name)}</b> уже есть в списке покупок.\n\n"
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(prefix + text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(prefix + text, reply_markup=kb, parse_mode="HTML")

    if created:
        extra = f" ({html.escape(qty_note)})" if qty_note else ""
        await notify_partner(bot, target.from_user.id, f"🛒 <b>Нужно купить лекарство:</b> {html.escape(name)}{extra}")


@router.callback_query(MedFSM.shop_add_note, F.data == "med:snoteskip")
async def shop_add_skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await finish_shop_add(cb, state, bot, "")
    await cb.answer()


@router.message(MedFSM.shop_add_note)
async def shop_add_with_note(message: Message, state: FSMContext, bot: Bot):
    await finish_shop_add(message, state, bot, (message.text or "").strip())


@router.callback_query(F.data.startswith("med:sdel:"))
async def shop_delete_item(cb: CallbackQuery, bot: Bot):
    sid = int(cb.data.split(":")[-1])
    deleted = await set_med_shopping_status(sid, "deleted")
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_shopping_list()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Убрано из списка")
    await notify_partner(bot, cb.from_user.id, f"🗑 <b>Убрано из покупок лекарств:</b> {html.escape(deleted['name'])}")


# ================= ОТМЕТКА «КУПЛЕНО» + ОБНОВЛЕНИЕ АПТЕЧКИ + «ТРАТЫ» =================

@router.callback_query(F.data.startswith("med:sask:"))
async def shop_mark_bought_options(cb: CallbackQuery):
    sid = int(cb.data.split(":")[-1])
    item = await get_med_shopping_by_id(sid)
    if not item or item["status"] != "active":
        await cb.answer("Позиция уже обработана.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Внести / обновить в аптечке", callback_data=f"med:sbuy:upd:{sid}")],
        [InlineKeyboardButton(text="✅ Просто вычеркнуть из списка", callback_data=f"med:sbuy:raw:{sid}")],
        [InlineKeyboardButton(text="◀️ Назад к списку", callback_data="med:shop")],
    ])
    await cb.message.edit_text(
        f"✅ Куплено: <b>{html.escape(item['name'])}</b>\n\nОбновить остаток и срок годности в аптечке?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:sbuy:raw:"))
async def shop_mark_bought_raw(cb: CallbackQuery, bot: Bot):
    sid = int(cb.data.split(":")[-1])
    item = await set_med_shopping_status(sid, "bought")
    if not item:
        await cb.answer("Уже обработано.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💸 Записать сумму в «Траты»", callback_data=f"med:sexp:ask:{sid}")],
        [InlineKeyboardButton(text="🛒 К списку покупок", callback_data="med:shop")],
    ])
    await cb.message.edit_text(
        f"✅ Вычеркнуто из списка покупок: <b>{html.escape(item['name'])}</b>\n\n"
        "Записать покупку в лист «Траты»?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Готово!")
    await notify_partner(bot, cb.from_user.id, f"✅ <b>Куплено лекарство:</b> {html.escape(item['name'])}")


@router.callback_query(F.data.startswith("med:sbuy:upd:"))
async def shop_buy_update_start(cb: CallbackQuery, state: FSMContext):
    sid = int(cb.data.split(":")[-1])
    item = await get_med_shopping_by_id(sid)
    if not item or item["status"] != "active":
        await cb.answer("Уже обработано.", show_alert=True)
        return

    existing_med = await get_medicine_by_id(item["medicine_id"]) if item.get("medicine_id") else None
    await state.update_data(
        buy_sid=sid,
        buy_name=item["name"],
        buy_med_id=existing_med["id"] if existing_med else None,
    )
    await state.set_state(MedFSM.buy_qty)

    hint = (
        f"\n<i>В аптечке сейчас: {html.escape(fmt_qty(existing_med['qty'], existing_med['unit']))} "
        f"(срок: {html.escape(existing_med['expiry_label'] or '—')}).</i>\n"
        if existing_med
        else ""
    )
    await cb.message.edit_text(
        f"📦 <b>{html.escape(item['name'])}</b>{hint}\n"
        "🔢 Сколько теперь в аптечке (общий новый остаток, например: <code>20 таб</code> или <code>1 флакон</code>)?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.buy_qty)
async def shop_buy_input_qty(message: Message, state: FSMContext):
    parsed = parse_quantity(message.text or "")
    if not parsed:
        await message.answer("Введите число и единицу (например: <code>20 таб</code>):", parse_mode="HTML")
        return
    qty, unit = parsed
    await state.update_data(buy_qty=qty, buy_unit=unit)
    await state.set_state(MedFSM.buy_exp)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Без срока", callback_data="med:buyexpskip")],
        cancel_row(),
    ])
    await message.answer(
        "📅 Введите срок годности новой упаковки (<code>ММ.ГГГГ</code> или <code>ДД.ММ.ГГГГ</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )


async def finish_shop_buy_update(target: Message | CallbackQuery, state: FSMContext, bot: Bot, exp_date: str | None, exp_label: str | None):
    data = await state.get_data()
    sid = data["buy_sid"]
    med_id = data.get("buy_med_id")
    await state.clear()

    await set_med_shopping_status(sid, "bought")
    reset_note = ""
    if med_id:
        old_med = await get_medicine_by_id(med_id)
        had_open = bool(old_med and old_med.get("open_expiry_date"))
        med = await update_medicine_fields(
            med_id,
            qty=data["buy_qty"],
            unit=data["buy_unit"],
            expiry_date=exp_date,
            expiry_label=exp_label,
            update_expiry=True,
            reset_opened=True,
        )
        if had_open:
            reset_note = "\n• Отметка о вскрытии сброшена (новая закрытая упаковка)."
    else:
        new_id = await add_medicine(
            name=data["buy_name"],
            category="Другое",
            qty=data["buy_qty"],
            unit=data["buy_unit"],
            expiry_date=exp_date,
            expiry_label=exp_label,
            note="",
            created_by=target.from_user.id,
        )
        med = await get_medicine_by_id(new_id)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💸 Записать сумму в «Траты»", callback_data=f"med:sexp:ask:{sid}")],
        [
            InlineKeyboardButton(text="📦 Карточка", callback_data=f"med:view:{med['id']}"),
            InlineKeyboardButton(text="🛒 Список покупок", callback_data="med:shop"),
        ],
    ])
    msg_text = (
        f"✅ <b>Куплено и обновлено в аптечке!</b>\n\n"
        f"• <b>{html.escape(med['name'])}</b>\n"
        f"• Новый остаток: <b>{html.escape(fmt_qty(med['qty'], med['unit']))}</b>\n"
        f"• Срок годности: <b>{html.escape(med['expiry_label'] or 'не указан')}</b>{reset_note}\n\n"
        "Записать покупку в лист «Траты»?"
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg_text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg_text, reply_markup=kb, parse_mode="HTML")

    await notify_partner(
        bot,
        target.from_user.id,
        f"✅ <b>Куплено лекарство (аптечка обновлена):</b>\n"
        f"• <b>{html.escape(med['name'])}</b> — {html.escape(fmt_qty(med['qty'], med['unit']))}, до {html.escape(med['expiry_label'] or '—')}",
    )


@router.callback_query(MedFSM.buy_exp, F.data == "med:buyexpskip")
async def shop_buy_skip_exp(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await finish_shop_buy_update(cb, state, bot, None, None)
    await cb.answer()


@router.message(MedFSM.buy_exp)
async def shop_buy_input_exp(message: Message, state: FSMContext, bot: Bot):
    parsed = parse_expiry(message.text or "")
    if not parsed:
        await message.answer("Введите дату как <code>08.2027</code> или <code>15.08.2027</code>:", parse_mode="HTML")
        return
    await finish_shop_buy_update(message, state, bot, parsed[0], parsed[1])


# --- Опциональная запись в лист «Траты» ---

@router.callback_query(F.data.startswith("med:sexp:ask:"))
async def med_expense_ask_amount(cb: CallbackQuery, state: FSMContext):
    sid = int(cb.data.split(":")[-1])
    item = await get_med_shopping_by_id(sid)
    if not item:
        await cb.answer("Позиция не найдена.", show_alert=True)
        return
    await state.update_data(exp_item_name=item["name"])
    await state.set_state(MedFSM.buy_exp_amount)
    await cb.message.edit_text(
        f"💸 Запись в «Траты»: <b>{html.escape(item['name'])}</b>\n\nВведите сумму покупки (число, без ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.buy_exp_amount)
async def med_expense_input_amount(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        amt = float(raw)
        if amt <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректную положительную сумму:")
        return
    amt_val = int(amt) if amt.is_integer() else round(amt, 2)
    await state.update_data(exp_amount=amt_val)
    await state.set_state(MedFSM.buy_exp_pay)

    rows = [
        [InlineKeyboardButton(text=pm, callback_data=f"med:spay:{idx}")]
        for idx, pm in enumerate(PAYMENT_METHODS)
    ]
    rows.append(cancel_row())
    await message.answer("💳 Выберите способ оплаты:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def save_med_expense_to_sheet(
    cb: CallbackQuery, state: FSMContext, bot: Bot, payment: str, cc_card: dict | None = None
):
    data = await state.get_data()
    await state.clear()

    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    cat = next(
        (c for c in cats if any(k in c.lower() for k in ("аптек", "здоров", "медиц", "лекар"))),
        cats[-1],
    )
    today_str = datetime.now().strftime("%d.%m.%Y")
    amt_val = data["exp_amount"]
    item_name = data["exp_item_name"]
    note = "Из раздела Лекарства"
    if cc_card:
        note = f"{note} [{cc_card['name']}]"

    row = await asyncio.to_thread(
        sheets_client.add_expense,
        today_str,
        cat,
        item_name,
        amt_val,
        payment,
        note,
    )

    cc_line = ""
    if cc_card:
        updated_cc = await charge_credit_card(cc_card["id"], float(amt_val), row, today_str, item_name)
        if updated_cc:
            cc_line = f"\n• Остаток по карте <b>{updated_cc['name']}</b>: <b>{fmt_rub(updated_cc['available'])} ₽</b>"

    pay_disp = f"{payment} ({cc_card['name']})" if cc_card else payment
    details = (
        f"• Дата: {today_str}\n"
        f"• Категория: {cat}\n"
        f"• Описание: {item_name}\n"
        f"• Сумма: {amt_val} ₽\n"
        f"• Оплата: {pay_disp}\n"
        f"• Примечание: {note}{cc_line}"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧾 Чек / рецепт (НДФЛ)", callback_data=f"med:tax:link:{row}:{today_str}:{amt_val}")],
        [InlineKeyboardButton(text="↩️ Отменить запись", callback_data=f"exp:undo:{row}:{today_str}:{amt_val}")],
        [InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu")],
    ])
    await cb.message.edit_text(f"✅ <b>Трата записана</b> (строка {row})\n{details}", reply_markup=kb, parse_mode="HTML")
    await notify_partner(bot, cb.from_user.id, f"💸 <b>Трата (аптека)</b>\n{details}")


@router.callback_query(MedFSM.buy_exp_pay, F.data.startswith("med:spay:"))
async def med_expense_pick_pay(cb: CallbackQuery, state: FSMContext, bot: Bot):
    idx = int(cb.data.split(":")[-1])
    payment = PAYMENT_METHODS[idx]

    if payment == "Кредитная карта":
        cards = await get_credit_cards()
        if cards:
            await state.set_state(MedFSM.buy_exp_cc)
            rows = [
                [InlineKeyboardButton(
                    text=f"💳 {c['name']} (ост. {fmt_rub(c['available'])} ₽)",
                    callback_data=f"med:scc:{c['id']}",
                )]
                for c in cards
            ]
            rows.append(cancel_row())
            await cb.message.edit_text(
                "💳 Выберите кредитную карту:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
            await cb.answer()
            return

    await save_med_expense_to_sheet(cb, state, bot, payment)
    await cb.answer("Записано в Траты!")


@router.callback_query(MedFSM.buy_exp_cc, F.data.startswith("med:scc:"))
async def med_expense_pick_cc(cb: CallbackQuery, state: FSMContext, bot: Bot):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    await save_med_expense_to_sheet(cb, state, bot, "Кредитная карта", cc_card=card)
    await cb.answer("Записано в Траты!")


# ================= ФОТО УПАКОВКИ И ИНСТРУКЦИЙ (TELEGRAM FILE_ID) =================

PHOTO_KIND_META = {
    "box": ("📦", "Упаковка"),
    "instr": ("📄", "Инструкция"),
    "other": ("🩺", "Другое / рецепт"),
}


async def render_med_photos_screen(med: dict) -> tuple[str, InlineKeyboardMarkup]:
    mid = med["id"]
    photos = await get_medicine_photos(mid)
    lines = [
        f"📷 <b>Фото и инструкции: {html.escape(med['name'])}</b>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []

    if not photos:
        lines.append("Файлов пока нет. Добавьте фото коробки, дозировки, инструкции или PDF-файл.")
    else:
        for idx, p in enumerate(photos, start=1):
            icon, kind_lbl = PHOTO_KIND_META.get(p.get("kind") or "box", ("📷", "Файл"))
            try:
                dt_disp = datetime.fromisoformat(p["created_at"]).strftime("%d.%m.%Y")
            except Exception:
                dt_disp = ""
            cap_raw = (p.get("caption") or "").strip()
            cap_short = (cap_raw[:55] + "…") if len(cap_raw) > 55 else cap_raw
            type_tag = " [PDF/файл]" if p.get("file_type") == "document" else ""
            cap_part = f" — <i>{html.escape(cap_short)}</i>" if cap_short else ""
            lines.append(f"{idx}. {icon} <b>{kind_lbl}</b>{type_tag} ({dt_disp}){cap_part}")

        rows.append([InlineKeyboardButton(
            text=f"👁 Показать все ({len(photos)})",
            callback_data=f"med:ph:showall:{mid}",
        )])

    rows.append([
        InlineKeyboardButton(text="➕ Упаковка", callback_data=f"med:ph:add:{mid}:box"),
        InlineKeyboardButton(text="➕ Инструкция", callback_data=f"med:ph:add:{mid}:instr"),
    ])
    rows.append([InlineKeyboardButton(text="➕ Другое / рецепт", callback_data=f"med:ph:add:{mid}:other")])

    for idx, p in enumerate(photos[:10], start=1):
        icon, kind_lbl = PHOTO_KIND_META.get(p.get("kind") or "box", ("📷", "Файл"))
        raw_label = (p.get("caption") or kind_lbl).strip()
        short_lbl = raw_label[:18] + ("…" if len(raw_label) > 18 else "")
        rows.append([
            InlineKeyboardButton(text=f"👁 {idx}. {icon} {short_lbl}", callback_data=f"med:ph:one:{p['id']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"med:ph:del:{p['id']}"),
        ])

    if len(photos) > 10:
        lines.append("\n<i>Кнопки показаны для первых 10 файлов; «Показать все» отправит весь список.</i>")

    rows.append([InlineKeyboardButton(text="◀️ Назад к карточке", callback_data=f"med:view:{mid}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("med:ph:list:"))
async def show_med_photos_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    mid = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(mid)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    text, kb = await render_med_photos_screen(med)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("med:ph:add:"))
async def start_med_photo_upload(cb: CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    mid = int(parts[3])
    kind = parts[4] if len(parts) > 4 else "box"
    med = await get_medicine_by_id(mid)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return

    icon, kind_lbl = PHOTO_KIND_META.get(kind, ("📷", "Фото"))
    await state.set_state(MedFSM.photo_upload)
    await state.update_data(ph_med_id=mid, ph_kind=kind, ph_added_count=0)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово / Отмена", callback_data=f"med:ph:done:{mid}")],
    ])
    await cb.message.edit_text(
        f"{icon} <b>Загрузка ({kind_lbl}): {html.escape(med['name'])}</b>\n\n"
        "Отправьте одно или несколько фото (можно с подписью) либо файл/PDF-инструкцию.\n"
        "Когда закончите, нажмите <b>✅ Готово</b>.",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


async def _save_uploaded_med_item(
    message: Message, state: FSMContext, file_id: str, file_type: str, caption: str
):
    data = await state.get_data()
    mid = data.get("ph_med_id")
    kind = data.get("ph_kind", "box")
    if not mid:
        await state.clear()
        await message.answer("Сессия загрузки устарела. Откройте карточку лекарства заново.")
        return

    await add_medicine_photo(
        medicine_id=mid,
        file_id=file_id,
        file_type=file_type,
        kind=kind,
        caption=caption,
        added_by=message.from_user.id,
    )
    new_cnt = int(data.get("ph_added_count", 0)) + 1
    await state.update_data(ph_added_count=new_cnt)

    icon, kind_lbl = PHOTO_KIND_META.get(kind, ("📷", "Файл"))
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово", callback_data=f"med:ph:done:{mid}")],
    ])
    await message.answer(
        f"{icon} Сохранено ({kind_lbl}) — добавлено в этой загрузке: <b>{new_cnt} шт.</b>\n"
        "Можете отправить ещё фото/файл или нажать <b>✅ Готово</b>.",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(MedFSM.photo_upload, F.photo)
async def receive_med_photo(message: Message, state: FSMContext):
    file_id = message.photo[-1].file_id
    caption = (message.caption or "").strip()
    await _save_uploaded_med_item(message, state, file_id, "photo", caption)


@router.message(MedFSM.photo_upload, F.document)
async def receive_med_document(message: Message, state: FSMContext):
    file_id = message.document.file_id
    caption = (message.caption or message.document.file_name or "").strip()
    await _save_uploaded_med_item(message, state, file_id, "document", caption)


@router.message(MedFSM.photo_upload)
async def receive_med_photo_fallback(message: Message, state: FSMContext):
    data = await state.get_data()
    mid = data.get("ph_med_id")
    kb = (
        InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Готово", callback_data=f"med:ph:done:{mid}")
        ]])
        if mid
        else None
    )
    await message.answer(
        "Отправьте фото или файл (например, PDF) — или нажмите <b>✅ Готово</b>.",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("med:ph:done:"))
async def finish_med_photo_upload(cb: CallbackQuery, state: FSMContext, bot: Bot):
    mid = int(cb.data.split(":")[-1])
    data = await state.get_data()
    added_cnt = int(data.get("ph_added_count", 0)) if data.get("ph_med_id") == mid else 0
    kind = data.get("ph_kind", "box")
    await state.clear()

    med = await get_medicine_by_id(mid)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return

    text, kb = await render_med_photos_screen(med)
    prefix = f"✅ Добавлено файлов: <b>{added_cnt}</b>\n\n" if added_cnt > 0 else ""
    await cb.message.edit_text(prefix + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Готово!" if added_cnt > 0 else "Отменено")

    if added_cnt > 0:
        icon, kind_lbl = PHOTO_KIND_META.get(kind, ("📷", "Фото"))
        await notify_partner(
            bot,
            cb.from_user.id,
            f"{icon} <b>Обновлена карточка лекарства:</b> {html.escape(med['name'])}\n"
            f"• Добавлено ({kind_lbl}): <b>{added_cnt} шт.</b>",
        )


def _format_photo_caption(med_name: str, p: dict) -> str:
    icon, kind_lbl = PHOTO_KIND_META.get(p.get("kind") or "box", ("📷", "Файл"))
    raw_cap = (p.get("caption") or "").strip()[:200]
    base = f"{icon} <b>{html.escape(med_name)}</b> — {kind_lbl}"
    if raw_cap:
        base += f"\n{html.escape(raw_cap)}"
    return base


@router.callback_query(F.data.startswith("med:ph:showall:"))
async def show_all_med_photos(cb: CallbackQuery):
    mid = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(mid)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return
    items = await get_medicine_photos(mid)
    if not items:
        await cb.answer("Файлов пока нет.", show_alert=True)
        return

    await cb.answer("Отправляю файлы...")
    photos = [p for p in items if p.get("file_type") == "photo"]
    docs = [p for p in items if p.get("file_type") != "photo"]
    failed = 0

    for i in range(0, len(photos), 10):
        batch = photos[i:i + 10]
        try:
            if len(batch) == 1:
                await cb.message.answer_photo(
                    photo=batch[0]["file_id"],
                    caption=_format_photo_caption(med["name"], batch[0]),
                    parse_mode="HTML",
                )
            else:
                media = [
                    InputMediaPhoto(
                        media=p["file_id"],
                        caption=_format_photo_caption(med["name"], p),
                        parse_mode="HTML",
                    )
                    for p in batch
                ]
                await cb.message.answer_media_group(media=media)
        except Exception:
            failed += len(batch)

    for d in docs:
        try:
            await cb.message.answer_document(
                document=d["file_id"],
                caption=_format_photo_caption(med["name"], d),
                parse_mode="HTML",
            )
        except Exception:
            failed += 1

    if failed:
        await cb.message.answer(f"⚠️ Не удалось отправить файлов: {failed} (возможно, они устарели в Telegram).")


@router.callback_query(F.data.startswith("med:ph:one:"))
async def show_single_med_photo(cb: CallbackQuery):
    pid = int(cb.data.split(":")[-1])
    p = await get_medicine_photo_by_id(pid)
    if not p:
        await cb.answer("Файл не найден.", show_alert=True)
        return
    med = await get_medicine_by_id(p["medicine_id"])
    med_name = med["name"] if med else "Лекарство"
    caption = _format_photo_caption(med_name, p)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить этот файл", callback_data=f"med:ph:del:{pid}"),
    ]])

    await cb.answer("Отправляю...")
    try:
        if p.get("file_type") == "photo":
            await cb.message.answer_photo(photo=p["file_id"], caption=caption, reply_markup=kb, parse_mode="HTML")
        else:
            await cb.message.answer_document(document=p["file_id"], caption=caption, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer("⚠️ Не удалось загрузить файл из Telegram.")


@router.callback_query(F.data.startswith("med:ph:del:"))
async def delete_single_med_photo(cb: CallbackQuery):
    pid = int(cb.data.split(":")[-1])
    deleted = await delete_medicine_photo(pid)
    if not deleted:
        await cb.answer("Файл уже удалён.", show_alert=True)
        return

    if cb.message.photo or cb.message.document:
        try:
            await cb.message.edit_caption(caption="🗑 Удалено из карточки лекарства.", reply_markup=None)
        except Exception:
            try:
                await cb.message.delete()
            except Exception:
                pass
        await cb.answer("Удалено")
        return

    med = await get_medicine_by_id(deleted["medicine_id"])
    if med:
        text, kb = await render_med_photos_screen(med)
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")


# ================= ДЕЙСТВУЮЩЕЕ ВЕЩЕСТВО И ПОИСК АНАЛОГОВ =================

def _format_analog_med_line(m: dict, today: date) -> str:
    icon, status_text, _, _ = get_med_status(m, today)
    eff = get_effective_expiry_info(m, today)
    if eff["source"] == "open" and eff["date"]:
        exp_str = f"{eff['date'].strftime('%d.%m.%Y')} 🧴"
    else:
        exp_str = html.escape(m["expiry_label"] or "—")
    qty_str = html.escape(fmt_qty(m["qty"], m["unit"]))
    p_disp = html.escape(fmt_profile(m.get("for_whom")))
    sub_disp = html.escape((m.get("active_substance") or "").strip())
    sub_part = f" [{sub_disp}]" if sub_disp else ""
    tail = f" <i>({status_text})</i>" if icon != "🟢" else ""
    return f"{icon} <b>{html.escape(m['name'])}</b>{sub_part} ({p_disp}) — {qty_str}, до {exp_str}{tail}"


def build_analogs_result_view(
    query: str,
    res: dict,
    back_callback: str = "med:menu",
    back_label: str = "🏠 В меню аптечки",
) -> tuple[str, InlineKeyboardMarkup]:
    today = date.today()
    exact = res["exact"]
    partial = res["partial"]
    name_hits = res["name_hits"]
    resolved = res["resolved_substance"]

    lines = [f"🔁 <b>Поиск аналогов: «{html.escape(query)}»</b>"]
    if resolved and resolved.lower() != query.strip().lower():
        lines.append(f"🧪 Действующее вещество: <b>{html.escape(resolved)}</b>")
    lines.append("")

    rows: list[list[InlineKeyboardButton]] = []
    if not exact and not partial and not name_hits:
        lines.append("Подходящих препаратов или аналогов в домашней аптечке не найдено.")
        rows.append([InlineKeyboardButton(text="🛒 Добавить в покупки", callback_data="med:sadd")])
    else:
        if exact:
            lines.append("<b>Точные аналоги по веществу:</b>")
            for m in exact:
                lines.append("• " + _format_analog_med_line(m, today))
                short = m["name"][:24] + ("…" if len(m["name"]) > 24 else "")
                rows.append([InlineKeyboardButton(text=f"🔁 {short}", callback_data=f"med:view:{m['id']}")])
            lines.append("")
        if partial:
            lines.append("<b>Комбинированные / содержат компонент:</b>")
            for m in partial:
                lines.append("• " + _format_analog_med_line(m, today))
                short = m["name"][:24] + ("…" if len(m["name"]) > 24 else "")
                rows.append([InlineKeyboardButton(text=f"🧩 {short}", callback_data=f"med:view:{m['id']}")])
            lines.append("")
        if name_hits:
            lines.append("<b>Совпадения по названию:</b>")
            for m in name_hits:
                lines.append("• " + _format_analog_med_line(m, today))
                short = m["name"][:24] + ("…" if len(m["name"]) > 24 else "")
                rows.append([InlineKeyboardButton(text=f"💊 {short}", callback_data=f"med:view:{m['id']}")])
            lines.append("")

        lines.append("<i>Перед заменой сверяйте дозировку, форму выпуска и противопоказания (особенно для детских препаратов).</i>")

    rows.append([
        InlineKeyboardButton(text="🔁 Новый поиск", callback_data="med:anaq"),
        InlineKeyboardButton(text=back_label, callback_data=back_callback),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("med:sub:"))
async def edit_med_substance_menu(cb: CallbackQuery, state: FSMContext):
    mid = int(cb.data.split(":")[-1])
    med = await get_medicine_by_id(mid)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return

    current = (med.get("active_substance") or "").strip()
    suggested = suggest_substance(med["name"])
    await state.set_state(MedFSM.edit_substance)
    await state.update_data(edit_med_id=mid, edit_sub_suggest=suggested or "")

    rows: list[list[InlineKeyboardButton]] = []
    if suggested and suggested.lower() != current.lower():
        rows.append([InlineKeyboardButton(
            text=f"✨ Подставить: {suggested}",
            callback_data=f"med:subauto:{mid}",
        )])
    if current:
        rows.append([InlineKeyboardButton(
            text="🧹 Очистить вещество",
            callback_data=f"med:subclr:{mid}",
        )])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:view:{mid}")])

    cur_disp = f"<b>{html.escape(current)}</b>" if current else "<i>не указано</i>"
    await cb.message.edit_text(
        f"🧪 <b>Действующее вещество: {html.escape(med['name'])}</b>\n"
        f"Сейчас: {cur_disp}\n\n"
        "Введите вещество текстом (например: <code>Ибупрофен</code> или <code>Ибупрофен + Парацетамол</code>) "
        "либо нажмите кнопку ниже:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:subauto:"))
async def apply_suggested_substance_cb(cb: CallbackQuery, state: FSMContext):
    mid = int(cb.data.split(":")[-1])
    await state.clear()
    med = await get_medicine_by_id(mid)
    if not med:
        await cb.answer("Не найдено.", show_alert=True)
        return
    suggested = suggest_substance(med["name"])
    if not suggested:
        await cb.answer("Подходящее вещество в справочнике не найдено.", show_alert=True)
        return
    updated = await update_medicine_fields(mid, active_substance=suggested)
    text, kb = await render_med_card(updated)
    await cb.message.edit_text(f"✅ Вещество сохранено: <b>{html.escape(suggested)}</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Сохранено!")


@router.callback_query(F.data.startswith("med:subclr:"))
async def clear_med_substance_cb(cb: CallbackQuery, state: FSMContext):
    mid = int(cb.data.split(":")[-1])
    await state.clear()
    updated = await update_medicine_fields(mid, active_substance="")
    if not updated:
        await cb.answer("Не найдено.", show_alert=True)
        return
    text, kb = await render_med_card(updated)
    await cb.message.edit_text("🧹 Действующее вещество очищено:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Очищено")


@router.message(MedFSM.edit_substance)
async def save_med_substance_text(message: Message, state: FSMContext):
    data = await state.get_data()
    mid = data.get("edit_med_id")
    await state.clear()
    if not mid:
        await message.answer("Сессия устарела. Откройте карточку лекарства заново.")
        return
    subst = (message.text or "").strip()
    updated = await update_medicine_fields(mid, active_substance=subst)
    if not updated:
        await message.answer("Лекарство не найдено.")
        return
    text, kb = await render_med_card(updated)
    await message.answer("✅ Действующее вещество сохранено:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:ana:"))
async def show_card_analogs_cb(cb: CallbackQuery, state: FSMContext):
    tail = cb.data.split(":")[-1]
    if tail == "autofill":
        await autofill_substances_cb(cb, state)
        return

    await state.clear()
    mid = int(tail)
    med = await get_medicine_by_id(mid)
    if not med:
        await cb.answer("Лекарство не найдено.", show_alert=True)
        return

    query = (med.get("active_substance") or "").strip() or med["name"]
    all_meds = await get_medicines()
    res = find_analogs_for_query(query, all_meds, exclude_id=mid)
    text, kb = build_analogs_result_view(
        med["name"],
        res,
        back_callback=f"med:view:{mid}",
        back_label="◀️ К карточке",
    )
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "med:anaq")
async def start_analog_query_cb(cb: CallbackQuery, state: FSMContext):
    all_meds = await get_medicines()
    missing_cnt = sum(1 for m in all_meds if not (m.get("active_substance") or "").strip())

    await state.set_state(MedFSM.analog_query)
    rows: list[list[InlineKeyboardButton]] = []
    if missing_cnt > 0:
        rows.append([InlineKeyboardButton(
            text=f"✨ Автоподбор для старых ({missing_cnt})",
            callback_data="med:ana:autofill",
        )])
    rows.append(cancel_row())

    await cb.message.edit_text(
        "🔁 <b>Поиск аналогов дома</b>\n\n"
        "Введите название лекарства с полки в аптеке или действующее вещество:\n"
        "• <i>«нурофен»</i>\n"
        "• <i>«зодак»</i>\n"
        "• <i>«отривин»</i>\n"
        "• <i>«ибупрофен»</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MedFSM.analog_query)
async def process_analog_query_msg(message: Message, state: FSMContext):
    query = (message.text or "").strip()
    if len(query) < 2:
        await message.answer("Введите хотя бы 2 символа:")
        return
    await state.clear()
    all_meds = await get_medicines()
    res = find_analogs_for_query(query, all_meds)
    text, kb = build_analogs_result_view(query, res)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


async def autofill_substances_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    all_meds = await get_medicines()
    filled: list[str] = []
    for m in all_meds:
        if (m.get("active_substance") or "").strip():
            continue
        suggested = suggest_substance(m["name"])
        if suggested:
            await update_medicine_fields(m["id"], active_substance=suggested)
            filled.append(f"• {html.escape(m['name'])} → <b>{html.escape(suggested)}</b>")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔁 Найти аналог дома", callback_data="med:anaq")],
        [InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu")],
    ])
    if not filled:
        await cb.message.edit_text(
            "✨ Автоподбор завершён: новых совпадений по справочнику не нашлось "
            "(можно задать вещество вручную внутри карточки любого лекарства).",
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        shown = "\n".join(filled[:15])
        tail = f"\n<i>…и ещё {len(filled) - 15} шт.</i>" if len(filled) > 15 else ""
        await cb.message.edit_text(
            f"✨ <b>Вещество заполнено для {len(filled)} поз.:</b>\n\n{shown}{tail}",
            reply_markup=kb,
            parse_mode="HTML",
        )
    await cb.answer("Готово!")


@router.message(F.text.regexp(r"(?i)^(аналог|аналоги)\s+(.+)$"))
async def quick_analog_search_cmd(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^(аналог|аналоги)\s+(.+)$", message.text.strip())
    if not m:
        return
    query = m.group(2).strip()
    all_meds = await get_medicines()
    res = find_analogs_for_query(query, all_meds)
    text, kb = build_analogs_result_view(query, res)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


# ================= ЧЕК-ЛИСТ «АПТЕЧКА В ДОРОГУ» (СВЯЗКА С «ОТПУСК») =================

MANUAL_TRIPS = {
    "base": {
        "trip_sig": "manual:base",
        "member": "Семья",
        "plan": "Базовая аптечка в дорогу",
        "dates": "",
        "days": "",
        "note": "",
        "force_sea": False,
    },
    "sea": {
        "trip_sig": "manual:sea",
        "member": "Семья",
        "plan": "Море / лето / природа",
        "dates": "",
        "days": "",
        "note": "море пляж солнце",
        "force_sea": True,
    },
}


def _packed_set(trip_row: dict) -> set[str]:
    return {k.strip() for k in (trip_row.get("packed_csv") or "").split(",") if k.strip()}


def _trip_header_line(trip_row: dict) -> str:
    title = html.escape(trip_row.get("plan") or trip_row.get("member") or "Поездка")
    dates_s = (trip_row.get("dates") or "").strip()
    mem_s = (trip_row.get("member") or "").strip()
    parts = [p for p in (dates_s, mem_s) if p]
    meta = f" <i>({html.escape(' · '.join(parts))})</i>" if parts else ""
    return f"🧳 <b>Аптечка в дорогу: {title}</b>{meta}"


def _build_trip_check_view(trip_row: dict, ev: dict) -> tuple[str, InlineKeyboardMarkup]:
    tid = trip_row["id"]
    packed = _packed_set(trip_row)
    flags = ["База"]
    if ev["include_child"]:
        flags.append("Детское")
    if ev["include_sea"]:
        flags.append("Море / лето")

    lines = [
        _trip_header_line(trip_row),
        f"<i>Набор: {' + '.join(flags)}</i>",
        "",
    ]

    missing_cnt = len(ev["missing"])
    warn_cnt = len(ev["warn"])
    ok_cnt = len(ev["ok"])
    lines.append(
        f"✅ Готово: <b>{ok_cnt}</b> | ⚠️ Проверить: <b>{warn_cnt}</b> | ❌ Нет дома: <b>{missing_cnt}</b>"
    )
    if ev["check_until"]:
        lines.append(f"<i>Сроки проверены до {ev['check_until'].strftime('%d.%m.%Y')}</i>")

    if ev["missing"]:
        lines.append("\n<b>❌ Нет дома (нужно докупить):</b>")
        for entry in ev["missing"]:
            lines.append(f"• {html.escape(entry['item']['title'])}")

    if ev["warn"]:
        lines.append("\n<b>⚠️ Есть, но проверьте срок / остаток:</b>")
        for entry in ev["warn"]:
            med, reason = entry["meds"][0]
            q_s = html.escape(fmt_qty(med["qty"], med["unit"]))
            lines.append(f"• {html.escape(entry['item']['title'])} — <b>{html.escape(med['name'])}</b> ({q_s}, <i>{html.escape(reason)}</i>)")

    if ev["ok"]:
        lines.append("\n<b>✅ Есть дома и годно:</b>")
        for entry in ev["ok"]:
            med = entry["meds"][0][0]
            q_s = html.escape(fmt_qty(med["qty"], med["unit"]))
            lines.append(f"• {html.escape(entry['item']['title'])} — {html.escape(med['name'])} ({q_s})")

    if ev["courses"]:
        lines.append("\n<b>⏰ Не забудьте по активным курсам:</b>")
        for c in ev["courses"]:
            lines.append(f"• <b>{html.escape(c['med_name'])}</b> — {html.escape(c['dose_label'])} ({html.escape(c['recipient_label'])})")

    all_pack_keys = [it["key"] for it in ev["all_items"]] + [f"c{c['id']}" for c in ev["courses"]]
    packed_done = sum(1 for k in all_pack_keys if k in packed)

    rows: list[list[InlineKeyboardButton]] = []
    need_buy = missing_cnt + warn_cnt
    if need_buy > 0:
        rows.append([InlineKeyboardButton(
            text=f"🛒 Недостающее в покупки ({need_buy})",
            callback_data=f"med:trip:buyall:{tid}",
        )])
    rows.append([InlineKeyboardButton(
        text=f"🧳 Отмечать сборы ({packed_done}/{len(all_pack_keys)})",
        callback_data=f"med:trip:pack:{tid}",
    )])
    rows.append([
        InlineKeyboardButton(text="🔄 Обновить", callback_data=f"med:trip:view:{tid}"),
        InlineKeyboardButton(text="◀️ К поездкам", callback_data="med:trip:list"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


def _build_trip_pack_view(trip_row: dict, ev: dict) -> tuple[str, InlineKeyboardMarkup]:
    tid = trip_row["id"]
    packed = _packed_set(trip_row)

    entries: list[tuple[str, str]] = []
    for entry in ev["ok"]:
        med = entry["meds"][0][0]
        entries.append((entry["item"]["key"], f"{entry['item']['title']} ({med['name']})"))
    for entry in ev["warn"]:
        med = entry["meds"][0][0]
        entries.append((entry["item"]["key"], f"⚠️ {entry['item']['title']} ({med['name']})"))
    for entry in ev["missing"]:
        entries.append((entry["item"]["key"], f"❌ {entry['item']['title']}"))
    for c in ev["courses"]:
        entries.append((f"c{c['id']}", f"⏰ {c['med_name']} ({c['dose_label']})"))

    done_cnt = sum(1 for k, _ in entries if k in packed)
    text = (
        f"{_trip_header_line(trip_row)}\n"
        f"<b>Сборка чемодана:</b> отмечено <b>{done_cnt} из {len(entries)}</b>\n\n"
        "<i>Нажимайте на позиции по мере укладки в сумку — отметки общие для вас обоих.</i>"
    )
    rows: list[list[InlineKeyboardButton]] = []
    for key, label in entries:
        mark = "☑️" if key in packed else "⬜"
        short = label[:34] + ("…" if len(label) > 34 else "")
        rows.append([InlineKeyboardButton(
            text=f"{mark} {short}",
            callback_data=f"med:trip:tog:{tid}:{key}",
        )])

    rows.append([
        InlineKeyboardButton(text="✅ Отметить всё", callback_data=f"med:trip:packall:{tid}"),
        InlineKeyboardButton(text="🧹 Сбросить", callback_data=f"med:trip:reset:{tid}"),
    ])
    rows.append([InlineKeyboardButton(text="◀️ Назад к проверке", callback_data=f"med:trip:view:{tid}")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "med:trip:list")
async def show_travel_kit_trips(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    sheet_error = False
    upcoming = []
    try:
        raw_trips = await asyncio.to_thread(sheets_client.get_vacations)
        upcoming = get_upcoming_vacations(raw_trips)
    except Exception:
        sheet_error = True

    lines = ["🧳 <b>Аптечка в дорогу</b>", ""]
    rows: list[list[InlineKeyboardButton]] = []

    if sheet_error:
        lines.append("⚠️ Не удалось прочитать лист «Отпуск» — доступна проверка по готовым шаблонам ниже.")
    elif upcoming:
        lines.append("Выберите предстоящую поездку с листа <b>«Отпуск»</b> — бот сверит наличие и сроки до дня возвращения:")
        for t in upcoming[:8]:
            row_db = await get_or_create_travel_trip(t)
            if t["days_left"] == 0:
                when_s = "сегодня"
            elif t["days_left"] == 1:
                when_s = "завтра"
            elif t["days_left"] < 0:
                when_s = "идёт сейчас"
            else:
                when_s = f"через {t['days_left']} дн."
            short_plan = (t.get("plan") or t.get("member") or "Поездка")[:22]
            rows.append([InlineKeyboardButton(
                text=f"✈️ {short_plan} ({t['dates'][:5]}, {when_s})",
                callback_data=f"med:trip:view:{row_db['id']}",
            )])
    else:
        lines.append("Предстоящих поездок с точными датами на листе <b>«Отпуск»</b> пока нет — можно проверить аптечку по шаблону:")

    lines.append("\n<i>Или проверьте по быстрому шаблону (без привязки к дате):</i>")
    rows.append([
        InlineKeyboardButton(text="🧳 База (семья)", callback_data="med:trip:man:base"),
        InlineKeyboardButton(text="🏖 Море / лето", callback_data="med:trip:man:sea"),
    ])
    rows.append([InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu")])

    await cb.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("med:trip:man:"))
async def open_manual_travel_kit(cb: CallbackQuery):
    preset_key = cb.data.split(":")[-1]
    preset = MANUAL_TRIPS.get(preset_key, MANUAL_TRIPS["base"])
    trip_row = await get_or_create_travel_trip(preset)
    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)
    ev = evaluate_travel_kit(trip_row, all_meds, courses)
    text, kb = _build_trip_check_view(trip_row, ev)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("med:trip:view:"))
async def view_travel_kit_trip(cb: CallbackQuery):
    tid = int(cb.data.split(":")[-1])
    trip_row = await get_travel_trip_by_id(tid)
    if not trip_row:
        await cb.answer("Поездка не найдена.", show_alert=True)
        return
    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)
    ev = evaluate_travel_kit(trip_row, all_meds, courses)
    text, kb = _build_trip_check_view(trip_row, ev)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("med:trip:pack:"))
async def show_travel_kit_packing(cb: CallbackQuery):
    tid = int(cb.data.split(":")[-1])
    trip_row = await get_travel_trip_by_id(tid)
    if not trip_row:
        await cb.answer("Поездка не найдена.", show_alert=True)
        return
    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)
    ev = evaluate_travel_kit(trip_row, all_meds, courses)
    text, kb = _build_trip_pack_view(trip_row, ev)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("med:trip:tog:"))
async def toggle_travel_kit_item(cb: CallbackQuery):
    _, _, _, tid_s, item_key = cb.data.split(":", 4)
    tid = int(tid_s)
    res = await toggle_travel_packed_key(tid, item_key)
    if res is None:
        await cb.answer("Поездка не найдена.", show_alert=True)
        return
    trip_row = await get_travel_trip_by_id(tid)
    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)
    ev = evaluate_travel_kit(trip_row, all_meds, courses)
    text, kb = _build_trip_pack_view(trip_row, ev)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("med:trip:packall:"))
async def pack_all_travel_kit_items(cb: CallbackQuery):
    tid = int(cb.data.split(":")[-1])
    trip_row = await get_travel_trip_by_id(tid)
    if not trip_row:
        await cb.answer("Поездка не найдена.", show_alert=True)
        return
    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)
    ev = evaluate_travel_kit(trip_row, all_meds, courses)
    all_keys = [it["key"] for it in ev["all_items"]] + [f"c{c['id']}" for c in ev["courses"]]
    await set_travel_packed_keys(tid, all_keys)
    trip_row = await get_travel_trip_by_id(tid)
    text, kb = _build_trip_pack_view(trip_row, ev)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer("Всё отмечено!")


@router.callback_query(F.data.startswith("med:trip:reset:"))
async def reset_travel_kit_items(cb: CallbackQuery):
    tid = int(cb.data.split(":")[-1])
    res = await set_travel_packed_keys(tid, [])
    if res is None:
        await cb.answer("Поездка не найдена.", show_alert=True)
        return
    trip_row = await get_travel_trip_by_id(tid)
    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)
    ev = evaluate_travel_kit(trip_row, all_meds, courses)
    text, kb = _build_trip_pack_view(trip_row, ev)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer("Галочки сброшены")


@router.callback_query(F.data.startswith("med:trip:buyall:"))
async def buy_all_missing_travel_items(cb: CallbackQuery, bot: Bot):
    tid = int(cb.data.split(":")[-1])
    trip_row = await get_travel_trip_by_id(tid)
    if not trip_row:
        await cb.answer("Поездка не найдена.", show_alert=True)
        return
    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)
    ev = evaluate_travel_kit(trip_row, all_meds, courses)
    trip_label = trip_row.get("plan") or trip_row.get("member") or "поездка"

    added_names: list[str] = []
    skipped_cnt = 0
    for entry in (ev["missing"] + ev["warn"]):
        it = entry["item"]
        med_id = entry["meds"][0][0]["id"] if entry["meds"] else None
        buy_name = entry["meds"][0][0]["name"] if entry["meds"] else it["buy_name"]
        note_text = f"В дорогу ({trip_label})"
        _, created = await add_med_shopping_item(
            name=buy_name,
            added_by=cb.from_user.id,
            qty_note="",
            note=note_text,
            medicine_id=med_id,
        )
        if created:
            added_names.append(buy_name)
        else:
            skipped_cnt += 1

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛒 Открыть список покупок", callback_data="med:shop")],
        [InlineKeyboardButton(text="◀️ Назад к чек-листу", callback_data=f"med:trip:view:{tid}")],
    ])
    if added_names:
        shown = "\n".join(f"• {html.escape(n)}" for n in added_names[:15])
        tail = f"\n<i>…и ещё {len(added_names) - 15} шт.</i>" if len(added_names) > 15 else ""
        dup_s = f"\n\n<i>Уже было в списке (пропущено): {skipped_cnt} шт.</i>" if skipped_cnt else ""
        await cb.message.edit_text(
            f"✅ <b>Добавлено в список покупок ({len(added_names)} шт.):</b>\n\n{shown}{tail}{dup_s}",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer("Добавлено в покупки!")
        await notify_partner(
            bot,
            cb.from_user.id,
            f"🛒 <b>В покупки для поездки ({html.escape(trip_label)})</b> добавлено <b>{len(added_names)} шт.</b>",
        )
    else:
        await cb.answer("Все эти позиции уже есть в списке покупок!", show_alert=True)


# ================= АРХИВ ЧЕКОВ / РЕЦЕПТОВ И СВОДКА ДЛЯ ВЫЧЕТА (НДФЛ) =================

import csv
import io

TAX_DOC_META = {
    "receipt": ("🧾", "Чек"),
    "rx": ("📋", "Рецепт"),
    "cert": ("📄", "Справка / договор"),
    "other": ("📎", "Другое"),
}

TAX_MONTH_NAMES = {
    "01": "Янв", "02": "Фев", "03": "Мар", "04": "Апр",
    "05": "Май", "06": "Июн", "07": "Июл", "08": "Авг",
    "09": "Сен", "10": "Окт", "11": "Ноя", "12": "Дек",
}

TAX_SOCIAL_LIMIT_REF = 150000.0
TAX_BASE_RATE_REF = 0.13


async def render_tax_dashboard(year: int) -> tuple[str, InlineKeyboardMarkup]:
    exp_data = await asyncio.to_thread(sheets_client.get_health_expenses_by_year, year)
    doc_sum = await get_health_docs_summary(year)
    db_years = await get_health_doc_years()
    years = sorted(set(exp_data["available_years"]) | set(db_years) | {date.today().year, year}, reverse=True)

    total = float(exp_data["total"])
    est_base = min(total, TAX_SOCIAL_LIMIT_REF)
    est_return = est_base * TAX_BASE_RATE_REF
    est_uncapped = total * TAX_BASE_RATE_REF

    lines = [
        f"🧾 <b>Здоровье и вычет НДФЛ — {year} год</b>",
        "",
        f"• Траты по таблице: <b>{fmt_rub(total)} ₽</b> ({exp_data['count']} оп.)",
    ]
    if exp_data["cur_count"] > 0 and exp_data["arch_count"] > 0:
        lines.append(
            f"  <i>(Траты: {fmt_rub(exp_data['cur_total'])} ₽ | Архив: {fmt_rub(exp_data['arch_total'])} ₽)</i>"
        )

    lines.append(
        f"• Ориентир возврата (13%, лимит ~150 000 ₽): <b>~{fmt_rub(est_return)} ₽</b>"
    )
    if total > TAX_SOCIAL_LIMIT_REF:
        lines.append(
            f"  <i>(Если часть — дорогостоящее лечение, код 2: до ~{fmt_rub(est_uncapped)} ₽)</i>"
        )

    if exp_data["by_category"]:
        lines.append("\n<b>По категориям:</b>")
        for cat, val in list(exp_data["by_category"].items())[:6]:
            lines.append(f"• {html.escape(cat)}: <b>{fmt_rub(val)} ₽</b>")

    if exp_data["by_month"]:
        month_parts = [f"{TAX_MONTH_NAMES.get(m, m)}: {fmt_rub(v)} ₽" for m, v in exp_data["by_month"].items()]
        lines.append("\n<b>По месяцам:</b>\n" + " · ".join(month_parts))

    bt = doc_sum["by_type"]
    lines.extend([
        "",
        f"<b>Архив документов за {year}:</b> <b>{doc_sum['total_docs']} шт.</b>",
        f"• Чеки: {bt.get('receipt', 0)} | Рецепты: {bt.get('rx', 0)} | Справки: {bt.get('cert', 0)} | Прочее: {bt.get('other', 0)}",
    ])
    if doc_sum["docs_with_amount"] > 0:
        lines.append(
            f"• Сумма, указанная в файлах: <b>{fmt_rub(doc_sum['docs_amount'])} ₽</b> "
            f"<i>({doc_sum['docs_with_amount']} док., с таблицей не суммируется)</i>"
        )

    lines.append(
        "\n<i>Примечание: сумма возврата — ориентир; точный лимит, ставку НДФЛ и состав документов "
        "(обычно чеки + рецепты/справка об оплате) уточните по правилам ФНС на дату подачи.</i>"
    )

    rows: list[list[InlineKeyboardButton]] = []
    # Переключатель годов
    yr_row = [
        InlineKeyboardButton(
            text=f"{'• ' if y == year else ''}{y}",
            callback_data=f"med:tax:y:{y}",
        )
        for y in years[:4]
    ]
    if yr_row:
        rows.append(yr_row)

    rows.append([
        InlineKeyboardButton(text="➕ Чек / рецепт", callback_data=f"med:tax:add:{year}"),
        InlineKeyboardButton(
            text=f"📂 Документы ({doc_sum['total_docs']})",
            callback_data=f"med:tax:docs:{year}:all",
        ),
    ])
    rows.append([
        InlineKeyboardButton(text="📤 Экспорт CSV (Excel)", callback_data=f"med:tax:csv:{year}"),
        InlineKeyboardButton(text="ℹ️ Что нужно ФНС", callback_data=f"med:tax:info:{year}"),
    ])
    rows.append([InlineKeyboardButton(text="🏠 В меню аптечки", callback_data="med:menu")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "med:tax")
async def open_tax_dashboard_cur_year(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    year = date.today().year
    await cb.answer("Считаю сводку...")
    text, kb = await render_tax_dashboard(year)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:tax:y:"))
async def open_tax_dashboard_year(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    year = int(cb.data.split(":")[-1])
    await cb.answer(f"Год: {year}")
    text, kb = await render_tax_dashboard(year)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass


@router.callback_query(F.data.startswith("med:tax:info:"))
async def show_tax_checklist_info(cb: CallbackQuery):
    year = int(cb.data.split(":")[-1])
    text = (
        f"ℹ️ <b>Памятка по вычету на лечение и лекарства ({year})</b>\n\n"
        "• <b>На лекарства</b> — обычно нужны рецепт от врача (например, форма № 107-1/у "
        "или выписка/меддокумент) и подтверждение оплаты (кассовый чек / выписка).\n"
        "• <b>На медуслуги / клинику</b> — обычно договор и справка об оплате медицинских услуг "
        "для налоговых органов (выдаёт клиника, код 1 — обычное, код 2 — дорогостоящее).\n"
        "• <b>На родственников</b> — при вычете за ребёнка (Асту) или супруга(-у) сохраняйте "
        "документы, подтверждающие родство.\n"
        "• Лимит социального вычета в РФ ориентировочно ~150 000 ₽ в год в сумме по обычным "
        "соцвычетам (лечение + обучение + спорт и др.); для кода 2 лимита нет.\n\n"
        "<i>Перед подачей 3-НДФЛ или упрощённого вычета сверьте актуальный список в личном кабинете ФНС.</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"◀️ Назад к {year} году", callback_data=f"med:tax:y:{year}")],
    ])
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# --- Добавление чека / рецепта / справки ---

@router.callback_query(F.data.startswith("med:tax:add:"))
async def tax_add_start(cb: CallbackQuery, state: FSMContext):
    year = int(cb.data.split(":")[-1])
    await state.clear()
    await state.update_data(
        tax_year=year,
        tax_date=date.today().isoformat() if year == date.today().year else f"{year}-01-01",
        tax_sheet_row=None,
        tax_preset_amount=None,
        tax_preset_title="",
        tax_from_expense=False,
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🧾 Чек", callback_data="med:tax:t:receipt"),
            InlineKeyboardButton(text="📋 Рецепт", callback_data="med:tax:t:rx"),
        ],
        [
            InlineKeyboardButton(text="📄 Справка / договор", callback_data="med:tax:t:cert"),
            InlineKeyboardButton(text="📎 Другое", callback_data="med:tax:t:other"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:tax:y:{year}")],
    ])
    await cb.message.edit_text(
        f"➕ <b>Новый документ в архив НДФЛ ({year})</b>\n\nВыберите тип документа:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:tax:link:"))
async def tax_add_from_expense_cb(cb: CallbackQuery, state: FSMContext):
    """Быстрая привязка чека/рецепта сразу после записи траты в категории здоровья."""
    parts = cb.data.split(":", 5)
    row_num = int(parts[3])
    date_str = parts[4]
    amt_str = parts[5]

    try:
        dt = datetime.strptime(date_str, "%d.%m.%Y").date()
    except ValueError:
        dt = date.today()

    try:
        amt_val = float(amt_str)
    except ValueError:
        amt_val = None

    await state.clear()
    await state.update_data(
        tax_year=dt.year,
        tax_date=dt.isoformat(),
        tax_sheet_row=row_num,
        tax_preset_amount=amt_val,
        tax_preset_title=f"Трата от {date_str} (строка {row_num})",
        tax_from_expense=True,
    )
    amt_disp = f"{fmt_rub(amt_val)} ₽" if amt_val else "—"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🧾 Чек", callback_data="med:tax:t:receipt"),
            InlineKeyboardButton(text="📋 Рецепт", callback_data="med:tax:t:rx"),
        ],
        [
            InlineKeyboardButton(text="📄 Справка", callback_data="med:tax:t:cert"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="med:tax"),
        ],
    ])
    await cb.message.answer(
        f"🧾 <b>Прикрепить документ к трате (строка {row_num}, {date_str}, {amt_disp})</b>\n\n"
        "Выберите тип документа:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:tax:t:"))
async def tax_pick_type(cb: CallbackQuery, state: FSMContext):
    doc_type = cb.data.split(":")[-1]
    data = await state.get_data()
    if "tax_year" not in data:
        await cb.answer("Сессия устарела. Начните заново через «🧾 Вычет и чеки (НДФЛ)».", show_alert=True)
        return
    await state.update_data(tax_doc_type=doc_type)

    rows = []
    for i in range(0, len(MED_PROFILES), 2):
        rows.append([
            InlineKeyboardButton(text=f"{icon} {name}", callback_data=f"med:tax:p:{i + j}")
            for j, (name, icon) in enumerate(MED_PROFILES[i:i + 2])
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:tax:y:{data['tax_year']}")])

    icon, lbl = TAX_DOC_META.get(doc_type, ("📎", "Документ"))
    await cb.message.edit_text(
        f"{icon} Тип: <b>{lbl}</b>\n\n👤 На кого оформлен документ / покупка?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("med:tax:p:"))
async def tax_pick_patient(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    patient, p_icon = MED_PROFILES[idx]
    data = await state.get_data()
    if "tax_year" not in data:
        await cb.answer("Сессия устарела.", show_alert=True)
        return
    await state.update_data(tax_patient=patient)

    # Если зашли из кнопки под записанной тратой — сразу переходим к загрузке фото/PDF
    if data.get("tax_from_expense"):
        await state.update_data(
            tax_title=data.get("tax_preset_title") or "",
            tax_amount=data.get("tax_preset_amount"),
            tax_added_cnt=0,
        )
        await state.set_state(MedFSM.tax_upload)
        year = data["tax_year"]
        icon, lbl = TAX_DOC_META.get(data.get("tax_doc_type", "receipt"), ("📎", "Документ"))
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Готово / Отмена", callback_data=f"med:tax:done:{year}")],
        ])
        await cb.message.edit_text(
            f"{icon} <b>Загрузка ({lbl}) — {p_icon} {html.escape(patient)}</b>\n\n"
            "Отправьте одно или несколько фото чека/рецепта либо PDF-файл.\n"
            "Когда закончите, нажмите <b>✅ Готово</b>.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer()
        return

    await state.set_state(MedFSM.tax_title)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="med:tax:skip:title")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:tax:y:{data['tax_year']}")],
    ])
    await cb.message.edit_text(
        f"Пациент: <b>{p_icon} {html.escape(patient)}</b>\n\n"
        "✏️ Введите описание (например: <i>«Аптека Столички — антибиотик»</i> или <i>«Справка ИНВИТРО»</i>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


async def _ask_tax_amount(target: Message | CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(MedFSM.tax_amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Без суммы", callback_data="med:tax:skip:amt")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"med:tax:y:{data['tax_year']}")],
    ])
    msg = (
        "💵 Укажите сумму по документу в рублях (если это чек/справка — для сверки с таблицей), "
        "либо нажмите <b>«Без суммы»</b> (например, для рецепта):"
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(MedFSM.tax_title, F.data == "med:tax:skip:title")
async def tax_skip_title(cb: CallbackQuery, state: FSMContext):
    await state.update_data(tax_title="")
    await _ask_tax_amount(cb, state)
    await cb.answer()


@router.message(MedFSM.tax_title)
async def tax_input_title(message: Message, state: FSMContext):
    await state.update_data(tax_title=(message.text or "").strip())
    await _ask_tax_amount(message, state)


async def _start_tax_file_upload(target: Message | CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.update_data(tax_added_cnt=0)
    await state.set_state(MedFSM.tax_upload)
    year = data["tax_year"]
    icon, lbl = TAX_DOC_META.get(data.get("tax_doc_type", "receipt"), ("📎", "Документ"))
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово / Отмена", callback_data=f"med:tax:done:{year}")],
    ])
    msg = (
        f"{icon} <b>Загрузка ({lbl}, {year} г.)</b>\n\n"
        "Отправьте одно или несколько фото чека/рецепта либо PDF-файл.\n"
        "Когда закончите, нажмите <b>✅ Готово</b>."
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(MedFSM.tax_amount, F.data == "med:tax:skip:amt")
async def tax_skip_amount(cb: CallbackQuery, state: FSMContext):
    await state.update_data(tax_amount=None)
    await _start_tax_file_upload(cb, state)
    await cb.answer()


@router.message(MedFSM.tax_amount)
async def tax_input_amount(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите положительное число (или нажмите «Без суммы»):")
        return
    await state.update_data(tax_amount=round(val, 2))
    await _start_tax_file_upload(message, state)


async def _save_tax_uploaded_file(
    message: Message, state: FSMContext, file_id: str, file_type: str, caption: str
):
    data = await state.get_data()
    if "tax_year" not in data:
        await state.clear()
        await message.answer("Сессия загрузки устарела. Откройте раздел «🧾 Вычет и чеки (НДФЛ)» заново.")
        return

    year = int(data["tax_year"])
    added_cnt = int(data.get("tax_added_cnt", 0))
    title = (data.get("tax_title") or caption or "").strip()
    # Чтобы не дублировать сумму при загрузке нескольких фото одного чека/документа
    amt_to_save = data.get("tax_amount") if added_cnt == 0 else None

    await add_health_doc(
        year=year,
        doc_date=data.get("tax_date"),
        doc_type=data.get("tax_doc_type", "receipt"),
        patient=data.get("tax_patient", "Общее"),
        title=title,
        amount=amt_to_save,
        file_id=file_id,
        file_type=file_type,
        added_by=message.from_user.id,
        sheet_row=data.get("tax_sheet_row"),
    )
    new_cnt = added_cnt + 1
    await state.update_data(tax_added_cnt=new_cnt)
    icon, lbl = TAX_DOC_META.get(data.get("tax_doc_type", "receipt"), ("📎", "Документ"))
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово", callback_data=f"med:tax:done:{year}")],
    ])
    await message.answer(
        f"{icon} Сохранено ({lbl}) — загружено файлов: <b>{new_cnt}</b>.\n"
        "Можете отправить ещё фото/PDF или нажать <b>✅ Готово</b>.",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(MedFSM.tax_upload, F.photo)
async def receive_tax_photo(message: Message, state: FSMContext):
    await _save_tax_uploaded_file(
        message, state, message.photo[-1].file_id, "photo", (message.caption or "").strip()
    )


@router.message(MedFSM.tax_upload, F.document)
async def receive_tax_document(message: Message, state: FSMContext):
    cap = (message.caption or message.document.file_name or "").strip()
    await _save_tax_uploaded_file(
        message, state, message.document.file_id, "document", cap
    )


@router.message(MedFSM.tax_upload)
async def receive_tax_fallback(message: Message, state: FSMContext):
    data = await state.get_data()
    year = data.get("tax_year", date.today().year)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово", callback_data=f"med:tax:done:{year}")],
    ])
    await message.answer("Отправьте фото или PDF-файл документа, либо нажмите <b>✅ Готово</b>.", reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("med:tax:done:"))
async def finish_tax_upload(cb: CallbackQuery, state: FSMContext, bot: Bot):
    year = int(cb.data.split(":")[-1])
    data = await state.get_data()
    added_cnt = int(data.get("tax_added_cnt", 0))
    doc_type = data.get("tax_doc_type", "receipt")
    patient = data.get("tax_patient", "Общее")
    title = (data.get("tax_title") or "").strip()
    await state.clear()

    text, kb = await render_tax_dashboard(year)
    prefix = f"✅ Добавлено в архив НДФЛ: <b>{added_cnt} файл(ов)</b>\n\n" if added_cnt > 0 else ""
    await cb.message.edit_text(prefix + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Сохранено!" if added_cnt > 0 else "Отменено")

    if added_cnt > 0:
        icon, lbl = TAX_DOC_META.get(doc_type, ("📎", "Документ"))
        extra = f" — {html.escape(title)}" if title else ""
        await notify_partner(
            bot,
            cb.from_user.id,
            f"{icon} <b>В архив НДФЛ ({year}) добавлено:</b> {lbl} ({html.escape(patient)}){extra} — <b>{added_cnt} шт.</b>",
        )


# --- Просмотр, выгрузка и удаление документов ---

def _format_tax_doc_caption(d: dict) -> str:
    icon, lbl = TAX_DOC_META.get(d.get("doc_type") or "other", ("📎", "Документ"))
    date_disp = d.get("doc_date") or ""
    if date_disp and "-" in date_disp:
        try:
            date_disp = date.fromisoformat(date_disp).strftime("%d.%m.%Y")
        except ValueError:
            pass
    parts = [f"{icon} <b>{lbl}</b> ({d['year']}, {html.escape(d.get('patient') or 'Общее')})"]
    if date_disp:
        parts.append(f"• Дата: {date_disp}")
    if d.get("title"):
        parts.append(f"• Описание: {html.escape(d['title'][:180])}")
    if d.get("amount") and float(d["amount"]) > 0:
        parts.append(f"• Сумма: <b>{fmt_rub(d['amount'])} ₽</b>")
    return "\n".join(parts)


@router.callback_query(F.data.startswith("med:tax:docs:"))
async def list_tax_docs_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = cb.data.split(":")
    year = int(parts[3])
    dtype = parts[4] if len(parts) > 4 else "all"
    docs = await get_health_docs(year=year, doc_type=dtype)

    filter_rows = [[
        InlineKeyboardButton(text=f"{'• ' if dtype == 'all' else ''}Все", callback_data=f"med:tax:docs:{year}:all"),
        InlineKeyboardButton(text=f"{'• ' if dtype == 'receipt' else ''}🧾 Чеки", callback_data=f"med:tax:docs:{year}:receipt"),
        InlineKeyboardButton(text=f"{'• ' if dtype == 'rx' else ''}📋 Рецепты", callback_data=f"med:tax:docs:{year}:rx"),
        InlineKeyboardButton(text=f"{'• ' if dtype == 'cert' else ''}📄 Справки", callback_data=f"med:tax:docs:{year}:cert"),
    ]]

    lines = [f"📂 <b>Архив документов НДФЛ — {year}</b> ({len(docs)} шт.)", ""]
    if not docs:
        lines.append("В этой категории пока нет файлов.")
    else:
        for idx, d in enumerate(docs[:15], start=1):
            icon, lbl = TAX_DOC_META.get(d.get("doc_type") or "other", ("📎", "Файл"))
            title_s = (d.get("title") or lbl).strip()
            amt_s = f" — <b>{fmt_rub(d['amount'])} ₽</b>" if d.get("amount") else ""
            lines.append(f"{idx}. {icon} <b>{html.escape(title_s)}</b> ({html.escape(d.get('patient') or 'Общее')}){amt_s}")

        filter_rows.append([InlineKeyboardButton(
            text=f"👁 Выгрузить все ({len(docs)})",
            callback_data=f"med:tax:send:{year}:{dtype}",
        )])
        for idx, d in enumerate(docs[:10], start=1):
            icon, lbl = TAX_DOC_META.get(d.get("doc_type") or "other", ("📎", "Файл"))
            short = (d.get("title") or lbl)[:20]
            filter_rows.append([
                InlineKeyboardButton(text=f"👁 {idx}. {icon} {short}", callback_data=f"med:tax:one:{d['id']}"),
                InlineKeyboardButton(text="🗑", callback_data=f"med:tax:del:{d['id']}"),
            ])
        if len(docs) > 10:
            lines.append("\n<i>Кнопки показаны для первых 10 файлов; «Выгрузить все» пришлёт весь пакет.</i>")

    filter_rows.append([
        InlineKeyboardButton(text="➕ Добавить", callback_data=f"med:tax:add:{year}"),
        InlineKeyboardButton(text=f"◀️ К сводке {year}", callback_data=f"med:tax:y:{year}"),
    ])
    try:
        await cb.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=filter_rows), parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("med:tax:send:"))
async def send_all_tax_docs(cb: CallbackQuery):
    parts = cb.data.split(":")
    year = int(parts[3])
    dtype = parts[4] if len(parts) > 4 else "all"
    items = await get_health_docs(year=year, doc_type=dtype)
    if not items:
        await cb.answer("Нет документов для отправки.", show_alert=True)
        return

    await cb.answer("Выгружаю документы...")
    photos = [d for d in items if d.get("file_type") == "photo"]
    docs = [d for d in items if d.get("file_type") != "photo"]
    failed = 0

    for i in range(0, len(photos), 10):
        batch = photos[i:i + 10]
        try:
            if len(batch) == 1:
                await cb.message.answer_photo(photo=batch[0]["file_id"], caption=_format_tax_doc_caption(batch[0]), parse_mode="HTML")
            else:
                media = [
                    InputMediaPhoto(media=p["file_id"], caption=_format_tax_doc_caption(p), parse_mode="HTML")
                    for p in batch
                ]
                await cb.message.answer_media_group(media=media)
        except Exception:
            failed += len(batch)

    for d in docs:
        try:
            await cb.message.answer_document(document=d["file_id"], caption=_format_tax_doc_caption(d), parse_mode="HTML")
        except Exception:
            failed += 1

    if failed:
        await cb.message.answer(f"⚠️ Не удалось отправить файлов: {failed}.")


@router.callback_query(F.data.startswith("med:tax:one:"))
async def send_single_tax_doc(cb: CallbackQuery):
    doc_id = int(cb.data.split(":")[-1])
    d = await get_health_doc_by_id(doc_id)
    if not d:
        await cb.answer("Документ не найден.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить документ", callback_data=f"med:tax:del:{doc_id}"),
    ]])
    await cb.answer("Отправляю...")
    try:
        if d.get("file_type") == "photo":
            await cb.message.answer_photo(photo=d["file_id"], caption=_format_tax_doc_caption(d), reply_markup=kb, parse_mode="HTML")
        else:
            await cb.message.answer_document(document=d["file_id"], caption=_format_tax_doc_caption(d), reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer("⚠️ Не удалось загрузить файл из Telegram.")


@router.callback_query(F.data.startswith("med:tax:del:"))
async def delete_tax_doc_cb(cb: CallbackQuery):
    doc_id = int(cb.data.split(":")[-1])
    deleted = await delete_health_doc(doc_id)
    if not deleted:
        await cb.answer("Документ уже удалён.", show_alert=True)
        return

    if cb.message.photo or cb.message.document:
        try:
            await cb.message.edit_caption(caption="🗑 Документ удалён из архива НДФЛ.", reply_markup=None)
        except Exception:
            try:
                await cb.message.delete()
            except Exception:
                pass
        await cb.answer("Удалено")
        return

    year = deleted["year"]
    cb.data = f"med:tax:docs:{year}:all"
    await cb.answer("Удалено")
    # Перерисовываем список за тот же год
    docs = await get_health_docs(year=year, doc_type="all")
    text, kb = await render_tax_dashboard(year)
    if docs:
        lines = [f"🗑 Удалено. Осталось документов за {year}: <b>{len(docs)} шт.</b>\n", text]
        await cb.message.edit_text("\n".join(lines), reply_markup=kb, parse_mode="HTML")
    else:
        await cb.message.edit_text("🗑 Удалено.\n\n" + text, reply_markup=kb, parse_mode="HTML")


# --- Экспорт реестра в CSV (Excel-совместимый UTF-8-SIG, разделитель «;») ---

@router.callback_query(F.data.startswith("med:tax:csv:"))
async def export_tax_csv_cb(cb: CallbackQuery):
    year = int(cb.data.split(":")[-1])
    await cb.answer("Готовлю CSV для Excel...")
    exp_data = await asyncio.to_thread(sheets_client.get_health_expenses_by_year, year)
    docs = await get_health_docs(year=year)

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow([f"Реестр трат на здоровье и аптеки за {year} год"])
    writer.writerow([])
    writer.writerow(["Дата", "Категория", "Описание", "Сумма, руб.", "Способ оплаты", "Примечание", "Источник"])

    for it in exp_data["items"]:
        amt_str = f"{it['amount_num']:.2f}".replace(".", ",")
        writer.writerow([
            it["date"], it["category"], it["desc"], amt_str, it["payment"], it["note"], it["source"]
        ])

    writer.writerow([])
    writer.writerow(["Итого трат по таблице", f"{exp_data['total']:.2f}".replace(".", ",")])
    est_ret = min(exp_data["total"], TAX_SOCIAL_LIMIT_REF) * TAX_BASE_RATE_REF
    writer.writerow(["Ориентир возврата (13%, лимит ~150 000 руб.)", f"{est_ret:.2f}".replace(".", ",")])

    if docs:
        writer.writerow([])
        writer.writerow([f"Прикреплённые документы в боте ({len(docs)} шт.)"])
        writer.writerow(["Дата", "Тип", "Пациент", "Описание", "Сумма, руб.", "Формат"])
        for d in docs:
            _, lbl = TAX_DOC_META.get(d.get("doc_type") or "other", ("", "Документ"))
            d_amt = f"{float(d['amount']):.2f}".replace(".", ",") if d.get("amount") else ""
            writer.writerow([
                d.get("doc_date") or "", lbl, d.get("patient") or "Общее",
                d.get("title") or "", d_amt, d.get("file_type") or "photo",
            ])

    csv_bytes = buf.getvalue().encode("utf-8-sig")
    filename = f"health_ndfl_{year}.csv"
    caption = (
        f"📤 <b>Реестр трат на здоровье за {year} год</b>\n"
        f"• Операций: <b>{exp_data['count']}</b> на сумму <b>{fmt_rub(exp_data['total'])} ₽</b>\n"
        f"• Документов в архиве: <b>{len(docs)} шт.</b>"
    )
    await cb.message.answer_document(
        BufferedInputFile(csv_bytes, filename=filename),
        caption=caption,
        parse_mode="HTML",
    )
