import asyncio
import html
import os
import re
from datetime import date, datetime
from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BufferedInputFile,
    FSInputFile,
)

from backup_utils import build_full_backup_archive
from loader import LiveLoader
from charts import build_expenses_pie_chart, build_budget_bar_chart
from config import ALLOWED_USER_IDS
from database import (
    set_category_limit,
    get_all_category_limits,
    get_credit_cards,
    get_credit_card_by_id,
    repay_credit_card,
    update_credit_card_settings,
    add_credit_card,
)
from notifier import notify_partner
from sheets import sheets_client, parse_rub_amount

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))


class LimitFSM(StatesGroup):
    amount = State()


class SearchFSM(StatesGroup):
    query = State()


class CardFSM(StatesGroup):
    partial_repay = State()
    fee_amount = State()
    edit_limit = State()
    edit_spent = State()
    new_name = State()
    new_limit = State()
    edit_grace_date = State()
    edit_grace_amount = State()


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def get_summary_kb(active_tab: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text=f"{'• ' if active_tab == 'main' else ''}📊 Общий бюджет",
                callback_data="sum:view:main",
            ),
            InlineKeyboardButton(
                text=f"{'• ' if active_tab == 'goals' else ''}🏦 Цели и траты",
                callback_data="sum:view:goals",
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"{'• ' if active_tab == 'daily' else ''}💰 Лимит на день",
                callback_data="sum:daily",
            ),
            InlineKeyboardButton(text="💳 Кредитные карты", callback_data="sum:cards"),
        ],
        [
            InlineKeyboardButton(text="🗓 Итоги недели", callback_data="sum:weekly"),
            InlineKeyboardButton(text="📆 Итоги месяца", callback_data="sum:monthly"),
        ],
        [
            InlineKeyboardButton(text="🥧 График трат", callback_data="sum:chart:exp"),
            InlineKeyboardButton(text="📈 График бюджета", callback_data="sum:chart:bud"),
        ],
        [
            InlineKeyboardButton(text="🎯 Лимиты категорий", callback_data="sum:limits"),
            InlineKeyboardButton(text="🔎 Поиск по тратам", callback_data="sum:search"),
        ],
        [
            InlineKeyboardButton(text="📥 Импорт выписки", callback_data="imp:start"),
            InlineKeyboardButton(text="🛡 Бэкап", callback_data="sum:backup"),
        ],
        [InlineKeyboardButton(text="🔄 Обновить данные", callback_data=f"sum:view:{active_tab}")],
    ])


def render_main_summary(data: dict, daily: dict | None = None) -> str:
    now_str = datetime.now().strftime("%d.%m.%Y %H:%M")
    lines = [
        f"📊 <b>Сводка семейного бюджета</b> <i>({now_str})</i>",
        "",
        f"📥 Доход в месяц: <b>{data['monthly_income']}</b>",
        f"📤 Расходы и накопления: <b>{data['monthly_expenses']}</b>",
        f"⚖️ Свободный остаток: <b>{data['free_balance']}</b>",
    ]
    if daily:
        if daily["remaining_pool"] <= 0:
            lines.append("💰 Лимит на день: <b>0 ₽</b> (бюджет на траты исчерпан)")
        else:
            lines.append(
                f"💰 Можно тратить в день: <b>{fmt_rub(daily['daily_allowance'])} ₽</b> "
                f"<i>(ост. {daily['days_left']} дн.)</i>"
            )

    lines.extend([
        "",
        "<b>Структура расходов в месяц:</b>",
    ])
    for item in data["breakdown"]:
        if item["name"].lower().startswith("итого"):
            lines.append(f"\n💰 <b>{item['name']}: {item['monthly']}</b>")
        else:
            share_str = f" ({item['share']})" if item["share"] else ""
            lines.append(f"• {item['name']}: <b>{item['monthly']}</b>{share_str}")

    return "\n".join(lines)


def render_goals_summary(data: dict) -> str:
    now_str = datetime.now().strftime("%d.%m.%Y %H:%M")
    lines = [
        f"🏦 <b>Цели накоплений и текущие траты</b> <i>({now_str})</i>",
        "",
        "<b>Прогресс по целям (лист «Накопления»):</b>",
    ]
    if not data["savings"]:
        lines.append("• Цели не найдены")
    else:
        for goal in data["savings"]:
            lines.append(f"\n🎯 <b>{goal['name']}</b>")
            for col_name, col_val in goal["cols"]:
                if col_name and col_val:
                    lines.append(f"   • {col_name}: <b>{col_val}</b>")

    lines.extend([
        "",
        "<b>Текущий месяц (лист «Траты»):</b>",
        f"• Всего потрачено: <b>{data['cur_month_spent']}</b>",
        f"• Средний чек: <b>{data['cur_month_avg']}</b>",
        f"• Операций за месяц: <b>{data['cur_month_count']}</b>",
    ])
    return "\n".join(lines)


