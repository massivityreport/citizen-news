"""topic_theme: theme of a topic (key of config/themes.yaml, set by the model) and its retry bookkeeping

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-01 18:00:00

No index on `theme`: it is only read for the topics of the daily pool, which are already selected by id.
"""
from alembic import op
import sqlalchemy as sa


revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('topics', sa.Column('theme', sa.String(30), nullable=True))
    op.add_column('topics', sa.Column('theme_attempts', sa.Integer(), server_default='0', nullable=False))
    op.add_column('topics', sa.Column('theme_checked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('topics', 'theme_checked_at')
    op.drop_column('topics', 'theme_attempts')
    op.drop_column('topics', 'theme')
