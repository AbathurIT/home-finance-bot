import asyncio
import html
import re
from datetime import date, datetime

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS, KOSTYA_ID, VIKA_ID
from database import (
    get_utility_meters,
    get_utility_meter_by_id,
    add_utility_meter,
    toggle_utility_meter_active,
    update_utility_meter_tariff,
    get_prev_utility_reading,
    save_utility_reading,
    get_meter_readings_history,
    delete_utility_reading,
    get_meters_period_snapshot,
    get_utility_history_by_period,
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

MONTHS_RU = {
    1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
    5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
    9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
}

METER_ALIASES = {
    "cold": ("хвс", "холодная вода", "холодная", "холодн", "хол"),
    "hot": ("гвс", "горячая вода", "горячая", "горяч", "гор"),
    "elec": ("электричество", "электро", "электр", "свет", "э/э"),
    "elec_day": ("свет день", "электро день", "день", "т1"),
    "elec_night": ("свет ночь", "электро ночь", "ночь", "т2"),
    "gas": ("газ",),
    "drain": ("водоотведение", "водоотв", "канализация", "канал"),
}


class MetersFSM(StatesGroup):
    # Пошаговый ввод всех счётчиков
    wizard_input = State()
    # Одиночный ввод / редактирование прошлого показания / тариф
    single_reading = State()
    prev_reading = State()
    edit_tariff = State()
    confirm_low = State()
    # Добавление своего счётчика
    add_name = State()
    add_unit = State()
    # Запись счёта ЖКХ в «Траты»
    exp_amount = State()
    exp_payment = State()
    exp_cc = State()


def fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def fmt_num(val: float) -> str:
    f = round(float(val), 3)
    if f.is_integer():
        return str(int(f))
    return f"{f:.3f}".rstrip("0").rstrip(".")


def fmt_tariff(val: float) -> str:
    t = round(float(val or 0), 4)
    if t <= 0:
        return "не задан"
    s = f"{t:.2f}" if round(t, 2) == t else f"{t:.4f}".rstrip("0")
    return f"{s.replace('.', ',')} ₽"


def cur_period_str(today: date | None = None) -> str:
    return (today or date.today()).strftime("%Y-%m")


def prev_period_of(period: str) -> str:
    y, m = map(int, period.split("-"))
    if m == 1:
        return f"{y - 1}-12"
    return f"{y}-{m - 1:02d}"


def fmt_period_ru(period: str) -> str:
    try:
        y, m = map(int, period.split("-"))
        return f"{MONTHS_RU[m]} {y}"
    except Exception:
        return period


def parse_positive_float(raw: str, allow_zero: bool = True) -> float | None:
    cleaned = (raw or "").strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
    cleaned = re.sub(r"[^\d.]", "", cleaned)
    if not cleaned or cleaned.count(".") > 1:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if val < 0 or (not allow_zero and val == 0):
        return None
    return val


def _meter_match_keys(meter: dict) -> list[str]:
    keys = []
    code = (meter.get("code") or "").strip()
    if code in METER_ALIASES:
        keys.extend(METER_ALIASES[code])
    for field in ("short_name", "name"):
        v = (meter.get(field) or "").strip().lower().replace("ё", "е")
        if v:
            keys.append(v)
    return sorted(set(keys), key=len, reverse=True)


def parse_quick_readings(raw_body: str, active_meters: list[dict]) -> list[tuple[dict, float]]:
    """Разбирает строки вида 'хвс 245,4 гвс 118 свет 1540' в пары (meter, value)."""
    text = (raw_body or "").strip().lower().replace("ё", "е")
    # Заменяем запятую между цифрами на точку (чтобы '125,4' не дробилось)
    text = re.sub(r"(\d),(\d)", r"\1.\2", text)
    # Выбираем самые длинные алиасы первыми (чтобы 'свет день' не сматчился как 'свет')
    alias_pairs: list[tuple[str, dict]] = []
    for m in active_meters:
        for k in _meter_match_keys(m):
            alias_pairs.append((k, m))
    alias_pairs.sort(key=lambda x: len(x[0]), reverse=True)

    if not alias_pairs:
        return []

    found_by_id: dict[int, tuple[dict, float]] = {}
    used_spans: list[tuple[int, int]] = []

    def _overlaps(s: int, e: int) -> bool:
        return any(not (e <= us or s >= ue) for us, ue in used_spans)

    for alias, meter in alias_pairs:
        pat = (
            r"(?<![а-яa-z0-9])" + re.escape(alias)
            + r"(?:\s*[:=\-]?\s*)(\d+(?:\.\d{1,4})?)(?![а-яa-z0-9])"
        )
        for match in re.finditer(pat, text):
            if _overlaps(match.start(), match.end()):
                continue
            val = float(match.group(1))
            used_spans.append((match.start(), match.end()))
            found_by_id[int(meter["id"])] = (meter, round(val, 3))
            break

    return list(found_by_id.values())


def _estimate_period_summary(snapshot: list[dict]) -> dict:
    total_amt = 0.0
    filled_cnt = 0
    missing_tariff = False
    summary_parts = []
    for item in snapshot:
        m = item["meter"]
        r = item["current"]
        if not r:
            continue
        filled_cnt += 1
        cons = r.get("consumption")
        amt = float(r.get("amount") or 0)
        total_amt += amt
        if cons is not None and float(m.get("tariff") or 0) <= 0:
            missing_tariff = True
        if cons is not None:
            summary_parts.append(f"{m['short_name']} {fmt_num(cons)} {m['unit']}")
        else:
            summary_parts.append(f"{m['short_name']} {fmt_num(r['value'])}")
    return {
        "total_amt": round(total_amt, 2),
        "filled_cnt": filled_cnt,
        "total_cnt": len(snapshot),
        "missing_tariff": missing_tariff,
        "desc_tail": ", ".join(summary_parts),
    }


# ================= ГЛАВНОЕ МЕНЮ СЧЁТЧИКОВ =================

async def render_meters_menu(period: str | None = None) -> tuple[str, InlineKeyboardMarkup]:
    period = period or cur_period_str()
    snapshot = await get_meters_period_snapshot(period)
    agg = _estimate_period_summary(snapshot)

    lines = [
        f"📊 <b>Счётчики (ЖКХ) — {html.escape(fmt_period_ru(period))}</b>",
        "",
    ]

    if not snapshot:
        lines.append("Активных счётчиков нет — добавьте их в «⚙️ Тарифы и счётчики».")
    else:
        for item in snapshot:
            m = item["meter"]
            r = item["current"]
            p = item["previous"]
            icon = m.get("icon") or "📟"
            name_s = html.escape(m["short_name"])
            unit_s = html.escape(m["unit"])
            if r:
                val_s = fmt_num(r["value"])
                if r.get("consumption") is not None:
                    c_s = fmt_num(r["consumption"])
                    amt = float(r.get("amount") or 0)
                    amt_s = f" (~<b>{fmt_rub(amt)} ₽</b>)" if amt > 0 else ""
                    lines.append(f"✅ {icon} <b>{name_s}</b>: {val_s} <i>(+{c_s} {unit_s})</i>{amt_s}")
                else:
                    lines.append(f"✅ {icon} <b>{name_s}</b>: <b>{val_s}</b> {unit_s} <i>(первое показание)</i>")
            else:
                prev_s = f"прошл.: {fmt_num(p['value'])}" if p else "ещё нет показаний"
                lines.append(f"▫️ {icon} <b>{name_s}</b>: не внесено <i>({prev_s})</i>")

        lines.append("")
        lines.append(f"• Заполнено: <b>{agg['filled_cnt']} / {agg['total_cnt']}</b>")
        if agg["total_amt"] > 0:
            lines.append(f"• Сумма по счётчикам: <b>~{fmt_rub(agg['total_amt'])} ₽</b>")
        if agg["missing_tariff"]:
            lines.append("<i>💡 Задайте тарифы в «⚙️ Тарифы и счётчики», чтобы видеть примерную сумму.</i>")

    lines.extend([
        "",
        "<i>Быстро в чат:</i> <code>показания хвс 245.4 гвс 118 свет 1540</code>",
    ])

    rows: list[list[InlineKeyboardButton]] = []
    if snapshot:
        wizard_label = (
            f"📝 Внести оставшиеся ({agg['total_cnt'] - agg['filled_cnt']})"
            if 0 < agg["filled_cnt"] < agg["total_cnt"]
            else ("🔄 Обновить все" if agg["filled_cnt"] == agg["total_cnt"] else "📝 Внести все")
        )
        rows.append([
            InlineKeyboardButton(text=wizard_label, callback_data="mtr:all"),
            InlineKeyboardButton(text="💸 В «Траты»", callback_data="mtr:exp"),
        ])
        for i in range(0, len(snapshot), 2):
            rows.append([
                InlineKeyboardButton(
                    text=(
                        f"{'✅ ' if it['current'] else ''}"
                        f"{it['meter'].get('icon') or '📟'} {it['meter']['short_name']}"
                    ),
                    callback_data=f"mtr:v:{it['meter']['id']}",
                )
                for it in snapshot[i:i + 2]
            ])

    rows.append([
        InlineKeyboardButton(text="📜 История", callback_data="mtr:hist"),
        InlineKeyboardButton(text="⚙️ Тарифы и счётчики", callback_data="mtr:cfg"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_meter_card(meter_id: int) -> tuple[str, InlineKeyboardMarkup] | tuple[None, None]:
    meter = await get_utility_meter_by_id(meter_id)
    if not meter:
        return None, None
    period = cur_period_str()
    prev_p = prev_period_of(period)
    history = await get_meter_readings_history(meter_id, limit=6)
    cur_r = next((r for r in history if r["period"] == period), None)
    prev_r = next((r for r in history if r["period"] < period), None)

    icon = meter.get("icon") or "📟"
    unit_s = html.escape(meter["unit"])
    status_s = "активен" if int(meter.get("is_active") or 0) == 1 else "скрыт"

    lines = [
        f"{icon} <b>{html.escape(meter['name'])}</b> <i>({status_s})</i>",
        "",
        f"• Тариф: <b>{fmt_tariff(meter.get('tariff') or 0)} / {unit_s}</b>",
    ]
    if prev_r:
        lines.append(
            f"• Прошлое показание ({fmt_period_ru(prev_r['period'])}): <b>{fmt_num(prev_r['value'])} {unit_s}</b>"
        )
    else:
        lines.append("• Прошлое показание: <i>не задано</i>")

    if cur_r:
        cons_s = f"+{fmt_num(cur_r['consumption'])} {unit_s}" if cur_r.get("consumption") is not None else "базовое"
        amt_s = f" (~{fmt_rub(cur_r['amount'])} ₽)" if float(cur_r.get("amount") or 0) > 0 else ""
        lines.append(
            f"• Текущее ({fmt_period_ru(period)}): <b>{fmt_num(cur_r['value'])} {unit_s}</b> ({cons_s}){amt_s}"
        )
    else:
        lines.append(f"• Текущее ({fmt_period_ru(period)}): <i>не внесено</i>")

    if history:
        lines.append("\n<b>Последние показания:</b>")
        for r in history[:5]:
            c_part = f" (+{fmt_num(r['consumption'])})" if r.get("consumption") is not None else ""
            a_part = f" — ~{fmt_rub(r['amount'])} ₽" if float(r.get("amount") or 0) > 0 else ""
            lines.append(f"• {fmt_period_ru(r['period'])}: <b>{fmt_num(r['value'])}</b>{c_part}{a_part}")

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="🔄 Обновить показание" if cur_r else "📝 Внести показание",
                callback_data=f"mtr:in:{meter_id}",
            ),
            InlineKeyboardButton(text="💰 Тариф", callback_data=f"mtr:trf:{meter_id}"),
        ],
        [
            InlineKeyboardButton(
                text=f"📅 Прошлое ({prev_p[-2:]}.{prev_p[:4]})",
                callback_data=f"mtr:prev:{meter_id}",
            ),
        ],
    ]
    if cur_r:
        rows.append([InlineKeyboardButton(
            text="🗑 Удалить текущее показание",
            callback_data=f"mtr:rdel:{cur_r['id']}",
        )])
    rows.append([
        InlineKeyboardButton(text="◀️ К счётчикам", callback_data="mtr:menu"),
        InlineKeyboardButton(text="⚙️ Настройки", callback_data="mtr:cfg"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


# ================= ВХОД И БЫСТРЫЕ КОМАНДЫ =================

@router.message(Command("meters", "jkh"))
async def cmd_meters(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_meters_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:сч[её]тчики|показания|жкх)$"))
async def open_meters_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_meters_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:сч[её]тчик(?:и)?|показания)\s+(.+)$"))
async def quick_add_meters_text(message: Message, state: FSMContext, bot: Bot):
    if await state.get_state() is not None:
        return
    m = re.match(r"(?i)^(?:сч[её]тчик(?:и)?|показания)\s+(.+)$", message.text.strip(), flags=re.S)
    if not m:
        return

    active_meters = await get_utility_meters(include_inactive=False)
    pairs = parse_quick_readings(m.group(1), active_meters)
    if not pairs:
        names_hint = ", ".join(x["short_name"].lower() for x in active_meters[:4]) or "хвс, гвс, свет"
        await message.answer(
            f"🤔 Не распознал счётчики и значения.\n"
            f"Пример: <code>показания {html.escape(names_hint.split(',')[0].strip())} 245.4</code>",
            parse_mode="HTML",
        )
        return

    period = cur_period_str()
    saved_lines = []
    warn_lines = []

    for meter, val in pairs:
        prev_r = await get_prev_utility_reading(meter["id"], period)
        if prev_r and val < float(prev_r["value"]):
            warn_lines.append(
                f"⚠️ {html.escape(meter['short_name'])}: <b>{fmt_num(val)}</b> меньше прошлого "
                f"({fmt_num(prev_r['value'])}) — не сохранено (проверьте в карточке)."
            )
            continue

        rec = await save_utility_reading(meter["id"], period, val, message.from_user.id)
        if rec:
            c_part = f" (+{fmt_num(rec['consumption'])} {meter['unit']})" if rec.get("consumption") is not None else ""
            a_part = f" ~<b>{fmt_rub(rec['amount'])} ₽</b>" if float(rec.get("amount") or 0) > 0 else ""
            saved_lines.append(
                f"• {meter.get('icon') or '📟'} <b>{html.escape(meter['short_name'])}</b>: "
                f"{fmt_num(val)}{c_part}{a_part}"
            )

    parts = []
    if saved_lines:
        parts.append(f"✅ <b>Показания сохранены ({fmt_period_ru(period)}):</b>\n" + "\n".join(saved_lines))
    if warn_lines:
        parts.append("\n".join(warn_lines))

    text, kb = await render_meters_menu(period)
    await message.answer("\n\n".join(parts) + "\n\n" + text, reply_markup=kb, parse_mode="HTML")

    if saved_lines:
        await notify_partner(
            bot,
            message.from_user.id,
            f"📊 <b>Переданы показания ЖКХ ({fmt_period_ru(period)}):</b>\n" + "\n".join(saved_lines),
        )


@router.callback_query(F.data == "mtr:menu")
async def open_meters_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_meters_menu()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("mtr:v:"))
async def view_meter_card_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    mid = int(cb.data.split(":")[-1])
    text, kb = await render_meter_card(mid)
    if not text:
        await cb.answer("Счётчик не найден.", show_alert=True)
        return
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= ПОШАГОВЫЙ МАСТЕР «ВНЕСТИ ВСЕ ПОКАЗАНИЯ» =================

async def _prompt_wizard_step(target: Message | CallbackQuery, state: FSMContext):
    data = await state.get_data()
    queue = data.get("mtr_queue") or []
    idx = int(data.get("mtr_idx", 0))
    period = data.get("mtr_period") or cur_period_str()

    if idx >= len(queue):
        saved_cnt = len(data.get("mtr_saved") or [])
        await state.clear()
        text, kb = await render_meters_menu(period)
        header = (
            f"✅ <b>Ввод завершён!</b> Сохранено показаний: <b>{saved_cnt}</b>\n\n"
            if saved_cnt
            else ""
        )
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(header + text, reply_markup=kb, parse_mode="HTML")
        else:
            await target.answer(header + text, reply_markup=kb, parse_mode="HTML")
        return

    mid = queue[idx]
    meter = await get_utility_meter_by_id(mid)
    if not meter:
        await state.update_data(mtr_idx=idx + 1)
        await _prompt_wizard_step(target, state)
        return

    prev_r = await get_prev_utility_reading(mid, period)
    prev_line = (
        f"• Прошлое ({fmt_period_ru(prev_r['period'])}): <b>{fmt_num(prev_r['value'])} {html.escape(meter['unit'])}</b>"
        if prev_r
        else "• Прошлое показание: <i>пока не задано</i>"
    )
    msg = (
        f"📝 <b>Счётчик {idx + 1} из {len(queue)} ({fmt_period_ru(period)})</b>\n\n"
        f"{meter.get('icon') or '📟'} <b>{html.escape(meter['name'])}</b>\n"
        f"{prev_line}\n\n"
        "Введите текущее показание (число, можно с точкой или запятой):"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⏭ Пропустить", callback_data="mtr:allskip"),
            InlineKeyboardButton(text="❌ Завершить", callback_data="mtr:menu"),
        ],
    ])
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "mtr:all")
async def start_wizard_all_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    period = cur_period_str()
    snapshot = await get_meters_period_snapshot(period)
    if not snapshot:
        await cb.answer("Нет активных счётчиков.", show_alert=True)
        return

    missing_ids = [it["meter"]["id"] for it in snapshot if not it["current"]]
    queue = missing_ids if missing_ids else [it["meter"]["id"] for it in snapshot]

    await state.set_state(MetersFSM.wizard_input)
    await state.update_data(mtr_queue=queue, mtr_idx=0, mtr_period=period, mtr_saved=[])
    await _prompt_wizard_step(cb, state)
    await cb.answer()


