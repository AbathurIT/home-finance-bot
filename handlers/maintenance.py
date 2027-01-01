import html
from datetime import date

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS
from database import (
    add_home_to_task,
    get_home_to_tasks,
    get_home_to_task_by_id,
    complete_home_to_task,
    update_home_to_interval,
    delete_home_to_task,
)
from notifier import notify_partner

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

TO_PRESETS = {
    "water": ("💧", "Замена картриджа фильтра воды", 90),
    "washer": ("🧺", "Чистка фильтра стиральной машины", 60),
    "dish": ("🍽", "Фильтр и соль посудомойки", 30),
    "robot": ("🤖", "Чистка робота-пылесоса (щётки/фильтр)", 60),
    "coffee": ("☕", "Декальцинация кофемашины", 60),
    "brush": ("🪥", "Замена зубных щёток / насадок", 90),
    "ac": ("❄️", "Чистка фильтров кондиционера", 180),
}


class HomeTOFSM(StatesGroup):
    add_title = State()
    add_interval = State()
    edit_interval = State()


def _to_status(task: dict, today: date | None = None) -> tuple[str, str, int]:
    d = today or date.today()
    due = date.fromisoformat(task["next_due_date"])
    left = (due - d).days
    if left < 0:
        return "🔴", f"просрочено {abs(left)} дн.", left
    if left == 0:
        return "🔴", "сегодня", left
    if left <= 7:
        return "🟠", f"через {left} дн.", left
    return "🟢", f"через {left} дн.", left


