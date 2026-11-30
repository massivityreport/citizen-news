"""ai_users: AI accounts (personas), the reason of their picks, AI participants of an edition

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-30 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('accounts', sa.Column('is_ai', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('accounts', sa.Column('display_name', sa.String(200), nullable=True))
    op.add_column('accounts', sa.Column('persona_key', sa.String(50), nullable=True))
    op.create_unique_constraint('uq_accounts_persona_key', 'accounts', ['persona_key'])
    op.add_column('selections', sa.Column('reason', sa.Text(), nullable=True))
    op.add_column('editions', sa.Column('ai_participants', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('editions', 'ai_participants')
    op.drop_column('selections', 'reason')
    op.drop_constraint('uq_accounts_persona_key', 'accounts', type_='unique')
    op.drop_column('accounts', 'persona_key')
    op.drop_column('accounts', 'display_name')
    op.drop_column('accounts', 'is_ai')
