import asyncio
import html
import re
from datetime import datetime

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, KOSTYA_ID, VIKA_ID
from database import (
    add_shopping_items_bulk,
    get_shopping_items,
    get_shopping_item_by_id,
    toggle_shopping_item,
    delete_shopping_item,
    archive_checked_shopping_items,
    clear_all_active_shopping_items,
    get_frequent_shopping_items,
    get_category_limit,
    get_credit_cards,
    get_credit_card_by_id,
    charge_credit_card,
)
from notifier import notify_partner
from sheets import sheets_client

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

PAYMENT_METHODS = [
    "Банковская карта",
    "Кредитная карта",
    "Наличные",
    "СБП / Перевод",
]

CATEGORY_ORDER = [
    "Молочка и яйца",
    "Овощи и фрукты",
    "Мясо и рыба",
    "Хлеб и бакалея",
    "Напитки и сладости",
    "Хозтовары и быт",
    "Гигиена и уход",
    "Разное",
]

CATEGORY_ICONS = {
    "Молочка и яйца": "🥛",
    "Овощи и фрукты": "🥬",
    "Мясо и рыба": "🥩",
    "Хлеб и бакалея": "🍞",
    "Напитки и сладости": "🥫",
    "Хозтовары и быт": "🧽",
    "Гигиена и уход": "🧴",
    "Разное": "📦",
}

CATEGORY_KEYWORDS = {
    "Молочка и яйца": (
        "молок", "кефир", "творог", "сметан", "сыр", "йогурт", "сливк",
        "масло сливоч", "ряженк", "простокваш", "яйц", "яиц", "сгущен",
    ),
    "Овощи и фрукты": (
        "помидор", "томат", "огур", "картош", "картоф", "лук", "чеснок",
        "морков", "капуст", "перец", "баклаж", "кабач", "салат", "зелен",
        "укроп", "петруш", "яблок", "банан", "апельсин", "мандарин", "лимон",
        "груш", "виноград", "ягод", "клубник", "арбуз", "дын", "авокад", "гриб", "свекл",
    ),
    "Мясо и рыба": (
        "куриц", "курин", "индейк", "говядин", "свинин", "фарш", "котлет",
        "колбас", "сосиск", "ветчин", "бекон", "рыб", "лосос", "семг", "форел",
        "треск", "креветк", "мяс", "пельмен", "шашлык", "печен",
    ),
    "Хлеб и бакалея": (
        "хлеб", "батон", "булк", "лаваш", "греч", "рис", "макарон", "спагет",
        "паст", "овсян", "круп", "мук", "сахар", "соль", "масло подсолн",
        "масло оливк", "оливк", "маслин", "консерв", "тушен", "фасол", "горох",
        "кукуруз", "кетчуп", "майонез", "соус", "горчиц", "спец", "хлоп", "мюсли",
    ),
    "Напитки и сладости": (
        "вод", "сок", "чай", "кофе", "какао", "лимонад", "кола", "квас",
        "компот", "шоколад", "конфет", "печень", "вафл", "торт", "пирож",
        "зефир", "мармелад", "морожен", "чипс", "орех", "сухофрукт", "мед", "варен",
    ),
    "Хозтовары и быт": (
        "порошок", "гел для стирк", "кондиционер для бел", "капсул", "фэйри",
        "fairy", "моющ", "чистящ", "средство для посуд", "губк", "тряпк",
        "салфетк", "бумаг туалет", "туалетн", "полотенц бумаж", "пакет",
        "мусор", "фольг", "пергамент", "пленк", "батарейк", "лампоч", "отбел",
        "освежител", "средство для пол", "посудомой", "таблетки для пмм",
    ),
    "Гигиена и уход": (
        "шампун", "бальзам", "мыл", "гель для душ", "паст зуб", "зубн",
        "щетк зуб", "дезодорант", "крем", "подгузник", "памперс", "ватн",
        "диск", "палочк", "бритв", "лезви", "пен для брить", "проклад", "тампон",
    ),
}