def render_daily_allowance_screen(d: dict) -> str:
    lines = [
        f"💰 <b>Дневной лимит трат ({d['month_name']})</b>",
        "",
    ]
    if d["remaining_pool"] <= 0:
        over_str = fmt_rub(abs(d["remaining_pool"]))
        lines.append(
            f"🔴 <b>Свободный бюджет на траты исчерпан</b> (перерасход <b>{over_str} ₽</b>).\n"
            f"До конца месяца осталось <b>{d['days_left']} дн.</b>"
        )
    else:
        badge = "🟢" if d["daily_allowance"] >= d["initial_daily"] * 0.7 else "🟡"
        lines.append(
            f"{badge} Можно тратить в день: <b>{fmt_rub(d['daily_allowance'])} ₽/день</b>\n"
            f"• Свободный остаток на траты: <b>{fmt_rub(d['remaining_pool'])} ₽</b>\n"
            f"• Дней до конца месяца (с сегодня): <b>{d['days_left']} дн.</b>"
        )

    lines.extend([
        "",
        "<b>Как сложился расчёт:</b>",
        f"• Доход ({d['income_note']}): <b>+{fmt_rub(d['income_used'])} ₽</b>",
        f"• Кредиты и рассрочки: <b>-{fmt_rub(d['loans_total'])} ₽</b>",
        f"• Регулярные подписки: <b>-{fmt_rub(d['subs_total'])} ₽</b>",
        f"• Отложено в накопления: <b>-{fmt_rub(d['savings_total'])} ₽</b>",
        f"• Уже потрачено в «Тратах»: <b>-{fmt_rub(d['spent_total'])} ₽</b>",
        "",
        "<b>Темп расходов:</b>",
        f"• Плановый лимит с 1-го числа: <b>{fmt_rub(d['initial_daily'])} ₽/день</b>",
        f"• Ваш фактический темп ({d['days_passed']} дн.): <b>{fmt_rub(d['actual_daily_pace'])} ₽/день</b>",
    ])
    return "\n".join(lines)


def format_weekly_report_text(w: dict) -> str:
    lines = [
        f"🗓 <b>Итоги недели ({w['start_str']} — {w['end_str']})</b>",
        "",
        f"💸 Потрачено за неделю: <b>{fmt_rub(w['total'])} ₽</b>",
        f"🧾 Операций: <b>{w['count']}</b> (средний чек — <b>{fmt_rub(w['avg'])} ₽</b>)",
    ]
    if w["top_items"]:
        lines.append("\n<b>Крупнейшие траты недели:</b>")
        for label, amt, d_str in w["top_items"]:
            lines.append(f"• {label} ({d_str[:5]}) — <b>{fmt_rub(amt)} ₽</b>")
    return "\n".join(lines)


async def build_limits_screen() -> tuple[str, InlineKeyboardMarkup]:
    limits = await get_all_category_limits()
    spent_map = await asyncio.to_thread(sheets_client.get_expenses_by_category)

    lines = ["🎯 <b>Месячные лимиты по категориям</b>", ""]
    if not limits:
        lines.append("Лимиты пока не заданы. Нажмите кнопку ниже, чтобы установить первый лимит.")
    else:
        for cat, lim in limits.items():
            spent = spent_map.get(cat, 0.0)
            pct = (spent / lim * 100) if lim > 0 else 0
            icon = "🔴" if pct >= 100 else ("🟡" if pct >= 80 else "🟢")
            lines.append(f"{icon} <b>{cat}</b>: {fmt_rub(spent)} / {fmt_rub(lim)} ₽ ({pct:.0f}%)")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Задать / изменить лимит", callback_data="sum:lim:pick")],
        [InlineKeyboardButton(text="◀️ Назад к сводке", callback_data="sum:view:main")],
    ])
    return "\n".join(lines), kb


async def build_credit_cards_screen() -> tuple[str, InlineKeyboardMarkup]:
    cards = await get_credit_cards()
    lines = ["💳 <b>Кредитные карты и расчётные периоды</b>", ""]
    total_debt = 0.0

    for c in cards:
        total_debt += c["spent"]
        avail = c["available"]
        lim = c["credit_limit"]
        used_pct = (c["spent"] / lim * 100) if lim > 0 else 0
        icon = "🔴" if used_pct >= 85 else ("🟡" if used_pct >= 50 else "🟢")
        grace_line = None
        if c.get("grace_due_date"):
            from datetime import date as _d
            try:
                due_d = _d.fromisoformat(c["grace_due_date"])
                days_left = (due_d - _d.today()).days
                g_amt = float(c.get("grace_amount") or 0) or float(c["spent"])
                g_icon = "🚨" if days_left < 0 else ("🔥" if days_left <= 2 else "⏳")
                when = "ПРОСРОЧЕН!" if days_left < 0 else ("СЕГОДНЯ!" if days_left == 0 else f"через {days_left} дн.")
                grace_line = f"   • {g_icon} Грейс до <b>{due_d.strftime('%d.%m')}</b> ({when}) — <b>{fmt_rub(g_amt)} ₽</b>"
            except Exception:
                pass
        lines.extend([
            f"{icon} <b>{c['name']}</b>",
            f"   • Доступно: <b>{fmt_rub(avail)} ₽</b> из {fmt_rub(lim)} ₽",
            f"   • К закрытию (долг): <b>{fmt_rub(c['spent'])} ₽</b>",
        ])
        if grace_line:
            lines.append(grace_line)
        lines.append("")

    lines.append(f"💰 <b>Всего к погашению по картам: {fmt_rub(total_debt)} ₽</b>")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Закрыть период (погасить)", callback_data="cc:repay:menu")],
        [InlineKeyboardButton(text="⚙️ Лимиты и текущий долг", callback_data="cc:cfg:menu")],
        [InlineKeyboardButton(text="◀️ Назад к сводке", callback_data="sum:view:main")],
    ])
    return "\n".join(lines), kb


