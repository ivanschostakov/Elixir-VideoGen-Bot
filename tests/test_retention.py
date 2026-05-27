import unittest

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from src.bot.helpers import retention


class _SessionContext:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, exc_type, exc, tb):
        return None


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)


def _session_factory(session):
    return Mock(side_effect=lambda: _SessionContext(session))


class RetentionTests(unittest.IsolatedAsyncioTestCase):
    async def test_cleanup_expired_final_assets_deletes_final_and_telegram_files(self):
        now = datetime.now(timezone.utc)
        with TemporaryDirectory() as tmp_dir:
            media_dir = Path(tmp_dir) / "productions"
            run_dir = media_dir / "10" / "20"
            final_path = run_dir / "final_stitched.mp4"
            telegram_path = run_dir / "final_stitched.telegram.mp4"
            final_path.parent.mkdir(parents=True, exist_ok=True)
            final_path.write_bytes(b"final")
            telegram_path.write_bytes(b"telegram")

            asset = SimpleNamespace(
                id=99,
                file_path=str(final_path),
                provider_metadata={},
                created_at=now - timedelta(days=4),
            )
            run = SimpleNamespace(final_asset_id=99)
            session = SimpleNamespace(
                execute=AsyncMock(side_effect=[_Result([asset]), _Result([]), _Result([run])]),
                add=Mock(),
                delete=AsyncMock(),
            )

            with patch("src.bot.helpers.retention.PRODUCTIONS_MEDIA_DIR", media_dir), \
                 patch("src.bot.helpers.retention.get_session", _session_factory(session)):
                stats = await retention.cleanup_expired_production_artifacts(now=now, retention_days=3)

        self.assertEqual(stats["final_assets_deleted"], 1)
        self.assertEqual(stats["final_files_deleted"], 2)
        self.assertFalse(final_path.exists())
        self.assertFalse(telegram_path.exists())
        self.assertIsNone(run.final_asset_id)
        session.delete.assert_awaited_once_with(asset)

    async def test_cleanup_expired_checkpoints_removes_metadata_and_files(self):
        now = datetime.now(timezone.utc)
        with TemporaryDirectory() as tmp_dir:
            media_dir = Path(tmp_dir) / "productions"
            checkpoint_dir = media_dir / "10" / "20" / "checkpoint" / "ledger"
            checkpoint_file = checkpoint_dir / "last_approved_frame.png"
            checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
            checkpoint_file.write_bytes(b"frame")

            run = SimpleNamespace(
                id=20,
                brief_id=10,
                provider_metadata_json={"veo_checkpoint": {"plan": {}}, "keep": "yes"},
                updated_at=now - timedelta(days=4),
            )
            session = SimpleNamespace(
                execute=AsyncMock(side_effect=[_Result([]), _Result([run])]),
                add=Mock(),
                delete=AsyncMock(),
            )

            with patch("src.bot.helpers.retention.PRODUCTIONS_MEDIA_DIR", media_dir), \
                 patch("src.bot.helpers.retention.get_session", _session_factory(session)):
                stats = await retention.cleanup_expired_production_artifacts(now=now, retention_days=3)

        self.assertEqual(stats["checkpoints_deleted"], 1)
        self.assertEqual(stats["checkpoint_files_deleted"], 1)
        self.assertEqual(run.provider_metadata_json, {"keep": "yes"})
        self.assertFalse((media_dir / "10" / "20" / "checkpoint").exists())


if __name__ == "__main__":
    unittest.main()
