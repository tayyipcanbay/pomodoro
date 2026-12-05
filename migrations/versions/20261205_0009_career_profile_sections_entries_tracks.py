"""career: the profile and its sharing switches, sections and entries (RenderCV's shape), and tracks

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('career_profiles',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('full_name', sa.String(length=200), nullable=False),
    sa.Column('headline', sa.String(length=200), nullable=False),
    sa.Column('summary', sa.Text(), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=False),
    sa.Column('location', sa.String(length=200), nullable=False),
    sa.Column('website', sa.Text(), nullable=False),
    sa.Column('socials', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('share_courses', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('share_topics', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('share_notes', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('share_projects', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('share_log', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('onboarded_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_career_profiles_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_career_profiles'))
    )
    op.create_table('career_sections',
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('entry_type', sa.String(length=20), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('hidden', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("entry_type IN ('education', 'experience', 'normal', 'publication', 'one_line', 'bullet', 'text')", name=op.f('ck_career_sections_entry_type')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_career_sections_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_career_sections')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_career_sections_user_id_id')),
    sa.UniqueConstraint('user_id', 'name', name=op.f('uq_career_sections_user_id_name'))
    )
    op.create_table('career_tracks',
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('roles', sa.Text(), nullable=False),
    sa.Column('fields', sa.Text(), nullable=False),
    sa.Column('seniority', sa.String(length=120), nullable=False),
    sa.Column('locations', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('remote', sa.String(length=10), nullable=True),
    sa.Column('earliest_start', sa.Date(), nullable=True),
    sa.Column('latest_start', sa.Date(), nullable=True),
    sa.Column('salary_min', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('salary_max', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('salary_currency', sa.String(length=3), nullable=False),
    sa.Column('salary_period', sa.String(length=10), nullable=True),
    sa.Column('work_permit', sa.Text(), nullable=False),
    sa.Column('languages', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('company_types', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("remote IS NULL OR remote IN ('onsite', 'hybrid', 'remote', 'any')", name=op.f('ck_career_tracks_remote')),
    sa.CheckConstraint("salary_period IS NULL OR salary_period IN ('year', 'month', 'week', 'day', 'hour')", name=op.f('ck_career_tracks_salary_period')),
    sa.CheckConstraint('salary_max IS NULL OR salary_max >= 0', name=op.f('ck_career_tracks_salary_max')),
    sa.CheckConstraint('salary_min IS NULL OR salary_min >= 0', name=op.f('ck_career_tracks_salary_min')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_career_tracks_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_career_tracks')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_career_tracks_user_id_id')),
    sa.UniqueConstraint('user_id', 'name', name=op.f('uq_career_tracks_user_id_name'))
    )
    op.create_table('career_entries',
    sa.Column('section_id', sa.Uuid(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('subtitle', sa.String(length=300), nullable=False),
    sa.Column('degree', sa.String(length=60), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=True),
    sa.Column('end_date', sa.Date(), nullable=True),
    sa.Column('date_text', sa.String(length=100), nullable=False),
    sa.Column('location', sa.String(length=200), nullable=False),
    sa.Column('summary', sa.Text(), nullable=False),
    sa.Column('highlights', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('extra', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('evidence', sa.Text(), nullable=False),
    sa.Column('visibility', sa.String(length=10), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("visibility IN ('always', 'ask', 'hidden')", name=op.f('ck_career_entries_visibility')),
    sa.ForeignKeyConstraint(['user_id', 'section_id'], ['career_sections.user_id', 'career_sections.id'], name=op.f('fk_career_entries_user_id_section_id_career_sections'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_career_entries_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_career_entries'))
    )
    op.create_index(op.f('ix_career_entries_user_id_section_id'), 'career_entries', ['user_id', 'section_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_career_entries_user_id_section_id'), table_name='career_entries')
    op.drop_table('career_entries')
    op.drop_table('career_tracks')
    op.drop_table('career_sections')
    op.drop_table('career_profiles')
