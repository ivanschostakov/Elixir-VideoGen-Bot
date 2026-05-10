import html
import logging

from aiogram.dispatcher.router import Router
from aiogram.filters import CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.magic_filter import MagicFilter

from src.bot import enums as bot_enums
from src.bot.filters import user_filter
from src.bot.handlers.helpers import _approve_personage_with_photo, _generate_personage_photo_preview, _render_video_generation_mode_step, _render_video_personage_selection, _render_video_references_step, _render_video_script_upload_step, _safe_delete_message, _sync_video_selected_personages
from src.bot.helpers.actions import run_with_action
from src.bot.helpers.personages import PersonageTextImportSchema, advance_to_screen_characters, clear_personage_photo_state, current_state_key, personage_card_text, personage_draft_from_state, personage_edit_source_text, personage_import_instructions, personage_import_source_text, personage_review_text, personage_to_payload, render_personage_creation_method, render_personages_library, render_screen_personage_selection, selected_personage_ids_from_state, start_personage_creation
from src.bot.helpers.production_flow import approve_final_video, create_run_from_state, load_brief_into_state, new_production_state, producer_for, render_video_history, render_video_history_brief, render_video_root, save_uploaded_script_brief, send_final_video_from_history
from src.bot.helpers.script_prompt import build_script_prompt
from src.bot.helpers.screens import render_screens_library, screen_card_text, send_screen_script_file
from src.bot.helpers.veo import clip_preview, parse_veo_reference_caption, veo_reference_images_from_state
from src.bot.helpers.veo_flow import approve_veo_shot_and_continue, continue_unfinished_veo_run, downgrade_veo_current_scene, rebuild_veo_current_scene, retry_veo_current_shot, skip_veo_shot_and_continue
from src.bot.keyboards import user_keyboards
from src.bot.states import user_states
from src.bot.texts import user_texts
from src.database import get_session
from src.database.crud import create_screen, get_latest_resumable_production_run, get_personage, get_production_brief, get_screen
from src.flow.run_schemas import SceneRun, VeoReferenceImageInput, VeoReferenceType, VeoRenderPlan
from src.screenwriter import screenwriter

logger = logging.getLogger(__name__)
F = MagicFilter()

user_router = Router(name="user")
user_router.message.filter(user_filter)
user_router.callback_query.filter(user_filter)

def _screen_payload_from_state(state_data: dict[str, object], *, script_text: str, conversation_id: str | None) -> dict[str, str | None]:
    return {
        "conversation_id": conversation_id,
        "topic": str(state_data.get("topic") or ""),
        "format": str(state_data.get("format") or ""),
        "duration": str(state_data.get("duration") or ""),
        "mood": str(state_data.get("mood") or ""),
        "must_include": str(state_data.get("must_include") or ""),
        "must_avoid": str(state_data.get("must_avoid") or ""),
        "characters": str(state_data.get("characters") or ""),
        "character_lines": "",
        "location": str(state_data.get("location") or ""),
        "references": "",
        "final_effect": str(state_data.get("final_effect") or ""),
        "script": script_text,
    }

@user_router.message(CommandStart())
async def handle_user_start(message: Message, state: FSMContext):
    try:
        async with get_session() as session:
            resumable_run = await get_latest_resumable_production_run(session, message.chat.id)
    except Exception:
        logger.exception("Failed to check resumable productions for chat_id=%s", message.chat.id)
        resumable_run = None
    if resumable_run is not None:
        await message.answer(
            "Нашёл незавершённый video production без финального файла.\n\n"
            "Можно продолжить с сохранённой сцены или начать новое видео.",
            reply_markup=user_keyboards.video_resume_menu(resumable_run.id),
        )
        await _safe_delete_message(message)
        return None

    await message.answer(user_texts.greeting, reply_markup=user_keyboards.user_menu())
    await state.clear()
    await _safe_delete_message(message)


