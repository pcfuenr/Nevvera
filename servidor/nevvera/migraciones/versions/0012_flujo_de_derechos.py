"""Flujo completo de las solicitudes de derechos de los titulares.

- `solicitud_derecho` recibe `responsable` (local o plataforma), `detalle` (JSON con lo que pide el titular) y
  `resolucion` (resultado al atenderla).
- Tabla nueva `solicitud_evento`: el historial de cada solicitud.
- `membresia.avisos_correo`: falso cuando se acoge una oposición a los avisos por correo de ese local.

Las solicitudes existentes no se borran ni cambian de estado. Reciben un detalle que describe lo que hacía el flujo
anterior (la supresión quitaba el acceso al local, la oposición retiraba WhatsApp y SMS, la rectificación no decía
qué dato corregir) y un historial reconstruido con su recepción y, si ya se cerró, su cierre. Las de un dueño pasan
a la plataforma, porque el dueño no puede atender su propia solicitud.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-11
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

DETALLE_ANTERIOR = {
    "acceso": {"anterior": True},
    "rectificacion": {"campo": "otro", "anterior": True,
                      "descripcion": "Solicitud registrada antes del formulario detallado: no indica qué dato corregir."},
    "supresion": {"alcances": ["acceso_local"], "anterior": True},
    "oposicion": {"tratamientos": ["whatsapp", "sms"], "anterior": True},
}


def upgrade():
    with op.batch_alter_table("solicitud_derecho") as t:
        t.add_column(sa.Column("responsable", sa.String(12), nullable=False, server_default="local"))
        t.add_column(sa.Column("detalle", sa.Text, nullable=True))
        t.add_column(sa.Column("resolucion", sa.String(1000), nullable=True))
    with op.batch_alter_table("membresia") as t:
        t.add_column(sa.Column("avisos_correo", sa.Boolean, nullable=False, server_default=sa.true()))
    op.create_table(
        "solicitud_evento",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("solicitud_id", sa.Integer, sa.ForeignKey("solicitud_derecho.id"), nullable=False),
        sa.Column("ts", sa.BigInteger, nullable=False),
        sa.Column("estado", sa.String(12), nullable=False),
        sa.Column("actor", sa.String(24), nullable=False),
        sa.Column("texto", sa.String(1000), nullable=True),
    )
    op.create_index("ix_solicitud_evento_solicitud_id", "solicitud_evento", ["solicitud_id"])

    conexion = op.get_bind()
    s = sa.table("solicitud_derecho", sa.column("id", sa.Integer), sa.column("usuario_id", sa.Integer),
                 sa.column("local_id", sa.Integer), sa.column("tipo", sa.String), sa.column("ts", sa.BigInteger),
                 sa.column("estado", sa.String), sa.column("resuelta_ts", sa.BigInteger),
                 sa.column("resuelta_por_uid", sa.Integer), sa.column("motivo_rechazo", sa.String),
                 sa.column("responsable", sa.String), sa.column("detalle", sa.Text))
    m = sa.table("membresia", sa.column("usuario_id", sa.Integer), sa.column("local_id", sa.Integer),
                 sa.column("rol", sa.String))
    e = sa.table("solicitud_evento", sa.column("solicitud_id", sa.Integer), sa.column("ts", sa.BigInteger),
                 sa.column("estado", sa.String), sa.column("actor", sa.String), sa.column("texto", sa.String))
    duenos = {(f.usuario_id, f.local_id) for f in conexion.execute(sa.select(m).where(m.c.rol == "dueno"))}
    for f in conexion.execute(sa.select(s).order_by(s.c.id)).all():
        valores = {"detalle": json.dumps(DETALLE_ANTERIOR.get(f.tipo, {"anterior": True}), ensure_ascii=False)}
        if (f.usuario_id, f.local_id) in duenos:
            valores["responsable"] = "plataforma"
        conexion.execute(s.update().where(s.c.id == f.id).values(**valores))
        conexion.execute(e.insert().values(solicitud_id=f.id, ts=f.ts, estado="recibida",
                                           actor=f"usuario:{f.usuario_id}", texto=None))
        if f.estado in ("atendida", "rechazada"):
            actor = f"usuario:{f.resuelta_por_uid}" if f.resuelta_por_uid else "Sistema"
            conexion.execute(e.insert().values(solicitud_id=f.id, ts=f.resuelta_ts or f.ts, estado=f.estado,
                                               actor=actor, texto=f.motivo_rechazo))


def downgrade():
    op.drop_index("ix_solicitud_evento_solicitud_id", table_name="solicitud_evento")
    op.drop_table("solicitud_evento")
    with op.batch_alter_table("membresia") as t:
        t.drop_column("avisos_correo")
    with op.batch_alter_table("solicitud_derecho") as t:
        t.drop_column("resolucion")
        t.drop_column("detalle")
        t.drop_column("responsable")