def format_search_results(res: dict) -> str:
    q_esc = html.escape(res["query"])
    if res["count"] == 0:
        return (
            f"🔎 <b>Результаты поиска: «{q_esc}»</b>\n\n"
            "Ничего не найдено ни на листе «Траты», ни в «Архив трат»."
        )

    lines = [
        f"🔎 <b>Результаты поиска: «{q_esc}»</b>",
        "",
        f"• Найдено операций: <b>{res['count']}</b>",
        f"• Общая сумма: <b>{fmt_rub(res['total'])} ₽</b>",
    ]
    if res["cur_count"] > 0 and res["arch_count"] > 0:
        lines.append(
            f"  <i>(Траты: {res['cur_count']} шт. / {fmt_rub(res['cur_total'])} ₽ | "
            f"Архив: {res['arch_count']} шт. / {fmt_rub(res['arch_total'])} ₽)</i>"
        )

    lines.append("")
    for item in res["items"][:15]:
        title = html.escape(item["desc"] or item["category"])
        cat_esc = html.escape(item["category"])
        amt_esc = html.escape(item["amount_str"])
        src_badge = f"Архив {item['period']}" if item["source"] == "Архив" else "Траты"
        line = f"• <b>{item['date']}</b> — {title} (<i>{cat_esc}</i>) — <b>{amt_esc}</b> [{src_badge}]"
        if item["note"]:
            line += f"\n   <i>Прим.: {html.escape(item['note'])}</i>"
        lines.append(line)

    if res["count"] > 15:
        lines.append(f"\n<i>Показаны последние 15 из {res['count']} операций.</i>")

    return "\n".join(lines)


def get_search_result_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔎 Новый поиск", callback_data="sum:search"),
            InlineKeyboardButton(text="◀️ К сводке", callback_data="sum:view:main"),
        ]
    ])


@router.message(F.text == "📊 Сводка бюджета")
async def show_summary(message: Message, state: FSMContext):
    await state.clear()
    steps = ["Читаю лист «Общие расходы»", "Считаю дневной лимит", "Формирую сводку"]
    async with LiveLoader(message, "Загружаю сводку бюджета", steps) as ldr:
        data, daily = await asyncio.gather(
            asyncio.to_thread(sheets_client.get_budget_summary),
            asyncio.to_thread(sheets_client.get_daily_budget_allowance),
        )
        await ldr.finish(render_main_summary(data, daily), reply_markup=get_summary_kb("main"))


