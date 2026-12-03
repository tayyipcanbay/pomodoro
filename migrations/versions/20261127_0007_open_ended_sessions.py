"""sessions.open_ended: a session that counts up with no scheduled breaks, finished by hand

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('sessions', sa.Column('open_ended', sa.Boolean(), server_default=sa.text('false'), nullable=False))


def downgrade():
    op.drop_column('sessions', 'open_ended')
