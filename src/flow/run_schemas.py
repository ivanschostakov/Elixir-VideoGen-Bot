import math

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from google.genai import types
from google.genai.types import GeneratedVideo
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _clean_text(value: str | None, *, field_name: str) -> str:
    cleaned = " ".join((value or "").strip().split())
    if not cleaned: raise ValueError(f"{field_name} не должен быть пустым")
    return cleaned


def _clean_optional_text(value: str | None) -> str | None:
    if value is None: return None
    cleaned = " ".join(value.strip().split())
    return cleaned or None


def _clean_text_list(values: list[str] | None) -> list[str]:
    result: list[str] = []
    for value in values or []:
        cleaned = " ".join(str(value or "").strip().split())
        if cleaned and cleaned not in result: result.append(cleaned)
    return result


class VeoReferenceType(str, Enum):
    ASSET = "asset"
    STYLE = "style"

    def to_gemini_type(self) -> types.VideoGenerationReferenceType:
        if self is VeoReferenceType.STYLE: return types.VideoGenerationReferenceType.STYLE
        return types.VideoGenerationReferenceType.ASSET


class VeoSceneSpeechMode(str, Enum):
    SPEAKING = "speaking"
    NON_SPEAKING = "non_speaking"


class VeoSceneGenerationMode(str, Enum):
    EXTENSION_CHAIN = "extension_chain"
    SHOT_CHAIN = "shot_chain"


class VeoAspectRatio(str, Enum):
    LANDSCAPE = "16:9"
    PORTRAIT = "9:16"


class VeoResolution(str, Enum):
    HD_720 = "720p"
    HD_1080 = "1080p"


class VeoPersonGeneration(str, Enum):
    DONT_ALLOW = "DONT_ALLOW"
    ALLOW_ADULT = "ALLOW_ADULT"
    ALLOW_ALL = "ALLOW_ALL"


class RenderUnitKind(str, Enum):
    BASE = "base"
    EXTENSION = "extension"
    ROLLOVER = "rollover"
    SHOT = "shot"


class VeoReferenceImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    instruction: str = Field(description="How the generator should use this image in the shot")
    mime_type: str = "image/jpeg"
    image_bytes: bytes
    reference_type: VeoReferenceType = VeoReferenceType.ASSET

    @field_validator("filename")
    @classmethod
    def normalize_filename(cls, value: str) -> str: return _clean_text(value, field_name="Имя файла")

    @field_validator("instruction")
    @classmethod
    def normalize_instruction(cls, value: str) -> str: return _clean_text(value, field_name="Инструкция к референсу")

    @field_validator("mime_type")
    @classmethod
    def normalize_mime_type(cls, value: str) -> str:
        cleaned = value.strip().lower()
        return cleaned or "image/jpeg"

    def to_gemini_reference_image(self) -> types.VideoGenerationReferenceImage:
        return types.VideoGenerationReferenceImage(
            image=types.Image(image_bytes=self.image_bytes, mime_type=self.mime_type),
            reference_type=self.reference_type.to_gemini_type(),
        )

    def prompt_directive(self, index: int) -> str:
        label = "style reference" if self.reference_type is VeoReferenceType.STYLE else "asset reference"
        return f"REF_{index:02d} ({label}): {self.instruction}"


