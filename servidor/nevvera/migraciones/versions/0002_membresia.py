"""Membresía: el rol y el turno pasan del Usuario a una tabla Usuario N:1 Local (modelo de datos de E1 y E2).

Cada usuario existente queda con una membresía activa en su local, con el mismo rol y turno. La sesión guarda
además en qué local se inició, para quien tenga más de una membresía.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-14
"""
import time

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "membresia",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("usuario_id", sa.Integer, sa.ForeignKey("usuario.id"), nullable=False),
        sa.Column("local_id", sa.Integer, sa.ForeignKey("local.id"), nullable=False),
        sa.Column("rol", sa.String(12), nullable=False),
        sa.Column("turno", sa.Integer),
        sa.Column("activa", sa.Boolean, nullable=False),
        sa.Column("desde", sa.BigInteger, nullable=False),
        sa.Column("hasta", sa.BigInteger),
        sa.UniqueConstraint("usuario_id", "local_id", name="uq_membresia_usuario_local"),
    )
    op.create_index("ix_membresia_usuario_id", "membresia", ["usuario_id"])
    op.create_index("ix_membresia_local_id", "membresia", ["local_id"])

    usuario = sa.table("usuario", sa.column("id"), sa.column("local_id"), sa.column("rol"), sa.column("turno"))
    membresia = sa.table("membresia", sa.column("usuario_id"), sa.column("local_id"), sa.column("rol"),
                         sa.column("turno"), sa.column("activa"), sa.column("desde"))
    op.execute(membresia.insert().from_select(
        ["usuario_id", "local_id", "rol", "turno", "activa", "desde"],
        sa.select(usuario.c.id, usuario.c.local_id, usuario.c.rol, usuario.c.turno,
                  sa.literal(True, sa.Boolean), sa.literal(int(time.time()), sa.BigInteger))))

    with op.batch_alter_table("sesion_acceso") as t:
        t.add_column(sa.Column("local_id", sa.Integer, nullable=True))
        t.create_foreign_key("fk_sesion_acceso_local_id", "local", ["local_id"], ["id"])
    with op.batch_alter_table("usuario") as t:
        t.drop_column("local_id")
        t.drop_column("rol")
        t.drop_column("turno")


def downgrade():
    """Vuelve al esquema 0001. Cada usuario conserva solo su primera membresía; las demás se pierden."""
    with op.batch_alter_table("usuario") as t:
        t.add_column(sa.Column("local_id", sa.Integer, nullable=True))
        t.add_column(sa.Column("rol", sa.String(12), nullable=True))
        t.add_column(sa.Column("turno", sa.Integer, nullable=True))
    for campo in ("local_id", "rol", "turno"):
        op.execute(f"UPDATE usuario SET {campo} = (SELECT m.{campo} FROM membresia m WHERE m.usuario_id = usuario.id "
                   f"ORDER BY m.id LIMIT 1)")
    with op.batch_alter_table("sesion_acceso") as t:
        t.drop_constraint("fk_sesion_acceso_local_id", type_="foreignkey")
        t.drop_column("local_id")
    op.drop_index("ix_membresia_local_id", "membresia")
    op.drop_index("ix_membresia_usuario_id", "membresia")
    op.drop_table("membresia")
