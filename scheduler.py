import asyncio
import logging
from datetime import datetime, timedelta

from aiogram import Bot

from config import KOSTYA_ID, VIKA_ID, ALLOWED_USER_IDS, ADMIN_IDS, BACKUP_HOUR, get_user_recipients
from database import (
    get_active_wishes,
    add_wish_record,
    find_active_wish_by_name,
    update_last_reminded,
    close_wish,
    is_payment_reminder_sent,
    mark_payment_reminder_sent,
    get_or_create_payment_event,
)
from handlers.calendar import get_payment_action_kb
from handlers.wishlist import format_wish_card, get_vote_kb
from sheets import sheets_client


async def send_safe(bot: Bot, chat_id: int, text: str, reply_markup=None):
    if not chat_id or chat_id not in ALLOWED_USER_IDS:
        return
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode="HTML",
        )
    except Exception as e:
        logging.warning(f"Ошибка отправки сообщения пользователю {chat_id}: {e}")


async def sync_manual_wishes(bot: Bot):
    try:
        sheet_wishes = await asyncio.to_thread(sheets_client.get_wishes)
    except Exception as e:
        logging.error(f"Ошибка чтения листа Желаемые покупки: {e}")
        return

    for w in sheet_wishes:
        if w["overall_status"] != "На рассмотрении":
            continue
        existing = await find_active_wish_by_name(w["item_name"])
        if existing:
            continue

        wish_id = await add_wish_record(w["item_name"], w["initiator"])
        card = format_wish_card(
            item_name=w["item_name"],
            initiator=w["initiator"],
            total_amount=w["total_amount"],
            buy_type=w["buy_type"],
            months=w["months"],
            monthly_payment=w["monthly_payment"],
            note=w["note"],
            header="🆕 <b>Новая позиция из таблицы на рассмотрении</b>",
        )
        kb = get_vote_kb(wish_id)

        if w["kostya_status"] not in ("Одобрено", "Отклонено"):
            await send_safe(bot, KOSTYA_ID, card, reply_markup=kb)
        if w["vika_status"] not in ("Одобрено", "Отклонено"):
            await send_safe(bot, VIKA_ID, card, reply_markup=kb)


async def check_wish_timers(bot: Bot):
    now = datetime.now()
    active_wishes = await get_active_wishes()
    if not active_wishes:
        return

    try:
        sheet_wishes = await asyncio.to_thread(sheets_client.get_wishes)
    except Exception as e:
        logging.error(f"Ошибка чтения листа Желаемые покупки: {e}")
        return

    sheet_map = {w["item_name"].strip().lower(): w for w in sheet_wishes}

    for rec in active_wishes:
        key = rec["item_name"].strip().lower()
        sw = sheet_map.get(key)

        if not sw:
            await close_wish(rec["id"], "closed")
            continue

        if sw["overall_status"] in ("Одобрено к покупке", "Отклонено"):
            await close_wish(rec["id"], "closed")
            continue

        created_at = datetime.fromisoformat(rec["created_at"])
        last_reminded_at = datetime.fromisoformat(rec["last_reminded_at"])

        if now - created_at >= timedelta(days=30):
            try:
                await asyncio.to_thread(sheets_client.delete_wish_row, sw["row"])
                await close_wish(rec["id"], "deleted")
                msg = (
                    f"🗑 Позиция «<b>{sw['item_name']}</b>» удалена из списка желаемых покупок, "
                    "так как решение не было принято в течение 30 дней."
                )
                await send_safe(bot, KOSTYA_ID, msg)
                await send_safe(bot, VIKA_ID, msg)
            except Exception as e:
                logging.error(f"Ошибка удаления строки {sw['row']}: {e}")
            continue

        if 10 <= now.hour <= 21 and (now - last_reminded_at >= timedelta(days=7)):
            card = format_wish_card(
                item_name=sw["item_name"],
                initiator=sw["initiator"],
                total_amount=sw["total_amount"],
                buy_type=sw["buy_type"],
                months=sw["months"],
                monthly_payment=sw["monthly_payment"],
                note=sw["note"],
                header="⏰ <b>Напоминание: желание ждёт вашего решения</b>",
            )
            kb = get_vote_kb(rec["id"])

            if sw["kostya_status"] not in ("Одобрено", "Отклонено"):
                await send_safe(bot, KOSTYA_ID, card, reply_markup=kb)
            if sw["vika_status"] not in ("Одобрено", "Отклонено"):
                await send_safe(bot, VIKA_ID, card, reply_markup=kb)

            await update_last_reminded(rec["id"])


async def check_payment_reminders(bot: Bot):
    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    try:
        payments = await asyncio.to_thread(sheets_client.get_upcoming_payments)
    except Exception as e:
        logging.error(f"Ошибка чтения графика платежей: {e}")
        return

    for p in payments:
        days_left = p["days_left"]
        if days_left not in (3, 1, 0):
            continue

        reminder_key = f"{p['kind']}:{p['name']}:{p['due_date'].isoformat()}:d{days_left}"
        if await is_payment_reminder_sent(reminder_key):
            continue

        ev = await get_or_create_payment_event(
            p["kind"], p["name"], p["subtitle"], p["amount_num"], p["due_date"].isoformat()
        )
        if ev["paid_at"]:
            await mark_payment_reminder_sent(reminder_key)
            continue

        if days_left == 0:
            when_text = "🔴 <b>Сегодня день оплаты!</b>"
        elif days_left == 1:
            when_text = "🟠 <b>Завтра списание!</b>"
        else:
            when_text = f"🟡 <b>Через {days_left} дня списание</b>"

        icon = "🏦" if p["kind"] == "loan" else "🔄"
        sub_info = f" ({p['subtitle']})" if p["subtitle"] else ""
        extra_info = f"\n• Детали: {p['extra']}" if p["extra"] else ""
        date_str = p["due_date"].strftime("%d.%m.%Y")

        msg = (
            f"{when_text}\n\n"
            f"{icon} <b>{p['name']}</b>{sub_info}\n"
            f"• Дата: <b>{date_str}</b>\n"
            f"• Сумма: <b>{p['amount_str']}</b>{extra_info}"
        )
        kb = get_payment_action_kb(ev["id"], p["kind"], bool(ev["paid_at"]), bool(ev["logged_expense"]))

        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, msg, reply_markup=kb)
        await mark_payment_reminder_sent(reminder_key)


