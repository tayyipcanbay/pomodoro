"""career: applications, their status events, and contacts

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('applications',
    sa.Column('track_id', sa.Uuid(), nullable=True),
    sa.Column('organisation', sa.String(length=300), nullable=False),
    sa.Column('position', sa.String(length=300), nullable=False),
    sa.Column('type', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('status_changed_on', sa.Date(), server_default=sa.text('CURRENT_DATE'), nullable=True),
    sa.Column('location', sa.String(length=200), nullable=False),
    sa.Column('remote', sa.String(length=10), nullable=True),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('apply_url', sa.Text(), nullable=False),
    sa.Column('deadline', sa.Date(), nullable=True),
    sa.Column('applied_on', sa.Date(), nullable=True),
    sa.Column('closed_on', sa.Date(), nullable=True),
    sa.Column('outcome', sa.Text(), nullable=False),
    sa.Column('is_new', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("remote IS NULL OR remote IN ('onsite', 'hybrid', 'remote', 'any')", name=op.f('ck_applications_remote')),
    sa.CheckConstraint("status IN ('saved', 'preparing', 'applied', 'in_review', 'assessment', 'interview', 'offer', 'accepted', 'rejected', 'withdrawn', 'expired')", name=op.f('ck_applications_status')),
    sa.CheckConstraint("type IN ('job', 'internship', 'working_student', 'phd', 'master', 'bachelor', 'scholarship', 'fellowship', 'other')", name=op.f('ck_applications_type')),
    sa.ForeignKeyConstraint(['user_id', 'track_id'], ['career_tracks.user_id', 'career_tracks.id'], name=op.f('fk_applications_user_id_track_id_career_tracks'), ondelete='SET NULL (track_id)'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_applications_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_applications')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_applications_user_id_id'))
    )
    op.create_index(op.f('ix_applications_user_id_status'), 'applications', ['user_id', 'status'], unique=False)
    op.create_table('application_contacts',
    sa.Column('application_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('phone', sa.String(length=40), nullable=False),
    sa.Column('link', sa.Text(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("role IN ('recruiter', 'hiring_manager', 'supervisor', 'admissions', 'referee', 'other')", name=op.f('ck_application_contacts_role')),
    sa.ForeignKeyConstraint(['user_id', 'application_id'], ['applications.user_id', 'applications.id'], name=op.f('fk_application_contacts_user_id_application_id_applications'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_application_contacts_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_application_contacts')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_application_contacts_user_id_id'))
    )
    op.create_index(op.f('ix_application_contacts_user_id_application_id'), 'application_contacts', ['user_id', 'application_id'], unique=False)
    op.create_table('application_events',
    sa.Column('application_id', sa.Uuid(), nullable=False),
    sa.Column('occurred_on', sa.Date(), nullable=False),
    sa.Column('from_status', sa.String(length=20), nullable=True),
    sa.Column('to_status', sa.String(length=20), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("from_status IS NULL OR from_status IN ('saved', 'preparing', 'applied', 'in_review', 'assessment', 'interview', 'offer', 'accepted', 'rejected', 'withdrawn', 'expired')", name=op.f('ck_application_events_from_status')),
    sa.CheckConstraint("source IN ('web', 'claude', 'import')", name=op.f('ck_application_events_source')),
    sa.CheckConstraint("to_status IN ('saved', 'preparing', 'applied', 'in_review', 'assessment', 'interview', 'offer', 'accepted', 'rejected', 'withdrawn', 'expired')", name=op.f('ck_application_events_to_status')),
    sa.ForeignKeyConstraint(['user_id', 'application_id'], ['applications.user_id', 'applications.id'], name=op.f('fk_application_events_user_id_application_id_applications'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_application_events_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_application_events')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_application_events_user_id_id'))
    )
    op.create_index(op.f('ix_application_events_user_id_application_id'), 'application_events', ['user_id', 'application_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_application_events_user_id_application_id'), table_name='application_events')
    op.drop_table('application_events')
    op.drop_index(op.f('ix_application_contacts_user_id_application_id'), table_name='application_contacts')
    op.drop_table('application_contacts')
    op.drop_index(op.f('ix_applications_user_id_status'), table_name='applications')
    op.drop_table('applications')
