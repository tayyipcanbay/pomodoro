"""figures (TikZ drawn as SVG, shared by source hash) and note_figures (which note uses which figure)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-02
"""
from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'figures',
        sa.Column('key', sa.String(length=64), nullable=False),
        sa.Column('svg', sa.Text(), nullable=True),
        sa.Column('width', sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column('height', sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column('error', sa.String(length=400), nullable=True),
        sa.Column('created_by', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('(svg IS NULL) <> (error IS NULL)', name=op.f('ck_figures_svg_or_error')),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_figures_created_by_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('key', name=op.f('pk_figures')),
    )
    op.create_index('ix_figures_created_by_created_at', 'figures', ['created_by', 'created_at'], unique=False)
    op.create_table(
        'note_figures',
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('note_id', sa.Uuid(), nullable=False),
        sa.Column('figure_key', sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(['figure_key'], ['figures.key'], name=op.f('fk_note_figures_figure_key_figures'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id', 'note_id'], ['notes.user_id', 'notes.id'], name=op.f('fk_note_figures_user_id_note_id_notes'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_note_figures_user_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('note_id', 'figure_key', name=op.f('pk_note_figures')),
    )
    op.create_index(op.f('ix_note_figures_figure_key'), 'note_figures', ['figure_key'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_note_figures_figure_key'), table_name='note_figures')
    op.drop_table('note_figures')
    op.drop_index('ix_figures_created_by_created_at', table_name='figures')
    op.drop_table('figures')
