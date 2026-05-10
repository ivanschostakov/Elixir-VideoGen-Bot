from __future__ import annotations

import html

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from aiogram.fsm.context import FSMContext

from src.bot import enums as bot_enums
from src.bot.helpers.personage_images import saved_personage_photo_path, saved_personage_photo_paths
from src.bot.texts import user_texts
from src.database import get_session
from src.database.crud import get_personages_by_ids, list_personages

if TYPE_CHECKING:
    from aiogram.types.message import Message
    from src.database.models.personage import Personage

from src.bot.keyboards import user_keyboards
from src.bot.states import user_states
from src.database.schemas.personage import PersonageTextImportSchema


def current_state_key(current_state: str) -> str:
    return current_state.rsplit(":", maxsplit=1)[-1]


def clean_text(value: object) -> str:
    text = str(value or "").strip()
    return text if text else "Не указано"


def display_personage_value(field_name: str, value: object) -> str:
    cleaned = clean_text(value)
    if field_name == "age_marker": return bot_enums.AGE_MARKER_DISPLAY.get(cleaned, cleaned)
    return cleaned


def personage_draft_from_state(state_data: dict[str, Any]) -> dict[str, str]:
    raw_draft = state_data.get(bot_enums.PERSONAGE_DRAFT_KEY)
    if not isinstance(raw_draft, dict): return {}
    return {str(key): str(value) for key, value in raw_draft.items()}


def selected_personage_ids_from_state(state_data: dict[str, Any]) -> list[int]:
    raw_ids = state_data.get(bot_enums.SELECTED_PERSONAGE_IDS_KEY) or []
    if not isinstance(raw_ids, list): return []

    result: list[int] = []
    for value in raw_ids:
        try: personage_id = int(value)
        except (TypeError, ValueError): continue
        if personage_id not in result: result.append(personage_id)
    return result


def personage_photo_feedback_from_state(state_data: dict[str, Any]) -> list[str]:
    raw_feedback = state_data.get(bot_enums.PERSONAGE_PHOTO_EDIT_FEEDBACK_KEY) or []
    if not isinstance(raw_feedback, list): return []
    return [str(item).strip() for item in raw_feedback if str(item or "").strip()]


def clear_personage_photo_state(state_data: dict[str, Any]) -> dict[str, Any]:
    state_data[bot_enums.PERSONAGE_PHOTO_PROMPT_KEY] = ""
    state_data[bot_enums.PERSONAGE_PHOTO_PREVIEW_PATH_KEY] = ""
    state_data[bot_enums.PERSONAGE_PHOTO_EDIT_FEEDBACK_KEY] = []
    return state_data


def personage_to_payload(personage: Personage) -> dict[str, object]:
    emotion_photo_paths = saved_personage_photo_paths(personage.id)
    return {
        "id": personage.id,
        "name": personage.name,
        "role": personage.role,
        "appearance": personage.appearance,
        "clothing": personage.clothing,
        "age_marker": personage.age_marker,
        "personality": personage.personality,
        "voice_style": personage.voice_style,
        "backstory": personage.backstory,
        "motivation": personage.motivation,
        "habits": personage.habits,
        "signature_gestures": personage.signature_gestures,
        "props": personage.props,
        "relationships": personage.relationships,
        "boundaries": personage.boundaries,
        "photo_path": emotion_photo_paths.get("neutral") or saved_personage_photo_path(personage.id, "neutral"),
        "emotion_photo_paths": emotion_photo_paths,
    }


def _personage_emotion_photo_summary(personage: Mapping[str, object]) -> str:
    raw_paths = personage.get("emotion_photo_paths")
    if not isinstance(raw_paths, Mapping) or not raw_paths: return ""

    emotion_ids = [str(key).strip() for key in raw_paths.keys() if str(key).strip()]
    ordered_ids = []
    if "neutral" in emotion_ids: ordered_ids.append("neutral")
    ordered_ids.extend(sorted(emotion_id for emotion_id in emotion_ids if emotion_id != "neutral"))

    labels = [bot_enums.PERSONAGE_EMOTION_LABELS.get(emotion_id, emotion_id.replace("_", " ").capitalize()) for emotion_id in ordered_ids]
    return ", ".join(html.escape(label) for label in labels)


def personage_card_text(personage: Mapping[str, object]) -> str:
    lines = ["<b>Карточка персонажа</b>"]
    if personage.get("id") is not None: lines.append(f"<b>ID:</b> <code>{html.escape(str(personage.get('id')))}</code>")
    for field_name in bot_enums.PERSONAGE_FIELD_ORDER: lines.append(f"<b>{bot_enums.PERSONAGE_FIELD_LABELS[field_name]}:</b> {html.escape(display_personage_value(field_name, personage.get(field_name)))}")
    emotion_summary = _personage_emotion_photo_summary(personage)
    if emotion_summary: lines.append(f"<b>Фото-эмоции:</b> {emotion_summary}")
    elif personage.get("photo_path"): lines.append("<b>Фото:</b> сохранено")
    return "\n".join(lines)


