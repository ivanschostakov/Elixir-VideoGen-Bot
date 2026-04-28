import unittest

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from src.database.crud.personage import create_personage, get_personage, get_personages_by_ids, list_personages
from src.database.models import Personage


class PersonageCrudTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_personage_keeps_creator_user_id(self):
        session = SimpleNamespace(add=Mock(), flush=AsyncMock(), refresh=AsyncMock())
        payload = {
            "name": "Mila",
            "role": "Host",
            "appearance": "Sharp features",
            "clothing": "Black blazer",
            "age_marker": "Adult 26-40",
            "personality": "Calm",
            "voice_style": "Steady",
            "backstory": "Founder",
            "motivation": "Support",
            "habits": "Pauses",
            "signature_gestures": "Nods",
            "props": "Notebook",
            "relationships": "Audience",
            "boundaries": "No slapstick",
        }

        created = await create_personage(session, 77, payload)

        session.add.assert_called_once()
        added_personage = session.add.call_args.args[0]
        self.assertIsInstance(added_personage, Personage)
        self.assertEqual(added_personage.user_id, 77)
        self.assertEqual(added_personage.name, "Mila")
        session.flush.assert_awaited_once()
        session.refresh.assert_awaited_once_with(added_personage)
        self.assertIs(created, added_personage)

    async def test_list_personages_is_global_and_orders_newest_first(self):
        personages = [
            SimpleNamespace(id=2, name="Noah", created_at=datetime(2026, 4, 4, tzinfo=UTC)),
            SimpleNamespace(id=1, name="Mila", created_at=datetime(2026, 4, 3, tzinfo=UTC)),
        ]
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: personages))
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await list_personages(session, 55)

        self.assertEqual(returned, personages)
        query = session.execute.await_args.args[0]
        query_text = str(query)
        self.assertNotIn("WHERE personages.user_id", query_text)
        self.assertIn("ORDER BY personages.created_at DESC, personages.id DESC", query_text)

    async def test_get_personage_uses_only_id(self):
        personage = SimpleNamespace(id=9, name="Saved")
        result = SimpleNamespace(scalar_one_or_none=lambda: personage)
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await get_personage(session, 88, 9)

        self.assertIs(returned, personage)
        query = session.execute.await_args.args[0]
        query_text = str(query)
        self.assertNotIn("WHERE personages.user_id", query_text)
        self.assertIn("WHERE personages.id = :id_1", query_text)

    async def test_get_personages_by_ids_is_global(self):
        first = SimpleNamespace(id=9, name="Saved")
        second = SimpleNamespace(id=3, name="Other")
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [second, first]))
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await get_personages_by_ids(session, 77, [9, 3])

        self.assertEqual(returned, [first, second])
        query = session.execute.await_args.args[0]
        query_text = str(query)
        self.assertNotIn("WHERE personages.user_id", query_text)
        self.assertIn("WHERE personages.id IN", query_text)


if __name__ == "__main__":
    unittest.main()
