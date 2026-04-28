import hashlib
import html

from pathlib import Path
from typing import Any, Mapping

from src.flow.run_schemas import (
    CharacterBible,
    ContinuityLedger,
    RenderUnit,
    ScenePlan,
    SceneQualityCheck,
    SceneRun,
    StyleBible,
    VeoReferenceImageInput,
    VeoReferenceType,
    VeoSceneGenerationMode,
)

VEO_MAX_ASSET_REFERENCE_IMAGES = 3


def veo_reference_images_from_state(state_data: dict[str, Any]) -> list[VeoReferenceImageInput]:
    reference_images: list[VeoReferenceImageInput] = []
    for item in state_data.get("veo_reference_images") or []:
        try: reference_images.append(item if isinstance(item, VeoReferenceImageInput) else VeoReferenceImageInput.model_validate(item))
        except Exception: continue
    return reference_images


def partition_veo_references(reference_images: list[VeoReferenceImageInput]) -> tuple[list[VeoReferenceImageInput], list[VeoReferenceImageInput]]:
    asset_references: list[VeoReferenceImageInput] = []
    style_references: list[VeoReferenceImageInput] = []
    for reference in reference_images:
        if reference.reference_type is VeoReferenceType.STYLE: style_references.append(reference)
        else: asset_references.append(reference)
    return asset_references, style_references


def dedupe_veo_reference_images(reference_images: list[VeoReferenceImageInput]) -> list[VeoReferenceImageInput]:
    result: list[VeoReferenceImageInput] = []
    seen: set[tuple[str, str]] = set()
    for reference in reference_images:
        digest = hashlib.sha256(reference.image_bytes).hexdigest()
        key = (digest, reference.reference_type.value)
        if key in seen: continue
        seen.add(key)
        result.append(reference)
    return result


def limit_veo_asset_references(reference_images: list[VeoReferenceImageInput], *, max_references: int = VEO_MAX_ASSET_REFERENCE_IMAGES) -> list[VeoReferenceImageInput]:
    asset_references, _ = partition_veo_references(reference_images)
    if max_references <= 0: return []
    return dedupe_veo_reference_images(asset_references)[:max_references]


def veo_asset_references_for_generation(state_data: dict[str, Any], *, include_selected_personages: bool = False) -> list[VeoReferenceImageInput]:
    reference_images = veo_reference_images_from_state(state_data)
    asset_references, _ = partition_veo_references(reference_images)
    if include_selected_personages:
        asset_references = [*selected_personage_photo_references_from_state(state_data), *asset_references]
    return limit_veo_asset_references(asset_references)


def parse_veo_reference_caption(caption: str | None) -> tuple[VeoReferenceType, str]:
    cleaned = " ".join((caption or "").strip().split())
    lowered = cleaned.lower()
    if lowered.startswith("style:"): return VeoReferenceType.STYLE, cleaned[len("style:"):].strip()
    if lowered.startswith("стиль:"): return VeoReferenceType.STYLE, cleaned[len("стиль:"):].strip()
    if lowered.startswith("asset:"): return VeoReferenceType.ASSET, cleaned[len("asset:"):].strip()
    if lowered.startswith("объект:"): return VeoReferenceType.ASSET, cleaned[len("объект:"):].strip()
    if lowered.startswith("ассет:"): return VeoReferenceType.ASSET, cleaned[len("ассет:"):].strip()
    return VeoReferenceType.ASSET, cleaned


def clip_preview(value: str, limit: int = 180) -> str:
    normalized = " ".join((value or "").split())
    if len(normalized) > limit: return f"{normalized[:limit - 3]}..."
    return normalized


def character_bibles_from_state(state_data: dict[str, Any]) -> list[CharacterBible]:
    result: list[CharacterBible] = []
    for item in state_data.get("selected_personages") or []:
        if not isinstance(item, Mapping): continue
        try:
            result.append(
                CharacterBible(
                    character_id=int(item["id"]) if item.get("id") is not None else None,
                    name=str(item.get("name") or "").strip(),
                    role=item.get("role"),
                    appearance=item.get("appearance"),
                    clothing=item.get("clothing"),
                    age_marker=item.get("age_marker"),
                    personality=item.get("personality"),
                    voice_style=item.get("voice_style"),
                    signature_gestures=item.get("signature_gestures"),
                    props=item.get("props"),
                    source="saved_personage",
                    continuity_non_negotiables=[
                        value
                        for value in (
                            item.get("age_marker"),
                            item.get("clothing"),
                            item.get("voice_style"),
                            item.get("boundaries"),
                        )
                        if isinstance(value, str) and value.strip()
                    ],
                )
            )
        except Exception: continue
    return result


