import asyncio
import logging


async def main() -> None:
    from config import validate_runtime_config

    validate_runtime_config()
    logging.getLogger(__name__).info("Importing Telegram bot runtime")
    from src.bot.main import run_bot

    await run_bot()


if __name__ == "__main__":
    from logger import setup_logging

    setup_logging()

    logging.getLogger(__name__).info("Bootstrapping application")
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
