import asyncio
import logging
import os
import re
import tempfile
from datetime import datetime, timedelta

import speech_recognition as sr
from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, KOSTYA_ID, VIKA_ID
from database import (
    get_category_limit,
    get_credit_cards,
    get_credit_card_by_id,
    charge_credit_card,
    refund_credit_card_by_row,
)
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

PAYMENT_KEYWORDS = {
    "карта": "Банковская карта",
    "дебетовка": "Банковская карта",
    "кредитка": "Кредитная карта",
    "кк": "Кредитная карта",
    "нал": "Наличные",
    "наличка": "Наличные",
    "сбп": "СБП / Перевод",
    "перевод": "СБП / Перевод",
}

CC_KEYWORDS = {
    "альфа": "альфа",
    "альфабанк": "альфа",
    "альфа-банк": "альфа",
    "тинькофф": "т-банк",
    "тиньков": "т-банк",
    "тбанк": "т-банк",
    "т-банк": "т-банк",
}

MENU_BUTTONS = {
    "🎯 Цели на год",
    "💊 Лекарства",
    "💸 Траты", "💰 Зарплата", "🏦 Накопления", "✈️ Отпуск",
    "🛍 Желаемые покупки", "📅 Календарь платежей", "📊 Сводка бюджета", "📝 Заметки",
}


class ExpenseFSM(StatesGroup):
    date = State()
    category = State()
    desc = State()
    amount = State()
    payment = State()
    credit_card = State()
    note = State()
    quick_confirm = State()


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def cancel_kb() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(text="❌ Отмена", callback_data="exp:cancel")]


def get_date_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Сегодня", callback_data="exp:date:today"),
            InlineKeyboardButton(text="Вчера", callback_data="exp:date:yesterday"),
        ],
        cancel_kb(),
    ])


def get_categories_kb(categories: list[str]) -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(categories), 2):
        row = [
            InlineKeyboardButton(text=cat, callback_data=f"exp:cat:{i + j}")
            for j, cat in enumerate(categories[i:i + 2])
        ]
        rows.append(row)
    rows.append(cancel_kb())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_skip_kb(step: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ Пропустить", callback_data=f"exp:skip:{step}")],
        cancel_kb(),
    ])


def get_payment_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=pm, callback_data=f"exp:pay:{idx}")]
        for idx, pm in enumerate(PAYMENT_METHODS)
    ]
    rows.append(cancel_kb())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_credit_cards_kb(cards: list[dict], prefix: str = "exp:cc") -> InlineKeyboardMarkup:
    rows = []
    for c in cards:
        avail_str = fmt_rub(c["available"])
        rows.append([
            InlineKeyboardButton(
                text=f"💳 {c['name']} (ост. {avail_str} ₽)",
                callback_data=f"{prefix}:{c['id']}",
            )
        ])
    rows.append(cancel_kb())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_quick_confirm_kb(data: dict, cards: list[dict] | None = None) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="✅ Записать", callback_data="exp:quick:save")]]
    if data.get("payment") == "Кредитная карта" and cards:
        cc_row = []
        for c in cards:
            mark = "✅ " if data.get("cc_id") == c["id"] else "💳 "
            short_name = c["name"].replace(" Кредитная карта", "").replace(" кредитка", "")
            cc_row.append(InlineKeyboardButton(
                text=f"{mark}{short_name}",
                callback_data=f"exp:quick:setcc:{c['id']}",
            ))
        rows.append(cc_row)
    rows.append([
        InlineKeyboardButton(text="📂 Категория", callback_data="exp:quick:chcat"),
        InlineKeyboardButton(text="💳 Оплата", callback_data="exp:quick:chpay"),
    ])
    rows.append(cancel_kb())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def render_quick_confirm_text(data: dict) -> str:
    header = data.get("confirm_header") or "⚡ <b>Быстрая трата — проверьте:</b>"
    pay_line = data["payment"]
    if data["payment"] == "Кредитная карта":
        if data.get("cc_name"):
            avail = data.get("cc_available")
            avail_part = f" (ост. {fmt_rub(avail)} ₽)" if avail is not None else ""
            pay_line = f"Кредитная карта — <b>{data['cc_name']}</b>{avail_part}"
        else:
            pay_line = "Кредитная карта — <i>выберите карту ниже</i>"

    return (
        f"{header}\n"
        f"• Дата: {data['date']}\n"
        f"• Категория: <b>{data['category']}</b>\n"
        f"• Описание: {data['desc'] or '—'}\n"
        f"• Сумма: <b>{data['amount']} ₽</b>\n"
        f"• Оплата: {pay_line}"
    )


