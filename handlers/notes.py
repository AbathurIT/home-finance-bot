import asyncio
import html
import logging
import re
from datetime import datetime

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, USERS
from database import (
    add_calendar_note,
    delete_note_by_gcal_id,
    add_todo_note,
    get_active_todo_notes,
    complete_todo_note,
    delete_todo_note,
)
from date_parser import parse_freeform_event, format_date_with_wd
from gcal import gcal_client
from notifier import notify_partner

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))


class NotesFSM(StatesGroup):
    todo_title = State()
    todo_audience = State()
    cal_input = State()
    cal_confirm = State()


def cancel_btn() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="note:cancel")]


async def render_notes_menu(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    active_todos = await get_active_todo_notes(for_user_id=user_id)
    todo_cnt = len(active_todos)
    list_label = f"📋 Активные заметки ({todo_cnt})" if todo_cnt else "📋 Активные заметки"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📌 Заметка (без даты)", callback_data="note:todo:add")],
        [InlineKeyboardButton(text="📅 Событие в календарь", callback_data="note:cal:add")],
        [InlineKeyboardButton(text=list_label, callback_data="note:todo:list")],
        [InlineKeyboardButton(text="🗓 События в календаре", callback_data="note:cal:list")],
        [InlineKeyboardButton(text="📑 Документы и сроки", callback_data="doc:menu")],
        [InlineKeyboardButton(text="🎂 Дни рождения", callback_data="bd:menu")],
        [
            InlineKeyboardButton(text="📌 Паспорт дома", callback_data="hinf:menu"),
            InlineKeyboardButton(text="🔧 Бытовое ТО", callback_data="hto:menu"),
        ],
        [
            InlineKeyboardButton(text="🧳 Чек-листы", callback_data="chk:menu"),
            InlineKeyboardButton(text="🧾 Гарантии", callback_data="war:menu"),
        ],
    ])
    text = (
        "📝 <b>Заметки и семейный календарь</b>\n\n"
        "• <b>Заметка (без даты)</b> — задача без срока, напоминает каждый день в 10:00, пока не отметите ✅\n"
        "• <b>Событие в календарь</b> — пишете дату и время в свободной форме, бот сам всё разберёт и запишет в семейный Google Календарь\n\n"
        "<i>Быстрый ввод в чат:</i>\n"
        "• <code>заметка купить лампочки</code>\n"
        "• <code>напомни 25 декабря в 14:30 врач</code>"
    )
    return text, kb


