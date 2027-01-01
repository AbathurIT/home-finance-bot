import html
import re
from datetime import datetime

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, FAMILY_PROFILES
from database import (
    add_home_info,
    get_home_info_list,
    get_home_info_by_id,
    update_home_info_content,
    delete_home_info,
    get_family_size,
    upsert_family_size_field,
)
from notifier import notify_partner

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

INFO_CATS = [
    ("home", "🏠", "Дом и ЖКХ"),
    ("tech", "🔌", "Техника и расходники"),
    ("contacts", "📞", "Контакты"),
    ("other", "🔐", "Коды и прочее"),
]
INFO_CAT_META = {k: (ic, lbl) for k, ic, lbl in INFO_CATS}

SIZE_FIELDS = {
    "height": ("📏 Рост", "например: 112 см"),
    "foot_cm": ("🦶 Стопа (см)", "например: 17.5 см"),
    "clothes": ("👕 Одежда", "например: 110–116 или M"),
    "shoes": ("👟 Обувь", "например: 28 или 42"),
    "note": ("💬 Заметка", "например: узкая стопа, любит оверсайз"),
}


class HomeInfoFSM(StatesGroup):
    add_title = State()
    add_content = State()
    edit_content = State()
    search_query = State()
    edit_size_val = State()


def _person_profiles() -> list[tuple[str, str]]:
    persons = [(n, ic) for n, ic in FAMILY_PROFILES if n.strip().lower() not in ("общее", "семья", "все")]
    return persons or FAMILY_PROFILES


def _fmt_dt(iso_s: str | None) -> str:
    if not iso_s:
        return "не указана"
    try:
        return datetime.fromisoformat(iso_s).strftime("%d.%m.%Y")
    except Exception:
        return str(iso_s)[:10]


# ================= ПАСПОРТ ДОМА =================

async def render_home_info_menu() -> tuple[str, InlineKeyboardMarkup]:
    all_items = await get_home_info_list()
    counts = {k: 0 for k, _, _ in INFO_CATS}
    for it in all_items:
        c = it.get("category") or "home"
        counts[c] = counts.get(c, 0) + 1

    lines = [
        "📌 <b>Паспорт дома и размеры семьи</b>",
        "",
        f"• Записей в шпаргалке: <b>{len(all_items)}</b>",
        "",
        "<i>Храните здесь лицевые счета, договор интернета, модели фильтров и лампочек, контакты мастеров и размеры семьи.</i>",
        "",
        "<i>Быстро в чат:</i>",
        "• <code>инфо интернет</code> — мгновенный поиск",
        "• <code>инфо+ Фильтр воды: Аквафор K3-K2-K7</code>",
        "• <code>размеры</code> — карточка размеров семьи",
    ]

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"🏠 Дом/ЖКХ ({counts['home']})", callback_data="hinf:cat:home"),
            InlineKeyboardButton(text=f"🔌 Техника ({counts['tech']})", callback_data="hinf:cat:tech"),
        ],
        [
            InlineKeyboardButton(text=f"📞 Контакты ({counts['contacts']})", callback_data="hinf:cat:contacts"),
            InlineKeyboardButton(text=f"🔐 Коды ({counts['other']})", callback_data="hinf:cat:other"),
        ],
        [
            InlineKeyboardButton(text="➕ Добавить запись", callback_data="hinf:add"),
            InlineKeyboardButton(text="🔎 Поиск", callback_data="hinf:find"),
        ],
        [InlineKeyboardButton(text="👕 Размеры семьи", callback_data="hinf:sizes")],
    ])
    return "\n".join(lines), kb


async def render_info_category(cat_key: str) -> tuple[str, InlineKeyboardMarkup]:
    ic, lbl = INFO_CAT_META.get(cat_key, ("📌", "Все записи"))
    items = await get_home_info_list(category=cat_key)
    lines = [f"{ic} <b>{html.escape(lbl)}</b> ({len(items)} шт.)", ""]
    rows: list[list[InlineKeyboardButton]] = []

    if not items:
        lines.append("В этом разделе пока нет записей.")
    else:
        for it in items[:20]:
            preview = it["content"].splitlines()[0][:40]
            lines.append(f"• <b>{html.escape(it['title'])}</b> — <i>{html.escape(preview)}</i>")
            rows.append([InlineKeyboardButton(
                text=f"📌 {it['title'][:28]}",
                callback_data=f"hinf:v:{it['id']}",
            )])

    rows.append([
        InlineKeyboardButton(text="➕ Добавить сюда", callback_data=f"hinf:addc:{cat_key}"),
        InlineKeyboardButton(text="◀️ Паспорт дома", callback_data="hinf:menu"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_info_card(item: dict) -> tuple[str, InlineKeyboardMarkup]:
    ic, lbl = INFO_CAT_META.get(item.get("category") or "home", ("📌", "Запись"))
    text = (
        f"{ic} <b>{html.escape(item['title'])}</b>\n"
        f"<i>Раздел: {html.escape(lbl)} · обновл. {_fmt_dt(item.get('updated_at'))}</i>\n\n"
        f"{html.escape(item['content'])}"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✏️ Изменить текст", callback_data=f"hinf:edit:{item['id']}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"hinf:del:{item['id']}"),
        ],
        [
            InlineKeyboardButton(text="◀️ К разделу", callback_data=f"hinf:cat:{item.get('category') or 'home'}"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="hinf:menu"),
        ],
    ])
    return text, kb


