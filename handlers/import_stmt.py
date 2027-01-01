import asyncio
import io
from datetime import date

from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS
from sheets import sheets_client
from statement_parser import parse_statement_file

router = Router()


class ImportStmtFSM(StatesGroup):
    waiting_file = State()
    confirm = State()


def _fmt_rub(val: float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


@router.callback_query(F.data == "imp:start")
async def cb_import_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ALLOWED_USER_IDS:
        return
    await state.clear()
    await state.set_state(ImportStmtFSM.waiting_file)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="imp:cancel")]
    ])
    await cb.message.answer(
        "📥 <b>Импорт банковской выписки</b>\n\n"
        "Отправьте файл выписки в формате <b>CSV</b> или <b>PDF</b> "
        "(Т-Банк, Альфа-Банк, Сбербанк или универсальный CSV).\n\n"
        "• Автоматически определю категории по вашим правилам\n"
        "• Пропущу переводы, возвраты и уже загруженные дубликаты\n"
        "• Перед сохранением покажу предпросмотр",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(F.data == "imp:cancel")
async def cb_import_cancel(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ALLOWED_USER_IDS:
        return
    await state.clear()
    await cb.message.edit_text("❌ Импорт выписки отменён.")
    await cb.answer()


@router.message(ImportStmtFSM.waiting_file, F.document)
async def handle_statement_file(message: Message, state: FSMContext, bot: Bot):
    if message.from_user.id not in ALLOWED_USER_IDS:
        return
    doc = message.document
    fname = doc.file_name or "statement.csv"
    ext = fname.lower().rsplit(".", 1)[-1] if "." in fname else ""
    if ext not in ("csv", "pdf", "txt"):
        await message.answer("⚠️ Поддерживаются только файлы <b>CSV</b> и <b>PDF</b>. Пришлите выписку ещё раз или нажмите Отмена.", parse_mode="HTML")
        return

    wait_msg = await message.answer("⏳ Читаю выписку и проверяю дубликаты...")
    buf = io.BytesIO()
    await bot.download(doc, destination=buf)
    raw_bytes = buf.getvalue()

    cats = await asyncio.to_thread(sheets_client.get_expense_categories)
    parsed, bank = await asyncio.to_thread(parse_statement_file, raw_bytes, fname, cats)
    if not parsed:
        await wait_msg.edit_text(
            f"😕 Не удалось распознать расходы в файле <code>{fname}</code>.\n"
            "Проверьте, что это выписка с датами и суммами операций (для Т-Банка/Альфы лучше всего работает CSV).",
            parse_mode="HTML",
        )
        return

    dry = await asyncio.to_thread(sheets_client.bulk_import_expenses, parsed, True)
    new_items = dry["new_items"]

    if dry["new_count"] == 0:
        await state.clear()
        await wait_msg.edit_text(
            f"✅ Файл <code>{fname}</code> ({bank}) обработан.\n"
            f"Найдено операций: <b>{len(parsed)}</b>, но все они уже есть в базе (дубликатов: <b>{dry['dup_count']}</b>).",
            parse_mode="HTML",
        )
        return

    # Сериализуем даты в ISO для FSM
    serializable = [{**it, "date": it["date"].isoformat()} for it in new_items]
    await state.update_data(items=serializable, bank=bank, filename=fname)
    await state.set_state(ImportStmtFSM.confirm)

    preview_lines = []
    for it in new_items[:8]:
        preview_lines.append(f"• {it['date_str']} — <b>{_fmt_rub(it['amount'])} ₽</b> · {it['category']} <i>({it['desc'][:35]})</i>")
    if len(new_items) > 8:
        preview_lines.append(f"<i>…и ещё {len(new_items) - 8} операций</i>")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✅ Импортировать ({dry['new_count']} шт.)", callback_data="imp:commit")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="imp:cancel")],
    ])
    await wait_msg.edit_text(
        f"📥 <b>Предпросмотр импорта ({bank})</b>\n"
        f"Файл: <code>{fname}</code>\n\n"
        f"🆕 Новых трат: <b>{dry['new_count']}</b> на сумму <b>{_fmt_rub(dry['new_total'])} ₽</b>\n"
        f"♻️ Пропущено дублей: <b>{dry['dup_count']}</b> ({_fmt_rub(dry['dup_total'])} ₽)\n\n"
        + "\n".join(preview_lines),
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(ImportStmtFSM.confirm, F.data == "imp:commit")
async def cb_import_commit(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id not in ALLOWED_USER_IDS:
        return
    data = await state.get_data()
    raw_items = data.get("items") or []
    bank = data.get("bank", "Банк")
    if not raw_items:
        await state.clear()
        await cb.message.edit_text("⚠️ Нет данных для импорта.")
        await cb.answer()
        return

    items = [{**it, "date": date.fromisoformat(it["date"])} for it in raw_items]
    res = await asyncio.to_thread(sheets_client.bulk_import_expenses, items, False)
    await state.clear()

    await cb.message.edit_text(
        f"✅ <b>Выписка ({bank}) импортирована в PostgreSQL!</b>\n\n"
        f"• Добавлено операций: <b>{res['new_count']}</b>\n"
        f"• На сумму: <b>{_fmt_rub(res['new_total'])} ₽</b>\n"
        f"• Дубликатов пропущено: <b>{res['dup_count']}</b>",
        parse_mode="HTML",
    )
    await cb.answer("Импорт завершён!")
