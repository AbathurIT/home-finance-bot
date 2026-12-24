import logging
from aiogram import Bot
from config import USERS, get_partners


async def notify_partner(bot: Bot, sender_id: int, text: str):
    partners = get_partners(sender_id)
    if not partners:
        return
    sender_name = USERS.get(sender_id, "Участник")
    full_text = f"🔔 <b>Новая запись от: {sender_name}</b>\n\n{text}"
    for partner_id in partners:
        try:
            await bot.send_message(
                chat_id=partner_id,
                text=full_text,
                parse_mode="HTML",
            )
        except Exception as e:
            logging.warning(f"Не удалось отправить уведомление участнику ({partner_id}): {e}")
