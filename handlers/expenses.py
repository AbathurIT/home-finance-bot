import asyncio
import html
import os
import tempfile
from datetime import datetime, timedelta

from aiogram import Router, F, Bot
from aiogram.enums import ChatAction
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS
from database import (
    get_category_limit,
    get_credit_cards,
    get_credit_card_by_id,
    charge_credit_card,
    refund_credit_card_by_row,
    repay_credit_card,
    record_expense_category_memory,
    guess_category_from_memory,
    get_top_expense_categories,
)
from expense_parser import (
    format_category_btn,
    parse_cc_repayment,
    parse_quick_expense_v2,
)
from currency import convert_to_rub
from loader import LiveLoader
from notifier import notify_partner
from qr_utils import decode_receipt_qr
from sheets import sheets_client
from voice_utils import transcribe_voice_ogg, normalize_spoken_numbers

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

PAYMENT_METHODS = [
    "Банковская карта",
    "Кредитная карта",
    "Наличные",
    "СБП / Перевод",
]


class ExpenseFSM(StatesGroup):
    category = State()
    desc = State()
    amount = State()
    payment = State()
    cc_pick = State()
    note = State()

    # Быстрое подтверждение и правка на лету
    quick_confirm = State()
    quick_edit_amt = State()
    quick_edit_cat = State()
    quick_edit_pay = State()
    quick_edit_cc = State()

    # Погашение кредитки из текста / голоса
    cc_repay_confirm = State()
    cc_repay_interest = State()


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def cancel_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="exp:cancel")]


def _build_categories_kb(
    cats: list[str],
    top_cats: list[str] | None = None,
    show_all: bool = False,
    prefix: str = "exp:cat",
    back_cb: str = "exp:cancel",
) -> InlineKeyboardMarkup:
    display = cats if (show_all or not top_cats or len(cats) <= 10) else top_cats
    idx_map = {c: i for i, c in enumerate(cats)}

    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(display), 2):
        row = []
        for c in display[i:i + 2]:
            row.append(InlineKeyboardButton(
                text=format_category_btn(c),
                callback_data=f"{prefix}:{idx_map[c]}",
            ))
        rows.append(row)

    if not show_all and top_cats and len(cats) > len(top_cats):
        rows.append([InlineKeyboardButton(
            text=f"📂 Все категории ({len(cats)}) ▾",
            callback_data=f"{prefix}:all",
        )])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data=back_cb)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ================= ФИНАЛИЗАЦИЯ И ЗАПИСЬ В ТАБЛИЦУ =================

async def _save_expense_final(
    target: Message | CallbackQuery,
    state: FSMContext,
    bot: Bot,
    data: dict,
    note: str = "",
):
    date_str = data["date"]
    category = data["category"]
    desc = data["desc"]
    amt_val = data["amount"]
    payment = data["payment"]
    cc_card = data.get("cc_card")

    final_note = (note or data.get("note") or "").strip()
    if cc_card:
        tag = f"[{cc_card['name']}]"
        if tag not in final_note:
            final_note = f"{final_note} {tag}".strip()

    row = await asyncio.to_thread(
        sheets_client.add_expense,
        date_str,
        category,
        desc,
        amt_val,
        payment,
        final_note,
    )
    await state.clear()

    # Автообучение памяти категорий
    await record_expense_category_memory(desc, category)

    cc_line = ""
    if cc_card:
        upd_cc = await charge_credit_card(cc_card["id"], float(amt_val), row, date_str, desc)
        if upd_cc:
            cc_line = f"\n• Остаток по <b>{html.escape(upd_cc['name'])}</b>: <b>{fmt_rub(upd_cc['available'])} ₽</b>"

    pay_disp = f"{payment} ({cc_card['name']})" if cc_card else payment
    details = (
        f"• Дата: {date_str}\n"
        f"• Категория: {html.escape(category)}\n"
        f"• Описание: {html.escape(desc)}\n"
        f"• Сумма: <b>{amt_val} ₽</b>\n"
        f"• Оплата: {html.escape(pay_disp)}\n"
        f"• Примечание: {html.escape(final_note or '—')}{cc_line}"
    )

    undo_kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="↩️ Отменить запись",
            callback_data=f"exp:undo:{row}:{date_str}:{amt_val}",
        )
    ]])
    summary = f"✅ <b>Трата записана</b> (строка {row})\n{details}"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(summary, reply_markup=undo_kb, parse_mode="HTML")
    else:
        await target.answer(summary, reply_markup=undo_kb, parse_mode="HTML")

    await notify_partner(bot, target.from_user.id, f"💸 <b>Трата</b>\n{details}")

    # Проверка месячного лимита категории (80% / 100%)
    limit_val = await get_category_limit(category)
    if limit_val and limit_val > 0:
        cat_totals = await asyncio.to_thread(sheets_client.get_expenses_by_category)
        spent = cat_totals.get(category, 0.0)
        pct = (spent / limit_val) * 100
        if pct >= 80:
            head = "🚨 <b>Превышен лимит" if pct >= 100 else "⚠️ <b>Лимит почти исчерпан"
            alert_text = (
                f"{head} по категории «{html.escape(category)}»!</b>\n"
                f"• Потрачено: <b>{fmt_rub(spent)} ₽</b> из <b>{fmt_rub(limit_val)} ₽</b> ({pct:.0f}%)"
            )
            for uid in ALLOWED_USER_IDS:
                try:
                    await bot.send_message(uid, alert_text, parse_mode="HTML")
                except Exception:
                    pass