async def send_weekly_report(bot: Bot):
    """Каждое воскресенье в 20:00 отправляет обоим итоги недели и график трат."""
    now = datetime.now()
    if now.weekday() != 6 or now.hour != 20:
        return

    week_key = f"weekly_report:{now.date().isoformat()}"
    if await is_payment_reminder_sent(week_key):
        return

    try:
        w = await asyncio.to_thread(sheets_client.get_weekly_expenses_summary)
    except Exception as e:
        logging.error(f"Ошибка расчёта недельного отчёта: {e}")
        return

    goals_block = ""
    try:
        from database import get_weekly_goals_digest
        from handlers.goals import format_weekly_goals_block
        digest = await get_weekly_goals_digest(today_date=now.date())
        goals_block = format_weekly_goals_block(digest)
    except Exception as e:
        logging.warning(f"Ошибка сводки целей для недельного отчёта: {e}")

    if w["count"] == 0:
        if goals_block:
            text_only = f"🗓 <b>Итоги недели ({w['start_str']} — {w['end_str']})</b>\n\nТрат за неделю не было.{goals_block}"
            for uid in ALLOWED_USER_IDS:
                await send_safe(bot, uid, text_only)
        await mark_payment_reminder_sent(week_key)
        return

    from aiogram.types import BufferedInputFile
    from charts import build_expenses_pie_chart
    from handlers.summary import format_weekly_report_text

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
    img_bytes = buf.read()

    for uid in ALLOWED_USER_IDS:
        if uid and uid in ALLOWED_USER_IDS:
            try:
                await bot.send_photo(
                    chat_id=uid,
                    photo=BufferedInputFile(img_bytes, filename="weekly_chart.png"),
                    caption=caption,
                    parse_mode="HTML",
                )
                if extra_goals_msg:
                    await send_safe(bot, uid, extra_goals_msg)
            except Exception as e:
                logging.warning(f"Не удалось отправить недельный отчёт ({uid}): {e}")

    await mark_payment_reminder_sent(week_key)


async def check_monthly_archive_reminder(bot: Bot):
    """1-го числа каждого месяца в 11:00 напоминает перенести прошлый месяц в Архив трат."""
    now = datetime.now()
    if now.day != 1 or now.hour != 11:
        return

    arch_key = f"archive_remind:{now.strftime('%Y-%m')}"
    if await is_payment_reminder_sent(arch_key):
        return

    try:
        info = await asyncio.to_thread(sheets_client.collect_expenses_for_archive, True)
    except Exception as e:
        logging.error(f"Ошибка проверки архива трат: {e}")
        return

    if info["count"] == 0:
        await mark_payment_reminder_sent(arch_key)
        return

    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

    total_fmt = f"{int(round(info['total'])):,}".replace(",", " ")
    months_str = ", ".join(info["months"])
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="📦 Перенести прошлый месяц в архив",
            callback_data="sum:arch:do_past",
        )
    ]])
    msg = (
        f"📅 <b>Наступил новый месяц!</b>\n\n"
        f"На листе «Траты» остались записи за <b>{months_str}</b> "
        f"(<b>{info['count']}</b> шт. на сумму <b>{total_fmt} ₽</b>).\n"
        f"Перенести их в <b>«Архив трат»</b> и очистить таблицу?"
    )
    for uid in ALLOWED_USER_IDS:
        await send_safe(bot, uid, msg, reply_markup=kb)
    await mark_payment_reminder_sent(arch_key)


async def check_daily_backup(bot: Bot):
    """Ежедневно в 03:00 проверяет изменения за сутки: отправляет полный архив при правке конфига/кода или только БД при изменении данных."""
    now = datetime.now()
    if now.hour != BACKUP_HOUR:
        return

    from backup_utils import prepare_daily_backup

    try:
        res = await prepare_daily_backup(now.date().isoformat())
    except Exception as e:
        logging.error(f"Ошибка ночного бэкапа: {e}")
        return

    action = res.get("action")
    if action == "none":
        return

    import os
    from aiogram.types import FSInputFile

    file_path = res.get("file_path")
    filename = res.get("filename")
    reason = res.get("reason", "")

    title = "🛡 <b>Полный ночной бэкап бота</b>" if action == "full" else "🗄 <b>Ночной бэкап базы данных</b>"
    caption = f"{title}\n• Причина: {reason}\n• Дата: {now.strftime('%d.%m.%Y %H:%M')}"

    try:
        if file_path and os.path.exists(file_path):
            for adm_id in ADMIN_IDS:
                await bot.send_document(
                    chat_id=adm_id,
                    document=FSInputFile(file_path, filename=filename),
                    caption=caption,
                    parse_mode="HTML",
                )
    except Exception as e:
        logging.warning(f"Не удалось отправить ночной бэкап ({KOSTYA_ID}): {e}")
    finally:
        if file_path and os.path.exists(file_path):
            os.remove(file_path)


async def check_todo_reminders(bot: Bot):
    """Раз в день (с 10:00 до 21:00) напоминает о заметках без срока, пока не нажмут ✅ Выполнено."""
    import html
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import get_active_todo_notes, mark_todo_note_reminded

    now = datetime.now()
    if not (10 <= now.hour <= 21):
        return

    today_iso = now.date().isoformat()
    notes = await get_active_todo_notes()

    for n in notes:
        if n.get("last_reminded_date") == today_iso:
            continue

        recipients = list(ALLOWED_USER_IDS) if n["notify_both"] else [n["creator_id"]]
        badge = "👨‍👩‍👧 Общая заметка" if n["notify_both"] else "📌 Личная заметка"
        msg = (
            f"{badge} (без срока):\n\n"
            f"• <b>{html.escape(n['title'])}</b>\n\n"
            f"<i>Напоминаю каждый день, пока не отметите выполнение.</i>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Выполнено", callback_data=f"todo:done:{n['id']}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"todo:del:{n['id']}"),
        ]])
        for uid in recipients:
            await send_safe(bot, uid, msg, reply_markup=kb)

        await mark_todo_note_reminded(n["id"], today_iso)


