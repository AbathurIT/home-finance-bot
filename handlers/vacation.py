import asyncio
import re
from datetime import datetime

from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS
from notifier import notify_partner
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

MEMBERS = ["Семья", "Участник 1", "Участник 2", "Ребёнок"]
MONTHS = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]
STATUSES = ["В планах", "Запланирован", "Завершен", "Отменен"]


class VacationFSM(StatesGroup):
    member = State()
    month = State()
    dates = State()
    days = State()
    plan = State()
    budget = State()
    status = State()
    note = State()
    edit_pick = State()
    edit_action = State()
    edit_budget = State()
    edit_status = State()


def cancel_btn() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="vac:cancel")]


@router.callback_query(F.data == "vac:cancel")
async def cancel_vacation(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Действие с отпуском отменено.")
    await cb.answer()


@router.message(F.text == "✈️ Отпуск")
async def start_vacation_menu(message: Message, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Запланировать отпуск", callback_data="vac:add")],
        [InlineKeyboardButton(text="✏️ Изменить статус / бюджет", callback_data="vac:edit")],
        [InlineKeyboardButton(text="🧳 Аптечка в дорогу", callback_data="med:trip:list")],
        cancel_btn(),
    ])
    await message.answer("✈️ <b>Раздел «Отпуск»</b>\nВыберите действие:", reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "vac:add")
async def vac_add_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(VacationFSM.member)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=m, callback_data=f"vac:mem:{idx}")]
        for idx, m in enumerate(MEMBERS)
    ] + [cancel_btn()])
    await cb.message.edit_text("👤 Кто едет в отпуск?", reply_markup=kb)
    await cb.answer()


@router.callback_query(VacationFSM.member, F.data.startswith("vac:mem:"))
async def vac_pick_member(cb: CallbackQuery, state: FSMContext):
    member = MEMBERS[int(cb.data.split(":")[-1])]
    await state.update_data(member=member)
    await state.set_state(VacationFSM.month)

    rows = []
    for i in range(0, 12, 3):
        rows.append([
            InlineKeyboardButton(text=MONTHS[j], callback_data=f"vac:mon:{j}")
            for j in range(i, i + 3)
        ])
    rows.append(cancel_btn())
    await cb.message.edit_text(
        f"Член семьи: <b>{member}</b>\n\n🗓 Выберите месяц отпуска:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(VacationFSM.month, F.data.startswith("vac:mon:"))
async def vac_pick_month(cb: CallbackQuery, state: FSMContext):
    month = MONTHS[int(cb.data.split(":")[-1])]
    await state.update_data(month=month)
    await state.set_state(VacationFSM.dates)
    await cb.message.edit_text(
        f"Месяц: <b>{month}</b>\n\n📅 Введите даты отпуска (например: <code>07.06.2027 - 13.06.2027</code>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
        parse_mode="HTML",
    )
    await cb.answer()


def calc_days_from_text(text: str) -> int | None:
    found = re.findall(r"\b(\d{2}\.\d{2}\.\d{4})\b", text)
    if len(found) == 2:
        try:
            d1 = datetime.strptime(found[0], "%d.%m.%Y")
            d2 = datetime.strptime(found[1], "%d.%m.%Y")
            diff = (d2 - d1).days + 1
            if diff > 0:
                return diff
        except ValueError:
            pass
    return None


@router.message(VacationFSM.dates)
async def vac_input_dates(message: Message, state: FSMContext):
    dates_text = message.text.strip()
    await state.update_data(dates=dates_text)
    auto_days = calc_days_from_text(dates_text)

    await state.set_state(VacationFSM.days)
    if auto_days:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"✅ Использовать {auto_days} дн.", callback_data=f"vac:days:{auto_days}")],
            cancel_btn(),
        ])
        await message.answer(
            f"⏱ По датам получилось <b>{auto_days} дн.</b> Подтвердите или введите другое число:",
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "⏱ Введите количество дней (число):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
        )


