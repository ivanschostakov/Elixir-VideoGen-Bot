from __future__ import annotations

import asyncio

from pathlib import Path
from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from config import PRODUCTIONS_MEDIA_DIR
from src.bot import enums as bot_enums
from src.database import get_session
from src.database.crud import get_production_run, update_production_run
from src.flow.run_schemas import (
    ContinuityLedger,
    RenderUnit,
    RenderUnitKind,
    SceneQualityCheck,
    SceneRun,
    VeoRenderPlan,
    VeoRenderRequest,
    VeoSegmentArtifact,
)

VEO_CHECKPOINT_KEY = "veo_checkpoint"
VEO_CHECKPOINT_VERSION = 1


def production_run_has_veo_checkpoint(run: object | None) -> bool:
    if run is None or getattr(run, "final_asset_id", None):
        return False
    metadata = getattr(run, "provider_metadata_json", None) or {}
    checkpoint = metadata.get(VEO_CHECKPOINT_KEY) if isinstance(metadata, dict) else None
    return isinstance(checkpoint, dict) and bool(checkpoint.get("plan"))


def veo_checkpoint_from_run(run: object | None) -> dict[str, Any] | None:
    if not production_run_has_veo_checkpoint(run):
        return None
    metadata = getattr(run, "provider_metadata_json", None) or {}
    checkpoint = metadata.get(VEO_CHECKPOINT_KEY)
    return checkpoint if isinstance(checkpoint, dict) else None


def _checkpoint_dir(brief_id: int, run_id: int) -> Path:
    return PRODUCTIONS_MEDIA_DIR / str(brief_id) / str(run_id) / "checkpoint"


def _safe_name(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in value.strip())
    return cleaned[:80] or "scene"


async def _write_frame(path: Path, content: bytes | None) -> str | None:
    if content is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_bytes, content)
    return str(path)


def _read_frame(path_value: object, *, label: str) -> bytes:
    path = Path(str(path_value or ""))
    if not path.exists():
        raise RuntimeError(f"Не удалось восстановить production: отсутствует checkpoint-файл {label}.")
    return path.read_bytes()


async def _serialize_artifact(artifact: VeoSegmentArtifact, frame_dir: Path, prefix: str) -> dict[str, Any]:
    return {
        "segment_index": artifact.segment_index,
        "request": artifact.request.model_dump(mode="json"),
        "primary_video_path": str(artifact.primary_video_path),
        "first_frame_path": await _write_frame(frame_dir / f"{prefix}_first.png", artifact.first_frame_png),
        "mid_frame_path": await _write_frame(frame_dir / f"{prefix}_mid.png", artifact.mid_frame_png),
        "last_frame_path": await _write_frame(frame_dir / f"{prefix}_last.png", artifact.last_frame_png),
        "scene_id": artifact.scene_id,
        "unit_kind": artifact.unit_kind.value,
        "duration_seconds": artifact.duration_seconds,
    }


def _restore_artifact(payload: dict[str, Any]) -> VeoSegmentArtifact:
    video_path = Path(str(payload.get("primary_video_path") or ""))
    if not video_path.exists():
        raise RuntimeError(f"Не удалось восстановить production: видеофайл сцены не найден: {video_path}")
    return VeoSegmentArtifact(
        segment_index=int(payload.get("segment_index") or 1),
        request=VeoRenderRequest.model_validate(payload.get("request") or {}),
        primary_generated=None,
        primary_video_path=video_path,
        first_frame_png=_read_frame(payload.get("first_frame_path"), label="first frame"),
        mid_frame_png=_read_frame(payload.get("mid_frame_path"), label="mid frame"),
        last_frame_png=_read_frame(payload.get("last_frame_path"), label="last frame"),
        scene_id=str(payload.get("scene_id") or "") or None,
        unit_kind=RenderUnitKind(str(payload.get("unit_kind") or RenderUnitKind.SHOT.value)),
        duration_seconds=payload.get("duration_seconds"),
    )


