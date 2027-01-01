import logging
import time
from collections import defaultdict, deque
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import ALLOWED_USER_IDS

MAX_EVENTS_PER_WINDOW = 20
WINDOW_SECONDS = 10.0
MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024


class SecurityMiddleware(BaseMiddleware):
    def __init__(self) -> None:
        self._hits: dict[int, deque[float]] = defaultdict(deque)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if not user:
            return None

        if user.id not in ALLOWED_USER_IDS:
            logging.warning("Blocked user_id=%s username=@%s", user.id, user.username or "-")
            if isinstance(event, CallbackQuery):
                try:
                    await event.answer("Доступ запрещён.", show_alert=True)
                except Exception:
                    pass
            return None

        now = time.monotonic()
        bucket = self._hits[user.id]
        while bucket and now - bucket[0] > WINDOW_SECONDS:
            bucket.popleft()
        if len(bucket) >= MAX_EVENTS_PER_WINDOW:
            if isinstance(event, CallbackQuery):
                try:
                    await event.answer("⏳ Слишком много нажатий, подождите пару секунд.", show_alert=False)
                except Exception:
                    pass
            elif isinstance(event, Message):
                await event.answer("⏳ Слишком много запросов подряд, подождите пару секунд.")
            return None
        bucket.append(now)

        if isinstance(event, Message):
            file_obj = event.document or event.voice or event.audio or event.video
            if not file_obj and event.photo:
                file_obj = event.photo[-1]
            fsize = getattr(file_obj, "file_size", 0) or 0
            if fsize > MAX_FILE_SIZE_BYTES:
                await event.answer(f"⚠️ Файл слишком большой ({fsize / 1048576:.1f} МБ). Лимит — 15 МБ.")
                return None

        return await handler(event, data)
