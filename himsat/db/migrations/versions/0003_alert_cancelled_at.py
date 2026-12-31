"""when an alert was cancelled

Revision ID: 3f1d0c7a9b52
Revises: cdf468c2ea6f
Create Date: 2026-12-31 13:30:00
"""
import sqlalchemy as sa
from alembic import op

import himsat.db.models

revision = '3f1d0c7a9b52'
down_revision = 'cdf468c2ea6f'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('alerts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cancelled_at', himsat.db.models.UTCDateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('alerts', schema=None) as batch_op:
        batch_op.drop_column('cancelled_at')