# ================= РАЗМЕРЫ СЕМЬИ =================

async def render_sizes_menu() -> tuple[str, InlineKeyboardMarkup]:
    profiles = _person_profiles()
    lines = ["👕 <b>Размеры семьи</b>", ""]
    rows: list[list[InlineKeyboardButton]] = []

    for idx, (name, icon) in enumerate(profiles):
        rec = await get_family_size(name)
        if rec and any(rec.get(k) for k in ("height", "foot_cm", "clothes", "shoes")):
            parts = []
            if rec.get("height"):
                parts.append(f"рост {rec['height']}")
            if rec.get("clothes"):
                parts.append(f"од. {rec['clothes']}")
            if rec.get("shoes"):
                parts.append(f"об. {rec['shoes']}")
            if rec.get("foot_cm"):
                parts.append(f"стопа {rec['foot_cm']}")
            lines.append(f"{icon} <b>{html.escape(name)}</b>: {', '.join(html.escape(p) for p in parts)} <i>({_fmt_dt(rec.get('updated_at'))})</i>")
        else:
            lines.append(f"{icon} <b>{html.escape(name)}</b>: <i>не заполнено</i>")

        rows.append([InlineKeyboardButton(text=f"{icon} {name}", callback_data=f"hinf:sz:{idx}")])

    rows.append([InlineKeyboardButton(text="◀️ Паспорт дома", callback_data="hinf:menu")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_person_size_card(idx: int) -> tuple[str, InlineKeyboardMarkup]:
    profiles = _person_profiles()
    name, icon = profiles[idx]
    rec = await get_family_size(name) or {}
    rem_days = int(rec.get("remind_days") or 0)
    rem_s = f"раз в {rem_days} дн. 🔔" if rem_days > 0 else "выкл."

    lines = [
        f"{icon} <b>Размеры: {html.escape(name)}</b>",
        f"<i>Обновлено: {_fmt_dt(rec.get('updated_at'))}</i>",
        "",
        f"• 📏 Рост: <b>{html.escape(rec.get('height') or '—')}</b>",
        f"• 🦶 Стопа: <b>{html.escape(rec.get('foot_cm') or '—')}</b>",
        f"• 👕 Одежда: <b>{html.escape(rec.get('clothes') or '—')}</b>",
        f"• 👟 Обувь: <b>{html.escape(rec.get('shoes') or '—')}</b>",
        f"• ⏰ Напоминание обновить: <b>{rem_s}</b>",
    ]
    if rec.get("note"):
        lines.append(f"• 💬 Заметка: <i>{html.escape(rec['note'])}</i>")

    rem_btn_text = "🔕 Выкл. напоминание" if rem_days > 0 else "🔔 Напоминать раз в 90 дн."
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📏 Рост", callback_data=f"hinf:szf:{idx}:height"),
            InlineKeyboardButton(text="🦶 Стопа", callback_data=f"hinf:szf:{idx}:foot_cm"),
        ],
        [
            InlineKeyboardButton(text="👕 Одежда", callback_data=f"hinf:szf:{idx}:clothes"),
            InlineKeyboardButton(text="👟 Обувь", callback_data=f"hinf:szf:{idx}:shoes"),
        ],
        [
            InlineKeyboardButton(text="💬 Заметка", callback_data=f"hinf:szf:{idx}:note"),
            InlineKeyboardButton(text=rem_btn_text, callback_data=f"hinf:szr:{idx}"),
        ],
        [InlineKeyboardButton(text="◀️ Все размеры", callback_data="hinf:sizes")],
    ])
    return "\n".join(lines), kb


# ================= ВХОД И БЫСТРЫЕ КОМАНДЫ =================

