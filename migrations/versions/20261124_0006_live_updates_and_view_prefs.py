"""users: data_version (bumped on every change to the user's data, for live pages) and ui_prefs (view choices)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('data_version', sa.BigInteger(), server_default='0', nullable=False))
    op.add_column('users', sa.Column('ui_prefs', postgresql.JSONB(astext_type=sa.Text()),
                                     server_default=sa.text("'{}'::jsonb"), nullable=False))


def downgrade():
    op.drop_column('users', 'ui_prefs')
    op.drop_column('users', 'data_version')