@router.callback_query(VacationFSM.days, F.data.startswith("vac:days:"))
async def vac_days_cb(cb: CallbackQuery, state: FSMContext):
    days = int(cb.data.split(":")[-1])
    await state.update_data(days=days)
    await state.set_state(VacationFSM.plan)
    await cb.message.edit_text(
        f"Дней: <b>{days}</b>\n\n🗺 Введите направление / план (например: Море / санаторий):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(VacationFSM.days)
async def vac_days_text(message: Message, state: FSMContext):
    raw = message.text.strip()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Введите целое положительное число дней:")
        return
    await state.update_data(days=int(raw))
    await state.set_state(VacationFSM.plan)
    await message.answer(
        "🗺 Введите направление / план (например: Море / санаторий):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
    )


@router.message(VacationFSM.plan)
async def vac_input_plan(message: Message, state: FSMContext):
    await state.update_data(plan=message.text.strip())
    await state.set_state(VacationFSM.budget)
    await message.answer(
        "💵 Введите бюджет поездки (число, без знака ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
    )


@router.message(VacationFSM.budget)
async def vac_input_budget(message: Message, state: FSMContext):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        budget = float(raw)
        if budget < 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное число для бюджета:")
        return
    budget_val = int(budget) if budget.is_integer() else budget
    await state.update_data(budget=budget_val)
    await state.set_state(VacationFSM.status)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=st, callback_data=f"vac:st:{idx}")]
        for idx, st in enumerate(STATUSES)
    ] + [cancel_btn()])
    await message.answer("📌 Выберите статус поездки:", reply_markup=kb)


@router.callback_query(VacationFSM.status, F.data.startswith("vac:st:"))
async def vac_pick_status(cb: CallbackQuery, state: FSMContext):
    status = STATUSES[int(cb.data.split(":")[-1])]
    await state.update_data(status=status)
    await state.set_state(VacationFSM.note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="vac:skip:note")],
        cancel_btn(),
    ])
    await cb.message.edit_text(
        f"Статус: <b>{status}</b>\n\n💬 Введите примечание (или нажмите «Пропустить»):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


async def save_vacation(target: Message | CallbackQuery, state: FSMContext, note: str, bot: Bot):
    data = await state.get_data()
    row = await asyncio.to_thread(
        sheets_client.add_vacation,
        data["member"],
        data["month"],
        data["dates"],
        data["days"],
        data["plan"],
        data["budget"],
        data["status"],
        note,
    )
    await state.clear()
    details = (
        f"• Кто: {data['member']}\n"
        f"• Месяц: {data['month']}\n"
        f"• Даты: {data['dates']} ({data['days']} дн.)\n"
        f"• План: {data['plan']}\n"
        f"• Бюджет: {data['budget']} ₽\n"
        f"• Статус: {data['status']}\n"
        f"• Примечание: {note or '—'}"
    )
    summary = f"✅ <b>Отпуск добавлен</b> (лист Отпуск, строка {row})\n{details}"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(summary, parse_mode="HTML")
    else:
        await target.answer(summary, parse_mode="HTML")

    await notify_partner(bot, target.from_user.id, f"✈️ <b>Новый отпуск</b>\n{details}")


@router.callback_query(VacationFSM.note, F.data == "vac:skip:note")
async def vac_skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await save_vacation(cb, state, "", bot)
    await cb.answer()


@router.message(VacationFSM.note)
async def vac_input_note(message: Message, state: FSMContext, bot: Bot):
    await save_vacation(message, state, message.text.strip(), bot)


@router.callback_query(F.data == "vac:edit")
async def vac_edit_list(cb: CallbackQuery, state: FSMContext):
    trips = await asyncio.to_thread(sheets_client.get_vacations)
    if not trips:
        await cb.message.edit_text("На листе «Отпуск» пока нет записей для редактирования.")
        await cb.answer()
        return

    await state.update_data(trips=trips)
    await state.set_state(VacationFSM.edit_pick)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{t['month']} — {t['plan'] or t['member']} ({t['status']})",
            callback_data=f"vac:pick:{idx}",
        )]
        for idx, t in enumerate(trips)
    ] + [cancel_btn()])
    await cb.message.edit_text("✏️ Выберите поездку для изменения:", reply_markup=kb)
    await cb.answer()


