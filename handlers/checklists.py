import html
import re

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS
from database import (
    create_checklist,
    get_checklists_with_counts,
    get_checklist_by_id,
    get_checklist_items,
    add_checklist_items_bulk,
    toggle_checklist_item,
    reset_checklist_items,
    delete_checklist_item,
    delete_checklist,
)

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))

CHECKLIST_TEMPLATES = {
    "vacation": (
        "✈️",
        "Отпуск с семьёй",
        [
            "Паспорта, свидетельство о рождении, полисы ОМС",
            "Билеты, брони отеля и страховка",
            "Зарядки, пауэрбанк, переходники",
            "Аптечка в дорогу (сверить в разделе Лекарства)",
            "Одежда и обувь по погоде",
            "Детские вещи, игрушки и перекус в дорогу",
            "Перекрыть воду, выключить плиту и вынести мусор",
        ],
    ),
    "weekend": (
        "🎒",
        "Поездка на выходные",
        [
            "Документы и ключи",
            "Зарядки для телефонов",
            "Сменная одежда и бельё",
            "Средства гигиены (щётки, паста)",
            "Вода и перекус в машину",
        ],
    ),
    "leave_home": (
        "🔐",
        "Уходя из дома надолго",
        [
            "Перекрыть краны воды (ХВС / ГВС)",
            "Проверить плиту, утюг и розетки",
            "Закрыть все окна и балкон",
            "Вынести мусор и проверить холодильник",
            "Полить цветы",
            "Взять ключи, документы и зарядки",
        ],
    ),
}


class ChecklistFSM(StatesGroup):
    new_title = State()
    new_items = State()
    add_items = State()


def _parse_lines(raw: str) -> list[str]:
    parts = re.split(r"[\r\n;]+", raw or "")
    out = []
    for p in parts:
        c = re.sub(r"^\s*(?:\d+[.)]\s*|[-•*⬜✅☑️]\s*)+", "", p).strip()
        if c:
            out.append(c[:90])
        if len(out) >= 30:
            break
    return out


async def render_checklists_menu() -> tuple[str, InlineKeyboardMarkup]:
    lists = await get_checklists_with_counts()
    lines = [
        "🧳 <b>Многоразовые чек-листы сборов</b>",
        "<i>Отмечайте пункты вдвоём перед поездкой или выходом, а потом сбрасывайте галочки в один тап.</i>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []

    if not lists:
        lines.append("Чек-листов пока нет — нажмите <b>📋 Шаблоны</b>, чтобы создать готовый список за секунду.")
    else:
        for cl in lists:
            tot = cl["total_items"]
            done = cl["done_items"]
            badge = "✅" if (tot > 0 and done == tot) else cl["icon"]
            lines.append(f"{badge} <b>{html.escape(cl['title'])}</b> — <b>{done} / {tot}</b>")
            rows.append([InlineKeyboardButton(
                text=f"{badge} {cl['title'][:24]} ({done}/{tot})",
                callback_data=f"chk:v:{cl['id']}",
            )])

    rows.append([
        InlineKeyboardButton(text="📋 Шаблоны", callback_data="chk:tpl"),
        InlineKeyboardButton(text="➕ Свой чек-лист", callback_data="chk:new"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def render_checklist_view(checklist_id: int, del_mode: bool = False) -> tuple[str, InlineKeyboardMarkup] | tuple[None, None]:
    cl = await get_checklist_by_id(checklist_id)
    if not cl:
        return None, None
    items = await get_checklist_items(checklist_id)
    tot = len(items)
    done = sum(1 for it in items if int(it.get("is_checked") or 0) == 1)

    mode_hint = (
        "<i>Режим удаления: нажмите на пункт, чтобы убрать его.</i>"
        if del_mode
        else "<i>Нажимайте на пункты, чтобы отметить выполнение ⬜ → ✅.</i>"
    )
    lines = [
        f"{cl['icon']} <b>{html.escape(cl['title'])}</b> — <b>{done} / {tot}</b>",
        mode_hint,
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []

    if not items:
        lines.append("Пунктов пока нет — нажмите «➕ Пункты».")
    else:
        for idx, it in enumerate(items[:25], start=1):
            checked = int(it.get("is_checked") or 0) == 1
            short = it["text"][:30] + ("…" if len(it["text"]) > 30 else "")
            if del_mode:
                rows.append([InlineKeyboardButton(text=f"🗑 {short}", callback_data=f"chk:idel:{it['id']}")])
            else:
                mark = "✅" if checked else "⬜"
                rows.append([InlineKeyboardButton(text=f"{mark} {short}", callback_data=f"chk:tog:{it['id']}")])

    rows.append([
        InlineKeyboardButton(text="➕ Пункты", callback_data=f"chk:additem:{checklist_id}"),
        InlineKeyboardButton(text="🔄 Сбросить все", callback_data=f"chk:reset:{checklist_id}"),
    ])
    rows.append([
        InlineKeyboardButton(
            text=("✅ Готово" if del_mode else "⚙️ Удалить пункты"),
            callback_data=f"chk:delmode:{checklist_id}:{0 if del_mode else 1}",
        ),
        InlineKeyboardButton(text="🗑 Удалить список", callback_data=f"chk:del:{checklist_id}"),
    ])
    rows.append([InlineKeyboardButton(text="◀️ Все чек-листы", callback_data="chk:menu")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("pack", "checklists"))
async def cmd_checklists(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_checklists_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^(?:чек-?листы|сборы)$"))
async def open_checklists_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_checklists_menu()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "chk:menu")
async def checklists_menu_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_checklists_menu()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data == "chk:tpl")
async def checklist_templates_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = [
        [InlineKeyboardButton(text=f"{ic} {title} ({len(items)} п.)", callback_data=f"chk:tpladd:{k}")]
        for k, (ic, title, items) in CHECKLIST_TEMPLATES.items()
    ]
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="chk:menu")])
    await cb.message.edit_text(
        "📋 <b>Выберите готовый шаблон чек-листа:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data.startswith("chk:tpladd:"))
async def checklist_template_add_cb(cb: CallbackQuery):
    key = cb.data.split(":")[-1]
    if key not in CHECKLIST_TEMPLATES:
        await cb.answer("Шаблон не найден.", show_alert=True)
        return
    ic, title, items = CHECKLIST_TEMPLATES[key]
    cid = await create_checklist(title, items, cb.from_user.id, icon=ic)
    text, kb = await render_checklist_view(cid, del_mode=False)
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Чек-лист создан!")


@router.callback_query(F.data == "chk:new")
async def checklist_new_start_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(ChecklistFSM.new_title)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="chk:menu")]])
    await cb.message.edit_text(
        "➕ <b>Новый чек-лист</b>\n\nВведите название (например: <i>«На дачу»</i> или <i>«В бассейн»</i>):",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(ChecklistFSM.new_title)
async def checklist_new_title_msg(message: Message, state: FSMContext):
    title = (message.text or "").strip()[:80]
    if not title:
        await message.answer("Введите название:")
        return
    await state.update_data(chk_title=title)
    await state.set_state(ChecklistFSM.new_items)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="chk:menu")]])
    await message.answer(
        f"🧳 <b>{html.escape(title)}</b>\n\nОтправьте пункты списка (каждый с новой строки или через «;»):",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.message(ChecklistFSM.new_items)
async def checklist_new_items_msg(message: Message, state: FSMContext):
    items = _parse_lines(message.text or "")
    if not items:
        await message.answer("Напишите хотя бы один пункт:")
        return
    data = await state.get_data()
    await state.clear()
    cid = await create_checklist(data["chk_title"], items, message.from_user.id)
    text, kb = await render_checklist_view(cid, del_mode=False)
    await message.answer("✅ <b>Чек-лист создан!</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("chk:v:"))
async def checklist_view_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    cid = int(cb.data.split(":")[-1])
    text, kb = await render_checklist_view(cid, del_mode=False)
    if not text:
        await cb.answer("Чек-лист не найден.", show_alert=True)
        return
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("chk:tog:"))
async def checklist_toggle_cb(cb: CallbackQuery):
    updated = await toggle_checklist_item(int(cb.data.split(":")[-1]))
    if not updated:
        await cb.answer("Пункт не найден.", show_alert=True)
        return
    text, kb = await render_checklist_view(updated["checklist_id"], del_mode=False)
    if text:
        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass
    await cb.answer()


@router.callback_query(F.data.startswith("chk:reset:"))
async def checklist_reset_cb(cb: CallbackQuery):
    cid = int(cb.data.split(":")[-1])
    await reset_checklist_items(cid)
    text, kb = await render_checklist_view(cid, del_mode=False)
    if text:
        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass
    await cb.answer("Все галочки сброшены!")


@router.callback_query(F.data.startswith("chk:delmode:"))
async def checklist_delmode_cb(cb: CallbackQuery):
    _, _, cid_s, dm_s = cb.data.split(":")
    text, kb = await render_checklist_view(int(cid_s), del_mode=(dm_s == "1"))
    if text:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("chk:idel:"))