@router.callback_query(MetersFSM.wizard_input, F.data == "mtr:allskip")
async def wizard_skip_step_cb(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.update_data(mtr_idx=int(data.get("mtr_idx", 0)) + 1)
    await _prompt_wizard_step(cb, state)
    await cb.answer("Пропущено")


@router.message(MetersFSM.wizard_input)
async def wizard_input_value_msg(message: Message, state: FSMContext, bot: Bot):
    val = parse_positive_float(message.text or "")
    if val is None:
        await message.answer("Введите корректное неотрицательное число (например: <code>245.4</code>):", parse_mode="HTML")
        return

    data = await state.get_data()
    queue = data.get("mtr_queue") or []
    idx = int(data.get("mtr_idx", 0))
    period = data.get("mtr_period") or cur_period_str()
    mid = queue[idx]
    meter = await get_utility_meter_by_id(mid)
    prev_r = await get_prev_utility_reading(mid, period)

    if prev_r and val < float(prev_r["value"]):
        await state.update_data(
            pending_low={
                "mode": "wizard",
                "meter_id": mid,
                "period": period,
                "value": val,
                "prev_value": float(prev_r["value"]),
            }
        )
        await state.set_state(MetersFSM.confirm_low)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Всё равно сохранить (расход 0)", callback_data="mtr:lowok")],
            [InlineKeyboardButton(text="✏️ Ввести заново", callback_data="mtr:lowretry")],
        ])
        await message.answer(
            f"⚠️ <b>Внимание:</b> {fmt_num(val)} меньше прошлого показания "
            f"({fmt_num(prev_r['value'])}) по счётчику «{html.escape(meter['name'])}».\n"
            "Возможно, опечатка — или была замена счётчика?",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return

    rec = await save_utility_reading(mid, period, val, message.from_user.id)
    saved = list(data.get("mtr_saved") or [])
    if rec:
        saved.append(mid)
    await state.update_data(mtr_idx=idx + 1, mtr_saved=saved)

    if idx + 1 >= len(queue) and saved:
        await notify_partner(
            bot,
            message.from_user.id,
            f"📊 <b>Обновлены показания счётчиков (ЖКХ) за {fmt_period_ru(period)}</b> ({len(saved)} шт.)",
        )
    await _prompt_wizard_step(message, state)


# ================= ОДИНОЧНЫЙ ВВОД / ПРОШЛОЕ ПОКАЗАНИЕ / ТАРИФ =================

@router.callback_query(F.data.startswith("mtr:in:"))
async def single_reading_prompt(cb: CallbackQuery, state: FSMContext):
    mid = int(cb.data.split(":")[-1])
    meter = await get_utility_meter_by_id(mid)
    if not meter:
        await cb.answer("Счётчик не найден.", show_alert=True)
        return
    period = cur_period_str()
    prev_r = await get_prev_utility_reading(mid, period)
    prev_hint = (
        f"\nПрошлое показание: <b>{fmt_num(prev_r['value'])} {html.escape(meter['unit'])}</b>"
        if prev_r
        else ""
    )
    await state.set_state(MetersFSM.single_reading)
    await state.update_data(mtr_edit_id=mid, mtr_edit_period=period)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"mtr:v:{mid}")],
    ])
    await cb.message.edit_text(
        f"{meter.get('icon') or '📟'} <b>{html.escape(meter['name'])}</b> ({fmt_period_ru(period)}){prev_hint}\n\n"
        "Введите текущее показание:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MetersFSM.single_reading)
async def single_reading_save(message: Message, state: FSMContext, bot: Bot):
    val = parse_positive_float(message.text or "")
    if val is None:
        await message.answer("Введите корректное число (например: <code>125.4</code>):", parse_mode="HTML")
        return

    data = await state.get_data()
    mid = int(data["mtr_edit_id"])
    period = data.get("mtr_edit_period") or cur_period_str()
    meter = await get_utility_meter_by_id(mid)
    prev_r = await get_prev_utility_reading(mid, period)

    if prev_r and val < float(prev_r["value"]):
        await state.update_data(
            pending_low={
                "mode": "single",
                "meter_id": mid,
                "period": period,
                "value": val,
                "prev_value": float(prev_r["value"]),
            }
        )
        await state.set_state(MetersFSM.confirm_low)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Всё равно сохранить (расход 0)", callback_data="mtr:lowok")],
            [InlineKeyboardButton(text="✏️ Ввести заново", callback_data="mtr:lowretry")],
        ])
        await message.answer(
            f"⚠️ <b>{fmt_num(val)}</b> меньше прошлого показания (<b>{fmt_num(prev_r['value'])}</b>).\n"
            "Сохранить как есть (расход в этом месяце будет 0)?",
            reply_markup=kb,
            parse_mode="HTML",
        )
        return

    await state.clear()
    rec = await save_utility_reading(mid, period, val, message.from_user.id)
    text, kb = await render_meter_card(mid)
    await message.answer(f"✅ Показание <b>{fmt_num(val)}</b> сохранено:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    if meter and rec:
        c_s = f" (+{fmt_num(rec['consumption'])} {meter['unit']})" if rec.get("consumption") is not None else ""
        await notify_partner(
            bot,
            message.from_user.id,
            f"📊 <b>Показание {html.escape(meter['short_name'])}:</b> {fmt_num(val)}{c_s}",
        )


@router.callback_query(MetersFSM.confirm_low, F.data == "mtr:lowok")
async def confirm_low_reading_save(cb: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    p = data.get("pending_low")
    if not p:
        await state.clear()
        await cb.answer("Сессия устарела.", show_alert=True)
        return
    mid = int(p["meter_id"])
    period = p["period"]
    val = float(p["value"])
    await save_utility_reading(mid, period, val, cb.from_user.id)

    if p["mode"] == "wizard":
        saved = list(data.get("mtr_saved") or [])
        saved.append(mid)
        idx = int(data.get("mtr_idx", 0)) + 1
        await state.update_data(mtr_idx=idx, mtr_saved=saved, pending_low=None)
        await state.set_state(MetersFSM.wizard_input)
        await _prompt_wizard_step(cb, state)
        await cb.answer("Сохранено")
        return

    await state.clear()
    text, kb = await render_meter_card(mid)
    await cb.message.edit_text(
        f"✅ Сохранено <b>{fmt_num(val)}</b> (расход 0):\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Сохранено")


@router.callback_query(MetersFSM.confirm_low, F.data == "mtr:lowretry")
async def confirm_low_reading_retry(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    p = data.get("pending_low") or {}
    if p.get("mode") == "wizard":
        await state.update_data(pending_low=None)
        await state.set_state(MetersFSM.wizard_input)
        await _prompt_wizard_step(cb, state)
        await cb.answer()
        return

    mid = int(p.get("meter_id") or data.get("mtr_edit_id") or 0)
    await state.set_state(MetersFSM.single_reading)
    await state.update_data(pending_low=None)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"mtr:v:{mid}")],
    ])
    await cb.message.edit_text("✏️ Введите показание заново:", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("mtr:prev:"))
