import logging

from pathlib import Path
from uuid import uuid4
from aiogram.exceptions import TelegramNetworkError
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, Message

from config import VIDEOS_MEDIA_DIR
from src.bot import enums as bot_enums
from src.bot.helpers.actions import run_with_action
from src.bot.helpers.debugging import show_veo_plan_debug
from src.bot.helpers.production_flow import cleanup_production_run_shots_after_final, current_production_run_dir, load_brief_into_state, prepare_final_review, persist_file_asset_for_current_run, persist_text_asset_for_current_run, set_run_status_for_current_state
from src.bot.helpers.veo_resume import apply_veo_checkpoint_to_state_data, persist_veo_checkpoint_for_state, veo_checkpoint_from_run
from src.bot.helpers.veo import (
    build_veo_plan_source,
    character_bibles_from_state,
    veo_asset_references_for_generation,
    veo_is_no_video_error,
    veo_pending_scene_caption,
    veo_pending_scene_generation_error_caption,
    veo_reference_images_from_state,
    veo_scene_caption,
    veo_scene_prompt_message,
)
from src.bot.keyboards import user_keyboards
from src.bot.states import user_states
from src.database import get_session
from src.database.crud import get_production_brief, get_production_run
from src.flow import flow
from src.flow.run_schemas import ContinuityLedger, ScenePlan, SceneRun, VeoPlanRun, VeoRenderPlan, VeoSceneGenerationMode
from src.flow.vertex_errors import build_vertex_policy_rewrite_feedback
from src.production.enums import ProductionAssetKind, ProductionRunStatus
from src.screenwriter import screenwriter

logger = logging.getLogger(__name__)

def _normalize_generation_mode(value: str | None) -> str | None:
    cleaned = str(value or "").strip().lower()
    if cleaned in {bot_enums.VIDEO_GENERATION_MODE_EXTENSION, bot_enums.VIDEO_GENERATION_MODE_START_FRAME}: return cleaned
    return None


def _generation_mode_label(value: str | None) -> str:
    normalized = _normalize_generation_mode(value)
    if normalized is None: return "не выбран"
    return bot_enums.VIDEO_GENERATION_MODE_LABELS.get(normalized, "не выбран")


def _apply_generation_mode_to_plan(plan: VeoRenderPlan, generation_mode: str | None) -> VeoRenderPlan:
    normalized = _normalize_generation_mode(generation_mode)
    if normalized is None: raise RuntimeError("Сначала выберите способ генерации видео на последнем шаге формы.")

    updated_scenes: list[ScenePlan] = []
    for scene in plan.scenes:
        if normalized == bot_enums.VIDEO_GENERATION_MODE_EXTENSION: updated_scenes.append(scene.as_extension_chain())
        else: updated_scenes.append(scene.as_shot_chain())

    return plan.model_copy(update={"scenes": updated_scenes}, deep=True)


def _continuity_ledger_from_state(state_data: dict) -> ContinuityLedger:
    raw = state_data.get("veo_continuity_ledger")
    if isinstance(raw, ContinuityLedger): return raw
    try: return ContinuityLedger.model_validate(raw or {})
    except Exception: return ContinuityLedger()


def _current_scene(plan: VeoRenderPlan, scene_index: int) -> ScenePlan:
    if scene_index < 1 or scene_index > len(plan.scenes): raise RuntimeError("Неверный индекс сцены в состоянии VEO-сессии.")
    return plan.scenes[scene_index - 1]


def _approved_scene_runs_from_state(state_data: dict) -> list[SceneRun]:
    result: list[SceneRun] = []
    for item in state_data.get("veo_approved_scene_runs") or []:
        if isinstance(item, SceneRun): result.append(item)
    return result


async def _checkpoint_veo_state(message: Message, state: FSMContext):
    try:
        await persist_veo_checkpoint_for_state(message, state)
    except Exception:
        logger.exception("Failed to persist Veo production checkpoint for chat_id=%s", message.chat.id)


async def _send_video_with_fallback(message: Message, *, video_bytes: bytes, filename: str, caption: str, reply_markup, supports_streaming: bool = True, dimensions: dict[str, int] | None = None):
    safe_dimensions = dimensions or {}
    try: return await message.answer_video(video=BufferedInputFile(video_bytes, filename=filename), caption=caption, supports_streaming=supports_streaming, reply_markup=reply_markup, **safe_dimensions)
    except Exception as video_error:
        logger.warning("Telegram video upload failed for %s, trying document fallback: %s", filename, video_error)
        fallback_caption = f"{caption}\n\n<i>Не удалось отправить как video, пробую отправить файлом.</i>"
        try: return await message.answer_document(document=BufferedInputFile(video_bytes, filename=filename), caption=fallback_caption, reply_markup=reply_markup)
        except Exception:
            logger.exception("Telegram document fallback also failed for %s", filename)
            raise video_error