# ================= ОТМЕНА ЗАПИСИ =================

@router.callback_query(F.data == "exp:cancel")
async def cancel_expense_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Ввод траты отменён.")
    await cb.answer()


@router.callback_query(F.data.startswith("exp:undo:"))
async def undo_expense_cb(cb: CallbackQuery, bot: Bot):
    _, _, row_str, date_str, amount_str = cb.data.split(":", 4)
    deleted_row = await asyncio.to_thread(
        sheets_client.undo_expense,
        int(row_str),
        date_str,
        float(amount_str),
    )
    if not deleted_row:
        await cb.answer("Запись уже удалена или не найдена в таблице.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    refunded_cc = await refund_credit_card_by_row(int(row_str), date_str, float(amount_str))
    orig_lines = [line for line in (cb.message.text or "").splitlines() if line.startswith("• ")]
    details = "\n".join(orig_lines)
    cc_back = (
        f"\n• Баланс <b>{html.escape(refunded_cc['name'])}</b> восстановлен: <b>{fmt_rub(refunded_cc['available'])} ₽</b>"
        if refunded_cc
        else ""
    )

    await cb.message.edit_text(
        f"↩️ <b>Запись отменена и удалена из таблицы</b> (строка {deleted_row})\n{details}{cc_back}",
        parse_mode="HTML",
    )
    await cb.answer("Запись удалена!")
    if details:
        await notify_partner(bot, cb.from_user.id, f"🗑 <b>Отмена траты</b>\n{details}")


# ================= ПОШАГОВЫЙ ВВОД (КНОПКА «💸 Траты») =================

@router.message(F.text == "💸 Траты")
async def start_expense(message: Message, state: FSMContext):
    await state.clear()
    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    top_cats = await get_top_expense_categories(cats, limit=8)
    await state.update_data(
        all_cats=cats,
        top_cats=top_cats,
        date=datetime.now().strftime("%d.%m.%Y"),
    )
    await state.set_state(ExpenseFSM.category)
    kb = _build_categories_kb(cats, top_cats=top_cats, show_all=False, prefix="exp:cat")
    await message.answer("📂 <b>Выберите категорию:</b>", reply_markup=kb, parse_mode="HTML")


@router.callback_query(ExpenseFSM.category, F.data == "exp:cat:all")
async def show_all_step_categories(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    cats = data.get("all_cats") or await asyncio.to_thread(sheets_client.get_expense_categories)
    kb = _build_categories_kb(cats, show_all=True, prefix="exp:cat")
    await cb.message.edit_text("📂 <b>Все категории:</b>", reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(ExpenseFSM.category, F.data.startswith("exp:cat:"))
async def pick_step_category(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    cats = data.get("all_cats") or await asyncio.to_thread(sheets_client.get_expense_categories)
    cat = cats[idx]
    await state.update_data(category=cat)
    await state.set_state(ExpenseFSM.desc)
    await cb.message.edit_text(
        f"Категория: <b>{html.escape(cat)}</b>\n\n📝 Введите описание покупки (например: <i>«Пятёрочка»</i> или <i>«Кофе»</i>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(ExpenseFSM.desc)
async def input_step_desc(message: Message, state: FSMContext):
    desc = (message.text or "").strip()
    if not desc:
        await message.answer("Введите описание:")
        return
    await state.update_data(desc=desc[:100])
    await state.set_state(ExpenseFSM.amount)
    await message.answer(
        "💵 Введите сумму (число, без ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
    )


@router.message(ExpenseFSM.amount)
async def input_step_amount(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите положительное число:")
        return
    amt_val = int(val) if val.is_integer() else round(val, 2)
    await state.update_data(amount=amt_val)
    await state.set_state(ExpenseFSM.payment)
    rows = [[InlineKeyboardButton(text=pm, callback_data=f"exp:pay:{i}")] for i, pm in enumerate(PAYMENT_METHODS)]
    rows.append(cancel_row())
    await message.answer(
        f"Сумма: <b>{amt_val} ₽</b>\n\n💳 Выберите способ оплаты:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )


@router.callback_query(ExpenseFSM.payment, F.data.startswith("exp:pay:"))
async def pick_step_payment(cb: CallbackQuery, state: FSMContext):
    pm = PAYMENT_METHODS[int(cb.data.split(":")[-1])]
    await state.update_data(payment=pm, cc_card=None)
    if pm == "Кредитная карта":
        cards = await get_credit_cards()
        if cards:
            await state.set_state(ExpenseFSM.cc_pick)
            rows = [
                [InlineKeyboardButton(text=f"💳 {c['name']} (ост. {fmt_rub(c['available'])} ₽)", callback_data=f"exp:cc:{c['id']}")]
                for c in cards
            ]
            rows.append(cancel_row())
            await cb.message.edit_text("💳 Выберите кредитную карту:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
            await cb.answer()
            return

    await state.set_state(ExpenseFSM.note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="exp:skipnote")],
        cancel_row(),
    ])
    await cb.message.edit_text("💬 Примечание (или нажмите «Пропустить»):", reply_markup=kb)
    await cb.answer()


@router.callback_query(ExpenseFSM.cc_pick, F.data.startswith("exp:cc:"))
async def pick_step_cc(cb: CallbackQuery, state: FSMContext):
    card = await get_credit_card_by_id(int(cb.data.split(":")[-1]))
    await state.update_data(cc_card=card)
    await state.set_state(ExpenseFSM.note)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data="exp:skipnote")],
        cancel_row(),
    ])
    await cb.message.edit_text(
        f"Карта: <b>{html.escape(card['name'])}</b>\n\n💬 Примечание (или нажмите «Пропустить»):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(ExpenseFSM.note, F.data == "exp:skipnote")
async def skip_step_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    await _save_expense_final(cb, state, bot, data, note="")
    await cb.answer("Записано!")


@router.message(ExpenseFSM.note)
async def input_step_note(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    await _save_expense_final(message, state, bot, data, note=(message.text or "").strip())


# ================= КАРТОЧКА БЫСТРОГО ПОДТВЕРЖДЕНИЯ + ПРАВКА НА ЛЕТУ =================

def _render_quick_confirm_card(data: dict, header: str = "⚡ <b>Проверьте трату перед записью</b>") -> tuple[str, InlineKeyboardMarkup]:
    cc = data.get("cc_card")
    pay_disp = f"{data['payment']} ({cc['name']})" if cc else data["payment"]
    if data["payment"] == "Кредитная карта" and not cc:
        pay_disp += " <i>(карта не выбрана)</i>"

    text = (
        f"{header}\n\n"
        f"• Дата: <b>{data['date']}</b>\n"
        f"• Категория: <b>{html.escape(data['category'])}</b>\n"
        f"• Описание: <b>{html.escape(data['desc'])}</b>\n"
        f"• Сумма: <b>{data['amount']} ₽</b>\n"
        f"• Оплата: <b>{html.escape(pay_disp)}</b>"
    )
    if data.get("note"):
        text += f"\n• Примечание: <i>{html.escape(data['note'])}</i>"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Записать в «Траты»", callback_data="exp:qok")],
        [
            InlineKeyboardButton(text="✏️ Сумма", callback_data="exp:qe:amt"),
            InlineKeyboardButton(text="📂 Категория", callback_data="exp:qe:cat"),
            InlineKeyboardButton(text="💳 Оплата", callback_data="exp:qe:pay"),
        ],
        cancel_row(),
    ])
    return text, kb


@router.callback_query(ExpenseFSM.quick_confirm, F.data == "exp:qok")
async def quick_confirm_save_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    if data.get("payment") == "Кредитная карта" and not data.get("cc_card"):
        cards = await get_credit_cards()
        if len(cards) == 1:
            data["cc_card"] = cards[0]
        elif len(cards) > 1:
            await state.set_state(ExpenseFSM.quick_edit_cc)
            rows = [
                [InlineKeyboardButton(text=f"💳 {c['name']} (ост. {fmt_rub(c['available'])} ₽)", callback_data=f"exp:qcc:{c['id']}")]
                for c in cards
            ]
            rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="exp:qback")])
            await cb.message.edit_text("💳 Уточните, с какой кредитной карты списать:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
            await cb.answer()
            return

    await _save_expense_final(cb, state, bot, data, note=data.get("note", ""))
    await cb.answer("Записано!")


@router.callback_query(F.data == "exp:qback")
async def quick_edit_back_cb(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(ExpenseFSM.quick_confirm)
    text, kb = _render_quick_confirm_card(data)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_confirm, F.data == "exp:qe:amt")
async def quick_edit_amt_prompt(cb: CallbackQuery, state: FSMContext):
    await state.set_state(ExpenseFSM.quick_edit_amt)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="exp:qback")]])
    await cb.message.edit_text("✏️ Введите правильную сумму (число):", reply_markup=kb)
    await cb.answer()