@router.callback_query(F.data == "note:cancel")
async def cancel_note_flow(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Действие с заметкой отменено.")
    await cb.answer()


@router.message(Command("notes"))
@router.message(F.text == "📝 Заметки")
async def open_notes_menu(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_notes_menu(message.from_user.id)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "note:menu")
async def back_to_notes_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_notes_menu(cb.from_user.id)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= 1. ЗАМЕТКА БЕЗ ДАТЫ (ЕЖЕДНЕВНОЕ НАПОМИНАНИЕ) =================

@router.callback_query(F.data == "note:todo:add")
async def todo_add_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(NotesFSM.todo_title)
    await cb.message.edit_text(
        "📌 <b>Новая заметка без даты</b>\n\n"
        "Напишите, что нужно сделать (например: <i>«Починить кран»</i>, <i>«Разобрать шкаф»</i>, <i>«Заменить фильтр»</i>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(NotesFSM.todo_title)
async def todo_input_title(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title:
        await message.answer("Введите текст заметки:")
        return
    await state.update_data(todo_title=title)
    await state.set_state(NotesFSM.todo_audience)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="👤 Только мне", callback_data="todo:who:me"),
            InlineKeyboardButton(text="👨‍👩‍👧 Обоим (семье)", callback_data="todo:who:both"),
        ],
        cancel_btn(),
    ])
    await message.answer(
        f"📌 Заметка: <b>{html.escape(title)}</b>\n\n"
        "🔔 Кому присылать ежедневное напоминание (в 10:00), пока задача не выполнена?",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(NotesFSM.todo_audience, F.data.startswith("todo:who:"))
async def todo_save_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    notify_both = cb.data.split(":")[-1] == "both"
    data = await state.get_data()
    title = data.get("todo_title", "").strip()
    await state.clear()

    if not title:
        await cb.answer("Текст заметки пуст.", show_alert=True)
        return

    note_id = await add_todo_note(title, cb.from_user.id, notify_both)
    who_disp = "Обоим (семье)" if notify_both else "Только мне"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Выполнено", callback_data=f"todo:done:{note_id}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"todo:del:{note_id}"),
        ],
        [InlineKeyboardButton(text="📋 Все заметки", callback_data="note:todo:list")],
    ])
    await cb.message.edit_text(
        f"✅ <b>Заметка без срока сохранена!</b>\n\n"
        f"• Задача: <b>{html.escape(title)}</b>\n"
        f"• Напоминание: {who_disp}\n"
        f"• Режим: каждый день в 10:00 (начиная с завтра), пока не нажмёте <b>✅ Выполнено</b>.",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Заметка сохранена!")

    if notify_both:
        await notify_partner(
            bot,
            cb.from_user.id,
            f"📌 <b>Новая общая заметка (без срока)</b>\n"
            f"• Задача: <b>{html.escape(title)}</b>\n"
            f"<i>Бот будет напоминать обоим каждый день в 10:00, пока кто-то не отметит выполнение.</i>",
        )


@router.callback_query(F.data == "note:todo:list")
async def todo_list_cb(cb: CallbackQuery):
    notes = await get_active_todo_notes(for_user_id=cb.from_user.id)
    if not notes:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📌 Новая заметка (без даты)", callback_data="note:todo:add")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="note:menu")],
        ])
        await cb.message.edit_text(
            "📋 Активных заметок без даты сейчас нет — всё выполнено!",
            reply_markup=kb,
        )
        await cb.answer()
        return

    lines = ["📋 <b>Активные заметки (напоминают каждый день в 10:00):</b>", ""]
    buttons = []
    for idx, n in enumerate(notes[:15], start=1):
        badge = "👨‍👩‍👧" if n["notify_both"] else "👤"
        lines.append(f"{idx}. {badge} <b>{html.escape(n['title'])}</b>")
        short = n["title"][:22] + ("…" if len(n["title"]) > 22 else "")
        buttons.append([
            InlineKeyboardButton(text=f"✅ {idx}. {short}", callback_data=f"todo:done:{n['id']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"todo:del:{n['id']}"),
        ])

    buttons.append([
        InlineKeyboardButton(text="➕ Новая заметка", callback_data="note:todo:add"),
        InlineKeyboardButton(text="◀️ Назад", callback_data="note:menu"),
    ])
    await cb.message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("todo:done:"))
async def todo_mark_done_cb(cb: CallbackQuery, bot: Bot):
    note_id = int(cb.data.split(":")[-1])
    done_note = await complete_todo_note(note_id, cb.from_user.id)
    if not done_note:
        await cb.answer("Эта задача уже выполнена или удалена.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    who_name = USERS.get(cb.from_user.id, "Семья")
    safe_title = html.escape(done_note["title"])
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Активные заметки", callback_data="note:todo:list")],
    ])
    await cb.message.edit_text(
        f"✅ <b>Выполнено</b> ({who_name}):\n<s>{safe_title}</s>\n\n<i>Ежедневные напоминания остановлены.</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Отмечено как выполнено!")

    if done_note["notify_both"]:
        await notify_partner(
            bot,
            cb.from_user.id,
            f"✅ <b>Общая заметка выполнена!</b>\n• <s>{safe_title}</s>\n• Отметил(а): {who_name}",
        )


@router.callback_query(F.data.startswith("todo:del:"))
async def todo_delete_cb(cb: CallbackQuery, bot: Bot):
    note_id = int(cb.data.split(":")[-1])
    deleted = await delete_todo_note(note_id)
    if not deleted:
        await cb.answer("Заметка уже удалена или выполнена.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    safe_title = html.escape(deleted["title"])
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Активные заметки", callback_data="note:todo:list")],
    ])
    await cb.message.edit_text(
        f"🗑 <b>Заметка удалена:</b>\n<s>{safe_title}</s>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Удалено!")

    if deleted["notify_both"]:
        await notify_partner(
            bot,
            cb.from_user.id,
            f"🗑 <b>Удалена общая заметка:</b> <s>{safe_title}</s>",
        )


