from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import ProductionAsset, ProductionBrief, ProductionRun, ProductionRunPersonage


async def create_production_brief(session: AsyncSession, user_id: int, payload: dict[str, Any]) -> ProductionBrief:
    brief = ProductionBrief(user_id=user_id, **payload)
    session.add(brief)
    await session.flush()
    await session.refresh(brief)
    return brief


async def update_production_brief(session: AsyncSession, brief: ProductionBrief, **changes: Any) -> ProductionBrief:
    for key, value in changes.items():
        setattr(brief, key, value)
    session.add(brief)
    await session.flush()
    await session.refresh(brief)
    return brief


async def get_production_brief(session: AsyncSession, user_id: int, brief_id: int) -> ProductionBrief | None:
    query: Select[tuple[ProductionBrief]] = select(ProductionBrief).where(
        ProductionBrief.user_id == user_id,
        ProductionBrief.id == brief_id,
    )
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def list_production_briefs(session: AsyncSession, user_id: int, *, limit: int = 20) -> list[ProductionBrief]:
    query: Select[tuple[ProductionBrief]] = (
        select(ProductionBrief)
        .where(ProductionBrief.user_id == user_id)
        .order_by(ProductionBrief.updated_at.desc(), ProductionBrief.id.desc())
        .limit(limit)
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def create_production_run(
    session: AsyncSession,
    *,
    user_id: int,
    brief_id: int,
    provider: str,
    status: str,
    settings_json: dict[str, Any] | None = None,
    provider_metadata_json: dict[str, Any] | None = None,
) -> ProductionRun:
    run = ProductionRun(
        user_id=user_id,
        brief_id=brief_id,
        provider=provider,
        status=status,
        settings_json=settings_json,
        provider_metadata_json=provider_metadata_json,
    )
    session.add(run)
    await session.flush()
    await session.refresh(run)
    return run


async def update_production_run(session: AsyncSession, run: ProductionRun, **changes: Any) -> ProductionRun:
    for key, value in changes.items():
        setattr(run, key, value)
    session.add(run)
    await session.flush()
    await session.refresh(run)
    return run


async def get_production_run(session: AsyncSession, user_id: int, run_id: int) -> ProductionRun | None:
    query: Select[tuple[ProductionRun]] = select(ProductionRun).where(
        ProductionRun.user_id == user_id,
        ProductionRun.id == run_id,
    )
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def list_production_runs_for_brief(session: AsyncSession, user_id: int, brief_id: int) -> list[ProductionRun]:
    query: Select[tuple[ProductionRun]] = (
        select(ProductionRun)
        .where(ProductionRun.user_id == user_id, ProductionRun.brief_id == brief_id)
        .order_by(ProductionRun.created_at.desc(), ProductionRun.id.desc())
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def get_latest_production_run_for_brief(session: AsyncSession, user_id: int, brief_id: int) -> ProductionRun | None:
    query: Select[tuple[ProductionRun]] = (
        select(ProductionRun)
        .where(ProductionRun.user_id == user_id, ProductionRun.brief_id == brief_id)
        .order_by(ProductionRun.created_at.desc(), ProductionRun.id.desc())
        .limit(1)
    )
    result = await session.execute(query)
    return result.scalar_one_or_none()


async def get_latest_resumable_production_run(session: AsyncSession, user_id: int, *, limit: int = 20) -> ProductionRun | None:
    query: Select[tuple[ProductionRun]] = (
        select(ProductionRun)
        .where(
            ProductionRun.user_id == user_id,
            ProductionRun.provider == "veo",
            ProductionRun.final_asset_id.is_(None),
            ProductionRun.status.in_(["created", "running", "failed", "review"]),
        )
        .order_by(ProductionRun.updated_at.desc(), ProductionRun.id.desc())
        .limit(limit)
    )
    result = await session.execute(query)
    for run in result.scalars().all():
        metadata = getattr(run, "provider_metadata_json", None) or {}
        if isinstance(metadata, dict) and isinstance(metadata.get("veo_checkpoint"), dict):
            return run
    return None


async def replace_production_run_personages(session: AsyncSession, run_id: int, personage_ids: Sequence[int]) -> list[ProductionRunPersonage]:
    await session.execute(delete(ProductionRunPersonage).where(ProductionRunPersonage.run_id == run_id))
    result: list[ProductionRunPersonage] = []
    for order_index, personage_id in enumerate(personage_ids):
        item = ProductionRunPersonage(run_id=run_id, personage_id=int(personage_id), order_index=order_index)
        session.add(item)
        result.append(item)
    await session.flush()
    return result


async def list_production_run_personages(session: AsyncSession, run_id: int) -> list[ProductionRunPersonage]:
    query: Select[tuple[ProductionRunPersonage]] = (
        select(ProductionRunPersonage)
        .where(ProductionRunPersonage.run_id == run_id)
        .order_by(ProductionRunPersonage.order_index.asc(), ProductionRunPersonage.id.asc())
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def create_production_asset(session: AsyncSession, user_id: int, payload: dict[str, Any]) -> ProductionAsset:
    asset = ProductionAsset(user_id=user_id, **payload)
    session.add(asset)
    await session.flush()
    await session.refresh(asset)
    return asset


async def list_production_assets_for_run(session: AsyncSession, run_id: int) -> list[ProductionAsset]:
    query: Select[tuple[ProductionAsset]] = (
        select(ProductionAsset)
        .where(ProductionAsset.run_id == run_id)
        .order_by(ProductionAsset.created_at.asc(), ProductionAsset.id.asc())
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def list_production_assets_for_brief(session: AsyncSession, brief_id: int) -> list[ProductionAsset]:
    query: Select[tuple[ProductionAsset]] = (
        select(ProductionAsset)
        .where(ProductionAsset.brief_id == brief_id)
        .order_by(ProductionAsset.created_at.asc(), ProductionAsset.id.asc())
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def get_latest_final_asset_for_brief(session: AsyncSession, brief_id: int) -> ProductionAsset | None:
    query: Select[tuple[ProductionAsset]] = (
        select(ProductionAsset)
        .where(ProductionAsset.brief_id == brief_id, ProductionAsset.asset_kind == "final_video")
        .order_by(ProductionAsset.created_at.desc(), ProductionAsset.id.desc())
        .limit(1)
    )
    result = await session.execute(query)
    return result.scalar_one_or_none()
