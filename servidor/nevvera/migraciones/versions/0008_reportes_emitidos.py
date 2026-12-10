"""Guarda el SHA-256 de cada reporte emitido, para verificarlo contra el servidor (T-R8).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reporte_emitido",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("local_id", sa.Integer, sa.ForeignKey("local.id"), nullable=False),
        sa.Column("usuario_id", sa.Integer, sa.ForeignKey("usuario.id"), nullable=False),
        sa.Column("desde", sa.BigInteger, nullable=False),
        sa.Column("hasta", sa.BigInteger, nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("ts", sa.BigInteger, nullable=False),
    )
    op.create_index("ix_reporte_emitido_hash", "reporte_emitido", ["hash"])


def downgrade():
    op.drop_index("ix_reporte_emitido_hash", table_name="reporte_emitido")
    op.drop_table("reporte_emitido")
