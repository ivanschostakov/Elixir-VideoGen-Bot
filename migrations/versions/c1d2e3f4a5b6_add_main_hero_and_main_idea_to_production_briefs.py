"""add main hero and main idea to production briefs

Revision ID: c1d2e3f4a5b6
Revises: 9a6f4f3c2b10
Create Date: 2026-04-06 11:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, Sequence[str], None] = "9a6f4f3c2b10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("production_briefs", sa.Column("main_hero", sa.Text(), nullable=False, server_default=""))
    op.add_column("production_briefs", sa.Column("main_idea", sa.Text(), nullable=False, server_default=""))
    op.alter_column("production_briefs", "main_hero", server_default=None)
    op.alter_column("production_briefs", "main_idea", server_default=None)


def downgrade() -> None:
    op.drop_column("production_briefs", "main_idea")
    op.drop_column("production_briefs", "main_hero")