@router.message(ExpenseFSM.quick_edit_amt)
async def quick_edit_amt_save(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите положительное число:")
        return
    amt_val = int(val) if val.is_integer() else round(val, 2)
    await state.update_data(amount=amt_val)
    await state.set_state(ExpenseFSM.quick_confirm)
    data = await state.get_data()
    text, kb = _render_quick_confirm_card(data)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(ExpenseFSM.quick_confirm, F.data == "exp:qe:cat")
async def quick_edit_cat_prompt(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    cats = data.get("all_cats") or await asyncio.to_thread(sheets_client.get_expense_categories)
    await state.update_data(all_cats=cats)
    await state.set_state(ExpenseFSM.quick_edit_cat)
    kb = _build_categories_kb(cats, show_all=True, prefix="exp:qcat", back_cb="exp:qback")
    await cb.message.edit_text("📂 Выберите нужную категорию:", reply_markup=kb)
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_edit_cat, F.data.startswith("exp:qcat:"))
async def quick_edit_cat_save(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    cats = data.get("all_cats") or await asyncio.to_thread(sheets_client.get_expense_categories)
    await state.update_data(category=cats[idx])
    await state.set_state(ExpenseFSM.quick_confirm)
    text, kb = _render_quick_confirm_card(await state.get_data())
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Категория обновлена")


@router.callback_query(ExpenseFSM.quick_confirm, F.data == "exp:qe:pay")
async def quick_edit_pay_prompt(cb: CallbackQuery, state: FSMContext):
    await state.set_state(ExpenseFSM.quick_edit_pay)
    rows = [[InlineKeyboardButton(text=pm, callback_data=f"exp:qpay:{i}")] for i, pm in enumerate(PAYMENT_METHODS)]
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="exp:qback")])
    await cb.message.edit_text("💳 Выберите способ оплаты:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_edit_pay, F.data.startswith("exp:qpay:"))
async def quick_edit_pay_save(cb: CallbackQuery, state: FSMContext):
    pm = PAYMENT_METHODS[int(cb.data.split(":")[-1])]
    await state.update_data(payment=pm, cc_card=None)
    if pm == "Кредитная карта":
        cards = await get_credit_cards()
        if cards:
            await state.set_state(ExpenseFSM.quick_edit_cc)
            rows = [
                [InlineKeyboardButton(text=f"💳 {c['name']} (ост. {fmt_rub(c['available'])} ₽)", callback_data=f"exp:qcc:{c['id']}")]
                for c in cards
            ]
            rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="exp:qback")])
            await cb.message.edit_text("💳 Выберите кредитную карту:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
            await cb.answer()
            return
    await state.set_state(ExpenseFSM.quick_confirm)
    text, kb = _render_quick_confirm_card(await state.get_data())
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_edit_cc, F.data.startswith("exp:qcc:"))
async def quick_edit_cc_save(cb: CallbackQuery, state: FSMContext):
    card = await get_credit_card_by_id(int(cb.data.split(":")[-1]))
    await state.update_data(payment="Кредитная карта", cc_card=card)
    await state.set_state(ExpenseFSM.quick_confirm)
    text, kb = _render_quick_confirm_card(await state.get_data())
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= ПОПОЛНЕНИЕ / ПОГАШЕНИЕ КРЕДИТКИ (ТЕКСТ И ГОЛОС) =================

