import asyncio
import calendar
import html
import logging
import re
from datetime import date, datetime

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    InputMediaPhoto,
)

from config import ALLOWED_USER_IDS, FAMILY_PROFILES
from database import (
    add_doc_deadline,
    get_doc_deadlines,
    get_doc_deadline_by_id,
    update_doc_deadline_fields,
    delete_doc_deadline,
    add_doc_file,
    get_doc_files,
    get_doc_file_by_id,
    get_doc_files_count,
    delete_doc_file,
)
from gcal import gcal_client
from notifier import notify_partner

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

DOC_CATEGORIES = [
    ("auto", "🚗", "Авто"),
    ("docs", "🪪", "Паспорта и док."),
    ("health", "🩺", "Врачи / прививки"),
    ("home", "🏠", "Дом / прочее"),
]
CAT_META = {k: (icon, label) for k, icon, label in DOC_CATEGORIES}

DOC_OWNERS = FAMILY_PROFILES
OWNER_ICON_MAP = {name: icon for name, icon in DOC_OWNERS}

DOC_TEMPLATES = {
    "osago": ("ОСАГО", "auto", "Общее", 12),
    "kasko": ("КАСКО", "auto", "Общее", 12),
    "to": ("ТО автомобиля", "auto", "Общее", 12),
    "tires": ("Замена шин", "auto", "Общее", 6),
    "intl_pass": ("Загранпаспорт", "docs", "Общее", None),
    "meters_ver": ("Поверка счётчиков", "home", "Общее", 72),
    "asta_vac": ("Прививка / осмотр ребёнка", "health", "Ребёнок", 12),
    "dentist": ("Осмотр стоматолога", "health", "Общее", 6),
}

REPEAT_PRESETS = [
    ("0", "Разово"),
    ("6", "6 мес."),
    ("12", "1 год"),
    ("24", "2 года"),
    ("60", "5 лет"),
    ("120", "10 лет"),
]

PAGE_SIZE = 10


class DocsFSM(StatesGroup):
    add_title = State()
    add_date = State()
    add_repeat_custom = State()
    add_note = State()

    edit_date = State()
    edit_repeat_custom = State()
    edit_note = State()
    upload_scan = State()


def add_months(src_date: date, months: int) -> date:
    total_m = (src_date.year * 12 + (src_date.month - 1)) + int(months)
    new_y = total_m // 12
    new_m = (total_m % 12) + 1
    last_d = calendar.monthrange(new_y, new_m)[1]
    return date(new_y, new_m, min(src_date.day, last_d))


def parse_doc_date(raw: str, today: date | None = None) -> date | None:
    if today is None:
        today = date.today()
    s = (raw or "").strip()

    # ДД.ММ.ГГГГ / ДД.ММ.ГГ / ДД/ММ/ГГГГ / ДД-ММ-ГГГГ
    m_dmy = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})$", s)
    if m_dmy:
        day, month, year = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if year < 100:
            year += 2000
        if not (2020 <= year <= 2060):
            return None
        try:
            return date(year, month, day)
        except ValueError:
            return None

    # ГГГГ-ММ-ДД
    m_iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m_iso:
        year, month, day = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if not (2020 <= year <= 2060):
            return None
        try:
            return date(year, month, day)
        except ValueError:
            return None

    # ММ.ГГГГ (последний день месяца)
    m_my = re.match(r"^(\d{1,2})[./-](\d{4})$", s)
    if m_my:
        month, year = int(m_my.group(1)), int(m_my.group(2))
        if not (1 <= month <= 12 and 2020 <= year <= 2060):
            return None
        last_d = calendar.monthrange(year, month)[1]
        return date(year, month, last_d)

    # ДД.ММ (текущий год, либо следующий если дата уже прошла)
    m_dm = re.match(r"^(\d{1,2})[./-](\d{1,2})$", s)
    if m_dm:
        day, month = int(m_dm.group(1)), int(m_dm.group(2))
        try:
            cand = date(today.year, month, day)
        except ValueError:
            return None
        if cand < today:
            try:
                cand = date(today.year + 1, month, day)
            except ValueError:
                return None
        return cand

    return None


def fmt_repeat(months: int | None) -> str:
    if not months or int(months) <= 0:
        return "разовый срок"
    m = int(months)
    if m == 12:
        return "каждый год"
    if m == 6:
        return "каждые 6 мес."
    if m % 12 == 0:
        years = m // 12
        word = "года" if years in (2, 3, 4) else "лет"
        return f"каждые {years} {word}"
    return f"каждые {m} мес."


def fmt_cat(cat_key: str) -> str:
    icon, lbl = CAT_META.get(cat_key or "auto", ("📑", "Документ"))
    return f"{icon} {lbl}"


def fmt_owner(owner: str | None) -> str:
    name = (owner or "Общее").strip() or "Общее"
    return f"{OWNER_ICON_MAP.get(name, '👤')} {name}"


def get_doc_status(doc: dict, today: date | None = None) -> tuple[str, str, bool]:
    """Возвращает (эмодзи, текст статуса, требует_ли_внимания)."""
    if today is None:
        today = date.today()
    if doc.get("status") == "done":
        return "✅", "закрыто", False
    try:
        due = date.fromisoformat(doc["due_date"])
    except ValueError:
        return "⚪", "неверная дата", False
    days_left = (due - today).days
    if days_left < 0:
        return "⚫", f"ПРОСРОЧЕНО ({abs(days_left)} дн.)", True
    if days_left == 0:
        return "🔴", "СЕГОДНЯ", True
    if days_left == 1:
        return "🔴", "ЗАВТРА", True
    if days_left <= 7:
        return "🟠", f"ост. {days_left} дн.", True
    if days_left <= 30:
        return "🟡", f"ост. {days_left} дн.", True
    return "🟢", f"ост. {days_left} дн.", False