@router.callback_query(F.data.startswith("sum:view:"))
async def switch_summary_tab(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    tab = cb.data.split(":")[-1]
    if tab == "daily":
        daily = await asyncio.to_thread(sheets_client.get_daily_budget_allowance)
        text = render_daily_allowance_screen(daily)
    elif tab == "goals":
        data = await asyncio.to_thread(sheets_client.get_budget_summary)
        text = render_goals_summary(data)
    else:
        tab = "main"
        data, daily = await asyncio.gather(
            asyncio.to_thread(sheets_client.get_budget_summary),
            asyncio.to_thread(sheets_client.get_daily_budget_allowance),
        )
        text = render_main_summary(data, daily)

    try:
        await cb.message.edit_text(text, reply_markup=get_summary_kb(tab), parse_mode="HTML")
    except Exception:
        pass
    await cb.answer("Данные обновлены")


@router.callback_query(F.data == "sum:daily")
async def show_daily_allowance_tab(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    daily = await asyncio.to_thread(sheets_client.get_daily_budget_allowance)
    try:
        await cb.message.edit_text(
            render_daily_allowance_screen(daily),
            reply_markup=get_summary_kb("daily"),
            parse_mode="HTML",
        )
    except Exception:
        pass
    await cb.answer()


# ================= КРЕДИТНЫЕ КАРТЫ И ЗАКРЫТИЕ ПЕРИОДА =================

@router.callback_query(F.data == "sum:cards")
async def show_credit_cards_dashboard(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await build_credit_cards_screen()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "cc:repay:menu")
async def cc_repay_select_card(cb: CallbackQuery):
    cards = await get_credit_cards()
    rows = [
        [InlineKeyboardButton(
            text=f"💳 {c['name']} (долг {fmt_rub(c['spent'])} ₽)",
            callback_data=f"cc:repay:card:{c['id']}",
        )]
        for c in cards
    ]
    rows.append([InlineKeyboardButton(text="◀️ Назад к картам", callback_data="sum:cards")])
    await cb.message.edit_text(
        "✅ <b>Закрытие расчётного периода</b>\n\nВыберите карту, которую погасили:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("cc:repay:card:"))
async def cc_repay_options(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return

    await state.update_data(cc_card_id=card_id)
    rows = []
    if card["spent"] > 0:
        rows.append([InlineKeyboardButton(
            text=f"💯 Закрыть полностью ({fmt_rub(card['spent'])} ₽)",
            callback_data=f"cc:repay:full:{card_id}",
        )])
        rows.append([InlineKeyboardButton(
            text="💵 Внести частичную сумму",
            callback_data=f"cc:repay:part:{card_id}",
        )])
    rows.append([InlineKeyboardButton(
        text="💸 Записать проценты / комиссию в «Траты»",
        callback_data=f"cc:fee:{card_id}",
    )])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="cc:repay:menu")])

    await cb.message.edit_text(
        f"💳 <b>{card['name']}</b>\n"
        f"• Кредитный лимит: <b>{fmt_rub(card['credit_limit'])} ₽</b>\n"
        f"• Доступно сейчас: <b>{fmt_rub(card['available'])} ₽</b>\n"
        f"• Долг к закрытию: <b>{fmt_rub(card['spent'])} ₽</b>\n\n"
        "<i>Погашение основного долга восстановит доступный баланс карты без дублирования покупок в «Тратах».</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("cc:repay:full:"))
async def cc_repay_full_confirm(cb: CallbackQuery, bot: Bot):
    card_id = int(cb.data.split(":")[-1])
    updated, repaid = await repay_credit_card(card_id, None)
    if not updated:
        await cb.answer("Карта не найдена.", show_alert=True)
        return

    msg = (
        f"✅ <b>Расчётный период закрыт!</b>\n\n"
        f"💳 <b>{updated['name']}</b>\n"
        f"• Погашено: <b>{fmt_rub(repaid)} ₽</b>\n"
        f"• Доступный баланс: <b>{fmt_rub(updated['available'])} ₽</b> из {fmt_rub(updated['credit_limit'])} ₽"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 К списку карт", callback_data="sum:cards")],
    ])
    await cb.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Период закрыт!")

    await notify_partner(
        bot,
        cb.from_user.id,
        f"✅ <b>Закрыт период по кредитке</b>\n"
        f"• Карта: <b>{updated['name']}</b>\n"
        f"• Погашено: <b>{fmt_rub(repaid)} ₽</b>\n"
        f"• Доступно: <b>{fmt_rub(updated['available'])} ₽</b>",
    )


@router.callback_query(F.data.startswith("cc:repay:part:"))
async def cc_repay_partial_prompt(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return

    await state.update_data(cc_card_id=card_id)
    await state.set_state(CardFSM.partial_repay)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"cc:repay:card:{card_id}")],
    ])
    await cb.message.edit_text(
        f"💵 Введите сумму погашения для <b>{card['name']}</b> (текущий долг: {fmt_rub(card['spent'])} ₽):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(CardFSM.partial_repay)
async def cc_repay_partial_save(message: Message, state: FSMContext, bot: Bot):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректную положительную сумму:")
        return

    data = await state.get_data()
    card_id = data["cc_card_id"]
    await state.clear()

    updated, repaid = await repay_credit_card(card_id, val)
    if not updated:
        await message.answer("Карта не найдена.")
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 К списку карт", callback_data="sum:cards")],
    ])
    await message.answer(
        f"✅ <b>Внесено погашение по кредитке</b>\n\n"
        f"💳 <b>{updated['name']}</b>\n"
        f"• Погашено: <b>{fmt_rub(repaid)} ₽</b>\n"
        f"• Остаток долга: <b>{fmt_rub(updated['spent'])} ₽</b>\n"
        f"• Доступно: <b>{fmt_rub(updated['available'])} ₽</b>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await notify_partner(
        bot,
        message.from_user.id,
        f"💳 <b>Частичное погашение кредитки</b>\n"
        f"• Карта: <b>{updated['name']}</b>\n"
        f"• Внесено: <b>{fmt_rub(repaid)} ₽</b>\n"
        f"• Остаток долга: <b>{fmt_rub(updated['spent'])} ₽</b>",
    )