async def _open_cc_repay_flow(target_msg: Message, state: FSMContext, rep: dict, cards: list[dict], heard_text: str | None = None):
    if not cards:
        await target_msg.answer("У вас ещё не добавлены кредитные карты (смотрите «📊 Сводка бюджета → 💳 Кредитные карты»).")
        return

    card = rep["card"]
    if not card and len(cards) == 1:
        card = cards[0]

    heard_line = f"🎙 <i>«{html.escape(heard_text)}»</i>\n\n" if heard_text else ""
    amt = rep["amount"]
    is_full = rep["is_full"]

    if not card:
        await state.set_state(ExpenseFSM.cc_repay_confirm)
        await state.update_data(rep_amt=amt, rep_full=is_full, rep_min=rep["is_min_pay"])
        rows = [
            [InlineKeyboardButton(
                text=f"💳 {c['name']} (долг {fmt_rub(c['spent'])} ₽)",
                callback_data=f"exp:ccpick:{c['id']}",
            )]
            for c in cards
        ]
        rows.append(cancel_row())
        amt_s = "весь долг" if is_full else f"<b>{fmt_rub(amt)} ₽</b>"
        await target_msg.answer(
            f"{heard_line}💳 <b>Пополнение / погашение кредитной карты</b>\n"
            f"• Сумма: {amt_s}\n\nВыберите, какую карту пополнить:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML",
        )
        return

    await _show_cc_repay_confirm(target_msg, state, card, amt, is_full, rep["is_min_pay"], heard_line=heard_line)


