from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from unittest.mock import patch

from src.bot import enums as bot_enums
from src.bot.helpers.veo_resume import apply_veo_checkpoint_to_state_data, build_veo_checkpoint
from src.flow.run_schemas import (
    ContinuityLedger,
    RenderUnit,
    RenderUnitKind,
    SceneQualityCheck,
    ScenePlan,
    SceneRun,
    VeoRenderPlan,
    VeoRenderRequest,
    VeoSegmentArtifact,
    VeoSceneGenerationMode,
)


def _scene() -> ScenePlan:
    return ScenePlan(
        scene_id="scene_1",
        purpose="Product reveal",
        generation_mode=VeoSceneGenerationMode.SHOT_CHAIN,
        shot_requests=[VeoRenderRequest(prompt="Macro shot of the product bottle.")],
    )


class VeoResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_checkpoint_round_trips_pending_and_approved_scene_runs(self):
        with TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            video_path = tmp_path / "scene.mp4"
            video_path.write_bytes(b"video")
            scene = _scene()
            artifact = VeoSegmentArtifact(
                segment_index=1,
                request=scene.shot_requests[0],
                primary_generated=None,
                primary_video_path=video_path,
                first_frame_png=b"first",
                mid_frame_png=b"mid",
                last_frame_png=b"last",
                scene_id=scene.scene_id,
                unit_kind=RenderUnitKind.SHOT,
                duration_seconds=8.0,
            )
            scene_run = SceneRun(
                scene_index=1,
                scene=scene,
                render_units=[RenderUnit(scene_id=scene.scene_id, unit_index=1, kind=RenderUnitKind.SHOT, artifact=artifact)],
                approved_video_path=video_path,
                approved_first_frame_png=b"approved-first",
                approved_last_frame_png=b"approved-last",
                qa_report=SceneQualityCheck(same_face=True),
            )
            plan = VeoRenderPlan(scenes=[scene])
            state_data = {
                bot_enums.PRODUCTION_BRIEF_ID_KEY: 10,
                bot_enums.PRODUCTION_RUN_ID_KEY: 20,
                "veo_plan": plan,
                "veo_current_scene_index": 2,
                "veo_segments_dir": str(tmp_path),
                "veo_current_scene_run": scene_run,
                "veo_approved_scene_runs": [scene_run],
                "veo_continuity_ledger": ContinuityLedger(
                    last_approved_frame_png=b"ledger-last",
                    scene_boundary_frames={scene.scene_id: b"boundary"},
                ),
                "veo_skipped_indices": [3],
            }

            with patch("src.bot.helpers.veo_resume.PRODUCTIONS_MEDIA_DIR", tmp_path / "productions"):
                checkpoint = await build_veo_checkpoint(state_data, brief_id=10, run_id=20)

            restored: dict[str, object] = {}
            apply_veo_checkpoint_to_state_data(restored, checkpoint)

        self.assertEqual(restored["veo_current_scene_index"], 2)
        self.assertIsInstance(restored["veo_plan"], VeoRenderPlan)
        self.assertEqual(len(restored["veo_approved_scene_runs"]), 1)
        self.assertIsInstance(restored["veo_current_scene_run"], SceneRun)
        self.assertEqual(restored["veo_current_scene_run"].approved_last_frame_png, b"approved-last")
        self.assertEqual(restored["veo_continuity_ledger"].last_approved_frame_png, b"ledger-last")
        self.assertEqual(restored["veo_skipped_indices"], [3])


if __name__ == "__main__":
    unittest.main()