def _build_gcal_payload(title: str, category: str, owner: str, note: str = "") -> tuple[str, str]:
    icon, cat_lbl = CAT_META.get(category or "auto", ("📑", "Документ"))
    summary = f"{icon} {title}"
    if owner and owner != "Общее":
        summary += f" ({owner})"
    desc_parts = [f"Категория: {cat_lbl}", f"Для кого: {owner}"]
    if note:
        desc_parts.append(f"Примечание: {note}")
    desc_parts.append("Добавлено через Telegram-бот (реестр документов и сроков)")
    return summary, "\n".join(desc_parts)


async def _create_doc_gcal_event(doc: dict) -> tuple[str | None, str | None]:
    try:
        due_dt = date.fromisoformat(doc["due_date"])
        date_str = due_dt.strftime("%d.%m.%Y")
        summary, desc = _build_gcal_payload(
            doc["title"], doc.get("category") or "auto", doc.get("owner") or "Общее", doc.get("note") or ""
        )
        res = await asyncio.to_thread(gcal_client.add_event, summary, date_str, None, desc)
        return (res.get("id") or None), None
    except Exception as e:
        logging.warning(f"Не удалось добавить срок в Google Календарь: {e}")
        return None, str(e)[:120]


async def _delete_doc_gcal_event(event_id: str | None) -> bool:
    if not event_id:
        return False
    try:
        return await asyncio.to_thread(gcal_client.delete_event, event_id)
    except Exception as e:
        logging.warning(f"Не удалось удалить событие Google Календаря ({event_id}): {e}")
        return False


def cancel_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="doc:menu")]


# ================= ГЛАВНОЕ МЕНЮ И СПИСКИ =================

async def render_docs_menu() -> tuple[str, InlineKeyboardMarkup]:
    docs = await get_doc_deadlines(status="active")
    today = date.today()

    counts = {k: 0 for k, _, _ in DOC_CATEGORIES}
    warn_cnt = 0
    overdue_cnt = 0
    for d in docs:
        c = d.get("category") or "auto"
        counts[c] = counts.get(c, 0) + 1
        _, _, is_warn = get_doc_status(d, today)
        if is_warn:
            warn_cnt += 1
        try:
            if date.fromisoformat(d["due_date"]) < today:
                overdue_cnt += 1
        except ValueError:
            pass

    lines = [
        "📑 <b>Документы и регулярные сроки</b>",
        "",
        f"• Активных записей: <b>{len(docs)}</b>",
        f"• Просрочено: <b>{overdue_cnt}</b> | Скоро (≤ 30 дн.): <b>{warn_cnt}</b>",
        "",
        "<i>Автонапоминания приходят обоим за 30, 7 и 1 день, в день срока и при просрочке. "
        "Запись можно продублировать в семейный Google Календарь и прикрепить сканы / PDF.</i>",
    ]

    warn_lbl = f"⚠️ Скоро / проср. ({warn_cnt})" if warn_cnt else "⚠️ Скоро / проср."
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"📋 Все сроки ({len(docs)})", callback_data="doc:list:all:0"),
            InlineKeyboardButton(text=warn_lbl, callback_data="doc:list:warn:0"),
        ],
        [
            InlineKeyboardButton(text=f"🚗 Авто ({counts['auto']})", callback_data="doc:list:auto:0"),
            InlineKeyboardButton(text=f"🪪 Паспорта ({counts['docs']})", callback_data="doc:list:docs:0"),
        ],
        [
            InlineKeyboardButton(text=f"🩺 Врачи ({counts['health']})", callback_data="doc:list:health:0"),
            InlineKeyboardButton(text=f"🏠 Дом ({counts['home']})", callback_data="doc:list:home:0"),
        ],
        [
            InlineKeyboardButton(text="➕ Добавить срок", callback_data="doc:add"),
            InlineKeyboardButton(text="📋 Шаблоны", callback_data="doc:tpl"),
        ],
        [InlineKeyboardButton(text="✅ Закрытые / архив", callback_data="doc:list:done:0")],
    ])
    return "\n".join(lines), kb


