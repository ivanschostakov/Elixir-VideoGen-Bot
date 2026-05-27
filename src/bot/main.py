import asyncio
import logging

from config import TELEGRAM_BOT_TOKEN

logger = logging.getLogger(__name__)

async def run_bot():
    from aiogram.client.bot import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums.parse_mode import ParseMode
    from aiogram.dispatcher.dispatcher import Dispatcher
    from aiogram.fsm.storage.memory import MemoryStorage

    from src.bot.helpers.retention import production_retention_loop
    from src.bot.handlers import user_router

    logger.info("Loading Telegram bot components")
    bot = Bot(TELEGRAM_BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.include_router(user_router)
    retention_task = asyncio.create_task(production_retention_loop())
    logger.info("Starting Telegram bot polling")
    try:
        await bot.delete_webhook(False)
        await dispatcher.start_polling(bot)
    finally:
        logger.info("Telegram bot polling stopped")
        retention_task.cancel()
        await asyncio.gather(retention_task, return_exceptions=True)
        await bot.session.close()