UNIT_TOKENS = {
    "л", "л.", "литр", "литра", "литров",
    "кг", "кг.", "г", "г.", "гр", "гр.", "грамм",
    "мл", "мл.", "шт", "шт.", "уп", "уп.", "пач", "пач.", "пачка", "пачки",
    "бут", "бут.", "бан", "бан.", "кор", "пакет", "пуч", "дес", "рул", "рулон",
}


class ShoppingFSM(StatesGroup):
    add_items = State()
    exp_amount = State()
    exp_category = State()
    exp_payment = State()
    exp_cc = State()


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def _capitalize_item(text: str) -> str:
    cleaned = re.sub(r"^\s*(?:\d+[.)]\s*|[-•*⬜✅☑️]\s*)+", "", text).strip(" ,.;:")
    if not cleaned:
        return ""
    return cleaned[0].upper() + cleaned[1:]


def parse_shopping_items(raw: str) -> list[str]:
    text = (raw or "").strip()
    if not text:
        return []

    # Если есть явные разделители — делим по ним (сохраняя многословные позиции)
    if any(sep in text for sep in ("\n", "\r", ",", ";")):
        parts = re.split(r"[\r\n,;]+", text)
        return [c for p in parts if (c := _capitalize_item(p[:60]))][:30]

    # Короткая фраза вида «2 кг яблок» без разделителей — одна позиция
    if re.match(
        r"^\d+(?:[.,]\d+)?\s+(?:кг|г|гр|л|мл|шт|уп|пач|бут|бан|пуч|кор|пакет|рул|дес)\.?\s+\S+$",
        text,
        flags=re.IGNORECASE,
    ):
        return [_capitalize_item(text[:60])]

    tokens = [t for t in text.split() if t.strip()]
    grouped: list[str] = []
    for tok in tokens:
        t_low = tok.lower()
        is_attached_qty = bool(
            re.match(r"^\d+(?:[.,]\d+)?(?:л|мл|кг|г|гр|шт|уп|п|бут|бан)\.?$", t_low)
        )
        is_bare_num = bool(re.match(r"^\d+(?:[.,]\d+)?$", t_low))
        prev_ends_num = bool(grouped and re.search(r"\b\d+(?:[.,]\d+)?$", grouped[-1]))

        if grouped and (is_attached_qty or is_bare_num or (t_low in UNIT_TOKENS and prev_ends_num)):
            grouped[-1] = f"{grouped[-1]} {tok}"
        else:
            grouped.append(tok)

    return [c for p in grouped if (c := _capitalize_item(p[:60]))][:30]


def guess_shopping_category(name: str) -> str:
    low = (name or "").lower().replace("ё", "е")
    for cat, kws in CATEGORY_KEYWORDS.items():
        if any(kw in low for kw in kws):
            return cat
    return "Разное"


def _cat_sort_key(cat: str) -> int:
    return CATEGORY_ORDER.index(cat) if cat in CATEGORY_ORDER else len(CATEGORY_ORDER)


