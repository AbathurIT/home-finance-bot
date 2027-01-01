import calendar
import html
import re
from datetime import date

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, InputMediaPhoto

from config import ALLOWED_USER_IDS
from database import (
    add_warranty,
    get_warranties,
    get_warranty_by_id,
    delete_warranty,
    add_warranty_file,
    get_warranty_files,
    get_warranty_file_by_id,
    delete_warranty_file,
)
from notifier import notify_partner

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))


class WarrantyFSM(StatesGroup):
    add_title = State()
    add_date = State()
    add_months_custom = State()
    add_note = State()
    upload_file = State()


def _add_months(src: date, months: int) -> date:
    total = (src.year * 12 + (src.month - 1)) + int(months)
    ny = total // 12
    nm = (total % 12) + 1
    ld = calendar.monthrange(ny, nm)[1]
    return date(ny, nm, min(src.day, ld))


def _parse_date(raw: str) -> date | None:
    s = (raw or "").strip().lower()
    if s in ("сегодня", "today"):
        return date.today()
    m = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})$", s)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _war_status(w: dict, today: date | None = None) -> tuple[str, str, int]:
    d = today or date.today()
    exp = date.fromisoformat(w["expiry_date"])
    left = (exp - d).days
    if left < 0:
        return "⚫", f"истекла ({abs(left)} дн. назад)", left
    if left == 0:
        return "🔴", "истекает СЕГОДНЯ", left
    if left <= 14:
        return "🟠", f"ост. {left} дн.", left
    if left <= 60:
        return "🟡", f"ост. {left} дн.", left
    return "🟢", f"ост. {left} дн.", left


async def render_warranties_menu() -> tuple[str, InlineKeyboardMarkup]:
    items = await get_warranties(only_active=True)
    today = date.today()
    active_cnt = sum(1 for w in items if date.fromisoformat(w["expiry_date"]) >= today)
    soon_cnt = sum(1 for w in items if 0 <= (date.fromisoformat(w["expiry_date"]) - today).days <= 30)

    lines = [
        "🧾 <b>Гарантии на технику и крупные покупки</b>",
        f"<i>Всего записей: <b>{len(items)}</b> | Действующих: <b>{active_cnt}</b> | Скоро истекают: <b>{soon_cnt}</b></i>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []

    if not items:
        lines.append(
            "Список пуст. Добавьте технику и прикрепите фото чека/талона — за 14 дней до конца гарантии бот напомнит проверить, всё ли исправно."
        )
    else:
        for w in items[:15]:
            ic, st_txt, _ = _war_status(w, today)
            exp_s = date.fromisoformat(w["expiry_date"]).strftime("%d.%m.%Y")
            lines.append(f"{ic} <b>{html.escape(w['title'])}</b> — до <b>{exp_s}</b> <i>({st_txt})</i>")
            rows.append([InlineKeyboardButton(
                text=f"{ic} {w['title'][:24]} (до {exp_s[:5]})",
                callback_data=f"war:v:{w['id']}",
            )])

    rows.append([InlineKeyboardButton(text="➕ Добавить гарантию", callback_data="war:add")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_warranty_card(w: dict) -> tuple[str, InlineKeyboardMarkup]:
    wid = w["id"]
    ic, st_txt, _ = _war_status(w)
    buy_s = date.fromisoformat(w["purchase_date"]).strftime("%d.%m.%Y")
    exp_s = date.fromisoformat(w["expiry_date"]).strftime("%d.%m.%Y")
    files = await get_warranty_files(wid)

    lines = [
        f"{ic} <b>{html.escape(w['title'])}</b>",
        "",
        f"• Куплено: <b>{buy_s}</b>",
        f"• Гарантия: <b>{w['warranty_months']} мес.</b> (до <b>{exp_s}</b> — {st_txt})",
        f"• Чеки / талоны: <b>{len(files)} шт.</b>",
    ]
    if w.get("note"):
        lines.append(f"• Примечание: <i>{html.escape(w['note'])}</i>")

    f_lbl = f"📎 Чеки / талоны ({len(files)})" if files else "📎 Прикрепить чек / PDF"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f_lbl, callback_data=f"war:flist:{wid}")],
        [
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"war:del:{wid}"),
            InlineKeyboardButton(text="◀️ Все гарантии", callback_data="war:menu"),
        ],
    ])
    return "\n".join(lines), kb


