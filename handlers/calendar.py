import asyncio
import math
from datetime import datetime
from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS
from database import (
    get_or_create_payment_event,
    get_payment_event_by_id,
    set_payment_event_paid,
    set_payment_event_logged,
)
from notifier import notify_partner
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))


class EarlyRepayFSM(StatesGroup):
    amount = State()
    confirm = State()


def get_calendar_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔥 Ближайшие 7 дней", callback_data="cal:view:7"),
            InlineKeyboardButton(text="🗓 На 30 дней", callback_data="cal:view:30"),
        ],
        [
            InlineKeyboardButton(text="🏦 Кредиты и ипотека", callback_data="cal:view:loan"),
            InlineKeyboardButton(text="🔄 Подписки", callback_data="cal:view:sub"),
        ],
        [
            InlineKeyboardButton(text="✅ Отметить оплату", callback_data="cal:paymenu"),
            InlineKeyboardButton(text="🧮 Досрочное погашение", callback_data="cal:early"),
        ],
    ])


def get_payment_action_kb(event_id: int, kind: str, paid: bool = False, logged: bool = False) -> InlineKeyboardMarkup:
    buttons = []
    if kind == "loan" and not paid:
        buttons.append([InlineKeyboardButton(
            text="✅ Оплачено (+1 мес.)",
            callback_data=f"pay:mark:{event_id}",
        )])
    if not logged:
        buttons.append([InlineKeyboardButton(
            text="💸 Записать в Траты",
            callback_data=f"pay:exp:{event_id}",
        )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def format_days_badge(days_left: int) -> str:
    if days_left == 0:
        return "🔴 <b>СЕГОДНЯ</b>"
    if days_left == 1:
        return "🟠 <b>Завтра</b>"
    if days_left <= 3:
        return f"🟡 Через {days_left} дн."
    return f"⚪️ Через {days_left} дн."


def render_payments_list(payments: list[dict], title: str) -> str:
    if not payments:
        return f"📅 <b>{title}</b>\n\nЗапланированных списаний за этот период нет."

    total = sum(p["amount_num"] for p in payments)
    total_fmt = f"{int(round(total)):,}".replace(",", " ")

    lines = [f"📅 <b>{title}</b>", ""]
    for p in payments:
        icon = "🏦" if p["kind"] == "loan" else "🔄"
        date_str = p["due_date"].strftime("%d.%m")
        badge = format_days_badge(p["days_left"])
        sub_info = f" ({p['subtitle']})" if p["subtitle"] else ""
        extra_info = f"\n   <i>{p['extra']}</i>" if p["extra"] else ""
        lines.append(
            f"{icon} <b>{p['name']}</b>{sub_info}\n"
            f"   {badge} ({date_str}) — <b>{p['amount_str']}</b>{extra_info}"
        )

    lines.append("")
    lines.append(f"💰 <b>Итого по списку: {total_fmt} ₽</b>")
    return "\n".join(lines)


def calc_early_repayment_effect(
    debt: float, monthly_pay: float, rate_pct: float, rem_months: int, extra: float
) -> list[str]:
    new_debt = max(0.0, debt - extra)
    if new_debt <= 0:
        return ["🎉 <b>Договор будет полностью закрыт!</b>"]

    if rate_pct <= 0.01:
        if monthly_pay > 0:
            eq_months = extra / monthly_pay
            return [f"• Эквивалентно <b>~{eq_months:.1f}</b> ежем. платежам (рассрочка без процентов)."]
        return []

    i = (rate_pct / 100.0) / 12.0
    lines = []

    # 1. Вариант с сокращением срока
    if monthly_pay > new_debt * i and i > 0:
        n_new = -math.log(1.0 - (new_debt * i) / monthly_pay) / math.log(1.0 + i)
        saved_m = max(0.0, rem_months - n_new)
        saved_interest = max(0.0, saved_m * monthly_pay - extra)
        if saved_m >= 0.4:
            sm_fmt = f"{saved_m:.1f}".rstrip("0").rstrip(".")
            si_fmt = f"{int(round(saved_interest)):,}".replace(",", " ")
            lines.append(
                f"• Если сократить срок: минус <b>~{sm_fmt} мес.</b>, экономия на процентах <b>~{si_fmt} ₽</b>"
            )

    # 2. Вариант с уменьшением ежемесячного платежа
    if rem_months > 0 and i > 0:
        factor = (i * ((1.0 + i) ** rem_months)) / (((1.0 + i) ** rem_months) - 1.0)
        new_pay = new_debt * factor
        diff_pay = max(0.0, monthly_pay - new_pay)
        saved_interest_pay = max(0.0, diff_pay * rem_months - extra)
        if diff_pay >= 10:
            np_fmt = f"{int(round(new_pay)):,}".replace(",", " ")
            dp_fmt = f"{int(round(diff_pay)):,}".replace(",", " ")
            si2_fmt = f"{int(round(saved_interest_pay)):,}".replace(",", " ")
            lines.append(
                f"• Если снизить платёж: станет <b>~{np_fmt} ₽/мес.</b> (-{dp_fmt} ₽), экономия <b>~{si2_fmt} ₽</b>"
            )

    return lines


@router.message(F.text == "📅 Календарь платежей")
async def show_calendar_default(message: Message, state: FSMContext):
    await state.clear()
    payments = await asyncio.to_thread(sheets_client.get_upcoming_payments)
    within_7 = [p for p in payments if p["days_left"] <= 7]
    text = render_payments_list(within_7, "Ближайшие платежи (на 7 дней)")
    await message.answer(text, reply_markup=get_calendar_kb(), parse_mode="HTML")


@router.callback_query(F.data.startswith("cal:view:"))
async def switch_calendar_view(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    mode = cb.data.split(":")[-1]
    payments = await asyncio.to_thread(sheets_client.get_upcoming_payments)

    if mode == "7":
        filtered = [p for p in payments if p["days_left"] <= 7]
        title = "Ближайшие платежи (на 7 дней)"
    elif mode == "30":
        filtered = payments
        title = "Все активные платежи (на 30 дней)"
    elif mode == "loan":
        filtered = [p for p in payments if p["kind"] == "loan"]
        title = "Кредиты, ипотека и рассрочки"
    else:
        filtered = [p for p in payments if p["kind"] == "sub"]
        title = "Регулярные подписки"

    text = render_payments_list(filtered, title)
    try:
        await cb.message.edit_text(text, reply_markup=get_calendar_kb(), parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


# ================= ДОСРОЧНОЕ ПОГАШЕНИЕ =================

@router.callback_query(F.data == "cal:early")
async def start_early_repayment(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    loans = await asyncio.to_thread(sheets_client.get_active_loans)
    if not loans:
        await cb.answer("Активных кредитов и рассрочек не найдено.", show_alert=True)
        return

    await state.update_data(loans=loans)
    rows = [
        [InlineKeyboardButton(
            text=f"🏦 {ln['name']} (долг {ln['debt_str']})",
            callback_data=f"early:pick:{idx}",
        )]
        for idx, ln in enumerate(loans)
    ]
    rows.append([InlineKeyboardButton(text="◀️ Назад к календарю", callback_data="cal:view:7")])

    await cb.message.edit_text(
        "🧮 <b>Калькулятор и запись досрочного погашения</b>\n\n"
        "Выберите ипотеку, кредит или рассрочку:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("early:pick:"))
async def pick_early_loan(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    loans = data.get("loans") or await asyncio.to_thread(sheets_client.get_active_loans)
    loan = loans[idx]

    await state.update_data(selected_loan=loan)
    await state.set_state(EarlyRepayFSM.amount)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cal:view:7")],
    ])
    await cb.message.edit_text(
        f"🏦 <b>{loan['name']}</b> ({loan['bank']})\n"
        f"• Текущий остаток долга: <b>{loan['debt_str']}</b>\n"
        f"• Ежемесячный платёж: <b>{loan['monthly_str']}</b>\n"
        f"• Ставка: <b>{loan['rate_str'] or '0%'}</b> | Осталось: <b>{loan['rem_months']} мес.</b>\n"
        f"• Уже досрочно погашено: <b>{loan['early_str']}</b>\n\n"
        "💵 Введите сумму досрочного погашения (только число, без знака ₽):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(EarlyRepayFSM.amount)
async def input_early_amount(message: Message, state: FSMContext):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        amount = float(raw)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректную положительную сумму:")
        return

    amount_val = int(amount) if amount.is_integer() else round(amount, 2)
    data = await state.get_data()
    loan = data["selected_loan"]

    new_debt = max(0.0, loan["debt_num"] - amount_val)
    new_early = loan["early_num"] + amount_val
    amt_fmt = f"{int(round(amount_val)):,}".replace(",", " ")
    new_debt_fmt = f"{int(round(new_debt)):,}".replace(",", " ")
    new_early_fmt = f"{int(round(new_early)):,}".replace(",", " ")

    effect_lines = calc_early_repayment_effect(
        loan["debt_num"],
        loan["monthly_num"],
        loan["rate_num"],
        loan["rem_months"],
        amount_val,
    )

    await state.update_data(early_amount=amount_val)
    await state.set_state(EarlyRepayFSM.confirm)

    lines = [
        f"🧮 <b>Расчёт досрочного погашения: {loan['name']}</b>",
        "",
        f"• Сумма взноса: <b>{amt_fmt} ₽</b>",
        f"• Всего досрочно будет: <b>{new_early_fmt} ₽</b>",
        f"• Новый остаток долга: <b>{new_debt_fmt} ₽</b>",
    ]
    if effect_lines:
        lines.append("")
        lines.append("<b>Выгода от досрочного взноса:</b>")
        lines.extend(effect_lines)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅➕ В «Рассрочки» и в «Траты»", callback_data="early:save:both")],
        [InlineKeyboardButton(text="✅ Только в «Рассрочки»", callback_data="early:save:only")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cal:view:7")],
    ])
    await message.answer("\n".join(lines), reply_markup=kb, parse_mode="HTML")


@router.callback_query(EarlyRepayFSM.confirm, F.data.startswith("early:save:"))
async def confirm_early_repayment(cb: CallbackQuery, state: FSMContext, bot: Bot):
    mode = cb.data.split(":")[-1]  # only | both
    data = await state.get_data()
    loan = data["selected_loan"]
    amount_val = data["early_amount"]
    await state.clear()

    res = await asyncio.to_thread(sheets_client.add_early_repayment, loan["row"], amount_val)
    amt_fmt = f"{int(round(amount_val)):,}".replace(",", " ")

    exp_line = ""
    if mode == "both":
        cat, pay_method = await asyncio.to_thread(
            sheets_client.resolve_payment_expense_meta, "loan", loan["name"]
        )
        today_str = datetime.now().strftime("%d.%m.%Y")
        exp_row = await asyncio.to_thread(
            sheets_client.add_expense,
            today_str,
            cat,
            f"Досрочное погашение: {loan['name']}",
            amount_val,
            pay_method,
            "Досрочное погашение из бота",
        )
        exp_line = f"\n• Расход записан в «Траты» (строка {exp_row}, категория «{cat}»)"

    msg = (
        f"✅ <b>Досрочное погашение записано!</b>\n\n"
        f"🏦 <b>{res['name']}</b>\n"
        f"• Внесено: <b>{amt_fmt} ₽</b>\n"
        f"• Всего досрочно погашено: <b>{res['early_str']}</b>\n"
        f"• Новый остаток долга: <b>{res['debt_str']}</b>{exp_line}"
    )
    await cb.message.edit_text(msg, parse_mode="HTML")
    await cb.answer("Досрочное погашение сохранено!")

    await notify_partner(
        bot,
        cb.from_user.id,
        f"🧮 <b>Досрочное погашение</b>\n"
        f"• Договор: <b>{res['name']}</b>\n"
        f"• Сумма взноса: <b>{amt_fmt} ₽</b>\n"
        f"• Новый остаток долга: <b>{res['debt_str']}</b>{exp_line}",
    )


# ================= ОТМЕТКА ЕЖЕМЕСЯЧНЫХ ПЛАТЕЖЕЙ =================

@router.callback_query(F.data == "cal:paymenu")
async def open_payment_select_menu(cb: CallbackQuery):
    payments = await asyncio.to_thread(sheets_client.get_upcoming_payments)
    if not payments:
        await cb.answer("Нет активных платежей.", show_alert=True)
        return

    rows = []
    for p in payments[:12]:
        ev = await get_or_create_payment_event(
            p["kind"], p["name"], p["subtitle"], p["amount_num"], p["due_date"].isoformat()
        )
        icon = "🏦" if p["kind"] == "loan" else "🔄"
        mark = " ✅" if ev["paid_at"] else ""
        date_str = p["due_date"].strftime("%d.%m")
        rows.append([InlineKeyboardButton(
            text=f"{icon} {p['name']} ({date_str}) — {p['amount_str']}{mark}",
            callback_data=f"pay:open:{ev['id']}",
        )])
    rows.append([InlineKeyboardButton(text="◀️ Назад к календарю", callback_data="cal:view:7")])

    await cb.message.edit_text(
        "✅ <b>Выберите платёж для отметки оплаты:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pay:open:"))
async def open_single_payment_card(cb: CallbackQuery):
    event_id = int(cb.data.split(":")[-1])
    ev = await get_payment_event_by_id(event_id)
    if not ev:
        await cb.answer("Платёж не найден.", show_alert=True)
        return

    icon = "🏦" if ev["kind"] == "loan" else "🔄"
    amt_val = int(ev["amount"]) if float(ev["amount"]).is_integer() else ev["amount"]
    due_fmt = datetime.strptime(ev["due_date"], "%Y-%m-%d").strftime("%d.%m.%Y")
    status_lines = []
    if ev["paid_at"]:
        status_lines.append("• Статус графика: <b>Оплачено ✅</b>")
    if ev["logged_expense"]:
        status_lines.append("• Лист «Траты»: <b>Записано ✅</b>")

    kb = get_payment_action_kb(ev["id"], ev["kind"], bool(ev["paid_at"]), bool(ev["logged_expense"]))
    kb.inline_keyboard.append([InlineKeyboardButton(text="◀️ Назад к списку", callback_data="cal:paymenu")])

    extra = ("\n" + "\n".join(status_lines)) if status_lines else ""
    await cb.message.edit_text(
        f"{icon} <b>{ev['item_name']}</b>\n"
        f"• Дата списания: {due_fmt}\n"
        f"• Сумма: <b>{amt_val} ₽</b>{extra}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pay:mark:"))
async def handle_mark_loan_paid(cb: CallbackQuery, bot: Bot):
    event_id = int(cb.data.split(":")[-1])
    ev = await get_payment_event_by_id(event_id)
    if not ev:
        await cb.answer("Платёж не найден.", show_alert=True)
        return
    if ev["paid_at"]:
        await cb.answer("Этот платёж уже отмечен как оплаченный!", show_alert=True)
        return

    res = await asyncio.to_thread(sheets_client.increment_loan_paid_months, ev["item_name"])
    if not res:
        await cb.answer("Не удалось найти договор на листе «Рассрочки».", show_alert=True)
        return

    await set_payment_event_paid(event_id)
    amt_val = int(ev["amount"]) if float(ev["amount"]).is_integer() else ev["amount"]

    info_text = (
        f"✅ <b>Платёж по графику отмечен!</b>\n\n"
        f"🏦 <b>{res['name']}</b> ({amt_val} ₽)\n"
        f"• Оплачено месяцев: <b>{res['paid_months']}</b>\n"
        f"• Осталось платежей: <b>{res['rem_months'] or '—'}</b>\n"
        f"• Остаток долга: <b>{res['debt_left'] or '—'}</b>"
    )
    kb = get_payment_action_kb(event_id, ev["kind"], paid=True, logged=bool(ev["logged_expense"]))
    await cb.message.edit_text(info_text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Счётчик оплаченных месяцев обновлён!")

    await notify_partner(
        bot,
        cb.from_user.id,
        f"✅ <b>Оплата по кредиту / рассрочке</b>\n"
        f"• Договор: <b>{res['name']}</b> ({amt_val} ₽)\n"
        f"• Оплачено месяцев: <b>{res['paid_months']}</b> (ост. {res['rem_months'] or '—'})",
    )


@router.callback_query(F.data.startswith("pay:exp:"))
async def handle_log_payment_expense(cb: CallbackQuery, bot: Bot):
    event_id = int(cb.data.split(":")[-1])
    ev = await get_payment_event_by_id(event_id)
    if not ev:
        await cb.answer("Платёж не найден.", show_alert=True)
        return
    if ev["logged_expense"]:
        await cb.answer("Этот платёж уже записан в лист «Траты»!", show_alert=True)
        return

    cat, pay_method = await asyncio.to_thread(
        sheets_client.resolve_payment_expense_meta, ev["kind"], ev["item_name"]
    )
    today_str = datetime.now().strftime("%d.%m.%Y")
    amt_val = int(ev["amount"]) if float(ev["amount"]).is_integer() else ev["amount"]

    row = await asyncio.to_thread(
        sheets_client.add_expense,
        today_str,
        cat,
        ev["item_name"],
        amt_val,
        pay_method,
        "Автоплатёж из календаря",
    )
    await set_payment_event_logged(event_id)

    kb = get_payment_action_kb(event_id, ev["kind"], paid=bool(ev["paid_at"]), logged=True)
    new_text = (cb.message.html_text or "") + f"\n\n💸 <b>Записано в «Траты»</b> (строка {row}, категория «{cat}»)"
    await cb.message.edit_text(new_text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Записано в Траты!")

    await notify_partner(
        bot,
        cb.from_user.id,
        f"💸 <b>Обязательный платёж внесён в «Траты»</b>\n"
        f"• Название: <b>{ev['item_name']}</b>\n"
        f"• Категория: {cat}\n"
        f"• Сумма: <b>{amt_val} ₽</b> ({pay_method})",
    )