# ================= 2. СОБЫТИЕ В СЕМЕЙНЫЙ GOOGLE КАЛЕНДАРЬ (СВОБОДНЫЙ ВВОД) =================

def build_cal_confirm_view(data: dict) -> tuple[str, InlineKeyboardMarkup]:
    date_disp = format_date_with_wd(data["date_str"])
    if data["time_str"]:
        when_disp = f"{date_disp} в <b>{data['time_str']}</b>"
        rem_disp = "за 1 час и в момент события"
    else:
        when_disp = f"{date_disp} (весь день)"
        rem_disp = "в 09:00 в день события"

    who_disp = "Обоим в бот" if data.get("notify_both", True) else "Только мне в бот"
    toggle_label = "👨‍👩‍👧 Обоим (сменить)" if data.get("notify_both", True) else "👤 Только мне (сменить)"

    text = (
        "📅 <b>Проверьте событие для семейного Google Календаря:</b>\n\n"
        f"• Название: <b>{html.escape(data['title'])}</b>\n"
        f"• Когда: {when_disp}\n"
        f"• Оповещение: {who_disp} ({rem_disp})"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Добавить в календарь", callback_data="caln:save")],
        [InlineKeyboardButton(text=toggle_label, callback_data="caln:toggle_who")],
        [
            InlineKeyboardButton(text="✏️ Ввести заново", callback_data="note:cal:add"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="note:cancel"),
        ],
    ])
    return text, kb


@router.callback_query(F.data == "note:cal:add")
async def cal_add_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(NotesFSM.cal_input)
    await cb.message.edit_text(
        "📅 <b>Новое событие в семейный Google Календарь</b>\n\n"
        "Напишите одной фразой дату, время и что запланировано:\n"
        "• <i>«25 декабря в 14:30 стоматолог»</i>\n"
        "• <i>«в следующую пятницу в 18:00 забрать заказ»</i>\n"
        "• <i>«завтра в 9 утра позвонить в банк»</i>\n"
        "• <i>«12.01 19:00 встреча с друзьями»</i>\n"
        "• <i>«через 3 дня сдать анализы»</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(NotesFSM.cal_input)
async def cal_parse_freeform_message(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Напишите событие с датой и временем:")
        return

    parsed = parse_freeform_event(raw)
    if not parsed["date_str"]:
        await state.update_data(todo_title=raw)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📌 Сохранить как заметку без даты", callback_data="caln:as_todo")],
            cancel_btn(),
        ])
        await message.answer(
            "🤔 Не удалось распознать дату в сообщении.\n"
            "Укажите число, день недели или слово <i>«завтра / 25 декабря / 12.01»</i> — либо сохраните как заметку без срока:",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return

    if not parsed["title"]:
        await message.answer(
            f"Распознана дата <b>{format_date_with_wd(parsed['date_str'])}</b>, но не хватает описания события.\n"
            "Напишите дату вместе с названием (например: <i>«завтра 15:00 врач»</i>):",
            parse_mode="HTML",
        )
        return

    data = {
        "title": parsed["title"],
        "date_str": parsed["date_str"],
        "time_str": parsed["time_str"],
        "notify_both": True,
    }
    await state.update_data(**data)
    await state.set_state(NotesFSM.cal_confirm)
    text, kb = build_cal_confirm_view(data)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "caln:as_todo")