def selected_personage_photo_references_from_state(state_data: dict[str, Any]) -> list[VeoReferenceImageInput]:
    result: list[VeoReferenceImageInput] = []
    for item in state_data.get("selected_personages") or []:
        if not isinstance(item, Mapping): continue
        photo_path_raw = str(item.get("photo_path") or "").strip()
        if not photo_path_raw: continue
        photo_path = Path(photo_path_raw)
        if not photo_path.exists(): continue

        try: image_bytes = photo_path.read_bytes()
        except OSError: continue
        if not image_bytes: continue

        name = str(item.get("name") or "personage").strip() or "personage"
        appearance = str(item.get("appearance") or "").strip()
        clothing = str(item.get("clothing") or "").strip()
        instruction_parts = [f"Use this saved reference photo as the exact visual identity for character {name} in the first generated scene whenever this character appears."]
        if appearance: instruction_parts.append(f"Preserve appearance: {appearance}.")
        if clothing: instruction_parts.append(f"Preserve clothing: {clothing}.")

        try:
            result.append(
                VeoReferenceImageInput(
                    filename=photo_path.name,
                    instruction=" ".join(instruction_parts),
                    mime_type="image/png",
                    image_bytes=image_bytes,
                    reference_type=VeoReferenceType.ASSET,
                )
            )
        except Exception: continue
    return result


def style_bible_from_references(reference_images: list[VeoReferenceImageInput]) -> StyleBible:
    _, style_references = partition_veo_references(reference_images)
    source_notes = [reference.instruction for reference in style_references]
    if not source_notes: return StyleBible()
    summary = "Preserve a unified visual language across all scenes based on the uploaded style references."
    mood = "; ".join(source_notes[:2])
    return StyleBible(summary=summary, mood=mood, source_notes=source_notes)


def build_veo_reference_context(reference_images: list[VeoReferenceImageInput]) -> str:
    asset_references, style_references = partition_veo_references(reference_images)
    blocks: list[str] = []

    if asset_references:
        lines = ["PHOTO ASSET REFERENCES:", "Treat these as hard continuity constraints whenever relevant."]
        for index, reference in enumerate(asset_references, start=1): lines.append(f"{index}. ASSET: {reference.instruction}")
        lines.append("Preserve outfit, object identity, materials, colors, props, and hero products exactly when they appear.")
        blocks.append("\n".join(lines))

    if style_references:
        lines = ["STYLE BIBLE SOURCE NOTES:", "These style notes must become text-only style anchors in the plan."]
        for index, reference in enumerate(style_references, start=1): lines.append(f"{index}. STYLE: {reference.instruction}")
        lines.append("Use these notes for palette, grade, light, texture, atmosphere, and camera taste without copying unrelated objects.")
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks).strip()


def build_character_bible_context(character_bibles: list[CharacterBible]) -> str:
    if not character_bibles: return ""
    lines = ["CHARACTER BIBLES TO PRESERVE:"]
    for index, character in enumerate(character_bibles, start=1):
        lines.append(f"Character {index}:")
        for anchor in character.continuity_anchor_lines(): lines.append(f"- {anchor}")
    return "\n".join(lines)


def build_style_bible_context(style_bible: StyleBible) -> str:
    lines = ["PROJECT STYLE BIBLE:"]
    for line in style_bible.anchor_lines(): lines.append(f"- {line}")
    return "\n".join(lines)


def build_veo_plan_source(script_text: str, reference_images: list[VeoReferenceImageInput], character_bibles: list[CharacterBible] | None = None) -> str:
    script = (script_text or "").strip()
    style_bible = style_bible_from_references(reference_images)
    blocks = [script]
    character_block = build_character_bible_context(character_bibles or [])
    if character_block: blocks.append(character_block)
    blocks.append(build_style_bible_context(style_bible))
    reference_block = build_veo_reference_context(reference_images)
    if reference_block: blocks.append(reference_block)
    return "\n\n".join(block for block in blocks if block).strip()