async def _send_current_scene_run(message: Message, state: FSMContext, scene_run: SceneRun, *, total_scenes: int):
    telegram_video_path = await run_with_action(message, flow.prepare_video_for_telegram(scene_run.approved_video_path), "upload_video")
    video_bytes = telegram_video_path.read_bytes()
    if not video_bytes:
        logger.warning("Prepared Veo scene %s/%s but Telegram video file is empty: %s", scene_run.scene_index, total_scenes, telegram_video_path)
        return await notify_no_video_for_current_scene(message, state, reason="Veo вернул пустой файл сцены.")

    caption = veo_scene_caption(scene_run, total_scenes=total_scenes)
    prompt_message = veo_scene_prompt_message(scene_run, total_scenes=total_scenes)
    if telegram_video_path != scene_run.approved_video_path: caption += "\n\n<i>Видео автоматически сжато под лимит Telegram.</i>"

    await message.answer(prompt_message)
    dimensions = await flow.probe_video_dimensions_from_path(telegram_video_path)
    scene_video_dimensions = {} if dimensions is None else {"width": dimensions[0], "height": dimensions[1]}
    logger.info("Sending Veo scene %s/%s to Telegram: path=%s size_bytes=%s dimensions=%s", scene_run.scene_index, total_scenes, telegram_video_path, len(video_bytes), scene_video_dimensions or "unknown")
    return await _send_video_with_fallback(
        message,
        video_bytes=video_bytes,
        filename=f"veo_scene_{scene_run.scene_index:02d}.mp4",
        caption=caption,
        reply_markup=user_keyboards.veo_scene_review_menu,
        supports_streaming=True,
        dimensions=scene_video_dimensions,
    )


async def _notify_send_error_for_current_scene(message: Message, state: FSMContext, reason: str):
    state_data = await state.get_data()
    state_data["veo_last_generation_issue"] = "send_error"
    state_data["veo_last_generation_reason"] = reason
    state_data["veo_last_generation_rewrite_feedback"] = None
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await _checkpoint_veo_state(message, state)
    return await message.answer(
        "Сцена уже сгенерирована, но Telegram не смог отправить файл.\n\n"
        "Нажмите «Повторить последний фрагмент», и бот попробует дослать уже готовую сцену без новой генерации.\n"
        f"Причина: {reason}",
        reply_markup=user_keyboards.veo_scene_no_video_menu,
    )


async def notify_no_video_for_current_scene(message: Message, state: FSMContext, reason: str | None = None):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None: return await message.answer("Veo не вернул видео, но состояние сцены потеряно. Запустите генерацию заново.")
    try: scene = _current_scene(plan, current_index)
    except Exception: return await message.answer("Veo не вернул видео, но состояние сцены потеряно. Запустите генерацию заново.")

    logger.warning("No video returned for Veo scene %s/%s: %s", current_index, len(plan.scenes), reason or "без объяснения")
    state_data["veo_current_scene_run"] = None
    state_data["veo_last_generation_issue"] = "no_video"
    state_data["veo_last_generation_reason"] = reason
    state_data["veo_last_generation_rewrite_feedback"] = None
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await set_run_status_for_current_state(message, state, status=ProductionRunStatus.FAILED, last_error=reason)
    await _checkpoint_veo_state(message, state)
    return await message.answer(veo_pending_scene_caption(scene, current_index, len(plan.scenes), reason=reason), reply_markup=user_keyboards.veo_scene_no_video_menu)


async def notify_generation_error_for_current_scene(message: Message, state: FSMContext, reason: str | None = None):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None: return await message.answer("Ошибка генерации сцены, но состояние потеряно. Запустите генерацию заново.")
    try: scene = _current_scene(plan, current_index)
    except Exception: return await message.answer("Ошибка генерации сцены, но состояние потеряно. Запустите генерацию заново.")

    auto_rewrite_feedback = build_vertex_policy_rewrite_feedback(reason)
    if auto_rewrite_feedback: logger.warning("Policy block for Veo scene %s/%s; retry will auto-rewrite the scene: %s", current_index, len(plan.scenes), reason or "без объяснения")
    else: logger.error("Generation error for Veo scene %s/%s: %s", current_index, len(plan.scenes), reason or "без объяснения")

    state_data["veo_current_scene_run"] = None
    state_data["veo_last_generation_issue"] = "policy_error" if auto_rewrite_feedback else "generation_error"
    state_data["veo_last_generation_reason"] = reason
    state_data["veo_last_generation_rewrite_feedback"] = auto_rewrite_feedback
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await set_run_status_for_current_state(message, state, status=ProductionRunStatus.FAILED, last_error=reason)
    await _checkpoint_veo_state(message, state)
    return await message.answer(
        veo_pending_scene_generation_error_caption(
            scene,
            current_index,
            len(plan.scenes),
            reason=reason,
            auto_rewrite_on_retry=bool(auto_rewrite_feedback),
        ),
        reply_markup=user_keyboards.veo_scene_no_video_menu,
    )