async def _serialize_scene_run(scene_run: SceneRun, checkpoint_dir: Path, slot: str) -> dict[str, Any]:
    scene_dir = checkpoint_dir / slot / f"{scene_run.scene_index:03d}_{_safe_name(scene_run.scene.scene_id)}"
    render_units: list[dict[str, Any]] = []
    for unit in scene_run.render_units:
        render_units.append(
            {
                "scene_id": unit.scene_id,
                "unit_index": unit.unit_index,
                "kind": unit.kind.value,
                "retry_count": unit.retry_count,
                "notes": list(unit.notes),
                "artifact": await _serialize_artifact(
                    unit.artifact,
                    scene_dir,
                    f"unit_{unit.unit_index:02d}_{unit.kind.value}",
                ),
            }
        )

    return {
        "scene_index": scene_run.scene_index,
        "scene": scene_run.scene.model_dump(mode="json"),
        "render_units": render_units,
        "approved_video_path": str(scene_run.approved_video_path),
        "approved_first_frame_path": await _write_frame(scene_dir / "approved_first.png", scene_run.approved_first_frame_png),
        "approved_last_frame_path": await _write_frame(scene_dir / "approved_last.png", scene_run.approved_last_frame_png),
        "qa_report": scene_run.qa_report.model_dump(mode="json"),
    }


def _restore_scene_run(payload: dict[str, Any]) -> SceneRun:
    scene = VeoRenderPlan.model_validate({"scenes": [payload.get("scene") or {}]}).scenes[0]
    render_units: list[RenderUnit] = []
    for raw_unit in payload.get("render_units") or []:
        if not isinstance(raw_unit, dict):
            continue
        artifact = _restore_artifact(raw_unit.get("artifact") or {})
        render_units.append(
            RenderUnit(
                scene_id=str(raw_unit.get("scene_id") or scene.scene_id),
                unit_index=int(raw_unit.get("unit_index") or artifact.segment_index),
                kind=RenderUnitKind(str(raw_unit.get("kind") or artifact.unit_kind.value)),
                artifact=artifact,
                retry_count=int(raw_unit.get("retry_count") or 0),
                notes=[str(item) for item in raw_unit.get("notes") or []],
            )
        )

    approved_video_path = Path(str(payload.get("approved_video_path") or ""))
    if not approved_video_path.exists():
        raise RuntimeError(f"Не удалось восстановить production: финал сцены не найден: {approved_video_path}")
    return SceneRun(
        scene_index=int(payload.get("scene_index") or 1),
        scene=scene,
        render_units=render_units,
        approved_video_path=approved_video_path,
        approved_first_frame_png=_read_frame(payload.get("approved_first_frame_path"), label="approved first frame"),
        approved_last_frame_png=_read_frame(payload.get("approved_last_frame_path"), label="approved last frame"),
        qa_report=SceneQualityCheck.model_validate(payload.get("qa_report") or {}),
    )


async def _serialize_ledger(ledger: ContinuityLedger, checkpoint_dir: Path) -> dict[str, Any]:
    payload = ledger.model_dump(mode="json", exclude={"last_approved_frame_png", "scene_boundary_frames"})
    payload["last_approved_frame_path"] = await _write_frame(
        checkpoint_dir / "ledger" / "last_approved_frame.png",
        ledger.last_approved_frame_png,
    )
    boundary_frames: dict[str, str] = {}
    for scene_id, frame_bytes in ledger.scene_boundary_frames.items():
        path = await _write_frame(checkpoint_dir / "ledger" / f"{_safe_name(scene_id)}_boundary.png", frame_bytes)
        if path:
            boundary_frames[scene_id] = path
    payload["scene_boundary_frame_paths"] = boundary_frames
    return payload


def _restore_ledger(payload: dict[str, Any]) -> ContinuityLedger:
    ledger_payload = dict(payload)
    last_frame_path = ledger_payload.pop("last_approved_frame_path", None)
    boundary_frame_paths = ledger_payload.pop("scene_boundary_frame_paths", {}) or {}
    ledger = ContinuityLedger.model_validate(ledger_payload)
    if last_frame_path:
        ledger.last_approved_frame_png = _read_frame(last_frame_path, label="ledger last approved frame")
    ledger.scene_boundary_frames = {
        str(scene_id): _read_frame(frame_path, label=f"ledger boundary frame {scene_id}")
        for scene_id, frame_path in boundary_frame_paths.items()
    }
    return ledger