async def render_shopping_view(del_mode: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    items = await get_shopping_items(include_checked=True)
    active = [it for it in items if it["status"] == "active"]
    checked = [it for it in items if it["status"] == "checked"]

    if not items:
        text = (
            "🛒 <b>Общий список покупок пуст!</b>\n\n"
            "Напишите прямо в чат:\n"
            "• <code>купить молоко хлеб сыр</code>\n"
            "• <code>купить: порошок, яблоки 1.5 кг, яйца</code>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ Добавить", callback_data="shp:add"),
                InlineKeyboardButton(text="⭐ Частые", callback_data="shp:freq"),
            ],
            [InlineKeyboardButton(text="💸 Записать чек в «Траты»", callback_data="shp:exp")],
            [InlineKeyboardButton(text="🍳 Меню на неделю", callback_data="mnu:home")],
        ])
        return text, kb

    total = len(items)
    lines = [
        f"🛒 <b>Общий список покупок</b> (в корзине: <b>{len(checked)} / {total}</b>)",
    ]
    if del_mode:
        lines.append("<i>Режим удаления: нажмите на позицию, чтобы удалить её из списка.</i>")
    else:
        lines.append("<i>Нажимайте на товары по мере покупки — список общий для вас обоих.</i>")
    lines.append("")

    # Группируем активные по отделам
    grouped: dict[str, list[dict]] = {}
    for it in active:
        cat = it.get("category") or "Разное"
        grouped.setdefault(cat, []).append(it)

    for cat in sorted(grouped.keys(), key=_cat_sort_key):
        icon = CATEGORY_ICONS.get(cat, "📦")
        lines.append(f"<b>{icon} {html.escape(cat)}:</b>")
        for it in grouped[cat]:
            lines.append(f"• {html.escape(it['name'])}")

    if checked:
        lines.append("\n<b>✅ В корзине:</b>")
        for it in checked:
            lines.append(f"• <s>{html.escape(it['name'])}</s>")

    rows: list[list[InlineKeyboardButton]] = []
    # Кнопки товаров: сначала активные (по отделам), затем отмеченные
    ordered_active = [
        it for cat in sorted(grouped.keys(), key=_cat_sort_key) for it in grouped[cat]
    ]
    shown_items = (ordered_active + checked)[:30]
    for it in shown_items:
        is_chk = (it["status"] == "checked")
        short = it["name"][:30] + ("…" if len(it["name"]) > 30 else "")
        if del_mode:
            rows.append([InlineKeyboardButton(
                text=f"🗑 {short}",
                callback_data=f"shp:del:{it['id']}",
            )])
        else:
            mark = "✅" if is_chk else "⬜"
            rows.append([InlineKeyboardButton(
                text=f"{mark} {short}",
                callback_data=f"shp:tog:{it['id']}",
            )])

    if len(items) > 30:
        lines.append(f"\n<i>Кнопки показаны для первых 30 из {len(items)} позиций.</i>")

    rows.append([
        InlineKeyboardButton(text="➕ Добавить", callback_data="shp:add"),
        InlineKeyboardButton(text="⭐ Частые", callback_data="shp:freq"),
    ])
    if checked and not del_mode:
        rows.append([
            InlineKeyboardButton(
                text=f"🧹 Очистить купленное ({len(checked)})",
                callback_data="shp:clear",
            ),
            InlineKeyboardButton(text="💸 В Траты", callback_data="shp:exp"),
        ])
    else:
        rows.append([
            InlineKeyboardButton(text="💸 Записать чек в «Траты»", callback_data="shp:exp"),
        ])

    rows.append([
        InlineKeyboardButton(
            text=("✅ Выйти из удаления" if del_mode else "⚙️ Удалить позиции"),
            callback_data=f"shp:delmode:{0 if del_mode else 1}",
        ),
        InlineKeyboardButton(text="🗑 Очистить всё", callback_data="shp:clearall"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def _add_and_reply_shopping(
    message: Message,
    bot: Bot,
    raw_body: str,
):
    names = parse_shopping_items(raw_body)
    if not names:
        await message.answer(
            "Укажите, что купить (например: <code>купить молоко хлеб сыр</code>).",
            parse_mode="HTML",
        )
        return

    pairs = [(n, guess_shopping_category(n)) for n in names]
    added, restored, dups = await add_shopping_items_bulk(pairs, message.from_user.id)

    notes = []
    if added:
        notes.append(f"✅ Добавлено: <b>{len(added)}</b>")
    if restored:
        notes.append(f"↩️ Вернулось из корзины: <b>{len(restored)}</b>")
    if dups:
        notes.append(f"ℹ️ Уже в списке: <i>{html.escape(', '.join(dups[:5]))}</i>")

    text, kb = await render_shopping_view(del_mode=False)
    header = " | ".join(notes) + "\n\n" if notes else ""
    await message.answer(header + text, reply_markup=kb, parse_mode="HTML")

    changed = added + restored
    if changed:
        shown = ", ".join(html.escape(x["name"]) for x in changed[:10])
        tail = f" и ещё {len(changed) - 10}" if len(changed) > 10 else ""
        await notify_partner(
            bot,
            message.from_user.id,
            f"🛒 <b>В общий список покупок добавлено:</b>\n{shown}{tail}",
        )


# ================= ОТКРЫТИЕ И БЫСТРЫЙ ВВОД =================

@router.message(Command("buy", "shop"))
async def cmd_buy_or_shop(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        await _add_and_reply_shopping(message, bot, parts[1].strip())
        return
    text, kb = await render_shopping_view(del_mode=False)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:список\s+покупок|покупки)$"))
async def open_shopping_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_shopping_view(del_mode=False)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:купить|в\s+покупки)\s*[:\-]?\s+(.+)$"))
async def quick_add_shopping_text(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^(?:купить|в\s+покупки)\s*[:\-]?\s+(.+)$", message.text.strip(), flags=re.S)
    if not m:
        return
    await _add_and_reply_shopping(message, bot, m.group(1))


@router.callback_query(F.data == "shp:menu")
async def open_shopping_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_shopping_view(del_mode=False)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= ДОБАВЛЕНИЕ ПО КНОПКЕ И ЧАСТЫЕ ПОКУПКИ =================

@router.callback_query(F.data == "shp:add")
async def start_add_shopping_cb(cb: CallbackQuery, state: FSMContext):
    await state.set_state(ShoppingFSM.add_items)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="shp:menu")],
    ])
    await cb.message.edit_text(
        "➕ <b>Добавить в общий список покупок</b>\n\n"
        "Напишите один или сразу несколько товаров:\n"
        "• через пробел: <code>молоко хлеб сыр</code>\n"
        "• или через запятую / с новой строки: <code>стиральный порошок, яблоки 1.5 кг, яйца</code>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(ShoppingFSM.add_items)
async def finish_add_shopping_fsm(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    await _add_and_reply_shopping(message, bot, message.text or "")


@router.callback_query(F.data == "shp:freq")
async def show_frequent_shopping_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    freq = await get_frequent_shopping_items(limit=12)
    if not freq:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ К списку покупок", callback_data="shp:menu")],
        ])
        await cb.message.edit_text(
            "⭐ <b>Частые покупки</b>\n\n"
            "Пока истории нет — товары появятся здесь после того, как вы отметите их купленными и очистите корзину.",
            reply_markup=kb,
            parse_mode="HTML",
        )
        await cb.answer()
        return

    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(freq), 2):
        row = []
        for f_it in freq[i:i + 2]:
            short = f_it["name"][:18] + ("…" if len(f_it["name"]) > 18 else "")
            row.append(InlineKeyboardButton(
                text=f"➕ {short} ({f_it['cnt']})",
                callback_data=f"shp:fadd:{f_it['sample_id']}",
            ))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="◀️ К списку покупок", callback_data="shp:menu")])

    await cb.message.edit_text(
        "⭐ <b>Частые покупки</b>\n<i>Нажмите, чтобы вернуть товар в общий список:</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("shp:fadd:"))
async def add_frequent_item_cb(cb: CallbackQuery, bot: Bot):
    sample_id = int(cb.data.split(":")[-1])
    sample = await get_shopping_item_by_id(sample_id)
    if not sample:
        await cb.answer("Товар не найден.", show_alert=True)
        return
    added, restored, dups = await add_shopping_items_bulk(
        [(sample["name"], sample.get("category") or guess_shopping_category(sample["name"]))],
        cb.from_user.id,
    )
    if added or restored:
        await cb.answer(f"Добавлено: {sample['name']}")
        await notify_partner(
            bot,
            cb.from_user.id,
            f"🛒 <b>В общий список покупок:</b> {html.escape(sample['name'])}",
        )
    else:
        await cb.answer(f"{sample['name']} уже в списке!", show_alert=True)

    # Перерисовываем экран частых покупок без только что добавленной позиции
    freq = await get_frequent_shopping_items(limit=12)
    if not freq:
        text, kb = await render_shopping_view(del_mode=False)
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        return

    rows: list[list[InlineKeyboardButton]] = []
    for i in range(0, len(freq), 2):
        row = []
        for f_it in freq[i:i + 2]:
            short = f_it["name"][:18] + ("…" if len(f_it["name"]) > 18 else "")
            row.append(InlineKeyboardButton(
                text=f"➕ {short} ({f_it['cnt']})",
                callback_data=f"shp:fadd:{f_it['sample_id']}",
            ))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="◀️ К списку покупок", callback_data="shp:menu")])
    try:
        await cb.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except Exception:
        pass


