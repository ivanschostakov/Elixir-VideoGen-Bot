import html
import logging

from pathlib import Path

from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, InputMediaPhoto, Message

from src.bot import enums as bot_enums
from src.bot.helpers.actions import run_with_action
from src.bot.helpers.personages import clear_personage_photo_state, personage_draft_from_state, personage_photo_caption, personage_photo_feedback_from_state, personage_to_payload, render_screen_personage_selection, selected_personage_ids_from_state
from src.bot.helpers.veo import clip_preview, veo_reference_images_from_state
from src.bot.keyboards import user_keyboards
from src.bot.states import user_states
from src.bot.texts import user_texts
from src.database import get_session
from src.database.crud import create_personage, get_personages_by_ids, list_personages
from src.flow.run_schemas import VeoReferenceType

logger = logging.getLogger(__name__)


async def _send_or_edit_personage_photo_message(message: Message, *, image_bytes: bytes, caption: str, replace_existing: bool):
    photo = BufferedInputFile(image_bytes, filename="personage_preview.png")
    if replace_existing and message.photo: return await message.edit_media(media=InputMediaPhoto(media=photo, caption=caption), reply_markup=user_keyboards.personage_photo_review_menu)
    return await message.answer_photo(photo=photo, caption=caption, reply_markup=user_keyboards.personage_photo_review_menu)


async def _generate_personage_photo_preview(message: Message, state: FSMContext, *, replace_existing: bool, new_feedback: str | None = None):
    from src.bot.helpers.personage_images import generate_personage_photo, write_preview_photo

    state_data = await state.get_data()
    draft = personage_draft_from_state(state_data)
    if any(not draft.get(field_name) for field_name in bot_enums.PERSONAGE_FIELD_ORDER):
        await state.set_state(user_states.CreatePersonageForm.name)
        return await message.answer("Карточка заполнена не полностью. Давайте начнём заново с первого шага.")

    feedback_history = personage_photo_feedback_from_state(state_data)
    feedback_for_generation = feedback_history
    base_image_path_raw = ""
    if new_feedback and new_feedback.strip():
        feedback_for_generation = [*feedback_history, new_feedback.strip()]
        base_image_path_raw = str(state_data.get(bot_enums.PERSONAGE_PHOTO_PREVIEW_PATH_KEY) or "").strip()

    preview_source = Path(base_image_path_raw) if base_image_path_raw else None
    image_bytes, prompt = await run_with_action(message, generate_personage_photo(bot_enums.CHATGPT_PROVIDER, draft, edit_feedback=feedback_for_generation, base_image_path=preview_source), "upload_photo")
    preview_path = await write_preview_photo(message.chat.id, image_bytes)
    state_data[bot_enums.PERSONAGE_PHOTO_PROMPT_KEY] = prompt
    state_data[bot_enums.PERSONAGE_PHOTO_PREVIEW_PATH_KEY] = str(preview_path)
    state_data[bot_enums.PERSONAGE_PHOTO_EDIT_FEEDBACK_KEY] = feedback_for_generation
    await state.set_data(state_data)
    await state.set_state(user_states.CreatePersonageForm.photo_review)
    return await _send_or_edit_personage_photo_message(message, image_bytes=image_bytes, caption=personage_photo_caption(draft, feedback_count=len(feedback_for_generation)), replace_existing=replace_existing)


