from __future__ import annotations

import html

from typing import TYPE_CHECKING

from aiogram.types import BufferedInputFile

from config import UFA_TZ, DATETIME_FORMAT
from src.bot.keyboards import user_keyboards
from src.bot.texts import user_texts
from src.database import get_session
from src.database.crud import list_screens

if TYPE_CHECKING:
    from aiogram.types import Message
    from src.database.models import Screen


def _screen_created_label(screen: Screen) -> str:
    created_at = screen.created_at.astimezone(UFA_TZ) if screen.created_at.tzinfo else screen.created_at
    return created_at.strftime(DATETIME_FORMAT)


def screen_card_text(screen: Screen) -> str:
    script_text = (screen.script or "").strip()
    preview = script_text[:1200].strip()
    if script_text and len(script_text) > len(preview): preview = f"{preview}\n..."
    preview = html.escape(preview) if preview else "Сценарий не сохранён."
    return (
        "<b>Сохранённый сценарий</b>\n\n"
        f"<b>Создан:</b> {_screen_created_label(screen)}\n"
        f"<b>Тема:</b> {html.escape(screen.topic)}\n"
        f"<b>Формат:</b> {html.escape(screen.format)}\n"
        f"<b>Длительность:</b> {html.escape(screen.duration)}\n"
        f"<b>Настроение:</b> {html.escape(screen.mood)}\n"
        f"<b>Что показать:</b> {html.escape(screen.must_include)}\n"
        f"<b>Чего избегать:</b> {html.escape(screen.must_avoid)}\n"
        f"<b>Доп. детали по персонажам:</b> {html.escape(screen.characters)}\n"
        f"<b>Локация:</b> {html.escape(screen.location)}\n"
        f"<b>Финальный эффект:</b> {html.escape(screen.final_effect)}\n\n"
        f"<b>Превью сценария:</b>\n<code>{preview}</code>"
    )


async def render_screens_library(message: Message, user_id: int, *, edit: bool = True):
    async with get_session() as session:
        screens = await list_screens(session, user_id)
    responder = message.edit_text if edit else message.answer
    text = user_texts.screens_menu_intro if screens else user_texts.screens_menu_empty
    return await responder(text, reply_markup=user_keyboards.screens_library_menu(screens))


async def render_video_screens_library(message: Message, user_id: int, *, edit: bool = True):
    async with get_session() as session:
        screens = await list_screens(session, user_id)
    responder = message.edit_text if edit else message.answer
    return await responder(user_texts.video_saved_script_intro if screens else user_texts.video_saved_script_empty, reply_markup=user_keyboards.video_saved_screens_menu(screens))


async def send_screen_script_file(message: Message, screen: Screen):
    script_text = (screen.script or "").strip()
    if not script_text: return await message.answer("У этого сценария нет сохранённого текста для скачивания.")
    filename = f"screen_{screen.id}.txt"
    return await message.answer_document(BufferedInputFile(script_text.encode("utf-8"), filename=filename), caption="Сохранённый сценарий", parse_mode=None)
