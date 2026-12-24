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
SALARY_CATEGORIES = ["Аванс", "Зарплата", "Отпуск"]
RECIPIENTS = ["Участник 1", "Участник 2"]


class SalaryFSM(StatesGroup):
    date = State()
    month = State()
    recipient = State()
    category = State()
    amount = State()
    note = State()


def cancel_btn() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="sal:cancel")]


def get_months_kb() -> InlineKeyboardMarkup:
    cur_idx = datetime.now().month - 1
    prev_idx = (cur_idx - 1) % 12
    next_idx = (cur_idx + 1) % 12
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"◀️ {MONTHS[prev_idx]}", callback_data=f"sal:mon:{prev_idx}"),
            InlineKeyboardButton(text=f"• {MONTHS[cur_idx]} •", callback_data=f"sal:mon:{cur_idx}"),
            InlineKeyboardButton(text=f"{MONTHS[next_idx]} ▶️", callback_data=f"sal:mon:{next_idx}"),
        ],
        [InlineKeyboardButton(text="📅 Все месяцы", callback_data="sal:mon:all")],
        cancel_btn(),
    ])


def get_all_months_kb() -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, 12, 3):
        rows.append([
            InlineKeyboardButton(text=MONTHS[j], callback_data=f"sal:mon:{j}")
            for j in range(i, i + 3)
        ])
    rows.append(cancel_btn())
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "sal:cancel")
async def cancel_salary(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Ввод зарплаты отменён.")
    await cb.answer()


@router.message(F.text == "💰 Зарплата")
async def start_salary(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(SalaryFSM.date)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Сегодня", callback_data="sal:date:today"),
            InlineKeyboardButton(text="Вчера", callback_data="sal:date:yesterday"),
        ],
        cancel_btn(),
    ])
    await message.answer(
        "📅 Выберите дату выплаты или введите вручную (<b>ДД.ММ.ГГГГ</b>):",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(SalaryFSM.date, F.data.startswith("sal:date:"))
async def process_date_cb(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split(":")[-1]
    dt = datetime.now() if choice == "today" else datetime.now() - timedelta(days=1)
    await state.update_data(date=dt.strftime("%d.%m.%Y"))
    await state.set_state(SalaryFSM.month)
    await cb.message.edit_text("🗓 За какой месяц выплата?", reply_markup=get_months_kb())
    await cb.answer()


@router.message(SalaryFSM.date)
async def process_date_text(message: Message, state: FSMContext):
    try:
        dt = datetime.strptime(message.text.strip(), "%d.%m.%Y")
    except ValueError:
        await message.answer("Введите дату в формате <b>ДД.ММ.ГГГГ</b>:", parse_mode="HTML")
        return
    await state.update_data(date=dt.strftime("%d.%m.%Y"))
    await state.set_state(SalaryFSM.month)
    await message.answer("🗓 За какой месяц выплата?", reply_markup=get_months_kb())


@router.callback_query(SalaryFSM.month, F.data == "sal:mon:all")
async def show_all_months(cb: CallbackQuery):
    await cb.message.edit_text("🗓 Выберите месяц:", reply_markup=get_all_months_kb())
    await cb.answer()


@router.callback_query(SalaryFSM.month, F.data.startswith("sal:mon:"))
async def process_month(cb: CallbackQuery, state: FSMContext):
    month = MONTHS[int(cb.data.split(":")[-1])]
    default_user = USERS.get(cb.from_user.id, RECIPIENTS[0])
    await state.update_data(month=month)
    await state.set_state(SalaryFSM.recipient)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{'✅ ' if r == default_user else ''}{r}",
            callback_data=f"sal:rec:{idx}",
        )]
        for idx, r in enumerate(RECIPIENTS)
    ] + [cancel_btn()])
    await cb.message.edit_text(
        f"Месяц: <b>{month}</b>\n\n👤 Кто получатель?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(SalaryFSM.recipient, F.data.startswith("sal:rec:"))
async def process_recipient(cb: CallbackQuery, state: FSMContext):
    recipient = RECIPIENTS[int(cb.data.split(":")[-1])]
    await state.update_data(recipient=recipient)
    await state.set_state(SalaryFSM.category)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=cat, callback_data=f"sal:cat:{idx}")]
        for idx, cat in enumerate(SALARY_CATEGORIES)
    ] + [cancel_btn()])
    await cb.message.edit_text(
        f"Получатель: <b>{recipient}</b>\n\n💼 Выберите категорию выплаты:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(SalaryFSM.category, F.data.startswith("sal:cat:"))
async def process_category(cb: CallbackQuery, state: FSMContext):
    category = SALARY_CATEGORIES[int(cb.data.split(":")[-1])]
    await state.update_data(category=category)
    await state.set_state(SalaryFSM.amount)
    await cb.message.edit_text(
        f"Категория: <b>{category}</b>\n\n💵 Введите сумму (только число, без знака ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(SalaryFSM.amount)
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
    await state.set_state(SalaryFSM.note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="sal:skip:note")],
        cancel_btn(),
    ])
    await message.answer("💬 Введите примечание (или нажмите «Пропустить»):", reply_markup=kb)


async def save_salary(target: Message | CallbackQuery, state: FSMContext, note: str, bot: Bot):
    data = await state.get_data()
    row = await asyncio.to_thread(
        sheets_client.add_salary,
        data["date"],
        data["month"],
        data["recipient"],
        data["category"],
        data["amount"],
        note,
    )
    await state.clear()
    details = (
        f"• Дата: {data['date']}\n"
        f"• Месяц: {data['month']}\n"
        f"• Получатель: {data['recipient']}\n"
        f"• Категория: {data['category']}\n"
        f"• Сумма: {data['amount']} ₽\n"
        f"• Примечание: {note or '—'}"
    )
    summary = f"✅ <b>Выплата записана</b> (лист Зарплата, строка {row})\n{details}"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(summary, parse_mode="HTML")
    else:
        await target.answer(summary, parse_mode="HTML")

    await notify_partner(bot, target.from_user.id, f"💰 <b>Зарплата / Поступление</b>\n{details}")


@router.callback_query(SalaryFSM.note, F.data == "sal:skip:note")
async def skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await save_salary(cb, state, "", bot)
    await cb.answer()


@router.message(SalaryFSM.note)
async def process_note(message: Message, state: FSMContext, bot: Bot):
    await save_salary(message, state, message.text.strip(), bot)
