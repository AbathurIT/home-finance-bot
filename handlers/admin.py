import html
from datetime import datetime

from aiogram import Router, F, Bot, BaseMiddleware
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BufferedInputFile,
    TelegramObject,
)

from banner import build_startup_banner
from config import ALLOWED_USER_IDS, ADMIN_IDS
from database import get_maintenance_state, set_maintenance_state
from version import APP_NAME, APP_VERSION, RELEASE_NOTES

router = Router()
router.message.filter(F.from_user.id.in_(ADMIN_IDS))
router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))

MAINT_PRESETS = {
    "maint": (
        "🛠 Техработы",
        "В данный момент ведутся технические работы. Пожалуйста, не используйте бота до их окончания — мы сообщим, когда всё снова заработает.",
    ),
    "update": (
        "🔄 Обновление",
        "Сейчас идёт установка обновления бота. Пожалуйста, подождите несколько минут и не вносите новые записи до уведомления о завершении.",
    ),
    "instab": (
        "⚠️ Временные сбои",
        "Обнаружены временные неполадки. Пожалуйста, временно воздержитесь от использования бота до завершения проверки.",
    ),
}


class AdminFSM(StatesGroup):
    custom_message = State()


class MaintenanceMiddleware(BaseMiddleware):
    """Блокирует действия обычных пользователей во время техработ (админ KOSTYA_ID проходит всегда)."""

    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = data.get("event_from_user")
        if user and user.id not in ADMIN_IDS and user.id in ALLOWED_USER_IDS:
            st = await get_maintenance_state()
            if st.get("enabled"):
                txt = st.get("message") or MAINT_PRESETS["maint"][1]
                alert_text = (
                    f"🛠 <b>Бот временно недоступен (v{APP_VERSION})</b>\n\n"
                    f"{html.escape(txt)}"
                )
                if isinstance(event, CallbackQuery):
                    try:
                        await event.answer(
                            "🛠 Ведутся техработы. Пожалуйста, попробуйте позже.",
                            show_alert=True,
                        )
                    except Exception:
                        pass
                    return None
                if isinstance(event, Message):
                    try:
                        await event.answer(alert_text, parse_mode="HTML")
                    except Exception:
                        pass
                    return None
        return await handler(event, data)


async def _notify_users_maintenance(bot: Bot, enabled: bool, custom_text: str):
    targets = [uid for uid in ALLOWED_USER_IDS if uid not in ADMIN_IDS]
    if not targets:
        return
    if enabled:
        msg = (
            f"🛠 <b>Временная пауза в работе бота (v{APP_VERSION})</b>\n\n"
            f"{html.escape(custom_text)}"
        )
    else:
        msg = (
            f"✅ <b>Бот снова работает! (v{APP_VERSION})</b>\n\n"
            "Технические работы завершены — можно пользоваться всеми разделами в обычном режиме."
        )
    for uid in targets:
        try:
            await bot.send_message(chat_id=uid, text=msg, parse_mode="HTML")
        except Exception:
            pass


