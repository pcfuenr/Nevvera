"""Agrega consentimiento independiente para avisos por SMS.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("usuario", sa.Column("consent_sms", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table("usuario") as tabla:
        tabla.drop_column("consent_sms")