@router.callback_query(F.data.startswith("cc:fee:"))
async def cc_fee_prompt(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return

    await state.update_data(cc_card_id=card_id)
    await state.set_state(CardFSM.fee_amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"cc:repay:card:{card_id}")],
    ])
    await cb.message.edit_text(
        f"💸 Введите сумму процентов, комиссии или обслуживания по карте <b>{card['name']}</b> (запишется в лист «Траты»):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(CardFSM.fee_amount)
async def cc_fee_save(message: Message, state: FSMContext, bot: Bot):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректную сумму:")
        return

    data = await state.get_data()
    card = await get_credit_card_by_id(data["cc_card_id"])
    await state.clear()

    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    cat = next((c for c in cats if "проч" in c.lower()), cats[-1])
    today_str = datetime.now().strftime("%d.%m.%Y")
    amt_val = int(val) if val.is_integer() else val
    note = f"Проценты/комиссия [{card['name']}]" if card else "Проценты/комиссия по кредитке"

    row = await asyncio.to_thread(
        sheets_client.add_expense,
        today_str,
        cat,
        "Проценты / обслуживание кредитной карты",
        amt_val,
        "Кредитная карта",
        note,
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 К списку карт", callback_data="sum:cards")],
    ])
    await message.answer(
        f"✅ Комиссия <b>{amt_val} ₽</b> записана в «Траты» (строка {row}, категория «{cat}»).",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await notify_partner(
        bot,
        message.from_user.id,
        f"💸 <b>Комиссия / проценты по кредитке</b>\n• Карта: <b>{card['name'] if card else 'Кредитка'}</b>\n• Сумма: <b>{amt_val} ₽</b>",
    )


# --- Настройка лимитов и начального долга по картам ---

@router.callback_query(F.data == "cc:cfg:menu")
async def cc_cfg_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    cards = await get_credit_cards()
    rows = [
        [InlineKeyboardButton(text=f"⚙️ {c['name']}", callback_data=f"cc:cfg:card:{c['id']}")]
        for c in cards
    ]
    rows.append([InlineKeyboardButton(text="➕ Добавить новую карту", callback_data="cc:cfg:add")])
    rows.append([InlineKeyboardButton(text="◀️ Назад к картам", callback_data="sum:cards")])

    await cb.message.edit_text(
        "⚙️ <b>Настройка кредитных карт</b>\n\nВыберите карту для изменения лимита или текущего долга:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("cc:cfg:card:"))
async def cc_cfg_card_actions(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return

    await state.update_data(cc_card_id=card_id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Изменить кредитный лимит", callback_data=f"cc:cfg:lim:{card_id}")],
        [InlineKeyboardButton(text="🧾 Задать текущий долг (потрачено)", callback_data=f"cc:cfg:spent:{card_id}")],
        [InlineKeyboardButton(text="⏳ Настроить грейс-период", callback_data=f"cc:cfg:grace:{card_id}")],
        *([[InlineKeyboardButton(text="🗑 Сбросить грейс-период", callback_data=f"cc:cfg:grace_clear:{card_id}")]] if card.get("grace_due_date") else []),
        [InlineKeyboardButton(text="◀️ Назад", callback_data="cc:cfg:menu")],
    ])
    await cb.message.edit_text(
        f"⚙️ <b>{card['name']}</b>\n"
        f"• Кредитный лимит: <b>{fmt_rub(card['credit_limit'])} ₽</b>\n"
        f"• Текущий долг: <b>{fmt_rub(card['spent'])} ₽</b>\n"
        f"• Доступный баланс: <b>{fmt_rub(card['available'])} ₽</b>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("cc:cfg:lim:"))
async def cc_cfg_lim_prompt(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    await state.update_data(cc_card_id=card_id)
    await state.set_state(CardFSM.edit_limit)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"cc:cfg:card:{card_id}")],
    ])
    await cb.message.edit_text("💵 Введите новый общий кредитный лимит карты (число):", reply_markup=kb)
    await cb.answer()


@router.message(CardFSM.edit_limit)
async def cc_cfg_lim_save(message: Message, state: FSMContext):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное положительное число:")
        return

    data = await state.get_data()
    await state.clear()
    await update_credit_card_settings(data["cc_card_id"], new_limit=val)
    text, kb = await build_credit_cards_screen()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("cc:cfg:spent:"))
async def cc_cfg_spent_prompt(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    await state.update_data(cc_card_id=card_id)
    await state.set_state(CardFSM.edit_spent)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"cc:cfg:card:{card_id}")],
    ])
    await cb.message.edit_text(
        "🧾 Введите текущую сумму задолженности по этой карте (число, или 0 если карта пустая):",
        reply_markup=kb,
    )
    await cb.answer()


@router.message(CardFSM.edit_spent)
async def cc_cfg_spent_save(message: Message, state: FSMContext):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val < 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите число 0 или больше:")
        return

    data = await state.get_data()
    await state.clear()
    await update_credit_card_settings(data["cc_card_id"], new_spent=val)
    text, kb = await build_credit_cards_screen()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "cc:cfg:add")
async def cc_cfg_add_name(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CardFSM.new_name)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cc:cfg:menu")],
    ])
    await cb.message.edit_text("💳 Введите название новой кредитной карты:", reply_markup=kb)
    await cb.answer()


@router.message(CardFSM.new_name)
async def cc_cfg_add_limit(message: Message, state: FSMContext):
    await state.update_data(new_card_name=message.text.strip())
    await state.set_state(CardFSM.new_limit)
    await message.answer("💵 Введите кредитный лимит новой карты (число):")


