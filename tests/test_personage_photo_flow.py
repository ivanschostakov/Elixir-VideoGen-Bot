import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.bot.helpers.personages import personage_card_text
from src.bot.helpers.personage_images import saved_personage_photo_path, saved_personage_photo_paths
from src.bot.helpers.veo import selected_personage_photo_references_from_state
from src.bot.keyboards.user import script_personage_selection_menu, video_generation_mode_menu


class PersonagePhotoFlowTests(unittest.TestCase):
    def test_selected_personage_button_gets_marker_in_script_menu(self):
        personages = [
            SimpleNamespace(id=1, name="Mila"),
            SimpleNamespace(id=2, name="Noah"),
        ]

        markup = script_personage_selection_menu(personages, {2})

        self.assertEqual(markup.inline_keyboard[0][0].text, "Mila")
        self.assertEqual(markup.inline_keyboard[1][0].text, "✅ Noah")
        self.assertEqual(markup.inline_keyboard[1][0].callback_data, "screens:personages:toggle:2")

    def test_selected_personage_photo_references_are_loaded_from_saved_paths(self):
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp_file:
            tmp_file.write(b"png-bytes")
            tmp_file.flush()

            references = selected_personage_photo_references_from_state(
                {
                    "selected_personages": [
                        {
                            "id": 10,
                            "name": "Mila",
                            "appearance": "short dark bob, sharp cheekbones",
                            "clothing": "ivory trench coat",
                            "photo_path": tmp_file.name,
                        }
                    ]
                }
            )

        self.assertEqual(len(references), 1)
        self.assertEqual(references[0].filename.split(".")[-1], "png")
        self.assertEqual(references[0].image_bytes, b"png-bytes")
        self.assertIn("Mila", references[0].instruction)
        self.assertIn("ivory trench coat", references[0].instruction)

    def test_video_generation_mode_menu_shows_start_button_after_selection(self):
        markup = video_generation_mode_menu("start_frame")

        self.assertEqual(markup.inline_keyboard[1][0].text, "✅ От последнего кадра")
        self.assertEqual(markup.inline_keyboard[2][0].callback_data, "videos:start")

    def test_personage_card_localizes_age_marker(self):
        text = personage_card_text({"name": "Mila", "age_marker": "Adult 26-40"})

        self.assertIn("Взрослый 26-40", text)

    def test_saved_personage_photo_paths_collect_emotion_variants(self):
        with tempfile.TemporaryDirectory() as tmp_dir, patch("src.bot.helpers.personage_images.PERSONAGES_MEDIA_DIR", Path(tmp_dir)):
            (Path(tmp_dir) / "15_neutral.png").write_bytes(b"neutral")
            (Path(tmp_dir) / "15_sad.png").write_bytes(b"sad")

            paths = saved_personage_photo_paths(15)

        self.assertEqual(paths["neutral"], str(Path(tmp_dir) / "15_neutral.png"))
        self.assertEqual(paths["sad"], str(Path(tmp_dir) / "15_sad.png"))

    def test_saved_personage_photo_path_falls_back_to_legacy_file(self):
        with tempfile.TemporaryDirectory() as tmp_dir, patch("src.bot.helpers.personage_images.PERSONAGES_MEDIA_DIR", Path(tmp_dir)):
            (Path(tmp_dir) / "21.png").write_bytes(b"legacy")

            path = saved_personage_photo_path(21, "joyful")

        self.assertEqual(path, str(Path(tmp_dir) / "21.png"))

    def test_personage_card_shows_saved_emotion_variants(self):
        text = personage_card_text({
            "id": 5,
            "name": "Mila",
            "photo_path": "/tmp/5_neutral.png",
            "emotion_photo_paths": {"neutral": "/tmp/5_neutral.png", "sad": "/tmp/5_sad.png"},
        })

        self.assertIn("Фото-эмоции", text)
        self.assertIn("Нейтрально", text)
        self.assertIn("Грустно", text)


if __name__ == "__main__":
    unittest.main()