async def check_note_reminders(bot: Bot):
    """Проверяет события Google Календаря и ежедневные заметки без даты."""
    import html
    from database import get_due_calendar_notes, update_note_reminder_flags

    await check_todo_reminders(bot)

    now = datetime.now()
    notes = await get_due_calendar_notes()

    for n in notes:
        event_dt = datetime.fromisoformat(n["event_dt"])
        diff_sec = (event_dt - now).total_seconds()
        recipients = list(ALLOWED_USER_IDS) if n["notify_both"] else [n["creator_id"]]
        safe_title = html.escape(n["title"])

        # Заметка на весь день — напоминаем в 09:00
        if n["is_all_day"]:
            if now >= event_dt and not n["reminded_at"]:
                if (now - event_dt).total_seconds() <= 86400:
                    msg = f"☀️ <b>Событие сегодня (весь день):</b>\n📅 <b>{safe_title}</b>"
                    for uid in recipients:
                        await send_safe(bot, uid, msg)
                await update_note_reminder_flags(n["id"], at_time=True, close=True)
            continue

        # 1. Напоминание за 1 час
        if not n["reminded_before"] and 0 < diff_sec <= 3600:
            mins_left = max(1, int(round(diff_sec / 60)))
            time_disp = event_dt.strftime("%H:%M")
            msg = f"⏰ <b>Через {mins_left} мин. (в {time_disp}):</b>\n📅 <b>{safe_title}</b>"
            for uid in recipients:
                await send_safe(bot, uid, msg)
            await update_note_reminder_flags(n["id"], before=True)

        # 2. Напоминание в момент события
        if not n["reminded_at"] and diff_sec <= 0:
            if abs(diff_sec) <= 86400:
                time_disp = event_dt.strftime("%H:%M")
                msg = f"🔔 <b>Напоминание ({time_disp}):</b>\n📅 <b>{safe_title}</b>"
                for uid in recipients:
                    await send_safe(bot, uid, msg)
            await update_note_reminder_flags(n["id"], at_time=True, close=True)


async def check_medicine_alerts(bot: Bot):
    """Напоминает обоим партнёрам об истечении сроков годности на упаковке и после вскрытия."""
    import html
    from datetime import date
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import get_medicines, is_med_alert_sent, mark_med_alert_sent

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    today = date.today()
    meds = await get_medicines()

    for m in meds:
        qty_raw = float(m["qty"])
        q_num = str(int(qty_raw)) if qty_raw.is_integer() else f"{qty_raw:g}"
        qty_str = f"{q_num} {m['unit']}"
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🛒 В покупки", callback_data=f"med:toshop:{m['id']}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"med:del:{m['id']}"),
        ]])

        # 1. Срок годности на упаковке
        exp_iso = m.get("expiry_date")
        if exp_iso:
            try:
                exp_dt = date.fromisoformat(exp_iso)
                days_left = (exp_dt - today).days
                if days_left <= 30:
                    if days_left < 0:
                        stage = "expired"
                        header = f"⚫ <b>Просрочено лекарство!</b> (истекло {abs(days_left)} дн. назад)"
                    elif days_left == 0:
                        stage = "d0"
                        header = "🔴 <b>Сегодня истекает срок годности!</b>"
                    elif days_left <= 7:
                        stage = "d7"
                        header = f"🟠 <b>Срок годности истекает через {days_left} дн.!</b>"
                    else:
                        stage = "d30"
                        header = f"🟡 <b>Скоро истекает срок годности</b> (ост. {days_left} дн.)"

                    alert_key = f"med:{m['id']}:{exp_iso}:{stage}"
                    if not await is_med_alert_sent(alert_key):
                        exp_label = html.escape(m.get("expiry_label") or exp_iso)
                        msg = (
                            f"{header}\n\n"
                            f"💊 <b>{html.escape(m['name'])}</b>\n"
                            f"• Срок на упаковке: <b>{exp_label}</b>\n"
                            f"• Кому: <b>{html.escape(m.get('for_whom') or 'Общее')}</b>\n"
                            f"• Остаток: <b>{html.escape(qty_str)}</b>"
                        )
                        await send_safe(bot, KOSTYA_ID, msg, reply_markup=kb)
                        await send_safe(bot, VIKA_ID, msg, reply_markup=kb)
                        await mark_med_alert_sent(alert_key)
            except ValueError:
                pass

        # 2. Срок годности после вскрытия
        open_exp_iso = m.get("open_expiry_date")
        if open_exp_iso:
            try:
                open_exp_dt = date.fromisoformat(open_exp_iso)
                shelf_days = int(m.get("open_shelf_days") or 0)
                o_left = (open_exp_dt - today).days
                stage = None
                header = None

                if o_left < 0:
                    stage = "expired"
                    header = f"⚫ <b>Истёк срок после вскрытия!</b> ({abs(o_left)} дн. назад)"
                elif o_left == 0:
                    stage = "d0"
                    header = "🔴 <b>Сегодня истекает срок после вскрытия!</b>"
                elif o_left <= 3 and shelf_days >= 7:
                    stage = "d3"
                    header = f"🟠 <b>После вскрытия осталось {o_left} дн.!</b>"
                elif o_left <= 7 and shelf_days >= 14:
                    stage = "d7"
                    header = f"🟠 <b>После вскрытия осталось {o_left} дн.!</b>"
                elif o_left <= 30 and shelf_days >= 60:
                    stage = "d30"
                    header = f"🟡 <b>Скоро истекает срок после вскрытия</b> (ост. {o_left} дн.)"

                if stage and header:
                    open_key = f"medopen:{m['id']}:{open_exp_iso}:{stage}"
                    if not await is_med_alert_sent(open_key):
                        opened_disp = date.fromisoformat(m["opened_at"]).strftime("%d.%m.%Y")
                        open_exp_disp = open_exp_dt.strftime("%d.%m.%Y")
                        msg = (
                            f"{header}\n\n"
                            f"🧴 <b>{html.escape(m['name'])}</b>\n"
                            f"• Вскрыто: <b>{opened_disp}</b>\n"
                            f"• Годно после вскрытия до: <b>{open_exp_disp}</b>\n"
                            f"• Кому: <b>{html.escape(m.get('for_whom') or 'Общее')}</b>\n"
                            f"• Остаток: <b>{html.escape(qty_str)}</b>"
                        )
                        await send_safe(bot, KOSTYA_ID, msg, reply_markup=kb)
                        await send_safe(bot, VIKA_ID, msg, reply_markup=kb)
                        await mark_med_alert_sent(open_key)
            except ValueError:
                pass