def _build_initial_continuity_ledger(plan: VeoRenderPlan) -> ContinuityLedger:
    ledger = ContinuityLedger(canonical_character_anchors=[anchor for character in plan.character_bibles for anchor in character.continuity_anchor_lines()],
        style_anchors=plan.style_bible.anchor_lines(),
        retry_strategy="retry extension first, then rebuild scene, then downgrade/split when drift persists",
    )
    for character in plan.character_bibles:
        if character.clothing: ledger.active_wardrobe.append(character.clothing)
        if character.props: ledger.active_props.append(character.props)
    return ledger


def _scene_output_dir(state_data: dict, scene: ScenePlan) -> Path:
    base_dir_raw = state_data.get("veo_segments_dir")
    if isinstance(base_dir_raw, str) and base_dir_raw.strip(): base_dir = Path(base_dir_raw)
    else: base_dir = VIDEOS_MEDIA_DIR / uuid4().hex
    base_dir.mkdir(parents=True, exist_ok=True)
    return base_dir / scene.scene_id


async def start_veo_generation(message: Message, state: FSMContext):
    state_data = await state.get_data()
    script_text = (state_data.get("veo_script_text") or "").strip()
    reference_images = veo_reference_images_from_state(state_data)
    character_bibles = character_bibles_from_state(state_data)
    generation_mode = _normalize_generation_mode(state_data.get("veo_generation_mode"))
    if not script_text: return await message.answer("Сначала загрузите <code>.txt</code> сценарий для Veo.", reply_markup=user_keyboards.video_root_menu)
    if generation_mode is None: return await message.answer("Сначала выберите способ генерации видео на последнем шаге формы.", reply_markup=user_keyboards.video_generation_mode_menu())

    logger.info(
        "Starting Veo scene-first generation session: script_chars=%s reference_images=%s character_bibles=%s generation_mode=%s chat_id=%s",
        len(script_text),
        len(reference_images),
        len(character_bibles),
        generation_mode,
        message.chat.id,
    )

    revision_feedback = str(state_data.get(bot_enums.PRODUCTION_REVISION_FEEDBACK_KEY) or "").strip()
    plan_source = build_veo_plan_source(script_text, reference_images, character_bibles)
    if revision_feedback:
        plan_source = f"{plan_source}\n\nREVISION_FEEDBACK:\n{revision_feedback}"
    plan = await run_with_action(message, screenwriter.veo_plan(plan_source), "typing")
    if isinstance(plan, str):
        logger.warning("Screenwriter returned Veo plan error for chat_id=%s: %s", message.chat.id, plan)
        return await message.answer(plan)
    plan = _apply_generation_mode_to_plan(plan, generation_mode)
    await set_run_status_for_current_state(message, state, status=ProductionRunStatus.RUNNING)
    await persist_text_asset_for_current_run(
        message,
        state,
        asset_kind=ProductionAssetKind.VEO_PLAN,
        text_content=plan.model_dump_json(indent=2),
        mime_type="application/json",
        provider_metadata={"scenes": len(plan.scenes)},
    )

    logger.info("Built Veo scene plan: scenes=%s request_templates=%s chat_id=%s", len(plan.scenes), sum(len(scene.flattened_requests()) for scene in plan.scenes), message.chat.id)
    await show_veo_plan_debug(plan)
    session_dir = current_production_run_dir(state_data) or (VIDEOS_MEDIA_DIR / uuid4().hex)
    session_dir.mkdir(parents=True, exist_ok=True)
    state_data.update({
        "veo_script_text": script_text,
        "veo_reference_images": reference_images,
        "veo_plan": plan,
        "veo_current_scene_index": 1,
        "veo_current_index": 1,
        "veo_current_scene_run": None,
        "veo_current_segment": None,
        "veo_approved_scene_runs": [],
        "veo_approved_segments": [],
        "veo_continuity_ledger": _build_initial_continuity_ledger(plan),
        "veo_segments_dir": str(session_dir),
        "veo_skipped_indices": [],
        "veo_last_generation_issue": None,
        "veo_last_generation_reason": None,
        "veo_last_generation_rewrite_feedback": None,
    })
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await _checkpoint_veo_state(message, state)

    await message.answer(
        f"План готов: {len(plan.scenes)} сцен.\n"
        f"Персонажей в плане: {len(plan.character_bibles)}.\n"
        f"Стилевых опор: {len(plan.style_bible.anchor_lines())}.\n"
        f"Выбранный способ генерации: {_generation_mode_label(generation_mode)}.\n\n"
        "Начинаю генерацию по сценам. После каждой сцены можно принять результат, попросить правки или пересобрать её."
    )
    try: return await generate_and_send_current_scene(message, state)
    except Exception as e:
        logger.exception("Unexpected error while starting Veo generation for chat_id=%s", message.chat.id)
        return await message.answer(f"Ошибка генерации сцены (Veo/Vertex):\n{e}")