def personage_preview_text(draft: Mapping[str, object]) -> str: return f"<b>Проверьте карточку персонажа</b>\n\n{personage_card_text(draft)}"
def personage_review_text(draft: Mapping[str, object]) -> str: return f"{personage_preview_text(draft)}\n\nЕсли карточка готова, я сразу сгенерирую базовое фото персонажа через <b>GPT</b>. Если нужно что-то поправить в самой карточке, нажмите <b>Внести правки</b>."
def personage_photo_caption(draft: Mapping[str, object], *, feedback_count: int = 0) -> str:
    feedback_line = f"\n<b>Правок применено:</b> {feedback_count}" if feedback_count else ""
    return (
        f"<b>Фото персонажа</b>\n"
        f"<b>Имя:</b> {html.escape(clean_text(draft.get('name')))}\n"
        f"<b>Роль:</b> {html.escape(clean_text(draft.get('role')))}"
        f"{feedback_line}\n\n"
        "Если фото подходит, нажмите <b>Сохранить фото</b>. Можно также перегенерировать результат или внести правки."
    )


def personage_import_instructions() -> str:
    return (
        "Ты извлекаешь карточку персонажа из пользовательского текста и возвращаешь JSON строго по схеме. "
        "Не добавляй markdown, пояснения или лишние поля. "
        "Если пользователь описал персонажа неполно, делай краткие и безопасные предположения, не противоречащие тексту. "
        "age_marker выбирай только из точных значений: 'Adult 18-25', 'Adult 26-40', 'Adult 40+'. "
        "Персонаж должен оставаться взрослым fictional character. "
        "Избегай несовершеннолетних, знаменитостей, брендов, сексуализированного или violent framing."
    )


def personage_import_source_text(source_text: str) -> str: return f"Преобразуй это описание персонажа в структурированную карточку.\n\nUSER_PERSONAGE_DESCRIPTION:\n{source_text.strip()}"
def personage_edit_source_text(draft: Mapping[str, object], feedback: str) -> str:
    lines = ["Обнови структурированную карточку персонажа по правкам пользователя.", "", "CURRENT_PERSONAGE_CARD:"]
    for field_name in bot_enums.PERSONAGE_FIELD_ORDER: lines.append(f"{field_name}: {clean_text(draft.get(field_name))}")
    lines.extend(["", "USER_EDITS:", feedback.strip()])
    return "\n".join(lines)


def screen_personage_selection_text(personages: list[Personage], selected_ids: list[int]) -> str:
    selected_names = [personage.name for personage in personages if personage.id in selected_ids]
    summary = ", ".join(html.escape(name) for name in selected_names)
    summary = summary if summary else "никого"

    if not personages: return f"{user_texts.screen_personage_selection_intro}\n\nВ общей библиотеке пока нет сохранённых карточек.\nМожно создать нового персонажа сейчас или пропустить этот шаг.\n\n<b>Сейчас выбрано:</b> {summary}"
    return f"{user_texts.screen_personage_selection_intro}\n\n<b>Сейчас выбрано:</b> {summary}\nНажмите на имя персонажа, чтобы включить или выключить его. У выбранных появится маркер."


async def render_personages_library(message: Message, user_id: int):
    async with get_session() as session:
        personages = await list_personages(session, user_id)
    text = user_texts.personages_menu_intro if personages else user_texts.personages_menu_empty
    return await message.edit_text(text, reply_markup=user_keyboards.personages_menu(personages))


async def render_screen_personage_selection(message: Message, state: FSMContext, *, edit: bool = True):
    state_data = await state.get_data()
    selected_ids = selected_personage_ids_from_state(state_data)
    async with get_session() as session:
        personages = await list_personages(session, message.chat.id)
    responder = message.edit_text if edit else message.answer
    return await responder(screen_personage_selection_text(personages, selected_ids), reply_markup=user_keyboards.script_personage_selection_menu(personages, set(selected_ids)))


async def start_personage_creation(state: FSMContext, *, return_context: str):
    state_data = await state.get_data()
    if return_context == bot_enums.PERSONAGE_RETURN_CONTEXT_LIBRARY: state_data = {}
    state_data[bot_enums.PERSONAGE_RETURN_CONTEXT_KEY] = return_context
    state_data[bot_enums.PERSONAGE_CREATION_MODE_KEY] = ""
    state_data[bot_enums.PERSONAGE_DRAFT_KEY] = {}
    state_data = clear_personage_photo_state(state_data)
    await state.set_data(state_data)
    await state.set_state(user_states.CreatePersonageForm.method)


async def render_personage_creation_method(message: Message, *, edit: bool = True):
    responder = message.edit_text if edit else message.answer
    return await responder(bot_enums.CreatePersonageForm.method, reply_markup=user_keyboards.personage_creation_method_menu)


async def advance_to_screen_characters(message: Message, state: FSMContext, *, clear_selection: bool = False):
    state_data = await state.get_data()
    selected_ids = [] if clear_selection else selected_personage_ids_from_state(state_data)
    async with get_session() as session:
        selected_personages = await get_personages_by_ids(session, message.chat.id, selected_ids)
    state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = selected_ids
    state_data[bot_enums.SELECTED_PERSONAGES_KEY] = [personage_to_payload(personage) for personage in selected_personages]
    await state.set_data(state_data)
    await state.set_state(user_states.CreateScreenForm.characters)
    return await message.edit_text(bot_enums.CreateScreenForm.characters, reply_markup=user_keyboards.main_menu)
