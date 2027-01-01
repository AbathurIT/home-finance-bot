import importlib
import inspect
import logging

from aiogram import Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

from config import ALLOWED_USER_IDS

router = Router()
router.message.filter(F.from_user.id.in_(ALLOWED_USER_IDS))
router.callback_query.filter(F.from_user.id.in_(ALLOWED_USER_IDS))


def get_finance_hub_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="💰 Зарплата", callback_data="hub:go:salary"),
            InlineKeyboardButton(text="🏦 Накопления", callback_data="hub:go:savings"),
        ],
        [
            InlineKeyboardButton(text="📅 Календарь платежей", callback_data="cal:view:7"),
            InlineKeyboardButton(text="🛍 Желаемые покупки", callback_data="hub:go:wishlist"),
        ],
        [
            InlineKeyboardButton(text="✈️ Отпуск", callback_data="hub:go:vacation"),
            InlineKeyboardButton(text="📊 Сводка бюджета", callback_data="sum:view:main"),
        ],
    ])


def get_home_hub_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🎯 Цели на год", callback_data="hub:go:goals"),
            InlineKeyboardButton(text="💧 Счётчики (ЖКХ)", callback_data="hub:go:meters"),
        ],
        [
            InlineKeyboardButton(text="📌 Паспорт дома", callback_data="hinf:menu"),
            InlineKeyboardButton(text="👕 Размеры семьи", callback_data="hinf:sizes"),
        ],
        [
            InlineKeyboardButton(text="🔧 Бытовое ТО", callback_data="hto:menu"),
            InlineKeyboardButton(text="🧳 Чек-листы", callback_data="chk:menu"),
        ],
        [
            InlineKeyboardButton(text="📑 Документы и сроки", callback_data="doc:menu"),
            InlineKeyboardButton(text="🧾 Гарантии", callback_data="war:menu"),
        ],
        [
            InlineKeyboardButton(text="🎂 Дни рождения", callback_data="bd:menu"),
            InlineKeyboardButton(text="🩺 Статус системы", callback_data="sys:status"),
        ],
    ])


def get_shop_menu_hub_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🛒 Список покупок", callback_data="shp:menu"),
            InlineKeyboardButton(text="🍳 Меню и рецепты", callback_data="mnu:home"),
        ],
    ])


@router.message(F.text == "💰 Финансы")
async def open_finance_hub(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "💰 <b>Финансы и планирование</b>\n\nВыберите нужный раздел:",
        reply_markup=get_finance_hub_kb(),
        parse_mode="HTML",
    )


@router.message(F.text == "🏠 Дом и быт")
async def open_home_hub(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🏠 <b>Дом, быт и семья</b>\n\nВыберите нужный раздел:",
        reply_markup=get_home_hub_kb(),
        parse_mode="HTML",
    )


@router.message(F.text == "🛒 Покупки и меню")
async def open_shop_menu_hub(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "🛒 <b>Покупки и питание</b>\n\n"
        "• <i>Быстро добавить продукты:</i> <code>купить молоко 2 л хлеб</code>\n"
        "• <i>Поиск рецепта:</i> <code>рецепт борщ</code>",
        reply_markup=get_shop_menu_hub_kb(),
        parse_mode="HTML",
    )


@router.message(F.text == "☀️ Сводка дня")
async def open_today_from_menu(message: Message, state: FSMContext):
    from handlers.digest import cmd_today
    await cmd_today(message, state)


_HUB_TARGETS = {
    "salary": ("handlers.salary", ["start_salary"]),
    "savings": ("handlers.savings", ["start_savings", "start_saving"]),
    "vacation": ("handlers.vacation", ["show_vacations", "open_vacation_menu", "start_vacation"]),
    "wishlist": ("handlers.wishlist", ["show_wishes", "open_wishlist_menu", "start_wishlist"]),
    "goals": ("handlers.goals", ["open_goals_menu", "show_goals_menu", "cmd_goals"]),
    "meters": ("handlers.meters", ["cmd_meters", "open_meters_menu"]),
}


async def _invoke_handler(fn, fake_msg: Message, state: FSMContext, bot: Bot):
    sig = inspect.signature(fn)
    kwargs = {}
    if "state" in sig.parameters:
        kwargs["state"] = state
    if "bot" in sig.parameters:
        kwargs["bot"] = bot
    await fn(fake_msg, **kwargs)


@router.callback_query(F.data.startswith("hub:go:"))
async def hub_dispatch_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    key = cb.data.split(":")[-1]
    spec = _HUB_TARGETS.get(key)
    if not spec:
        await cb.answer("Раздел не найден.", show_alert=True)
        return

    mod_name, fn_names = spec
    await state.clear()
    await cb.answer()

    try:
        mod = importlib.import_module(mod_name)
        fake_msg = cb.message.model_copy(update={"from_user": cb.from_user})

        # 1. Ищем функцию по известному имени
        for name in fn_names:
            fn = getattr(mod, name, None)
            if callable(fn):
                await _invoke_handler(fn, fake_msg, state, bot)
                return

        # 2. Фолбэк: первый message-хендлер модуля
        for h in mod.router.message.handlers:
            if callable(h.callback):
                await _invoke_handler(h.callback, fake_msg, state, bot)
                return

        await cb.message.answer(f"⚠️ Не удалось открыть раздел ({key}).")
    except Exception as e:
        logging.exception(f"Ошибка открытия хаб-раздела {key}: {e}")
        await cb.message.answer(f"⚠️ Ошибка при открытии раздела <b>{key}</b>: <code>{type(e).__name__}: {e}</code>", parse_mode="HTML")
