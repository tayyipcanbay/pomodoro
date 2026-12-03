"""targets: chains to keep (focus minutes, active days, finished sessions per day or week)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-23
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('targets',
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('period', sa.String(length=10), nullable=False),
    sa.Column('amount', sa.Integer(), nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=False),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind <> 'active_days' OR (period = 'week' AND amount <= 7)", name=op.f('ck_targets_active_days_weekly')),
    sa.CheckConstraint("kind IN ('focus_minutes', 'active_days', 'sessions_done')", name=op.f('ck_targets_kind')),
    sa.CheckConstraint("period IN ('day', 'week')", name=op.f('ck_targets_period')),
    sa.CheckConstraint('amount BETWEEN 1 AND 10000', name=op.f('ck_targets_amount_range')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_targets_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_targets')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_targets_user_id_id'))
    )


def downgrade():
    op.drop_table('targets')
