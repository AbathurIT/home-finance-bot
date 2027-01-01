import asyncio
import logging
from aiogram import Bot, Dispatcher, F
from aiogram.types import ErrorEvent
from middlewares import SecurityMiddleware
from aiogram.types import BotCommand
from aiogram.filters import CommandStart
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, BufferedInputFile
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from banner import build_startup_banner
from config import BOT_TOKEN, ALLOWED_USER_IDS, USERS, ADMIN_IDS, APP_NAME
from database import get_maintenance_state
from version import APP_VERSION
from database import init_db
from scheduler import (
    sync_manual_wishes,
    check_wish_timers,
    check_payment_reminders,
    check_warranty_reminders,
    check_credit_card_grace_reminders,
    check_home_to_reminders,
    check_birthday_reminders,
    check_db_cleanup,
    check_doc_deadline_reminders,
    check_meters_reminder,
    send_weekly_report,
    send_monthly_report,
    check_daily_backup,
    check_note_reminders,
    check_morning_digest,
    check_medicine_alerts,
    check_med_course_reminders,
    check_goal_habit_reminders,
    check_travel_kit_reminders,
    check_annual_goal_reminders,
)
from handlers.salary import router as salary_router
from handlers.savings import router as savings_router
from handlers.vacation import router as vacation_router
from handlers.wishlist import router as wishlist_router
from handlers.calendar import router as calendar_router
from handlers.summary import router as summary_router
from handlers.notes import router as notes_router
from handlers.medicines import router as medicines_router
from handlers.goals import router as goals_router
from handlers.shopping import router as shopping_router
from handlers.meters import router as meters_router
from handlers.docs import router as docs_router
from handlers.birthdays import router as birthdays_router
from handlers.system import router as system_router
from handlers.admin import router as admin_router, MaintenanceMiddleware
from handlers.digest import router as digest_router
from handlers.menu import router as menu_router
from handlers.home_info import router as home_info_router
from handlers.maintenance import router as maintenance_router
from handlers.checklists import router as checklists_router
from handlers.warranties import router as warranties_router
from handlers.hubs import router as hubs_router
from handlers.expenses import router as expenses_router
from handlers.import_stmt import router as import_stmt_router

logging.basicConfig(level=logging.INFO)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
_sec_mw = SecurityMiddleware()
dp.message.outer_middleware(_sec_mw)
dp.callback_query.outer_middleware(_sec_mw)

@dp.error()
async def global_error_handler(event: ErrorEvent):
    logging.exception('Unhandled error: %s', event.exception)
    return True


def get_main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="💸 Траты"), KeyboardButton(text="☀️ Сводка дня")],
            [KeyboardButton(text="📊 Сводка бюджета"), KeyboardButton(text="🛒 Покупки и меню")],
            [KeyboardButton(text="💰 Финансы"), KeyboardButton(text="🏠 Дом и быт")],
            [KeyboardButton(text="📝 Заметки"), KeyboardButton(text="💊 Лекарства")],
        ],
        resize_keyboard=True,
    )


@dp.message(CommandStart(), F.from_user.id.in_(ALLOWED_USER_IDS))
async def cmd_start(message: Message):
    user_name = USERS[message.from_user.id]
    st = await get_maintenance_state()
    buf = await asyncio.to_thread(build_startup_banner, st.get("enabled", False))
    await message.answer_photo(
        photo=BufferedInputFile(buf.read(), filename="startup_banner.png"),
        caption=(
            f"Привет, {user_name}! <b>Home Finance Bot v{APP_VERSION}</b> готов к работе.\n"
            "Выберите раздел в меню ниже или напишите команду (например: <code>обед 400 карта</code>, <code>/help</code>)."
        ),
        reply_markup=get_main_menu(),
        parse_mode="HTML",
    )


@dp.message(~F.from_user.id.in_(ALLOWED_USER_IDS))
async def block_unauthorized(message: Message):
    await message.answer("Доступ к этому боту ограничен.")


