import json
import logging

from html import escape
from aiogram.types import Message

logger = logging.getLogger(__name__)


def _chunk_text(text: str, chunk_size: int = 3000) -> list[str]:
    if not text: return []
    return [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]


async def _send_debug_pre(message: Message, text: str) -> None:
    for chunk in _chunk_text(text): await message.answer(f"<pre>{escape(chunk)}</pre>", parse_mode="HTML")


async def show_veo_plan_debug(plan) -> None:
    plan_json = json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, indent=2)
    prompts_lines: list[str] = []
    for scene_index, scene in enumerate(plan.scenes, start=1):
        prompts_lines.append(f"[Сцена {scene_index}] {scene.scene_id} :: {scene.generation_mode.value} :: {scene.purpose}")
        if scene.generation_mode.value == "extension_chain":
            if scene.base_request is not None: prompts_lines.append(f"  - Базовый фрагмент: {scene.base_request.prompt}")
            if scene.extension_request is not None: prompts_lines.append(f"  - Продолжение: {scene.extension_request.prompt}")
        else:
            for request_index, request in enumerate(scene.shot_requests, start=1): prompts_lines.append(f"  - Шот {request_index}: {request.prompt}")
    prompts_text = "\n".join(prompts_lines)

    logger.info("Sending Veo plan debug dump with %s scene(s) and %s request template(s)", len(plan.scenes), sum(len(scene.flattened_requests()) for scene in plan.scenes))
    logger.debug("Veo plan JSON:\n%s", plan_json)
    logger.debug("Veo prompts:\n%s", prompts_text)
