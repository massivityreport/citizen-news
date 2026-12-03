"""push_subscriptions: browsers that accepted notifications (Web Push)

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-03 18:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'push_subscriptions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('endpoint', sa.Text(), nullable=False),
        sa.Column('p256dh', sa.String(100), nullable=False),
        sa.Column('auth', sa.String(40), nullable=False),
        sa.Column('account_id', sa.Integer(), sa.ForeignKey('accounts.id', name=op.f('fk_push_subscriptions_account_id_accounts'), ondelete='SET NULL'), nullable=True),
        sa.Column('publication', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('reminder_hour', sa.SmallInteger(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('last_publication_on', sa.Date(), nullable=True),
        sa.Column('last_reminder_on', sa.Date(), nullable=True),
        sa.Column('failures', sa.Integer(), server_default='0', nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_push_subscriptions')),
        sa.UniqueConstraint('endpoint', name=op.f('uq_push_subscriptions_endpoint')),
    )
    op.create_index(op.f('ix_push_subscriptions_account_id'), 'push_subscriptions', ['account_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_push_subscriptions_account_id'), table_name='push_subscriptions')
    op.drop_table('push_subscriptions')