@user_router.message(user_states.CreateVideoForm.references, F.photo)
async def handle_video_reference_photo(message: Message, state: FSMContext):
    if not message.photo: return await message.answer("Пришлите фото-референс как изображение, а не как документ.", reply_markup=user_keyboards.video_references_menu)

    reference_type, instruction = parse_veo_reference_caption(message.caption)
    if not instruction:
        return await message.answer(
            "Добавьте к фото подпись с инструкцией, как использовать это изображение.\n"
            "Пример: <code>сделай главного героя в этой одежде</code>\n"
            "Опционально можно начать подпись с <code>style:</code> или <code>стиль:</code> для стилевого референса.",
            reply_markup=user_keyboards.video_references_menu,
        )

    downloaded = await message.bot.download(message.photo[-1].file_id)
    if downloaded is None: return await message.answer("Не удалось скачать фото. Попробуйте отправить его ещё раз.", reply_markup=user_keyboards.video_references_menu)

    image_bytes = downloaded.read()
    downloaded.close()
    if not image_bytes: return await message.answer("Фото оказалось пустым после скачивания. Попробуйте отправить его ещё раз.", reply_markup=user_keyboards.video_references_menu)

    state_data = await state.get_data()
    reference_images = veo_reference_images_from_state(state_data)
    reference_images.append(VeoReferenceImageInput(filename=f"veo_reference_{len(reference_images) + 1:02d}.jpg", instruction=instruction, mime_type="image/jpeg", image_bytes=image_bytes, reference_type=reference_type))
    state_data["veo_reference_images"] = reference_images
    await state.set_data(state_data)
    logger.info("Stored Veo reference image: chat_id=%s type=%s total_refs=%s size_bytes=%s", message.chat.id, reference_type.value, len(reference_images), len(image_bytes))

    reference_label_ru = "стилевой" if reference_type is VeoReferenceType.STYLE else "предметный"
    return await _render_video_references_step(message, state, edit=False, note="Фото-референс сохранён.\n" f"Тип референса: <code>{reference_label_ru}</code>\n" f"Инструкция: <code>{html.escape(clip_preview(instruction, limit=140))}</code>")


@user_router.message(user_states.CreateVideoForm.references)
async def handle_video_references_invalid_input(message: Message):
    return await message.answer("На этом шаге можно прислать фото с подписью или воспользоваться кнопками ниже, чтобы перейти дальше.", reply_markup=user_keyboards.video_references_menu)


@user_router.message(user_states.CreateVideoForm.script_upload, F.document)
async def handle_video_script_upload(message: Message, state: FSMContext):
    document = message.document
    if document is None: return await message.answer("Пришлите сценарий файлом <code>.txt</code>.", reply_markup=user_keyboards.main_menu)

    file_name = (document.file_name or "").strip() or "script.txt"
    if not file_name.lower().endswith(".txt"):
        return await message.answer("Для нового видео нужен именно файл <code>.txt</code> со сценарием.", reply_markup=user_keyboards.main_menu)

    downloaded = await message.bot.download(document.file_id)
    if downloaded is None:
        return await message.answer("Не удалось скачать сценарий. Попробуйте отправить файл ещё раз.", reply_markup=user_keyboards.main_menu)

    file_bytes = downloaded.read()
    downloaded.close()
    try:
        script_text = file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return await message.answer("Файл сценария должен быть в кодировке UTF-8. Сохраните его как <code>.txt</code> в UTF-8 и отправьте снова.", reply_markup=user_keyboards.main_menu)

    if not script_text.strip():
        return await message.answer("Файл сценария пустой. Пришлите <code>.txt</code> с текстом.", reply_markup=user_keyboards.main_menu)

    await save_uploaded_script_brief(message, state, file_name=file_name, script_text=script_text)
    return await _render_video_personage_selection(message, state, edit=False, note=f"Сценарий <code>{html.escape(file_name)}</code> загружен. Теперь выберите персонажей или пропустите шаг.")


@user_router.message(user_states.CreateVideoForm.script_upload)
async def handle_video_script_upload_invalid(message: Message):
    return await message.answer(bot_enums.CreateVideoForm.script_upload.value, reply_markup=user_keyboards.main_menu)


@user_router.message(user_states.CreateVideoForm.personage_selection)
async def handle_video_personage_selection_invalid(message: Message, state: FSMContext):
    return await _render_video_personage_selection(message, state, edit=False)


@user_router.message(user_states.CreateVideoForm.generation_mode)
async def handle_video_generation_mode_invalid(message: Message, state: FSMContext):
    return await _render_video_generation_mode_step(message, state, edit=False)


@user_router.message(user_states.CreateVideoForm.final_review)
async def handle_video_final_review_invalid(message: Message):
    return await message.answer("Для финального результата используйте кнопки: утвердить, перезапустить или дать правки.", reply_markup=user_keyboards.production_final_review_menu)