class CharacterBible(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character_id: int | None = None
    name: str
    role: str | None = None
    appearance: str | None = None
    clothing: str | None = None
    age_marker: str | None = None
    personality: str | None = None
    voice_style: str | None = None
    signature_gestures: str | None = None
    props: str | None = None
    source: str | None = None
    continuity_non_negotiables: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        return _clean_text(value, field_name="Имя персонажа")

    @field_validator(
        "role",
        "appearance",
        "clothing",
        "age_marker",
        "personality",
        "voice_style",
        "signature_gestures",
        "props",
        "source",
    )
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None: return _clean_optional_text(value)

    @field_validator("continuity_non_negotiables")
    @classmethod
    def normalize_continuity_non_negotiables(cls, value: list[str]) -> list[str]: return _clean_text_list(value)

    def continuity_anchor_lines(self) -> list[str]:
        lines = [f"name: {self.name}"]
        for field_name in (
            "role",
            "appearance",
            "clothing",
            "age_marker",
            "personality",
            "voice_style",
            "signature_gestures",
            "props",
        ):
            field_value = getattr(self, field_name)
            if field_value:
                label = field_name.replace("_", " ")
                lines.append(f"{label}: {field_value}")
        for item in self.continuity_non_negotiables: lines.append(f"continuity lock: {item}")
        return lines


class StyleBible(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = "Preserve a coherent premium commercial look across all scenes."
    palette: str | None = None
    lighting: str | None = None
    texture: str | None = None
    camera_style: str | None = None
    mood: str | None = None
    source_notes: list[str] = Field(default_factory=list)
    keep_out: list[str] = Field(default_factory=list)

    @field_validator("summary")
    @classmethod
    def normalize_summary(cls, value: str) -> str:
        return _clean_text(value, field_name="Style summary")

    @field_validator("palette", "lighting", "texture", "camera_style", "mood")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("source_notes", "keep_out")
    @classmethod
    def normalize_lists(cls, value: list[str]) -> list[str]:
        return _clean_text_list(value)

    def anchor_lines(self) -> list[str]:
        lines = [self.summary]
        for field_name in ("palette", "lighting", "texture", "camera_style", "mood"):
            field_value = getattr(self, field_name)
            if field_value:
                lines.append(f"{field_name.replace('_', ' ')}: {field_value}")
        for note in self.source_notes:
            lines.append(f"style note: {note}")
        for note in self.keep_out:
            lines.append(f"style avoid: {note}")
        return lines


class DialogueLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: str
    text: str
    language: str | None = None
    tone: str | None = None
    accent: str | None = None
    delivery: str | None = None

    @field_validator("speaker", "text")
    @classmethod
    def normalize_required_fields(cls, value: str, info) -> str:
        return _clean_text(value, field_name=info.field_name)

    @field_validator("language", "tone", "accent", "delivery")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class VoiceLock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: str
    descriptors: list[str] = Field(default_factory=list)
    language: str | None = None
    tone: str | None = None
    accent: str | None = None
    delivery: str | None = None
    locked_lines: list[str] = Field(default_factory=list)

    @field_validator("speaker")
    @classmethod
    def normalize_speaker(cls, value: str) -> str:
        return _clean_text(value, field_name="speaker")

    @field_validator("descriptors", "locked_lines")
    @classmethod
    def normalize_lists(cls, value: list[str]) -> list[str]:
        return _clean_text_list(value)

    @field_validator("language", "tone", "accent", "delivery")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    def anchor_lines(self) -> list[str]:
        lines = [f"speaker: {self.speaker}"]
        for field_name in ("language", "tone", "accent", "delivery"):
            field_value = getattr(self, field_name)
            if field_value:
                lines.append(f"{field_name}: {field_value}")
        for descriptor in self.descriptors:
            lines.append(f"voice descriptor: {descriptor}")
        for line in self.locked_lines:
            lines.append(f"locked line: {line}")
        return lines


class VeoRenderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number_of_videos: int | None = None
    duration_seconds: int | None = None
    aspect_ratio: VeoAspectRatio | None = None
    resolution: VeoResolution | None = None
    person_generation: VeoPersonGeneration | None = None
    negative_prompt: str | None = None
    seed: int | None = None
    generate_audio: bool | None = None

    @field_validator("aspect_ratio", mode="before")
    @classmethod
    def normalize_aspect_ratio(cls, value: VeoAspectRatio | str | None) -> VeoAspectRatio | str | None:
        if not isinstance(value, str):
            return value
        return value.strip().replace(" ", "")

    @field_validator("resolution", mode="before")
    @classmethod
    def normalize_resolution(cls, value: VeoResolution | str | None) -> VeoResolution | str | None:
        if not isinstance(value, str):
            return value
        return value.strip().lower()

    @field_validator("person_generation", mode="before")
    @classmethod
    def normalize_person_generation(cls, value: VeoPersonGeneration | str | None) -> VeoPersonGeneration | str | None:
        if not isinstance(value, str):
            return value
        return value.strip().upper()

    @field_validator("duration_seconds")
    @classmethod
    def force_supported_duration(cls, value: int | None) -> int | None:
        if value is None:
            return value
        if value not in {7, 8}:
            raise ValueError("duration_seconds must be 7 or 8 for Veo generation")
        return value

    @field_validator("number_of_videos")
    @classmethod
    def clamp_number_of_videos(cls, value: int | None) -> int | None:
        if value is None:
            return value
        if value != 1:
            raise ValueError("number_of_videos must be exactly 1 for Veo generation")
        return value

    @field_validator("generate_audio")
    @classmethod
    def force_generate_audio(cls, value: bool | None) -> bool | None:
        if value is None:
            return value
        if value is not True:
            raise ValueError("generate_audio must be true for Veo generation")
        return value

    @field_validator("negative_prompt")
    @classmethod
    def normalize_negative_prompt(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("seed")
    @classmethod
    def validate_seed(cls, value: int | None) -> int | None:
        if value is None:
            return value
        if value < 0:
            raise ValueError("seed must be non-negative")
        return value

    @model_validator(mode="after")
    def enforce_generation_constraints(self):
        if self.duration_seconds is None:
            self.duration_seconds = 8
        if self.number_of_videos is None:
            self.number_of_videos = 1
        if self.generate_audio is None:
            self.generate_audio = True
        return self


class VeoRenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(description="Final Veo-ready request")
    config: VeoRenderConfig = Field(default_factory=VeoRenderConfig)

    @field_validator("prompt")
    @classmethod
    def normalize_prompt(cls, value: str) -> str:
        return _clean_text(value, field_name="Prompt")

    def to_gemini_config(self, *, duration_seconds: int = 8) -> types.GenerateVideosConfig:
        payload = self.config.model_dump(mode="json", exclude_none=True)
        payload["duration_seconds"] = duration_seconds
        payload["number_of_videos"] = 1
        payload["generate_audio"] = True
        payload.setdefault("aspect_ratio", "16:9")
        payload["resolution"] = payload.get("resolution") or "1080p"
        payload.setdefault("person_generation", types.PersonGeneration.ALLOW_ALL.value)
        payload["person_generation"] = types.PersonGeneration.ALLOW_ALL.value

        try:
            return types.GenerateVideosConfig(**payload)
        except Exception:
            payload.pop("seed", None)
            return types.GenerateVideosConfig(**payload)


class ScenePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str
    purpose: str
    speech_mode: VeoSceneSpeechMode = VeoSceneSpeechMode.NON_SPEAKING
    target_duration_sec: int = 8
    dialogue_lines: list[DialogueLine] = Field(default_factory=list)
    voice_lock: VoiceLock | None = None
    continuity_anchors: list[str] = Field(default_factory=list)
    generation_mode: VeoSceneGenerationMode = VeoSceneGenerationMode.SHOT_CHAIN
    seed: int | None = None
    base_request: VeoRenderRequest | None = None
    extension_request: VeoRenderRequest | None = None
    shot_requests: list[VeoRenderRequest] = Field(default_factory=list)

    @field_validator("scene_id", "purpose")
    @classmethod
    def normalize_required_fields(cls, value: str, info) -> str:
        return _clean_text(value, field_name=info.field_name)

    @field_validator("continuity_anchors")
    @classmethod
    def normalize_continuity_anchors(cls, value: list[str]) -> list[str]:
        return _clean_text_list(value)

    @field_validator("target_duration_sec")
    @classmethod
    def clamp_target_duration(cls, value: int) -> int:
        return max(4, int(value))

    @model_validator(mode="after")
    def normalize_scene(self):
        if self.dialogue_lines and self.voice_lock is None:
            first_line = self.dialogue_lines[0]
            self.voice_lock = VoiceLock(
                speaker=first_line.speaker,
                language=first_line.language,
                tone=first_line.tone,
                accent=first_line.accent,
                delivery=first_line.delivery,
                locked_lines=[line.text for line in self.dialogue_lines],
            )

        if self.speech_mode is VeoSceneSpeechMode.SPEAKING and self.generation_mode is VeoSceneGenerationMode.SHOT_CHAIN:
            self.generation_mode = VeoSceneGenerationMode.EXTENSION_CHAIN

        if self.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN:
            if self.base_request is None:
                if self.shot_requests:
                    self.base_request = self.shot_requests[0]
                else:
                    raise ValueError("Для extension_chain сцены нужен base_request")
            if self.extension_request is None:
                self.extension_request = self.base_request.model_copy(deep=True)
            self.shot_requests = []
        else:
            if not self.shot_requests:
                if self.base_request is None:
                    raise ValueError("Для shot_chain сцены нужен хотя бы один request")
                self.shot_requests = [self.base_request.model_copy(deep=True)]
            self.base_request = self.shot_requests[0].model_copy(deep=True)
            self.extension_request = None

        if self.seed is not None:
            for request in self.flattened_requests():
                request.config.seed = self.seed
        elif self.base_request and self.base_request.config.seed is not None:
            self.seed = self.base_request.config.seed

        return self

    def flattened_requests(self) -> list[VeoRenderRequest]:
        if self.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN:
            requests = [self.base_request.model_copy(deep=True)] if self.base_request else []
            if self.extension_request is not None:
                requests.append(self.extension_request.model_copy(deep=True))
            return requests
        return [request.model_copy(deep=True) for request in self.shot_requests]

    def as_shot_chain(self) -> "ScenePlan":
        if self.generation_mode is VeoSceneGenerationMode.SHOT_CHAIN:
            return self.model_copy(deep=True)

        template = self.extension_request or self.base_request
        if template is None:
            raise ValueError("Нельзя перевести сцену в shot_chain без request")
        requests = [self.base_request.model_copy(deep=True)]
        shot_count = max(1, math.ceil(self.target_duration_sec / 8))
        while len(requests) < shot_count:
            next_request = template.model_copy(deep=True)
            if "continue" not in next_request.prompt.lower():
                next_request.prompt = (
                    f"{next_request.prompt.rstrip('.')}. Continue the same scene naturally from the previous approved frame "
                    "with the same character, same wardrobe, same voice, and no reset."
                )
            requests.append(next_request)
        return self.model_copy(
            update={
                "generation_mode": VeoSceneGenerationMode.SHOT_CHAIN,
                "shot_requests": requests,
                "base_request": requests[0].model_copy(deep=True),
                "extension_request": None,
            },
            deep=True,
        )

    def as_extension_chain(self) -> "ScenePlan":
        if self.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN:
            return self.model_copy(deep=True)

        base_request = self.base_request or (self.shot_requests[0] if self.shot_requests else None)
        if base_request is None:
            raise ValueError("Нельзя перевести сцену в extension_chain без request")

        extension_template = self.shot_requests[1] if len(self.shot_requests) > 1 else base_request
        return self.model_copy(
            update={
                "generation_mode": VeoSceneGenerationMode.EXTENSION_CHAIN,
                "base_request": base_request.model_copy(deep=True),
                "extension_request": extension_template.model_copy(deep=True),
                "shot_requests": [],
            },
            deep=True,
        )

    def split_into_pair(self) -> tuple["ScenePlan", "ScenePlan"]:
        if self.target_duration_sec <= 8:
            raise ValueError("Сцену короче или равную 8 секундам не нужно split-ить")

        first_duration = max(8, self.target_duration_sec // 2)
        second_duration = max(8, self.target_duration_sec - first_duration)
        split_index = max(1, len(self.dialogue_lines) // 2) if self.dialogue_lines else 0
        first_dialogue = self.dialogue_lines[:split_index] if split_index else []
        second_dialogue = self.dialogue_lines[split_index:] if split_index else self.dialogue_lines

        base_request = self.base_request or (self.shot_requests[0] if self.shot_requests else None)
        if base_request is None:
            raise ValueError("Сцену нельзя split-ить без base request")

        second_request = self.extension_request or base_request
        first_scene = ScenePlan(
            scene_id=f"{self.scene_id}_a",
            purpose=self.purpose,
            speech_mode=self.speech_mode,
            target_duration_sec=first_duration,
            dialogue_lines=[line.model_copy(deep=True) for line in first_dialogue],
            voice_lock=self.voice_lock.model_copy(deep=True) if self.voice_lock else None,
            continuity_anchors=list(self.continuity_anchors),
            generation_mode=self.generation_mode,
            seed=self.seed,
            base_request=base_request.model_copy(deep=True),
            extension_request=(self.extension_request or base_request).model_copy(deep=True)
            if self.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN
            else None,
            shot_requests=[item.model_copy(deep=True) for item in self.shot_requests] if self.generation_mode is VeoSceneGenerationMode.SHOT_CHAIN else [],
        )
        second_scene = ScenePlan(
            scene_id=f"{self.scene_id}_b",
            purpose=self.purpose,
            speech_mode=self.speech_mode,
            target_duration_sec=second_duration,
            dialogue_lines=[line.model_copy(deep=True) for line in second_dialogue],
            voice_lock=self.voice_lock.model_copy(deep=True) if self.voice_lock else None,
            continuity_anchors=list(self.continuity_anchors),
            generation_mode=self.generation_mode,
            seed=self.seed,
            base_request=second_request.model_copy(deep=True),
            extension_request=(self.extension_request or second_request).model_copy(deep=True)
            if self.generation_mode is VeoSceneGenerationMode.EXTENSION_CHAIN
            else None,
            shot_requests=[item.model_copy(deep=True) for item in self.shot_requests] if self.generation_mode is VeoSceneGenerationMode.SHOT_CHAIN else [],
        )

        if first_scene.generation_mode is VeoSceneGenerationMode.SHOT_CHAIN:
            first_scene = first_scene.as_shot_chain()
            second_scene = second_scene.as_shot_chain()
        return first_scene, second_scene


class SceneQualityCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    same_voice: bool | None = None
    same_face: bool | None = None
    same_location: bool | None = None
    style_match: bool | None = None
    lip_sync_ok: bool | None = None
    no_extra_people_or_objects: bool | None = None
    issues: list[str] = Field(default_factory=list)
    status: str = "pending_manual_review"

    @field_validator("issues")
    @classmethod
    def normalize_issues(cls, value: list[str]) -> list[str]:
        return _clean_text_list(value)

    @model_validator(mode="after")
    def derive_status(self):
        checks = (
            self.same_voice,
            self.same_face,
            self.same_location,
            self.style_match,
            self.lip_sync_ok,
            self.no_extra_people_or_objects,
        )
        if any(item is False for item in checks):
            self.status = "failed"
        elif checks and all(item is True for item in checks if item is not None) and None not in checks:
            self.status = "passed"
        else:
            self.status = "pending_manual_review"
        return self


class ContinuityLedger(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical_character_anchors: list[str] = Field(default_factory=list)
    style_anchors: list[str] = Field(default_factory=list)
    location_anchors: list[str] = Field(default_factory=list)
    active_wardrobe: list[str] = Field(default_factory=list)
    active_props: list[str] = Field(default_factory=list)
    previous_approved_mode: VeoSceneGenerationMode | None = None
    previous_approved_seed: int | None = None
    previous_scene_id: str | None = None
    last_approved_frame_png: bytes | None = None
    scene_boundary_frames: dict[str, bytes] = Field(default_factory=dict)
    known_drift_notes: list[str] = Field(default_factory=list)
    retry_strategy: str | None = None

    @field_validator(
        "canonical_character_anchors",
        "style_anchors",
        "location_anchors",
        "active_wardrobe",
        "active_props",
        "known_drift_notes",
    )
    @classmethod
    def normalize_lists(cls, value: list[str]) -> list[str]:
        return _clean_text_list(value)

    @field_validator("retry_strategy")
    @classmethod
    def normalize_retry_strategy(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class VeoRenderPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character_bibles: list[CharacterBible] = Field(default_factory=list)
    style_bible: StyleBible = Field(default_factory=StyleBible)
    scenes: list[ScenePlan] = Field(default_factory=list, min_length=1)

    @model_validator(mode="after")
    def normalize_plan(self):
        used_scene_ids: set[str] = set()
        for index, scene in enumerate(self.scenes, start=1):
            if scene.scene_id in used_scene_ids:
                scene.scene_id = f"{scene.scene_id}_{index}"
            used_scene_ids.add(scene.scene_id)
            if scene.speech_mode is VeoSceneSpeechMode.SPEAKING and scene.generation_mode is not VeoSceneGenerationMode.EXTENSION_CHAIN:
                scene.generation_mode = VeoSceneGenerationMode.EXTENSION_CHAIN
                scene = ScenePlan.model_validate(scene.model_dump(mode="json"))
                self.scenes[index - 1] = scene
        return self


@dataclass(slots=True)
class VeoSegmentArtifact:
    segment_index: int
    request: VeoRenderRequest
    primary_generated: GeneratedVideo
    primary_video_path: Path
    first_frame_png: bytes
    mid_frame_png: bytes
    last_frame_png: bytes
    scene_id: str | None = None
    unit_kind: RenderUnitKind = RenderUnitKind.SHOT
    duration_seconds: float | None = None

    def __str__(self) -> str:
        prompt_preview = self.request.prompt.replace("\n", " ").strip()
        if len(prompt_preview) > 60:
            prompt_preview = f"{prompt_preview[:57]}..."
        return (
            "VeoSegmentArtifact("
            f"segment_index={self.segment_index}, "
            f"scene_id={self.scene_id!r}, "
            f"unit_kind={self.unit_kind.value!r}, "
            f"primary_video_path={str(self.primary_video_path)!r}, "
            f"first_frame_png={len(self.first_frame_png)} bytes, "
            f"mid_frame_png={len(self.mid_frame_png)} bytes, "
            f"last_frame_png={len(self.last_frame_png)} bytes, "
            f"prompt={prompt_preview!r}"
            ")"
        )


@dataclass(slots=True)
class RenderUnit:
    scene_id: str
    unit_index: int
    kind: RenderUnitKind
    artifact: VeoSegmentArtifact
    retry_count: int = 0
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SceneRun:
    scene_index: int
    scene: ScenePlan
    render_units: list[RenderUnit]
    approved_video_path: Path
    approved_first_frame_png: bytes
    approved_last_frame_png: bytes
    qa_report: SceneQualityCheck

    def __str__(self) -> str:
        return (
            "SceneRun("
            f"scene_index={self.scene_index}, "
            f"scene_id={self.scene.scene_id!r}, "
            f"generation_mode={self.scene.generation_mode.value!r}, "
            f"render_units={len(self.render_units)}, "
            f"approved_video_path={str(self.approved_video_path)!r}, "
            f"qa_status={self.qa_report.status!r}"
            ")"
        )


@dataclass(slots=True)
class VeoPlanRun:
    plan: VeoRenderPlan
    segments_dir: Path
    segments: list[VeoSegmentArtifact]
    generated_videos: list[GeneratedVideo]
    scene_runs: list[SceneRun] = field(default_factory=list)

    def __str__(self) -> str:
        requests_count = sum(len(scene.flattened_requests()) for scene in self.plan.scenes)
        return (
            "VeoPlanRun("
            f"segments_dir={str(self.segments_dir)!r}, "
            f"scenes={len(self.plan.scenes)}, "
            f"requests={requests_count}, "
            f"segments={len(self.segments)}, "
            f"scene_runs={len(self.scene_runs)}, "
            f"generated_videos={len(self.generated_videos)}"
            ")"
        )