async def prev_reading_prompt(cb: CallbackQuery, state: FSMContext):
    mid = int(cb.data.split(":")[-1])
    meter = await get_utility_meter_by_id(mid)
    if not meter:
        await cb.answer("Счётчик не найден.", show_alert=True)
        return
    prev_p = prev_period_of(cur_period_str())
    await state.set_state(MetersFSM.prev_reading)
    await state.update_data(mtr_edit_id=mid, mtr_prev_period=prev_p)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"mtr:v:{mid}")],
    ])
    await cb.message.edit_text(
        f"📅 <b>Начальное / прошлое показание ({fmt_period_ru(prev_p)})</b>\n"
        f"{meter.get('icon') or '📟'} {html.escape(meter['name'])}\n\n"
        "Введите показание за прошлый месяц — расход за текущий месяц пересчитается автоматически:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MetersFSM.prev_reading)
async def prev_reading_save(message: Message, state: FSMContext):
    val = parse_positive_float(message.text or "")
    if val is None:
        await message.answer("Введите корректное неотрицательное число:")
        return
    data = await state.get_data()
    mid = int(data["mtr_edit_id"])
    prev_p = data.get("mtr_prev_period") or prev_period_of(cur_period_str())
    await state.clear()
    await save_utility_reading(mid, prev_p, val, message.from_user.id)
    text, kb = await render_meter_card(mid)
    await message.answer(
        f"✅ Прошлое показание ({fmt_period_ru(prev_p)}) сохранено: <b>{fmt_num(val)}</b>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("mtr:rdel:"))
async def delete_reading_cb(cb: CallbackQuery):
    rid = int(cb.data.split(":")[-1])
    deleted, meter = await delete_utility_reading(rid)
    if not deleted:
        await cb.answer("Показание уже удалено.", show_alert=True)
        return
    if not meter:
        await cb.message.edit_text("🗑 Показание удалено.")
        await cb.answer("Удалено")
        return
    text, kb = await render_meter_card(meter["id"])
    await cb.message.edit_text("🗑 Текущее показание удалено:\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")


@router.callback_query(F.data.startswith("mtr:trf:"))
async def edit_tariff_prompt(cb: CallbackQuery, state: FSMContext):
    mid = int(cb.data.split(":")[-1])
    meter = await get_utility_meter_by_id(mid)
    if not meter:
        await cb.answer("Счётчик не найден.", show_alert=True)
        return
    await state.set_state(MetersFSM.edit_tariff)
    await state.update_data(mtr_edit_id=mid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"mtr:v:{mid}")],
    ])
    await cb.message.edit_text(
        f"💰 <b>Тариф для «{html.escape(meter['name'])}»</b>\n"
        f"Сейчас: <b>{fmt_tariff(meter.get('tariff') or 0)} / {html.escape(meter['unit'])}</b>\n\n"
        "Введите цену за 1 единицу в рублях (например: <code>59.80</code> или <code>6,15</code>; <code>0</code> — сбросить):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(MetersFSM.edit_tariff)
async def edit_tariff_save(message: Message, state: FSMContext):
    val = parse_positive_float(message.text or "")
    if val is None:
        await message.answer("Введите корректную цену (число 0 или больше):")
        return
    data = await state.get_data()
    mid = int(data["mtr_edit_id"])
    await state.clear()
    updated = await update_utility_meter_tariff(mid, val)
    if not updated:
        await message.answer("Счётчик не найден.")
        return
    text, kb = await render_meter_card(mid)
    await message.answer(
        f"✅ Тариф обновлён: <b>{fmt_tariff(val)} / {html.escape(updated['unit'])}</b>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )


# ================= ИСТОРИЯ ПО МЕСЯЦАМ =================

@router.callback_query(F.data == "mtr:hist")
async def show_meters_history_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    periods = await get_utility_history_by_period(limit_periods=6)
    lines = ["📜 <b>История показаний ЖКХ (последние 6 мес.)</b>", ""]
    if not periods:
        lines.append("История пока пуста — внесите первые показания.")
    else:
        for block in periods:
            total_s = f" (~<b>{fmt_rub(block['total_amount'])} ₽</b>)" if block["total_amount"] > 0 else ""
            lines.append(f"<b>📅 {fmt_period_ru(block['period'])}</b>{total_s}")
            for it in block["items"]:
                c_s = f" (+{fmt_num(it['consumption'])} {it['unit']})" if it.get("consumption") is not None else ""
                a_s = f" · ~{fmt_rub(it['amount'])} ₽" if float(it.get("amount") or 0) > 0 else ""
                lines.append(f"   • {it['icon']} {html.escape(it['short_name'])}: {fmt_num(it['value'])}{c_s}{a_s}")
            lines.append("")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ К счётчикам", callback_data="mtr:menu")],
    ])
    await cb.message.edit_text("\n".join(lines), reply_markup=kb, parse_mode="HTML")
    await cb.answer()