@router.message(Command("home", "info"))
async def cmd_home_info(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_home_info_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(Command("sizes"))
async def cmd_sizes(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_sizes_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^паспорт\s+дома$"))
async def open_home_info_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_home_info_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^размеры(?:\s+(.+))?$"))
async def open_sizes_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^размеры(?:\s+(.+))?$", message.text.strip())
    q = (m.group(1) or "").strip().lower() if m else ""
    if q:
        profiles = _person_profiles()
        for idx, (name, _) in enumerate(profiles):
            if q in name.lower():
                text, kb = await render_person_size_card(idx)
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
                return
    text, kb = await render_sizes_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^инфо\+\s+(.+)$"))
async def quick_add_home_info_text(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^инфо\+\s+(.+)$", message.text.strip(), flags=re.S)
    if not m:
        return
    body = m.group(1).strip()
    if ":" in body:
        title, content = body.split(":", 1)
    elif "—" in body:
        title, content = body.split("—", 1)
    else:
        await message.answer(
            "Разделите название и текст двоеточием:\n<code>инфо+ Интернет: договор 123456, Ростелеком</code>",
            parse_mode="HTML",
        )
        return

    title, content = title.strip(), content.strip()
    if not title or not content:
        await message.answer("Укажите и название, и текст после двоеточия.")
        return

    iid = await add_home_info("home", title, content, message.from_user.id)
    item = await get_home_info_by_id(iid)
    text, kb = await render_info_card(item)
    await message.answer("✅ <b>Сохранено в «Паспорт дома»!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await notify_partner(bot, message.from_user.id, f"📌 <b>Паспорт дома ({html.escape(title)}):</b>\n{html.escape(content[:200])}")


@router.message(F.text.regexp(r"(?i)^инфо\s+(.+)$"))
async def quick_search_home_info(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^инфо\s+(.+)$", message.text.strip())
    if not m:
        return
    q = m.group(1).strip()
    items = await get_home_info_list(search=q)
    if not items:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить запись", callback_data="hinf:add")],
            [InlineKeyboardButton(text="🏠 Паспорт дома", callback_data="hinf:menu")],
        ])
        await message.answer(f"🔎 По запросу «<b>{html.escape(q)}</b>» в Паспорте дома ничего не найдено.", reply_markup=kb, parse_mode="HTML")
        return

    if len(items) == 1:
        text, kb = await render_info_card(items[0])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    lines = [f"🔎 <b>Найдено в Паспорте дома («{html.escape(q)}»):</b>", ""]
    rows = []
    for it in items[:10]:
        ic = INFO_CAT_META.get(it.get("category") or "home", ("📌", ""))[0]
        lines.append(f"• {ic} <b>{html.escape(it['title'])}</b> — {html.escape(it['content'][:55])}")
        rows.append([InlineKeyboardButton(text=f"{ic} {it['title'][:28]}", callback_data=f"hinf:v:{it['id']}")])
    rows.append([InlineKeyboardButton(text="🏠 Паспорт дома", callback_data="hinf:menu")])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")


# ================= CALLBACK-ОБРАБОТЧИКИ =================

@router.callback_query(F.data == "hinf:menu")
async def home_info_menu_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_home_info_menu()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("hinf:cat:"))
async def home_info_cat_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    cat_key = cb.data.split(":")[-1]
    text, kb = await render_info_category(cat_key)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("hinf:v:"))
async def home_info_view_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    item = await get_home_info_by_id(int(cb.data.split(":")[-1]))
    if not item:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_info_card(item)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "hinf:add")