@router.message(CardFSM.new_limit)
async def cc_cfg_add_finish(message: Message, state: FSMContext):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное положительное число:")
        return

    data = await state.get_data()
    await state.clear()
    await add_credit_card(data["new_card_name"], val, 0.0)
    text, kb = await build_credit_cards_screen()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


# ================= НЕДЕЛЬНЫЙ ОТЧЁТ И ГРАФИКИ =================

@router.callback_query(F.data == "sum:weekly")
async def send_weekly_now(cb: CallbackQuery):
    await cb.answer("Собираю итоги недели...")
    w = await asyncio.to_thread(sheets_client.get_weekly_expenses_summary)
    goals_block = ""
    try:
        from database import get_weekly_goals_digest
        from handlers.goals import format_weekly_goals_block
        digest = await get_weekly_goals_digest(today_date=datetime.now().date())
        goals_block = format_weekly_goals_block(digest)
    except Exception:
        goals_block = ""

    if w["count"] == 0:
        msg_empty = f"🗓 За период <b>{w['start_str']} — {w['end_str']}</b> трат ещё не было."
        if goals_block:
            msg_empty += "\n" + goals_block
        await cb.message.answer(msg_empty, parse_mode="HTML")
        return

    caption = format_weekly_report_text(w)
    extra_goals_msg = ""
    if goals_block:
        if len(caption) + len(goals_block) + 1 <= 1020:
            caption = caption + "\n" + goals_block
        else:
            extra_goals_msg = goals_block.lstrip()

    buf = await asyncio.to_thread(
        build_expenses_pie_chart,
        w["by_category"],
        f"Траты за неделю ({w['start_str']} — {w['end_str']})",
    )
    await cb.message.answer_photo(
        BufferedInputFile(buf.read(), filename="weekly_chart.png"),
        caption=caption,
        parse_mode="HTML",
    )
    if extra_goals_msg:
        await cb.message.answer(extra_goals_msg, parse_mode="HTML")


@router.callback_query(F.data == "sum:chart:exp")
async def send_expenses_chart(cb: CallbackQuery):
    await cb.answer("Строю график трат...")
    cat_totals = await asyncio.to_thread(sheets_client.get_expenses_by_category)
    if not cat_totals:
        await cb.message.answer("На листе «Траты» пока нет данных для построения графика.")
        return

    buf = await asyncio.to_thread(build_expenses_pie_chart, cat_totals)
    await cb.message.answer_photo(
        BufferedInputFile(buf.read(), filename="expenses_chart.png"),
        caption="🥧 Структура фактических трат за текущий месяц",
    )


@router.callback_query(F.data == "sum:chart:bud")
async def send_budget_chart(cb: CallbackQuery):
    await cb.answer("Строю график бюджета...")
    data = await asyncio.to_thread(sheets_client.get_budget_summary)
    buf = await asyncio.to_thread(build_budget_bar_chart, data["breakdown"], parse_rub_amount)
    await cb.message.answer_photo(
        BufferedInputFile(buf.read(), filename="budget_chart.png"),
        caption="📊 Ежемесячные расходы и накопления по направлениям",
    )


@router.callback_query(F.data == "sum:backup")
async def send_manual_backup(cb: CallbackQuery):
    await cb.answer("Собираю полный бэкап...")
    zip_path, filename = await build_full_backup_archive()
    try:
        await cb.message.answer_document(
            FSInputFile(zip_path, filename=filename),
            caption="🛡 <b>Полная резервная копия бота</b>\n(код, `.env`, ключи доступа и база `bot_data.db`)",
            parse_mode="HTML",
        )
    finally:
        if os.path.exists(zip_path):
            os.remove(zip_path)


# ================= ПОИСК ПО ТРАТАМ И АРХИВУ =================