# ================= НАСТРОЙКИ СЧЁТЧИКОВ И ДОБАВЛЕНИЕ ПРЕСЕТОВ =================

async def _render_meters_settings() -> tuple[str, InlineKeyboardMarkup]:
    all_meters = await get_utility_meters(include_inactive=True)
    lines = ["⚙️ <b>Тарифы и состав счётчиков</b>", ""]
    rows: list[list[InlineKeyboardButton]] = []

    for m in all_meters:
        is_act = int(m.get("is_active") or 0) == 1
        mark = "🟢" if is_act else "⚪️"
        t_s = fmt_tariff(m.get("tariff") or 0)
        lines.append(
            f"{mark} {m.get('icon') or '📟'} <b>{html.escape(m['name'])}</b> — {t_s}/{html.escape(m['unit'])}"
        )
        rows.append([
            InlineKeyboardButton(text=f"💰 {m['short_name']} ({t_s})", callback_data=f"mtr:trf:{m['id']}"),
            InlineKeyboardButton(text=("Скрыть" if is_act else "Включить"), callback_data=f"mtr:tog:{m['id']}"),
        ])

    lines.append("\n<i>Нажмите «➕» ниже, чтобы добавить ещё счётчик:</i>")
    rows.append([
        InlineKeyboardButton(text="➕ Газ", callback_data="mtr:addm:gas"),
        InlineKeyboardButton(text="➕ Свет (День/Ночь)", callback_data="mtr:addm:dn"),
    ])
    rows.append([
        InlineKeyboardButton(text="➕ Водоотведение", callback_data="mtr:addm:drain"),
        InlineKeyboardButton(text="➕ Свой счётчик", callback_data="mtr:addm:cust"),
    ])
    rows.append([InlineKeyboardButton(text="◀️ К счётчикам", callback_data="mtr:menu")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "mtr:cfg")
async def show_meters_settings_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await _render_meters_settings()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("mtr:tog:"))
async def toggle_meter_active_cb(cb: CallbackQuery):
    mid = int(cb.data.split(":")[-1])
    updated = await toggle_utility_meter_active(mid)
    if not updated:
        await cb.answer("Счётчик не найден.", show_alert=True)
        return
    text, kb = await _render_meters_settings()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass
    await cb.answer("Обновлено")


