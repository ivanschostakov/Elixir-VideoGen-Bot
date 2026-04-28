"""add production studio tables

Revision ID: 9a6f4f3c2b10
Revises: 42b7d33f5f1a
Create Date: 2026-04-05 13:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9a6f4f3c2b10"
down_revision: Union[str, Sequence[str], None] = "42b7d33f5f1a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "production_briefs",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("audience", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("duration", sa.Text(), nullable=False),
        sa.Column("offer", sa.Text(), nullable=False),
        sa.Column("cta", sa.Text(), nullable=False),
        sa.Column("hook_angle", sa.Text(), nullable=False),
        sa.Column("tone_style", sa.Text(), nullable=False),
        sa.Column("must_show", sa.Text(), nullable=False),
        sa.Column("must_avoid", sa.Text(), nullable=False),
        sa.Column("generated_script", sa.Text(), nullable=True),
        sa.Column("creative_context", sa.JSON(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_production_briefs_id"), "production_briefs", ["id"], unique=False)
    op.create_index(op.f("ix_production_briefs_user_id"), "production_briefs", ["user_id"], unique=False)

    op.create_table(
        "production_runs",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("brief_id", sa.BigInteger(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("settings_json", sa.JSON(), nullable=True),
        sa.Column("provider_metadata_json", sa.JSON(), nullable=True),
        sa.Column("final_asset_id", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["brief_id"], ["production_briefs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_production_runs_brief_id"), "production_runs", ["brief_id"], unique=False)
    op.create_index(op.f("ix_production_runs_id"), "production_runs", ["id"], unique=False)
    op.create_index(op.f("ix_production_runs_user_id"), "production_runs", ["user_id"], unique=False)

    op.create_table(
        "production_assets",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("brief_id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("asset_kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("text_content", sa.Text(), nullable=True),
        sa.Column("mime_type", sa.Text(), nullable=True),
        sa.Column("provider_metadata", sa.JSON(), nullable=True),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["brief_id"], ["production_briefs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["production_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_production_assets_brief_id"), "production_assets", ["brief_id"], unique=False)
    op.create_index(op.f("ix_production_assets_id"), "production_assets", ["id"], unique=False)
    op.create_index(op.f("ix_production_assets_run_id"), "production_assets", ["run_id"], unique=False)
    op.create_index(op.f("ix_production_assets_user_id"), "production_assets", ["user_id"], unique=False)

    op.create_table(
        "production_run_personages",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("personage_id", sa.BigInteger(), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["personage_id"], ["personages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["production_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_production_run_personages_id"), "production_run_personages", ["id"], unique=False)
    op.create_index(op.f("ix_production_run_personages_personage_id"), "production_run_personages", ["personage_id"], unique=False)
    op.create_index(op.f("ix_production_run_personages_run_id"), "production_run_personages", ["run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_production_run_personages_run_id"), table_name="production_run_personages")
    op.drop_index(op.f("ix_production_run_personages_personage_id"), table_name="production_run_personages")
    op.drop_index(op.f("ix_production_run_personages_id"), table_name="production_run_personages")
    op.drop_table("production_run_personages")

    op.drop_index(op.f("ix_production_assets_user_id"), table_name="production_assets")
    op.drop_index(op.f("ix_production_assets_run_id"), table_name="production_assets")
    op.drop_index(op.f("ix_production_assets_id"), table_name="production_assets")
    op.drop_index(op.f("ix_production_assets_brief_id"), table_name="production_assets")
    op.drop_table("production_assets")

    op.drop_index(op.f("ix_production_runs_user_id"), table_name="production_runs")
    op.drop_index(op.f("ix_production_runs_id"), table_name="production_runs")
    op.drop_index(op.f("ix_production_runs_brief_id"), table_name="production_runs")
    op.drop_table("production_runs")

    op.drop_index(op.f("ix_production_briefs_user_id"), table_name="production_briefs")
    op.drop_index(op.f("ix_production_briefs_id"), table_name="production_briefs")
    op.drop_table("production_briefs")
