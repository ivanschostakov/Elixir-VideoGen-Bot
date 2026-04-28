import base64
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import DeleteMessage

from src.bot.handlers import user as user_handlers
from src.bot.helpers import personage_images


class PersonageImageRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_chatgpt_generate_omits_response_format_for_gpt_image_1(self):
        generate = AsyncMock(
            return_value=SimpleNamespace(
                data=[SimpleNamespace(b64_json=base64.b64encode(b"png-bytes").decode("ascii"))]
            )
        )
        fake_client = SimpleNamespace(images=SimpleNamespace(generate=generate))

        with patch("src.bot.helpers.personage_images._get_openai_client", return_value=fake_client):
            image_bytes = await personage_images._generate_with_chatgpt("portrait prompt")

        self.assertEqual(image_bytes, b"png-bytes")
        _, kwargs = generate.await_args
        self.assertNotIn("response_format", kwargs)
        self.assertEqual(kwargs["output_format"], "png")

    async def test_gemini_generate_uses_generate_content_and_returns_inline_image(self):
        generate_content = AsyncMock(
            return_value=SimpleNamespace(
                parts=[
                    SimpleNamespace(text="done"),
                    SimpleNamespace(inline_data=SimpleNamespace(data=b"gemini-bytes")),
                ]
            )
        )
        fake_client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))

        with patch("src.bot.helpers.personage_images._get_gemini_client", return_value=fake_client):
            image_bytes = await personage_images._generate_with_gemini("portrait prompt")

        self.assertEqual(image_bytes, b"gemini-bytes")
        _, kwargs = generate_content.await_args
        self.assertEqual(kwargs["model"], personage_images.GEMINI_IMAGE_MODEL)
        self.assertEqual(kwargs["contents"], ["portrait prompt"])
        self.assertEqual(kwargs["config"].response_modalities, ["IMAGE"])
        self.assertEqual(kwargs["config"].image_config.aspect_ratio, "1:1")
        self.assertIsNone(kwargs["config"].image_config.person_generation)
        self.assertIsNone(kwargs["config"].image_config.output_mime_type)

    async def test_gemini_edit_uses_generate_content_with_prompt_and_image_part(self):
        generate_content = AsyncMock(
            return_value=SimpleNamespace(
                parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b"edited-bytes"))]
            )
        )
        fake_client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))

        with patch("src.bot.helpers.personage_images._get_gemini_client", return_value=fake_client):
            with patch("pathlib.Path.read_bytes", return_value=b"base-image"):
                image_bytes = await personage_images._edit_with_gemini("edit prompt", Path("/tmp/base.png"))

        self.assertEqual(image_bytes, b"edited-bytes")
        _, kwargs = generate_content.await_args
        self.assertEqual(kwargs["model"], personage_images.GEMINI_IMAGE_MODEL)
        self.assertEqual(kwargs["contents"][0], "edit prompt")
        self.assertEqual(kwargs["contents"][1].inline_data.mime_type, "image/png")
        self.assertEqual(kwargs["contents"][1].inline_data.data, b"base-image")

    async def test_gemini_generate_decodes_base64_inline_image(self):
        generate_content = AsyncMock(
            return_value=SimpleNamespace(
                parts=[
                    SimpleNamespace(
                        inline_data=SimpleNamespace(data=base64.b64encode(b"gemini-bytes").decode("ascii"))
                    )
                ]
            )
        )
        fake_client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))

        with patch("src.bot.helpers.personage_images._get_gemini_client", return_value=fake_client):
            image_bytes = await personage_images._generate_with_gemini("portrait prompt")

        self.assertEqual(image_bytes, b"gemini-bytes")


class TelegramDeleteRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_safe_delete_message_ignores_delete_for_everyone_error(self):
        message = SimpleNamespace(
            chat=SimpleNamespace(id=123),
            message_id=456,
            delete=AsyncMock(
                side_effect=TelegramBadRequest(
                    method=DeleteMessage(chat_id=123, message_id=456),
                    message="message can't be deleted for everyone",
                )
            ),
        )

        await user_handlers._safe_delete_message(message)

        message.delete.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