async def _show_cc_repay_confirm(
    target: Message | CallbackQuery,
    state: FSMContext,
    card: dict,
    amt: float | None,
    is_full: bool,
    is_min_pay: bool,
    heard_line: str = "",
):
    await state.set_state(ExpenseFSM.cc_repay_confirm)
    await state.update_data(rep_card_id=card["id"], rep_amt=amt, rep_full=is_full, rep_min=is_min_pay)

    pay_val = card["spent"] if is_full else float(amt or 0)
    new_debt = max(0.0, card["spent"] - pay_val)
    new_avail = card["credit_limit"] - new_debt
    kind_lbl = "Минимальный платёж" if is_min_pay else ("Полное закрытие" if is_full else "Пополнение кредитки")

    text = (
        f"{heard_line}💳 <b>{kind_lbl}: {html.escape(card['name'])}</b>\n\n"
        f"• Текущий долг: <b>{fmt_rub(card['spent'])} ₽</b>\n"
        f"• К погашению: <b>{fmt_rub(pay_val)} ₽</b>\n"
        f"• Останется долга: <b>{fmt_rub(new_debt)} ₽</b> (доступно: {fmt_rub(new_avail)} ₽)\n\n"
        "<i>В лист «Траты» платёж не дублируется, чтобы не удваивать расходы.</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить погашение", callback_data="exp:ccrep:ok")],
        cancel_row(),
    ])
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(ExpenseFSM.cc_repay_confirm, F.data.startswith("exp:ccpick:"))
async def cc_repay_pick_card_cb(cb: CallbackQuery, state: FSMContext):
    card = await get_credit_card_by_id(int(cb.data.split(":")[-1]))
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    data = await state.get_data()
    await _show_cc_repay_confirm(cb, state, card, data.get("rep_amt"), bool(data.get("rep_full")), bool(data.get("rep_min")))
    await cb.answer()