async def convert_cal_input_to_todo(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    title = data.get("todo_title", "").strip()
    if not title:
        await cb.answer("Текст пуст.", show_alert=True)
        return
    await state.set_state(NotesFSM.todo_audience)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="👤 Только мне", callback_data="todo:who:me"),
            InlineKeyboardButton(text="👨‍👩‍👧 Обоим (семье)", callback_data="todo:who:both"),
        ],
        cancel_btn(),
    ])
    await cb.message.edit_text(
        f"📌 Заметка без даты: <b>{html.escape(title)}</b>\n\n"
        "🔔 Кому присылать ежедневное напоминание (в 10:00)?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(NotesFSM.cal_confirm, F.data == "caln:toggle_who")
async def cal_toggle_audience(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    data["notify_both"] = not data.get("notify_both", True)
    await state.update_data(notify_both=data["notify_both"])
    text, kb = build_cal_confirm_view(data)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(NotesFSM.cal_confirm, F.data == "caln:save")
async def cal_confirm_save(cb: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    await state.clear()
    await create_and_save_calendar_event(
        cb,
        bot,
        title=data["title"],
        date_str=data["date_str"],
        time_str=data["time_str"],
        notify_both=data.get("notify_both", True),
    )
    await cb.answer("Добавлено в календарь!")


async def create_and_save_calendar_event(
    target: Message | CallbackQuery,
    bot: Bot,
    title: str,
    date_str: str,
    time_str: str | None,
    notify_both: bool,
):
    creator_id = target.from_user.id
    creator_name = USERS.get(creator_id, "Семья")
    desc = f"Добавлено через Telegram-бот ({creator_name})"

    try:
        gcal_res = await asyncio.to_thread(
            gcal_client.add_event,
            title,
            date_str,
            time_str,
            desc,
        )
    except Exception as e:
        logging.error(f"Ошибка записи в Google Календарь: {e}")
        err_text = (
            "⚠️ <b>Не удалось записать в Google Календарь.</b>\n"
            "Проверьте, что включён Google Calendar API, указан <code>GOOGLE_CALENDAR_ID</code> "
            "семейного календаря в <code>.env</code> и сервисному аккаунту выданы права «Внесение изменений в мероприятия»."
        )
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(err_text, parse_mode="HTML")
        else:
            await target.answer(err_text, parse_mode="HTML")
        return

    dt_date = datetime.strptime(date_str, "%d.%m.%Y").date()
    if time_str:
        hh, mm = map(int, time_str.split(":"))
        event_dt = datetime(dt_date.year, dt_date.month, dt_date.day, hh, mm)
        is_all_day = False
        when_disp = f"{format_date_with_wd(date_str)} в {time_str}"
        remind_note = "за 1 час и в назначенное время"
    else:
        event_dt = datetime(dt_date.year, dt_date.month, dt_date.day, 9, 0)
        is_all_day = True
        when_disp = f"{format_date_with_wd(date_str)} (весь день)"
        remind_note = "в 09:00 в день события"

    gcal_id = gcal_res.get("id", "")
    await add_calendar_note(
        gcal_event_id=gcal_id,
        title=title,
        event_dt_iso=event_dt.isoformat(),
        is_all_day=is_all_day,
        creator_id=creator_id,
        notify_both=notify_both,
    )

    who_disp = "Обоим" if notify_both else "Только мне"
    details = (
        f"• Событие: <b>{html.escape(title)}</b>\n"
        f"• Когда: <b>{when_disp}</b>\n"
        f"• Оповещение: {who_disp} ({remind_note})"
    )
    kb_rows = []
    if gcal_id:
        kb_rows.append([InlineKeyboardButton(text="🗑 Удалить из календаря", callback_data=f"note:del:{gcal_id}")])
    kb_rows.append([InlineKeyboardButton(text="🗓 События в календаре", callback_data="note:cal:list")])

    msg_text = f"✅ <b>Событие добавлено в семейный Google Календарь!</b>\n\n{details}"
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg_text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg_text, reply_markup=kb, parse_mode="HTML")

    if notify_both:
        await notify_partner(bot, creator_id, f"📅 <b>Новое событие в семейном Google Календаре</b>\n{details}")


# ================= БЫСТРЫЙ ВВОД В ЧАТ: "заметка ..." / "задача ..." / "напомни ..." =================

@router.message(F.text.regexp(r"(?is)^(заметк[аи]|задач[аи]|напомн[иь]т?ь?)[:\s]+(.+)$"))
async def quick_note_command(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return

    m = re.match(r"(?is)^(заметк[аи]|задач[аи]|напомн[иь]т?ь?)[:\s]+(.+)$", (message.text or "").strip())
    if not m:
        return

    keyword = m.group(1).lower()
    body = m.group(2).strip()
    parsed = parse_freeform_event(body)

    # В Google Календарь уводим только для "напомни" или явной даты с описанием (слово "заметка" всегда создаёт заметку)
    if keyword.startswith("напомн") and (parsed["has_date"] or parsed["has_time"]):
        if not parsed["title"]:
            await message.answer("Добавьте название события рядом с датой и временем.")
            return
        data = {
            "title": parsed["title"],
            "date_str": parsed["date_str"],
            "time_str": parsed["time_str"],
            "notify_both": True,
        }
        await state.update_data(**data)
        await state.set_state(NotesFSM.cal_confirm)
        text, kb = build_cal_confirm_view(data)
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    # Без даты — предлагаем сохранить как ежедневную задачу без срока
    await state.update_data(todo_title=body)
    await state.set_state(NotesFSM.todo_audience)
    label = "Заметка" if keyword == "заметка" else "Задача"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="👤 Только мне", callback_data="todo:who:me"),
            InlineKeyboardButton(text="👨‍👩‍👧 Обоим (семье)", callback_data="todo:who:both"),
        ],
        cancel_btn(),
    ])
    await message.answer(
        f"📌 {label} без даты: <b>{html.escape(body)}</b>\n\n"
        "🔔 Кому напоминать каждый день в 10:00, пока не отметите ✅?",
        reply_markup=kb,
        parse_mode="HTML",
    )