async def render_doc_card(doc: dict) -> tuple[str, InlineKeyboardMarkup]:
    did = doc["id"]
    today = date.today()
    icon, status_text, _ = get_doc_status(doc, today)
    try:
        due_disp = date.fromisoformat(doc["due_date"]).strftime("%d.%m.%Y")
    except ValueError:
        due_disp = doc["due_date"]

    rep = doc.get("repeat_months")
    gcal_linked = bool(doc.get("gcal_event_id"))
    file_cnt = await get_doc_files_count(did)
    is_done = (doc.get("status") == "done")

    lines = [
        f"{icon} <b>{html.escape(doc['title'])}</b>",
        "",
        f"• Категория: {html.escape(fmt_cat(doc.get('category')))}",
        f"• Кому: <b>{html.escape(fmt_owner(doc.get('owner')))}</b>",
        f"• Срок: <b>{due_disp}</b> ({status_text})",
        f"• Повтор: {html.escape(fmt_repeat(rep))}",
        f"• Google Календарь: <b>{'подключён ✅' if gcal_linked else 'нет'}</b>",
    ]
    if file_cnt > 0:
        lines.append(f"• Сканы / PDF: <b>{file_cnt} шт.</b>")
    if doc.get("note"):
        lines.append(f"• Примечание: <i>{html.escape(doc['note'])}</i>")

    rows: list[list[InlineKeyboardButton]] = []
    if is_done:
        rows.append([InlineKeyboardButton(text="↩️ Вернуть в активные", callback_data=f"doc:reopen:{did}")])
    elif rep and int(rep) > 0:
        r_lbl = f"+{rep} мес." if int(rep) != 12 else "+1 год"
        rows.append([InlineKeyboardButton(text=f"✅ Продлить ({r_lbl})", callback_data=f"doc:ext:{did}")])
    else:
        rows.append([InlineKeyboardButton(text="✅ Отметить выполненным", callback_data=f"doc:done:{did}")])

    scan_lbl = f"📎 Сканы ({file_cnt})" if file_cnt > 0 else "📎 Скан / PDF"
    cal_btn = (
        InlineKeyboardButton(text="🗓 Убрать из календ.", callback_data=f"doc:gun:{did}")
        if gcal_linked
        else InlineKeyboardButton(text="📅 В календарь", callback_data=f"doc:gcal:{did}")
    )
    rows.extend([
        [
            InlineKeyboardButton(text="✏️ Дата", callback_data=f"doc:edate:{did}"),
            InlineKeyboardButton(text="🔁 Повтор", callback_data=f"doc:erep:{did}"),
        ],
        [
            InlineKeyboardButton(text=scan_lbl, callback_data=f"doc:flist:{did}"),
            cal_btn,
        ],
        [
            InlineKeyboardButton(text="👤 Кому", callback_data=f"doc:ewho:{did}"),
            InlineKeyboardButton(text="💬 Заметка", callback_data=f"doc:enote:{did}"),
        ],
        [
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"doc:del:{did}"),
            InlineKeyboardButton(text="📋 К списку", callback_data="doc:list:all:0"),
        ],
        [InlineKeyboardButton(text="🏠 Реестр документов", callback_data="doc:menu")],
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


# ================= ВХОД =================

@router.message(Command("docs", "deadlines"))
async def cmd_docs(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_docs_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:документы|сроки|реестр\s+документов)$"))
async def open_docs_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_docs_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "doc:menu")
async def open_docs_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_docs_menu()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "doc:noop")
async def doc_noop_cb(cb: CallbackQuery):
    await cb.answer()


@router.callback_query(F.data.startswith("doc:list:"))
async def list_docs_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = cb.data.split(":")
    flt = parts[2]
    page = int(parts[3])
    today = date.today()

    if flt == "done":
        items = await get_doc_deadlines(status="done")
        title = "✅ Закрытые сроки"
    elif flt == "warn":
        items = [d for d in await get_doc_deadlines(status="active") if get_doc_status(d, today)[2]]
        title = "⚠️ Скоро и просрочено"
    elif flt in CAT_META:
        items = await get_doc_deadlines(category=flt, status="active")
        title = f"{fmt_cat(flt)}"
    else:
        flt = "all"
        items = await get_doc_deadlines(status="active")
        title = "📋 Все активные сроки"

    rows: list[list[InlineKeyboardButton]] = []
    if not items:
        text = f"<b>{html.escape(title)}</b>\n\nЗаписей пока нет."
        rows.append([
            InlineKeyboardButton(text="➕ Добавить срок", callback_data="doc:add"),
            InlineKeyboardButton(text="📋 Шаблоны", callback_data="doc:tpl"),
        ])
        rows.append([InlineKeyboardButton(text="🏠 Меню", callback_data="doc:menu")])
        await cb.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
        await cb.answer()
        return

    total_pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    chunk = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    lines = [f"<b>{html.escape(title)}</b> ({len(items)} шт.)", ""]
    for d in chunk:
        icon, st_txt, _ = get_doc_status(d, today)
        try:
            due_disp = date.fromisoformat(d["due_date"]).strftime("%d.%m.%Y")
        except ValueError:
            due_disp = d["due_date"]
        ow_s = f" ({html.escape(fmt_owner(d.get('owner')))})" if d.get("owner") != "Общее" else ""
        cal_s = " 📅" if d.get("gcal_event_id") else ""
        lines.append(f"{icon} <b>{html.escape(d['title'])}</b>{ow_s} — <b>{due_disp}</b>{cal_s} <i>({st_txt})</i>")
        short = d["title"][:24] + ("…" if len(d["title"]) > 24 else "")
        rows.append([InlineKeyboardButton(text=f"{icon} {short} ({due_disp[:5]})", callback_data=f"doc:view:{d['id']}")])

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"doc:list:{flt}:{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="doc:noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton(text="➡️", callback_data=f"doc:list:{flt}:{page + 1}"))
        rows.append(nav)

    rows.append([
        InlineKeyboardButton(text="➕ Добавить", callback_data="doc:add"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="doc:menu"),
    ])
    await cb.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
    await cb.answer()


# ================= ДОБАВЛЕНИЕ СРОКА И ШАБЛОНЫ =================