@router.callback_query(F.data == "sum:search")
async def start_expense_search(cb: CallbackQuery, state: FSMContext):
    await state.set_state(SearchFSM.query)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="sum:view:main")],
    ])
    await cb.message.edit_text(
        "🔎 <b>Поиск по всем тратам и архиву</b>\n\n"
        "Введите слово или фразу для поиска (по описанию, категории, примечанию или месяцу архива, например: <code>Аптека</code>, <code>Озон</code>, <code>10.2026</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(SearchFSM.query)
async def process_search_fsm(message: Message, state: FSMContext):
    query = (message.text or "").strip()
    if len(query) < 2:
        await message.answer("Введите хотя бы 2 символа для поиска:")
        return

    await state.clear()
    steps = ["Сканирую лист «Траты»", "Проверяю «Архив трат»", "Считаю итоги"]
    async with LiveLoader(message, f"Поиск: {query[:24]}", steps) as ldr:
        res = await asyncio.to_thread(sheets_client.search_expenses, query)
        await ldr.finish(format_search_results(res), reply_markup=get_search_result_kb())


@router.message(F.text.regexp(r"(?i)^(поиск|найти)\s+(.+)$"))
async def quick_search_command(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^(поиск|найти)\s+(.+)$", message.text.strip())
    if not m:
        return
    query = m.group(2).strip()
    steps = ["Сканирую лист «Траты»", "Проверяю «Архив трат»", "Считаю итоги"]
    async with LiveLoader(message, f"Поиск: {query[:24]}", steps) as ldr:
        res = await asyncio.to_thread(sheets_client.search_expenses, query)
        await ldr.finish(format_search_results(res), reply_markup=get_search_result_kb())


# ================= ЛИМИТЫ ПО КАТЕГОРИЯМ =================

@router.callback_query(F.data == "sum:limits")
async def show_limits_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await build_limits_screen()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "sum:lim:pick")
async def pick_limit_category(cb: CallbackQuery, state: FSMContext):
    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    limits = await get_all_category_limits()
    await state.update_data(lim_cats=cats)

    rows = []
    for i in range(0, len(cats), 2):
        row = []
        for j, c in enumerate(cats[i:i + 2]):
            mark = "🎯 " if c in limits else ""
            row.append(InlineKeyboardButton(text=f"{mark}{c}", callback_data=f"sum:lim:cat:{i + j}"))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="◀️ Назад к лимитам", callback_data="sum:limits")])

    await cb.message.edit_text(
        "📂 Выберите категорию для установки или удаления лимита:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("sum:lim:cat:"))
async def prompt_limit_amount(cb: CallbackQuery, state: FSMContext):
    idx = int(cb.data.split(":")[-1])
    data = await state.get_data()
    cats = data.get("lim_cats") or await asyncio.to_thread(sheets_client.get_expense_categories)
    cat = cats[idx]

    await state.update_data(lim_category=cat)
    await state.set_state(LimitFSM.amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="sum:limits")],
    ])
    await cb.message.edit_text(
        f"🎯 Категория: <b>{cat}</b>\n\n"
        "💵 Введите месячный лимит в рублях (число).\n"
        "<i>Чтобы убрать лимит для этой категории, введите 0.</i>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(LimitFSM.amount)
async def save_limit_amount(message: Message, state: FSMContext, bot: Bot):
    raw = message.text.strip().replace(" ", "").replace(",", ".")
    try:
        val = float(raw)
        if val < 0:
            raise ValueError
    except ValueError:
        await message.answer("Введите корректное число (0 или больше):")
        return

    data = await state.get_data()
    cat = data["lim_category"]
    await set_category_limit(cat, val)
    await state.clear()

    text, kb = await build_limits_screen()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")

    if val > 0:
        await notify_partner(
            bot,
            message.from_user.id,
            f"🎯 <b>Установлен лимит на категорию</b>\n• Категория: <b>{cat}</b>\n• Лимит в месяц: <b>{fmt_rub(val)} ₽</b>",
        )
    else:
        await notify_partner(
            bot,
            message.from_user.id,
            f"🎯 <b>Удалён лимит</b> по категории «<b>{cat}</b>»",
        )


# ================= ИТОГИ МЕСЯЦА (ТОЛЬКО ЧТЕНИЕ) =================

def format_monthly_report_text(m: dict) -> str:
    lines = [
        f"📆 <b>Итоги месяца: {html.escape(m['month_label'])}</b>",
        "",
        f"💸 Потрачено (повседневные): <b>{fmt_rub(m['total'])} ₽</b>",
        f"🧾 Операций: <b>{m['count']}</b> (средний чек — <b>{fmt_rub(m['avg'])} ₽</b>)",
    ]
    if m.get("prev_total", 0) > 0 and m["count"] > 0:
        diff = m["total"] - m["prev_total"]
        diff_pct = (diff / m["prev_total"]) * 100
        sign = "+" if diff > 0 else ("−" if diff < 0 else "")
        lines.append(
            f"📊 К прошлому месяцу ({html.escape(m['prev_month_name'])}): "
            f"<b>{sign}{fmt_rub(abs(diff))} ₽</b> ({sign}{abs(diff_pct):.0f}%)"
        )
    if m.get("income_total", 0) > 0:
        lines.append(f"📥 Доходы («Зарплата»): <b>{fmt_rub(m['income_total'])} ₽</b>")
    if m.get("savings_total", 0) > 0:
        lines.append(f"🏦 Накопления: <b>{fmt_rub(m['savings_total'])} ₽</b>")

    if m.get("top_items"):
        lines.append("\n<b>Крупнейшие траты месяца:</b>")
        for label, amt, d_str in m["top_items"]:
            short_lbl = html.escape(label[:34] + ("…" if len(label) > 34 else ""))
            date_part = f" ({d_str[:5]})" if d_str else ""
            lines.append(f"• {short_lbl}{date_part} — <b>{fmt_rub(amt)} ₽</b>")

    if m.get("source_note"):
        note_s = f"\n<i>Источник: {html.escape(m['source_note'])} (только чтение)</i>"
        if m.get("cur_count", 0) > 0 and m.get("arch_count", 0) > 0:
            note_s += "\n<i>⚠️ Данные нашлись сразу на двух листах — проверьте, нет ли дублей.</i>"
        lines.append(note_s)

    text = "\n".join(lines)
    if len(text) > 1000:
        text = text[:997].rsplit("\n", 1)[0] + "\n…"
    return text


def get_monthly_nav_kb(year: int, month: int) -> InlineKeyboardMarkup:
    today = date.today()
    prev_y, prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
    row = [InlineKeyboardButton(
        text=f"◀️ {prev_m:02d}.{prev_y}",
        callback_data=f"sum:monthly:{prev_y}:{prev_m}",
    )]
    if (year, month) < (today.year, today.month):
        next_y, next_m = (year + 1, 1) if month == 12 else (year, month + 1)
        row.append(InlineKeyboardButton(
            text=f"{next_m:02d}.{next_y} ▶️",
            callback_data=f"sum:monthly:{next_y}:{next_m}",
        ))
    return InlineKeyboardMarkup(inline_keyboard=[row])


async def _reply_monthly_report(cb: CallbackQuery, year: int | None = None, month: int | None = None):
    await cb.answer("Собираю итоги месяца...")
    m = await asyncio.to_thread(sheets_client.get_monthly_expenses_summary, year, month)
    kb = get_monthly_nav_kb(m["year"], m["month"])

    if m["count"] == 0 and m["income_total"] == 0 and m["savings_total"] == 0:
        await cb.message.answer(
            f"📆 За <b>{html.escape(m['month_label'])}</b> записей не найдено ни на листе «Траты», ни в «Архив трат».",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return

    caption = format_monthly_report_text(m)
    if m["by_category"] and m["total"] > 0:
        buf = await asyncio.to_thread(
            build_expenses_pie_chart,
            m["by_category"],
            f"Траты за {m['month_label']}",
        )
        await cb.message.answer_photo(
            BufferedInputFile(buf.read(), filename=f"monthly_{m['year']}_{m['month']:02d}.png"),
            caption=caption,
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        await cb.message.answer(caption, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "sum:monthly")
async def send_monthly_default(cb: CallbackQuery):
    await _reply_monthly_report(cb)


@router.callback_query(F.data.startswith("sum:monthly:"))
async def send_monthly_period(cb: CallbackQuery):
    _, _, y_s, m_s = cb.data.split(":", 3)
    await _reply_monthly_report(cb, int(y_s), int(m_s))

@router.callback_query(F.data.startswith("cc:cfg:grace_clear:"))
async def cc_cfg_grace_clear(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    await state.clear()
    await update_credit_card_settings(card_id, clear_grace=True)
    text, kb = await build_credit_cards_screen()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Грейс-период сброшен")


@router.callback_query(F.data.startswith("cc:cfg:grace:"))
async def cc_cfg_grace_date_prompt(cb: CallbackQuery, state: FSMContext):
    card_id = int(cb.data.split(":")[-1])
    await state.update_data(cc_card_id=card_id)
    await state.set_state(CardFSM.edit_grace_date)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"cc:cfg:card:{card_id}")],
    ])
    await cb.message.edit_text(
        "⏳ <b>Грейс-период (без процентов)</b>\n\n"
        "Введите дату окончания льготного периода в формате <code>ДД.ММ</code> или <code>ДД.ММ.ГГГГ</code> "
        "(например: <code>25.01</code>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(CardFSM.edit_grace_date)
async def cc_cfg_grace_date_save(message: Message, state: FSMContext):
    from datetime import date as _d, datetime as _dt
    raw = (message.text or "").strip()
    due_d = None
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%d.%m"):
        try:
            parsed = _dt.strptime(raw, fmt).date()
            if fmt == "%d.%m":
                today = _d.today()
                parsed = parsed.replace(year=today.year)
                if parsed < today:
                    parsed = parsed.replace(year=today.year + 1)
            due_d = parsed
            break
        except ValueError:
            continue
    if not due_d:
        await message.answer("Неверный формат даты. Введите, например, <code>25.01</code> или <code>25.01.2027</code>:", parse_mode="HTML")
        return

    data = await state.get_data()
    await state.update_data(grace_due_date=due_d.isoformat())
    await state.set_state(CardFSM.edit_grace_amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"cc:cfg:card:{data['cc_card_id']}")],
    ])
    await message.answer(
        f"📅 Дата грейса: <b>{due_d.strftime('%d.%m.%Y')}</b>\n\n"
        "Введите сумму к погашению без процентов (или <code>0</code>, чтобы использовать весь текущий долг карты):",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(CardFSM.edit_grace_amount)
async def cc_cfg_grace_amount_save(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(" ", "").replace(",", ".")
    if raw in ("-", "0", "весь", "все", "всё"):
        val = 0.0
    else:
        try:
            val = float(raw)
            if val < 0:
                raise ValueError
        except ValueError:
            await message.answer("Введите число (0 или больше):")
            return

    data = await state.get_data()
    await state.clear()
    await update_credit_card_settings(
        data["cc_card_id"],
        grace_due_date=data["grace_due_date"],
        grace_amount=val,
    )
    text, kb = await build_credit_cards_screen()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")
