from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.bot.helpers.veo import VEO_MAX_ASSET_REFERENCE_IMAGES, build_veo_plan_source, partition_veo_references, veo_asset_references_for_generation
from src.flow.run_schemas import (
    CharacterBible,
    DialogueLine,
    ScenePlan,
    StyleBible,
    VeoReferenceImageInput,
    VeoReferenceType,
    VeoRenderPlan,
    VeoRenderRequest,
    VeoSceneGenerationMode,
    VeoSceneSpeechMode,
)


def _request(prompt: str, *, seed: int | None = None) -> VeoRenderRequest:
    request = VeoRenderRequest(prompt=prompt)
    request.config.seed = seed
    return request


class SceneFirstFlowTests(unittest.TestCase):
    def test_speaking_scene_defaults_to_extension_chain_and_voice_lock(self):
        scene = ScenePlan(
            scene_id="scene_1",
            purpose="Hero introduces the product on camera",
            speech_mode=VeoSceneSpeechMode.SPEAKING,
            target_duration_sec=18,
            dialogue_lines=[
                DialogueLine(
                    speaker="Mila",
                    text="We finally made peptide care feel simple.",
                    language="English",
                    tone="warm",
                    delivery="confident",
                )
            ],
            continuity_anchors=["same wardrobe", "same lab set"],
            generation_mode=VeoSceneGenerationMode.SHOT_CHAIN,
            seed=1234,
            base_request=_request("Medium shot of Mila in a premium lab studio speaking to camera.", seed=1234),
        )

        self.assertEqual(scene.generation_mode, VeoSceneGenerationMode.EXTENSION_CHAIN)
        self.assertIsNotNone(scene.voice_lock)
        self.assertEqual(scene.voice_lock.locked_lines, ["We finally made peptide care feel simple."])
        self.assertEqual(scene.base_request.config.seed, 1234)
        self.assertEqual(scene.extension_request.config.seed, 1234)

    def test_extension_scene_can_downgrade_to_shot_chain(self):
        scene = ScenePlan(
            scene_id="scene_2",
            purpose="Narrated product reveal",
            speech_mode=VeoSceneSpeechMode.SPEAKING,
            target_duration_sec=20,
            dialogue_lines=[DialogueLine(speaker="Narrator", text="Pure focus. Clean routine.")],
            continuity_anchors=["same product bottle", "same warm side light"],
            generation_mode=VeoSceneGenerationMode.EXTENSION_CHAIN,
            seed=77,
            base_request=_request("Close-up of the bottle on a marble counter.", seed=77),
        )

        downgraded = scene.as_shot_chain()
        self.assertEqual(downgraded.generation_mode, VeoSceneGenerationMode.SHOT_CHAIN)
        self.assertGreaterEqual(len(downgraded.shot_requests), 3)
        self.assertIn("Continue the same scene naturally", downgraded.shot_requests[1].prompt)

    def test_shot_chain_scene_can_upgrade_to_extension_chain(self):
        scene = ScenePlan(
            scene_id="scene_2b",
            purpose="Silent product beauty sequence",
            speech_mode=VeoSceneSpeechMode.NON_SPEAKING,
            target_duration_sec=16,
            continuity_anchors=["same bottle", "same background"],
            generation_mode=VeoSceneGenerationMode.SHOT_CHAIN,
            shot_requests=[
                _request("Macro shot of the bottle on a pedestal."),
                _request("Continue around the bottle with a slow orbit."),
            ],
        )

        upgraded = scene.as_extension_chain()
        self.assertEqual(upgraded.generation_mode, VeoSceneGenerationMode.EXTENSION_CHAIN)
        self.assertIsNotNone(upgraded.base_request)
        self.assertIsNotNone(upgraded.extension_request)
        self.assertEqual(upgraded.base_request.prompt, "Macro shot of the bottle on a pedestal.")
        self.assertEqual(upgraded.extension_request.prompt, "Continue around the bottle with a slow orbit.")

    def test_scene_split_returns_two_scene_ids(self):
        scene = ScenePlan(
            scene_id="scene_long",
            purpose="Long founder monologue with product demo",
            speech_mode=VeoSceneSpeechMode.SPEAKING,
            target_duration_sec=24,
            dialogue_lines=[
                DialogueLine(speaker="Founder", text="First line."),
                DialogueLine(speaker="Founder", text="Second line."),
                DialogueLine(speaker="Founder", text="Third line."),
                DialogueLine(speaker="Founder", text="Fourth line."),
            ],
            continuity_anchors=["same founder", "same bottle", "same window light"],
            generation_mode=VeoSceneGenerationMode.EXTENSION_CHAIN,
            base_request=_request("Medium close-up of the founder at the studio table."),
        )

        first_scene, second_scene = scene.split_into_pair()
        self.assertEqual(first_scene.scene_id, "scene_long_a")
        self.assertEqual(second_scene.scene_id, "scene_long_b")
        self.assertGreaterEqual(first_scene.target_duration_sec, 8)
        self.assertGreaterEqual(second_scene.target_duration_sec, 8)
        self.assertGreater(len(first_scene.dialogue_lines), 0)
        self.assertGreater(len(second_scene.dialogue_lines), 0)

    def test_plan_source_includes_character_bible_and_style_notes(self):
        references = [
            VeoReferenceImageInput(
                filename="asset.jpg",
                instruction="main hero wears this ivory trench coat",
                image_bytes=b"asset",
                reference_type=VeoReferenceType.ASSET,
            ),
            VeoReferenceImageInput(
                filename="style.jpg",
                instruction="warm dusty analog highlights with soft bloom",
                image_bytes=b"style",
                reference_type=VeoReferenceType.STYLE,
            ),
        ]
        character_bibles = [
            CharacterBible(
                name="Mila",
                role="founder",
                clothing="ivory trench coat",
                voice_style="calm velvet contralto",
                continuity_non_negotiables=["adult 26-40", "same coat", "same voice texture"],
            )
        ]

        asset_refs, style_refs = partition_veo_references(references)
        source = build_veo_plan_source("INT. STUDIO - founder speaks to camera.", references, character_bibles)

        self.assertEqual(len(asset_refs), 1)
        self.assertEqual(len(style_refs), 1)
        self.assertIn("CHARACTER BIBLES TO PRESERVE", source)
        self.assertIn("PROJECT STYLE BIBLE", source)
        self.assertIn("PHOTO ASSET REFERENCES", source)
        self.assertIn("STYLE BIBLE SOURCE NOTES", source)
        self.assertIn("same voice texture", source)

    def test_generation_references_include_selected_photos_with_uploaded_refs_and_cap(self):
        with TemporaryDirectory() as tmp_dir:
            selected_paths = []
            for index in range(2):
                path = Path(tmp_dir) / f"person_{index}.png"
                path.write_bytes(f"person-{index}".encode())
                selected_paths.append(path)

            state_data = {
                "veo_reference_images": [
                    VeoReferenceImageInput(filename="marina.jpg", instruction="Use as Marina", image_bytes=b"marina"),
                    VeoReferenceImageInput(filename="doctor.jpg", instruction="Use as doctor", image_bytes=b"doctor"),
                ],
                "selected_personages": [
                    {"name": f"Person {index}", "photo_path": str(path)}
                    for index, path in enumerate(selected_paths)
                ],
            }

            references = veo_asset_references_for_generation(state_data, include_selected_personages=True)

        self.assertEqual(len(references), VEO_MAX_ASSET_REFERENCE_IMAGES)
        self.assertEqual([reference.filename for reference in references], ["person_0.png", "person_1.png", "marina.jpg"])

    def test_generation_references_fallback_to_selected_photos_is_capped(self):
        with TemporaryDirectory() as tmp_dir:
            photo_paths = []
            for index in range(VEO_MAX_ASSET_REFERENCE_IMAGES + 1):
                path = Path(tmp_dir) / f"person_{index}.png"
                path.write_bytes(f"image-{index}".encode())
                photo_paths.append(path)

            state_data = {
                "veo_reference_images": [],
                "selected_personages": [
                    {"name": f"Person {index}", "photo_path": str(path)}
                    for index, path in enumerate(photo_paths)
                ],
            }

            references = veo_asset_references_for_generation(state_data, include_selected_personages=True)

        self.assertEqual(len(references), VEO_MAX_ASSET_REFERENCE_IMAGES)
        self.assertEqual([reference.filename for reference in references], ["person_0.png", "person_1.png", "person_2.png"])

    def test_scene_plan_flattens_requests_inside_render_plan(self):
        plan = VeoRenderPlan(
            character_bibles=[CharacterBible(name="Mila")],
            style_bible=StyleBible(summary="Warm premium skincare spot."),
            scenes=[
                ScenePlan(
                    scene_id="a",
                    purpose="Dialogue intro",
                    speech_mode=VeoSceneSpeechMode.SPEAKING,
                    target_duration_sec=14,
                    dialogue_lines=[DialogueLine(speaker="Mila", text="Hello there.")],
                    continuity_anchors=["same face", "same coat"],
                    generation_mode=VeoSceneGenerationMode.EXTENSION_CHAIN,
                    base_request=_request("Medium shot of Mila speaking to camera."),
                ),
                ScenePlan(
                    scene_id="b",
                    purpose="Silent product beauty shots",
                    speech_mode=VeoSceneSpeechMode.NON_SPEAKING,
                    target_duration_sec=8,
                    generation_mode=VeoSceneGenerationMode.SHOT_CHAIN,
                    continuity_anchors=["same bottle"],
                    shot_requests=[_request("Macro shot of the bottle rotating on a plinth.")],
                ),
            ],
        )

        self.assertEqual(len(plan.scenes), 2)
        self.assertEqual(sum(len(scene.flattened_requests()) for scene in plan.scenes), 3)


if __name__ == "__main__":
    unittest.main()
