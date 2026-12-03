"""plans on users and invites; exercise sheets as a note kind

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-23
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('plan', sa.String(length=20), server_default='basic', nullable=False))
    op.create_check_constraint(op.f('ck_users_plan'), 'users', "plan IN ('basic', 'plus')")
    op.add_column('invites', sa.Column('plan', sa.String(length=20), server_default='basic', nullable=False))
    op.create_check_constraint(op.f('ck_invites_plan'), 'invites', "plan IN ('basic', 'plus')")
    op.execute("UPDATE users SET plan = 'plus' WHERE is_admin")
    op.drop_constraint(op.f('ck_notes_kind'), 'notes', type_='check')
    op.create_check_constraint(op.f('ck_notes_kind'), 'notes', "kind IN ('lecture', 'exercise', 'research', 'meeting', 'other')")


def downgrade():
    op.execute("UPDATE notes SET kind = 'lecture' WHERE kind = 'exercise'")
    op.drop_constraint(op.f('ck_notes_kind'), 'notes', type_='check')
    op.create_check_constraint(op.f('ck_notes_kind'), 'notes', "kind IN ('lecture', 'research', 'meeting', 'other')")
    op.drop_constraint(op.f('ck_invites_plan'), 'invites', type_='check')
    op.drop_column('invites', 'plan')
    op.drop_constraint(op.f('ck_users_plan'), 'users', type_='check')
    op.drop_column('users', 'plan')