# ================= ПРОСМОТР И УДАЛЕНИЕ СОБЫТИЙ В GOOGLE КАЛЕНДАРЕ =================

@router.callback_query(F.data == "note:cal:list")
async def list_upcoming_notes(cb: CallbackQuery):
    try:
        events = await asyncio.to_thread(gcal_client.get_upcoming_events, 14)
    except Exception as e:
        logging.error(f"Ошибка чтения Google Календаря: {e}")
        await cb.message.edit_text("⚠️ Не удалось прочитать события из Google Календаря. Проверьте настройки доступа.")
        await cb.answer()
        return

    if not events:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Новое событие", callback_data="note:cal:add")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="note:menu")],
        ])
        await cb.message.edit_text("🗓 На ближайшие 14 дней в семейном Google Календаре событий нет.", reply_markup=kb)
        await cb.answer()
        return

    lines = ["🗓 <b>Ближайшие события в семейном Google Календаре (14 дней):</b>", ""]
    del_buttons = []
    for ev in events[:12]:
        lines.append(f"• <b>{ev['date_disp']}</b> ({ev['time_disp']}) — {html.escape(ev['title'])}")
        if ev["id"]:
            short_title = ev["title"][:24] + ("…" if len(ev["title"]) > 24 else "")
            del_buttons.append([InlineKeyboardButton(
                text=f"🗑 Удалить: {ev['date_disp']} {short_title}",
                callback_data=f"note:del:{ev['id']}",
            )])

    del_buttons.append([
        InlineKeyboardButton(text="➕ Новое событие", callback_data="note:cal:add"),
        InlineKeyboardButton(text="◀️ Назад", callback_data="note:menu"),
    ])
    await cb.message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=del_buttons),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("note:del:"))
async def delete_calendar_note_cb(cb: CallbackQuery):
    gcal_id = cb.data.split(":", 2)[-1]
    ok = await asyncio.to_thread(gcal_client.delete_event, gcal_id)
    await delete_note_by_gcal_id(gcal_id)

    if ok:
        await cb.message.edit_text("🗑 Событие удалено из Google Календаря и списка напоминаний.")
        await cb.answer("Удалено!")
    else:
        await cb.answer("Событие уже было удалено из календаря.", show_alert=True)
        await cb.message.edit_reply_markup(reply_markup=None)
