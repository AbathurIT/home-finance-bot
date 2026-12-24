import asyncio
import logging

from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, USERS, KOSTYA_ID, VIKA_ID
from database import add_wish_record, get_wish_by_id, close_wish, find_active_wish_by_name
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

BUY_TYPES = ["Разовая покупка", "Рассрочка", "Кредит"]


class WishFSM(StatesGroup):
    item_name = State()
    total_amount = State()
    buy_type = State()
    months = State()
    note = State()


def cancel_btn() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="wish:cancel")]


def get_vote_kb(wish_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"wish:vote:{wish_id}:approve"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wish:vote:{wish_id}:reject"),
        ]
    ])


def format_wish_card(
    item_name: str,
    initiator: str,
    total_amount: str | int | float,
    buy_type: str,
    months: str | int,
    monthly_payment: str,
    note: str = "",
    header: str = "🛍 <b>Новое желание на рассмотрении</b>",
) -> str:
    if not total_amount and not buy_type:
        pay_info = "не указана"
    elif buy_type == "Разовая покупка" or not buy_type:
        pay_info = f"{total_amount} ₽" + (f" ({buy_type})" if buy_type else "")
    else:
        m_str = f" — {monthly_payment} ₽/мес." if monthly_payment else ""
        months_str = f" на {months} мес." if months else ""
        pay_info = f"{total_amount} ₽ ({buy_type}{months_str}{m_str})"

    lines = [
        header,
        "",
        f"• Товар: <b>{item_name}</b>",
        f"• Инициатор: {initiator}",
        f"• Сумма: {pay_info}",
    ]
    if note:
        lines.append(f"• Примечание: {note}")
    return "\n".join(lines)


@router.callback_query(F.data == "wish:cancel")
async def cancel_wish(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Добавление желаемой покупки отменено.")
    await cb.answer()


@router.message(F.text == "🛍 Желаемые покупки")
async def start_wishlist_menu(message: Message, state: FSMContext):
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить желание", callback_data="wish:add")],
        [InlineKeyboardButton(text="📋 На рассмотрении", callback_data="wish:list")],
        [InlineKeyboardButton(text="🛒 Список покупок (продукты/дом)", callback_data="shp:menu")],
        cancel_btn(),
    ])
    await message.answer(
        "🛍 <b>Раздел «Желаемые покупки»</b>\nВыберите действие:",
        reply_markup=kb,
        parse_mode="HTML",
    )


# ================= ДОБАВЛЕНИЕ ЖЕЛАНИЯ =================

@router.callback_query(F.data == "wish:add")
async def wish_add_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(WishFSM.item_name)
    await cb.message.edit_text(
        "🎁 Введите название товара или цели:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
    )
    await cb.answer()


@router.message(WishFSM.item_name)
async def wish_input_name(message: Message, state: FSMContext):
    await state.update_data(item_name=message.text.strip())
    await state.set_state(WishFSM.total_amount)
    await message.answer(
        "💵 Введите общую сумму (только число, без знака ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
    )


@router.message(WishFSM.total_amount)
async def wish_input_amount(message: Message, state: FSMContext):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        amount = float(raw)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное положительное число:")
        return

    amount_val = int(amount) if amount.is_integer() else amount
    await state.update_data(total_amount=amount_val)
    await state.set_state(WishFSM.buy_type)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=bt, callback_data=f"wish:bt:{idx}")]
        for idx, bt in enumerate(BUY_TYPES)
    ] + [cancel_btn()])
    await message.answer("💳 Выберите вариант покупки:", reply_markup=kb)


@router.callback_query(WishFSM.buy_type, F.data.startswith("wish:bt:"))
async def wish_pick_buy_type(cb: CallbackQuery, state: FSMContext):
    buy_type = BUY_TYPES[int(cb.data.split(":")[-1])]
    await state.update_data(buy_type=buy_type)

    if buy_type in ("Рассрочка", "Кредит"):
        await state.set_state(WishFSM.months)
        await cb.message.edit_text(
            f"Вариант: <b>{buy_type}</b>\n\n🗓 Введите срок в месяцах (число):",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_btn()]),
            parse_mode="HTML",
        )
    else:
        await state.update_data(months="")
        await state.set_state(WishFSM.note)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Пропустить", callback_data="wish:skip:note")],
            cancel_btn(),
        ])
        await cb.message.edit_text(
            "💬 Введите примечание или ссылку (или нажмите «Пропустить»):",
            reply_markup=kb,
        )
    await cb.answer()


@router.message(WishFSM.months)
async def wish_input_months(message: Message, state: FSMContext):
    raw = message.text.strip()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Введите целое количество месяцев (например: 6 или 12):")
        return
    await state.update_data(months=int(raw))
    await state.set_state(WishFSM.note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="wish:skip:note")],
        cancel_btn(),
    ])
    await message.answer("💬 Введите примечание или ссылку (или нажмите «Пропустить»):", reply_markup=kb)