async def _approve_personage_with_photo(message: Message, state: FSMContext):
    from src.bot.helpers.personage_images import save_personage_photo_set

    state_data = await state.get_data()
    draft = personage_draft_from_state(state_data)
    preview_path_raw = str(state_data.get(bot_enums.PERSONAGE_PHOTO_PREVIEW_PATH_KEY) or "").strip()
    preview_path = Path(preview_path_raw) if preview_path_raw else None
    if any(not draft.get(field_name) for field_name in bot_enums.PERSONAGE_FIELD_ORDER):
        await state.set_state(user_states.CreatePersonageForm.name)
        return await message.answer("Карточка заполнена не полностью. Давайте начнём заново с первого шага.")
    if preview_path is None or not preview_path.exists():
        await state.set_state(user_states.CreatePersonageForm.review)
        return await message.answer("Сначала сгенерируйте и выберите фото персонажа.", reply_markup=user_keyboards.personage_preview_menu)

    image_bytes = preview_path.read_bytes()
    if not image_bytes: return await message.answer("Фото персонажа оказалось пустым. Перегенерируйте его, пожалуйста.")

    async with get_session() as session:
        personage = await create_personage(session, message.chat.id, draft)
    saved_photo_paths = await run_with_action(message, save_personage_photo_set(personage.id, draft, image_bytes), "upload_photo")
    variant_note = "" if len(saved_photo_paths) <= 1 else f"\nПодготовлено фото-вариантов по эмоциям: {len(saved_photo_paths)}."

    return_context = str(state_data.get(bot_enums.PERSONAGE_RETURN_CONTEXT_KEY) or bot_enums.PERSONAGE_RETURN_CONTEXT_LIBRARY)
    if return_context == bot_enums.PERSONAGE_RETURN_CONTEXT_SCRIPT:
        selected_ids = selected_personage_ids_from_state(state_data)
        if personage.id not in selected_ids: selected_ids.append(personage.id)
        state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = selected_ids
        state_data[bot_enums.PERSONAGE_DRAFT_KEY] = {}
        state_data[bot_enums.PERSONAGE_RETURN_CONTEXT_KEY] = bot_enums.PERSONAGE_RETURN_CONTEXT_SCRIPT
        state_data = clear_personage_photo_state(state_data)
        await state.set_data(state_data)
        await state.set_state(user_states.CreateScreenForm.personage_selection)
        await message.answer(f"Персонаж сохранён и автоматически выбран для сценария.{variant_note}")
        return await render_screen_personage_selection(message, state, edit=False)

    if return_context == bot_enums.PERSONAGE_RETURN_CONTEXT_VIDEO_PRODUCTION:
        selected_ids = selected_personage_ids_from_state(state_data)
        if personage.id not in selected_ids:
            selected_ids.append(personage.id)
        state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = selected_ids
        state_data[bot_enums.PERSONAGE_DRAFT_KEY] = {}
        state_data[bot_enums.PERSONAGE_RETURN_CONTEXT_KEY] = bot_enums.PERSONAGE_RETURN_CONTEXT_VIDEO_PRODUCTION
        state_data = clear_personage_photo_state(state_data)
        await state.set_data(state_data)
        await state.set_state(user_states.CreateVideoForm.personage_selection)
        await message.answer(f"Персонаж сохранён и автоматически добавлен в подборку видео.{variant_note}")
        return await _render_video_personage_selection(message, state, edit=False)

    if return_context == bot_enums.PERSONAGE_RETURN_CONTEXT_VIDEO_VEO:
        selected_ids = selected_personage_ids_from_state(state_data)
        if personage.id not in selected_ids: selected_ids.append(personage.id)
        state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = selected_ids
        state_data[bot_enums.PERSONAGE_DRAFT_KEY] = {}
        state_data[bot_enums.PERSONAGE_RETURN_CONTEXT_KEY] = bot_enums.PERSONAGE_RETURN_CONTEXT_VIDEO_VEO
        state_data = clear_personage_photo_state(state_data)
        await state.set_data(state_data)
        await state.set_state(user_states.CreateVideoForm.personage_selection)
        await message.answer(f"Персонаж сохранён и автоматически добавлен в Veo-подборку.{variant_note}")
        return await _render_video_personage_selection(message, state, edit=False)

    await state.clear()
    async with get_session() as session:
        personages = await list_personages(session, message.chat.id)
    return await message.answer(f"Персонаж сохранён.{variant_note}\n\n" + user_texts.personages_menu_intro, reply_markup=user_keyboards.personages_menu(personages))


def _video_script_status_text(state_data: dict) -> str:
    return user_texts.video_root_intro


async def _render_video_script_upload_step(message: Message, state: FSMContext, *, edit: bool = True, note: str | None = None):
    await state.set_state(user_states.CreateVideoForm.script_upload)
    responder = message.edit_text if edit else message.answer
    prefix = f"{note}\n\n" if note else ""
    return await responder(prefix + bot_enums.CreateVideoForm.script_upload.value, reply_markup=user_keyboards.main_menu)