async def checklist_delete_item_cb(cb: CallbackQuery):
    deleted = await delete_checklist_item(int(cb.data.split(":")[-1]))
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_checklist_view(deleted["checklist_id"], del_mode=True)
    if text:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Пункт удалён")


@router.callback_query(F.data.startswith("chk:additem:"))
async def checklist_add_items_prompt(cb: CallbackQuery, state: FSMContext):
    cid = int(cb.data.split(":")[-1])
    await state.set_state(ChecklistFSM.add_items)
    await state.update_data(chk_add_id=cid)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=f"chk:v:{cid}")]])
    await cb.message.edit_text(
        "➕ Отправьте новые пункты (каждый с новой строки или через «;»):",
        reply_markup=kb,
    )
    await cb.answer()


@router.message(ChecklistFSM.add_items)
async def checklist_add_items_save(message: Message, state: FSMContext):
    items = _parse_lines(message.text or "")
    if not items:
        await message.answer("Напишите хотя бы один пункт:")
        return
    data = await state.get_data()
    cid = data.get("chk_add_id")
    await state.clear()
    added = await add_checklist_items_bulk(cid, items)
    text, kb = await render_checklist_view(cid, del_mode=False)
    if text:
        await message.answer(f"✅ Добавлено пунктов: <b>{added}</b>\n\n" + text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("chk:del:"))
async def checklist_delete_confirm(cb: CallbackQuery):
    cid = int(cb.data.split(":")[-1])
    cl = await get_checklist_by_id(cid)
    if not cl:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"chk:delok:{cid}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"chk:v:{cid}"),
    ]])
    await cb.message.edit_text(f"Удалить чек-лист «<b>{html.escape(cl['title'])}</b>»?", reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("chk:delok:"))
async def checklist_delete_execute(cb: CallbackQuery):
    deleted = await delete_checklist(int(cb.data.split(":")[-1]))
    if not deleted:
        await cb.answer("Уже удалено.", show_alert=True)
        return
    text, kb = await render_checklists_menu()
    await cb.message.edit_text(f"🗑 Удалён чек-лист: <s>{html.escape(deleted['title'])}</s>\n\n" + text, reply_markup=kb, parse_mode="HTML")
    await cb.answer("Удалено")
