"""Horario propio de cada encargado en vez de dos turnos fijos para todo el local.

Agrega `membresia.horario_desde` y `horario_hasta` (minutos desde la medianoche, hora local) y borra `turno`. Los
turnos anteriores pasan a las franjas que usaba config.py: turno 1 de 08:00 a 20:00 y turno 2 de 20:00 a 08:00.
La bajada vuelve a un turno: 1 si el horario incluye el mediodía, 2 si no.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

DIA, NOCHE = (8 * 60, 20 * 60), (20 * 60, 8 * 60)
MEDIODIA = 12 * 60


def upgrade():
    with op.batch_alter_table("membresia") as t:
        t.add_column(sa.Column("horario_desde", sa.Integer, nullable=True))
        t.add_column(sa.Column("horario_hasta", sa.Integer, nullable=True))
    m = sa.table("membresia", sa.column("turno", sa.Integer), sa.column("horario_desde", sa.Integer),
                 sa.column("horario_hasta", sa.Integer))
    for turno, (desde, hasta) in ((1, DIA), (2, NOCHE)):
        op.execute(m.update().where(m.c.turno == turno).values(horario_desde=desde, horario_hasta=hasta))
    with op.batch_alter_table("membresia") as t:
        t.drop_column("turno")


def downgrade():
    with op.batch_alter_table("membresia") as t:
        t.add_column(sa.Column("turno", sa.Integer, nullable=True))
    conexion = op.get_bind()
    m = sa.table("membresia", sa.column("id", sa.Integer), sa.column("turno", sa.Integer),
                 sa.column("horario_desde", sa.Integer), sa.column("horario_hasta", sa.Integer))
    for fila in conexion.execute(sa.select(m).where(m.c.horario_desde.isnot(None), m.c.horario_hasta.isnot(None))).all():
        d, h = fila.horario_desde, fila.horario_hasta
        dia = d <= MEDIODIA < h if d < h else MEDIODIA >= d or MEDIODIA < h
        conexion.execute(m.update().where(m.c.id == fila.id).values(turno=1 if dia else 2))
    with op.batch_alter_table("membresia") as t:
        t.drop_column("horario_hasta")
        t.drop_column("horario_desde")