async def generate_and_send_current_scene(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    if plan is None: return await message.answer("Нет активного VEO-плана. Начните генерацию заново.")

    current_index = int(state_data.get("veo_current_scene_index", 1))
    try: scene = _current_scene(plan, current_index)
    except Exception as exc: return await message.answer(str(exc))

    ledger = _continuity_ledger_from_state(state_data)
    asset_references = veo_asset_references_for_generation(state_data, include_selected_personages=current_index == 1)
    scene_dir = _scene_output_dir(state_data, scene)
    logger.info(
        "Generating Veo scene %s/%s for chat_id=%s mode=%s has_previous_frame=%s asset_refs=%s",
        current_index,
        len(plan.scenes),
        message.chat.id,
        scene.generation_mode.value,
        ledger.last_approved_frame_png is not None,
        len(asset_references),
    )

    try: scene_run = await run_with_action(message, flow.generate_scene_run(scene, scene_index=current_index, poll_interval_sec=3.0, start_image_png=ledger.last_approved_frame_png, reference_images=asset_references, segments_dir=scene_dir, continuity_ledger=ledger), "upload_video")
    except Exception as e:
        if veo_is_no_video_error(e): return await notify_no_video_for_current_scene(message, state, reason=str(e))
        logger.exception("Unhandled Veo generation exception for scene %s/%s chat_id=%s", current_index, len(plan.scenes), message.chat.id)
        return await notify_generation_error_for_current_scene(message, state, reason=str(e))

    state_data["veo_current_scene_run"] = scene_run
    state_data["veo_current_segment"] = scene_run.render_units[-1].artifact if scene_run.render_units else None
    state_data["veo_last_generation_issue"] = None
    state_data["veo_last_generation_reason"] = None
    state_data["veo_last_generation_rewrite_feedback"] = None
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await persist_file_asset_for_current_run(
        message,
        state,
        asset_kind=ProductionAssetKind.VEO_SCENE_VIDEO,
        source_path=scene_run.approved_video_path,
        target_filename=f"scene_{scene_run.scene_index:02d}.mp4",
        mime_type="video/mp4",
        provider_metadata={"scene_id": scene_run.scene.scene_id, "scene_index": scene_run.scene_index},
    )
    await _checkpoint_veo_state(message, state)

    try: return await _send_current_scene_run(message, state, scene_run, total_scenes=len(plan.scenes))
    except TelegramNetworkError as e:
        logger.exception("Telegram failed to send generated Veo scene %s/%s", scene_run.scene_index, len(plan.scenes))
        return await _notify_send_error_for_current_scene(message, state, str(e))


async def finalize_and_send_veo(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    approved_scene_runs = _approved_scene_runs_from_state(state_data)
    segments_dir_raw = state_data.get("veo_segments_dir")
    if plan is None:
        return await message.answer("Не удалось собрать финальное видео: не хватает данных текущей сессии.")
    if not approved_scene_runs:
        logger.info("Skipping final Veo stitching because all scenes were skipped for chat_id=%s", message.chat.id)
        await state.clear()
        return await message.answer("Все сцены были пропущены, склеивать нечего.", reply_markup=user_keyboards.main_menu)

    segments_dir = Path(segments_dir_raw) if isinstance(segments_dir_raw, str) and segments_dir_raw else (VIDEOS_MEDIA_DIR / uuid4().hex)
    segments_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Finalizing Veo session for chat_id=%s: approved_scenes=%s total_scenes=%s", message.chat.id, len(approved_scene_runs), len(plan.scenes))

    plan_run = VeoPlanRun(
        plan=plan,
        segments_dir=segments_dir,
        segments=[unit.artifact for scene_run in approved_scene_runs for unit in scene_run.render_units],
        generated_videos=[unit.artifact.primary_generated for scene_run in approved_scene_runs for unit in scene_run.render_units],
        scene_runs=approved_scene_runs,
    )
    final_video_path = await run_with_action(
        message,
        flow.concat_video_paths([scene_run.approved_video_path for scene_run in approved_scene_runs], segments_dir / "final_stitched.mp4"),
        "upload_video",
    )
    telegram_final_video_path = await run_with_action(message, flow.prepare_video_for_telegram(final_video_path), "upload_video")
    final_video_bytes = telegram_final_video_path.read_bytes()
    if not final_video_bytes:
        logger.error("Final Veo video is empty after stitching: %s", telegram_final_video_path)
        return await message.answer("Финальное видео собрано, но файл оказался пустым.")

    caption = (
        "Готово: все одобренные сцены собраны в итоговое видео.\n"
        f"<i>Сцен в финале:</i> {len(plan_run.scene_runs)}."
    )
    if telegram_final_video_path != final_video_path:
        caption += "\n\n<i>Финальный файл автоматически сжат под лимит Telegram.</i>"
    await prepare_final_review(
        message,
        state,
        video_path=final_video_path,
        caption=caption,
        provider_metadata={"scene_count": len(plan_run.scene_runs), "telegram_file_path": str(telegram_final_video_path)},
    )
    dimensions = await flow.probe_video_dimensions_from_path(telegram_final_video_path)
    final_video_dimensions = {} if dimensions is None else {"width": dimensions[0], "height": dimensions[1]}
    try:
        await cleanup_production_run_shots_after_final(
            message,
            state,
            keep_paths=[final_video_path, telegram_final_video_path],
        )
    except Exception:
        logger.exception("Failed to cleanup Veo shot intermediates after final video for chat_id=%s", message.chat.id)
    logger.info("Sending final Veo video to Telegram: path=%s size_bytes=%s dimensions=%s", telegram_final_video_path, len(final_video_bytes), final_video_dimensions or "unknown")
    try:
        return await _send_video_with_fallback(
            message,
            video_bytes=final_video_bytes,
            filename="veo_final_stitched.mp4",
            caption=caption,
            reply_markup=user_keyboards.production_final_review_menu,
            supports_streaming=True,
            dimensions=final_video_dimensions,
        )
    except TelegramNetworkError as e:
        logger.exception("Telegram failed to send final Veo video")
        return await message.answer(
            "Финальное видео уже собрано, но Telegram не смог его отправить.\n"
            f"Причина: {e}\n\n"
            f"Файл сохранён локально: <code>{telegram_final_video_path}</code>",
            reply_markup=user_keyboards.main_menu,
        )


async def continue_unfinished_veo_run(message: Message, state: FSMContext, run_id: int):
    async with get_session() as session:
        run = await get_production_run(session, message.chat.id, int(run_id))
        if run is None:
            return await message.answer("Не нашёл этот незавершённый запуск. Откройте историю видео.")
        brief = await get_production_brief(session, message.chat.id, int(run.brief_id))
        if brief is None:
            return await message.answer("Сценарий для этого запуска больше не найден.")

    checkpoint = veo_checkpoint_from_run(run)
    if checkpoint is None:
        return await message.answer("У этого запуска нет сохранённой точки продолжения. Запустите новую попытку из истории.")

    try:
        await load_brief_into_state(state, brief)
        state_data = await state.get_data()
        state_data[bot_enums.PRODUCTION_RUN_ID_KEY] = run.id
        state_data[bot_enums.VIDEO_PROVIDER_KEY] = run.provider
        state_data[bot_enums.PRODUCTION_FINAL_VIDEO_PATH_KEY] = ""
        state_data[bot_enums.PRODUCTION_FINAL_CAPTION_KEY] = ""
        state_data[bot_enums.PRODUCTION_FINAL_ASSET_ID_KEY] = None
        settings = getattr(run, "settings_json", None) or {}
        if settings.get("generation_mode"):
            state_data["veo_generation_mode"] = str(settings.get("generation_mode") or "")
        apply_veo_checkpoint_to_state_data(state_data, checkpoint)
        await state.set_data(state_data)
        await state.set_state(user_states.CreateVideoForm.review_shot)
    except Exception as exc:
        logger.exception("Failed to restore Veo checkpoint for run_id=%s chat_id=%s", run_id, message.chat.id)
        return await message.answer(f"Не удалось восстановить production checkpoint:\n{exc}")

    return await continue_restored_veo_session(message, state)


async def continue_restored_veo_session(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    if plan is None:
        return await message.answer("Не удалось продолжить: в checkpoint нет Veo-плана.")

    current_index = int(state_data.get("veo_current_scene_index", 1))
    await message.answer(
        f"Восстановил незавершённый production: сцена {min(current_index, len(plan.scenes))}/{len(plan.scenes)}."
    )

    if current_index > len(plan.scenes):
        return await finalize_and_send_veo(message, state)

    current_scene_run: SceneRun | None = state_data.get("veo_current_scene_run")
    if current_scene_run is not None:
        return await _send_current_scene_run(message, state, current_scene_run, total_scenes=len(plan.scenes))

    try:
        scene = _current_scene(plan, current_index)
    except Exception as exc:
        return await message.answer(str(exc))

    last_issue = state_data.get("veo_last_generation_issue")
    last_reason = str(state_data.get("veo_last_generation_reason") or "").strip() or None
    if last_issue == "no_video":
        return await message.answer(
            veo_pending_scene_caption(scene, current_index, len(plan.scenes), reason=last_reason),
            reply_markup=user_keyboards.veo_scene_no_video_menu,
        )
    if last_issue in {"generation_error", "policy_error"}:
        return await message.answer(
            veo_pending_scene_generation_error_caption(
                scene,
                current_index,
                len(plan.scenes),
                reason=last_reason,
                auto_rewrite_on_retry=bool(state_data.get("veo_last_generation_rewrite_feedback")),
            ),
            reply_markup=user_keyboards.veo_scene_no_video_menu,
        )

    await message.answer(f"Продолжаю генерацию со сцены {current_index}/{len(plan.scenes)}...")
    return await generate_and_send_current_scene(message, state)


async def apply_veo_feedback_and_regenerate(message: Message, state: FSMContext, feedback_text: str):
    feedback = (feedback_text or "").strip()
    if not feedback:
        return await message.answer("Опишите правки текстом для текущей сцены.")

    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None:
        return await message.answer("Нет активной сцены для правок. Запустите генерацию заново.")
    try:
        current_scene = _current_scene(plan, current_index)
    except Exception as exc:
        return await message.answer(str(exc))

    logger.info("Applying manual feedback to Veo scene %s/%s for chat_id=%s feedback_chars=%s", current_index, len(plan.scenes), message.chat.id, len(feedback))
    revised_scene = await run_with_action(message, screenwriter.veo_rewrite_scene_plan(current_scene, feedback), "typing")
    if isinstance(revised_scene, str):
        logger.warning("Screenwriter failed to rewrite Veo scene %s/%s: %s", current_index, len(plan.scenes), revised_scene)
        return await message.answer(revised_scene)

    plan.scenes[current_index - 1] = revised_scene
    state_data["veo_plan"] = plan
    state_data["veo_current_scene_run"] = None
    state_data["veo_current_segment"] = None
    state_data["veo_last_generation_issue"] = None
    state_data["veo_last_generation_rewrite_feedback"] = None
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await _checkpoint_veo_state(message, state)
    await message.answer(f"Принял правки для сцены {current_index}. Перегенерирую её...")
    return await generate_and_send_current_scene(message, state)


def _advance_continuity_ledger(ledger: ContinuityLedger, plan: VeoRenderPlan, scene_run: SceneRun) -> ContinuityLedger:
    updated = ledger.model_copy(deep=True)
    updated.last_approved_frame_png = scene_run.approved_last_frame_png
    updated.previous_scene_id = scene_run.scene.scene_id
    updated.previous_approved_mode = scene_run.scene.generation_mode
    updated.previous_approved_seed = scene_run.scene.seed
    updated.scene_boundary_frames[scene_run.scene.scene_id] = scene_run.approved_last_frame_png
    updated.style_anchors = plan.style_bible.anchor_lines()
    updated.canonical_character_anchors = [
        anchor
        for character in plan.character_bibles
        for anchor in character.continuity_anchor_lines()
    ]
    return updated


async def approve_veo_shot_and_continue(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_scene_run: SceneRun | None = state_data.get("veo_current_scene_run")
    if plan is None or current_scene_run is None:
        return await message.answer("Нет активной сцены для одобрения.")

    logger.info("Approved Veo scene %s/%s for chat_id=%s", current_scene_run.scene_index, len(plan.scenes), message.chat.id)
    approved_scene_runs = [scene_run for scene_run in _approved_scene_runs_from_state(state_data) if scene_run.scene.scene_id != current_scene_run.scene.scene_id]
    approved_scene_runs.append(current_scene_run)
    approved_scene_runs.sort(key=lambda item: item.scene_index)

    next_index = current_scene_run.scene_index + 1
    ledger = _advance_continuity_ledger(_continuity_ledger_from_state(state_data), plan, current_scene_run)
    state_data["veo_approved_scene_runs"] = approved_scene_runs
    state_data["veo_approved_segments"] = [unit.artifact for scene_run in approved_scene_runs for unit in scene_run.render_units]
    state_data["veo_continuity_ledger"] = ledger
    state_data["veo_current_scene_run"] = None
    state_data["veo_current_segment"] = None
    state_data["veo_current_scene_index"] = next_index
    state_data["veo_current_index"] = next_index
    state_data["veo_last_generation_issue"] = None
    state_data["veo_last_generation_rewrite_feedback"] = None
    await state.set_data(state_data)
    await _checkpoint_veo_state(message, state)

    if next_index > len(plan.scenes):
        await message.answer("Все сцены одобрены. Собираю финальное видео...")
        return await finalize_and_send_veo(message, state)

    await message.answer(
        f"Сцена {current_scene_run.scene_index} одобрена. Генерирую следующую сцену "
        f"({next_index}/{len(plan.scenes)})..."
    )
    await state.set_state(user_states.CreateVideoForm.review_shot)
    return await generate_and_send_current_scene(message, state)


async def rebuild_veo_current_scene(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None:
        return await message.answer("Нет активной сцены для пересборки.")
    try:
        _current_scene(plan, current_index)
    except Exception as exc:
        return await message.answer(str(exc))

    state_data["veo_current_scene_run"] = None
    state_data["veo_current_segment"] = None
    state_data["veo_last_generation_issue"] = None
    state_data["veo_last_generation_rewrite_feedback"] = None
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await _checkpoint_veo_state(message, state)
    await message.answer(f"Пересобираю сцену {current_index} заново с первого фрагмента...")
    return await generate_and_send_current_scene(message, state)


async def retry_veo_current_shot(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_scene_run: SceneRun | None = state_data.get("veo_current_scene_run")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None:
        return await message.answer("Нет активной сцены для повторной попытки.")

    if state_data.get("veo_last_generation_issue") == "send_error" and current_scene_run is not None:
        await message.answer(f"Пробую ещё раз отправить уже готовую сцену {current_index} без новой генерации...")
        try:
            state_data["veo_last_generation_issue"] = None
            await state.set_data(state_data)
            return await _send_current_scene_run(message, state, current_scene_run, total_scenes=len(plan.scenes))
        except TelegramNetworkError as e:
            logger.exception("Telegram resend failed for existing Veo scene %s/%s", current_index, len(plan.scenes))
            return await _notify_send_error_for_current_scene(message, state, str(e))

    auto_rewrite_feedback = state_data.get("veo_last_generation_rewrite_feedback")
    if isinstance(auto_rewrite_feedback, str) and auto_rewrite_feedback.strip():
        current_scene = _current_scene(plan, current_index)
        revised_scene = await run_with_action(message, screenwriter.veo_rewrite_scene_plan(current_scene, auto_rewrite_feedback), "typing")
        if isinstance(revised_scene, str):
            logger.warning("Auto-rewrite failed for Veo scene %s/%s: %s", current_index, len(plan.scenes), revised_scene)
            return await message.answer(revised_scene)
        plan.scenes[current_index - 1] = revised_scene
        state_data["veo_plan"] = plan
        await message.answer(f"Переписал сцену {current_index} с учетом причины блокировки. Пробую снова...")
        state_data["veo_current_scene_run"] = None
        state_data["veo_current_segment"] = None
        state_data["veo_last_generation_issue"] = None
        state_data["veo_last_generation_rewrite_feedback"] = None
        await state.set_data(state_data)
        await state.set_state(user_states.CreateVideoForm.review_shot)
        await _checkpoint_veo_state(message, state)
        return await generate_and_send_current_scene(message, state)

    if current_scene_run and current_scene_run.scene.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN:
        render_units = current_scene_run.render_units
        if len(render_units) >= 2 and all(unit.kind.value != "rollover" for unit in render_units):
            previous_unit = render_units[-2]
            await message.answer(
                f"Повторяю последний фрагмент сцены {current_index} с теми же настройками, "
                "чтобы сохранить цельность сцены."
            )
            state_data["veo_last_generation_issue"] = None
            state_data["veo_last_generation_rewrite_feedback"] = None
            await state.set_data(state_data)
            try:
                asset_references = veo_asset_references_for_generation(state_data)
                new_unit = await run_with_action(
                    message,
                    flow.extend_scene_clip(
                        current_scene_run.scene,
                        previous_unit.artifact.primary_video_path,
                        unit_index=render_units[-1].unit_index,
                        poll_interval_sec=3.0,
                        reference_images=asset_references,
                        segments_dir=render_units[-1].artifact.primary_video_path.parent,
                    ),
                    "upload_video",
                )
            except Exception as e:
                if veo_is_no_video_error(e):
                    return await notify_no_video_for_current_scene(message, state, reason=str(e))
                return await notify_generation_error_for_current_scene(message, state, reason=str(e))

            new_render_units = [*render_units[:-1], new_unit]
            qa_report = await flow.score_scene_consistency(
                current_scene_run.scene,
                new_render_units,
                continuity_ledger=_continuity_ledger_from_state(state_data),
            )
            updated_scene_run = SceneRun(
                scene_index=current_scene_run.scene_index,
                scene=current_scene_run.scene,
                render_units=new_render_units,
                approved_video_path=new_unit.artifact.primary_video_path,
                approved_first_frame_png=current_scene_run.approved_first_frame_png,
                approved_last_frame_png=new_unit.artifact.last_frame_png,
                qa_report=qa_report,
            )
            state_data["veo_current_scene_run"] = updated_scene_run
            state_data["veo_current_segment"] = new_unit.artifact
            await state.set_data(state_data)
            await _checkpoint_veo_state(message, state)
            return await _send_current_scene_run(message, state, updated_scene_run, total_scenes=len(plan.scenes))

    await message.answer(f"Повторяю попытку для сцены {current_index}: пересобираю её целиком...")
    return await rebuild_veo_current_scene(message, state)


async def downgrade_veo_current_scene(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None:
        return await message.answer("Нет активной сцены, чтобы переключить её на сборку по коротким фрагментам.")
    scene = _current_scene(plan, current_index)
    downgraded = scene.as_shot_chain()
    plan.scenes[current_index - 1] = downgraded
    state_data["veo_plan"] = plan
    state_data["veo_current_scene_run"] = None
    state_data["veo_current_segment"] = None
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await _checkpoint_veo_state(message, state)
    await message.answer(f"Сцену {current_index} переключил на сборку по коротким фрагментам. Генерирую её заново...")
    return await generate_and_send_current_scene(message, state)


async def split_veo_current_scene(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None:
        return await message.answer("Нет активной сцены для разделения.")
    scene = _current_scene(plan, current_index)
    try:
        first_scene, second_scene = scene.split_into_pair()
    except Exception as exc:
        return await message.answer(f"Эту сцену сейчас нельзя разделить:\n{exc}")

    plan.scenes[current_index - 1:current_index] = [first_scene, second_scene]
    state_data["veo_plan"] = plan
    state_data["veo_current_scene_run"] = None
    state_data["veo_current_segment"] = None
    await state.set_data(state_data)
    await state.set_state(user_states.CreateVideoForm.review_shot)
    await _checkpoint_veo_state(message, state)
    await message.answer(
        f"Сцену {current_index} разделил на две: <code>{first_scene.scene_id}</code> и "
        f"<code>{second_scene.scene_id}</code>. Генерирую первую часть..."
    )
    return await generate_and_send_current_scene(message, state)


async def skip_veo_shot_and_continue(message: Message, state: FSMContext):
    state_data = await state.get_data()
    plan: VeoRenderPlan | None = state_data.get("veo_plan")
    current_index = int(state_data.get("veo_current_scene_index", 1))
    if plan is None:
        return await message.answer("Нет активной сцены для пропуска.")
    try:
        current_scene = _current_scene(plan, current_index)
    except Exception as exc:
        return await message.answer(str(exc))

    logger.info("Skipped Veo scene %s/%s for chat_id=%s", current_index, len(plan.scenes), message.chat.id)
    next_index = current_index + 1
    skipped_indices: list[int] = state_data.get("veo_skipped_indices", [])
    if current_index not in skipped_indices:
        skipped_indices.append(current_index)
        skipped_indices.sort()

    state_data["veo_skipped_indices"] = skipped_indices
    state_data["veo_current_scene_run"] = None
    state_data["veo_current_segment"] = None
    state_data["veo_last_generation_issue"] = None
    state_data["veo_last_generation_rewrite_feedback"] = None
    state_data["veo_current_scene_index"] = next_index
    state_data["veo_current_index"] = next_index
    await state.set_data(state_data)
    await _checkpoint_veo_state(message, state)

    if next_index > len(plan.scenes):
        await message.answer("Последняя сцена пропущена. Собираю финальное видео из одобренных сцен...")
        return await finalize_and_send_veo(message, state)

    await message.answer(
        f"Сцена <code>{current_scene.scene_id}</code> пропущена. Генерирую следующую сцену "
        f"({next_index}/{len(plan.scenes)})..."
    )
    await state.set_state(user_states.CreateVideoForm.review_shot)
    return await generate_and_send_current_scene(message, state)