@router.callback_query(ExpenseFSM.cc_repay_confirm, F.data == "exp:ccrep:ok")
async def cc_repay_execute_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    card_id = data.get("rep_card_id")
    repay_amt = None if data.get("rep_full") else data.get("rep_amt")
    await state.clear()

    upd_card, actual = await repay_credit_card(card_id, repay_amt)
    if not upd_card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Записать проценты / комиссию в «Траты»", callback_data=f"exp:ccint:{upd_card['id']}")],
    ])
    msg = (
        f"✅ <b>Кредитная карта пополнена: {html.escape(upd_card['name'])}</b>\n"
        f"• Погашено: <b>{fmt_rub(actual)} ₽</b>\n"
        f"• Остаток долга: <b>{fmt_rub(upd_card['spent'])} ₽</b>\n"
        f"• Доступно: <b>{fmt_rub(upd_card['available'])} ₽</b>"
    )
    await cb.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Погашение учтено!")
    await notify_partner(bot, cb.from_user.id, msg)


@router.callback_query(F.data.startswith("exp:ccint:"))
async def cc_interest_prompt_cb(cb: CallbackQuery, state: FSMContext):
    card = await get_credit_card_by_id(int(cb.data.split(":")[-1]))
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    await state.set_state(ExpenseFSM.cc_repay_interest)
    await state.update_data(int_card_name=card["name"])
    await cb.message.answer(
        f"💸 Введите сумму процентов / комиссии по <b>{html.escape(card['name'])}</b> (число, без ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_row()]),
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(ExpenseFSM.cc_repay_interest)
async def cc_interest_save_msg(message: Message, state: FSMContext, bot: Bot):
    raw = (message.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите положительное число:")
        return
    data = await state.get_data()
    card_name = data.get("int_card_name", "Кредитка")
    amt_val = int(val) if val.is_integer() else round(val, 2)
    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    cat = "Прочее" if "Прочее" in cats else cats[-1]
    await _save_expense_final(
        message,
        state,
        bot,
        {
            "date": datetime.now().strftime("%d.%m.%Y"),
            "category": cat,
            "desc": f"Проценты / комиссия ({card_name})",
            "amount": amt_val,
            "payment": "Банковская карта",
            "cc_card": None,
        },
        note="Проценты по кредитной карте",
    )


# ================= ОБЩИЙ ОБРАБОТЧИК БЫСТРОГО ТЕКСТА, ГОЛОСА И QR-ЧЕКОВ =================

async def _handle_free_text_input(message: Message, state: FSMContext, raw_text: str, heard_text: str | None = None):
    cards = await get_credit_cards()

    # 1. Сначала проверяем пополнение / минимальный платёж кредитки
    rep = parse_cc_repayment(raw_text, cards)
    if rep:
        await _open_cc_repay_flow(message, state, rep, cards, heard_text=heard_text)
        return

    # 2. Иначе разбираем как быструю трату
    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    mem_cat = await guess_category_from_memory(raw_text, cats)
    parsed = parse_quick_expense_v2(raw_text, cats, cards, memory_category=mem_cat)
    if not parsed:
        if heard_text:
            await message.answer(
                f"🎙 Распознано: <i>«{html.escape(heard_text)}»</i>\n\n"
                "Не удалось найти сумму и описание траты. Попробуйте, например:\n"
                "<i>«продукты две триста т-банк»</i> или <i>«пополнить кредитку альфа пять тысяч»</i>.",
                parse_mode="HTML",
            )
        return

    if parsed.get("currency") and parsed.get("orig_amount"):
        conv = await convert_to_rub(parsed["orig_amount"], parsed["currency"])
        if conv:
            rub_amt, rate = conv
            parsed["amount"] = int(round(rub_amt))
            cur_note = f"{parsed['orig_amount']} {parsed['currency']} (курс {rate} ₽)"
            parsed["note"] = f"{parsed['note']} · {cur_note}" if parsed.get("note") else cur_note
        else:
            await message.answer(
                f"⚠️ Не удалось получить курс <b>{parsed['currency']}</b>. Попробуйте позже или введите сумму в рублях.",
                parse_mode="HTML",
            )
            return

    parsed["all_cats"] = cats
    await state.set_state(ExpenseFSM.quick_confirm)
    await state.update_data(**parsed)
    hdr = f"🎙 <i>«{html.escape(heard_text)}»</i>\n\n⚡ <b>Проверьте трату</b>" if heard_text else "⚡ <b>Проверьте трату перед записью</b>"
    text, kb = _render_quick_confirm_card(parsed, header=hdr)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.voice)
async def voice_expense_handler(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        return

    fd, ogg_path = tempfile.mkstemp(prefix="voice_", suffix=".ogg")
    os.close(fd)
    try:
        steps = ["Скачиваю голосовое", "Распознаю русскую речь", "Анализирую сумму и карту"]
        async with LiveLoader(message, "Обрабатываю голосовое", steps, action=ChatAction.TYPING) as ldr:
            file = await bot.get_file(message.voice.file_id)
            await bot.download_file(file.file_path, destination=ogg_path)
            raw_speech = await transcribe_voice_ogg(ogg_path)
            normalized = normalize_spoken_numbers(raw_speech)
            await ldr.delete()
    except Exception:
        await message.answer("⚠️ Не удалось распознать голосовое сообщение. Попробуйте сказать чуть чётче или написать текстом.")
        return
    finally:
        if os.path.exists(ogg_path):
            os.remove(ogg_path)

    await _handle_free_text_input(message, state, normalized, heard_text=raw_speech)


@router.message(F.photo)
async def qr_receipt_photo_handler(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        return

    fd, img_path = tempfile.mkstemp(prefix="qr_", suffix=".jpg")
    os.close(fd)
    try:
        steps = ["Загружаю фото чека", "Ищу QR-код ФНС", "Читаю сумму и дату"]
        async with LiveLoader(message, "Сканирую чек", steps, action=ChatAction.TYPING) as ldr:
            photo = message.photo[-1]
            file = await bot.get_file(photo.file_id)
            await bot.download_file(file.file_path, destination=img_path)
            res = await decode_receipt_qr(img_path)
            await ldr.delete()
    finally:
        if os.path.exists(img_path):
            os.remove(img_path)

    if not res.get("ok"):
        await message.answer("📷 QR-код кассового чека на фото не найден. Сфотографируйте код крупнее и ровнее.")
        return

    caption = (message.caption or "").strip()
    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    cards = await get_credit_cards()
    mem_cat = await guess_category_from_memory(caption, cats) if caption else None

    if caption:
        parsed = parse_quick_expense_v2(f"{caption} {res['amount']}", cats, cards, memory_category=mem_cat)
    else:
        parsed = None

    data = {
        "date": res["date"],
        "category": parsed["category"] if parsed else ("Продукты питания" if "Продукты питания" in cats else cats[0]),
        "desc": parsed["desc"] if parsed else "Покупка по чеку",
        "amount": res["amount"],
        "payment": parsed["payment"] if parsed else "Банковская карта",
        "cc_card": parsed["cc_card"] if parsed else None,
        "note": f"QR чек (ФД {res['fd']})" if res.get("fd") else "QR чек",
        "all_cats": cats,
    }
    await state.set_state(ExpenseFSM.quick_confirm)
    await state.update_data(**data)
    text, kb = _render_quick_confirm_card(data, header="🧾 <b>Чек распознан по QR-коду</b>")
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text)
async def quick_text_expense_handler(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    await _handle_free_text_input(message, state, message.text or "")