@router.callback_query(F.data.startswith("mtr:addm:"))
async def add_meter_preset_cb(cb: CallbackQuery, state: FSMContext):
    kind = cb.data.split(":")[-1]
    if kind == "gas":
        await add_utility_meter("Газ", "Газ", "м³", icon="🟦", code="gas")
        await cb.answer("Добавлен счётчик «Газ»")
    elif kind == "dn":
        await add_utility_meter("Электричество (День)", "День", "кВт·ч", icon="☀️", code="elec_day")
        await add_utility_meter("Электричество (Ночь)", "Ночь", "кВт·ч", icon="🌙", code="elec_night")
        await cb.answer("Добавлены «День» и «Ночь» (при желании скройте общий «Свет»)", show_alert=True)
    elif kind == "drain":
        await add_utility_meter("Водоотведение", "Канал.", "м³", icon="🚰", code="drain")
        await cb.answer("Добавлен счётчик «Водоотведение»")
    elif kind == "cust":
        await state.set_state(MetersFSM.add_name)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data="mtr:cfg")],
        ])
        await cb.message.edit_text("➕ Введите название нового счётчика (например: <i>«Отопление»</i>):", reply_markup=kb, parse_mode="HTML")
        await cb.answer()
        return

    text, kb = await _render_meters_settings()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