@router.callback_query(F.data == "doc:tpl")
async def show_doc_templates_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = []
    items = list(DOC_TEMPLATES.items())
    for i in range(0, len(items), 2):
        row = []
        for k, (title, cat, _ow, _rep) in items[i:i + 2]:
            icon = CAT_META[cat][0]
            row.append(InlineKeyboardButton(text=f"{icon} {title}", callback_data=f"doc:tplp:{k}"))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="doc:menu")])
    await cb.message.edit_text(
        "📋 <b>Выберите готовый шаблон</b> (останется указать дату и, при желании, прикрепить скан):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("doc:tplp:"))
async def pick_doc_template_cb(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":")[-1]
    tpl = DOC_TEMPLATES.get(key)
    if not tpl:
        await cb.answer("Шаблон не найден.", show_alert=True)
        return
    title, cat, default_ow, rep = tpl
    await state.update_data(
        doc_title=title,
        doc_cat=cat,
        doc_owner=default_ow,
        doc_repeat=rep,
        doc_from_tpl=True,
    )
    rows = []
    for i in range(0, len(DOC_OWNERS), 2):
        rows.append([
            InlineKeyboardButton(
                text=f"{'• ' if name == default_ow else ''}{icon} {name}",
                callback_data=f"doc:addo:{i + j}",
            )
            for j, (name, icon) in enumerate(DOC_OWNERS[i:i + 2])
        ])
    rows.append(cancel_row())
    await cb.message.edit_text(
        f"{CAT_META[cat][0]} <b>{html.escape(title)}</b> ({fmt_repeat(rep)})\n\n👤 Для кого этот документ / срок?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data == "doc:add")
async def start_add_doc_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = []
    for i in range(0, len(DOC_CATEGORIES), 2):
        rows.append([
            InlineKeyboardButton(text=f"{icon} {lbl}", callback_data=f"doc:addc:{k}")
            for k, icon, lbl in DOC_CATEGORIES[i:i + 2]
        ])
    rows.append(cancel_row())
    await cb.message.edit_text(
        "➕ <b>Новый документ / регулярный срок</b>\n\nВыберите категорию:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("doc:addc:"))
async def add_doc_pick_cat(cb: CallbackQuery, state: FSMContext):
    cat = cb.data.split(":")[-1]
    await state.update_data(doc_cat=cat, doc_from_tpl=False)
    await state.set_state(DocsFSM.add_title)
    await cb.message.edit_text(
        f"Категория: <b>{fmt_cat(cat)}</b>\n\n"
        "✏️ Введите название (например: <i>«ОСАГО»</i>, <i>«Загранпаспорт Кости»</i>, <i>«Прививка Асте»</i>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(DocsFSM.add_title)
async def add_doc_input_title(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title:
        await message.answer("Введите название:")
        return
    await state.update_data(doc_title=title)
    rows = []
    for i in range(0, len(DOC_OWNERS), 2):
        rows.append([
            InlineKeyboardButton(text=f"{icon} {name}", callback_data=f"doc:addo:{i + j}")
            for j, (name, icon) in enumerate(DOC_OWNERS[i:i + 2])
        ])
    rows.append(cancel_row())
    await message.answer(
        f"📑 <b>{html.escape(title)}</b>\n\n👤 Для кого этот документ / срок?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("doc:addo:"))
async def add_doc_pick_owner(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    ow_name, ow_icon = DOC_OWNERS[idx]
    await state.update_data(doc_owner=ow_name)
    await state.set_state(DocsFSM.add_date)
    await cb.message.edit_text(
        f"Для кого: <b>{ow_icon} {html.escape(ow_name)}</b>\n\n"
        "📅 Введите дату окончания / планового срока:\n"
        "• <code>ДД.ММ.ГГГГ</code> (например <code>15.05.2027</code>)\n"
        "• или <code>ММ.ГГГГ</code> (например <code>05.2027</code> — последний день месяца)\n"
        "• или <code>ДД.ММ</code> (например <code>20.04</code>)",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


async def _ask_doc_repeat_or_gcal(target: Message | CallbackQuery, state: FSMContext, due_dt: date):
    data = await state.get_data()
    if data.get("doc_from_tpl"):
        await _ask_doc_gcal_sync(target, due_dt, data.get("doc_repeat"))
        return

    rows = []
    for i in range(0, len(REPEAT_PRESETS), 3):
        rows.append([
            InlineKeyboardButton(text=lbl, callback_data=f"doc:addr:{val}")
            for val, lbl in REPEAT_PRESETS[i:i + 3]
        ])
    rows.append([InlineKeyboardButton(text="✏️ Свой период (в мес.)", callback_data="doc:addr:cust")])
    rows.append(cancel_row())

    msg = f"Дата: <b>{due_dt.strftime('%d.%m.%Y')}</b>\n\n🔁 Как часто повторяется срок?"
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


async def _ask_doc_gcal_sync(target: Message | CallbackQuery, due_dt: date, rep: int | None):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📅 Да, добавить в календарь", callback_data="doc:addg:1"),
            InlineKeyboardButton(text="Только в бот", callback_data="doc:addg:0"),
        ],
        cancel_row(),
    ])
    msg = (
        f"Дата: <b>{due_dt.strftime('%d.%m.%Y')}</b> ({fmt_repeat(rep)})\n\n"
        "🗓 Продублировать это напоминание событием на весь день в семейный <b>Google Календарь</b>?"
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.message(DocsFSM.add_date)
async def add_doc_input_date(message: Message, state: FSMContext):
    parsed = parse_doc_date(message.text or "")
    if not parsed:
        await message.answer(
            "Неверный формат даты. Введите как <code>15.05.2027</code>, <code>05.2027</code> или <code>20.04</code>:",
            parse_mode="HTML",
        )
        return
    await state.update_data(doc_due_date=parsed.isoformat())
    await _ask_doc_repeat_or_gcal(message, state, parsed)


@router.callback_query(F.data.startswith("doc:addr:"))
async def add_doc_pick_repeat(cb: CallbackQuery, state: FSMContext):
    val = cb.data.split(":")[-1]
    if val == "cust":
        await state.set_state(DocsFSM.add_repeat_custom)
        await cb.message.edit_text(
            "🔁 Введите период повтора в месяцах (например: <code>3</code>, <code>18</code>, <code>36</code>; <code>0</code> — разово):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
            parse_mode="HTML",
        )
        await cb.answer()
        return

    rep = None if val == "0" else int(val)
    await state.update_data(doc_repeat=rep)
    data = await state.get_data()
    due_dt = date.fromisoformat(data["doc_due_date"])
    await _ask_doc_gcal_sync(cb, due_dt, rep)
    await cb.answer()


@router.message(DocsFSM.add_repeat_custom)
async def add_doc_input_repeat_custom(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) > 240:
        await message.answer("Введите целое число месяцев от 0 до 240:")
        return
    rep = None if int(raw) == 0 else int(raw)
    await state.update_data(doc_repeat=rep)
    data = await state.get_data()
    due_dt = date.fromisoformat(data["doc_due_date"])
    await _ask_doc_gcal_sync(message, due_dt, rep)


@router.callback_query(F.data.startswith("doc:addg:"))
async def add_doc_pick_gcal(cb: CallbackQuery, state: FSMContext):
    sync_gcal = (cb.data.split(":")[-1] == "1")
    await state.update_data(doc_sync_gcal=sync_gcal)
    await state.set_state(DocsFSM.add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="doc:addnskip")],
        cancel_row(),
    ])
    await cb.message.edit_text(
        "💬 Добавьте примечание (номер полиса, пробег, клиника, серия/номер) или нажмите «Пропустить»:",
        reply_markup=kb,
    )
    await cb.answer()


async def _finalize_add_doc(target: Message | CallbackQuery, state: FSMContext, bot: Bot, note: str):
    data = await state.get_data()
    await state.clear()
    if "doc_title" not in data or "doc_due_date" not in data:
        msg = "Сессия устарела. Начните заново через «📑 Документы и сроки»."
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(msg)
        else:
            await target.answer(msg)
        return

    gcal_id = None
    gcal_warn = ""
    if data.get("doc_sync_gcal"):
        gcal_id, err = await _create_doc_gcal_event({
            "title": data["doc_title"],
            "category": data["doc_cat"],
            "owner": data["doc_owner"],
            "due_date": data["doc_due_date"],
            "note": note,
        })
        if err:
            gcal_warn = "\n<i>⚠️ В Google Календарь не удалось записать — проверьте доступ / GOOGLE_CALENDAR_ID.</i>"

    did = await add_doc_deadline(
        title=data["doc_title"],
        category=data["doc_cat"],
        owner=data["doc_owner"],
        due_date=data["doc_due_date"],
        repeat_months=data.get("doc_repeat"),
        note=note,
        created_by=target.from_user.id,
        gcal_event_id=gcal_id,
    )
    doc = await get_doc_deadline_by_id(did)
    card_text, kb = await render_doc_card(doc)
    header = f"✅ <b>Запись добавлена в реестр!</b>{gcal_warn}\n\n"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(header + card_text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(header + card_text, reply_markup=kb, parse_mode="HTML")

    due_disp = date.fromisoformat(doc["due_date"]).strftime("%d.%m.%Y")
    await notify_partner(
        bot,
        target.from_user.id,
        f"📑 <b>Новый срок в реестре документов:</b>\n"
        f"• <b>{html.escape(doc['title'])}</b> ({html.escape(fmt_owner(doc.get('owner')))})\n"
        f"• Дата: <b>{due_disp}</b> ({html.escape(fmt_repeat(doc.get('repeat_months')))})",
    )


@router.callback_query(DocsFSM.add_note, F.data == "doc:addnskip")
async def add_doc_skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await _finalize_add_doc(cb, state, bot, "")
    await cb.answer("Сохранено!")


@router.message(DocsFSM.add_note)
async def add_doc_input_note(message: Message, state: FSMContext, bot: Bot):
    await _finalize_add_doc(message, state, bot, (message.text or "").strip())


# ================= КАРТОЧКА, ПРОДЛЕНИЕ, КАЛЕНДАРЬ И РЕДАКТИРОВАНИЕ =================

@router.callback_query(F.data.startswith("doc:view:"))
async def view_doc_card_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_doc_card(doc)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("doc:ext:"))
async def extend_doc_cb(cb: CallbackQuery, bot: Bot):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    rep = int(doc.get("repeat_months") or 12)
    today = date.today()
    cur_due = date.fromisoformat(doc["due_date"])
    new_due = add_months(cur_due, rep)
    while new_due <= today:
        new_due = add_months(new_due, rep)

    old_gcal_id = doc.get("gcal_event_id")
    new_gcal_id = old_gcal_id
    gcal_note = ""
    if old_gcal_id:
        await _delete_doc_gcal_event(old_gcal_id)
        tmp = dict(doc)
        tmp["due_date"] = new_due.isoformat()
        created_id, err = await _create_doc_gcal_event(tmp)
        new_gcal_id = created_id
        if err:
            gcal_note = "\n<i>⚠️ Старое событие календаря снято, новое не удалось создать.</i>"

    updated = await update_doc_deadline_fields(
        did,
        due_date=new_due.isoformat(),
        gcal_event_id=new_gcal_id,
        update_gcal=bool(old_gcal_id),
        status="active",
    )
    text, kb = await render_doc_card(updated)
    due_disp = new_due.strftime("%d.%m.%Y")
    await cb.message.edit_text(
        f"✅ <b>Срок продлён до {due_disp}!</b>{gcal_note}\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer(f"Продлено до {due_disp}")

    await notify_partner(
        bot,
        cb.from_user.id,
        f"✅ <b>Продлён срок:</b> {html.escape(updated['title'])}\n• Новая дата: <b>{due_disp}</b>",
    )


@router.callback_query(F.data.startswith("doc:done:"))
async def mark_doc_done_cb(cb: CallbackQuery, bot: Bot):
    did = int(cb.data.split(":")[-1])
    updated = await update_doc_deadline_fields(did, status="done")
    if not updated:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_doc_card(updated)
    await cb.message.edit_text("✅ <b>Срок отмечен выполненным!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Выполнено!")
    await notify_partner(
        bot,
        cb.from_user.id,
        f"✅ <b>Закрыт срок в реестре:</b> {html.escape(updated['title'])}",
    )


@router.callback_query(F.data.startswith("doc:reopen:"))
async def reopen_doc_cb(cb: CallbackQuery):
    did = int(cb.data.split(":")[-1])
    updated = await update_doc_deadline_fields(did, status="active")
    if not updated:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_doc_card(updated)
    await cb.message.edit_text("↩️ Возвращено в активные:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Возвращено")


@router.callback_query(F.data.startswith("doc:gcal:"))
async def toggle_doc_gcal_cb(cb: CallbackQuery):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    if doc.get("gcal_event_id"):
        await cb.answer("Уже подключено к Google Календарю.")
        return

    event_id, err = await _create_doc_gcal_event(doc)
    if err or not event_id:
        await cb.answer(f"Ошибка Google Календаря: {err or 'не создан'}", show_alert=True)
        return
    updated = await update_doc_deadline_fields(did, gcal_event_id=event_id, update_gcal=True)
    text, kb = await render_doc_card(updated)
    await cb.message.edit_text("📅 Добавлено в семейный Google Календарь!\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Добавлено в календарь!")


@router.callback_query(F.data.startswith("doc:gun:"))
async def unlink_doc_gcal_cb(cb: CallbackQuery):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    if doc.get("gcal_event_id"):
        await _delete_doc_gcal_event(doc["gcal_event_id"])
    updated = await update_doc_deadline_fields(did, gcal_event_id=None, update_gcal=True)
    text, kb = await render_doc_card(updated)
    await cb.message.edit_text("🗑 Событие убрано из Google Календаря.\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Отключено")


@router.callback_query(F.data.startswith("doc:edate:"))
async def edit_doc_date_prompt(cb: CallbackQuery, state: FSMContext):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    await state.set_state(DocsFSM.edit_date)
    await state.update_data(edit_doc_id=did)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"doc:view:{did}")],
    ])
    await cb.message.edit_text(
        f"✏️ <b>Новая дата: {html.escape(doc['title'])}</b>\n"
        "Введите дату (<code>ДД.ММ.ГГГГ</code>, <code>ММ.ГГГГ</code> или <code>ДД.ММ</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(DocsFSM.edit_date)
async def edit_doc_date_save(message: Message, state: FSMContext):
    parsed = parse_doc_date(message.text or "")
    if not parsed:
        await message.answer("Введите корректную дату (например: <code>15.05.2027</code>):", parse_mode="HTML")
        return
    data = await state.get_data()
    did = data.get("edit_doc_id")
    await state.clear()
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await message.answer("Запись не найдена.")
        return

    old_gcal_id = doc.get("gcal_event_id")
    new_gcal_id = old_gcal_id
    if old_gcal_id:
        await _delete_doc_gcal_event(old_gcal_id)
        tmp = dict(doc)
        tmp["due_date"] = parsed.isoformat()
        created_id, _ = await _create_doc_gcal_event(tmp)
        new_gcal_id = created_id

    updated = await update_doc_deadline_fields(
        did,
        due_date=parsed.isoformat(),
        gcal_event_id=new_gcal_id,
        update_gcal=bool(old_gcal_id),
    )
    text, kb = await render_doc_card(updated)
    await message.answer(f"✅ Дата обновлена: <b>{parsed.strftime('%d.%m.%Y')}</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("doc:erep:"))
async def edit_doc_repeat_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    did = int(cb.data.split(":")[-1])
    rows = []
    for i in range(0, len(REPEAT_PRESETS), 3):
        rows.append([
            InlineKeyboardButton(text=lbl, callback_data=f"doc:ereps:{did}:{val}")
            for val, lbl in REPEAT_PRESETS[i:i + 3]
        ])
    rows.append([InlineKeyboardButton(text="✏️ Свой период (в мес.)", callback_data=f"doc:ereps:{did}:cust")])
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"doc:view:{did}")])
    await cb.message.edit_text("🔁 Выберите период повтора:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("doc:ereps:"))
async def edit_doc_repeat_pick(cb: CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    did = int(parts[2])
    val = parts[3]
    if val == "cust":
        await state.set_state(DocsFSM.edit_repeat_custom)
        await state.update_data(edit_doc_id=did)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"doc:view:{did}")],
        ])
        await cb.message.edit_text(
            "🔁 Введите период в месяцах (0–240; <code>0</code> — разово):",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer()
        return
    rep = None if val == "0" else int(val)
    updated = await update_doc_deadline_fields(did, repeat_months=rep, update_repeat=True)
    if not updated:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_doc_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Повтор обновлён!")


@router.message(DocsFSM.edit_repeat_custom)
async def edit_doc_repeat_text(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) > 240:
        await message.answer("Введите целое число месяцев от 0 до 240:")
        return
    data = await state.get_data()
    did = data.get("edit_doc_id")
    await state.clear()
    rep = None if int(raw) == 0 else int(raw)
    updated = await update_doc_deadline_fields(did, repeat_months=rep, update_repeat=True)
    if not updated:
        await message.answer("Запись не найдена.")
        return
    text, kb = await render_doc_card(updated)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("doc:ewho:"))
