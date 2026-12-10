"""Guarda la aceptación del aviso de privacidad y su versión.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("usuario") as t:
        t.add_column(sa.Column("privacidad_aceptada_ts", sa.BigInteger, nullable=True))
        t.add_column(sa.Column("privacidad_version", sa.String(20), nullable=True))


def downgrade():
    with op.batch_alter_table("usuario") as t:
        t.drop_column("privacidad_version")
        t.drop_column("privacidad_aceptada_ts")
