import asyncio
from datetime import datetime, timedelta

from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, USERS
from notifier import notify_partner
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

MONTHS = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]
CONTRIBUTORS = ["Участник 1", "Участник 2", "Ребёнок"]


class SavingsFSM(StatesGroup):
    date = State()
    month = State()
    goal = State()
    contributor = State()
    amount = State()
    note = State()


def cancel_btn() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="sav:cancel")]


def get_months_kb() -> InlineKeyboardMarkup:
    cur_idx = datetime.now().month - 1
    prev_idx = (cur_idx - 1) % 12
    next_idx = (cur_idx + 1) % 12
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"◀️ {MONTHS[prev_idx]}", callback_data=f"sav:mon:{prev_idx}"),
            InlineKeyboardButton(text=f"• {MONTHS[cur_idx]} •", callback_data=f"sav:mon:{cur_idx}"),
            InlineKeyboardButton(text=f"{MONTHS[next_idx]} ▶️", callback_data=f"sav:mon:{next_idx}"),
        ],
        [InlineKeyboardButton(text="📅 Все месяцы", callback_data="sav:mon:all")],
        cancel_btn(),
    ])


def get_all_months_kb() -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, 12, 3):
        rows.append([
            InlineKeyboardButton(text=MONTHS[j], callback_data=f"sav:mon:{j}")
            for j in range(i, i + 3)
        ])
    rows.append(cancel_btn())
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "sav:cancel")
async def cancel_saving(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Ввод накопления отменён.")
    await cb.answer()


@router.message(F.text == "🏦 Накопления")
async def start_saving(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(SavingsFSM.date)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Сегодня", callback_data="sav:date:today"),
            InlineKeyboardButton(text="Вчера", callback_data="sav:date:yesterday"),
        ],
        cancel_btn(),
    ])
    await message.answer(
        "📅 Выберите дату пополнения или введите вручную (<b>ДД.ММ.ГГГГ</b>):",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(SavingsFSM.date, F.data.startswith("sav:date:"))
async def process_date_cb(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split(":")[-1]
    dt = datetime.now() if choice == "today" else datetime.now() - timedelta(days=1)
    await state.update_data(date=dt.strftime("%d.%m.%Y"))
    await state.set_state(SavingsFSM.month)
    await cb.message.edit_text("🗓 За какой месяц пополнение?", reply_markup=get_months_kb())
    await cb.answer()


@router.message(SavingsFSM.date)
async def process_date_text(message: Message, state: FSMContext):
    try:
        dt = datetime.strptime(message.text.strip(), "%d.%m.%Y")
    except ValueError:
        await message.answer("Введите дату в формате <b>ДД.ММ.ГГГГ</b>:", parse_mode="HTML")
        return
    await state.update_data(date=dt.strftime("%d.%m.%Y"))
    await state.set_state(SavingsFSM.month)
    await message.answer("🗓 За какой месяц пополнение?", reply_markup=get_months_kb())


@router.callback_query(SavingsFSM.month, F.data == "sav:mon:all")
async def show_all_months(cb: CallbackQuery):
    await cb.message.edit_text("🗓 Выберите месяц:", reply_markup=get_all_months_kb())
    await cb.answer()


@router.callback_query(SavingsFSM.month, F.data.startswith("sav:mon:"))
async def process_month(cb: CallbackQuery, state: FSMContext):
    month = MONTHS[int(cb.data.split(":")[-1])]
    goals = await asyncio.to_thread(sheets_client.get_savings_goals)
    await state.update_data(month=month, goals=goals)
    await state.set_state(SavingsFSM.goal)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=g, callback_data=f"sav:goal:{idx}")]
        for idx, g in enumerate(goals)
    ] + [cancel_btn()])
    await cb.message.edit_text(
        f"Месяц: <b>{month}</b>\n\n🎯 Выберите вклад / направление:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(SavingsFSM.goal, F.data.startswith("sav:goal:"))
async def process_goal(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    goal = data["goals"][int(cb.data.split(":")[-1])]
    default_user = USERS.get(cb.from_user.id, CONTRIBUTORS[0])
    await state.update_data(goal=goal)
    await state.set_state(SavingsFSM.contributor)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{'✅ ' if c == default_user else ''}{c}",
            callback_data=f"sav:who:{idx}",
        )]
        for idx, c in enumerate(CONTRIBUTORS)
    ] + [cancel_btn()])
    await cb.message.edit_text(
        f"Направление: <b>{goal}</b>\n\n👤 Кто вносит?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(SavingsFSM.contributor, F.data.startswith("sav:who:"))
async def process_contributor(cb: CallbackQuery, state: FSMContext):
    contributor = CONTRIBUTORS[int(cb.data.split(":")[-1])]
    await state.update_data(contributor=contributor)
    await state.set_state(SavingsFSM.amount)
    await cb.message.edit_text(
        f"Вносит: <b>{contributor}</b>\n\n💵 Введите сумму взноса (только число, без знака ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(SavingsFSM.amount)
async def process_amount(message: Message, state: FSMContext):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        amount = float(raw)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное положительное число:")
        return

    amount_val = int(amount) if amount.is_integer() else amount
    await state.update_data(amount=amount_val)
    await state.set_state(SavingsFSM.note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="sav:skip:note")],
        cancel_btn(),
    ])
    await message.answer("💬 Введите примечание (или нажмите «Пропустить»):", reply_markup=kb)


async def save_saving(target: Message | CallbackQuery, state: FSMContext, note: str, bot: Bot):
    data = await state.get_data()
    row = await asyncio.to_thread(
        sheets_client.add_saving,
        data["date"],
        data["month"],
        data["goal"],
        data["contributor"],
        data["amount"],
        note,
    )
    await state.clear()
    details = (
        f"• Дата: {data['date']}\n"
        f"• Месяц: {data['month']}\n"
        f"• Направление: {data['goal']}\n"
        f"• Кто вносит: {data['contributor']}\n"
        f"• Сумма: {data['amount']} ₽\n"
        f"• Примечание: {note or '—'}"
    )
    summary = f"✅ <b>Пополнение записано</b> (лист Накопления, строка {row})\n{details}"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(summary, parse_mode="HTML")
    else:
        await target.answer(summary, parse_mode="HTML")

    await notify_partner(bot, target.from_user.id, f"🏦 <b>Накопления</b>\n{details}")


@router.callback_query(SavingsFSM.note, F.data == "sav:skip:note")
async def skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await save_saving(cb, state, "", bot)
    await cb.answer()


@router.message(SavingsFSM.note)
async def process_note(message: Message, state: FSMContext, bot: Bot):
    await save_saving(message, state, message.text.strip(), bot)