async def finalize_wish(target: Message | CallbackQuery, state: FSMContext, bot: Bot, note: str):
    data = await state.get_data()
    user_id = target.from_user.id
    initiator = USERS[user_id]

    # Инициатору сразу ставим «Одобрено», второму партнёру — «На рассмотрении»
    kostya_status = "Одобрено" if user_id == KOSTYA_ID else "На рассмотрении"
    vika_status = "Одобрено" if user_id == VIKA_ID else "На рассмотрении"

    row, monthly_payment = await asyncio.to_thread(
        sheets_client.add_wish,
        data["item_name"],
        initiator,
        data["total_amount"],
        data["buy_type"],
        data["months"],
        kostya_status,
        vika_status,
        note,
    )
    wish_id = await add_wish_record(data["item_name"], initiator)
    await state.clear()

    monthly_text = f"\n• Ежемесячный платёж: <b>{monthly_payment}</b>" if monthly_payment else ""
    author_msg = (
        f"✅ <b>Желание добавлено</b> (строка {row})\n"
        f"• Товар: {data['item_name']}\n"
        f"• Сумма: {data['total_amount']} ₽ ({data['buy_type']}){monthly_text}\n"
        f"• Отправлено на согласование партнёру."
    )
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(author_msg, parse_mode="HTML")
    else:
        await target.answer(author_msg, parse_mode="HTML")

    # Мгновенное уведомление партнёру с кнопками согласования
    partner_id = VIKA_ID if user_id == KOSTYA_ID else KOSTYA_ID
    if partner_id and partner_id in ALLOWED_USER_IDS:
        card = format_wish_card(
            item_name=data["item_name"],
            initiator=initiator,
            total_amount=data["total_amount"],
            buy_type=data["buy_type"],
            months=data["months"],
            monthly_payment=monthly_payment,
            note=note,
        )
        try:
            await bot.send_message(
                chat_id=partner_id,
                text=card,
                reply_markup=get_vote_kb(wish_id),
                parse_mode="HTML",
            )
        except Exception as e:
            logging.warning(f"Не удалось отправить уведомление партнёру ({partner_id}): {e}")


@router.callback_query(WishFSM.note, F.data == "wish:skip:note")
async def wish_skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await finalize_wish(cb, state, bot, "")
    await cb.answer()


@router.message(WishFSM.note)
async def wish_input_note(message: Message, state: FSMContext, bot: Bot):
    await finalize_wish(message, state, bot, message.text.strip())


# ================= ПРОСМОТР АКТИВНЫХ ЖЕЛАНИЙ =================

@router.callback_query(F.data == "wish:list")
async def wish_show_pending(cb: CallbackQuery):
    wishes = await asyncio.to_thread(sheets_client.get_wishes)
    pending = [w for w in wishes if w["overall_status"] == "На рассмотрении"]
    if not pending:
        await cb.message.edit_text("✨ Сейчас нет позиций со статусом «На рассмотрении».")
        await cb.answer()
        return

    await cb.message.edit_text(f"📋 Позиций на рассмотрении: <b>{len(pending)}</b>", parse_mode="HTML")
    for w in pending:
        rec = await find_active_wish_by_name(w["item_name"])
        wish_id = rec["id"] if rec else await add_wish_record(w["item_name"], w["initiator"])
        card = format_wish_card(
            item_name=w["item_name"],
            initiator=w["initiator"],
            total_amount=w["total_amount"],
            buy_type=w["buy_type"],
            months=w["months"],
            monthly_payment=w["monthly_payment"],
            note=w["note"],
            header=f"⏳ <b>На рассмотрении</b> (Участник 1: {w['kostya_status'] or '—'} | Участник 2: {w['vika_status'] or '—'})",
        )
        await cb.message.answer(card, reply_markup=get_vote_kb(wish_id), parse_mode="HTML")
    await cb.answer()


# ================= ГОЛОСОВАНИЕ (ОДОБРИТЬ / ОТКЛОНИТЬ) =================

@router.callback_query(F.data.startswith("wish:vote:"))
async def process_wish_vote(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    wish_id = int(parts[2])
    action = parts[3]  # approve | reject

    wish = await get_wish_by_id(wish_id)
    if not wish:
        await cb.answer("Запись не найдена в базе.", show_alert=True)
        return

    voter_id = cb.from_user.id
    voter_name = USERS[voter_id]
    voter_col = "H" if voter_id == KOSTYA_ID else "I"
    decision = "Одобрено" if action == "approve" else "Отклонено"

    updated = await asyncio.to_thread(
        sheets_client.set_wish_vote,
        wish["item_name"],
        voter_col,
        decision,
    )
    if not updated:
        await close_wish(wish_id, "closed")
        await cb.message.edit_text(f"⚠️ Позиция «{wish['item_name']}» больше не найдена в таблице.")
        await cb.answer()
        return

    overall = updated["overall_status"]
    if overall in ("Одобрено к покупке", "Отклонено"):
        await close_wish(wish_id, "closed")

    icon = "✅" if action == "approve" else "❌"
    await cb.message.edit_text(
        f"{icon} Вы выбрали: <b>{decision}</b>\n"
        f"• Товар: <b>{wish['item_name']}</b>\n"
        f"• Общий статус в таблице: <b>{overall}</b>",
        parse_mode="HTML",
    )
    await cb.answer("Решение записано в таблицу!")

    # Уведомляем второго участника о принятом решении
    partner_id = VIKA_ID if voter_id == KOSTYA_ID else KOSTYA_ID
    if partner_id and partner_id in ALLOWED_USER_IDS:
        try:
            await bot.send_message(
                chat_id=partner_id,
                text=(
                    f"{icon} <b>{voter_name}</b> поставил(а) статус «<b>{decision}</b>» "
                    f"по позиции «<b>{wish['item_name']}</b>».\n"
                    f"Общий статус: <b>{overall}</b>"
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logging.warning(f"Не удалось уведомить партнёра ({partner_id}): {e}")