def build_veo_input_status(state_data: dict[str, Any]) -> str:
    script_text = (state_data.get("veo_script_text") or "").strip()
    reference_images = veo_reference_images_from_state(state_data)
    character_bibles = character_bibles_from_state(state_data)
    asset_references, style_references = partition_veo_references(reference_images)
    status_lines = [
        f"Сценарий: {'загружен' if script_text else 'не загружен'}",
        f"Предметные референсы: {len(asset_references)}",
        f"Стилевые референсы: {len(style_references)}",
        f"Сохранённые персонажи: {len(character_bibles)}",
    ]
    if reference_images:
        for index, reference in enumerate(reference_images[-3:], start=max(1, len(reference_images) - 2)):
            kind = "стилевой референс" if reference.reference_type is VeoReferenceType.STYLE else "визуальный референс"
            status_lines.append(f"{index}. {kind} — {html.escape(clip_preview(reference.instruction, limit=90))}")
        if len(reference_images) > 3: status_lines.append(f"... и ещё {len(reference_images) - 3}")
    status_lines.append("")
    status_lines.append("Можно добавить ещё фото или перейти к следующему шагу.")
    return "\n".join(status_lines)


def scene_mode_badge(scene: ScenePlan) -> str:
    if scene.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN: return "Непрерывная сцена с автоматическим продолжением"
    return "Сборка от последнего кадра предыдущего фрагмента"


def _format_quality_gate(qa_report: SceneQualityCheck) -> str:
    checks = [
        ("Одинаковый голос", qa_report.same_voice),
        ("Одинаковый персонаж", qa_report.same_face),
        ("Сохранена локация", qa_report.same_location),
        ("Сохранён стиль", qa_report.style_match),
        ("Липсинк", qa_report.lip_sync_ok),
        ("Без лишних людей и объектов", qa_report.no_extra_people_or_objects),
    ]
    parts: list[str] = []
    for label, value in checks:
        if value: parts.append(f"{label}: ок")
        elif value is False: parts.append(f"{label}: проблема")
        else: parts.append(f"{label}: проверить вручную")
    if qa_report.issues: parts.append("Замечания: " + "; ".join(qa_report.issues))
    return "\n".join(parts)


def veo_scene_caption(scene_run: SceneRun, total_scenes: int) -> str:
    scene = scene_run.scene
    qa_status_map = {
        "pending_manual_review": "нужна ручная проверка",
        "failed_checks": "есть замечания",
        "passed": "проверки пройдены",
    }
    return (
        f"🎬 Сцена <b>{scene_run.scene_index}/{total_scenes}</b>\n"
        f"<b>Код сцены:</b> <code>{html.escape(scene.scene_id)}</code>\n"
        f"<b>Способ сборки:</b> {html.escape(scene_mode_badge(scene))}\n"
        f"<b>Длительность по плану:</b> {scene.target_duration_sec} сек.\n"
        f"<b>Проверка:</b> {qa_status_map.get(scene_run.qa_report.status, scene_run.qa_report.status)}\n"
        "Проверьте, что сцена смотрится цельно: не съезжает голос, персонажи, локация и переходы между фрагментами.\n"
        "Если всё хорошо, сцену можно принять. Если нет, можно попросить правки или пересобрать её."
    )


