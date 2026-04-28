from enum import Enum


class ProductionVideoProvider(str, Enum):
    VEO = "veo"


class ProductionBriefStatus(str, Enum):
    DRAFT = "draft"
    REVIEW = "review"
    READY = "ready"
    ARCHIVED = "archived"


class ProductionRunStatus(str, Enum):
    CREATED = "created"
    RUNNING = "running"
    REVIEW = "review"
    APPROVED = "approved"
    FAILED = "failed"


class ProductionAssetKind(str, Enum):
    BRIEF_REFERENCE_IMAGE = "brief_reference_image"
    GENERATED_SCRIPT = "generated_script"
    VEO_PLAN = "veo_plan"
    VEO_SCENE_VIDEO = "veo_scene_video"
    FINAL_VIDEO = "final_video"
    ERROR_LOG = "error_log"


class ProductionAssetStatus(str, Enum):
    CREATED = "created"
    READY = "ready"
    FAILED = "failed"