async def check_med_course_reminders(bot: Bot):
    """Каждую минуту проверяет активные курсы приёма лекарств и шлёт напоминания с кнопкой ✅ Выпил(а)."""
    import html
    from datetime import date
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import (
        get_med_courses,
        get_medicine_by_id,
        set_med_course_status,
        get_med_course_stats,
        create_or_get_course_log,
        mark_course_log_reminded,
    )

    now = datetime.now()
    today = now.date()
    courses = await get_med_courses(include_finished=False)

    for c in courses:
        if c["status"] != "active":
            continue

        recipients = [KOSTYA_ID, VIKA_ID] if c["recipient_id"] == 0 else [c["recipient_id"]]
        start_dt = date.fromisoformat(c["start_date"])
        end_dt = date.fromisoformat(c["end_date"]) if c.get("end_date") else None

        # Автозавершение курса на следующий день после последнего дня
        if end_dt and today > end_dt:
            await set_med_course_status(c["id"], "done")
            stats = await get_med_course_stats(c["id"])
            finish_msg = (
                f"🎉 <b>Курс завершён!</b>\n\n"
                f"💊 <b>{html.escape(c['med_name'])}</b>\n"
                f"• Отмечено приёмов: <b>{stats['taken']}</b> | Пропущено: <b>{stats['skipped']}</b>"
            )
            for uid in recipients:
                await send_safe(bot, uid, finish_msg)
            continue

        if today < start_dt:
            continue

        created_dt = datetime.fromisoformat(c["created_at"])
        times = [t.strip() for t in c["times_csv"].split(",") if t.strip()]

        for t_str in times:
            try:
                hh, mm = map(int, t_str.split(":"))
            except ValueError:
                continue

            slot_dt = datetime(today.year, today.month, today.day, hh, mm)
            if slot_dt < created_dt:
                continue

            diff_sec = (now - slot_dt).total_seconds()
            if not (0 <= diff_sec <= 3600):
                continue

            log_row = await create_or_get_course_log(c["id"], today.isoformat(), t_str)
            if log_row.get("reminded_at") or log_row.get("taken_at") or log_row.get("skipped"):
                continue

            stock_line = ""
            if c.get("medicine_id"):
                med = await get_medicine_by_id(c["medicine_id"])
                if med:
                    q_raw = float(med["qty"])
                    q_num = str(int(q_raw)) if q_raw.is_integer() else f"{q_raw:g}"
                    stock_line = f"\n• В аптечке: <b>{html.escape(q_num + ' ' + med['unit'])}</b>"

            note_line = f"\n• Примечание: <i>{html.escape(c['note'])}</i>" if c.get("note") else ""
            prog_line = ""
            if end_dt and c.get("total_days"):
                day_num = max(1, min(int(c["total_days"]), (today - start_dt).days + 1))
                prog_line = f" (день {day_num} из {c['total_days']})"

            msg = (
                f"⏰ <b>Время приёма ({t_str})</b>{prog_line}\n\n"
                f"💊 <b>{html.escape(c['med_name'])}</b> — <b>{html.escape(c['dose_label'])}</b>"
                f"{stock_line}{note_line}"
            )
            take_text = f"✅ Выпил(а) (−{c['dose_label']})" if c.get("medicine_id") else "✅ Выпил(а)"
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text=take_text, callback_data=f"med:log:take:{log_row['id']}"),
                InlineKeyboardButton(text="⏭ Пропустить", callback_data=f"med:log:skip:{log_row['id']}"),
            ]])
            for uid in recipients:
                await send_safe(bot, uid, msg, reply_markup=kb)

            await mark_course_log_reminded(log_row["id"])


async def check_travel_kit_reminders(bot: Bot):
    """Раз в час (10:00–20:00) проверяет лист «Отпуск» и за 7 дней до поездки шлёт чек-лист аптечки."""
    import html
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import (
        get_medicines,
        get_med_courses,
        get_or_create_travel_trip,
        is_med_alert_sent,
        mark_med_alert_sent,
    )
    from travel_kit import get_upcoming_vacations, evaluate_travel_kit

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    try:
        raw_trips = await asyncio.to_thread(sheets_client.get_vacations)
    except Exception as e:
        logging.error(f"Ошибка чтения листа Отпуск для аптечки: {e}")
        return

    upcoming = get_upcoming_vacations(raw_trips, today=now.date())
    if not upcoming:
        return

    all_meds = await get_medicines()
    courses = await get_med_courses(include_finished=False)

    for t in upcoming:
        days_left = t["days_left"]
        if not (0 <= days_left <= 7):
            continue

        alert_key = f"trip7:{t['trip_sig']}"
        if await is_med_alert_sent(alert_key):
            continue

        trip_row = await get_or_create_travel_trip(t)
        ev = evaluate_travel_kit(trip_row, all_meds, courses, today=now.date())
        tid = trip_row["id"]

        when_s = "сегодня" if days_left == 0 else ("завтра" if days_left == 1 else f"через {days_left} дн.")
        title = html.escape(t.get("plan") or t.get("member") or "Поездка")
        need_buy = len(ev["missing"]) + len(ev["warn"])

        lines = [
            f"🧳 <b>Скоро отпуск ({when_s}) — проверьте аптечку!</b>",
            "",
            f"✈️ <b>{title}</b> ({html.escape(t.get('dates') or '')}, {html.escape(t.get('member') or '')})",
            f"• Готово дома: <b>{len(ev['ok'])}</b> | Проверить срок/остаток: <b>{len(ev['warn'])}</b> | Нет дома: <b>{len(ev['missing'])}</b>",
        ]
        if ev["missing"]:
            sample = ", ".join(html.escape(e["item"]["title"]) for e in ev["missing"][:5])
            tail = f" и ещё {len(ev['missing']) - 5}" if len(ev["missing"]) > 5 else ""
            lines.append(f"• Не хватает: <i>{sample}{tail}</i>")
        if ev["courses"]:
            lines.append(f"• Активных курсов взять с собой: <b>{len(ev['courses'])}</b>")

        kb_rows = [[InlineKeyboardButton(text="🧳 Открыть чек-лист", callback_data=f"med:trip:view:{tid}")]]
        if need_buy > 0:
            kb_rows.append([InlineKeyboardButton(
                text=f"🛒 Недостающее в покупки ({need_buy})",
                callback_data=f"med:trip:buyall:{tid}",
            )])

        msg = "\n".join(lines)
        kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, msg, reply_markup=kb)
        await mark_med_alert_sent(alert_key)