@router.message(MetersFSM.add_name)
async def add_custom_meter_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Введите название счётчика:")
        return
    await state.update_data(new_m_name=name)
    await state.set_state(MetersFSM.add_unit)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="м³", callback_data="mtr:unit:м³"),
            InlineKeyboardButton(text="кВт·ч", callback_data="mtr:unit:кВт·ч"),
            InlineKeyboardButton(text="Гкал", callback_data="mtr:unit:Гкал"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="mtr:cfg")],
    ])
    await message.answer(
        f"Счётчик: <b>{html.escape(name)}</b>\nВыберите единицу измерения или введите свою:",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(MetersFSM.add_unit, F.data.startswith("mtr:unit:"))
async def add_custom_meter_unit_cb(cb: CallbackQuery, state: FSMContext):
    unit = cb.data.split(":", 2)[-1]
    data = await state.get_data()
    name = data.get("new_m_name") or "Счётчик"
    await state.clear()
    await add_utility_meter(name, name[:12], unit, icon="📟")
    text, kb = await _render_meters_settings()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer(f"Добавлен: {name}")


@router.message(MetersFSM.add_unit)
async def add_custom_meter_unit_msg(message: Message, state: FSMContext):
    unit = (message.text or "").strip()[:12] or "ед."
    data = await state.get_data()
    name = data.get("new_m_name") or "Счётчик"
    await state.clear()
    await add_utility_meter(name, name[:12], unit, icon="📟")
    text, kb = await _render_meters_settings()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


# ================= ЗАПИСЬ СЧЁТА ЖКХ В «ТРАТЫ» =================

@router.callback_query(F.data == "mtr:ecancel")
async def cancel_meter_expense_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_meters_menu()
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Отменено")


@router.callback_query(F.data == "mtr:exp")
async def start_meter_expense_cb(cb: CallbackQuery, state: FSMContext):
    period = cur_period_str()
    snapshot = await get_meters_period_snapshot(period)
    agg = _estimate_period_summary(snapshot)

    note = f"ЖКХ {period[-2:]}.{period[:4]}" + (f": {agg['desc_tail']}" if agg["desc_tail"] else "")
    await state.update_data(
        mtr_exp_period=period,
        mtr_exp_est=agg["total_amt"],
        mtr_exp_note=note[:180],
    )
    await state.set_state(MetersFSM.exp_amount)

    rows: list[list[InlineKeyboardButton]] = []
    if agg["total_amt"] > 0:
        est_val = round(agg["total_amt"], 2)
        rows.append([InlineKeyboardButton(
            text=f"✅ Взять расчёт: ~{fmt_rub(est_val)} ₽",
            callback_data="mtr:expuse",
        )])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="mtr:ecancel")])

    est_line = f"\n• Расчёт по счётчикам: <b>~{fmt_rub(agg['total_amt'])} ₽</b>" if agg["total_amt"] > 0 else ""
    await cb.message.edit_text(
        f"💸 <b>Записать счёт ЖКХ в «Траты» ({fmt_period_ru(period)})</b>{est_line}\n\n"
        "Нажмите кнопку выше или введите фактическую итоговую сумму из квитанции (число, без ₽):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


async def _ask_meter_exp_payment(target: Message | CallbackQuery, state: FSMContext, amt_val: float | int):
    await state.update_data(mtr_exp_amount=amt_val)
    await state.set_state(MetersFSM.exp_payment)
    rows = [
        [InlineKeyboardButton(text=pm, callback_data=f"mtr:epay:{i}")]
        for i, pm in enumerate(PAYMENT_METHODS)
    ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="mtr:ecancel")])
    msg = f"Сумма счёта ЖКХ: <b>{amt_val} ₽</b>\n\n💳 Выберите способ оплаты:"
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(msg, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(msg, reply_markup=kb, parse_mode="HTML")


@router.callback_query(MetersFSM.exp_amount, F.data == "mtr:expuse")
async def use_estimated_meter_sum(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    est = float(data.get("mtr_exp_est") or 0)
    if est <= 0:
        await cb.answer("Расчётная сумма пуста — введите число.", show_alert=True)
        return
    amt_val = int(round(est)) if round(est, 2).is_integer() else round(est, 2)
    await _ask_meter_exp_payment(cb, state, amt_val)
    await cb.answer()


@router.message(MetersFSM.exp_amount)
async def input_meter_expense_amount(message: Message, state: FSMContext):
    val = parse_positive_float(message.text or "", allow_zero=False)
    if val is None:
        await message.answer("Введите положительную сумму счёта:")
        return
    amt_val = int(val) if val.is_integer() else round(val, 2)
    await _ask_meter_exp_payment(message, state, amt_val)


async def _finalize_meter_expense(
    cb: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    payment: str,
    cc_card: dict | None = None,
):
    data = await state.get_data()
    await state.clear()

    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    cat = next(
        (c for c in cats if any(k in c.lower() for k in ("коммун", "жкх", "квартплат", "счетчик", "счётчик"))),
        cats[-1],
    )
    today_str = datetime.now().strftime("%d.%m.%Y")
    period = data.get("mtr_exp_period") or cur_period_str()
    desc = f"Коммунальные услуги ({fmt_period_ru(period)})"
    amt_val = data["mtr_exp_amount"]
    note = data.get("mtr_exp_note") or ""
    if cc_card:
        note = f"{note} [{cc_card['name']}]".strip()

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
        f"• Сумма: <b>{amt_val} ₽</b>\n"
        f"• Оплата: {html.escape(pay_disp)}\n"
        f"• Примечание: {html.escape(note or '—')}{cc_line}"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="↩️ Отменить запись",
            callback_data=f"exp:undo:{row}:{today_str}:{amt_val}",
        )],
        [InlineKeyboardButton(text="📊 К счётчикам", callback_data="mtr:menu")],
    ])
    await cb.message.edit_text(
        f"✅ <b>Счёт ЖКХ записан в «Траты»</b> (строка {row})\n{details}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await notify_partner(bot, cb.from_user.id, f"💸 <b>Трата (ЖКХ)</b>\n{details}")

    limit_val = await get_category_limit(cat)
    if limit_val and limit_val > 0:
        cat_totals = await asyncio.to_thread(sheets_client.get_expenses_by_category)
        spent = cat_totals.get(cat, 0.0)
        pct = (spent / limit_val) * 100
        alert_text = None
        if pct >= 100:
            alert_text = (
                f"🚨 <b>Превышен лимит по категории «{html.escape(cat)}»!</b>\n"
                f"• Потрачено: <b>{fmt_rub(spent)} ₽</b> из <b>{fmt_rub(limit_val)} ₽</b> ({pct:.0f}%)"
            )
        elif pct >= 80:
            alert_text = (
                f"⚠️ <b>Лимит по категории «{html.escape(cat)}» почти исчерпан!</b>\n"
                f"• Потрачено: <b>{fmt_rub(spent)} ₽</b> из <b>{fmt_rub(limit_val)} ₽</b> ({pct:.0f}%)"
            )
        if alert_text:
            for uid in ALLOWED_USER_IDS:
                if uid and uid in ALLOWED_USER_IDS:
                    try:
                        await bot.send_message(uid, alert_text, parse_mode="HTML")
                    except Exception:
                        pass


@router.callback_query(MetersFSM.exp_payment, F.data.startswith("mtr:epay:"))
async def meter_expense_pick_pay(cb: CallbackQuery, state: FSMContext, bot: Bot):
    idx = int(cb.data.split(":")[-1])
    payment = PAYMENT_METHODS[idx]
    if payment == "Кредитная карта":
        cards = await get_credit_cards()
        if cards:
            await state.set_state(MetersFSM.exp_cc)
            rows = [
                [InlineKeyboardButton(
                    text=f"💳 {c['name']} (ост. {fmt_rub(c['available'])} ₽)",
                    callback_data=f"mtr:ecc:{c['id']}",
                )]
                for c in cards
            ]
            rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="mtr:ecancel")])
            await cb.message.edit_text(
                "💳 Выберите кредитную карту:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
            await cb.answer()
            return

    await _finalize_meter_expense(cb, state, bot, payment)
    await cb.answer("Записано в Траты!")


@router.callback_query(MetersFSM.exp_cc, F.data.startswith("mtr:ecc:"))
async def meter_expense_pick_cc(cb: CallbackQuery, state: FSMContext, bot: Bot):
    card_id = int(cb.data.split(":")[-1])
    card = await get_credit_card_by_id(card_id)
    if not card:
        await cb.answer("Карта не найдена.", show_alert=True)
        return
    await _finalize_meter_expense(cb, state, bot, "Кредитная карта", cc_card=card)
    await cb.answer("Записано в Траты!")
