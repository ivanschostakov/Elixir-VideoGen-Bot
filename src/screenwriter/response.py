from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import TYPE_CHECKING

from aiogram.types.input_file import BufferedInputFile
from openai.types.responses import Response

if TYPE_CHECKING:
    from aiogram.types.message import Message


def _unique_strings(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


@dataclass(slots=True)
class ScreenWriterResponse:
    response_id: str
    conversation_id: str | None
    status: str | None
    model: str
    text: str
    refusals: list[str]
    image_bytes: list[bytes]
    image_urls: list[str]
    file_ids: list[str]
    error: str | None

    @classmethod
    def from_openai_response(cls, response: Response) -> "ScreenWriterResponse":
        text_parts: list[str] = []
        refusals: list[str] = []
        image_bytes: list[bytes] = []
        image_urls: list[str] = []
        file_ids: list[str] = []

        for item in getattr(response, "output", []) or []:
            item_type = getattr(item, "type", None)
            if item_type == "message":
                for content in getattr(item, "content", []) or []:
                    content_type = getattr(content, "type", None)
                    if content_type == "output_text":
                        text = getattr(content, "text", None)
                        if text: text_parts.append(text)
                        for annotation in getattr(content, "annotations", []) or []:
                            if getattr(annotation, "type", None) == "file_citation":
                                file_id = getattr(annotation, "file_id", None)
                                if file_id: file_ids.append(file_id)
                    elif content_type == "refusal":
                        refusal = getattr(content, "refusal", None)
                        if refusal: refusals.append(refusal)
            elif item_type == "image_generation_call":
                result = getattr(item, "result", None)
                if result:
                    try: image_bytes.append(base64.b64decode(result, validate=True))
                    except (binascii.Error, ValueError): pass
            elif item_type == "code_interpreter_call":
                for output in getattr(item, "outputs", []) or []:
                    if getattr(output, "type", None) == "image" and getattr(output, "url", None): image_urls.append(output.url)

        if not text_parts and getattr(response, "output_text", None): text_parts.append(response.output_text)

        error_obj = getattr(response, "error", None)
        return cls(
            response_id=getattr(response, "id", ""),
            conversation_id=getattr(getattr(response, "conversation", None), "id", None),
            status=getattr(response, "status", None),
            model=getattr(response, "model", ""),
            text="".join(text_parts).strip(),
            refusals=_unique_strings(refusals),
            image_bytes=image_bytes,
            image_urls=_unique_strings(image_urls),
            file_ids=_unique_strings(file_ids),
            error=getattr(error_obj, "message", None),
        )

    async def answer(self, message: Message, *, send_text_as_txt: bool = False, txt_filename: str = "script.txt") -> None:
        sent_anything = False

        if self.error:
            await message.answer(f"Ошибка генерации: {self.error}")
            sent_anything = True

        if self.text:
            text = self.text.strip()
            if send_text_as_txt:
                filename = txt_filename.strip() or "script.txt"
                if not filename.lower().endswith(".txt"):
                    filename = f"{filename}.txt"
                payload = BufferedInputFile(text.encode("utf-8"), filename=filename)
                await message.answer_document(document=payload, caption="Готовый сценарий", parse_mode=None)
                sent_anything = True
            else:
                while text:
                    chunk = text[:4000]
                    if len(text) > 4000:
                        split_idx = chunk.rfind("\n")
                        if split_idx > 0: chunk = chunk[:split_idx]
                    await message.answer(chunk, parse_mode=None)
                    sent_anything = True
                    text = text[len(chunk):].lstrip("\n")

        for i, content in enumerate(self.image_bytes, start=1):
            photo = BufferedInputFile(content, filename=f"screenwriter_{self.response_id}_{i}.png")
            await message.answer_photo(photo=photo, parse_mode=None)
            sent_anything = True

        for image_url in self.image_urls:
            await message.answer_photo(photo=image_url, parse_mode=None)
            sent_anything = True

        if self.refusals:
            await message.answer("Отказ модели:\n" + "\n".join(f"• {item}" for item in self.refusals), parse_mode=None)
            sent_anything = True

        if self.file_ids:
            await message.answer("ID файлов в ответе:\n" + "\n".join(f"`{file_id}`" for file_id in self.file_ids), parse_mode=None)
            sent_anything = True

        if not sent_anything: await message.answer("Ответ получен, но без отображаемого контента.")
