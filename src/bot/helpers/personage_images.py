import asyncio
import base64
import logging
import re

from collections.abc import Mapping
from pathlib import Path

from google.genai import Client, types
from openai import AsyncOpenAI, BadRequestError

from config import GEMINI_API_KEY, OPENAI_API_KEY, PERSONAGES_MEDIA_DIR
from src.bot import enums as bot_enums

logger = logging.getLogger(__name__)

CHATGPT_PROVIDER = bot_enums.CHATGPT_PROVIDER
GEMINI_PROVIDER = bot_enums.GEMINI_PROVIDER
CHATGPT_IMAGE_MODEL = bot_enums.CHATGPT_IMAGE_MODEL
GEMINI_IMAGE_MODEL = bot_enums.GEMINI_IMAGE_MODEL
PERSONAGE_PREVIEW_DIR = PERSONAGES_MEDIA_DIR / "_drafts"
PERSONAGE_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

_openai_client: AsyncOpenAI | None = None
_gemini_client: Client | None = None


def _get_openai_client() -> AsyncOpenAI:
    global _openai_client
    if _openai_client is None:
        if not OPENAI_API_KEY: raise RuntimeError("Не настроен `OPENAI_API_KEY` для генерации фото через ChatGPT.")
        _openai_client = AsyncOpenAI(api_key=OPENAI_API_KEY)
    return _openai_client


def _get_gemini_client() -> Client:
    global _gemini_client
    if _gemini_client is None:
        if not GEMINI_API_KEY: raise RuntimeError("Не настроен `GEMINI_API_KEY` для генерации фото через Gemini.")
        _gemini_client = Client(api_key=GEMINI_API_KEY)
    return _gemini_client


def _normalize_emotion_id(emotion_id: str = "neutral") -> str:
    normalized = re.sub(r"[^a-z0-9_-]+", "_", str(emotion_id or "neutral").strip().lower()).strip("_")
    return normalized or "neutral"


def personage_preview_path(chat_id: int) -> Path: return PERSONAGE_PREVIEW_DIR / f"{chat_id}.png"
def legacy_personage_photo_path(personage_id: int) -> Path: return PERSONAGES_MEDIA_DIR / f"{personage_id}.png"
def personage_photo_path(personage_id: int, emotion_id: str = "neutral") -> Path: return PERSONAGES_MEDIA_DIR / f"{personage_id}_{_normalize_emotion_id(emotion_id)}.png"
def saved_personage_photo_paths(personage_id: int) -> dict[str, str]:
    prefix = f"{personage_id}_"
    paths: dict[str, str] = {}
    for path in sorted(PERSONAGES_MEDIA_DIR.glob(f"{prefix}*.png")):
        emotion_id = path.stem[len(prefix):].strip()
        if emotion_id: paths[emotion_id] = str(path)

    legacy_path = legacy_personage_photo_path(personage_id)
    if legacy_path.exists() and "neutral" not in paths: paths["neutral"] = str(legacy_path)
    return paths


def saved_personage_photo_path(personage_id: int, emotion_id: str = "neutral") -> str | None:
    path = personage_photo_path(personage_id, emotion_id)
    if path.exists(): return str(path)

    legacy_path = legacy_personage_photo_path(personage_id)
    if legacy_path.exists(): return str(legacy_path)

    neutral_path = personage_photo_path(personage_id, "neutral")
    if _normalize_emotion_id(emotion_id) != "neutral" and neutral_path.exists(): return str(neutral_path)
    return None


def personage_photo_prompt(draft: Mapping[str, object], *, edit_feedback: list[str] | None = None) -> str:
    lines = [
        "Create one photorealistic portrait photo of a fictional adult character.",
        "The image must show exactly one adult person.",
        "Head-and-torso or waist-up framing, natural proportions, realistic skin texture, no text or logos.",
        "Keep the character visually consistent and suitable as a reference image for future video generation.",
        f"Name or label: {str(draft.get('name') or '').strip()}",
        f"Role: {str(draft.get('role') or '').strip()}",
        f"Appearance: {str(draft.get('appearance') or '').strip()}",
        f"Clothing: {str(draft.get('clothing') or '').strip()}",
        f"Adult age bracket: {str(draft.get('age_marker') or '').strip()}",
        f"Personality and behavior: {str(draft.get('personality') or '').strip()}",
        f"Voice and presence cues: {str(draft.get('voice_style') or '').strip()}",
        f"Backstory context: {str(draft.get('backstory') or '').strip()}",
        f"Motivation: {str(draft.get('motivation') or '').strip()}",
        f"Habits: {str(draft.get('habits') or '').strip()}",
        f"Signature gestures: {str(draft.get('signature_gestures') or '').strip()}",
        f"Props: {str(draft.get('props') or '').strip()}",
        f"Relationships context: {str(draft.get('relationships') or '').strip()}",
        f"Boundaries and restrictions: {str(draft.get('boundaries') or '').strip()}",
    ]
    feedback_lines = [item.strip() for item in edit_feedback or [] if item and item.strip()]
    if feedback_lines:
        lines.append("Apply these additional requested changes while preserving the same character identity:")
        lines.extend(f"- {item}" for item in feedback_lines)
    return "\n".join(lines)


def _extract_openai_image_bytes(response) -> bytes:
    image = (response.data or [None])[0]
    if image is None or not image.b64_json: raise RuntimeError("ChatGPT вернул пустой ответ без изображения.")
    return base64.b64decode(image.b64_json)