async def render_admin_panel() -> tuple[str, InlineKeyboardMarkup]:
    st = await get_maintenance_state()
    enabled = st["enabled"]
    status_disp = "🛠 <b>ТЕХРАБОТЫ ВКЛЮЧЕНЫ</b>" if enabled else "🟢 <b>Штатный режим (онлайн)</b>"
    lines = [
        f"🛡 <b>Панель администратора</b> <i>(v{APP_VERSION})</i>",
        "",
        f"• Текущий режим: {status_disp}",
    ]
    if enabled and st.get("message"):
        lines.append(f"• Сообщение пользователям:\n  <i>«{html.escape(st['message'])}»</i>")
    if st.get("updated_at"):
        try:
            dt_s = datetime.fromisoformat(st["updated_at"]).strftime("%d.%m.%Y %H:%M")
            lines.append(f"• Обновлено: {dt_s}")
        except Exception:
            pass

    rows: list[list[InlineKeyboardButton]] = []
    if enabled:
        rows.append([InlineKeyboardButton(
            text="✅ Завершить техработы (включить бота)",
            callback_data="adm:maint:off",
        )])
        rows.append([InlineKeyboardButton(
            text="✏️ Изменить текст предупреждения",
            callback_data="adm:maint:custom",
        )])
    else:
        rows.append([
            InlineKeyboardButton(text="🛠 Техработы", callback_data="adm:maint:on:maint"),
            InlineKeyboardButton(text="🔄 Обновление", callback_data="adm:maint:on:update"),
        ])
        rows.append([
            InlineKeyboardButton(text="⚠️ Сбой", callback_data="adm:maint:on:instab"),
            InlineKeyboardButton(text="✏️ Свой текст", callback_data="adm:maint:custom"),
        ])

    rows.append([
        InlineKeyboardButton(text="🖼 Баннер", callback_data="adm:banner"),
        InlineKeyboardButton(text="📢 Анонс релиза", callback_data="adm:announce"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await render_admin_panel()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text.regexp(r"(?i)^админ(?:ка)?$"))
async def admin_by_text(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return
    text, kb = await render_admin_panel()
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "adm:panel")
async def admin_panel_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await render_admin_panel()
    try:
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@router.callback_query(F.data.startswith("adm:maint:on:"))
async def enable_maintenance_preset_cb(cb: CallbackQuery, bot: Bot):
    key = cb.data.split(":")[-1]
    _, msg_text = MAINT_PRESETS.get(key, MAINT_PRESETS["maint"])
    await set_maintenance_state(True, kind=key, message=msg_text)
    await _notify_users_maintenance(bot, True, msg_text)
    text, kb = await render_admin_panel()
    await cb.message.edit_text(
        "🔔 <b>Режим техработ включён, оповещение отправлено!</b>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Техработы включены")


@router.callback_query(F.data == "adm:maint:off")
async def disable_maintenance_cb(cb: CallbackQuery, bot: Bot):
    await set_maintenance_state(False, kind="ok", message="")
    await _notify_users_maintenance(bot, False, "")
    text, kb = await render_admin_panel()
    await cb.message.edit_text(
        "✅ <b>Техработы завершены, уведомление отправлено!</b>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer("Бот снова в сети!")


@router.callback_query(F.data == "adm:maint:custom")
async def maintenance_custom_prompt(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminFSM.custom_message)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="adm:panel")],
    ])
    await cb.message.edit_text(
        "✏️ <b>Введите текст оповещения о техработах</b>\n\n"
        "Бот включит режим паузы, покажет это сообщение при любых попытках воспользоваться ботом и отправит его всем участникам:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(AdminFSM.custom_message)
async def maintenance_custom_save(message: Message, state: FSMContext, bot: Bot):
    msg_text = (message.text or "").strip()
    if not msg_text:
        await message.answer("Введите непустой текст:")
        return
    await state.clear()
    await set_maintenance_state(True, kind="custom", message=msg_text)
    await _notify_users_maintenance(bot, True, msg_text)
    text, kb = await render_admin_panel()
    await message.answer(
        "🔔 <b>Режим техработ включён с вашим текстом!</b>\n\n" + text,
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(F.data == "adm:banner")
async def send_test_banner_cb(cb: CallbackQuery):
    await cb.answer("Генерирую баннер...")
    st = await get_maintenance_state()
    buf = build_startup_banner(is_maintenance=st.get("enabled", False))
    await cb.message.answer_photo(
        BufferedInputFile(buf.read(), filename="startup_banner.png"),
        caption=f"🤖 <b>Home Finance Bot v{APP_VERSION}</b>",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "adm:announce")
async def announce_release_cb(cb: CallbackQuery, bot: Bot):
    await cb.answer("Отправляю анонс обновления...")
    st = await get_maintenance_state()
    buf = build_startup_banner(is_maintenance=st.get("enabled", False))
    img_bytes = buf.read()
    notes_txt = "\n".join(f"• {html.escape(n)}" for n in RELEASE_NOTES)
    caption = (
        f"🚀 <b>Вышло обновление {html.escape(APP_NAME)} v{APP_VERSION}!</b>\n\n"
        f"<b>Что нового:</b>\n{notes_txt}\n\n"
        "<i>Справка по командам: /help</i>"
    )
    sent = 0
    for uid in ALLOWED_USER_IDS:
        try:
            await bot.send_photo(
                chat_id=uid,
                photo=BufferedInputFile(img_bytes, filename="release_banner.png"),
                caption=caption,
                parse_mode="HTML",
            )
            sent += 1
        except Exception:
            pass
    await cb.message.answer(f"✅ Анонс v{APP_VERSION} отправлен участникам: <b>{sent}</b>", parse_mode="HTML")