@router.callback_query(F.data == "exp:cancel")
async def cancel_expense(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Ввод траты отменён.")
    await cb.answer()


@router.message(F.text == "💸 Траты")
async def start_expense(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(ExpenseFSM.date)
    await message.answer(
        "📅 Выберите дату траты или введите вручную в формате <b>ДД.ММ.ГГГГ</b>:",
        reply_markup=get_date_kb(),
        parse_mode="HTML",
    )


async def ask_category(target: Message | CallbackQuery, state: FSMContext):
    categories = await asyncio.to_thread(sheets_client.get_expense_categories)
    await state.update_data(categories=categories)
    await state.set_state(ExpenseFSM.category)
    text = "📂 Выберите категорию:"
    kb = get_categories_kb(categories)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.callback_query(ExpenseFSM.date, F.data.startswith("exp:date:"))
async def process_date_cb(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split(":")[-1]
    dt = datetime.now() if choice == "today" else datetime.now() - timedelta(days=1)
    await state.update_data(date=dt.strftime("%d.%m.%Y"))
    await ask_category(cb, state)
    await cb.answer()


@router.message(ExpenseFSM.date)
async def process_date_text(message: Message, state: FSMContext):
    try:
        dt = datetime.strptime(message.text.strip(), "%d.%m.%Y")
    except ValueError:
        await message.answer("Неверный формат. Введите дату как <b>ДД.ММ.ГГГГ</b>:", parse_mode="HTML")
        return
    await state.update_data(date=dt.strftime("%d.%m.%Y"))
    await ask_category(message, state)


@router.callback_query(ExpenseFSM.category, F.data.startswith("exp:cat:"))
async def process_category(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    category = data["categories"][idx]
    await state.update_data(category=category)
    await state.set_state(ExpenseFSM.desc)
    await cb.message.edit_text(
        f"Категория: <b>{category}</b>\n\n📝 Введите описание (или нажмите «Пропустить»):",
        reply_markup=get_skip_kb("desc"),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(ExpenseFSM.desc, F.data == "exp:skip:desc")
async def skip_desc(cb: CallbackQuery, state: FSMContext):
    await state.update_data(desc="")
    await state.set_state(ExpenseFSM.amount)
    await cb.message.edit_text(
        "💵 Введите сумму (только число, без знака ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_kb()]),
    )
    await cb.answer()


@router.message(ExpenseFSM.desc)
async def process_desc(message: Message, state: FSMContext):
    await state.update_data(desc=message.text.strip())
    await state.set_state(ExpenseFSM.amount)
    await message.answer(
        "💵 Введите сумму (только число, без знака ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[cancel_kb()]),
    )


@router.message(ExpenseFSM.amount)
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
    await state.set_state(ExpenseFSM.payment)
    await message.answer("💳 Выберите способ оплаты:", reply_markup=get_payment_kb())


@router.callback_query(ExpenseFSM.payment, F.data.startswith("exp:pay:"))
async def process_payment(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    payment = PAYMENT_METHODS[idx]
    await state.update_data(payment=payment, cc_id=None, cc_name=None)

    if payment == "Кредитная карта":
        cards = await get_credit_cards()
        if cards:
            await state.set_state(ExpenseFSM.credit_card)
            await cb.message.edit_text(
                "💳 Выберите кредитную карту:",
                reply_markup=get_credit_cards_kb(cards, prefix="exp:cc"),
            )
            await cb.answer()
            return

    await state.set_state(ExpenseFSM.note)
    await cb.message.edit_text(
        f"Оплата: <b>{payment}</b>\n\n💬 Введите примечание (или нажмите «Пропустить»):",
        reply_markup=get_skip_kb("note"),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(ExpenseFSM.credit_card, F.data.startswith("exp:cc:"))
async def process_credit_card_choice(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return

    await state.update_data(
        cc_id=card["id"],
        cc_name=card["name"],
        cc_available=card["available"],
    )
    await state.set_state(ExpenseFSM.note)
    await cb.message.edit_text(
        f"Карта: <b>{card['name']}</b> (ост. {fmt_rub(card['available'])} ₽)\n\n"
        "💬 Введите примечание (или нажмите «Пропустить»):",
        reply_markup=get_skip_kb("note"),
        parse_mode="HTML",
    )
    await cb.answer()


async def save_expense_and_reply(target: Message | CallbackQuery, state: FSMContext, note: str, bot: Bot):
    data = await state.get_data()
    base_note = (note or data.get("preset_note", "")).strip()
    cc_id = data.get("cc_id")
    cc_name = data.get("cc_name")

    if data["payment"] == "Кредитная карта" and cc_name:
        tag = f"[{cc_name}]"
        final_note = f"{base_note} {tag}".strip() if tag not in base_note else base_note
    else:
        final_note = base_note

    row = await asyncio.to_thread(
        sheets_client.add_expense,
        data["date"],
        data["category"],
        data["desc"],
        data["amount"],
        data["payment"],
        final_note,
    )

    cc_balance_line = ""
    updated_card = None
    if data["payment"] == "Кредитная карта" and cc_id:
        updated_card = await charge_credit_card(
            cc_id, float(data["amount"]), row, data["date"], data["desc"]
        )
        if updated_card:
            cc_balance_line = (
                f"\n• Остаток по карте <b>{updated_card['name']}</b>: "
                f"<b>{fmt_rub(updated_card['available'])} ₽</b> из {fmt_rub(updated_card['credit_limit'])} ₽"
            )

    await state.clear()
    pay_display = f"{data['payment']} ({cc_name})" if cc_name else data["payment"]
    details = (
        f"• Дата: {data['date']}\n"
        f"• Категория: {data['category']}\n"
        f"• Описание: {data['desc'] or '—'}\n"
        f"• Сумма: {data['amount']} ₽\n"
        f"• Оплата: {pay_display}\n"
        f"• Примечание: {final_note or '—'}"
        f"{cc_balance_line}"
    )
    _exp_rows = [[
        InlineKeyboardButton(
            text="↩️ Отменить запись",
            callback_data=f"exp:undo:{row}:{data['date']}:{data['amount']}",
        )
    ]]
    if any(k in data["category"].lower() for k in ("аптек", "здоров", "медиц", "лекар", "врач", "стомат", "анализ", "клиник")):
        _exp_rows.append([
            InlineKeyboardButton(
                text="🧾 Чек / рецепт (НДФЛ)",
                callback_data=f"med:tax:link:{row}:{data['date']}:{data['amount']}",
            )
        ])
    undo_kb = InlineKeyboardMarkup(inline_keyboard=_exp_rows)
    summary = f"✅ <b>Трата записана</b> (строка {row})\n{details}"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(summary, reply_markup=undo_kb, parse_mode="HTML")
    else:
        await target.answer(summary, reply_markup=undo_kb, parse_mode="HTML")

    await notify_partner(bot, target.from_user.id, f"💸 <b>Трата</b>\n{details}")

    # Предупреждение о низком остатке кредитного лимита (< 15%)
    if updated_card and updated_card["credit_limit"] > 0:
        avail_pct = (updated_card["available"] / updated_card["credit_limit"]) * 100
        if avail_pct <= 15:
            cc_alert = (
                f"💳 <b>Низкий остаток по карте «{updated_card['name']}»!</b>\n"
                f"• Доступно: <b>{fmt_rub(updated_card['available'])} ₽</b> из {fmt_rub(updated_card['credit_limit'])} ₽\n"
                f"• К погашению за период: <b>{fmt_rub(updated_card['spent'])} ₽</b>"
            )
            for uid in ALLOWED_USER_IDS:
                if uid and uid in ALLOWED_USER_IDS:
                    try:
                        await bot.send_message(uid, cc_alert, parse_mode="HTML")
                    except Exception:
                        pass

    # Проверка лимита по категории
    limit_val = await get_category_limit(data["category"])
    if limit_val and limit_val > 0:
        cat_totals = await asyncio.to_thread(sheets_client.get_expenses_by_category)
        spent = cat_totals.get(data["category"], 0.0)
        pct = (spent / limit_val) * 100
        spent_fmt = fmt_rub(spent)
        lim_fmt = fmt_rub(limit_val)
        alert_text = None

        if pct >= 100:
            over_fmt = fmt_rub(spent - limit_val)
            alert_text = (
                f"🚨 <b>Превышен лимит по категории «{data['category']}»!</b>\n"
                f"• Потрачено: <b>{spent_fmt} ₽</b> из <b>{lim_fmt} ₽</b> ({pct:.0f}%)\n"
                f"• Перерасход: <b>{over_fmt} ₽</b>"
            )
        elif pct >= 80:
            left_fmt = fmt_rub(limit_val - spent)
            alert_text = (
                f"⚠️ <b>Лимит по категории «{data['category']}» почти исчерпан!</b>\n"
                f"• Потрачено: <b>{spent_fmt} ₽</b> из <b>{lim_fmt} ₽</b> ({pct:.0f}%)\n"
                f"• Остаток на месяц: <b>{left_fmt} ₽</b>"
            )

        if alert_text:
            for uid in ALLOWED_USER_IDS:
                if uid and uid in ALLOWED_USER_IDS:
                    try:
                        await bot.send_message(uid, alert_text, parse_mode="HTML")
                    except Exception:
                        pass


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
        await cb.message.edit_reply_markup(reply_markup=None)
        return

    refunded_card = await refund_credit_card_by_row(
        int(row_str), date_str, float(amount_str)
    )
    refund_note = ""
    if refunded_card:
        refund_note = (
            f"\n• Баланс карты <b>{refunded_card['name']}</b> восстановлен: "
            f"<b>{fmt_rub(refunded_card['available'])} ₽</b>"
        )

    orig_lines = [line for line in (cb.message.text or "").splitlines() if line.startswith("• ")]
    details = "\n".join(orig_lines)

    await cb.message.edit_text(
        f"↩️ <b>Запись отменена и удалена из таблицы</b> (строка {deleted_row})\n{details}{refund_note}",
        parse_mode="HTML",
    )
    await cb.answer("Запись удалена!")

    if details:
        await notify_partner(bot, cb.from_user.id, f"🗑 <b>Отмена траты</b>\n{details}{refund_note}")


@router.callback_query(ExpenseFSM.note, F.data == "exp:skip:note")
async def skip_note(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await save_expense_and_reply(cb, state, "", bot)
    await cb.answer()


@router.message(ExpenseFSM.note)
async def process_note(message: Message, state: FSMContext, bot: Bot):
    await save_expense_and_reply(message, state, message.text.strip(), bot)


# --- Общий парсер слов (категория + оплата + конкретная кредитка + описание) ---
def match_category(words: list[str], categories: list[str]) -> tuple[str, list[str]]:
    for idx, w in enumerate(words):
        wl = re.sub(r"[^\wа-яА-ЯёЁ]", "", w).lower()
        if len(wl) < 3:
            continue
        for cat in categories:
            if wl in cat.lower():
                remaining = words[:idx] + words[idx + 1:]
                return cat, remaining
    return categories[0], words


def extract_meta_from_words(
    words: list[str], categories: list[str], cards: list[dict]
) -> tuple[str, str, str, dict | None]:
    payment = "Банковская карта"
    matched_card: dict | None = None
    clean_words = []

    for w in words:
        wl = re.sub(r"[^\wа-яА-ЯёЁ-]", "", w).lower()
        if wl in PAYMENT_KEYWORDS:
            payment = PAYMENT_KEYWORDS[wl]
        elif wl in CC_KEYWORDS:
            payment = "Кредитная карта"
            needle = CC_KEYWORDS[wl]
            for c in cards:
                if needle in c["name"].lower():
                    matched_card = c
                    break
        else:
            clean_words.append(w)

    category, desc_words = match_category(clean_words, categories)
    desc = " ".join(desc_words).strip()
    return category, payment, desc, matched_card


async def handle_quick_expense_text(
    target_msg: Message,
    state: FSMContext,
    text: str,
    recognized_quote: str | None = None,
) -> bool:
    num_match = re.search(r"\b(\d+(?:[.,]\d{1,2})?)\b", text)
    if not num_match:
        return False

    amount_float = float(num_match.group(1).replace(",", "."))
    if amount_float <= 0:
        return False
    amount_val = int(amount_float) if amount_float.is_integer() else amount_float

    rest_text = (text[:num_match.start()] + " " + text[num_match.end():]).strip()
    categories = await asyncio.to_thread(sheets_client.get_expense_categories)
    cards = await get_credit_cards()
    category, payment, desc, matched_card = extract_meta_from_words(
        rest_text.split(), categories, cards
    )
    date_str = datetime.now().strftime("%d.%m.%Y")

    header = (
        f"🎙 Распознано: <i>«{recognized_quote}»</i>\n\n⚡ <b>Проверьте трату:</b>"
        if recognized_quote
        else "⚡ <b>Быстрая трата — проверьте:</b>"
    )
    data = {
        "date": date_str,
        "category": category,
        "desc": desc,
        "amount": amount_val,
        "payment": payment,
        "cc_id": matched_card["id"] if matched_card else None,
        "cc_name": matched_card["name"] if matched_card else None,
        "cc_available": matched_card["available"] if matched_card else None,
        "categories": categories,
        "confirm_header": header,
    }
    await state.update_data(**data)
    await state.set_state(ExpenseFSM.quick_confirm)

    body = render_quick_confirm_text(data)
    kb = get_quick_confirm_kb(data, cards)
    if recognized_quote:
        await target_msg.edit_text(body, reply_markup=kb, parse_mode="HTML")
    else:
        await target_msg.answer(body, reply_markup=kb, parse_mode="HTML")
    return True


# --- Фото чека с QR-кодом ---
@router.message(F.photo)
async def photo_receipt_expense(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        await message.answer("Завершите или отмените текущее действие перед отправкой фото чека.")
        return

    status_msg = await message.answer("📸 Сканирую QR-код с чека...")
    fd, img_path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)

    try:
        largest_photo = message.photo[-1]
        tg_file = await bot.get_file(largest_photo.file_id)
        await bot.download_file(tg_file.file_path, img_path)
        qr_res = await decode_receipt_qr(img_path)
    except Exception as e:
        logging.error(f"Ошибка обработки фото чека: {e}")
        await status_msg.edit_text("⚠️ Не удалось обработать изображение. Попробуйте сфотографировать чек ещё раз.")
        return
    finally:
        if os.path.exists(img_path):
            os.remove(img_path)

    if not qr_res.get("ok"):
        if qr_res.get("error") == "no_qr":
            await status_msg.edit_text(
                "😕 QR-код на фото не найден.\n"
                "Попробуйте сфотографировать QR-код чека крупнее и при хорошем освещении."
            )
        else:
            await status_msg.edit_text(
                "⚠️ QR-код распознан, но он не похож на кассовый чек (не найдена сумма покупки)."
            )
        return

    categories = await asyncio.to_thread(sheets_client.get_expense_categories)
    cards = await get_credit_cards()
    caption = (message.caption or "").strip()
    if caption:
        category, payment, desc, matched_card = extract_meta_from_words(
            caption.split(), categories, cards
        )
    else:
        category = next((c for c in categories if "продукт" in c.lower()), categories[0])
        payment = "Банковская карта"
        desc = ""
        matched_card = None

    preset_note = f"Чек ФД №{qr_res['fd']}" if qr_res.get("fd") else ""
    data = {
        "date": qr_res["date"],
        "category": category,
        "desc": desc,
        "amount": qr_res["amount"],
        "payment": payment,
        "cc_id": matched_card["id"] if matched_card else None,
        "cc_name": matched_card["name"] if matched_card else None,
        "cc_available": matched_card["available"] if matched_card else None,
        "categories": categories,
        "preset_note": preset_note,
        "confirm_header": "🧾 <b>Чек распознан по QR-коду — проверьте:</b>",
    }
    await state.update_data(**data)
    await state.set_state(ExpenseFSM.quick_confirm)

    await status_msg.edit_text(
        render_quick_confirm_text(data),
        reply_markup=get_quick_confirm_kb(data, cards),
        parse_mode="HTML",
    )


# --- Голосовой ввод ---
@router.message(F.voice)
async def voice_expense(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        await message.answer("Завершите или отмените текущее действие перед отправкой голосового сообщения.")
        return

    status_msg = await message.answer("🎙 Распознаю голосовое сообщение...")
    fd, ogg_path = tempfile.mkstemp(suffix=".ogg")
    os.close(fd)

    try:
        tg_file = await bot.get_file(message.voice.file_id)
        await bot.download_file(tg_file.file_path, ogg_path)
        raw_text = await transcribe_voice_ogg(ogg_path)
    except sr.UnknownValueError:
        await status_msg.edit_text("😕 Не удалось разобрать речь. Попробуйте сказать чуть чётче или напишите текстом.")
        return
    except Exception as e:
        logging.error(f"Ошибка голосового ввода: {e}")
        await status_msg.edit_text("⚠️ Ошибка при обработке голосового сообщения. Попробуйте ещё раз.")
        return
    finally:
        if os.path.exists(ogg_path):
            os.remove(ogg_path)

    norm_text = normalize_spoken_numbers(raw_text)
    ok = await handle_quick_expense_text(status_msg, state, norm_text, recognized_quote=raw_text)
    if not ok:
        await status_msg.edit_text(
            f"🎙 Распознано: <i>«{raw_text}»</i>\n\n"
            "⚠️ Не услышал сумму. Назовите сумму числом (например: <i>«обед 450 альфа»</i>).",
            parse_mode="HTML",
        )


@router.message(F.text, ~F.text.startswith("/"), ~F.text.in_(MENU_BUTTONS))
async def quick_expense(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    await handle_quick_expense_text(message, state, message.text.strip())


@router.callback_query(ExpenseFSM.quick_confirm, F.data == "exp:quick:save")
async def quick_save(cb: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    if data.get("payment") == "Кредитная карта" and not data.get("cc_id"):
        cards = await get_credit_cards()
        if cards:
            await cb.message.edit_text(
                "💳 Выберите, с какой кредитной карты списать трату:",
                reply_markup=get_credit_cards_kb(cards, prefix="exp:quick:pickcc_save"),
            )
            await cb.answer()
            return

    await save_expense_and_reply(cb, state, "", bot)
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_confirm, F.data.startswith("exp:quick:setcc:"))
async def quick_set_credit_card(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    await state.update_data(
        cc_id=card["id"],
        cc_name=card["name"],
        cc_available=card["available"],
    )
    updated = await state.get_data()
    cards = await get_credit_cards()
    await cb.message.edit_text(
        render_quick_confirm_text(updated),
        reply_markup=get_quick_confirm_kb(updated, cards),
        parse_mode="HTML",
    )
    await cb.answer(f"Выбрана {card['name']}")


@router.callback_query(ExpenseFSM.quick_confirm, F.data.startswith("exp:quick:pickcc_save:"))
async def quick_pick_cc_and_save(cb: CallbackQuery, state: FSMContext, bot: Bot):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    await state.update_data(
        cc_id=card["id"],
        cc_name=card["name"],
        cc_available=card["available"],
    )
    await save_expense_and_reply(cb, state, "", bot)
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_confirm, F.data == "exp:quick:chcat")
async def quick_change_category(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    kb = get_categories_kb(data["categories"])
    await cb.message.edit_text("📂 Выберите нужную категорию:", reply_markup=kb)
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_confirm, F.data.startswith("exp:cat:"))
async def quick_pick_category(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    await state.update_data(category=data["categories"][idx])
    updated = await state.get_data()
    cards = await get_credit_cards()
    await cb.message.edit_text(
        render_quick_confirm_text(updated),
        reply_markup=get_quick_confirm_kb(updated, cards),
        parse_mode="HTML",
    )
    await cb.answer("Категория обновлена")


@router.callback_query(ExpenseFSM.quick_confirm, F.data == "exp:quick:chpay")
async def quick_change_payment(cb: CallbackQuery):
    await cb.message.edit_text("💳 Выберите способ оплаты:", reply_markup=get_payment_kb())
    await cb.answer()


@router.callback_query(ExpenseFSM.quick_confirm, F.data.startswith("exp:pay:"))
async def quick_pick_payment(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    payment = PAYMENT_METHODS[idx]
    await state.update_data(payment=payment, cc_id=None, cc_name=None, cc_available=None)
    updated = await state.get_data()
    cards = await get_credit_cards()
    await cb.message.edit_text(
        render_quick_confirm_text(updated),
        reply_markup=get_quick_confirm_kb(updated, cards),
        parse_mode="HTML",
    )
    await cb.answer("Способ оплаты обновлён")
