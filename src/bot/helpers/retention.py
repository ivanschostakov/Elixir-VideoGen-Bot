from __future__ import annotations

import asyncio
import logging
import shutil

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

from config import (
    PRODUCTION_ARTIFACT_RETENTION_DAYS,
    PRODUCTION_RETENTION_CLEANUP_INTERVAL_SECONDS,
    PRODUCTIONS_MEDIA_DIR,
)
from src.bot.helpers.veo_resume import VEO_CHECKPOINT_KEY
from src.database import get_session
from src.database.models import ProductionAsset, ProductionRun
from src.production.enums import ProductionAssetKind

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _safe_media_path(path_value: object) -> Path | None:
    if not path_value:
        return None
    try:
        path = Path(str(path_value)).expanduser().resolve()
        media_root = PRODUCTIONS_MEDIA_DIR.resolve()
        if not path.is_relative_to(media_root):
            logger.warning("Skipping retention delete outside productions media dir: %s", path)
            return None
        return path
    except (OSError, RuntimeError, ValueError):
        logger.warning("Skipping invalid production media path during retention: %r", path_value)
        return None


def _final_asset_paths(asset: ProductionAsset) -> set[Path]:
    paths: set[Path] = set()
    file_path = _safe_media_path(getattr(asset, "file_path", None))
    if file_path is not None:
        paths.add(file_path)
        paths.add(file_path.with_name(f"{file_path.stem}.telegram.mp4"))

    metadata = getattr(asset, "provider_metadata", None) or {}
    if isinstance(metadata, dict):
        for key in ("telegram_file_path", "telegram_video_path", "compressed_file_path"):
            extra_path = _safe_media_path(metadata.get(key))
            if extra_path is not None:
                paths.add(extra_path)
    return paths


def _checkpoint_dir_for_run(run: ProductionRun) -> Path | None:
    brief_id = getattr(run, "brief_id", None)
    run_id = getattr(run, "id", None)
    if not brief_id or not run_id:
        return None
    return _safe_media_path(PRODUCTIONS_MEDIA_DIR / str(int(brief_id)) / str(int(run_id)) / "checkpoint")


def _remove_empty_parents(path: Path) -> None:
    media_root = PRODUCTIONS_MEDIA_DIR.resolve()
    current = path.parent if path.is_file() else path
    while current != media_root and current.is_relative_to(media_root):
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def _delete_path(path: Path) -> bool:
    if not path.exists() and not path.is_symlink():
        return False
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
        _remove_empty_parents(path)
        return True
    except OSError:
        logger.warning("Failed to delete expired production artifact: %s", path, exc_info=True)
        return False


async def cleanup_expired_production_artifacts(
    *,
    now: datetime | None = None,
    retention_days: int = PRODUCTION_ARTIFACT_RETENTION_DAYS,
) -> dict[str, int]:
    cutoff = now or _utcnow()
    cutoff = cutoff - timedelta(days=max(0, int(retention_days)))
    stats = {
        "final_assets_deleted": 0,
        "final_files_deleted": 0,
        "checkpoints_deleted": 0,
        "checkpoint_files_deleted": 0,
    }

    async with get_session() as session:
        final_assets_result = await session.execute(
            select(ProductionAsset).where(
                ProductionAsset.asset_kind == ProductionAssetKind.FINAL_VIDEO.value,
                ProductionAsset.created_at < cutoff,
            )
        )
        final_assets = list(final_assets_result.scalars().all())
        final_asset_ids = {asset.id for asset in final_assets if getattr(asset, "id", None) is not None}
        final_paths = {path for asset in final_assets for path in _final_asset_paths(asset)}

        runs_result = await session.execute(select(ProductionRun).where(ProductionRun.updated_at < cutoff))
        runs = list(runs_result.scalars().all())
        checkpoint_updates: list[ProductionRun] = []
        checkpoint_dirs: list[Path] = []
        for run in runs:
            metadata = getattr(run, "provider_metadata_json", None) or {}
            if not isinstance(metadata, dict) or VEO_CHECKPOINT_KEY not in metadata:
                continue
            metadata = dict(metadata)
            metadata.pop(VEO_CHECKPOINT_KEY, None)
            run.provider_metadata_json = metadata
            session.add(run)
            checkpoint_updates.append(run)
            checkpoint_dir = _checkpoint_dir_for_run(run)
            if checkpoint_dir is not None:
                checkpoint_dirs.append(checkpoint_dir)

        if final_asset_ids:
            runs_with_expired_finals = await session.execute(
                select(ProductionRun).where(ProductionRun.final_asset_id.in_(final_asset_ids))
            )
            for run in runs_with_expired_finals.scalars().all():
                run.final_asset_id = None
                session.add(run)

        for asset in final_assets:
            await session.delete(asset)
            stats["final_assets_deleted"] += 1

    for path in final_paths:
        if await asyncio.to_thread(_delete_path, path):
            stats["final_files_deleted"] += 1

    for checkpoint_dir in checkpoint_dirs:
        if checkpoint_dir.exists():
            deleted_files = sum(1 for item in checkpoint_dir.rglob("*") if item.is_file() or item.is_symlink())
            if await asyncio.to_thread(_delete_path, checkpoint_dir):
                stats["checkpoints_deleted"] += 1
                stats["checkpoint_files_deleted"] += deleted_files

    if any(stats.values()):
        logger.info("Production artifact retention cleanup completed: %s", stats)
    return stats


async def production_retention_loop() -> None:
    interval = max(60, int(PRODUCTION_RETENTION_CLEANUP_INTERVAL_SECONDS))
    while True:
        try:
            await cleanup_expired_production_artifacts()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Production artifact retention cleanup failed")
        await asyncio.sleep(interval)