async def edit_doc_owner_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    cur = doc.get("owner") or "Общее"
    rows = []
    for i in range(0, len(DOC_OWNERS), 2):
        rows.append([
            InlineKeyboardButton(
                text=f"{'• ' if name == cur else ''}{icon} {name}",
                callback_data=f"doc:ewhos:{did}:{i + j}",
            )
            for j, (name, icon) in enumerate(DOC_OWNERS[i:i + 2])
        ])
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"doc:view:{did}")])
    await cb.message.edit_text("👤 Для кого этот документ / срок?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("doc:ewhos:"))
async def edit_doc_owner_save(cb: CallbackQuery):
    parts = cb.data.split(":")
    did = int(parts[2])
    ow_name, _ = DOC_OWNERS[int(parts[3])]
    updated = await update_doc_deadline_fields(did, owner=ow_name)
    if not updated:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_doc_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Владелец: {ow_name}")


@router.callback_query(F.data.startswith("doc:enote:"))
async def edit_doc_note_prompt(cb: CallbackQuery, state: FSMContext):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    await state.set_state(DocsFSM.edit_note)
    await state.update_data(edit_doc_id=did)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧹 Очистить примечание", callback_data=f"doc:enoteclr:{did}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"doc:view:{did}")],
    ])
    await cb.message.edit_text(
        f"💬 <b>{html.escape(doc['title'])}</b>\nВведите новое примечание:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("doc:enoteclr:"))
async def edit_doc_note_clear(cb: CallbackQuery, state: FSMContext):
    did = int(cb.data.split(":")[-1])
    await state.clear()
    updated = await update_doc_deadline_fields(did, note="")
    if not updated:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_doc_card(updated)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Примечание очищено")


@router.message(DocsFSM.edit_note)
async def edit_doc_note_save(message: Message, state: FSMContext):
    data = await state.get_data()
    did = data.get("edit_doc_id")
    await state.clear()
    updated = await update_doc_deadline_fields(did, note=(message.text or "").strip())
    if not updated:
        await message.answer("Запись не найдена.")
        return
    text, kb = await render_doc_card(updated)
    await message.answer("✅ Примечание сохранено:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("doc:del:"))
async def delete_doc_confirm(cb: CallbackQuery):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"doc:delok:{did}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"doc:view:{did}"),
        ],
    ])
    await cb.message.edit_text(
        f"Удалить запись «<b>{html.escape(doc['title'])}</b>» (вместе со сканами и событием в календаре)?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("doc:delok:"))
async def delete_doc_execute(cb: CallbackQuery, bot: Bot):
    did = int(cb.data.split(":")[-1])
    deleted = await delete_doc_deadline(did)
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    if deleted.get("gcal_event_id"):
        await _delete_doc_gcal_event(deleted["gcal_event_id"])
    text, kb = await render_docs_menu()
    await cb.message.edit_text(
        f"🗑 Удалено из реестра: <s>{html.escape(deleted['title'])}</s>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Удалено")
    await notify_partner(bot, cb.from_user.id, f"🗑 <b>Удалён срок из реестра:</b> {html.escape(deleted['title'])}")


# ================= СКАНЫ И PDF (TELEGRAM FILE_ID) =================

async def _render_doc_files_screen(doc: dict) -> tuple[str, InlineKeyboardMarkup]:
    did = doc["id"]
    files = await get_doc_files(did)
    lines = [f"📎 <b>Сканы и файлы: {html.escape(doc['title'])}</b>", ""]
    rows: list[list[InlineKeyboardButton]] = []

    if not files:
        lines.append("Файлов пока нет. Можно загрузить фото разворота паспорта, полис ОСАГО/КАСКО (PDF), медсправку или квитанцию.")
    else:
        for idx, f_it in enumerate(files, start=1):
            t_tag = "[PDF/файл]" if f_it.get("file_type") == "document" else "[фото]"
            cap = (f_it.get("caption") or "").strip()
            cap_s = f" — <i>{html.escape(cap[:45])}</i>" if cap else ""
            lines.append(f"{idx}. 📎 {t_tag}{cap_s}")
        rows.append([InlineKeyboardButton(
            text=f"👁 Показать все ({len(files)})",
            callback_data=f"doc:fall:{did}",
        )])
        for idx, f_it in enumerate(files[:10], start=1):
            lbl = (f_it.get("caption") or ("PDF/файл" if f_it.get("file_type") == "document" else "Фото"))[:20]
            rows.append([
                InlineKeyboardButton(text=f"👁 {idx}. {lbl}", callback_data=f"doc:fone:{f_it['id']}"),
                InlineKeyboardButton(text="🗑", callback_data=f"doc:fdel:{f_it['id']}"),
            ])

    rows.append([InlineKeyboardButton(text="➕ Загрузить фото / PDF", callback_data=f"doc:fadd:{did}")])
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"doc:view:{did}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("doc:flist:"))
async def show_doc_files_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await _render_doc_files_screen(doc)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("doc:fadd:"))
async def start_doc_file_upload(cb: CallbackQuery, state: FSMContext):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    await state.set_state(DocsFSM.upload_scan)
    await state.update_data(up_doc_id=did, up_doc_cnt=0)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово / Отмена", callback_data=f"doc:fdone:{did}")],
    ])
    await cb.message.edit_text(
        f"📎 <b>Загрузка сканов: {html.escape(doc['title'])}</b>\n\n"
        "Отправьте одно или несколько фото (можно с подписью) либо PDF-файл.\n"
        "Когда закончите, нажмите <b>✅ Готово</b>.",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


async def _save_doc_file_msg(message: Message, state: FSMContext, file_id: str, file_type: str, caption: str):
    data = await state.get_data()
    did = data.get("up_doc_id")
    if not did:
        await state.clear()
        await message.answer("Сессия загрузки устарела.")
        return
    await add_doc_file(did, file_id, file_type, caption, message.from_user.id)
    new_cnt = int(data.get("up_doc_cnt", 0)) + 1
    await state.update_data(up_doc_cnt=new_cnt)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово", callback_data=f"doc:fdone:{did}")],
    ])
    await message.answer(
        f"📎 Сохранено (загружено: <b>{new_cnt}</b>). Отправьте ещё или нажмите <b>✅ Готово</b>.",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(DocsFSM.upload_scan, F.photo)
async def receive_doc_photo(message: Message, state: FSMContext):
    await _save_doc_file_msg(message, state, message.photo[-1].file_id, "photo", (message.caption or "").strip())


@router.message(DocsFSM.upload_scan, F.document)
async def receive_doc_document(message: Message, state: FSMContext):
    cap = (message.caption or message.document.file_name or "").strip()
    await _save_doc_file_msg(message, state, message.document.file_id, "document", cap)


@router.message(DocsFSM.upload_scan)
async def receive_doc_fallback(message: Message, state: FSMContext):
    data = await state.get_data()
    did = data.get("up_doc_id")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Готово", callback_data=f"doc:fdone:{did}")],
    ]) if did else None
    await message.answer("Отправьте фото или PDF-файл, либо нажмите <b>✅ Готово</b>.", reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("doc:fdone:"))