async def _render_video_personage_selection(message: Message, state: FSMContext, *, edit: bool = True, note: str | None = None):
    state_data = await state.get_data()
    selected_ids = selected_personage_ids_from_state(state_data)
    async with get_session() as session:
        personages = await list_personages(session, message.chat.id)
    responder = message.edit_text if edit else message.answer
    selected_names = [personage.name for personage in personages if personage.id in selected_ids]
    summary = ", ".join(html.escape(name) for name in selected_names) if selected_names else "никого"
    prefix = f"{note}\n\n" if note else ""
    text = prefix + (
        "Выберите <b>сохранённых персонажей</b> для видео.\n"
        "Для Veo можно выбрать несколько персонажей или пропустить шаг.\n\n"
        f"<b>Сейчас выбрано:</b> {summary}"
    )
    if not personages: text += "\n\nВ общей библиотеке пока нет сохранённых персонажей."
    return await responder(text, reply_markup=user_keyboards.script_personage_selection_menu(personages, set(selected_ids), prefix="videos:personages"))


async def _sync_video_selected_personages(message: Message, state: FSMContext) -> dict:
    state_data = await state.get_data()
    selected_ids = selected_personage_ids_from_state(state_data)
    async with get_session() as session:
        selected_personages = await get_personages_by_ids(session, message.chat.id, selected_ids)
    state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = selected_ids
    state_data[bot_enums.SELECTED_PERSONAGES_KEY] = [personage_to_payload(personage) for personage in selected_personages]
    await state.set_data(state_data)
    return state_data


def _video_reference_status_text(state_data: dict) -> str:
    reference_images = veo_reference_images_from_state(state_data)
    asset_count = sum(1 for item in reference_images if item.reference_type is VeoReferenceType.ASSET)
    style_count = sum(1 for item in reference_images if item.reference_type is VeoReferenceType.STYLE)
    lines = [bot_enums.CreateVideoForm.references.value, "", f"Сейчас добавлено: {len(reference_images)} фото.", f"Предметных референсов: {asset_count}.", f"Стилевых референсов: {style_count}."]
    if reference_images:
        lines.append("")
        lines.append("Последние добавленные референсы:")
        for reference in reference_images[-3:]:
            kind = "Стилевой" if reference.reference_type is VeoReferenceType.STYLE else "Визуальный"
            lines.append(f"• {kind}: {html.escape(clip_preview(reference.instruction, limit=110))}")
    return "\n".join(lines)


async def _render_video_references_step(message: Message, state: FSMContext, *, edit: bool = True, note: str | None = None):
    await state.set_state(user_states.CreateVideoForm.references)
    responder = message.edit_text if edit else message.answer
    prefix = f"{note}\n\n" if note else ""
    return await responder(prefix + _video_reference_status_text(await state.get_data()), reply_markup=user_keyboards.video_references_menu)


async def _render_video_generation_mode_step(message: Message, state: FSMContext, *, edit: bool = True, note: str | None = None):
    state_data = await _sync_video_selected_personages(message, state)
    reference_images = veo_reference_images_from_state(state_data)
    selected_names = [str(item.get("name") or "").strip() for item in state_data.get(bot_enums.SELECTED_PERSONAGES_KEY) or [] if str(item.get("name") or "").strip()]
    generation_mode = str(state_data.get("veo_generation_mode") or "").strip()
    script_name = str(state_data.get(bot_enums.VIDEO_SCRIPT_FILENAME_KEY) or "").strip()
    lines = [
        bot_enums.CreateVideoForm.generation_mode.value,
        "",
        f"Сценарий: {html.escape(script_name) if script_name else ('загружен' if (state_data.get('veo_script_text') or '').strip() else 'не загружен')}.",
        f"Фото-референсы: {len(reference_images)}.",
        f"Персонажи: {', '.join(html.escape(name) for name in selected_names) if selected_names else 'не выбраны'}.",
        f"Текущий способ сборки: {bot_enums.VIDEO_GENERATION_MODE_LABELS.get(generation_mode, 'не выбран')}.",
    ]
    await state.set_state(user_states.CreateVideoForm.generation_mode)
    responder = message.edit_text if edit else message.answer
    prefix = f"{note}\n\n" if note else ""
    return await responder(prefix + "\n".join(lines), reply_markup=user_keyboards.video_generation_mode_menu(generation_mode or None))


async def _safe_delete_message(message: Message):
    try: await message.delete()
    except TelegramBadRequest: pass
