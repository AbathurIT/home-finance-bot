import asyncio
import html
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import Message

SPINNER_FRAMES = ("◐", "◓", "◑", "◒")


def _bar(pct: int, length: int = 10) -> str:
    filled = max(0, min(length, round((pct / 100.0) * length)))
    return "▓" * filled + "░" * (length - filled)


class LiveLoader:
    """Асинхронный контекстный менеджер живой загрузки для Telegram (ChatAction + прогресс-бар).

    Пример:
        async with LiveLoader(message, "Собираю сводку дня", ["Google Таблицы", "Календарь", "Задачи"]) as ldr:
            text = await build_data()
            await ldr.finish(text, reply_markup=kb)
    """

    def __init__(
        self,
        target_message: Message,
        title: str = "Загружаю данные",
        steps: list[str] | None = None,
        action: ChatAction = ChatAction.TYPING,
        edit_existing: bool = False,
        interval: float = 0.9,
    ):
        self._target = target_message
        self._bot = target_message.bot
        self._chat_id = target_message.chat.id
        self._title = title
        self._steps = steps or ["Подключаюсь…", "Загружаю данные…", "Формирую ответ…"]
        self._action = action
        self._edit_existing = edit_existing
        self._interval = max(0.6, float(interval))

        self.msg: Message | None = None
        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()
        self._finished = False

    def _render_frame(self, tick: int) -> str:
        spinner = SPINNER_FRAMES[tick % len(SPINNER_FRAMES)]
        # Плавно идём от 15% до 92%, пока реальная задача не завершится
        pct = min(92, 15 + tick * 18)
        step_idx = min(tick, len(self._steps) - 1)
        step_lbl = html.escape(self._steps[step_idx])
        title_esc = html.escape(self._title)
        return (
            f"{spinner} <b>{title_esc}…</b>\n"
            f"<code>{_bar(pct)}</code> <b>{pct}%</b>\n"
            f"<i>{step_lbl}</i>"
        )

    async def _send_action(self):
        try:
            await self._bot.send_chat_action(chat_id=self._chat_id, action=self._action)
        except Exception:
            pass

    async def _animate_loop(self):
        tick = 1
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._interval)
                break
            except asyncio.TimeoutError:
                pass

            if self._stop_event.is_set() or not self.msg:
                break

            if tick % 3 == 0:
                await self._send_action()

            try:
                await self.msg.edit_text(self._render_frame(tick), parse_mode="HTML")
            except TelegramRetryAfter as e:
                await asyncio.sleep(min(float(e.retry_after), 5.0))
            except TelegramBadRequest:
                pass
            except Exception:
                break
            tick += 1

    async def __aenter__(self) -> "LiveLoader":
        await self._send_action()
        initial_text = self._render_frame(0)
        if self._edit_existing:
            try:
                await self._target.edit_text(initial_text, parse_mode="HTML")
                self.msg = self._target
            except Exception:
                self.msg = await self._target.answer(initial_text, parse_mode="HTML")
        else:
            self.msg = await self._target.answer(initial_text, parse_mode="HTML")

        self._task = asyncio.create_task(self._animate_loop())
        return self

    async def _stop_animation(self):
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def finish(self, text: str, reply_markup=None, parse_mode: str = "HTML"):
        """Останавливает анимацию и заменяет сообщение загрузки финальным текстом."""
        await self._stop_animation()
        self._finished = True
        if self.msg:
            try:
                await self.msg.edit_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
                return
            except TelegramBadRequest:
                pass
            except Exception:
                pass
        await self._target.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)

    async def delete(self):
        """Останавливает анимацию и удаляет временное сообщение (удобно перед отправкой фото/файла)."""
        await self._stop_animation()
        self._finished = True
        if self.msg and not self._edit_existing:
            try:
                await self.msg.delete()
            except Exception:
                pass

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self._stop_animation()
        if exc_type is not None and not self._finished and self.msg:
            try:
                await self.msg.edit_text("⚠️ Произошла ошибка при загрузке данных. Попробуйте ещё раз.")
            except Exception:
                pass
        return False