async def home_info_add_pick_cat(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = []
    for i in range(0, len(INFO_CATS), 2):
        rows.append([
            InlineKeyboardButton(text=f"{ic} {lbl}", callback_data=f"hinf:addc:{k}")
            for k, ic, lbl in INFO_CATS[i:i + 2]
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="hinf:menu")])
    await cb.message.edit_text("➕ Выберите раздел для новой записи:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("hinf:addc:"))
async def home_info_add_title_prompt(cb: CallbackQuery, state: FSMContext):
    cat_key = cb.data.split(":")[-1]
    await state.set_state(HomeInfoFSM.add_title)
    await state.update_data(hinf_cat=cat_key)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="hinf:menu")]])
    await cb.message.edit_text(
        f"Раздел: <b>{INFO_CAT_META.get(cat_key, ('📌', 'Дом'))[1]}</b>\n\n"
        "✏️ Введите название (например: <i>«Лицевой счёт ЖКХ»</i>, <i>«Картридж фильтра»</i>, <i>«Педиатр»</i>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(HomeInfoFSM.add_title)
async def home_info_add_title_msg(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title:
        await message.answer("Введите название:")
        return
    await state.update_data(hinf_title=title[:80])
    await state.set_state(HomeInfoFSM.add_content)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="hinf:menu")]])
    await message.answer(
        f"📌 <b>{html.escape(title)}</b>\n\nВведите данные / заметку (номер, модель, телефон, адрес):",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(HomeInfoFSM.add_content)
async def home_info_add_content_msg(message: Message, state: FSMContext):
    content = (message.text or "").strip()
    if not content:
        await message.answer("Введите текст записи:")
        return
    data = await state.get_data()
    await state.clear()
    iid = await add_home_info(data.get("hinf_cat") or "home", data["hinf_title"], content, message.from_user.id)
    item = await get_home_info_by_id(iid)
    text, kb = await render_info_card(item)
    await message.answer("✅ <b>Сохранено!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("hinf:edit:"))
async def home_info_edit_prompt(cb: CallbackQuery, state: FSMContext):
    iid = int(cb.data.split(":")[-1])
    item = await get_home_info_by_id(iid)
    if not item:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    await state.set_state(HomeInfoFSM.edit_content)
    await state.update_data(hinf_edit_id=iid)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"hinf:v:{iid}")]])
    await cb.message.edit_text(
        f"✏️ <b>{html.escape(item['title'])}</b>\n\nВведите новый текст:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(HomeInfoFSM.edit_content)
async def home_info_edit_save(message: Message, state: FSMContext):
    content = (message.text or "").strip()
    if not content:
        await message.answer("Введите текст:")
        return
    data = await state.get_data()
    iid = data.get("hinf_edit_id")
    await state.clear()
    updated = await update_home_info_content(iid, content)
    if not updated:
        await message.answer("Запись не найдена.")
        return
    text, kb = await render_info_card(updated)
    await message.answer("✅ Обновлено:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("hinf:del:"))
async def home_info_del_cb(cb: CallbackQuery):
    deleted = await delete_home_info(int(cb.data.split(":")[-1]))
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_info_category(deleted.get("category") or "home")
    await cb.message.edit_text(f"🗑 Удалено: <s>{html.escape(deleted['title'])}</s>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")


@router.callback_query(F.data == "hinf:find")
async def home_info_find_prompt(cb: CallbackQuery, state: FSMContext):
    await state.set_state(HomeInfoFSM.search_query)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="hinf:menu")]])
    await cb.message.edit_text("🔎 Введите слово для поиска по Паспорту дома:", reply_markup=kb)
    await cb.answer()


@router.message(HomeInfoFSM.search_query)
async def home_info_find_msg(message: Message, state: FSMContext):
    q = (message.text or "").strip()
    await state.clear()
    items = await get_home_info_list(search=q)
    if not items:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Паспорт дома", callback_data="hinf:menu")]])
        await message.answer(f"Ничего не найдено по «{html.escape(q)}».", reply_markup=kb)
        return
    if len(items) == 1:
        text, kb = await render_info_card(items[0])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return
    rows = [[InlineKeyboardButton(text=f"📌 {it['title'][:28]}", callback_data=f"hinf:v:{it['id']}")] for it in items[:10]]
    rows.append([InlineKeyboardButton(text="🏠 Паспорт дома", callback_data="hinf:menu")])
    await message.answer(f"🔎 Найдено ({len(items)}):", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


# --- Размеры семьи callbacks ---

@router.callback_query(F.data == "hinf:sizes")
async def sizes_menu_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_sizes_menu()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("hinf:sz:"))
async def size_person_card_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    idx = int(cb.data.split(":")[-1])
    text, kb = await render_person_size_card(idx)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("hinf:szf:"))
async def size_field_prompt_cb(cb: CallbackQuery, state: FSMContext):
    _, _, idx_s, field = cb.data.split(":")
    idx = int(idx_s)
    name, icon = _person_profiles()[idx]
    lbl, example = SIZE_FIELDS[field]
    await state.set_state(HomeInfoFSM.edit_size_val)
    await state.update_data(sz_idx=idx, sz_profile=name, sz_field=field)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"hinf:sz:{idx}")]])
    await cb.message.edit_text(
        f"{icon} <b>{html.escape(name)} — {lbl}</b>\n\nВведите значение ({example}):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(HomeInfoFSM.edit_size_val)
async def size_field_save_msg(message: Message, state: FSMContext):
    data = await state.get_data()
    idx = int(data["sz_idx"])
    profile = data["sz_profile"]
    field = data["sz_field"]
    await state.clear()
    await upsert_family_size_field(profile, field, (message.text or "").strip())
    text, kb = await render_person_size_card(idx)
    await message.answer("✅ Сохранено:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("hinf:szr:"))
async def size_toggle_remind_cb(cb: CallbackQuery):
    idx = int(cb.data.split(":")[-1])
    name, _ = _person_profiles()[idx]
    rec = await get_family_size(name) or {}
    new_days = 0 if int(rec.get("remind_days") or 0) > 0 else 90
    await upsert_family_size_field(name, "remind_days", new_days)
    text, kb = await render_person_size_card(idx)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Напоминание раз в 90 дн. включено!" if new_days else "Напоминание выключено")