# ================= ОТМЕТКА ГАЛОЧКОЙ, УДАЛЕНИЕ И ОЧИСТКА =================

@router.callback_query(F.data.startswith("shp:tog:"))
async def toggle_shopping_item_cb(cb: CallbackQuery):
    item_id = int(cb.data.split(":")[-1])
    updated = await toggle_shopping_item(item_id, cb.from_user.id)
    if not updated:
        await cb.answer("Позиция уже удалена или очищена.", show_alert=True)
    else:
        mark = "В корзине" if updated["status"] == "checked" else "Возвращено"
        await cb.answer(f"{mark}: {updated['name']}")

    text, kb = await render_shopping_view(del_mode=False)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass


@router.callback_query(F.data.startswith("shp:delmode:"))
async def toggle_shopping_delmode(cb: CallbackQuery):
    del_mode = cb.data.split(":")[-1] == "1"
    text, kb = await render_shopping_view(del_mode=del_mode)
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("shp:del:"))
async def delete_shopping_item_cb(cb: CallbackQuery):
    item_id = int(cb.data.split(":")[-1])
    deleted = await delete_shopping_item(item_id)
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
    else:
        await cb.answer(f"Удалено: {deleted['name']}")

    items = await get_shopping_items(include_checked=True)
    text, kb = await render_shopping_view(del_mode=bool(items))
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass


