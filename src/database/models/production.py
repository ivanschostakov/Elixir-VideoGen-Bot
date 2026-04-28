from __future__ import annotations

from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Integer, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.database.base import Base, BigIntPrimaryKeyMixin, TimestampMixin
from src.production.enums import (
    ProductionAssetStatus,
    ProductionBriefStatus,
    ProductionRunStatus,
    ProductionVideoProvider,
)


class ProductionBrief(Base, BigIntPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "production_briefs"

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default=ProductionBriefStatus.DRAFT.value)
    provider: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    audience: Mapped[str] = mapped_column(Text, nullable=False)
    main_hero: Mapped[str] = mapped_column(Text, nullable=False, default="")
    main_idea: Mapped[str] = mapped_column(Text, nullable=False, default="")
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    duration: Mapped[str] = mapped_column(Text, nullable=False)
    offer: Mapped[str] = mapped_column(Text, nullable=False)
    cta: Mapped[str] = mapped_column(Text, nullable=False)
    hook_angle: Mapped[str] = mapped_column(Text, nullable=False)
    tone_style: Mapped[str] = mapped_column(Text, nullable=False)
    must_show: Mapped[str] = mapped_column(Text, nullable=False)
    must_avoid: Mapped[str] = mapped_column(Text, nullable=False)
    generated_script: Mapped[str | None] = mapped_column(Text, nullable=True)
    creative_context: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    def provider_enum(self) -> ProductionVideoProvider | None:
        raw = (self.provider or "").strip()
        return ProductionVideoProvider(raw) if raw else None


class ProductionRun(Base, BigIntPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "production_runs"

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    brief_id: Mapped[int] = mapped_column(ForeignKey("production_briefs.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(Text, nullable=False, default=ProductionVideoProvider.VEO.value)
    status: Mapped[str] = mapped_column(Text, nullable=False, default=ProductionRunStatus.CREATED.value)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    settings_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    provider_metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    final_asset_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class ProductionRunPersonage(Base, BigIntPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "production_run_personages"

    run_id: Mapped[int] = mapped_column(ForeignKey("production_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    personage_id: Mapped[int] = mapped_column(ForeignKey("personages.id", ondelete="CASCADE"), nullable=False, index=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ProductionAsset(Base, BigIntPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "production_assets"

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    brief_id: Mapped[int] = mapped_column(ForeignKey("production_briefs.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("production_runs.id", ondelete="CASCADE"), nullable=True, index=True)
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    asset_kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default=ProductionAssetStatus.CREATED.value)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
