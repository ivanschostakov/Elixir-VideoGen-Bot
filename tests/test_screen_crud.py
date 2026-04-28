import unittest

from datetime import datetime, UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from src.database.crud.screen import create_screen, get_screen, list_screens
from src.database.models import Screen


class ScreenCrudTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_screen_adds_and_refreshes_model(self):
        session = SimpleNamespace(add=Mock(), flush=AsyncMock(), refresh=AsyncMock())
        payload = {
            "conversation_id": "conv_1",
            "topic": "Product launch",
            "format": "9:16",
            "duration": "30",
            "mood": "Bold",
            "must_include": "Bottle",
            "must_avoid": "Logos",
            "characters": "Founder in frame",
            "character_lines": "",
            "location": "Studio",
            "references": "",
            "final_effect": "Click through",
            "script": "Shot list",
        }

        created = await create_screen(session, 77, payload)

        session.add.assert_called_once()
        added_screen = session.add.call_args.args[0]
        self.assertIsInstance(added_screen, Screen)
        self.assertEqual(added_screen.user_id, 77)
        self.assertEqual(added_screen.topic, "Product launch")
        self.assertEqual(added_screen.character_lines, "")
        session.flush.assert_awaited_once()
        session.refresh.assert_awaited_once_with(added_screen)
        self.assertIs(created, added_screen)

    async def test_list_screens_scopes_by_user_and_orders_newest_first(self):
        screens = [
            SimpleNamespace(id=2, topic="Second", created_at=datetime(2026, 4, 3, tzinfo=UTC)),
            SimpleNamespace(id=1, topic="First", created_at=datetime(2026, 4, 2, tzinfo=UTC)),
        ]
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: screens))
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await list_screens(session, 55)

        self.assertEqual(returned, screens)
        session.execute.assert_awaited_once()
        query = session.execute.await_args.args[0]
        self.assertIn("screens.user_id", str(query))
        self.assertIn("ORDER BY screens.created_at DESC, screens.id DESC", str(query))

    async def test_get_screen_scopes_by_user_and_id(self):
        screen = SimpleNamespace(id=9, topic="Saved")
        result = SimpleNamespace(scalar_one_or_none=lambda: screen)
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await get_screen(session, 88, 9)

        self.assertIs(returned, screen)
        query = session.execute.await_args.args[0]
        self.assertIn("screens.user_id", str(query))
        self.assertIn("screens.id", str(query))


if __name__ == "__main__":
    unittest.main()