dp.include_router(salary_router)
dp.include_router(savings_router)
dp.include_router(vacation_router)
dp.include_router(wishlist_router)
dp.include_router(calendar_router)
dp.include_router(summary_router)
dp.include_router(notes_router)
dp.include_router(medicines_router)
dp.include_router(goals_router)
dp.include_router(shopping_router)
dp.include_router(meters_router)
dp.include_router(docs_router)
dp.include_router(birthdays_router)
dp.include_router(system_router)
dp.message.middleware(MaintenanceMiddleware())
dp.callback_query.middleware(MaintenanceMiddleware())
dp.include_router(admin_router)
dp.include_router(digest_router)
dp.include_router(menu_router)
dp.include_router(home_info_router)
dp.include_router(maintenance_router)
dp.include_router(checklists_router)
dp.include_router(warranties_router)
dp.include_router(hubs_router)
dp.include_router(import_stmt_router)
dp.include_router(expenses_router)  # Всегда последним из-за быстрого ввода текстом


async def main():
    await init_db()

    scheduler = AsyncIOScheduler()
    scheduler.add_job(sync_manual_wishes, "interval", minutes=10, args=[bot])
    scheduler.add_job(check_wish_timers, "interval", hours=1, args=[bot])
    scheduler.add_job(check_payment_reminders, "interval", hours=1, args=[bot])
    scheduler.add_job(check_warranty_reminders, "interval", hours=1, args=[bot])
    scheduler.add_job(check_credit_card_grace_reminders, "interval", hours=1, args=[bot])
    scheduler.add_job(check_home_to_reminders, "interval", hours=1, args=[bot])
    scheduler.add_job(check_birthday_reminders, "interval", hours=1, args=[bot])
    scheduler.add_job(check_db_cleanup, "interval", hours=1, args=[bot])
    scheduler.add_job(check_doc_deadline_reminders, "interval", hours=1, args=[bot])
    scheduler.add_job(check_meters_reminder, "interval", hours=1, args=[bot])
    scheduler.add_job(send_weekly_report, "interval", hours=1, args=[bot])
    scheduler.add_job(send_monthly_report, "interval", hours=1, args=[bot])
    scheduler.add_job(check_daily_backup, "interval", hours=1, args=[bot])
    scheduler.add_job(check_note_reminders, "interval", minutes=1, args=[bot])
    scheduler.add_job(check_morning_digest, "interval", minutes=1, args=[bot])
    scheduler.add_job(check_medicine_alerts, "interval", hours=1, args=[bot])
    scheduler.add_job(check_med_course_reminders, "interval", minutes=1, args=[bot])
    scheduler.add_job(check_goal_habit_reminders, "interval", minutes=1, args=[bot])
    scheduler.add_job(check_travel_kit_reminders, "interval", hours=1, args=[bot])
    scheduler.add_job(check_annual_goal_reminders, "interval", hours=1, args=[bot])
    scheduler.start()

    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Главное меню кнопок"),
            BotCommand(command="today", description="☀️ Утренняя сводка дня"),
            BotCommand(command="buy", description="🛒 Список покупок"),
            BotCommand(command="menu", description="🍳 Меню на неделю и блюда"),
            BotCommand(command="home", description="📌 Паспорт дома и размеры"),
            BotCommand(command="meters", description="💧 Показания счётчиков ЖКХ"),
            BotCommand(command="docs", description="📑 Документы и сроки"),
            BotCommand(command="birthdays", description="🎂 Дни рождения и подарки"),
            BotCommand(command="help", description="📖 Шпаргалка по командам"),
            BotCommand(command="status", description="🩺 Статус систем и БД"),
            BotCommand(command="admin", description="🛡 Админ-панель"),
        ])
    except Exception as e:
        logging.warning(f"Не удалось зарегистрировать меню команд: {e}")

    try:
        st_boot = await get_maintenance_state()
        boot_buf = await asyncio.to_thread(build_startup_banner, st_boot.get("enabled", False))
        boot_bytes = boot_buf.read()
        for adm_id in ADMIN_IDS:
            await bot.send_photo(
                chat_id=adm_id,
                photo=BufferedInputFile(boot_bytes, filename="startup_banner.png"),
                caption=f"🚀 <b>{APP_NAME} v{APP_VERSION} запущен</b>\n• Админка: /admin\n• Диагностика: /status",
                parse_mode="HTML",
            )
    except Exception as e:
        logging.warning(f"Не удалось отправить стартовый баннер: {e}")

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
