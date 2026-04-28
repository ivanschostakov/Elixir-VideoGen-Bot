import asyncio
import random
from typing import Awaitable, Literal, TypeVar

from aiogram.types.message import Message

ChatAction = Literal[
    "typing",
    "upload_photo",
    "record_video",
    "upload_video",
    "record_voice",
    "upload_voice",
    "upload_document",
    "choose_sticker",
    "find_location",
    "record_video_note",
    "upload_video_note",
]

R = TypeVar("R")


async def _chat_action_loop(message: Message, action: ChatAction) -> None:
    try:
        while True:
            try: await message.bot.send_chat_action(message.chat.id, action)
            except Exception: pass
            await asyncio.sleep(random.uniform(3, 5))
    except asyncio.CancelledError:
        return


async def run_with_action(message: Message, awaitable: Awaitable[R], action: ChatAction = "typing") -> R:
    task = asyncio.create_task(_chat_action_loop(message, action))
    try: return await awaitable
    finally:
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass
