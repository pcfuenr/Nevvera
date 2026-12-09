"""Pausa y baja de equipos: hora de la pausa, desde cuándo se vuelve a vigilar y hora de la baja.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

COLUMNAS = ("pausado_ts", "vigilar_desde", "baja_ts")


def upgrade():
    with op.batch_alter_table("equipo") as t:
        for nombre in COLUMNAS:
            t.add_column(sa.Column(nombre, sa.BigInteger, nullable=True))


def downgrade():
    with op.batch_alter_table("equipo") as t:
        for nombre in reversed(COLUMNAS):
            t.drop_column(nombre)
