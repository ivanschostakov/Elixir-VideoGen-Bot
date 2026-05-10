from __future__ import annotations

import asyncio
import html
import logging

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, Message
from sqlalchemy import delete

from config import PRODUCTIONS_MEDIA_DIR
from src.bot import enums as bot_enums
from src.bot.helpers.actions import run_with_action
from src.bot.helpers.production_prompt import build_production_brief_prompt, build_production_brief_rewrite_prompt
from src.bot.helpers.veo import clip_preview, veo_reference_images_from_state
from src.bot.helpers.veo_resume import VEO_CHECKPOINT_KEY, production_run_has_veo_checkpoint
from src.bot.keyboards import user_keyboards
from src.bot.states import user_states
from src.database import get_session
from src.database.crud import (
    create_production_asset,
    create_production_brief,
    create_production_run,
    get_latest_final_asset_for_brief,
    get_latest_production_run_for_brief,
    get_latest_resumable_production_run,
    get_production_brief,
    get_production_run,
    list_production_assets_for_brief,
    list_production_briefs,
    replace_production_run_personages,
    update_production_brief,
    update_production_run,
)
from src.database.models import ProductionAsset
from src.flow.run_schemas import VeoReferenceImageInput, VeoReferenceType
from src.flow import flow
from src.production.enums import (
    ProductionAssetKind,
    ProductionAssetStatus,
    ProductionBriefStatus,
    ProductionRunStatus,
    ProductionVideoProvider,
)
from src.screenwriter import screenwriter

logger = logging.getLogger(__name__)
_STATUS_UNSET = object()

PRODUCTION_TEXT_FIELDS = (
    "goal",
    "audience",
    "main_hero",
    "main_idea",
    "platform",
    "duration",
    "offer",
    "cta",
    "hook_angle",
    "tone_style",
    "must_show",
    "must_avoid",
)


def new_production_state() -> dict[str, object]:
    return {
        "goal": "",
        "audience": "",
        "main_hero": "",
        "main_idea": "",
        "platform": "",
        "duration": "",
        "offer": "",
        "cta": "",
        "hook_angle": "",
        "tone_style": "",
        "must_show": "",
        "must_avoid": "",
        "veo_script_text": "",
        "veo_reference_images": [],
        "veo_generation_mode": "",
        bot_enums.VIDEO_SCRIPT_FILENAME_KEY: "",
        bot_enums.SELECTED_PERSONAGE_IDS_KEY: [],
        bot_enums.SELECTED_PERSONAGES_KEY: [],
        bot_enums.VIDEO_PROVIDER_KEY: bot_enums.VIDEO_PROVIDER_VEO,
        bot_enums.PRODUCTION_BRIEF_ID_KEY: None,
        bot_enums.PRODUCTION_BRIEF_STATUS_KEY: ProductionBriefStatus.DRAFT.value,
        bot_enums.PRODUCTION_RUN_ID_KEY: None,
        bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY: "",
        bot_enums.PRODUCTION_CONVERSATION_ID_KEY: "",
        bot_enums.PRODUCTION_CREATIVE_CONTEXT_KEY: {},
        bot_enums.PRODUCTION_DOCUMENT_VERSION_KEY: 0,
        bot_enums.PRODUCTION_AVATAR_SPEECH_DRAFT_KEY: {},
        bot_enums.PRODUCTION_FINAL_VIDEO_PATH_KEY: "",
        bot_enums.PRODUCTION_FINAL_CAPTION_KEY: "",
        bot_enums.PRODUCTION_FINAL_ASSET_ID_KEY: None,
        bot_enums.PRODUCTION_REVISION_FEEDBACK_KEY: "",
    }


def production_brief_dir(brief_id: int) -> Path:
    return PRODUCTIONS_MEDIA_DIR / str(brief_id)


def production_run_dir(brief_id: int, run_id: int) -> Path:
    return production_brief_dir(brief_id) / str(run_id)


def current_production_run_dir(state_data: Mapping[str, object]) -> Path | None:
    brief_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    run_id = state_data.get(bot_enums.PRODUCTION_RUN_ID_KEY)
    if not brief_id or not run_id:
        return None
    return production_run_dir(int(brief_id), int(run_id))


