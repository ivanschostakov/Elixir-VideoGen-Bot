"""add screen character_lines

Revision ID: 42b7d33f5f1a
Revises: 3c7eafcdc4e1
Create Date: 2026-04-03 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "42b7d33f5f1a"
down_revision: Union[str, Sequence[str], None] = "3c7eafcdc4e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("screens", sa.Column("character_lines", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("screens", "character_lines")