async def render_to_menu() -> tuple[str, InlineKeyboardMarkup]:
    tasks = await get_home_to_tasks(only_active=True)
    today = date.today()
    due_cnt = sum(1 for t in tasks if (date.fromisoformat(t["next_due_date"]) - today).days <= 7)

    lines = [
        "🔧 <b>Мелкое бытовое ТО</b>",
        f"<i>Всего задач: <b>{len(tasks)}</b> | Требуют внимания (≤ 7 дн.): <b>{due_cnt}</b></i>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []

    if not tasks:
        lines.append(
            "Список пока пуст — нажмите <b>📋 Шаблоны</b>, чтобы за 10 секунд добавить фильтр воды, стиралку, посудомойку и др."
        )
    else:
        for t in tasks[:15]:
            st_ic, st_txt, _ = _to_status(t, today)
            due_s = date.fromisoformat(t["next_due_date"]).strftime("%d.%m")
            lines.append(
                f"{st_ic} {t['icon']} <b>{html.escape(t['title'])}</b> — до <b>{due_s}</b> <i>({st_txt})</i>"
            )
            short = t["title"][:22] + ("…" if len(t["title"]) > 22 else "")
            rows.append([
                InlineKeyboardButton(text=f"{st_ic} {short}", callback_data=f"hto:v:{t['id']}"),
                InlineKeyboardButton(text="✅ Сделано", callback_data=f"hto:done:{t['id']}"),
            ])

    rows.append([
        InlineKeyboardButton(text="📋 Шаблоны", callback_data="hto:tpl"),
        InlineKeyboardButton(text="➕ Своя задача", callback_data="hto:add"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_to_card(task: dict) -> tuple[str, InlineKeyboardMarkup]:
    st_ic, st_txt, _ = _to_status(task)
    due_s = date.fromisoformat(task["next_due_date"]).strftime("%d.%m.%Y")
    last_s = (
        date.fromisoformat(task["last_done_date"]).strftime("%d.%m.%Y")
        if task.get("last_done_date")
        else "ещё не отмечалось"
    )
    text = (
        f"{st_ic} {task['icon']} <b>{html.escape(task['title'])}</b>\n\n"
        f"• Следующий срок: <b>{due_s}</b> ({st_txt})\n"
        f"• Последнее выполнение: <b>{last_s}</b>\n"
        f"• Интервал: <b>каждые {task['interval_days']} дн.</b>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Сделано сегодня (сбросить таймер)", callback_data=f"hto:done:{task['id']}")],
        [
            InlineKeyboardButton(text="⏱ Интервал", callback_data=f"hto:iv:{task['id']}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"hto:del:{task['id']}"),
        ],
        [InlineKeyboardButton(text="◀️ К списку ТО", callback_data="hto:menu")],
    ])
    return text, kb


@router.message(Command("to", "service"))
async def cmd_home_to(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_to_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:бытовое\s+то|обслуживание\s+дома)$"))
async def open_to_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_to_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "hto:menu")
async def to_menu_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_to_menu()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "hto:tpl")
async def to_templates_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = []
    for key, (ic, title, iv) in TO_PRESETS.items():
        rows.append([InlineKeyboardButton(text=f"{ic} {title} ({iv} дн.)", callback_data=f"hto:tpladd:{key}")])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="hto:menu")])
    await cb.message.edit_text(
        "📋 <b>Готовые шаблоны бытового ТО</b>\n<i>Отсчёт начнётся с сегодняшнего дня (можно сразу отметить «Сделано» или изменить интервал):</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("hto:tpladd:"))
async def to_template_add_cb(cb: CallbackQuery):
    key = cb.data.split(":")[-1]
    if key not in TO_PRESETS:
        await cb.answer("Шаблон не найден.", show_alert=True)
        return
    ic, title, iv = TO_PRESETS[key]
    await add_home_to_task(title, iv, cb.from_user.id, icon=ic, start_from_today=True)
    text, kb = await render_to_menu()
    await cb.message.edit_text(f"✅ Добавлено: <b>{html.escape(title)}</b> (через {iv} дн.)\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Добавлено!")


@router.callback_query(F.data == "hto:add")
async def to_add_custom_start(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(HomeTOFSM.add_title)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="hto:menu")]])
    await cb.message.edit_text(
        "➕ <b>Новая задача бытового ТО</b>\n\nВведите название (например: <i>«Помыть вытяжку»</i> или <i>«Заменить фильтр в увлажнителе»</i>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(HomeTOFSM.add_title)
async def to_add_title_msg(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title:
        await message.answer("Введите название:")
        return
    await state.update_data(hto_title=title[:80])
    await state.set_state(HomeTOFSM.add_interval)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="30 дн.", callback_data="hto:ivset:30"),
            InlineKeyboardButton(text="60 дн.", callback_data="hto:ivset:60"),
            InlineKeyboardButton(text="90 дн.", callback_data="hto:ivset:90"),
            InlineKeyboardButton(text="180 дн.", callback_data="hto:ivset:180"),
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="hto:menu")],
    ])
    await message.answer(
        f"🔧 <b>{html.escape(title)}</b>\n\nВыберите интервал или введите число дней вручную:",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(HomeTOFSM.add_interval, F.data.startswith("hto:ivset:"))
async def to_add_interval_cb(cb: CallbackQuery, state: FSMContext):
    iv = int(cb.data.split(":")[-1])
    data = await state.get_data()
    await state.clear()
    tid = await add_home_to_task(data["hto_title"], iv, cb.from_user.id, start_from_today=True)
    task = await get_home_to_task_by_id(tid)
    text, kb = await render_to_card(task)
    await cb.message.edit_text("✅ <b>Задача добавлена!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Добавлено!")


@router.message(HomeTOFSM.add_interval)
async def to_add_interval_msg(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 1825):
        await message.answer("Введите целое число дней от 1 до 1825:")
        return
    data = await state.get_data()
    await state.clear()
    tid = await add_home_to_task(data["hto_title"], int(raw), message.from_user.id, start_from_today=True)
    task = await get_home_to_task_by_id(tid)
    text, kb = await render_to_card(task)
    await message.answer("✅ <b>Задача добавлена!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("hto:v:"))
async def to_view_card_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    task = await get_home_to_task_by_id(int(cb.data.split(":")[-1]))
    if not task:
        await cb.answer("Задача не найдена.", show_alert=True)
        return
    text, kb = await render_to_card(task)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("hto:done:"))
async def to_complete_cb(cb: CallbackQuery, bot: Bot):
    tid = int(cb.data.split(":")[-1])
    updated = await complete_home_to_task(tid)
    if not updated:
        await cb.answer("Задача не найдена.", show_alert=True)
        return
    next_s = date.fromisoformat(updated["next_due_date"]).strftime("%d.%m.%Y")
    text, kb = await render_to_menu()
    await cb.message.edit_text(
        f"✅ <b>Выполнено: {html.escape(updated['title'])}</b>\n<i>Следующий раз: {next_s}</i>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer(f"Готово! След. срок: {next_s}")
    await notify_partner(
        bot,
        cb.from_user.id,
        f"🔧 <b>Бытовое ТО выполнено:</b> {html.escape(updated['title'])}\n• Следующий срок: <b>{next_s}</b>",
    )


@router.callback_query(F.data.startswith("hto:iv:"))
async def to_edit_interval_prompt(cb: CallbackQuery, state: FSMContext):
    tid = int(cb.data.split(":")[-1])
    await state.set_state(HomeTOFSM.edit_interval)
    await state.update_data(hto_edit_id=tid)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"hto:v:{tid}")]])
    await cb.message.edit_text("⏱ Введите новый интервал в днях (например: <code>45</code> или <code>90</code>):", reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.message(HomeTOFSM.edit_interval)
async def to_edit_interval_save(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 1825):
        await message.answer("Введите целое число дней от 1 до 1825:")
        return
    data = await state.get_data()
    tid = data.get("hto_edit_id")
    await state.clear()
    updated = await update_home_to_interval(tid, int(raw))
    if not updated:
        await message.answer("Задача не найдена.")
        return
    text, kb = await render_to_card(updated)
    await message.answer("✅ Интервал обновлён:\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("hto:del:"))
async def to_delete_cb(cb: CallbackQuery):
    deleted = await delete_home_to_task(int(cb.data.split(":")[-1]))
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_to_menu()
    await cb.message.edit_text(f"🗑 Удалено: <s>{html.escape(deleted['title'])}</s>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")