async def render_video_root(message: Message, *, edit: bool = True):
    try:
        async with get_session() as session:
            resumable_run = await get_latest_resumable_production_run(session, message.chat.id)
    except Exception:
        logger.exception("Failed to check resumable productions for chat_id=%s", message.chat.id)
        resumable_run = None
    responder = message.edit_text if edit else message.answer
    return await responder(
        "Раздел <b>Видео</b>.\n\n"
        "Можно загрузить <code>.txt</code> сценарий для нового Veo-видео или открыть историю запусков.",
        reply_markup=(
            user_keyboards.video_root_menu_with_resume(resumable_run.id)
            if resumable_run is not None
            else user_keyboards.video_root_menu
        ),
    )


async def render_video_history(message: Message, user_id: int, *, edit: bool = True):
    async with get_session() as session:
        briefs = await list_production_briefs(session, user_id)
        latest_runs = {
            brief.id: await get_latest_production_run_for_brief(session, user_id, brief.id)
            for brief in briefs
        }
    responder = message.edit_text if edit else message.answer
    text = (
        "История видео пока пустая.\n\nЗапустите первый ролик через «Новое видео»."
        if not briefs
        else "Выберите видео из истории, чтобы открыть финал или запустить новую попытку по тому же сценарию."
    )
    return await responder(text, reply_markup=user_keyboards.video_history_menu(briefs, latest_runs))


def production_brief_summary(brief, latest_run) -> str:
    provider_label = bot_enums.VIDEO_PROVIDER_LABELS.get(str(brief.provider or "").strip(), "не выбран")
    run_status = str(getattr(latest_run, "status", "") or "нет запусков")
    script_preview = clip_preview(str(brief.generated_script or ""), limit=240) if getattr(brief, "generated_script", None) else "Пока не сохранён"
    creative_context = getattr(brief, "creative_context", None) or {}
    script_filename = str(creative_context.get("script_filename") or "").strip() or "Без имени"
    selected_personage_ids = list(creative_context.get("selected_personage_ids") or [])
    reference_summaries = list(creative_context.get("reference_summaries") or [])
    return (
        "<b>Видео</b>\n\n"
        f"<b>Сценарий:</b> {html.escape(script_filename)}\n"
        f"<b>Провайдер:</b> {html.escape(provider_label)}\n"
        f"<b>Персонажи:</b> {len(selected_personage_ids)}\n"
        f"<b>Фото-референсы:</b> {len(reference_summaries)}\n"
        f"<b>Статус последнего запуска:</b> <code>{html.escape(run_status)}</code>\n\n"
        f"<b>Превью сценария:</b>\n<code>{html.escape(script_preview)}</code>"
    )


async def render_video_history_brief(message: Message, user_id: int, brief_id: int, *, edit: bool = True):
    async with get_session() as session:
        brief = await get_production_brief(session, user_id, brief_id)
        if brief is None:
            return await render_video_history(message, user_id, edit=edit)
        latest_run = await get_latest_production_run_for_brief(session, user_id, brief_id)
        final_asset = await get_latest_final_asset_for_brief(session, brief_id)
    resumable_run_id = latest_run.id if production_run_has_veo_checkpoint(latest_run) else None
    responder = message.edit_text if edit else message.answer
    return await responder(
        production_brief_summary(brief, latest_run),
        reply_markup=user_keyboards.video_history_brief_menu(
            brief.id,
            has_final_video=final_asset is not None,
            resumable_run_id=resumable_run_id,
        ),
    )


async def send_final_video_from_history(message: Message, user_id: int, brief_id: int):
    async with get_session() as session:
        brief = await get_production_brief(session, user_id, brief_id)
        final_asset = await get_latest_final_asset_for_brief(session, brief_id)
    if brief is None or final_asset is None or not final_asset.file_path:
        return await message.answer("Для этого видео пока нет сохранённого финального файла.")
    final_path = Path(final_asset.file_path)
    if not final_path.exists():
        return await message.answer("Файл финального видео больше не найден на диске.")
    telegram_video_path = await run_with_action(message, flow.prepare_video_for_telegram(final_path), "upload_video")
    return await message.answer_video(
        video=BufferedInputFile(telegram_video_path.read_bytes(), filename=telegram_video_path.name),
        caption=f"Финал по брифу <code>#{brief.id}</code>",
        reply_markup=user_keyboards.video_history_brief_menu(brief.id, has_final_video=True),
    )


async def _write_bytes(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_bytes, content)
    return path