async def build_veo_checkpoint(state_data: dict[str, Any], *, brief_id: int, run_id: int) -> dict[str, Any] | None:
    plan = state_data.get("veo_plan")
    if not isinstance(plan, VeoRenderPlan):
        return None

    checkpoint_dir = _checkpoint_dir(brief_id, run_id)
    approved_scene_runs = [
        item for item in state_data.get("veo_approved_scene_runs") or []
        if isinstance(item, SceneRun)
    ]
    current_scene_run = state_data.get("veo_current_scene_run")
    ledger = state_data.get("veo_continuity_ledger")
    if not isinstance(ledger, ContinuityLedger):
        ledger = ContinuityLedger.model_validate(ledger or {})

    checkpoint: dict[str, Any] = {
        "version": VEO_CHECKPOINT_VERSION,
        "plan": plan.model_dump(mode="json"),
        "current_scene_index": int(state_data.get("veo_current_scene_index") or 1),
        "segments_dir": str(state_data.get("veo_segments_dir") or ""),
        "approved_scene_runs": [
            await _serialize_scene_run(scene_run, checkpoint_dir, "approved")
            for scene_run in approved_scene_runs
        ],
        "current_scene_run": (
            await _serialize_scene_run(current_scene_run, checkpoint_dir, "current")
            if isinstance(current_scene_run, SceneRun)
            else None
        ),
        "continuity_ledger": await _serialize_ledger(ledger, checkpoint_dir),
        "skipped_indices": [int(item) for item in state_data.get("veo_skipped_indices") or []],
        "last_generation_issue": state_data.get("veo_last_generation_issue"),
        "last_generation_reason": state_data.get("veo_last_generation_reason"),
        "last_generation_rewrite_feedback": state_data.get("veo_last_generation_rewrite_feedback"),
    }
    return checkpoint


def apply_veo_checkpoint_to_state_data(state_data: dict[str, Any], checkpoint: dict[str, Any]) -> dict[str, Any]:
    plan = VeoRenderPlan.model_validate(checkpoint.get("plan") or {})
    approved_scene_runs = [
        _restore_scene_run(item)
        for item in checkpoint.get("approved_scene_runs") or []
        if isinstance(item, dict)
    ]
    current_scene_run_payload = checkpoint.get("current_scene_run")
    current_scene_run = _restore_scene_run(current_scene_run_payload) if isinstance(current_scene_run_payload, dict) else None
    ledger = _restore_ledger(checkpoint.get("continuity_ledger") or {})

    state_data.update(
        {
            "veo_plan": plan,
            "veo_current_scene_index": int(checkpoint.get("current_scene_index") or 1),
            "veo_current_index": int(checkpoint.get("current_scene_index") or 1),
            "veo_current_scene_run": current_scene_run,
            "veo_current_segment": current_scene_run.render_units[-1].artifact if current_scene_run and current_scene_run.render_units else None,
            "veo_approved_scene_runs": approved_scene_runs,
            "veo_approved_segments": [unit.artifact for scene_run in approved_scene_runs for unit in scene_run.render_units],
            "veo_continuity_ledger": ledger,
            "veo_segments_dir": str(checkpoint.get("segments_dir") or state_data.get("veo_segments_dir") or ""),
            "veo_skipped_indices": [int(item) for item in checkpoint.get("skipped_indices") or []],
            "veo_last_generation_issue": checkpoint.get("last_generation_issue"),
            "veo_last_generation_reason": checkpoint.get("last_generation_reason"),
            "veo_last_generation_rewrite_feedback": checkpoint.get("last_generation_rewrite_feedback"),
        }
    )
    return state_data


async def persist_veo_checkpoint_for_state(message: Message, state: FSMContext) -> dict[str, Any] | None:
    state_data = await state.get_data()
    brief_id = state_data.get(bot_enums.PRODUCTION_BRIEF_ID_KEY)
    run_id = state_data.get(bot_enums.PRODUCTION_RUN_ID_KEY)
    if not brief_id or not run_id:
        return None

    checkpoint = await build_veo_checkpoint(state_data, brief_id=int(brief_id), run_id=int(run_id))
    if checkpoint is None:
        return None

    async with get_session() as session:
        run = await get_production_run(session, message.chat.id, int(run_id))
        if run is None:
            return None
        metadata = dict(getattr(run, "provider_metadata_json", None) or {})
        metadata[VEO_CHECKPOINT_KEY] = checkpoint
        await update_production_run(session, run, provider_metadata_json=metadata)
    return checkpoint