@user_router.message(user_states.CreateVideoForm.final_revision_feedback, F.text)
async def handle_video_final_revision_feedback(message: Message, state: FSMContext):
    feedback = (message.text or "").strip()
    if not feedback:
        return await message.answer("Напишите, что нужно изменить в следующей попытке.")

    state_data = await state.get_data()
    provider = str(state_data.get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip()
    producer = producer_for(provider)
    producer.apply_state(state_data)
    await state.set_data(state_data)
    try:
        await create_run_from_state(message, state, revision_feedback=feedback)
        return await producer.start(message, state)
    except Exception as e:
        logger.exception("Failed to restart production with revision feedback for chat_id=%s", message.chat.id)
        return await message.answer(f"Ошибка перезапуска видео:\n{e}")


@user_router.message(user_states.CreateVideoForm.final_revision_feedback)
async def handle_video_final_revision_feedback_invalid(message: Message):
    return await message.answer("Пришлите текстом, что нужно изменить в новом запуске.")


@user_router.message(StateFilter(user_states.CreateVideoForm.review_shot, user_states.CreateVideoForm.shot_edit_feedback), F.text)
async def handle_veo_shot_feedback(message: Message, state: FSMContext):
    from src.bot.helpers.veo_flow import apply_veo_feedback_and_regenerate

    try: return await apply_veo_feedback_and_regenerate(message, state, message.text or "")
    except Exception as e:
        logger.exception("Failed to apply Veo scene feedback for chat_id=%s", message.chat.id)
        return await message.answer(f"Ошибка обработки правок сцены:\n{e}")


@user_router.message(StateFilter(user_states.CreateVideoForm.review_shot, user_states.CreateVideoForm.shot_edit_feedback))
async def handle_veo_shot_feedback_invalid(message: Message):
    return await message.answer("Для правок текущей сцены отправьте текст с изменениями.")


@user_router.message(user_states.CreateScreenForm.personage_selection)
async def handle_screen_personage_selection_invalid(message: Message, state: FSMContext):
    return await render_screen_personage_selection(message, state, edit=False)


@user_router.message(user_states.CreatePersonageForm.method)
async def handle_personage_method_invalid(message: Message):
    return await message.answer("Сначала выберите способ создания персонажа кнопками ниже.", reply_markup=user_keyboards.personage_creation_method_menu)


@user_router.message(user_states.CreatePersonageForm.txt_upload, ~F.document)
async def handle_personage_txt_upload_invalid(message: Message):
    return await message.answer("Для этого варианта пришлите описание персонажа именно файлом <code>.txt</code>.", reply_markup=user_keyboards.main_menu)


@user_router.message(user_states.CreatePersonageForm.age_marker)
async def handle_personage_age_marker_invalid(message: Message):
    return await message.answer("Для возрастной категории используйте кнопки ниже. В этой версии доступны только взрослые персонажи.", reply_markup=user_keyboards.personage_age_menu)


@user_router.message(user_states.CreatePersonageForm.review)
async def handle_personage_review_invalid(message: Message):
    return await message.answer("Проверьте карточку и выберите: сгенерировать фото или внести правки.", reply_markup=user_keyboards.personage_preview_menu)


@user_router.message(user_states.CreatePersonageForm.card_edit_feedback, F.text)
async def handle_personage_card_edit_feedback(message: Message, state: FSMContext):
    feedback = (message.text or "").strip()
    if not feedback: return await message.answer("Напишите текстом, что нужно поправить в карточке персонажа.")

    state_data = await state.get_data()
    draft = personage_draft_from_state(state_data)
    if any(not draft.get(field_name) for field_name in bot_enums.PERSONAGE_FIELD_ORDER):
        await state.set_state(user_states.CreatePersonageForm.name)
        return await message.answer("Карточка заполнена не полностью. Давайте начнём заново с первого шага.")

    parsed = await run_with_action(message, screenwriter.parse_text_to_json(source_text=personage_edit_source_text(draft, feedback), schema=PersonageTextImportSchema, instructions=personage_import_instructions()))
    if isinstance(parsed, str): return await message.answer(parsed, reply_markup=user_keyboards.main_menu)

    state_data[bot_enums.PERSONAGE_DRAFT_KEY] = parsed.model_dump()
    state_data = clear_personage_photo_state(state_data)
    await state.set_data(state_data)
    await state.set_state(user_states.CreatePersonageForm.review)
    return await message.answer(personage_review_text(parsed.model_dump()), reply_markup=user_keyboards.personage_preview_menu)


@user_router.message(user_states.CreatePersonageForm.card_edit_feedback)
async def handle_personage_card_edit_feedback_invalid(message: Message):
    return await message.answer("Для правок карточки пришлите текстом, что нужно изменить.")


@user_router.message(user_states.CreatePersonageForm.photo_review)
async def handle_personage_photo_review_invalid(message: Message):
    return await message.answer("Используйте кнопки под фото: сохранить, перегенерировать или внести правки.", reply_markup=user_keyboards.personage_photo_review_menu)


@user_router.message(user_states.CreatePersonageForm.photo_edit_feedback, F.text)
async def handle_personage_photo_edit_feedback(message: Message, state: FSMContext):
    feedback = (message.text or "").strip()
    if not feedback: return await message.answer("Напишите текстом, что именно поправить в фото.")

    try: return await _generate_personage_photo_preview(message, state, replace_existing=False, new_feedback=feedback)
    except Exception as e:
        logger.exception("Failed to edit personage photo for chat_id=%s", message.chat.id)
        await state.set_state(user_states.CreatePersonageForm.photo_review)
        return await message.answer(f"Ошибка правки фото персонажа:\n{e}")


@user_router.message(user_states.CreatePersonageForm.photo_edit_feedback)
async def handle_personage_photo_edit_feedback_invalid(message: Message):
    return await message.answer("Для правки фото пришлите текстом, что нужно изменить.")


@user_router.message(StateFilter(user_states.CreatePersonageForm), F.text)
async def handle_create_personage_form(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None: return None
    key = current_state_key(current_state)
    if key in ["method", "txt_upload", "age_marker", "review", "card_edit_feedback", "photo_review", "photo_edit_feedback"]: return None
    state_data = await state.get_data()
    draft = personage_draft_from_state(state_data)
    draft[key] = message.text or ""
    state_data[bot_enums.PERSONAGE_DRAFT_KEY] = draft
    await state.set_data(state_data)

    index = bot_enums.PERSONAGE_FIELD_ORDER.index(key)
    if index == len(bot_enums.PERSONAGE_FIELD_ORDER) - 1:
        await state.set_state(user_states.CreatePersonageForm.review)
        return await message.answer(personage_review_text(draft), reply_markup=user_keyboards.personage_preview_menu)

    next_key = bot_enums.PERSONAGE_FIELD_ORDER[index + 1]
    next_state = getattr(user_states.CreatePersonageForm, next_key)
    await state.set_state(next_state)
    reply_markup = user_keyboards.personage_age_menu if next_key == "age_marker" else user_keyboards.main_menu
    return await message.answer(getattr(bot_enums.CreatePersonageForm, next_key), reply_markup=reply_markup)


@user_router.message(user_states.CreatePersonageForm.txt_upload, F.document)
async def handle_personage_txt_upload(message: Message, state: FSMContext):
    document = message.document
    if document is None: return await message.answer("Пришлите описание персонажа файлом <code>.txt</code>.", reply_markup=user_keyboards.main_menu)
    file_name = (document.file_name or "").strip()
    if not file_name.lower().endswith(".txt"): return await message.answer("Поддерживаются только файлы <code>.txt</code> для импорта персонажа.", reply_markup=user_keyboards.main_menu)
    downloaded = await message.bot.download(document.file_id)
    if downloaded is None: return await message.answer("Не удалось скачать файл. Попробуйте отправить <code>.txt</code> ещё раз.", reply_markup=user_keyboards.main_menu)
    file_bytes = downloaded.read()
    downloaded.close()
    try: source_text = file_bytes.decode("utf-8")
    except UnicodeDecodeError: return await message.answer("Файл должен быть в кодировке UTF-8. Сохраните описание как <code>.txt</code> в UTF-8 и отправьте снова.", reply_markup=user_keyboards.main_menu)
    if not source_text.strip(): return await message.answer("Файл <code>.txt</code> пустой. Пришлите описание персонажа с текстом.", reply_markup=user_keyboards.main_menu)

    parsed = await run_with_action(message, screenwriter.parse_text_to_json(source_text=personage_import_source_text(source_text), schema=PersonageTextImportSchema, instructions=personage_import_instructions()))
    if isinstance(parsed, str): return await message.answer(parsed, reply_markup=user_keyboards.main_menu)

    state_data = await state.get_data()
    state_data[bot_enums.PERSONAGE_DRAFT_KEY] = parsed.model_dump()
    state_data[bot_enums.PERSONAGE_CREATION_MODE_KEY] = "txt"
    await state.set_data(state_data)
    await state.set_state(user_states.CreatePersonageForm.review)
    return await message.answer(personage_review_text(parsed.model_dump()), reply_markup=user_keyboards.personage_preview_menu)


@user_router.message(StateFilter(user_states.CreateScreenForm), F.text)
async def handle_create_screen_form(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None: return None

    state_data = await state.get_data()
    key = current_state_key(current_state)
    state_data[key] = message.text
    await state.set_data(state_data)

    all_states = user_states.CreateScreenForm._get_all_states()
    state_names = [state_item.state for state_item in all_states]
    index = state_names.index(current_state)
    if index == len(all_states) - 1:
        prompt = build_script_prompt(state_data)
        response = await run_with_action(message, screenwriter.send_message(prompt, conversation_id=None))
        if isinstance(response, str):
            await state.clear()
            return await message.answer(response, reply_markup=user_keyboards.main_menu)

        script_text = (response.text or "").strip()
        await response.answer(message, send_text_as_txt=True, txt_filename="script.txt")
        if not script_text:
            await state.clear()
            await message.answer("Модель вернула ответ без текстового сценария, поэтому он не был сохранён в библиотеку.", reply_markup=user_keyboards.main_menu)
            return None

        async with get_session() as session:
            screen = await create_screen(session, message.chat.id, _screen_payload_from_state(state_data, script_text=script_text, conversation_id=response.conversation_id))
        await state.clear()
        await message.answer(f"Сценарий сохранён в библиотеке под ID <code>{screen.id}</code>.")
        return await render_screens_library(message, message.chat.id, edit=False)

    next_state = all_states[index + 1]
    next_state_key = current_state_key(next_state.state)
    await state.set_state(next_state)
    if next_state_key == "personage_selection": return await render_screen_personage_selection(message, state, edit=False)
    return await message.answer(getattr(bot_enums.CreateScreenForm, next_state_key), reply_markup=user_keyboards.main_menu)


@user_router.callback_query()
async def handle_user_call(call: CallbackQuery, state: FSMContext):
    await call.answer()
    if call.message is None: return None
    data = (call.data or "").split(":")

    if data[0] == "veo":
        if len(data) < 2: return None
        if data[1] == "edit":
            state_data = await state.get_data()
            plan: VeoRenderPlan | None = state_data.get("veo_plan")
            current_scene_run: SceneRun | None = state_data.get("veo_current_scene_run")
            current_index = int(state_data.get("veo_current_scene_index", 1))
            if plan is None or current_index < 1 or current_index > len(plan.scenes): return await call.message.answer("Нет активной сцены для правок.")
            await state.set_state(user_states.CreateVideoForm.shot_edit_feedback)
            if current_scene_run is None: return await call.message.answer(f"Для сцены {current_index} видео не получено.\nОтправьте правки текстом, и я перепишу описание сцены перед новой попыткой.")
            return await call.message.answer(f"Отправьте правки текстом для сцены {current_scene_run.scene_index}.\nЯ обновлю описание сцены и перегенерирую именно её.")

        if data[1] == "approve":
            try: return await approve_veo_shot_and_continue(call.message, state)
            except Exception as e:
                logger.exception("Failed to approve Veo scene for chat_id=%s", call.message.chat.id)
                return await call.message.answer(f"Ошибка при одобрении сцены:\n{e}")

        if data[1] == "retry":
            try: return await retry_veo_current_shot(call.message, state)
            except Exception as e:
                logger.exception("Failed to retry Veo scene for chat_id=%s", call.message.chat.id)
                return await call.message.answer(f"Ошибка при повторной попытке для сцены:\n{e}")

        if data[1] == "rebuild":
            try: return await rebuild_veo_current_scene(call.message, state)
            except Exception as e:
                logger.exception("Failed to rebuild Veo scene for chat_id=%s", call.message.chat.id)
                return await call.message.answer(f"Ошибка при пересборке сцены:\n{e}")

        if data[1] == "downgrade":
            try: return await downgrade_veo_current_scene(call.message, state)
            except Exception as e:
                logger.exception("Failed to downgrade Veo scene for chat_id=%s", call.message.chat.id)
                return await call.message.answer(f"Ошибка при переключении сцены на сборку по коротким фрагментам:\n{e}")

        if data[1] == "split":
            from src.bot.helpers.veo_flow import split_veo_current_scene

            try: return await split_veo_current_scene(call.message, state)
            except Exception as e:
                logger.exception("Failed to split Veo scene for chat_id=%s", call.message.chat.id)
                return await call.message.answer(f"Ошибка при разделении сцены:\n{e}")

        if data[1] == "skip":
            try: return await skip_veo_shot_and_continue(call.message, state)
            except Exception as e:
                logger.exception("Failed to skip Veo scene for chat_id=%s", call.message.chat.id)
                return await call.message.answer(f"Ошибка при пропуске сцены:\n{e}")

    elif data[0] == "personages":
        if len(data) < 2: return None
        if data[1] == "menu": return await call.message.edit_text(user_texts.personages_root_intro, reply_markup=user_keyboards.personages_root_menu)
        if data[1] == "list":
            await state.clear()
            return await render_personages_library(call.message, call.message.chat.id)

        if data[1] == "create":
            origin = data[2] if len(data) >= 3 else bot_enums.PERSONAGE_RETURN_CONTEXT_LIBRARY
            await start_personage_creation(state, return_context=origin)
            return await render_personage_creation_method(call.message)

        if data[1] == "method" and len(data) >= 3:
            method = data[2]
            state_data = await state.get_data()
            state_data[bot_enums.PERSONAGE_CREATION_MODE_KEY] = method
            state_data[bot_enums.PERSONAGE_DRAFT_KEY] = {}
            state_data = clear_personage_photo_state(state_data)
            await state.set_data(state_data)
            if method == "questions":
                await state.set_state(user_states.CreatePersonageForm.name)
                return await call.message.edit_text(bot_enums.CreatePersonageForm.name, reply_markup=user_keyboards.main_menu)
            if method == "txt":
                await state.set_state(user_states.CreatePersonageForm.txt_upload)
                return await call.message.edit_text(bot_enums.CreatePersonageForm.txt_upload, reply_markup=user_keyboards.main_menu)
            return None

        if data[1] == "view" and len(data) >= 4:
            personage_id = int(data[2])
            origin = data[3]
            async with get_session() as session:
                personage = await get_personage(session, call.message.chat.id, personage_id)
            if personage is None: return await call.message.edit_text("Персонаж не найден. Возможно, карточка уже была удалена или база не синхронизирована.", reply_markup=user_keyboards.main_menu)
            selected_ids = selected_personage_ids_from_state(await state.get_data())
            return await call.message.edit_text(personage_card_text(personage_to_payload(personage)), reply_markup=user_keyboards.personage_card_menu(personage.id, origin=origin, selected=personage.id in selected_ids))

        if data[1] == "age" and len(data) >= 3:
            age_marker_key = data[2]
            age_marker_value = bot_enums.AGE_MARKER_CHOICES.get(age_marker_key)
            if age_marker_value is None: return await call.message.answer("Неизвестная возрастная категория. Выберите вариант кнопками ниже.")
            state_data = await state.get_data()
            draft = personage_draft_from_state(state_data)
            draft["age_marker"] = age_marker_value
            state_data[bot_enums.PERSONAGE_DRAFT_KEY] = draft
            await state.set_data(state_data)
            await state.set_state(user_states.CreatePersonageForm.personality)
            return await call.message.edit_text(bot_enums.CreatePersonageForm.personality, reply_markup=user_keyboards.main_menu)

        if data[1] == "review" and len(data) >= 3:
            if data[2] == "generate":
                try: return await _generate_personage_photo_preview(call.message, state, replace_existing=False)
                except Exception as e:
                    logger.exception("Failed to generate personage photo for chat_id=%s", call.message.chat.id)
                    return await call.message.answer(f"Ошибка генерации фото персонажа:\n{e}")

            if data[2] == "edit":
                await state.set_state(user_states.CreatePersonageForm.card_edit_feedback)
                return await call.message.answer("Напишите текстом, что именно нужно изменить в карточке персонажа.")

        if data[1] == "photo" and len(data) >= 3:
            action = data[2]
            if action == "approve":
                try: return await _approve_personage_with_photo(call.message, state)
                except Exception as e:
                    logger.exception("Failed to approve personage photo for chat_id=%s", call.message.chat.id)
                    return await call.message.answer(f"Ошибка сохранения персонажа:\n{e}")
            if action == "regenerate":
                try: return await _generate_personage_photo_preview(call.message, state, replace_existing=True)
                except Exception as e:
                    logger.exception("Failed to regenerate personage photo for chat_id=%s", call.message.chat.id)
                    return await call.message.answer(f"Ошибка перегенерации фото персонажа:\n{e}")
            if action == "edit":
                await state.set_state(user_states.CreatePersonageForm.photo_edit_feedback)
                return await call.message.answer("Напишите текстом, что именно нужно изменить в фото персонажа.")

        if data[1] == "restart":
            state_data = await state.get_data()
            state_data[bot_enums.PERSONAGE_DRAFT_KEY] = {}
            state_data[bot_enums.PERSONAGE_CREATION_MODE_KEY] = ""
            state_data = clear_personage_photo_state(state_data)
            await state.set_data(state_data)
            await state.set_state(user_states.CreatePersonageForm.method)
            return await render_personage_creation_method(call.message)

    elif data[0] == "screens":
        if len(data) < 2: return None
        if data[1] == "menu": return await call.message.edit_text(user_texts.screens_root_intro, reply_markup=user_keyboards.screens_root_menu)
        if data[1] == "list":
            await state.clear()
            return await render_screens_library(call.message, call.message.chat.id)
        if data[1] == "new":
            await state.clear()
            await state.set_data({bot_enums.SELECTED_PERSONAGE_IDS_KEY: [], bot_enums.SELECTED_PERSONAGES_KEY: []})
            await call.message.edit_text(bot_enums.CreateScreenForm.topic.value, reply_markup=user_keyboards.main_menu)
            await state.set_state(user_states.CreateScreenForm.topic)
            return None
        if data[1] == "view" and len(data) >= 3:
            async with get_session() as session:
                screen = await get_screen(session, call.message.chat.id, int(data[2]))
            if screen is None: return await render_screens_library(call.message, call.message.chat.id)
            return await call.message.edit_text(screen_card_text(screen), reply_markup=user_keyboards.screen_card_menu(screen.id))
        if data[1] == "download" and len(data) >= 3:
            async with get_session() as session:
                screen = await get_screen(session, call.message.chat.id, int(data[2]))
            if screen is None: return await call.message.answer("Сценарий не найден.")
            return await send_screen_script_file(call.message, screen)
        if data[1] == "personages":
            if len(data) < 3: return None
            if data[2] == "menu":
                await state.set_state(user_states.CreateScreenForm.personage_selection)
                return await render_screen_personage_selection(call.message, state)
            if data[2] == "create":
                await start_personage_creation(state, return_context=bot_enums.PERSONAGE_RETURN_CONTEXT_SCRIPT)
                return await render_personage_creation_method(call.message)
            if data[2] == "toggle" and len(data) >= 4:
                state_data = await state.get_data()
                selected_ids = selected_personage_ids_from_state(state_data)
                personage_id = int(data[3])
                if personage_id in selected_ids: selected_ids = [value for value in selected_ids if value != personage_id]
                else: selected_ids.append(personage_id)
                state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = selected_ids
                await state.set_data(state_data)
                await state.set_state(user_states.CreateScreenForm.personage_selection)
                return await render_screen_personage_selection(call.message, state)
            if data[2] == "continue":
                await state.set_state(user_states.CreateScreenForm.personage_selection)
                return await advance_to_screen_characters(call.message, state)
            if data[2] == "skip":
                state_data = await state.get_data()
                state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = []
                state_data[bot_enums.SELECTED_PERSONAGES_KEY] = []
                await state.set_data(state_data)
                await state.set_state(user_states.CreateScreenForm.personage_selection)
                return await advance_to_screen_characters(call.message, state, clear_selection=True)

    elif data[0] == "videos":
        if len(data) < 2: return None
        if data[1] == "menu":
            return await render_video_root(call.message)
        if data[1] == "new":
            await state.clear()
            await state.set_data(new_production_state())
            return await _render_video_script_upload_step(call.message, state, edit=True)

        if data[1] == "resume" and len(data) >= 3:
            try:
                return await continue_unfinished_veo_run(call.message, state, int(data[2]))
            except Exception as e:
                logger.exception("Failed to continue unfinished production for chat_id=%s", call.message.chat.id)
                return await call.message.answer(f"Ошибка продолжения production:\n{e}")

        if data[1] == "history":
            if len(data) == 2:
                return await render_video_history(call.message, call.message.chat.id)
            if len(data) >= 4 and data[2] == "view":
                return await render_video_history_brief(call.message, call.message.chat.id, int(data[3]))
            if len(data) >= 4 and data[2] == "open":
                return await send_final_video_from_history(call.message, call.message.chat.id, int(data[3]))
            if len(data) >= 4 and data[2] == "continue":
                try:
                    return await continue_unfinished_veo_run(call.message, state, int(data[3]))
                except Exception as e:
                    logger.exception("Failed to continue production from history for chat_id=%s", call.message.chat.id)
                    return await call.message.answer(f"Ошибка продолжения production:\n{e}")
            if len(data) >= 4 and data[2] == "rerun":
                async with get_session() as session:
                    brief = await get_production_brief(session, call.message.chat.id, int(data[3]))
                if brief is None:
                    return await render_video_history(call.message, call.message.chat.id)
                await load_brief_into_state(state, brief)
                return await _render_video_generation_mode_step(call.message, state, note=f"Видео <code>#{brief.id}</code> загружено из истории. Можно запустить Veo снова.")

        if data[1] == "document":
            state_data = await state.get_data()
            if not str(state_data.get("veo_script_text") or "").strip():
                return await _render_video_script_upload_step(call.message, state, edit=True, note="Шаг production-документа убран. Сначала загрузите <code>.txt</code> сценарий.")
            return await _render_video_generation_mode_step(call.message, state, note="Шаг production-документа убран. Используйте прямой Veo-поток.")

        if data[1] == "provider":
            state_data = await state.get_data()
            if not str(state_data.get("veo_script_text") or "").strip():
                return await _render_video_script_upload_step(call.message, state, edit=True, note="Сначала загрузите <code>.txt</code> сценарий.")
            state_data[bot_enums.VIDEO_PROVIDER_KEY] = bot_enums.VIDEO_PROVIDER_VEO
            await state.set_data(state_data)
            return await _render_video_generation_mode_step(call.message, state, note="В этом потоке используется только Veo3.")

        if data[1] == "references" and len(data) >= 3:
            if data[2] == "menu":
                return await _render_video_references_step(call.message, state)
            if data[2] == "next":
                return await _render_video_generation_mode_step(call.message, state, note="Фото-референсы сохранены. Теперь выберите способ сборки Veo.")
            if data[2] == "skip":
                state_data = await state.get_data()
                state_data["veo_reference_images"] = []
                await state.set_data(state_data)
                return await _render_video_generation_mode_step(call.message, state, note="Шаг с фото-референсами пропущен.")

        if data[1] == "brief" and len(data) >= 3:
            if data[2] == "back":
                return await _render_video_personage_selection(call.message, state, edit=True)

        if data[1] == "personages":
            if len(data) < 3: return None
            state_data = await state.get_data()
            if data[2] == "menu":
                await state.set_state(user_states.CreateVideoForm.personage_selection)
                return await _render_video_personage_selection(call.message, state)
            if data[2] == "create":
                await start_personage_creation(state, return_context=bot_enums.PERSONAGE_RETURN_CONTEXT_VIDEO_PRODUCTION)
                return await render_personage_creation_method(call.message)
            if data[2] == "toggle" and len(data) >= 4:
                selected_ids = selected_personage_ids_from_state(state_data)
                personage_id = int(data[3])
                if personage_id in selected_ids:
                    selected_ids = [value for value in selected_ids if value != personage_id]
                else:
                    selected_ids.append(personage_id)
                state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = selected_ids
                await state.set_data(state_data)
                await state.set_state(user_states.CreateVideoForm.personage_selection)
                return await _render_video_personage_selection(call.message, state)
            if data[2] == "continue":
                await _sync_video_selected_personages(call.message, state)
                return await _render_video_references_step(call.message, state, note="Выбор персонажей сохранён. Теперь можно добавить фото-референсы или перейти дальше.")
            if data[2] == "skip":
                state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = []
                state_data[bot_enums.SELECTED_PERSONAGES_KEY] = []
                await state.set_data(state_data)
                return await _render_video_references_step(call.message, state, note="Шаг с персонажами пропущен.")

        if data[1] == "mode" and len(data) >= 3:
            mode = data[2]
            if mode not in bot_enums.VIDEO_GENERATION_MODE_LABELS: return await call.message.answer("Не удалось распознать способ сборки. Выберите один из вариантов кнопками ниже.")
            state_data = await state.get_data()
            state_data["veo_generation_mode"] = mode
            await state.set_data(state_data)
            return await _render_video_generation_mode_step(call.message, state, note=f"Выбран способ сборки: {bot_enums.VIDEO_GENERATION_MODE_LABELS[mode]}.")

        if data[1] == "start":
            provider = str((await state.get_data()).get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip()
            try:
                if not (await state.get_data()).get(bot_enums.PRODUCTION_RUN_ID_KEY):
                    await create_run_from_state(call.message, state)
                producer = producer_for(provider)
                return await producer.start(call.message, state)
            except Exception as e:
                logger.exception("Failed to start production for chat_id=%s provider=%s", call.message.chat.id, provider)
                return await call.message.answer(f"Ошибка запуска генерации видео:\n{e}")

        if data[1] == "clear_refs":
            state_data = await state.get_data()
            state_data["veo_reference_images"] = []
            await state.set_data(state_data)
            logger.info("Cleared Veo references for chat_id=%s", call.message.chat.id)
            return await _render_video_references_step(call.message, state, note="Фото-референсы очищены.")

        if data[1] == "final" and len(data) >= 3:
            if data[2] == "approve":
                return await approve_final_video(call.message, state)
            if data[2] == "regenerate":
                provider = str((await state.get_data()).get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip()
                try:
                    await create_run_from_state(call.message, state)
                    return await producer_for(provider).start(call.message, state)
                except Exception as e:
                    logger.exception("Failed to regenerate production for chat_id=%s", call.message.chat.id)
                    return await call.message.answer(f"Ошибка перегенерации:\n{e}")
            if data[2] == "revise":
                await state.set_state(user_states.CreateVideoForm.final_revision_feedback)
                return await call.message.answer("Пришлите текстом, что нужно изменить в следующей попытке.")

    elif data[0] == "main_menu": return await handle_user_start(call.message, state)
    elif data[0] == "main_menuu": return await handle_user_start(call.message, state)

    return None