async def check_annual_goal_reminders(bot: Bot):
    """1-го числа каждого месяца шлёт напоминание о целях; 31 декабря — полную годовую сводку."""
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import get_annual_goals_summary, is_goal_alert_sent, mark_goal_alert_sent
    from handlers.goals import format_annual_summary_text, format_annual_monthly_reminder

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    today = now.date()
    cur_year = today.year

    # 1. Итоговая годовая сводка — 31 декабря
    if today.month == 12 and today.day == 31:
        eoy_key = f"eoy:{cur_year}"
        if not await is_goal_alert_sent(eoy_key):
            s = await get_annual_goals_summary(cur_year)
            if s["total"] > 0:
                msg = format_annual_summary_text(
                    s, header=f"🎉 <b>Полная сводка целей за {cur_year} год!</b>"
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=f"📋 Цели {cur_year}", callback_data=f"goal:y:{cur_year}")],
                    [InlineKeyboardButton(text=f"🎯 Цели на {cur_year + 1}", callback_data=f"goal:y:{cur_year + 1}")],
                ])
                await send_safe(bot, KOSTYA_ID, msg, reply_markup=kb)
                await send_safe(bot, VIKA_ID, msg, reply_markup=kb)
            await mark_goal_alert_sent(eoy_key)
        return

    # Подстраховка: если 31 декабря сервер был выключен, отправляем итоги 1–3 января
    if today.month == 1 and today.day in (1, 2, 3):
        prev_year = cur_year - 1
        eoy_key = f"eoy:{prev_year}"
        if not await is_goal_alert_sent(eoy_key):
            s_prev = await get_annual_goals_summary(prev_year)
            if s_prev["total"] > 0:
                msg = format_annual_summary_text(
                    s_prev, header=f"🎉 <b>Итоги целей за прошлый {prev_year} год!</b>"
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text=f"📋 Цели {prev_year}", callback_data=f"goal:y:{prev_year}")],
                    [InlineKeyboardButton(text=f"🎯 Цели на {cur_year}", callback_data=f"goal:y:{cur_year}")],
                ])
                await send_safe(bot, KOSTYA_ID, msg, reply_markup=kb)
                await send_safe(bot, VIKA_ID, msg, reply_markup=kb)
            await mark_goal_alert_sent(eoy_key)

    # 2. Ежемесячное напоминание — 1-го числа каждого месяца
    if today.day == 1:
        m_key = f"monthly:{cur_year}:{today.month:02d}"
        if not await is_goal_alert_sent(m_key):
            s = await get_annual_goals_summary(cur_year)
            if s["total"] > 0 and s["active"] > 0:
                month_ru = {
                    1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
                    5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
                    9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
                }[today.month]
                msg = format_annual_monthly_reminder(s, month_ru)
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(
                        text=f"📋 В работе ({s['active']})",
                        callback_data=f"goal:list:{cur_year}:act:0",
                    )],
                    [InlineKeyboardButton(text="📊 Текущая сводка", callback_data=f"goal:sum:{cur_year}")],
                ])
                await send_safe(bot, KOSTYA_ID, msg, reply_markup=kb)
                await send_safe(bot, VIKA_ID, msg, reply_markup=kb)
            await mark_goal_alert_sent(m_key)


