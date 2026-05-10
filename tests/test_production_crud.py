import unittest

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from src.database.crud.production import (
    create_production_asset,
    create_production_brief,
    create_production_run,
    get_latest_final_asset_for_brief,
    get_latest_production_run_for_brief,
    get_latest_resumable_production_run,
    get_production_brief,
    list_production_briefs,
    list_production_runs_for_brief,
    replace_production_run_personages,
)
from src.database.models import ProductionAsset, ProductionBrief, ProductionRun, ProductionRunPersonage


class ProductionCrudTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_production_brief_adds_model_with_user_id(self):
        session = SimpleNamespace(add=Mock(), flush=AsyncMock(), refresh=AsyncMock())
        payload = {
            "status": "ready",
            "provider": "veo",
            "goal": "Leads",
            "audience": "Founders",
            "main_hero": "Founder",
            "main_idea": "Show the founder as the face of the offer",
            "platform": "Reels 9:16",
            "duration": "15s",
            "offer": "Consulting sprint",
            "cta": "Book a call",
            "hook_angle": "Strong POV",
            "tone_style": "Premium clean",
            "must_show": "Founder and product UI",
            "must_avoid": "Medical claims",
            "generated_script": "Production-ready brief",
            "creative_context": {"selected_personage_ids": [1]},
        }

        created = await create_production_brief(session, 55, payload)

        session.add.assert_called_once()
        added = session.add.call_args.args[0]
        self.assertIsInstance(added, ProductionBrief)
        self.assertEqual(added.user_id, 55)
        self.assertEqual(added.provider, "veo")
        self.assertEqual(added.generated_script, "Production-ready brief")
        session.flush.assert_awaited_once()
        session.refresh.assert_awaited_once_with(added)
        self.assertIs(created, added)

    async def test_list_production_briefs_scopes_by_user_and_orders_newest_first(self):
        briefs = [
            SimpleNamespace(id=2, goal="Second", updated_at=datetime(2026, 4, 5, tzinfo=UTC)),
            SimpleNamespace(id=1, goal="First", updated_at=datetime(2026, 4, 4, tzinfo=UTC)),
        ]
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: briefs))
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await list_production_briefs(session, 77)

        self.assertEqual(returned, briefs)
        query = session.execute.await_args.args[0]
        query_text = str(query)
        self.assertIn("production_briefs.user_id", query_text)
        self.assertIn("ORDER BY production_briefs.updated_at DESC, production_briefs.id DESC", query_text)

    async def test_get_production_brief_scopes_by_user_and_id(self):
        brief = SimpleNamespace(id=8, goal="Saved")
        result = SimpleNamespace(scalar_one_or_none=lambda: brief)
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await get_production_brief(session, 88, 8)

        self.assertIs(returned, brief)
        query = session.execute.await_args.args[0]
        query_text = str(query)
        self.assertIn("production_briefs.user_id", query_text)
        self.assertIn("production_briefs.id", query_text)

    async def test_create_production_run_adds_model(self):
        session = SimpleNamespace(add=Mock(), flush=AsyncMock(), refresh=AsyncMock())

        created = await create_production_run(
            session,
            user_id=11,
            brief_id=22,
            provider="veo",
            status="created",
            settings_json={"generation_mode": "video_extension"},
        )

        session.add.assert_called_once()
        added = session.add.call_args.args[0]
        self.assertIsInstance(added, ProductionRun)
        self.assertEqual(added.user_id, 11)
        self.assertEqual(added.brief_id, 22)
        self.assertEqual(added.provider, "veo")
        self.assertEqual(added.settings_json, {"generation_mode": "video_extension"})
        session.flush.assert_awaited_once()
        session.refresh.assert_awaited_once_with(added)
        self.assertIs(created, added)

    async def test_list_production_runs_for_brief_orders_newest_first(self):
        runs = [
            SimpleNamespace(id=2, created_at=datetime(2026, 4, 5, tzinfo=UTC)),
            SimpleNamespace(id=1, created_at=datetime(2026, 4, 4, tzinfo=UTC)),
        ]
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: runs))
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await list_production_runs_for_brief(session, 55, 101)

        self.assertEqual(returned, runs)
        query_text = str(session.execute.await_args.args[0])
        self.assertIn("production_runs.user_id", query_text)
        self.assertIn("production_runs.brief_id", query_text)
        self.assertIn("ORDER BY production_runs.created_at DESC, production_runs.id DESC", query_text)

    async def test_get_latest_production_run_for_brief_limits_to_one(self):
        run = SimpleNamespace(id=3)
        result = SimpleNamespace(scalar_one_or_none=lambda: run)
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await get_latest_production_run_for_brief(session, 55, 101)

        self.assertIs(returned, run)
        query_text = str(session.execute.await_args.args[0])
        self.assertIn("production_runs.user_id", query_text)
        self.assertIn("production_runs.brief_id", query_text)
        self.assertIn("LIMIT :param_1", query_text)

    async def test_get_latest_resumable_production_run_requires_checkpoint(self):
        runs = [
            SimpleNamespace(id=3, provider_metadata_json={}),
            SimpleNamespace(id=2, provider_metadata_json={"veo_checkpoint": {"plan": {"scenes": []}}}),
        ]
        result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: runs))
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await get_latest_resumable_production_run(session, 55)

        self.assertIs(returned, runs[1])
        query_text = str(session.execute.await_args.args[0])
        self.assertIn("production_runs.user_id", query_text)
        self.assertIn("production_runs.final_asset_id IS NULL", query_text)
        self.assertIn("production_runs.provider", query_text)

    async def test_replace_production_run_personages_rebuilds_join_rows_in_order(self):
        session = SimpleNamespace(add=Mock(), flush=AsyncMock(), execute=AsyncMock())

        items = await replace_production_run_personages(session, 42, [7, 9, 3])

        session.execute.assert_awaited_once()
        self.assertEqual(len(items), 3)
        self.assertTrue(all(isinstance(item, ProductionRunPersonage) for item in items))
        self.assertEqual([item.personage_id for item in items], [7, 9, 3])
        self.assertEqual([item.order_index for item in items], [0, 1, 2])
        session.flush.assert_awaited_once()

    async def test_create_production_asset_adds_model(self):
        session = SimpleNamespace(add=Mock(), flush=AsyncMock(), refresh=AsyncMock())
        payload = {
            "brief_id": 12,
            "run_id": 34,
            "provider": "veo",
            "asset_kind": "final_video",
            "status": "ready",
            "file_path": "/tmp/final.mp4",
            "mime_type": "video/mp4",
            "provider_metadata": {"scene_count": 3},
        }

        created = await create_production_asset(session, 88, payload)

        session.add.assert_called_once()
        added = session.add.call_args.args[0]
        self.assertIsInstance(added, ProductionAsset)
        self.assertEqual(added.user_id, 88)
        self.assertEqual(added.brief_id, 12)
        self.assertEqual(added.file_path, "/tmp/final.mp4")
        session.flush.assert_awaited_once()
        session.refresh.assert_awaited_once_with(added)
        self.assertIs(created, added)

    async def test_get_latest_final_asset_for_brief_filters_to_final_videos(self):
        asset = SimpleNamespace(id=4, asset_kind="final_video")
        result = SimpleNamespace(scalar_one_or_none=lambda: asset)
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        returned = await get_latest_final_asset_for_brief(session, 19)

        self.assertIs(returned, asset)
        query_text = str(session.execute.await_args.args[0])
        self.assertIn("production_assets.brief_id", query_text)
        self.assertIn("production_assets.asset_kind = :asset_kind_1", query_text)
        self.assertIn("ORDER BY production_assets.created_at DESC, production_assets.id DESC", query_text)


if __name__ == "__main__":
    unittest.main()