@router.callback_query(F.data == "shp:clear")
async def archive_checked_items_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    bought = await archive_checked_shopping_items()
    if not bought:
        await cb.answer("Сначала отметьте купленные товары галочкой!", show_alert=True)
        return

    bought_names = [x["name"] for x in bought]
    summary_short = ", ".join(bought_names[:8]) + ("…" if len(bought_names) > 8 else "")
    await state.update_data(shp_exp_desc=f"Покупки: {summary_short}"[:120])

    text, kb = await render_shopping_view(del_mode=False)
    header = (
        f"🧹 <b>Убрано в историю: {len(bought)} шт.</b> "
        f"(<i>{html.escape(summary_short)}</i>)\n"
        "<i>Если хотите сразу записать сумму чека в «Траты», нажмите кнопку «💸 В Траты» ниже.</i>\n\n"
    )
    await cb.message.edit_text(header + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Купленное очищено!")

    await notify_partner(
        bot,
        cb.from_user.id,
        f"🛍 <b>Покупки отмечены выполненными ({len(bought)} шт.):</b>\n{html.escape(summary_short)}",
    )


@router.callback_query(F.data == "shp:clearall")
async def clear_all_confirm_cb(cb: CallbackQuery):
    items = await get_shopping_items(include_checked=True)
    if not items:
        await cb.answer("Список уже пуст.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"🗑 Да, очистить ({len(items)})", callback_data="shp:clearallok"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="shp:menu"),
        ],
    ])
    await cb.message.edit_text(
        f"Очистить весь список покупок (<b>{len(items)} шт.</b>) без сохранения в историю?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data == "shp:clearallok")
async def clear_all_execute_cb(cb: CallbackQuery):
    cnt = await clear_all_active_shopping_items()
    text, kb = await render_shopping_view(del_mode=False)
    await cb.message.edit_text(f"🗑 Удалено позиций: <b>{cnt}</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Список очищен")


# ================= БЫСТРАЯ ЗАПИСЬ ЧЕКА В «ТРАТЫ» =================

@router.callback_query(F.data == "shp:ecancel")
async def cancel_shopping_expense(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_shopping_view(del_mode=False)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Отменено")


@router.callback_query(F.data == "shp:exp")
async def start_shopping_expense_cb(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    preset_desc = data.get("shp_exp_desc") or ""
    if not preset_desc:
        checked = [x for x in await get_shopping_items(include_checked=True) if x["status"] == "checked"]
        if checked:
            short = ", ".join(x["name"] for x in checked[:8]) + ("…" if len(checked) > 8 else "")
            preset_desc = f"Покупки: {short}"[:120]
        else:
            preset_desc = "Покупки (продукты / дом)"

    await state.update_data(shp_exp_desc=preset_desc)
    await state.set_state(ShoppingFSM.exp_amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="shp:ecancel")],
    ])
    await cb.message.edit_text(
        f"💸 <b>Запись чека в «Траты»</b>\n"
        f"• Описание: <i>{html.escape(preset_desc)}</i>\n\n"
        "Введите итоговую сумму чека (только число, без знака ₽):\n"
        "<i>(Или просто отправьте фото QR-кода чека прямо в чат!)</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(ShoppingFSM.exp_amount)
async def shopping_expense_amount_msg(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "").replace(",", ".")
    try:
        amt = float(raw)
        if amt <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное положительное число:")
        return

    amt_val = int(amt) if amt.is_integer() else round(amt, 2)
    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    await state.update_data(shp_exp_amount=amt_val, shp_exp_cats=cats)
    await state.set_state(ShoppingFSM.exp_category)

    rows = []
    for i in range(0, len(cats), 2):
        rows.append([
            InlineKeyboardButton(text=c, callback_data=f"shp:ecat:{i + j}")
            for j, c in enumerate(cats[i:i + 2])
        ])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="shp:ecancel")])

    await message.answer(
        f"Сумма: <b>{amt_val} ₽</b>\n\n📂 Выберите категорию:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )


@router.callback_query(ShoppingFSM.exp_category, F.data.startswith("shp:ecat:"))
async def shopping_expense_pick_cat(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    cats = data.get("shp_exp_cats") or []
    cat = cats[idx] if 0 <= idx < len(cats) else "Продукты питания"
    await state.update_data(shp_exp_category=cat)
    await state.set_state(ShoppingFSM.exp_payment)

    rows = [
        [InlineKeyboardButton(text=pm, callback_data=f"shp:epay:{i}")]
        for i, pm in enumerate(PAYMENT_METHODS)
    ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="shp:ecancel")])
    await cb.message.edit_text(
        f"Категория: <b>{html.escape(cat)}</b>\n\n💳 Выберите способ оплаты:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


async def _finalize_shopping_expense(
    cb: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    payment: str,
    cc_card: dict | None = None,
):
    data = await state.get_data()
    await state.clear()

    today_str = datetime.now().strftime("%d.%m.%Y")
    cat = data.get("shp_exp_category") or "Продукты питания"
    desc = data.get("shp_exp_desc") or "Покупки (продукты / дом)"
    amt_val = data["shp_exp_amount"]
    note = "Из списка покупок"
    if cc_card:
        note = f"{note} [{cc_card['name']}]"

    row = await asyncio.to_thread(
        sheets_client.add_expense,
        today_str,
        cat,
        desc,
        amt_val,
        payment,
        note,
    )

    cc_line = ""
    if cc_card:
        upd_cc = await charge_credit_card(cc_card["id"], float(amt_val), row, today_str, desc)
        if upd_cc:
            cc_line = (
                f"\n• Остаток по карте <b>{html.escape(upd_cc['name'])}</b>: "
                f"<b>{fmt_rub(upd_cc['available'])} ₽</b>"
            )

    pay_disp = f"{payment} ({cc_card['name']})" if cc_card else payment
    details = (
        f"• Дата: {today_str}\n"
        f"• Категория: {html.escape(cat)}\n"
        f"• Описание: {html.escape(desc)}\n"
        f"• Сумма: {amt_val} ₽\n"
        f"• Оплата: {html.escape(pay_disp)}\n"
        f"• Примечание: {html.escape(note)}{cc_line}"
    )

    kb_rows = [[
        InlineKeyboardButton(
            text="↩️ Отменить запись",
            callback_data=f"exp:undo:{row}:{today_str}:{amt_val}",
        ),
    ]]
    if any(k in cat.lower() for k in ("аптек", "здоров", "медиц", "лекар", "врач", "стомат", "анализ", "клиник")):
        kb_rows.append([InlineKeyboardButton(
            text="🧾 Чек / рецепт (НДФЛ)",
            callback_data=f"med:tax:link:{row}:{today_str}:{amt_val}",
        )])
    kb_rows.append([InlineKeyboardButton(text="🛒 К списку покупок", callback_data="shp:menu")])

    await cb.message.edit_text(
        f"✅ <b>Трата записана</b> (строка {row})\n{details}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
        parse_mode="HTML",
    )
    await notify_partner(bot, cb.from_user.id, f"💸 <b>Трата (список покупок)</b>\n{details}")

    # Проверка лимита по категории
    limit_val = await get_category_limit(cat)
    if limit_val and limit_val > 0:
        cat_totals = await asyncio.to_thread(sheets_client.get_expenses_by_category)
        spent = cat_totals.get(cat, 0.0)
        pct = (spent / limit_val) * 100
        alert_text = None
        if pct >= 100:
            alert_text = (
                f"🚨 <b>Превышен лимит по категории «{html.escape(cat)}»!</b>\n"
                f"• Потрачено: <b>{fmt_rub(spent)} ₽</b> из <b>{fmt_rub(limit_val)} ₽</b> ({pct:.0f}%)\n"
                f"• Перерасход: <b>{fmt_rub(spent - limit_val)} ₽</b>"
            )
        elif pct >= 80:
            alert_text = (
                f"⚠️ <b>Лимит по категории «{html.escape(cat)}» почти исчерпан!</b>\n"
                f"• Потрачено: <b>{fmt_rub(spent)} ₽</b> из <b>{fmt_rub(limit_val)} ₽</b> ({pct:.0f}%)\n"
                f"• Остаток на месяц: <b>{fmt_rub(limit_val - spent)} ₽</b>"
            )
        if alert_text:
            for uid in ALLOWED_USER_IDS:
                if uid and uid in ALLOWED_USER_IDS:
                    try:
                        await bot.send_message(uid, alert_text, parse_mode="HTML")
                    except Exception:
                        pass


@router.callback_query(ShoppingFSM.exp_payment, F.data.startswith("shp:epay:"))
async def shopping_expense_pick_pay(cb: CallbackQuery, state: FSMContext, bot: Bot):
    idx = int(cb.data.split(":")[-1])
    payment = PAYMENT_METHODS[idx]

    if payment == "Кредитная карта":
        cards = await get_credit_cards()
        if cards:
            await state.set_state(ShoppingFSM.exp_cc)
            rows = [
                [InlineKeyboardButton(
                    text=f"💳 {c['name']} (ост. {fmt_rub(c['available'])} ₽)",
                    callback_data=f"shp:ecc:{c['id']}",
                )]
                for c in cards
            ]
            rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="shp:ecancel")])
            await cb.message.edit_text(
                "💳 Выберите кредитную карту:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
            await cb.answer()
            return

    await _finalize_shopping_expense(cb, state, bot, payment)
    await cb.answer("Записано в Траты!")


@router.callback_query(ShoppingFSM.exp_cc, F.data.startswith("shp:ecc:"))
async def shopping_expense_pick_cc(cb: CallbackQuery, state: FSMContext, bot: Bot):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    await _finalize_shopping_expense(cb, state, bot, "Кредитная карта", cc_card=card)
    await cb.answer("Записано в Траты!")