async def send_monthly_report(bot: Bot):
    """1-го числа (с подстраховкой 2–3 числа, 11:00–20:00) шлёт обоим итоги закрытого месяца и график (только чтение)."""
    now = datetime.now()
    if now.day not in (1, 2, 3) or not (11 <= now.hour <= 20):
        return

    today = now.date()
    target_y, target_m = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    month_key = f"monthly_report:{target_y}-{target_m:02d}"
    if await is_payment_reminder_sent(month_key):
        return

    try:
        m = await asyncio.to_thread(sheets_client.get_monthly_expenses_summary, target_y, target_m)
    except Exception as e:
        logging.error(f"Ошибка расчёта месячного отчёта: {e}")
        return

    if m["count"] == 0 and m["income_total"] == 0 and m["savings_total"] == 0:
        await mark_payment_reminder_sent(month_key)
        return

    from aiogram.types import BufferedInputFile
    from charts import build_expenses_pie_chart
    from handlers.summary import format_monthly_report_text, get_monthly_nav_kb

    caption = format_monthly_report_text(m)
    kb = get_monthly_nav_kb(target_y, target_m)

    if m["by_category"] and m["total"] > 0:
        buf = await asyncio.to_thread(
            build_expenses_pie_chart,
            m["by_category"],
            f"Траты за {m['month_label']}",
        )
        img_bytes = buf.read()
        for uid in ALLOWED_USER_IDS:
            if uid and uid in ALLOWED_USER_IDS:
                try:
                    await bot.send_photo(
                        chat_id=uid,
                        photo=BufferedInputFile(img_bytes, filename=f"monthly_{target_y}_{target_m:02d}.png"),
                        caption=caption,
                        reply_markup=kb,
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logging.warning(f"Не удалось отправить месячный отчёт ({uid}): {e}")
    else:
        for uid in ALLOWED_USER_IDS:
            if uid and uid in ALLOWED_USER_IDS:
                await send_safe(bot, uid, caption, reply_markup=kb)

    await mark_payment_reminder_sent(month_key)


async def check_goal_habit_reminders(bot: Bot):
    """Каждую минуту проверяет ритм-цели по дням недели и времени и шлёт напоминания с кнопками тегов."""
    import html
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import (
        get_active_rhythm_goals,
        get_goal_rhythm_stats,
        create_or_get_rhythm_reminder_log,
        has_rhythm_done_on_date,
        mark_rhythm_log_reminded,
    )

    now = datetime.now()
    today = now.date()
    today_iso = today.isoformat()
    today_wd = today.weekday()

    goals = await get_active_rhythm_goals()
    for g in goals:
        if int(g["year"]) != today.year:
            continue

        r_time = (g.get("reminder_time") or "").strip()
        if not r_time:
            continue

        days = {int(p.strip()) for p in (g.get("schedule_days") or "").split(",") if p.strip().isdigit()}
        if today_wd not in days:
            continue

        try:
            hh, mm = map(int, r_time.split(":"))
        except ValueError:
            continue

        slot_dt = datetime(today.year, today.month, today.day, hh, mm)
        try:
            created_dt = datetime.fromisoformat(g["created_at"])
        except Exception:
            created_dt = slot_dt

        if slot_dt < created_dt:
            continue

        diff_sec = (now - slot_dt).total_seconds()
        if not (0 <= diff_sec <= 3600):
            continue

        log_row = await create_or_get_rhythm_reminder_log(g["id"], today_iso, r_time)
        if log_row.get("reminded_at") or log_row.get("status") != "pending":
            continue

        # Если занятие уже отметили вручную сегодня — тихо пропускаем пуш
        if await has_rhythm_done_on_date(g["id"], today_iso):
            await mark_rhythm_log_reminded(log_row["id"], status="suppressed")
            continue

        wt = int(g.get("weekly_target") or 1)
        stats = await get_goal_rhythm_stats(g["id"], wt, today_date=today)
        tags = [t.strip() for t in (g.get("session_tags_csv") or "").split(",") if t.strip()][:4]

        owner = (g.get("owner") or "Общее").strip()
        recipients = get_user_recipients(owner)

        streak_line = f"\n• Серия: <b>🔥 {stats['streak_weeks']} нед. подряд</b>" if stats["streak_weeks"] > 0 else ""
        msg = (
            f"🔄 <b>Напоминание по цели ({r_time})</b>\n\n"
            f"🎯 <b>{html.escape(g['title'])}</b>\n"
            f"• Эта неделя: <b>{stats['week_done']} / {wt}</b>"
            f"{streak_line}"
        )

        rows = []
        if tags:
            for i in range(0, len(tags), 2):
                rows.append([
                    InlineKeyboardButton(
                        text=f"✅ {t}",
                        callback_data=f"goal:rlog:t:{log_row['id']}:{i + j}",
                    )
                    for j, t in enumerate(tags[i:i + 2])
                ])
            rows.append([
                InlineKeyboardButton(text="✅ Без тега", callback_data=f"goal:rlog:t:{log_row['id']}:-1"),
                InlineKeyboardButton(text="⏭ Пропустить", callback_data=f"goal:rlog:s:{log_row['id']}"),
            ])
        else:
            rows.append([
                InlineKeyboardButton(text="✅ Сделано (+1)", callback_data=f"goal:rlog:t:{log_row['id']}:-1"),
                InlineKeyboardButton(text="⏭ Пропустить", callback_data=f"goal:rlog:s:{log_row['id']}"),
            ])

        kb = InlineKeyboardMarkup(inline_keyboard=rows)
        for uid in recipients:
            await send_safe(bot, uid, msg, reply_markup=kb)

        await mark_rhythm_log_reminded(log_row["id"])


async def check_meters_reminder(bot: Bot):
    """20–23 и 24–25 числа (10:00–20:00) напоминает снять показания счётчиков (ЖКХ), если не все заполнены."""
    import html
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import (
        get_meters_period_snapshot,
        is_utility_alert_sent,
        mark_utility_alert_sent,
    )

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    today = now.date()
    if 20 <= today.day <= 23:
        stage = "d20"
    elif 24 <= today.day <= 25:
        stage = "d24"
    else:
        return

    period = today.strftime("%Y-%m")
    alert_key = f"jkh_rem:{period}:{stage}"
    if await is_utility_alert_sent(alert_key):
        return

    snapshot = await get_meters_period_snapshot(period)
    if not snapshot:
        await mark_utility_alert_sent(alert_key)
        return

    missing = [it["meter"] for it in snapshot if not it["current"]]
    if not missing:
        await mark_utility_alert_sent(alert_key)
        return

    missing_names = ", ".join(html.escape(m["short_name"]) for m in missing)
    header = (
        "📊 <b>Пора передать показания счётчиков (ЖКХ)!</b>"
        if stage == "d20"
        else "⏰ <b>Напоминание: не все показания ЖКХ внесены</b>"
    )
    msg = (
        f"{header}\n\n"
        f"• Не заполнено за {period[-2:]}.{period[:4]}: <b>{missing_names}</b>\n"
        "<i>Нажмите кнопку ниже — бот проведёт по счётчикам и прикинет сумму к оплате.</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📝 Внести показания ({len(missing)})", callback_data="mtr:all")],
        [InlineKeyboardButton(text="📊 Открыть счётчики", callback_data="mtr:menu")],
    ])
    for uid in ALLOWED_USER_IDS:
        await send_safe(bot, uid, msg, reply_markup=kb)
    await mark_utility_alert_sent(alert_key)