@router.message(Command("warranty", "warranties"))
async def cmd_warranties(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_warranties_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^гарантии$"))
async def open_warranties_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_warranties_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "war:menu")
async def warranties_menu_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_warranties_menu()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("war:v:"))
async def warranty_view_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    w = await get_warranty_by_id(int(cb.data.split(":")[-1]))
    if not w:
        await cb.answer("Запись не найдена.", show_alert=True)
        return
    text, kb = await render_warranty_card(w)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= ДОБАВЛЕНИЕ ГАРАНТИИ =================

@router.callback_query(F.data == "war:add")
async def warranty_add_start_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(WarrantyFSM.add_title)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="war:menu")]])
    await cb.message.edit_text(
        "➕ <b>Новая гарантия на технику</b>\n\nВведите название (например: <i>«Посудомойка Bosch»</i> или <i>«Пылесос Dyson»</i>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(WarrantyFSM.add_title)
async def warranty_add_title_msg(message: Message, state: FSMContext):
    title = (message.text or "").strip()[:90]
    if not title:
        await message.answer("Введите название:")
        return
    await state.update_data(war_title=title)
    await state.set_state(WarrantyFSM.add_date)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📅 Сегодня", callback_data="war:dtoday")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="war:menu")],
    ])
    await message.answer(
        f"🧾 <b>{html.escape(title)}</b>\n\nУкажите дату покупки (<code>ДД.ММ.ГГГГ</code>) или нажмите «Сегодня»:",
        reply_markup=kb,
        parse_mode="HTML",
    )


def _months_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="6 мес.", callback_data="war:mon:6"),
            InlineKeyboardButton(text="1 год", callback_data="war:mon:12"),
            InlineKeyboardButton(text="2 года", callback_data="war:mon:24"),
            InlineKeyboardButton(text="3 года", callback_data="war:mon:36"),
        ],
        [InlineKeyboardButton(text="✏️ Свой срок (в мес.)", callback_data="war:mon:cust")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="war:menu")],
    ])


@router.callback_query(WarrantyFSM.add_date, F.data == "war:dtoday")
async def warranty_pick_today_cb(cb: CallbackQuery, state: FSMContext):
    d = date.today()
    await state.update_data(war_date=d.isoformat())
    await cb.message.edit_text(
        f"Дата покупки: <b>{d.strftime('%d.%m.%Y')}</b>\n\n⏱ Выберите срок гарантии:",
        reply_markup=_months_kb(),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(WarrantyFSM.add_date)
async def warranty_input_date_msg(message: Message, state: FSMContext):
    d = _parse_date(message.text or "")
    if not d:
        await message.answer("Введите дату в формате <code>ДД.ММ.ГГГГ</code> (например <code>15.11.2026</code>):", parse_mode="HTML")
        return
    await state.update_data(war_date=d.isoformat())
    await message.answer(
        f"Дата покупки: <b>{d.strftime('%d.%m.%Y')}</b>\n\n⏱ Выберите срок гарантии:",
        reply_markup=_months_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("war:mon:"))
async def warranty_pick_months_cb(cb: CallbackQuery, state: FSMContext):
    val = cb.data.split(":")[-1]
    if val == "cust":
        await state.set_state(WarrantyFSM.add_months_custom)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="war:menu")]])
        await cb.message.edit_text("⏱ Введите срок гарантии в месяцах (например: <code>18</code> или <code>60</code>):", reply_markup=kb, parse_mode="HTML")
        await cb.answer()
        return
    await state.update_data(war_months=int(val))
    await state.set_state(WarrantyFSM.add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="war:skipnote")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="war:menu")],
    ])
    await cb.message.edit_text(
        "💬 Укажите магазин, серийный номер или заметку (либо нажмите «Пропустить»):",
        reply_markup=kb,
    )
    await cb.answer()


@router.message(WarrantyFSM.add_months_custom)
async def warranty_input_months_msg(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 240):
        await message.answer("Введите число месяцев от 1 до 240:")
        return
    await state.update_data(war_months=int(raw))
    await state.set_state(WarrantyFSM.add_note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="war:skipnote")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="war:menu")],
    ])
    await message.answer("💬 Укажите магазин / заметку (либо нажмите «Пропустить»):", reply_markup=kb)