async def finish_doc_file_upload(cb: CallbackQuery, state: FSMContext):
    did = int(cb.data.split(":")[-1])
    await state.clear()
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await _render_doc_files_screen(doc)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Готово!")


@router.callback_query(F.data.startswith("doc:fall:"))
async def send_all_doc_files_cb(cb: CallbackQuery):
    did = int(cb.data.split(":")[-1])
    doc = await get_doc_deadline_by_id(did)
    if not doc:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    items = await get_doc_files(did)
    if not items:
        await cb.answer("Файлов пока нет.", show_alert=True)
        return
    await cb.answer("Отправляю...")
    photos = [x for x in items if x.get("file_type") == "photo"]
    pdfs = [x for x in items if x.get("file_type") != "photo"]
    failed = 0

    for i in range(0, len(photos), 10):
        batch = photos[i:i + 10]
        try:
            if len(batch) == 1:
                cap = f"📎 <b>{html.escape(doc['title'])}</b>" + (f"\n{html.escape(batch[0]['caption'][:180])}" if batch[0].get("caption") else "")
                await cb.message.answer_photo(batch[0]["file_id"], caption=cap, parse_mode="HTML")
            else:
                media = [
                    InputMediaPhoto(
                        media=p["file_id"],
                        caption=f"📎 <b>{html.escape(doc['title'])}</b>" + (f"\n{html.escape(p['caption'][:180])}" if p.get("caption") else ""),
                        parse_mode="HTML",
                    )
                    for p in batch
                ]
                await cb.message.answer_media_group(media=media)
        except Exception:
            failed += len(batch)

    for d in pdfs:
        try:
            cap = f"📎 <b>{html.escape(doc['title'])}</b>" + (f"\n{html.escape(d['caption'][:180])}" if d.get("caption") else "")
            await cb.message.answer_document(d["file_id"], caption=cap, parse_mode="HTML")
        except Exception:
            failed += 1

    if failed:
        await cb.message.answer(f"⚠️ Не удалось отправить файлов: {failed}.")


