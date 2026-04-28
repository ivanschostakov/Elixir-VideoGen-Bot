import io
import json
import logging

from pathlib import Path
from typing import Any, TypeVar

from openai import AsyncOpenAI, BadRequestError
from openai.types.responses import ResponseConversationParam
from pydantic import BaseModel, ValidationError

from config import OPENAI_API_KEY, SCREENWRITER_INSTRUCTIONS_PATH, VECTOR_STORE_ID
from src.flow.run_schemas import ScenePlan, VeoRenderPlan, VeoRenderRequest
from src.screenwriter.enums import JSON_PARSE_INSTRUCTIONS_PATH, VEO_PLAN_INSTRUCTIONS_PATH, VEO_REWRITE_INSTRUCTIONS, VEO_SCENE_REWRITE_INSTRUCTIONS, VERTEX_WEB_SEARCH_TOOL
from src.screenwriter.response import ScreenWriterResponse

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


def _format_validation_error(error: ValidationError) -> str:
    parts: list[str] = []
    for issue in error.errors():
        location = ".".join(str(item) for item in issue.get("loc", ())) or "root"
        message = str(issue.get("msg") or "invalid value")
        parts.append(f"{location}: {message}")
    return "\n".join(parts[:8])


def _read_text_file(path: Path) -> str:
    if not path.exists(): raise FileNotFoundError(f"Instructions file not found: {path}. Create it or restore from repo.")
    return path.read_text(encoding="utf-8").strip()