async def check_doc_deadline_reminders(bot: Bot):
    """Раз в час (10:00–20:00) проверяет реестр документов и шлёт оповещения за 30, 7, 1 дн., в день и при просрочке."""
    import html
    from datetime import date
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import get_doc_deadlines, is_doc_alert_sent, mark_doc_alert_sent

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    today = now.date()
    docs = await get_doc_deadlines(status="active")

    for d in docs:
        due_iso = d.get("due_date") or ""
        try:
            due_dt = date.fromisoformat(due_iso)
        except ValueError:
            continue

        days_left = (due_dt - today).days
        if days_left > 30:
            continue

        if days_left < 0:
            stage = "exp"
            header = f"⚫ <b>Просрочено ({abs(days_left)} дн.)!</b>"
        elif days_left == 0:
            stage = "d0"
            header = "🔴 <b>Срок истекает СЕГОДНЯ!</b>"
        elif days_left == 1:
            stage = "d1"
            header = "🔴 <b>Срок истекает ЗАВТРА!</b>"
        elif days_left <= 7:
            stage = "d7"
            header = f"🟠 <b>До срока осталось {days_left} дн.</b>"
        else:
            stage = "d30"
            header = f"🟡 <b>Через {days_left} дн. истекает срок</b>"

        alert_key = f"doc:{d['id']}:{due_iso}:{stage}"
        if await is_doc_alert_sent(alert_key):
            continue

        due_disp = due_dt.strftime("%d.%m.%Y")
        note_line = f"\n• Примечание: <i>{html.escape(d['note'])}</i>" if d.get("note") else ""
        msg = (
            f"{header}\n\n"
            f"📑 <b>{html.escape(d['title'])}</b> ({html.escape(d.get('owner') or 'Общее')})\n"
            f"• Дата: <b>{due_disp}</b>"
            f"{note_line}"
        )

        rep = d.get("repeat_months")
        if rep and int(rep) > 0:
            r_lbl = f"+{rep} мес." if int(rep) != 12 else "+1 год"
            act_btn = InlineKeyboardButton(text=f"✅ Продлить ({r_lbl})", callback_data=f"doc:ext:{d['id']}")
        else:
            act_btn = InlineKeyboardButton(text="✅ Выполнено", callback_data=f"doc:done:{d['id']}")

        kb = InlineKeyboardMarkup(inline_keyboard=[[
            act_btn,
            InlineKeyboardButton(text="📑 Карточка", callback_data=f"doc:view:{d['id']}"),
        ]])
        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, msg, reply_markup=kb)
        await mark_doc_alert_sent(alert_key)


async def check_birthday_reminders(bot: Bot):
    """Раз в час (10:00–20:00) читает ДР из Google Календаря и напоминает обоим за 14, 3 дня и в сам день."""
    import html
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from gcal import gcal_client
    from database import (
        get_gift_ideas,
        get_gift_budget,
        is_birthday_alert_sent,
        mark_birthday_alert_sent,
    )
    from handlers.birthdays import plural_years, fmt_rub, _BDAY_ID_CACHE

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    try:
        bdays = await asyncio.to_thread(gcal_client.list_birthdays)
    except Exception as e:
        logging.error(f"Ошибка чтения дней рождения из Google Календаря: {e}")
        return

    for b in bdays:
        _BDAY_ID_CACHE[b["bkey"]] = b["id"]
        d_left = b["days_left"]
        if d_left == 0:
            stage = "d0"
            header = "🎉 <b>Сегодня день рождения!</b>"
        elif 1 <= d_left <= 3:
            stage = "d3"
            header = f"🟠 <b>Скоро день рождения ({d_left} дн.)!</b>"
        elif 12 <= d_left <= 14:
            stage = "d14"
            header = f"🎁 <b>Через {d_left} дн. день рождения!</b>"
        else:
            continue

        alert_key = f"bday:{b['bkey']}:{b['next_date_iso']}:{stage}"
        if await is_birthday_alert_sent(alert_key):
            continue

        ideas = await get_gift_ideas(b["id"], b["next_date_iso"])
        budget = await get_gift_budget(b["id"], b["next_date_iso"])

        age_s = f" (исполняется {b['turning_age']} {plural_years(b['turning_age'])})" if b.get("turning_age") else ""
        lines = [
            header,
            "",
            f"🎂 <b>{html.escape(b['name'])}</b> — <b>{b['date_short']}</b>{age_s}",
        ]
        if budget:
            lines.append(f"• Бюджет: <b>{fmt_rub(budget)} ₽</b>")
        if ideas:
            lines.append("\n<b>Идеи подарков:</b>")
            for it in ideas[:8]:
                mark = "⭐" if int(it.get("is_chosen") or 0) == 1 else "•"
                lines.append(f"{mark} {html.escape(it['idea_text'])}")
        elif stage != "d0":
            lines.append("<i>Идеи подарков пока не записаны.</i>")

        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🎂 Карточка ДР", callback_data=f"bd:v:{b['bkey']}"),
            InlineKeyboardButton(text="➕ Идея", callback_data=f"bd:iadd:{b['bkey']}"),
        ]])
        msg = "\n".join(lines)
        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, msg, reply_markup=kb)
        await mark_birthday_alert_sent(alert_key)


async def check_db_cleanup(bot: Bot):
    """Раз в сутки в 03:00 удаляет прошедшие списки идей подарков и устаревшие временные записи."""
    from database import get_maintenance_value, cleanup_past_lists

    now = datetime.now()
    if now.hour != BACKUP_HOUR:
        return
    today_iso = now.date().isoformat()
    if await get_maintenance_value("last_cleanup_date") == today_iso:
        return
    try:
        stats = await cleanup_past_lists()
        if stats:
            logging.info(f"Ночная очистка БД выполнена: {stats}")
    except Exception as e:
        logging.error(f"Ошибка ночной очистки БД: {e}")


async def check_morning_digest(bot: Bot):
    """Каждую минуту проверяет персональное время утреннего дайджеста для каждого участника."""
    from database import get_digest_setting, mark_digest_sent
    from handlers.digest import build_daily_digest_text, build_digest_kb

    now = datetime.now()
    if not (5 <= now.hour <= 12):
        return

    today_iso = now.date().isoformat()
    for uid in ALLOWED_USER_IDS:
        try:
            st = await get_digest_setting(uid)
            if not st.get("enabled"):
                continue
            if st.get("last_sent_date") == today_iso:
                continue
            target_h = int(st.get("hour", 8))
            target_m = int(st.get("minute", 30))
            if (now.hour, now.minute) < (target_h, target_m):
                continue

            text = await build_daily_digest_text(uid)
            kb = await build_digest_kb(uid)
            await send_safe(bot, uid, text, reply_markup=kb)
            await mark_digest_sent(uid, today_iso)
        except Exception as e:
            logging.warning(f"Ошибка отправки утреннего дайджеста ({uid}): {e}")