@router.callback_query(F.data.startswith("doc:fone:"))
async def send_single_doc_file_cb(cb: CallbackQuery):
    fid = int(cb.data.split(":")[-1])
    f_row = await get_doc_file_by_id(fid)
    if not f_row:
        await cb.answer("Файл не найден.", show_alert=True)
        return
    doc = await get_doc_deadline_by_id(f_row["doc_id"])
    title = doc["title"] if doc else "Документ"
    cap = f"📎 <b>{html.escape(title)}</b>" + (f"\n{html.escape(f_row['caption'][:180])}" if f_row.get("caption") else "")
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить файл", callback_data=f"doc:fdel:{fid}"),
    ]])
    await cb.answer("Отправляю...")
    try:
        if f_row.get("file_type") == "photo":
            await cb.message.answer_photo(f_row["file_id"], caption=cap, reply_markup=kb, parse_mode="HTML")
        else:
            await cb.message.answer_document(f_row["file_id"], caption=cap, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer("⚠️ Не удалось загрузить файл из Telegram.")


@router.callback_query(F.data.startswith("doc:fdel:"))
async def delete_doc_file_cb(cb: CallbackQuery):
    fid = int(cb.data.split(":")[-1])
    deleted = await delete_doc_file(fid)
    if not deleted:
        await cb.answer("Файл уже удалён.", show_alert=True)
        return
    if cb.message.photo or cb.message.document:
        try:
            await cb.message.edit_caption(caption="🗑 Файл удалён.", reply_markup=None)
        except Exception:
            try:
                await cb.message.delete()
            except Exception:
                pass
        await cb.answer("Удалено")
        return
    doc = await get_doc_deadline_by_id(deleted["doc_id"])
    if doc:
        text, kb = await _render_doc_files_screen(doc)
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")
