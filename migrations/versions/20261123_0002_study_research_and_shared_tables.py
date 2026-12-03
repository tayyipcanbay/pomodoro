"""study research and shared tables

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-23
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('papers',
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('authors', sa.Text(), nullable=False),
    sa.Column('year', sa.SmallInteger(), nullable=True),
    sa.Column('venue', sa.String(length=300), nullable=False),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('doi', sa.String(length=200), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('rating', sa.SmallInteger(), nullable=True),
    sa.Column('summary', sa.Text(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('tags', sa.ARRAY(sa.String(length=60)), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('to_read', 'reading', 'read', 'skipped')", name=op.f('ck_papers_status')),
    sa.CheckConstraint('rating IS NULL OR rating BETWEEN 1 AND 5', name=op.f('ck_papers_rating')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_papers_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_papers')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_papers_user_id_id'))
    )
    op.create_table('profiles',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('institution', sa.String(length=200), nullable=False),
    sa.Column('programme', sa.String(length=200), nullable=False),
    sa.Column('total_credits', sa.Numeric(precision=6, scale=2), nullable=True),
    sa.Column('grade_scale', sa.String(length=20), nullable=False),
    sa.Column('passing_grade', sa.Numeric(precision=6, scale=2), nullable=True),
    sa.Column('gpa_target', sa.Numeric(precision=6, scale=2), nullable=True),
    sa.Column('context', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("grade_scale IN ('de_1_5', 'us_4', 'percent', 'custom')", name=op.f('ck_profiles_grade_scale')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_profiles_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_profiles'))
    )
    op.create_table('requirements',
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('required_credits', sa.Numeric(precision=6, scale=2), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('required_credits >= 0', name=op.f('ck_requirements_required_credits')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_requirements_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_requirements')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_requirements_user_id_id')),
    sa.UniqueConstraint('user_id', 'name', name=op.f('uq_requirements_user_id_name'))
    )
    op.create_table('terms',
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=True),
    sa.Column('ends_on', sa.Date(), nullable=True),
    sa.Column('lectures_start', sa.Date(), nullable=True),
    sa.Column('lectures_end', sa.Date(), nullable=True),
    sa.Column('break_start', sa.Date(), nullable=True),
    sa.Column('break_end', sa.Date(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_terms_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_terms')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_terms_user_id_id')),
    sa.UniqueConstraint('user_id', 'name', name=op.f('uq_terms_user_id_name'))
    )
    op.create_table('courses',
    sa.Column('term_id', sa.Uuid(), nullable=True),
    sa.Column('requirement_id', sa.Uuid(), nullable=True),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('code', sa.String(length=60), nullable=False),
    sa.Column('credits', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=True),
    sa.Column('exam_type', sa.String(length=20), nullable=True),
    sa.Column('exam_date', sa.Date(), nullable=True),
    sa.Column('grade', sa.Numeric(precision=6, scale=2), nullable=True),
    sa.Column('counts_for_gpa', sa.Boolean(), nullable=False),
    sa.Column('attempt', sa.SmallInteger(), nullable=False),
    sa.Column('risk', sa.String(length=10), nullable=True),
    sa.Column('lecturer', sa.String(length=200), nullable=False),
    sa.Column('materials_url', sa.Text(), nullable=False),
    sa.Column('color', sa.String(length=9), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('archived', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("exam_type IS NULL OR exam_type IN ('written', 'oral', 'project', 'presentation', 'coursework', 'unknown')", name=op.f('ck_courses_exam_type')),
    sa.CheckConstraint("mode IS NULL OR mode IN ('attend', 'self_study', 'team_project', 'research', 'admin')", name=op.f('ck_courses_mode')),
    sa.CheckConstraint("risk IS NULL OR risk IN ('low', 'medium', 'high')", name=op.f('ck_courses_risk')),
    sa.CheckConstraint("status IN ('planned', 'active', 'exam_registered', 'passed', 'failed', 'dropped')", name=op.f('ck_courses_status')),
    sa.CheckConstraint('attempt >= 1', name=op.f('ck_courses_attempt')),
    sa.CheckConstraint('credits IS NULL OR credits >= 0', name=op.f('ck_courses_credits')),
    sa.ForeignKeyConstraint(['user_id', 'requirement_id'], ['requirements.user_id', 'requirements.id'], name=op.f('fk_courses_user_id_requirement_id_requirements'), ondelete='SET NULL (requirement_id)'),
    sa.ForeignKeyConstraint(['user_id', 'term_id'], ['terms.user_id', 'terms.id'], name=op.f('fk_courses_user_id_term_id_terms'), ondelete='SET NULL (term_id)'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_courses_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_courses')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_courses_user_id_id'))
    )
    op.create_table('projects',
    sa.Column('course_id', sa.Uuid(), nullable=True),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('question', sa.Text(), nullable=False),
    sa.Column('supervisor', sa.String(length=200), nullable=False),
    sa.Column('collaborators', sa.Text(), nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=True),
    sa.Column('target_on', sa.Date(), nullable=True),
    sa.Column('links', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('research', 'thesis', 'paper', 'grant', 'other')", name=op.f('ck_projects_kind')),
    sa.CheckConstraint("status IN ('idea', 'active', 'paused', 'done', 'dropped')", name=op.f('ck_projects_status')),
    sa.ForeignKeyConstraint(['user_id', 'course_id'], ['courses.user_id', 'courses.id'], name=op.f('fk_projects_user_id_course_id_courses'), ondelete='SET NULL (course_id)'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_projects_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_projects')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_projects_user_id_id'))
    )
    op.create_table('topics',
    sa.Column('course_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('week', sa.SmallInteger(), nullable=True),
    sa.Column('exam_weight', sa.String(length=10), nullable=True),
    sa.Column('mastery', sa.SmallInteger(), nullable=False),
    sa.Column('last_reviewed', sa.Date(), nullable=True),
    sa.Column('next_review', sa.Date(), nullable=True),
    sa.Column('weak_points', sa.Text(), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("exam_weight IS NULL OR exam_weight IN ('low', 'medium', 'high')", name=op.f('ck_topics_exam_weight')),
    sa.CheckConstraint('mastery BETWEEN 0 AND 3', name=op.f('ck_topics_mastery')),
    sa.ForeignKeyConstraint(['user_id', 'course_id'], ['courses.user_id', 'courses.id'], name=op.f('fk_topics_user_id_course_id_courses'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_topics_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_topics')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_topics_user_id_id'))
    )
    op.create_index(op.f('ix_topics_user_id_next_review'), 'topics', ['user_id', 'next_review'], unique=False)
    op.create_table('deadlines',
    sa.Column('course_id', sa.Uuid(), nullable=True),
    sa.Column('project_id', sa.Uuid(), nullable=True),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('type', sa.String(length=20), nullable=False),
    sa.Column('due_on', sa.Date(), nullable=False),
    sa.Column('due_time', sa.Time(), nullable=True),
    sa.Column('confirmed', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('calendar_event_id', sa.String(length=200), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('todo', 'in_progress', 'done', 'missed')", name=op.f('ck_deadlines_status')),
    sa.CheckConstraint("type IN ('exam', 'exam_registration', 'submission', 'presentation', 'meeting', 'admin', 'term', 'other')", name=op.f('ck_deadlines_type')),
    sa.CheckConstraint('course_id IS NULL OR project_id IS NULL', name=op.f('ck_deadlines_course_or_project')),
    sa.ForeignKeyConstraint(['user_id', 'course_id'], ['courses.user_id', 'courses.id'], name=op.f('fk_deadlines_user_id_course_id_courses'), ondelete='SET NULL (course_id)'),
    sa.ForeignKeyConstraint(['user_id', 'project_id'], ['projects.user_id', 'projects.id'], name=op.f('fk_deadlines_user_id_project_id_projects'), ondelete='SET NULL (project_id)'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_deadlines_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_deadlines')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_deadlines_user_id_id'))
    )
    op.create_index(op.f('ix_deadlines_user_id_due_on'), 'deadlines', ['user_id', 'due_on'], unique=False)
    op.create_table('experiments',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('hypothesis', sa.Text(), nullable=False),
    sa.Column('setup', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('result', sa.Text(), nullable=False),
    sa.Column('results_url', sa.Text(), nullable=False),
    sa.Column('started_on', sa.Date(), nullable=True),
    sa.Column('finished_on', sa.Date(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('planned', 'running', 'done', 'failed', 'abandoned')", name=op.f('ck_experiments_status')),
    sa.ForeignKeyConstraint(['user_id', 'project_id'], ['projects.user_id', 'projects.id'], name=op.f('fk_experiments_user_id_project_id_projects'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_experiments_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_experiments')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_experiments_user_id_id'))
    )
    op.create_table('milestones',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('target_on', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('done_on', sa.Date(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('planned', 'in_progress', 'done', 'dropped')", name=op.f('ck_milestones_status')),
    sa.ForeignKeyConstraint(['user_id', 'project_id'], ['projects.user_id', 'projects.id'], name=op.f('fk_milestones_user_id_project_id_projects'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_milestones_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_milestones')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_milestones_user_id_id'))
    )
    op.create_table('notes',
    sa.Column('course_id', sa.Uuid(), nullable=True),
    sa.Column('project_id', sa.Uuid(), nullable=True),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('number', sa.SmallInteger(), nullable=True),
    sa.Column('note_date', sa.Date(), nullable=True),
    sa.Column('source_url', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('lecture', 'research', 'meeting', 'other')", name=op.f('ck_notes_kind')),
    sa.CheckConstraint("status IN ('draft', 'reviewed')", name=op.f('ck_notes_status')),
    sa.CheckConstraint('course_id IS NULL OR project_id IS NULL', name=op.f('ck_notes_course_or_project')),
    sa.ForeignKeyConstraint(['user_id', 'course_id'], ['courses.user_id', 'courses.id'], name=op.f('fk_notes_user_id_course_id_courses'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id', 'project_id'], ['projects.user_id', 'projects.id'], name=op.f('fk_notes_user_id_project_id_projects'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_notes_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_notes')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_notes_user_id_id'))
    )
    op.create_table('project_papers',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('paper_id', sa.Uuid(), nullable=False),
    sa.Column('why_relevant', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['user_id', 'paper_id'], ['papers.user_id', 'papers.id'], name=op.f('fk_project_papers_user_id_paper_id_papers'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id', 'project_id'], ['projects.user_id', 'projects.id'], name=op.f('fk_project_papers_user_id_project_id_projects'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_project_papers_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('project_id', 'paper_id', name=op.f('pk_project_papers'))
    )
    op.create_table('sessions',
    sa.Column('course_id', sa.Uuid(), nullable=True),
    sa.Column('project_id', sa.Uuid(), nullable=True),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('planned_on', sa.Date(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('focus_min', sa.SmallInteger(), nullable=False),
    sa.Column('break_min', sa.SmallInteger(), nullable=False),
    sa.Column('long_break_min', sa.SmallInteger(), nullable=False),
    sa.Column('long_break_every', sa.SmallInteger(), nullable=False),
    sa.Column('rounds', sa.SmallInteger(), nullable=False),
    sa.Column('rounds_done', sa.SmallInteger(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("source IN ('web', 'claude')", name=op.f('ck_sessions_source')),
    sa.CheckConstraint("status IN ('planned', 'active', 'done', 'skipped')", name=op.f('ck_sessions_status')),
    sa.CheckConstraint('break_min BETWEEN 1 AND 60', name=op.f('ck_sessions_break_min')),
    sa.CheckConstraint('course_id IS NULL OR project_id IS NULL', name=op.f('ck_sessions_course_or_project')),
    sa.CheckConstraint('focus_min BETWEEN 1 AND 180', name=op.f('ck_sessions_focus_min')),
    sa.CheckConstraint('long_break_every BETWEEN 1 AND 12', name=op.f('ck_sessions_long_break_every')),
    sa.CheckConstraint('long_break_min BETWEEN 1 AND 60', name=op.f('ck_sessions_long_break_min')),
    sa.CheckConstraint('rounds BETWEEN 1 AND 20', name=op.f('ck_sessions_rounds')),
    sa.CheckConstraint('rounds_done BETWEEN 0 AND rounds', name=op.f('ck_sessions_rounds_done')),
    sa.ForeignKeyConstraint(['user_id', 'course_id'], ['courses.user_id', 'courses.id'], name=op.f('fk_sessions_user_id_course_id_courses'), ondelete='SET NULL (course_id)'),
    sa.ForeignKeyConstraint(['user_id', 'project_id'], ['projects.user_id', 'projects.id'], name=op.f('fk_sessions_user_id_project_id_projects'), ondelete='SET NULL (project_id)'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_sessions_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sessions')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_sessions_user_id_id'))
    )
    op.create_index(op.f('ix_sessions_user_id_planned_on'), 'sessions', ['user_id', 'planned_on'], unique=False)
    op.create_table('goals',
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('text', sa.String(length=500), nullable=False),
    sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('stuck', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id', 'session_id'], ['sessions.user_id', 'sessions.id'], name=op.f('fk_goals_user_id_session_id_sessions'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_goals_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_goals')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_goals_user_id_id'))
    )
    op.create_index(op.f('ix_goals_session_id'), 'goals', ['session_id'], unique=False)
    op.create_table('intervals',
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('completed', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('focus', 'break', 'long_break')", name=op.f('ck_intervals_kind')),
    sa.CheckConstraint('ended_at >= started_at', name=op.f('ck_intervals_order')),
    sa.ForeignKeyConstraint(['user_id', 'session_id'], ['sessions.user_id', 'sessions.id'], name=op.f('fk_intervals_user_id_session_id_sessions'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_intervals_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_intervals')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_intervals_user_id_id'))
    )
    op.create_index(op.f('ix_intervals_session_id'), 'intervals', ['session_id'], unique=False)
    op.create_index(op.f('ix_intervals_user_id_started_at'), 'intervals', ['user_id', 'started_at'], unique=False)
    op.create_table('log_entries',
    sa.Column('course_id', sa.Uuid(), nullable=True),
    sa.Column('project_id', sa.Uuid(), nullable=True),
    sa.Column('session_id', sa.Uuid(), nullable=True),
    sa.Column('experiment_id', sa.Uuid(), nullable=True),
    sa.Column('occurred_on', sa.Date(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('type', sa.String(length=20), nullable=False),
    sa.Column('minutes', sa.Integer(), nullable=True),
    sa.Column('score_pct', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('takeaways', sa.Text(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('next_actions', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=True),
    sa.Column('reviewed', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IS NULL OR status IN ('in_progress', 'done', 'blocked')", name=op.f('ck_log_entries_status')),
    sa.CheckConstraint("type IN ('notes', 'exercise', 'mock_exam', 'review', 'lecture', 'reading', 'meeting', 'experiment', 'writing', 'decision', 'milestone', 'project_work', 'focus', 'other')", name=op.f('ck_log_entries_type')),
    sa.CheckConstraint('course_id IS NULL OR project_id IS NULL', name=op.f('ck_log_entries_course_or_project')),
    sa.CheckConstraint('minutes IS NULL OR minutes >= 0', name=op.f('ck_log_entries_minutes')),
    sa.CheckConstraint('score_pct IS NULL OR score_pct BETWEEN 0 AND 100', name=op.f('ck_log_entries_score_pct')),
    sa.ForeignKeyConstraint(['user_id', 'course_id'], ['courses.user_id', 'courses.id'], name=op.f('fk_log_entries_user_id_course_id_courses'), ondelete='SET NULL (course_id)'),
    sa.ForeignKeyConstraint(['user_id', 'experiment_id'], ['experiments.user_id', 'experiments.id'], name=op.f('fk_log_entries_user_id_experiment_id_experiments'), ondelete='SET NULL (experiment_id)'),
    sa.ForeignKeyConstraint(['user_id', 'project_id'], ['projects.user_id', 'projects.id'], name=op.f('fk_log_entries_user_id_project_id_projects'), ondelete='SET NULL (project_id)'),
    sa.ForeignKeyConstraint(['user_id', 'session_id'], ['sessions.user_id', 'sessions.id'], name=op.f('fk_log_entries_user_id_session_id_sessions'), ondelete='SET NULL (session_id)'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_log_entries_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_log_entries')),
    sa.UniqueConstraint('session_id', name=op.f('uq_log_entries_session_id')),
    sa.UniqueConstraint('user_id', 'id', name=op.f('uq_log_entries_user_id_id'))
    )
    op.create_index(op.f('ix_log_entries_user_id_occurred_on'), 'log_entries', ['user_id', 'occurred_on'], unique=False)
    op.create_table('note_topics',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('note_id', sa.Uuid(), nullable=False),
    sa.Column('topic_id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['user_id', 'note_id'], ['notes.user_id', 'notes.id'], name=op.f('fk_note_topics_user_id_note_id_notes'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id', 'topic_id'], ['topics.user_id', 'topics.id'], name=op.f('fk_note_topics_user_id_topic_id_topics'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_note_topics_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('note_id', 'topic_id', name=op.f('pk_note_topics'))
    )
    op.create_index(op.f('ix_note_topics_topic_id'), 'note_topics', ['topic_id'], unique=False)
    op.create_table('session_topics',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('topic_id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['user_id', 'session_id'], ['sessions.user_id', 'sessions.id'], name=op.f('fk_session_topics_user_id_session_id_sessions'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id', 'topic_id'], ['topics.user_id', 'topics.id'], name=op.f('fk_session_topics_user_id_topic_id_topics'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_session_topics_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('session_id', 'topic_id', name=op.f('pk_session_topics'))
    )
    op.create_index(op.f('ix_session_topics_topic_id'), 'session_topics', ['topic_id'], unique=False)
    op.create_table('log_topics',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('log_id', sa.Uuid(), nullable=False),
    sa.Column('topic_id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['user_id', 'log_id'], ['log_entries.user_id', 'log_entries.id'], name=op.f('fk_log_topics_user_id_log_id_log_entries'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id', 'topic_id'], ['topics.user_id', 'topics.id'], name=op.f('fk_log_topics_user_id_topic_id_topics'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_log_topics_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('log_id', 'topic_id', name=op.f('pk_log_topics'))
    )
    op.create_index(op.f('ix_log_topics_topic_id'), 'log_topics', ['topic_id'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_log_topics_topic_id'), table_name='log_topics')
    op.drop_table('log_topics')
    op.drop_index(op.f('ix_session_topics_topic_id'), table_name='session_topics')
    op.drop_table('session_topics')
    op.drop_index(op.f('ix_note_topics_topic_id'), table_name='note_topics')
    op.drop_table('note_topics')
    op.drop_index(op.f('ix_log_entries_user_id_occurred_on'), table_name='log_entries')
    op.drop_table('log_entries')
    op.drop_index(op.f('ix_intervals_user_id_started_at'), table_name='intervals')
    op.drop_index(op.f('ix_intervals_session_id'), table_name='intervals')
    op.drop_table('intervals')
    op.drop_index(op.f('ix_goals_session_id'), table_name='goals')
    op.drop_table('goals')
    op.drop_index(op.f('ix_sessions_user_id_planned_on'), table_name='sessions')
    op.drop_table('sessions')
    op.drop_table('project_papers')
    op.drop_table('notes')
    op.drop_table('milestones')
    op.drop_table('experiments')
    op.drop_index(op.f('ix_deadlines_user_id_due_on'), table_name='deadlines')
    op.drop_table('deadlines')
    op.drop_index(op.f('ix_topics_user_id_next_review'), table_name='topics')
    op.drop_table('topics')
    op.drop_table('projects')
    op.drop_table('courses')
    op.drop_table('terms')
    op.drop_table('requirements')
    op.drop_table('profiles')
    op.drop_table('papers')
