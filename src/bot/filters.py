from aiogram.enums.chat_type import ChatType
from aiogram.types.callback_query import CallbackQuery
from aiogram.types.message import Message

from config import ADMIN_TG_IDS


async def user_filter(obj: CallbackQuery | Message):
    message = obj if isinstance(obj, Message) else obj.message
    return bool(message.chat.type == ChatType.PRIVATE and message.chat.id in ADMIN_TG_IDS)