async def check_home_to_reminders(bot: Bot):
    """Раз в час (10:00–20:00) напоминает о бытовом ТО в день срока и об обновлении детских/семейных размеров."""
    import html
    from datetime import date
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import (
        get_home_to_tasks,
        is_home_to_alert_sent,
        mark_home_to_alert_sent,
        get_all_family_sizes,
        mark_size_reminded,
    )

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    today = now.date()

    # 1. Бытовое ТО
    tasks = await get_home_to_tasks(only_active=True)
    for t in tasks:
        try:
            due = date.fromisoformat(t["next_due_date"])
        except ValueError:
            continue
        days_left = (due - today).days
        if days_left > 0:
            continue
        stage = "d0" if days_left == 0 else "exp"
        akey = f"hto:{t['id']}:{t['next_due_date']}:{stage}"
        if await is_home_to_alert_sent(akey):
            continue

        head = "🔧 <b>Пора выполнить бытовое ТО!</b>" if days_left == 0 else f"🔴 <b>Просрочено бытовое ТО ({abs(days_left)} дн.)!</b>"
        msg = (
            f"{head}\n\n"
            f"{t['icon']} <b>{html.escape(t['title'])}</b>\n"
            f"• Интервал: каждые {t['interval_days']} дн."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Сделано сегодня", callback_data=f"hto:done:{t['id']}"),
            InlineKeyboardButton(text="🔧 Все ТО", callback_data="hto:menu"),
        ]])
        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, msg, reply_markup=kb)
        await mark_home_to_alert_sent(akey)

    # 2. Напоминание обновить замеры семьи (если включено remind_days > 0)
    sizes = await get_all_family_sizes()
    for sz in sizes:
        rem_d = int(sz.get("remind_days") or 0)
        if rem_d <= 0:
            continue
        ref_iso = sz.get("last_reminded_at") or sz.get("updated_at")
        if not ref_iso:
            continue
        try:
            ref_dt = datetime.fromisoformat(ref_iso).date()
        except ValueError:
            continue
        if (today - ref_dt).days < rem_d:
            continue
        msg = (
            f"📏 <b>Пора обновить размеры: {html.escape(sz['profile'])}</b>\n\n"
            f"Прошло уже более {rem_d} дн. с прошлого замера — проверьте рост, стопу и размеры одежды/обуви."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="👕 Открыть размеры", callback_data="hinf:sizes"),
        ]])
        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, msg, reply_markup=kb)
        await mark_size_reminded(sz["profile"])


async def check_warranty_reminders(bot: Bot):
    """Раз в час (10:00–20:00) напоминает за 14 дней и в день окончания гарантии на технику."""
    import html
    from datetime import date
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from database import get_warranties, is_warranty_alert_sent, mark_warranty_alert_sent

    now = datetime.now()
    if not (10 <= now.hour <= 20):
        return

    today = now.date()
    items = await get_warranties(only_active=True)
    for w in items:
        try:
            exp = date.fromisoformat(w["expiry_date"])
        except ValueError:
            continue
        days_left = (exp - today).days
        if days_left == 0:
            stage = "d0"
            head = "🔴 <b>Сегодня истекает гарантия!</b>"
        elif 1 <= days_left <= 14:
            stage = "d14"
            head = f"🟠 <b>Через {days_left} дн. истекает гарантия</b>"
        else:
            continue

        akey = f"war:{w['id']}:{w['expiry_date']}:{stage}"
        if await is_warranty_alert_sent(akey):
            continue

        msg = (
            f"{head}\n\n"
            f"🧾 <b>{html.escape(w['title'])}</b>\n"
            f"• Действует до: <b>{exp.strftime('%d.%m.%Y')}</b>\n"
            "<i>Проверьте, всё ли работает исправно — пока есть возможность обратиться по гарантии.</i>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🧾 Карточка и чеки", callback_data=f"war:v:{w['id']}"),
        ]])
        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, msg, reply_markup=kb)
        await mark_warranty_alert_sent(akey)


async def check_credit_card_grace_reminders(bot: Bot):
    """Напоминает о скором окончании грейс-периода кредитных карт (за 5, 2 и 0 дней)."""
    from datetime import date as _d
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from config import ALLOWED_USER_IDS
    from database import get_credit_cards, is_payment_reminder_sent, mark_payment_reminder_sent

    cards = await get_credit_cards()
    today = _d.today()
    for c in cards:
        due_iso = c.get("grace_due_date")
        if not due_iso or float(c.get("spent") or 0) <= 0:
            continue
        try:
            due_d = _d.fromisoformat(due_iso)
        except Exception:
            continue
        days_left = (due_d - today).days
        if days_left not in (5, 2, 0, -1):
            continue
        rkey = f"grace:{c['id']}:{due_iso}:d{days_left}"
        if await is_payment_reminder_sent(rkey):
            continue

        g_amt = float(c.get("grace_amount") or 0) or float(c["spent"])
        amt_str = f"{int(round(g_amt)):,}".replace(",", " ")
        if days_left < 0:
            head = f"🚨 <b>Просрочен грейс-период по карте «{c['name']}»!</b>"
        elif days_left == 0:
            head = f"🔥 <b>Сегодня последний день грейса по карте «{c['name']}»!</b>"
        else:
            head = f"⏳ <b>Грейс-период по карте «{c['name']}» через {days_left} дн.</b>"

        text = (
            f"{head}\n\n"
            f"• Срок погашения: <b>{due_d.strftime('%d.%m.%Y')}</b>\n"
            f"• Сумма без процентов: <b>{amt_str} ₽</b>\n"
            f"• Общий долг карты: <b>{int(round(c['spent'])):,} ₽</b>".replace(",", " ")
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Погасить сейчас", callback_data=f"cc:repay:card:{c['id']}")]
        ])
        for uid in ALLOWED_USER_IDS:
            await send_safe(bot, uid, text, reply_markup=kb)
        await mark_payment_reminder_sent(rkey)