def veo_scene_prompt_message(scene_run: SceneRun, total_scenes: int) -> str:
    scene = scene_run.scene
    unit_label_map = {
        "base": "старт сцены",
        "extension": "продолжение сцены",
        "rollover": "новый старт от последнего кадра",
        "shot": "короткий фрагмент",
    }
    prompt_chunks: list[str] = [
        f"📝 Сцена {scene_run.scene_index}/{total_scenes}: {scene.scene_id}",
        f"О чём сцена: {scene.purpose}",
        f"Способ сборки: {scene_mode_badge(scene)}",
    ]
    if scene.voice_lock:
        prompt_chunks.append("Что важно по голосу и речи:")
        prompt_chunks.append(f"- Персонаж: {scene.voice_lock.speaker}")
        if scene.voice_lock.language: prompt_chunks.append(f"- Язык: {scene.voice_lock.language}")
        if scene.voice_lock.tone: prompt_chunks.append(f"- Тон: {scene.voice_lock.tone}")
        if scene.voice_lock.accent: prompt_chunks.append(f"- Акцент: {scene.voice_lock.accent}")
        if scene.voice_lock.delivery: prompt_chunks.append(f"- Подача: {scene.voice_lock.delivery}")
        for line in scene.voice_lock.locked_lines: prompt_chunks.append(f"- Точная реплика: {line}")
    if scene.continuity_anchors:
        prompt_chunks.append("Что важно сохранить между фрагментами:")
        prompt_chunks.extend(scene.continuity_anchors)

    prompt_chunks.append("Что уже собрано:")
    for unit in scene_run.render_units: prompt_chunks.append(f"- {unit.unit_index}. {unit_label_map.get(unit.kind.value, unit.kind.value)}")
    prompt_chunks.append("На что смотреть при проверке:")
    prompt_chunks.append(_format_quality_gate(scene_run.qa_report))
    safe_text = html.escape("\n".join(prompt_chunks))
    if len(safe_text) > 3800: safe_text = f"{safe_text[:3797]}..."
    return f"<pre>{safe_text}</pre>"


def _format_reason_for_caption(reason: str | None, limit: int) -> str | None:
    cleaned = "\n".join(line.strip() for line in str(reason or "").splitlines() if line.strip())
    if not cleaned: return None
    if len(cleaned) > limit: cleaned = f"{cleaned[:limit - 3]}..."
    return html.escape(cleaned)


def veo_pending_scene_caption(scene: ScenePlan, scene_index: int, total_scenes: int, reason: str | None = None) -> str:
    scene_preview = clip_preview(scene.purpose, limit=260)
    safe_preview = html.escape(scene_preview or "(empty)")
    text = (
        f"⚠️ Для сцены <b>{scene_index}/{total_scenes}</b> Veo не вернул видео.\n"
        "Можно повторить последний шаг, пересобрать сцену целиком, попросить правки, "
        "собрать сцену по коротким фрагментам, разделить её на части или пропустить.\n\n"
        f"<b>Кратко о сцене:</b>\n<code>{safe_preview}</code>"
    )
    reason_preview = _format_reason_for_caption(reason, limit=700)
    if reason_preview: text += f"\n\n<b>Причина:</b>\n{reason_preview}"
    return text


def veo_pending_scene_generation_error_caption(scene: ScenePlan, scene_index: int, total_scenes: int, reason: str | None = None, auto_rewrite_on_retry: bool = False) -> str:
    scene_preview = clip_preview(scene.purpose, limit=260)
    safe_preview = html.escape(scene_preview or "(empty)")
    text = (
        f"⚠️ Ошибка генерации для сцены <b>{scene_index}/{total_scenes}</b>.\n"
        "Можно повторить последний шаг, пересобрать сцену целиком, внести правки, "
        "собрать сцену по коротким фрагментам, разделить её на части или пропустить.\n\n"
        f"<b>Кратко о сцене:</b>\n<code>{safe_preview}</code>"
    )
    if auto_rewrite_on_retry: text += "\n\n<i>При повторе бот сначала попробует автоматически переписать запрос с учетом причины блокировки.</i>"
    reason_preview = _format_reason_for_caption(reason, limit=1200)
    if reason_preview: text += f"\n\n<b>Подробности:</b>\n{reason_preview}"
    return text


def format_scene_status_line(scene: ScenePlan, ledger: ContinuityLedger | None = None) -> str:
    previous = ledger.previous_scene_id if ledger else None
    previous_text = previous or "нет"
    return (
        f"Сцена {scene.scene_id}: {scene_mode_badge(scene)}; "
        f"длительность={scene.target_duration_sec}с; предыдущая сцена={previous_text}"
    )


def veo_is_no_video_error(error: Exception | str) -> bool:
    message = str(error).lower()
    return (
        "did not return any generated videos for this shot" in message
        or "did not return any generated videos for this scene" in message
        or "without downloadable bytes" in message
        or "не вернул ни одного видео для этого шота" in message
        or "не вернул ни одного видео для этой сцены" in message
        or "без доступных для скачивания байтов" in message
        or "вернул пустой файл шота" in message
        or "вернул пустой файл сцены" in message
    )