class ScreenWriter:
    def __init__(self, openai_api_key: str | None = OPENAI_API_KEY, vector_store_id: str | None = VECTOR_STORE_ID, model: str = "gpt-5-mini"):
        self.__api_key = openai_api_key
        self.__client: AsyncOpenAI | None = None
        self.model = model.strip()
        self.vector_store_id = vector_store_id.strip() if isinstance(vector_store_id, str) else vector_store_id

    def _client(self) -> AsyncOpenAI:
        if self.__client is None: self.__client = AsyncOpenAI(api_key=self.__api_key)
        return self.__client

    async def send_message(self, input_text: str, conversation_id: str | None = None, file_contents: list[tuple[str, bytes]] | None = None, image_contents: list[tuple[str, bytes]] | None = None) -> ScreenWriterResponse | str:
        client = self._client()
        input_payload: str | list[dict[str, Any]] = input_text
        logger.info("Sending OpenAI screenwriter request: model=%s conversation=%s files=%s images=%s", self.model, bool(conversation_id), len(file_contents or []), len(image_contents or []))

        if file_contents or image_contents:
            content: list[dict[str, Any]] = [{"type": "input_text", "text": input_text}]
            for filename, file_bytes in file_contents or []:
                file_obj = io.BytesIO(file_bytes)
                file_obj.name = filename
                uploaded = await client.files.create(file=file_obj, purpose="user_data")
                content.append({"type": "input_file", "file_id": uploaded.id, "filename": filename})

            for filename, image_bytes in image_contents or []:
                file_obj = io.BytesIO(image_bytes)
                file_obj.name = filename
                uploaded = await client.files.create(file=file_obj, purpose="user_data")
                content.append({"type": "input_image", "file_id": uploaded.id, "detail": "auto"})

            input_payload = [{"role": "user", "content": content}]

        tools: list[Any] = [VERTEX_WEB_SEARCH_TOOL]
        if self.vector_store_id: tools.insert(0, {"type": "file_search", "vector_store_ids": [self.vector_store_id]})
        request_kwargs: dict[str, Any] = {
            "model": self.model,
            "input": input_payload,
            "instructions": _read_text_file(SCREENWRITER_INSTRUCTIONS_PATH),
            "tools": tools,
        }
        if conversation_id: request_kwargs["conversation"] = ResponseConversationParam(id=conversation_id)

        try: return ScreenWriterResponse.from_openai_response(await client.responses.create(**request_kwargs))
        except BadRequestError as e:
            logger.warning("OpenAI screenwriter bad request: model=%s message=%s", self.model, e.message)
            return f"<b>Ошибка, повторите позже</b>\n{e.message}"
        except Exception as e:
            logger.exception("OpenAI screenwriter request failed: model=%s", self.model)
            return f"<b>Ошибка OpenAI</b>\n{e}"

    async def parse_text_to_json(self, source_text: str, schema: type[T], instructions: str | None = None, tools: list[Any] | None = None) -> T | str:
        instruction_text = instructions if instructions is not None else _read_text_file(JSON_PARSE_INSTRUCTIONS_PATH)
        logger.info("Sending OpenAI JSON parse request: model=%s schema=%s", self.model, schema.__name__)
        request_tools = tools or []
        request_kwargs: dict[str, Any] = {"model": self.model, "instructions": instruction_text, "input": source_text, "text_format": schema, "tools": request_tools}
        try: response = await self._client().responses.parse(**request_kwargs)
        except BadRequestError as e:
            logger.warning("OpenAI JSON parse bad request: model=%s schema=%s message=%s", self.model, schema.__name__, e.message)
            return f"<b>Ошибка парсинга JSON, повторите позже</b>\n{e.message}"

        except Exception as e:
            logger.exception("OpenAI JSON parse failed: model=%s schema=%s", self.model, schema.__name__)
            return f"<b>Ошибка парсинга JSON</b>\n{e}"

        if response.output_parsed is None:
            logger.warning("OpenAI JSON parse returned no parsed output: model=%s schema=%s", self.model, schema.__name__)
            return f"<b>Не удалось получить JSON</b>\n{getattr(response, 'output_text', None) or 'Пустой ответ модели'}"

        raw_parsed = response.output_parsed
        payload = raw_parsed.model_dump(mode="json") if isinstance(raw_parsed, BaseModel) else raw_parsed
        try:
            json_payload = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
            return schema.model_validate_json(json_payload, strict=True)
        except ValidationError as e:
            logger.warning("OpenAI JSON parse validation failed: model=%s schema=%s errors=%s", self.model, schema.__name__, _format_validation_error(e))
            return f"<b>Не удалось провалидировать JSON</b>\n{_format_validation_error(e)}"

    async def veo_plan(self, source_text: str) -> VeoRenderPlan | str:
        return await self.parse_text_to_json(source_text, VeoRenderPlan, instructions=_read_text_file(VEO_PLAN_INSTRUCTIONS_PATH), tools=[VERTEX_WEB_SEARCH_TOOL])

    async def veo_rewrite_shot_request(self, current_request: VeoRenderRequest, user_feedback: str) -> VeoRenderRequest | str:
        feedback = (user_feedback or "").strip()
        if not feedback: return "<b>Правки пустые</b>\nОпишите, что нужно изменить в шоте."

        source_text = (
            "Перепиши Veo shot request по пользовательским правкам.\n\n"
            f"CURRENT_REQUEST_JSON:\n{json.dumps(current_request.model_dump(mode='json'), ensure_ascii=False, indent=2)}\n\n"
            f"USER_FEEDBACK:\n{feedback}"
        )
        return await self.parse_text_to_json(source_text=source_text, schema=VeoRenderRequest, instructions=VEO_REWRITE_INSTRUCTIONS, tools=[VERTEX_WEB_SEARCH_TOOL])

    async def veo_rewrite_scene_plan(self, current_scene: ScenePlan, user_feedback: str) -> ScenePlan | str:
        feedback = (user_feedback or "").strip()
        if not feedback:
            return "<b>Правки пустые</b>\nОпишите, что нужно изменить в сцене."

        source_text = (
            "Перепиши Veo scene plan по пользовательским правкам.\n\n"
            f"CURRENT_SCENE_JSON:\n{json.dumps(current_scene.model_dump(mode='json'), ensure_ascii=False, indent=2)}\n\n"
            f"USER_FEEDBACK:\n{feedback}"
        )
        return await self.parse_text_to_json(
            source_text=source_text,
            schema=ScenePlan,
            instructions=VEO_SCENE_REWRITE_INSTRUCTIONS,
            tools=[VERTEX_WEB_SEARCH_TOOL],
        )