@router.callback_query(VacationFSM.edit_pick, F.data.startswith("vac:pick:"))
async def vac_edit_action(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    trip = data["trips"][idx]
    await state.update_data(selected_trip=trip)
    await state.set_state(VacationFSM.edit_action)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📌 Изменить статус", callback_data="vac:ed:status")],
        [InlineKeyboardButton(text="💵 Изменить бюджет", callback_data="vac:ed:budget")],
        cancel_btn(),
    ])
    await cb.message.edit_text(
        f"✈️ <b>{trip['plan'] or 'Поездка'}</b> ({trip['month']}, {trip['member']})\n"
        f"• Даты: {trip['dates']}\n"
        f"• Текущий бюджет: {trip['budget'] or '—'}\n"
        f"• Текущий статус: <b>{trip['status'] or '—'}</b>\n\n"
        "Что изменить?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(VacationFSM.edit_action, F.data == "vac:ed:status")
async def vac_edit_status_menu(cb: CallbackQuery, state: FSMContext):
    await state.set_state(VacationFSM.edit_status)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=st, callback_data=f"vac:newst:{idx}")]
        for idx, st in enumerate(STATUSES)
    ] + [cancel_btn()])
    await cb.message.edit_text("📌 Выберите новый статус:", reply_markup=kb)
    await cb.answer()


@router.callback_query(VacationFSM.edit_status, F.data.startswith("vac:newst:"))
async def vac_save_new_status(cb: CallbackQuery, state: FSMContext, bot: Bot):
    new_status = STATUSES[int(cb.data.split(":")[-1])]
    trip = (await state.get_data())["selected_trip"]
    await asyncio.to_thread(sheets_client.update_vacation, trip["row"], status=new_status)
    await state.clear()
    await cb.message.edit_text(
        f"✅ Статус поездки <b>{trip['plan'] or trip['month']}</b> обновлён на <b>{new_status}</b> (строка {trip['row']}).",
        parse_mode="HTML",
    )
    await cb.answer()
    await notify_partner(
        bot,
        cb.from_user.id,
        f"✈️ <b>Изменён статус отпуска</b>\n• Поездка: {trip['plan'] or trip['month']}\n• Новый статус: <b>{new_status}</b>",
    )


@router.callback_query(VacationFSM.edit_action, F.data == "vac:ed:budget")
async def vac_edit_budget_prompt(cb: CallbackQuery, state: FSMContext):
    await state.set_state(VacationFSM.edit_budget)
    await cb.message.edit_text(
        "💵 Введите новый бюджет (число, без знака ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
    )
    await cb.answer()


@router.message(VacationFSM.edit_budget)
async def vac_save_new_budget(message: Message, state: FSMContext, bot: Bot):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        budget = float(raw)
        if budget < 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное число:")
        return
    budget_val = int(budget) if budget.is_integer() else budget
    trip = (await state.get_data())["selected_trip"]
    await asyncio.to_thread(sheets_client.update_vacation, trip["row"], budget=budget_val)
    await state.clear()
    await message.answer(
        f"✅ Бюджет поездки <b>{trip['plan'] or trip['month']}</b> обновлён на <b>{budget_val} ₽</b> (строка {trip['row']}).",
        parse_mode="HTML",
    )
    await notify_partner(
        bot,
        message.from_user.id,
        f"✈️ <b>Изменён бюджет отпуска</b>\n• Поездка: {trip['plan'] or trip['month']}\n• Новый бюджет: <b>{budget_val} ₽</b>",
    )
