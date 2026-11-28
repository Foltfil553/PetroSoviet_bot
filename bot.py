"""Точка входа: инициализация, проверка чатов, polling."""
from __future__ import annotations

import asyncio
import logging
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.types import ErrorEvent
from utils import format_exception, log_event
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import (
    ADMIN_LOG_CHAT_ID, BOT_TOKEN,
    MODERATORS_CHAT_ID, ORGANIZERS_CHAT_ID,
    PHOTOGRAPHER_CHAT_ID, PROXY_URL,
)
from database import init_db
from handlers import admin, moderators, photographer, user
from utils import log_event

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(
            "bot.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8",
        ),
    ],
)
logger = logging.getLogger(__name__)


async def check_chats(bot: Bot) -> None:
    lines = ["Проверка доступа к чатам:"]
    for name, cid in [
        ("photographer", PHOTOGRAPHER_CHAT_ID),
        ("moderators", MODERATORS_CHAT_ID),
        ("organizers", ORGANIZERS_CHAT_ID),
        ("logs", ADMIN_LOG_CHAT_ID),
    ]:
        try:
            chat = await bot.get_chat(cid)
            title = getattr(chat, "title", None) or str(cid)
            lines.append(f"✅ {name}: {title}")
        except Exception as e:
            lines.append(f"❌ {name} ({cid}): {format_exception(e)}")
    text = "\n".join(lines)
    print(text)
    logger.info(text)
    try:
        await bot.send_message(ADMIN_LOG_CHAT_ID, text)
    except Exception as e:
        logger.error(
            f"Не удалось отправить check_chats в чат логов: "
            f"{format_exception(e)}"
        )


async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN не задан в .env")

    if PROXY_URL:
        logger.info(f"Использую прокси: {PROXY_URL}")
        session = AiohttpSession(proxy=PROXY_URL)
        bot = Bot(
            BOT_TOKEN,
            session=session,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
    else:
        bot = Bot(
            BOT_TOKEN,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )

    dp = Dispatcher(storage=MemoryStorage())

    await init_db()

    dp.include_router(admin.router)
    dp.include_router(photographer.router)
    dp.include_router(moderators.router)
    dp.include_router(user.router)

    @dp.error()
    async def on_error(event: ErrorEvent, bot: Bot) -> bool:
        exc = event.exception
        update = event.update
        kind = "unknown"
        if update.message is not None:
            kind = "message"
        elif update.callback_query is not None:
            kind = "callback"
        elif update.edited_message is not None:
            kind = "edited_message"

        logger.exception(
            f"Unhandled exception in {kind}: {format_exception(exc)}"
        )
        try:
            await log_event(bot, f"#error global ({kind})", exc=exc)
        except Exception as inner:
            logger.error(
                f"Не удалось сообщить о глобальной ошибке: "
                f"{format_exception(inner)}"
            )
        return True


    await check_chats(bot)
    print("Бот запущен. Polling…")
    logger.info("Бот запущен. Polling…")

    try:
        await dp.start_polling(
            bot, allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())