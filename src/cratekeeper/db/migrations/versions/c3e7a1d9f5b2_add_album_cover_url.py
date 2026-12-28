"""Add albums.cover_url.

Revision ID: c3e7a1d9f5b2
Revises: b8e5d2f4a6c1
Create Date: 2026-12-28 23:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3e7a1d9f5b2"
down_revision: Union[str, None] = "b8e5d2f4a6c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "albums", sa.Column("cover_url", sa.String(length=500), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("albums", "cover_url")