async def _finalize_warranty(target: Message | CallbackQuery, state: FSMContext, bot: Bot, note: str):
    data = await state.get_data()
    await state.clear()
    buy_dt = date.fromisoformat(data["war_date"])
    months = int(data["war_months"])
    exp_dt = _add_months(buy_dt, months)

    wid = await add_warranty(
        title=data["war_title"],
        purchase_date=buy_dt.isoformat(),
        warranty_months=months,
        expiry_date=exp_dt.isoformat(),
        store="",
        note=note,
        created_by=target.from_user.id,
    )
    w = await get_warranty_by_id(wid)
    text, kb = await render_warranty_card(w)
    header = "✅ <b>Гарантия сохранена!</b> <i>(Можно сразу прикрепить фото чека кнопкой «📎» ниже)</i>\n\n"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(header + text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(header + text, reply_markup=kb, parse_mode="HTML")
    await notify_partner(
        bot,
        target.from_user.id,
        f"🧾 <b>Новая гарантия:</b> {html.escape(w['title'])} (до <b>{exp_dt.strftime('%d.%m.%Y')}</b>)",
    )


@router.callback_query(WarrantyFSM.add_note, F.data == "war:skipnote")
async def warranty_skip_note_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await _finalize_warranty(cb, state, bot, "")
    await cb.answer("Сохранено!")


@router.message(WarrantyFSM.add_note)
async def warranty_input_note_msg(message: Message, state: FSMContext, bot: Bot):
    await _finalize_warranty(message, state, bot, (message.text or "").strip())


@router.callback_query(F.data.startswith("war:del:"))
async def warranty_del_confirm(cb: CallbackQuery):
    wid = int(cb.data.split(":")[-1])
    w = await get_warranty_by_id(wid)
    if not w:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"war:delok:{wid}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"war:v:{wid}"),
    ]])
    await cb.message.edit_text(f"Удалить гарантию «<b>{html.escape(w['title'])}</b>»?", reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("war:delok:"))
async def warranty_del_execute(cb: CallbackQuery):
    deleted = await delete_warranty(int(cb.data.split(":")[-1]))
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_warranties_menu()
    await cb.message.edit_text(f"🗑 Удалено: <s>{html.escape(deleted['title'])}</s>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")


# ================= ФОТО ЧЕКОВ И ГАРАНТИЙНЫХ ТАЛОНОВ =================

