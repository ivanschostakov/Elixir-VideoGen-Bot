import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from src.bot import enums as bot_enums
from src.bot.helpers import production_flow


class _SessionContext:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, exc_type, exc, tb):
        return None


class _FakeState:
    def __init__(self, data=None, current_state=None):
        self.data = dict(data or {})
        self.current_state = current_state

    async def get_data(self):
        return dict(self.data)

    async def set_data(self, data):
        self.data = dict(data)

    async def get_state(self):
        return self.current_state

    async def set_state(self, state):
        self.current_state = getattr(state, "state", state)


def _message():
    return SimpleNamespace(
        chat=SimpleNamespace(id=55),
        answer=AsyncMock(),
        answer_document=AsyncMock(),
        edit_text=AsyncMock(),
    )


def _session_factory(session):
    return Mock(side_effect=lambda: _SessionContext(session))


class ProductionFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_initial_document_generation_creates_review_brief_and_version_one_asset(self):
        state_data = production_flow.new_production_state()
        state_data.update(
            {
                "goal": "Leads",
                "audience": "Founders",
                "main_hero": "Founder",
                "main_idea": "Direct response founder story",
                "platform": "Reels 9:16",
                "duration": "15 seconds",
                "offer": "Consulting sprint",
                "cta": "Book a call",
                "hook_angle": "Direct founder hook",
                "tone_style": "Premium clean",
                "must_show": "Founder and product",
                "must_avoid": "Medical claims",
                bot_enums.SELECTED_PERSONAGE_IDS_KEY: [1],
                bot_enums.SELECTED_PERSONAGES_KEY: [{"id": 1, "name": "Mila"}],
            }
        )
        state = _FakeState(data=state_data)
        message = _message()
        session = SimpleNamespace()
        response = SimpleNamespace(text="Production doc v1", conversation_id="conv_1")
        created_brief = SimpleNamespace(
            id=10,
            provider=None,
            status="review",
            generated_script="Production doc v1",
            creative_context={"conversation_id": "conv_1", "document_version": 1},
        )

        with patch("src.bot.helpers.production_flow.get_session", _session_factory(session)), \
             patch("src.bot.helpers.production_flow.screenwriter.send_message", Mock(return_value=object())) as send_message_mock, \
             patch("src.bot.helpers.production_flow.run_with_action", AsyncMock(return_value=response)), \
             patch("src.bot.helpers.production_flow.create_production_brief", AsyncMock(return_value=created_brief)) as create_brief_mock, \
             patch("src.bot.helpers.production_flow.create_production_asset", AsyncMock(return_value=SimpleNamespace(id=1))) as create_asset_mock:
            brief = await production_flow.ensure_production_brief(message, state)

        self.assertIs(brief, created_brief)
        self.assertIsNone(send_message_mock.call_args.kwargs["conversation_id"])
        self.assertEqual(create_brief_mock.await_args.args[2]["status"], "review")
        self.assertEqual(state.data[bot_enums.PRODUCTION_BRIEF_STATUS_KEY], "review")
        self.assertEqual(state.data[bot_enums.PRODUCTION_DOCUMENT_VERSION_KEY], 1)
        self.assertEqual(state.data[bot_enums.PRODUCTION_CONVERSATION_ID_KEY], "conv_1")
        asset_payload = create_asset_mock.await_args.args[2]
        self.assertEqual(asset_payload["asset_kind"], "generated_script")
        self.assertEqual(asset_payload["provider_metadata"]["source"], "initial")
        self.assertEqual(asset_payload["provider_metadata"]["document_version"], 1)
        self.assertEqual(asset_payload["provider_metadata"]["conversation_id"], "conv_1")

    async def test_rewrite_reuses_conversation_and_increments_document_version(self):
        state = _FakeState(
            data={
                **production_flow.new_production_state(),
                bot_enums.PRODUCTION_BRIEF_ID_KEY: 10,
                bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY: "Production doc v1",
                bot_enums.PRODUCTION_CONVERSATION_ID_KEY: "conv_1",
            }
        )
        message = _message()
        session = SimpleNamespace()
        existing_brief = SimpleNamespace(
            id=10,
            provider=None,
            status="review",
            generated_script="Production doc v1",
            creative_context={"conversation_id": "conv_1", "document_version": 1},
        )
        existing_assets = [
            SimpleNamespace(
                asset_kind="generated_script",
                provider_metadata={"document_version": 1, "source": "initial", "conversation_id": "conv_1"},
            )
        ]
        response = SimpleNamespace(text="Production doc v2", conversation_id="conv_1")
        updated_brief = SimpleNamespace(
            id=10,
            provider=None,
            status="review",
            generated_script="Production doc v2",
            creative_context={"conversation_id": "conv_1", "document_version": 2},
        )

        with patch("src.bot.helpers.production_flow.get_session", _session_factory(session)), \
             patch("src.bot.helpers.production_flow.get_production_brief", AsyncMock(return_value=existing_brief)), \
             patch("src.bot.helpers.production_flow.list_production_assets_for_brief", AsyncMock(return_value=existing_assets)), \
             patch("src.bot.helpers.production_flow.screenwriter.send_message", Mock(return_value=object())) as send_message_mock, \
             patch("src.bot.helpers.production_flow.run_with_action", AsyncMock(return_value=response)), \
             patch("src.bot.helpers.production_flow.update_production_brief", AsyncMock(return_value=updated_brief)) as update_brief_mock, \
             patch("src.bot.helpers.production_flow.create_production_asset", AsyncMock(return_value=SimpleNamespace(id=2))) as create_asset_mock:
            brief = await production_flow.ensure_production_brief(
                message,
                state,
                source="rewrite",
                rewrite_feedback="Make the hook calmer.",
            )

        self.assertIs(brief, updated_brief)
        self.assertEqual(send_message_mock.call_args.kwargs["conversation_id"], "conv_1")
        self.assertIn("Make the hook calmer.", send_message_mock.call_args.args[0])
        self.assertEqual(update_brief_mock.await_args.kwargs["status"], "review")
        self.assertEqual(state.data[bot_enums.PRODUCTION_DOCUMENT_VERSION_KEY], 2)
        asset_payload = create_asset_mock.await_args.args[2]
        self.assertEqual(asset_payload["provider_metadata"]["source"], "rewrite")
        self.assertEqual(asset_payload["provider_metadata"]["document_version"], 2)
        self.assertEqual(asset_payload["provider_metadata"]["conversation_id"], "conv_1")

    async def test_regenerate_starts_fresh_conversation_and_creates_next_version(self):
        state = _FakeState(
            data={
                **production_flow.new_production_state(),
                bot_enums.PRODUCTION_BRIEF_ID_KEY: 10,
                bot_enums.PRODUCTION_GENERATED_SCRIPT_KEY: "Production doc v2",
                bot_enums.PRODUCTION_CONVERSATION_ID_KEY: "conv_1",
            }
        )
        message = _message()
        session = SimpleNamespace()
        existing_brief = SimpleNamespace(
            id=10,
            provider=None,
            status="review",
            generated_script="Production doc v2",
            creative_context={"conversation_id": "conv_1", "document_version": 2},
        )
        existing_assets = [
            SimpleNamespace(asset_kind="generated_script", provider_metadata={"document_version": 1}),
            SimpleNamespace(asset_kind="generated_script", provider_metadata={"document_version": 2}),
        ]
        response = SimpleNamespace(text="Production doc v3", conversation_id="conv_2")
        updated_brief = SimpleNamespace(
            id=10,
            provider=None,
            status="review",
            generated_script="Production doc v3",
            creative_context={"conversation_id": "conv_2", "document_version": 3},
        )

        with patch("src.bot.helpers.production_flow.get_session", _session_factory(session)), \
             patch("src.bot.helpers.production_flow.get_production_brief", AsyncMock(return_value=existing_brief)), \
             patch("src.bot.helpers.production_flow.list_production_assets_for_brief", AsyncMock(return_value=existing_assets)), \
             patch("src.bot.helpers.production_flow.screenwriter.send_message", Mock(return_value=object())) as send_message_mock, \
             patch("src.bot.helpers.production_flow.run_with_action", AsyncMock(return_value=response)), \
             patch("src.bot.helpers.production_flow.update_production_brief", AsyncMock(return_value=updated_brief)), \
             patch("src.bot.helpers.production_flow.create_production_asset", AsyncMock(return_value=SimpleNamespace(id=3))) as create_asset_mock:
            brief = await production_flow.ensure_production_brief(
                message,
                state,
                source="regenerate",
            )

        self.assertIs(brief, updated_brief)
        self.assertIsNone(send_message_mock.call_args.kwargs["conversation_id"])
        self.assertEqual(state.data[bot_enums.PRODUCTION_CONVERSATION_ID_KEY], "conv_2")
        self.assertEqual(state.data[bot_enums.PRODUCTION_DOCUMENT_VERSION_KEY], 3)
        asset_payload = create_asset_mock.await_args.args[2]
        self.assertEqual(asset_payload["provider_metadata"]["source"], "regenerate")
        self.assertEqual(asset_payload["provider_metadata"]["document_version"], 3)
        self.assertEqual(asset_payload["provider_metadata"]["conversation_id"], "conv_2")

    async def test_approve_production_document_moves_brief_to_ready(self):
        state = _FakeState(data={**production_flow.new_production_state(), bot_enums.PRODUCTION_BRIEF_ID_KEY: 12})
        message = _message()
        session = SimpleNamespace()
        existing_brief = SimpleNamespace(id=12, status="review")
        updated_brief = SimpleNamespace(id=12, status="ready")

        with patch("src.bot.helpers.production_flow.get_session", _session_factory(session)), \
             patch("src.bot.helpers.production_flow.get_production_brief", AsyncMock(return_value=existing_brief)), \
             patch("src.bot.helpers.production_flow.update_production_brief", AsyncMock(return_value=updated_brief)) as update_brief_mock:
            brief = await production_flow.approve_production_document(message, state)

        self.assertIs(brief, updated_brief)
        self.assertEqual(update_brief_mock.await_args.kwargs["status"], "ready")
        self.assertEqual(state.data[bot_enums.PRODUCTION_BRIEF_STATUS_KEY], "ready")

    async def test_cleanup_production_run_shots_after_final_keeps_only_final_files(self):
        state = _FakeState(
            data={
                **production_flow.new_production_state(),
                bot_enums.PRODUCTION_BRIEF_ID_KEY: 10,
                bot_enums.PRODUCTION_RUN_ID_KEY: 20,
            }
        )
        message = _message()
        session = SimpleNamespace(execute=AsyncMock())
        run = SimpleNamespace(provider_metadata_json={"veo_checkpoint": {"plan": {}}, "keep": "yes"})

        with TemporaryDirectory() as tmp_dir:
            media_dir = Path(tmp_dir) / "productions"
            run_dir = media_dir / "10" / "20"
            final_path = run_dir / "final_stitched.mp4"
            telegram_path = run_dir / "final_stitched.telegram.mp4"
            scene_copy_path = run_dir / "scene_01.mp4"
            segment_path = run_dir / "scene_1" / "segment_01_variant_01.mp4"
            checkpoint_path = run_dir / "checkpoint" / "ledger" / "last_approved_frame.png"
            for path in (final_path, telegram_path, scene_copy_path, segment_path, checkpoint_path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(path.name.encode())

            with patch("src.bot.helpers.production_flow.PRODUCTIONS_MEDIA_DIR", media_dir), \
                 patch("src.bot.helpers.production_flow.get_session", _session_factory(session)), \
                 patch("src.bot.helpers.production_flow.get_production_run", AsyncMock(return_value=run)), \
                 patch("src.bot.helpers.production_flow.update_production_run", AsyncMock(return_value=run)) as update_run_mock:
                await production_flow.cleanup_production_run_shots_after_final(
                    message,
                    state,
                    keep_paths=[final_path, telegram_path],
                )

            self.assertTrue(final_path.exists())
            self.assertTrue(telegram_path.exists())
            self.assertFalse(scene_copy_path.exists())
            self.assertFalse(segment_path.exists())
            self.assertFalse(checkpoint_path.exists())
            self.assertFalse((run_dir / "scene_1").exists())
            self.assertFalse((run_dir / "checkpoint").exists())

        session.execute.assert_awaited_once()
        self.assertEqual(update_run_mock.await_args.kwargs["provider_metadata_json"], {"keep": "yes"})


if __name__ == "__main__":
    unittest.main()
