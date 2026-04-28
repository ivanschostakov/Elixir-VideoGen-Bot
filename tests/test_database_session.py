import unittest

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from src.database import session as database_session


class _SessionContext:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, exc_type, exc, tb):
        return None


class DatabaseSessionTests(unittest.IsolatedAsyncioTestCase):
    def test_engine_options_enable_stale_connection_recovery(self):
        self.assertEqual(
            database_session.ENGINE_OPTIONS,
            {
                "future": True,
                "pool_pre_ping": True,
                "pool_recycle": database_session.DEFAULT_POOL_RECYCLE_SECONDS,
            },
        )

    async def test_get_session_commits_on_success(self):
        session = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
        session_factory = Mock(return_value=_SessionContext(session))

        with patch.object(database_session, "SessionLocal", session_factory):
            async with database_session.get_session() as yielded_session:
                self.assertIs(yielded_session, session)

        session_factory.assert_called_once_with()
        session.commit.assert_awaited_once()
        session.rollback.assert_not_awaited()

    async def test_get_session_rolls_back_on_error(self):
        session = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
        session_factory = Mock(return_value=_SessionContext(session))

        with patch.object(database_session, "SessionLocal", session_factory):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                async with database_session.get_session():
                    raise RuntimeError("boom")

        session.commit.assert_not_awaited()
        session.rollback.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