def _reference_summaries(state_data: dict[str, object]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for reference in veo_reference_images_from_state(state_data):
        result.append(
            {
                "filename": reference.filename,
                "reference_type": reference.reference_type.value,
                "instruction": reference.instruction,
            }
        )
    return result


def _brief_payload_from_state(state_data: Mapping[str, object]) -> dict[str, str]:
    return {
        "goal": str(state_data.get("goal") or ""),
        "audience": str(state_data.get("audience") or ""),
        "main_hero": str(state_data.get("main_hero") or ""),
        "main_idea": str(state_data.get("main_idea") or ""),
        "platform": str(state_data.get("platform") or ""),
        "duration": str(state_data.get("duration") or ""),
        "offer": str(state_data.get("offer") or ""),
        "cta": str(state_data.get("cta") or ""),
        "hook_angle": str(state_data.get("hook_angle") or ""),
        "tone_style": str(state_data.get("tone_style") or ""),
        "must_show": str(state_data.get("must_show") or ""),
        "must_avoid": str(state_data.get("must_avoid") or ""),
    }


def _generated_script_assets(assets: Sequence[object]) -> list[object]:
    return [asset for asset in assets if getattr(asset, "asset_kind", None) == ProductionAssetKind.GENERATED_SCRIPT.value]


def _document_version_from_assets(assets: Sequence[object]) -> int:
    version = 0
    for asset in _generated_script_assets(assets):
        provider_metadata = getattr(asset, "provider_metadata", None) or {}
        try:
            version = max(version, int(provider_metadata.get("document_version") or 0))
        except (TypeError, ValueError):
            continue
    if version > 0:
        return version
    return len(_generated_script_assets(assets))


def _next_document_version(assets: Sequence[object]) -> int:
    return _document_version_from_assets(assets) + 1


def _sync_production_brief_state(
    state_data: dict[str, object],
    brief,
    *,
    document_version: int,
):
    creative_context = getattr(brief, "creative_context", None) or {}
    state_data[bot_enums.PRODUCTION_BRIEF_ID_KEY] = brief.id
    state_data[bot_enums.PRODUCTION_BRIEF_STATUS_KEY] = str(getattr(brief, "status", "") or "")
    state_data[bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY] = str(getattr(brief, "generated_script", "") or "")
    state_data["veo_script_text"] = state_data[bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY]
    state_data[bot_enums.PRODUCTION_CONVERSATION_ID_KEY] = str(creative_context.get("conversation_id") or "")
    state_data[bot_enums.PRODUCTION_CREATIVE_CONTEXT_KEY] = creative_context
    state_data[bot_enums.PRODUCTION_DOCUMENT_VERSION_KEY] = document_version
    state_data[bot_enums.VIDEO_SCRIPT_FILENAME_KEY] = str(creative_context.get("script_filename") or "")


async def _persist_generated_script_asset(
    session,
    *,
    user_id: int,
    brief,
    script_text: str,
    source: str,
    document_version: int,
    conversation_id: str | None,
):
    return await create_production_asset(
        session,
        user_id,
        {
            "brief_id": brief.id,
            "run_id": None,
            "provider": getattr(brief, "provider", None),
            "asset_kind": ProductionAssetKind.GENERATED_SCRIPT.value,
            "status": ProductionAssetStatus.READY.value,
            "text_content": script_text,
            "mime_type": "text/plain",
            "provider_metadata": {
                "source": source,
                "document_version": document_version,
                "conversation_id": conversation_id or "",
            },
        },
    )


def _uploaded_script_title(file_name: str, script_text: str) -> str:
    cleaned_name = Path(file_name).stem.strip()
    if cleaned_name:
        return cleaned_name[:255]
    first_line = next((line.strip() for line in script_text.splitlines() if line.strip()), "")
    return first_line[:255] or "Загруженный сценарий"


async def save_uploaded_script_brief(message: Message, state: FSMContext, *, file_name: str, script_text: str):
    state_data = await state.get_data()
    existing_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    creative_context = {
        "script_filename": file_name,
        "selected_personage_ids": list(state_data.get(bot_enums.SELECTED_PERSONAGE_IDS_KEY) or []),
        "reference_summaries": _reference_summaries(state_data),
        "conversation_id": "",
    }
    payload = {
        "status": ProductionBriefStatus.READY.value,
        "provider": bot_enums.VIDEO_PROVIDER_VEO,
        "goal": _uploaded_script_title(file_name, script_text),
        "audience": "",
        "main_hero": "",
        "main_idea": "",
        "platform": "",
        "duration": "",
        "offer": "",
        "cta": "",
        "hook_angle": "",
        "tone_style": "",
        "must_show": "",
        "must_avoid": "",
        "generated_script": script_text,
        "creative_context": creative_context,
    }
    async with get_session() as session:
        brief = await get_production_brief(session, message.chat.id, int(existing_id)) if existing_id else None
        existing_assets = await list_production_assets_for_brief(session, int(existing_id)) if existing_id else []
        document_version = _next_document_version(existing_assets)
        if brief is None:
            brief = await create_production_brief(session, message.chat.id, payload)
        else:
            brief = await update_production_brief(session, brief, **payload)
        await _persist_generated_script_asset(
            session,
            user_id=message.chat.id,
            brief=brief,
            script_text=script_text,
            source="upload",
            document_version=document_version,
            conversation_id=None,
        )
    _sync_production_brief_state(state_data, brief, document_version=document_version)
    state_data[bot_enums.VIDEO_PROVIDER_KEY] = bot_enums.VIDEO_PROVIDER_VEO
    await state.set_data(state_data)
    return brief


def _production_document_caption(brief_id: int, document_version: int) -> str:
    return f"Production-документ по брифу #{brief_id}, версия {document_version}"


def _production_document_preview(brief, *, document_version: int) -> str:
    script_text = str(getattr(brief, "generated_script", "") or "").strip()
    preview = script_text[:1200].strip()
    if script_text and len(script_text) > len(preview):
        preview = f"{preview}\n..."
    status = str(getattr(brief, "status", "") or "draft")
    return (
        "Шаг production-документа убран. Теперь сценарий сразу идёт в Veo-поток.\n\n"
        f"<b>Бриф:</b> <code>#{brief.id}</code>\n"
        f"<b>Статус:</b> <code>{html.escape(status)}</code>\n"
        f"<b>Версия:</b> <code>{document_version}</code>\n\n"
        f"<b>Превью сценария:</b>\n<code>{html.escape(preview or 'Сценарий пока пустой.')}</code>"
    )


async def _send_production_document_file(message: Message, *, brief_id: int, script_text: str, document_version: int):
    filename = f"production_brief_{brief_id}_v{document_version}.txt"
    return await message.answer_document(
        document=BufferedInputFile(script_text.encode("utf-8"), filename=filename),
        caption=_production_document_caption(brief_id, document_version),
        parse_mode=None,
    )


async def ensure_production_brief(
    message: Message,
    state: FSMContext,
    *,
    source: str = "initial",
    rewrite_feedback: str | None = None,
):
    state_data = await state.get_data()
    existing_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    async with get_session() as session:
        brief = await get_production_brief(session, message.chat.id, int(existing_id)) if existing_id else None
        existing_assets = await list_production_assets_for_brief(session, int(existing_id)) if existing_id else []

        if brief is not None and source == "initial" and not rewrite_feedback:
            _sync_production_brief_state(
                state_data,
                brief,
                document_version=_document_version_from_assets(existing_assets),
            )
            await state.set_data(state_data)
            return brief

    if source == "rewrite":
        current_document = str(state_data.get(bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY) or getattr(brief, "generated_script", "") or "").strip()
        if not current_document:
            raise RuntimeError("Нет текущего production-документа для переписывания.")
        prompt = build_production_brief_rewrite_prompt(
            state_data,
            current_document=current_document,
            rewrite_feedback=rewrite_feedback or "",
        )
        existing_context = getattr(brief, "creative_context", None) or {}
        conversation_id = str(
            state_data.get(bot_enums.PRODUCTION_CONVERSATION_ID_KEY)
            or existing_context.get("conversation_id")
            or ""
        ).strip() or None
    else:
        prompt = build_production_brief_prompt(state_data)
        conversation_id = None

    response = await run_with_action(message, screenwriter.send_message(prompt, conversation_id=conversation_id), "typing")
    if isinstance(response, str):
        raise RuntimeError(response)
    script_text = (response.text or "").strip()
    document_version = _next_document_version(existing_assets)
    creative_context = {
        "selected_personage_ids": list(state_data.get(bot_enums.SELECTED_PERSONAGE_IDS_KEY) or []),
        "reference_summaries": _reference_summaries(state_data),
        "conversation_id": response.conversation_id or "",
        "document_version": document_version,
    }
    payload = {
        "status": ProductionBriefStatus.REVIEW.value,
        "provider": str(getattr(brief, "provider", "") or state_data.get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip() or None,
        **_brief_payload_from_state(state_data),
        "generated_script": script_text,
        "creative_context": creative_context,
    }
    async with get_session() as session:
        if brief is None:
            brief = await create_production_brief(session, message.chat.id, payload)
            reference_dir = production_brief_dir(brief.id) / "references"
            for index, reference in enumerate(veo_reference_images_from_state(state_data), start=1):
                extension = Path(reference.filename).suffix or ".jpg"
                saved_path = await _write_bytes(reference_dir / f"reference_{index:02d}{extension}", reference.image_bytes)
                await create_production_asset(
                    session,
                    message.chat.id,
                    {
                        "brief_id": brief.id,
                        "run_id": None,
                        "provider": brief.provider,
                        "asset_kind": ProductionAssetKind.BRIEF_REFERENCE_IMAGE.value,
                        "status": ProductionAssetStatus.READY.value,
                        "file_path": str(saved_path),
                        "mime_type": reference.mime_type,
                        "provider_metadata": {
                            "reference_type": reference.reference_type.value,
                            "instruction": reference.instruction,
                        },
                    },
                )
        else:
            brief = await update_production_brief(session, brief, **payload)
        await _persist_generated_script_asset(
            session,
            user_id=message.chat.id,
            brief=brief,
            script_text=script_text,
            source=source,
            document_version=document_version,
            conversation_id=response.conversation_id,
        )

    _sync_production_brief_state(
        state_data,
        brief,
        document_version=document_version,
    )
    await state.set_data(state_data)
    return brief


async def render_production_document_review(message: Message, state: FSMContext, *, edit: bool = True, note: str | None = None):
    from src.bot.handlers.helpers import _render_video_generation_mode_step, _render_video_script_upload_step

    state_data = await state.get_data()
    prefix = "Шаг production-документа убран.\n\n"
    if note:
        prefix = f"{note}\n\n{prefix}"
    if not str(state_data.get("veo_script_text") or "").strip():
        return await _render_video_script_upload_step(message, state, edit=edit, note=prefix.strip())
    return await _render_video_generation_mode_step(message, state, edit=edit, note=prefix.strip())


async def approve_production_document(message: Message, state: FSMContext):
    state_data = await state.get_data()
    brief_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    if not brief_id:
        raise RuntimeError("Нет сценария для запуска.")
    async with get_session() as session:
        brief = await get_production_brief(session, message.chat.id, int(brief_id))
        if brief is None:
            raise RuntimeError("Сохранённый сценарий не найден.")
        brief = await update_production_brief(session, brief, status=ProductionBriefStatus.READY.value)
    state_data[bot_enums.PRODUCTION_BRIEF_STATUS_KEY] = ProductionBriefStatus.READY.value
    await state.set_data(state_data)
    return brief


def current_provider(state_data: Mapping[str, object]) -> ProductionVideoProvider:
    raw_provider = str(state_data.get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip()
    if not raw_provider:
        return ProductionVideoProvider.VEO
    return ProductionVideoProvider(raw_provider)


def current_run_settings(state_data: Mapping[str, object], *, revision_feedback: str | None = None) -> dict[str, Any]:
    settings = {
        "generation_mode": str(state_data.get("veo_generation_mode") or "").strip() or None,
        "selected_personage_ids": list(state_data.get(bot_enums.SELECTED_PERSONAGE_IDS_KEY) or []),
    }
    if revision_feedback and revision_feedback.strip():
        settings["revision_feedback"] = revision_feedback.strip()
    return settings


async def _replace_brief_reference_assets(session, *, user_id: int, brief, reference_images: list[VeoReferenceImageInput]):
    await session.execute(
        delete(ProductionAsset).where(
            ProductionAsset.brief_id == brief.id,
            ProductionAsset.asset_kind == ProductionAssetKind.BRIEF_REFERENCE_IMAGE.value,
        )
    )
    reference_dir = production_brief_dir(brief.id) / "references"
    for index, reference in enumerate(reference_images, start=1):
        extension = Path(reference.filename).suffix or ".jpg"
        saved_path = await _write_bytes(reference_dir / f"reference_{index:02d}{extension}", reference.image_bytes)
        await create_production_asset(
            session,
            user_id,
            {
                "brief_id": brief.id,
                "run_id": None,
                "provider": brief.provider,
                "asset_kind": ProductionAssetKind.BRIEF_REFERENCE_IMAGE.value,
                "status": ProductionAssetStatus.READY.value,
                "file_path": str(saved_path),
                "mime_type": reference.mime_type,
                "provider_metadata": {
                    "reference_type": reference.reference_type.value,
                    "instruction": reference.instruction,
                },
            },
        )


async def create_run_from_state(message: Message, state: FSMContext, *, revision_feedback: str | None = None):
    state_data = await state.get_data()
    brief_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    if not brief_id:
        raise RuntimeError("Не найден сохранённый сценарий. Загрузите .txt и начните заново.")
    provider = current_provider(state_data)
    async with get_session() as session:
        brief = await get_production_brief(session, message.chat.id, int(brief_id))
        if brief is None:
            raise RuntimeError("Сохранённый сценарий не найден.")
        creative_context = dict(getattr(brief, "creative_context", None) or {})
        creative_context["selected_personage_ids"] = [
            int(item) for item in state_data.get(bot_enums.SELECTED_PERSONAGE_IDS_KEY) or []
        ]
        creative_context["reference_summaries"] = _reference_summaries(state_data)
        creative_context["script_filename"] = str(state_data.get(bot_enums.VIDEO_SCRIPT_FILENAME_KEY) or creative_context.get("script_filename") or "")
        conversation_id = str(
            state_data.get(bot_enums.PRODUCTION_CONVERSATION_ID_KEY)
            or creative_context.get("conversation_id")
            or ""
        ).strip()
        if conversation_id:
            creative_context["conversation_id"] = conversation_id
        await _replace_brief_reference_assets(session, user_id=message.chat.id, brief=brief, reference_images=veo_reference_images_from_state(state_data))
        run = await create_production_run(
            session,
            user_id=message.chat.id,
            brief_id=brief.id,
            provider=provider.value,
            status=ProductionRunStatus.CREATED.value,
            settings_json=current_run_settings(state_data, revision_feedback=revision_feedback),
        )
        await replace_production_run_personages(session, run.id, [int(item) for item in state_data.get(bot_enums.SELECTED_PERSONAGE_IDS_KEY) or []])
        await update_production_brief(
            session,
            brief,
            provider=provider.value,
            status=ProductionBriefStatus.READY.value,
            creative_context=creative_context,
            generated_script=str(state_data.get("veo_script_text") or getattr(brief, "generated_script", "") or ""),
        )

    state_data[bot_enums.PRODUCTION_RUN_ID_KEY] = run.id
    state_data[bot_enums.PRODUCTION_FINAL_VIDEO_PATH_KEY] = ""
    state_data[bot_enums.PRODUCTION_FINAL_CAPTION_KEY] = ""
    state_data[bot_enums.PRODUCTION_FINAL_ASSET_ID_KEY] = None
    state_data[bot_enums.PRODUCTION_REVISION_FEEDBACK_KEY] = revision_feedback or ""
    state_data[bot_enums.PRODUCTION_CREATIVE_CONTEXT_KEY] = creative_context
    await state.set_data(state_data)
    return run


async def persist_text_asset_for_current_run(
    message: Message,
    state: FSMContext,
    *,
    asset_kind: ProductionAssetKind,
    text_content: str,
    mime_type: str = "text/plain",
    provider_metadata: dict[str, Any] | None = None,
):
    state_data = await state.get_data()
    brief_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    run_id = state_data.get(bot_enums.PRODUCTION_RUN_ID_KEY)
    if not brief_id or not run_id:
        return None
    async with get_session() as session:
        return await create_production_asset(
            session,
            message.chat.id,
            {
                "brief_id": int(brief_id),
                "run_id": int(run_id),
                "provider": str(state_data.get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip() or None,
                "asset_kind": asset_kind.value,
                "status": ProductionAssetStatus.READY.value,
                "text_content": text_content,
                "mime_type": mime_type,
                "provider_metadata": provider_metadata,
            },
        )


async def persist_file_asset_for_current_run(
    message: Message,
    state: FSMContext,
    *,
    asset_kind: ProductionAssetKind,
    source_path: str | Path,
    target_filename: str | None = None,
    mime_type: str | None = None,
    provider_metadata: dict[str, Any] | None = None,
):
    state_data = await state.get_data()
    brief_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    run_id = state_data.get(bot_enums.PRODUCTION_RUN_ID_KEY)
    if not brief_id or not run_id:
        return None

    source = Path(source_path)
    if not source.exists():
        return None
    run_dir = production_run_dir(int(brief_id), int(run_id))
    filename = target_filename or source.name
    target_path = run_dir / filename
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != target_path.resolve():
        source_bytes = await asyncio.to_thread(source.read_bytes)
        await asyncio.to_thread(target_path.write_bytes, source_bytes)
    async with get_session() as session:
        return await create_production_asset(
            session,
            message.chat.id,
            {
                "brief_id": int(brief_id),
                "run_id": int(run_id),
                "provider": str(state_data.get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip() or None,
                "asset_kind": asset_kind.value,
                "status": ProductionAssetStatus.READY.value,
                "file_path": str(target_path),
                "mime_type": mime_type,
                "provider_metadata": provider_metadata,
            },
        )


async def set_run_status_for_current_state(
    message: Message,
    state: FSMContext,
    *,
    status: ProductionRunStatus,
    last_error: str | None | object = _STATUS_UNSET,
    final_asset_id: int | None | object = _STATUS_UNSET,
):
    state_data = await state.get_data()
    run_id = state_data.get(bot_enums.PRODUCTION_RUN_ID_KEY)
    if not run_id:
        return None
    async with get_session() as session:
        run = await get_production_run(session, message.chat.id, int(run_id))
        if run is None:
            return None
        changes: dict[str, Any] = {"status": status.value}
        if last_error is not _STATUS_UNSET:
            changes["last_error"] = last_error
        if final_asset_id is not _STATUS_UNSET:
            changes["final_asset_id"] = final_asset_id
        updated_run = await update_production_run(session, run, **changes)
        if status == ProductionRunStatus.FAILED and isinstance(last_error, str) and last_error.strip():
            await create_production_asset(
                session,
                message.chat.id,
                {
                    "brief_id": int(state_data[bot_enums.PRODUCTION_BRIEF_ID_KEY]),
                    "run_id": int(run_id),
                    "provider": str(state_data.get(bot_enums.VIDEO_PROVIDER_KEY) or "").strip() or None,
                    "asset_kind": ProductionAssetKind.ERROR_LOG.value,
                    "status": ProductionAssetStatus.READY.value,
                    "text_content": last_error.strip(),
                    "mime_type": "text/plain",
                    "provider_metadata": {"run_status": status.value},
                },
            )
        return updated_run


async def prepare_final_review(message: Message, state: FSMContext, *, video_path: str | Path, caption: str, provider_metadata: dict[str, Any] | None = None):
    final_provider_metadata = dict(provider_metadata or {})
    final_provider_metadata["caption"] = caption
    asset = await persist_file_asset_for_current_run(
        message,
        state,
        asset_kind=ProductionAssetKind.FINAL_VIDEO,
        source_path=video_path,
        target_filename=Path(video_path).name,
        mime_type="video/mp4",
        provider_metadata=final_provider_metadata,
    )
    state_data = await state.get_data()
    state_data[bot_enums.PRODUCTION_FINAL_VIDEO_PATH_KEY] = str(getattr(asset, "file_path", "") or video_path)
    state_data[bot_enums.PRODUCTION_FINAL_CAPTION_KEY] = caption
    state_data[bot_enums.PRODUCTION_FINAL_ASSET_ID_KEY] = getattr(asset, "id", None)
    await state.set_data(state_data)
    await set_run_status_for_current_state(
        message,
        state,
        status=ProductionRunStatus.REVIEW,
        final_asset_id=getattr(asset, "id", None),
    )
    await state.set_state(user_states.CreateVideoForm.final_review)
    return asset


async def cleanup_production_run_shots_after_final(
    message: Message,
    state: FSMContext,
    *,
    keep_paths: Sequence[str | Path],
):
    state_data = await state.get_data()
    brief_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    run_id = state_data.get(bot_enums.PRODUCTION_RUN_ID_KEY)
    if not brief_id or not run_id:
        return None

    run_dir = production_run_dir(int(brief_id), int(run_id))
    keep_resolved = {Path(path).resolve() for path in keep_paths if path}

    def _cleanup_files():
        if not run_dir.exists():
            return
        for path in run_dir.rglob("*"):
            if not (path.is_file() or path.is_symlink()):
                continue
            try:
                if path.resolve() not in keep_resolved:
                    path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Failed to delete production intermediate file: %s", path)
        directories = [path for path in run_dir.rglob("*") if path.is_dir()]
        for path in sorted(directories, key=lambda item: len(item.parts), reverse=True):
            try:
                path.rmdir()
            except OSError:
                continue

    await asyncio.to_thread(_cleanup_files)

    async with get_session() as session:
        await session.execute(
            delete(ProductionAsset).where(
                ProductionAsset.run_id == int(run_id),
                ProductionAsset.asset_kind == ProductionAssetKind.VEO_SCENE_VIDEO.value,
            )
        )
        run = await get_production_run(session, message.chat.id, int(run_id))
        if run is None:
            return None
        metadata = dict(getattr(run, "provider_metadata_json", None) or {})
        metadata.pop(VEO_CHECKPOINT_KEY, None)
        return await update_production_run(session, run, provider_metadata_json=metadata)


async def approve_final_video(message: Message, state: FSMContext):
    await set_run_status_for_current_state(message, state, status=ProductionRunStatus.APPROVED)
    await message.answer("Финальное видео утверждено и сохранено в истории.", reply_markup=user_keyboards.main_menu)
    await state.clear()


async def load_brief_into_state(state: FSMContext, brief) -> dict[str, object]:
    state_data = new_production_state()
    for field_name in PRODUCTION_TEXT_FIELDS:
        state_data[field_name] = str(getattr(brief, field_name) or "")
    state_data[bot_enums.VIDEO_PROVIDER_KEY] = str(getattr(brief, "provider", "") or bot_enums.VIDEO_PROVIDER_VEO)
    state_data[bot_enums.PRODUCTION_BRIEF_ID_KEY] = brief.id
    state_data[bot_enums.PRODUCTION_BRIEF_STATUS_KEY] = str(getattr(brief, "status", "") or "")
    state_data[bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY] = str(getattr(brief, "generated_script", "") or "")
    state_data["veo_script_text"] = state_data[bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY]
    creative_context = getattr(brief, "creative_context", None) or {}
    state_data[bot_enums.PRODUCTION_CREATIVE_CONTEXT_KEY] = creative_context
    state_data[bot_enums.PRODUCTION_CONVERSATION_ID_KEY] = str(creative_context.get("conversation_id") or "")
    state_data[bot_enums.VIDEO_SCRIPT_FILENAME_KEY] = str(creative_context.get("script_filename") or "")
    state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = list(creative_context.get("selected_personage_ids") or [])
    async with get_session() as session:
        assets = await list_production_assets_for_brief(session, brief.id)
        latest_run = await get_latest_production_run_for_brief(session, brief.user_id, brief.id)
    state_data[bot_enums.PRODUCTION_DOCUMENT_VERSION_KEY] = _document_version_from_assets(assets)
    latest_settings = getattr(latest_run, "settings_json", None) or {}
    if latest_run is not None and getattr(latest_run, "provider", None):
        state_data[bot_enums.VIDEO_PROVIDER_KEY] = str(latest_run.provider or "")
    if latest_settings:
        state_data["veo_generation_mode"] = str(latest_settings.get("generation_mode") or "")
        latest_selected_ids = [int(item) for item in latest_settings.get("selected_personage_ids") or []]
        if latest_selected_ids:
            state_data[bot_enums.SELECTED_PERSONAGE_IDS_KEY] = latest_selected_ids
    reference_images: list[VeoReferenceImageInput] = []
    for asset in assets:
        if asset.asset_kind != ProductionAssetKind.BRIEF_REFERENCE_IMAGE.value or not asset.file_path:
            continue
        asset_path = Path(asset.file_path)
        if not asset_path.exists():
            continue
        provider_metadata = asset.provider_metadata or {}
        try:
            reference_images.append(
                VeoReferenceImageInput(
                    filename=asset_path.name,
                    instruction=str(provider_metadata.get("instruction") or "").strip(),
                    mime_type=str(asset.mime_type or "image/jpeg"),
                    image_bytes=asset_path.read_bytes(),
                    reference_type=VeoReferenceType(str(provider_metadata.get("reference_type") or "asset")),
                )
            )
        except Exception:
            continue
    state_data["veo_reference_images"] = reference_images
    await state.set_data(state_data)
    return state_data


class BaseProducer:
    provider: ProductionVideoProvider

    def apply_state(self, state_data: dict[str, object]) -> dict[str, object]:
        state_data[bot_enums.VIDEO_PROVIDER_KEY] = self.provider.value
        return state_data

    async def start(self, message: Message, state: FSMContext):
        raise NotImplementedError


class VeoProducer(BaseProducer):
    provider = ProductionVideoProvider.VEO

    async def start(self, message: Message, state: FSMContext):
        from src.bot.helpers.veo_flow import start_veo_generation

        return await start_veo_generation(message, state)


PRODUCERS: dict[str, BaseProducer] = {
    ProductionVideoProvider.VEO.value: VeoProducer(),
}


def producer_for(provider: str | ProductionVideoProvider) -> BaseProducer:
    key = provider.value if isinstance(provider, ProductionVideoProvider) else str(provider or "").strip()
    if key not in PRODUCERS:
        raise RuntimeError("Неизвестный генератор.")
    return PRODUCERS[key]
