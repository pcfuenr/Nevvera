"""Guarda el motivo de rechazo de solicitudes de supresión y oposición.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("solicitud_derecho") as t:
        t.add_column(sa.Column("motivo_rechazo", sa.String(500), nullable=True))


def downgrade():
    with op.batch_alter_table("solicitud_derecho") as t:
        t.drop_column("motivo_rechazo")