async def _render_war_files(w: dict) -> tuple[str, InlineKeyboardMarkup]:
    wid = w["id"]
    files = await get_warranty_files(wid)
    lines = [f"📎 <b>Чеки и талоны: {html.escape(w['title'])}</b>", ""]
    rows: list[list[InlineKeyboardButton]] = []
    if not files:
        lines.append("Файлов пока нет — загрузите фото чека или PDF-талон.")
    else:
        for idx, f_it in enumerate(files, start=1):
            t_s = "[PDF]" if f_it["file_type"] == "document" else "[фото]"
            cap = f" — <i>{html.escape(f_it['caption'][:40])}</i>" if f_it.get("caption") else ""
            lines.append(f"{idx}. 📎 {t_s}{cap}")
        rows.append([InlineKeyboardButton(text=f"👁 Показать все ({len(files)})", callback_data=f"war:fall:{wid}")])
        for idx, f_it in enumerate(files[:10], start=1):
            lbl = (f_it.get("caption") or ("PDF" if f_it["file_type"] == "document" else "Фото"))[:20]
            rows.append([
                InlineKeyboardButton(text=f"👁 {idx}. {lbl}", callback_data=f"war:fone:{f_it['id']}"),
                InlineKeyboardButton(text="🗑", callback_data=f"war:fdel:{f_it['id']}"),
            ])
    rows.append([InlineKeyboardButton(text="➕ Загрузить фото / PDF", callback_data=f"war:fadd:{wid}")])
    rows.append([InlineKeyboardButton(text="◀️ К карточке", callback_data=f"war:v:{wid}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("war:flist:"))
async def war_files_list_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    w = await get_warranty_by_id(int(cb.data.split(":")[-1]))
    if not w:
        await cb.answer("Не найдено.", show_alert=True)
        return
    text, kb = await _render_war_files(w)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("war:fadd:"))
async def war_files_add_start(cb: CallbackQuery, state: FSMContext):
    wid = int(cb.data.split(":")[-1])
    await state.set_state(WarrantyFSM.upload_file)
    await state.update_data(war_up_id=wid, war_up_cnt=0)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Готово", callback_data=f"war:fdone:{wid}")]])
    await cb.message.edit_text("📎 Отправьте фото чека/талона или PDF-файл, затем нажмите <b>✅ Готово</b>:", reply_markup=kb, parse_mode="HTML")
    await cb.answer()


async def _save_war_file(message: Message, state: FSMContext, file_id: str, file_type: str, caption: str):
    data = await state.get_data()
    wid = data.get("war_up_id")
    if not wid:
        await state.clear()
        return
    await add_warranty_file(wid, file_id, file_type, caption, message.from_user.id)
    cnt = int(data.get("war_up_cnt", 0)) + 1
    await state.update_data(war_up_cnt=cnt)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Готово", callback_data=f"war:fdone:{wid}")]])
    await message.answer(f"📎 Сохранено (файлов: <b>{cnt}</b>). Отправьте ещё или нажмите <b>✅ Готово</b>.", reply_markup=kb, parse_mode="HTML")


@router.message(WarrantyFSM.upload_file, F.photo)
async def war_recv_photo(message: Message, state: FSMContext):
    await _save_war_file(message, state, message.photo[-1].file_id, "photo", (message.caption or "").strip())


@router.message(WarrantyFSM.upload_file, F.document)
async def war_recv_doc(message: Message, state: FSMContext):
    cap = (message.caption or message.document.file_name or "").strip()
    await _save_war_file(message, state, message.document.file_id, "document", cap)


@router.callback_query(F.data.startswith("war:fdone:"))
async def war_files_done_cb(cb: CallbackQuery, state: FSMContext):
    wid = int(cb.data.split(":")[-1])
    await state.clear()
    w = await get_warranty_by_id(wid)
    if w:
        text, kb = await _render_war_files(w)
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Готово!")


@router.callback_query(F.data.startswith("war:fall:"))
async def war_files_send_all(cb: CallbackQuery):
    wid = int(cb.data.split(":")[-1])
    w = await get_warranty_by_id(wid)
    files = await get_warranty_files(wid)
    if not w or not files:
        await cb.answer("Файлов нет.", show_alert=True)
        return
    await cb.answer("Отправляю...")
    photos = [x for x in files if x["file_type"] == "photo"]
    pdfs = [x for x in files if x["file_type"] != "photo"]
    for i in range(0, len(photos), 10):
        batch = photos[i:i + 10]
        if len(batch) == 1:
            await cb.message.answer_photo(batch[0]["file_id"], caption=f"📎 <b>{html.escape(w['title'])}</b>", parse_mode="HTML")
        else:
            media = [InputMediaPhoto(media=p["file_id"], caption=f"📎 <b>{html.escape(w['title'])}</b>" if idx == 0 else None, parse_mode="HTML") for idx, p in enumerate(batch)]
            await cb.message.answer_media_group(media=media)
    for d in pdfs:
        await cb.message.answer_document(d["file_id"], caption=f"📎 <b>{html.escape(w['title'])}</b>", parse_mode="HTML")


@router.callback_query(F.data.startswith("war:fone:"))
async def war_files_send_one(cb: CallbackQuery):
    f_row = await get_warranty_file_by_id(int(cb.data.split(":")[-1]))
    if not f_row:
        await cb.answer("Файл не найден.", show_alert=True)
        return
    await cb.answer("Отправляю...")
    if f_row["file_type"] == "photo":
        await cb.message.answer_photo(f_row["file_id"], caption=html.escape(f_row.get("caption") or ""))
    else:
        await cb.message.answer_document(f_row["file_id"], caption=html.escape(f_row.get("caption") or ""))


@router.callback_query(F.data.startswith("war:fdel:"))
async def war_files_del_cb(cb: CallbackQuery):
    deleted = await delete_warranty_file(int(cb.data.split(":")[-1]))
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    w = await get_warranty_by_id(deleted["warranty_id"])
    if w:
        text, kb = await _render_war_files(w)
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")