async def _generate_with_chatgpt(prompt: str) -> bytes:
    client = _get_openai_client()
    try: response = await client.images.generate(model=bot_enums.CHATGPT_IMAGE_MODEL, prompt=prompt, size="1024x1024", quality="high", output_format="png", moderation="low", n=1)
    except BadRequestError as exc: raise RuntimeError(f"ChatGPT не смог сгенерировать фото: {exc.message}") from exc
    except Exception as exc:
        logger.exception("ChatGPT personage image generation failed")
        raise RuntimeError(f"Ошибка генерации фото через ChatGPT: {exc}") from exc

    return _extract_openai_image_bytes(response)


async def _edit_with_chatgpt(prompt: str, base_image_path: Path) -> bytes:
    client = _get_openai_client()
    def _open_file(): return base_image_path.open("rb")

    image_file = await asyncio.to_thread(_open_file)
    try: response = await client.images.edit(model=bot_enums.CHATGPT_IMAGE_MODEL, image=image_file, prompt=prompt, size="1024x1024", quality="high", output_format="png", n=1)
    except BadRequestError as exc: raise RuntimeError(f"ChatGPT не смог применить правки к фото: {exc.message}") from exc
    except Exception as exc:
        logger.exception("ChatGPT personage image edit failed")
        raise RuntimeError(f"Ошибка правки фото через ChatGPT: {exc}") from exc
    finally: image_file.close()
    return _extract_openai_image_bytes(response)


def _gemini_content_config() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio="1:1", ))


def _extract_gemini_content_image_bytes(response) -> bytes:
    parts = list(getattr(response, "parts", None) or [])
    if not parts:
        candidates = getattr(response, "candidates", None) or []
        for candidate in candidates:
            content = getattr(candidate, "content", None)
            if content is not None and getattr(content, "parts", None): parts.extend(content.parts)

    text_fragments: list[str] = []
    for part in parts:
        inline_data = getattr(part, "inline_data", None)
        data = None if inline_data is None else getattr(inline_data, "data", None)
        if data:
            if isinstance(data, str): return base64.b64decode(data)
            return bytes(data)
        text_value = getattr(part, "text", None)
        if text_value: text_fragments.append(str(text_value).strip())

    detail = f" Ответ модели: {' '.join(text_fragments[:2])}" if text_fragments else ""
    raise RuntimeError(f"Gemini не вернул изображение.{detail}")


async def _generate_with_gemini(prompt: str) -> bytes:
    client = _get_gemini_client()
    try: response = await client.aio.models.generate_content(model=bot_enums.GEMINI_IMAGE_MODEL, contents=[prompt], config=_gemini_content_config())
    except Exception as exc:
        logger.exception("Gemini personage image generation failed")
        raise RuntimeError(f"Ошибка генерации фото через Gemini: {exc}") from exc

    return _extract_gemini_content_image_bytes(response)


async def _edit_with_gemini(prompt: str, base_image_path: Path) -> bytes:
    client = _get_gemini_client()
    base_image_bytes = await asyncio.to_thread(base_image_path.read_bytes)
    try: response = await client.aio.models.generate_content(model=bot_enums.GEMINI_IMAGE_MODEL, contents=[prompt, types.Part.from_bytes(data=base_image_bytes, mime_type="image/png")], config=_gemini_content_config())
    except Exception as exc:
        logger.exception("Gemini personage image edit failed")
        raise RuntimeError(f"Ошибка правки фото через Gemini: {exc}") from exc

    return _extract_gemini_content_image_bytes(response)


async def generate_personage_photo(provider: str, draft: Mapping[str, object], *, edit_feedback: list[str] | None = None, base_image_path: str | Path | None = None) -> tuple[bytes, str]:
    normalized_provider = (provider or "").strip().lower()
    prompt = personage_photo_prompt(draft, edit_feedback=edit_feedback)
    image_path = Path(base_image_path) if base_image_path else None

    if normalized_provider == bot_enums.CHATGPT_PROVIDER:
        if image_path and image_path.exists(): return await _edit_with_chatgpt(prompt, image_path), prompt
        return await _generate_with_chatgpt(prompt), prompt

    if normalized_provider == bot_enums.GEMINI_PROVIDER:
        if image_path and image_path.exists(): return await _edit_with_gemini(prompt, image_path), prompt
        return await _generate_with_gemini(prompt), prompt

    raise RuntimeError("Неизвестный провайдер генерации фото. Выберите Gemini или ChatGPT.")


async def write_preview_photo(chat_id: int, image_bytes: bytes) -> Path:
    preview_path = personage_preview_path(chat_id)
    await asyncio.to_thread(preview_path.write_bytes, image_bytes)
    return preview_path


async def save_personage_photo(personage_id: int, image_bytes: bytes, emotion_id: str = "neutral") -> Path:
    final_path = personage_photo_path(personage_id, emotion_id)
    final_path.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(final_path.write_bytes, image_bytes)
    return final_path


async def save_personage_photo_set(personage_id: int, draft: Mapping[str, object], image_bytes: bytes, provider: str = bot_enums.CHATGPT_PROVIDER) -> dict[str, str]:
    return {"neutral": str(await save_personage_photo(personage_id, image_bytes, "neutral"))}
