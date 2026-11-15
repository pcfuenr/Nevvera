"""Esquema inicial: las tablas tal como estaban antes de Alembic (commit 62391aa).

Es idempotente para poder adoptar bases creadas antes de Alembic: crea las tablas que faltan y agrega a las
existentes las columnas que admiten nulos, como hacía migrar() desde el defecto D5. No borra ni cambia datos.

Las tablas están copiadas aquí y no se importan de nevvera/modelos.py: la migración debe describir el esquema
de ese momento aunque los modelos cambien después.

Revision ID: 0001
Revises:
Create Date: 2026-11-14
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

md = sa.MetaData()
C, I, BI, F, S, T, B, FK = sa.Column, sa.Integer, sa.BigInteger, sa.Float, sa.String, sa.Text, sa.Boolean, sa.ForeignKey

TABLAS = [
    sa.Table("local", md, C("id", I, primary_key=True), C("nombre", S(80), nullable=False)),
    sa.Table("equipo", md, C("id", I, primary_key=True), C("local_id", I, FK("local.id"), nullable=False),
             C("nombre", S(80), nullable=False), C("tipo", S(30), nullable=False), C("limite_c", F, nullable=False),
             C("tolerancia_min", I, nullable=False), C("cusum_desde", BI, nullable=False)),
    sa.Table("nodo", md, C("id", I, primary_key=True), C("equipo_id", I, FK("equipo.id"), nullable=False, unique=True),
             C("token_hash", S(64), nullable=False, unique=True), C("ultima_ts", BI), C("ultimo_contacto", BI),
             C("activo", B, nullable=False)),
    sa.Table("lectura", md, C("nodo_id", I, FK("nodo.id"), primary_key=True), C("seq", BI, primary_key=True),
             C("ts", BI, nullable=False), C("temp", F, nullable=False),
             sa.Index("ix_lectura_nodo_ts", "nodo_id", "ts")),
    sa.Table("media_horaria", md, C("equipo_id", I, FK("equipo.id"), primary_key=True), C("hora", BI, primary_key=True),
             C("suma", F, nullable=False), C("n", I, nullable=False)),
    sa.Table("usuario", md, C("id", I, primary_key=True), C("local_id", I, FK("local.id"), nullable=False),
             C("rol", S(12), nullable=False), C("nombre", S(60), nullable=False), C("correo", S(120)),
             C("telefono", S(20)), C("consent_wa", B, nullable=False), C("turno", I),
             C("key_hash", S(64), nullable=False, unique=True), C("totp_secret", T), C("totp_pending", T),
             C("totp_pending_ts", BI), C("totp_ultimo", BI), C("auth_fallos", I), C("auth_bloqueo", BI)),
    sa.Table("sesion_acceso", md, C("token_hash", S(64), primary_key=True),
             C("usuario_id", I, FK("usuario.id"), nullable=False), C("expira", BI, nullable=False)),
    sa.Table("consentimiento", md, C("id", I, primary_key=True),
             C("usuario_id", I, FK("usuario.id"), nullable=False, index=True), C("canal", S(12), nullable=False),
             C("otorgado", B, nullable=False), C("ts", BI, nullable=False)),
    sa.Table("solicitud_derecho", md, C("id", I, primary_key=True),
             C("usuario_id", I, FK("usuario.id"), nullable=False, index=True), C("tipo", S(16), nullable=False),
             C("ts", BI, nullable=False), C("estado", S(12), nullable=False)),
    sa.Table("alerta", md, C("id", I, primary_key=True), C("equipo_id", I, FK("equipo.id"), nullable=False, index=True),
             C("tipo", S(12), nullable=False), C("estado", S(12), nullable=False), C("creada", BI, nullable=False),
             C("mensaje", T, nullable=False), C("escalada_ts", BI), C("ultimo_aviso_ts", BI), C("t_apertura", BI),
             C("recibida_ts", BI), C("recibida_uid", I, FK("usuario.id")), C("confirmada_ts", BI), C("accion_ts", BI),
             C("resuelta_ts", BI), C("persistencia_ts", BI), C("t_conf_s", I), C("causa", S(60)), C("acciones", T),
             C("nota", S(140)), C("rol_conf", S(12))),
    sa.Table("notificacion", md, C("id", I, primary_key=True),
             C("alerta_id", I, FK("alerta.id"), nullable=False, index=True),
             C("usuario_id", I, FK("usuario.id"), nullable=False), C("canal", S(12), nullable=False),
             C("tipo", S(12), nullable=False), C("ts", BI, nullable=False), C("estado", S(8), nullable=False),
             C("latencia_ms", I, nullable=False)),
    sa.Table("evento", md, C("n", I, primary_key=True, autoincrement=False), C("ts", BI, nullable=False),
             C("tipo", S(24), nullable=False), C("texto", T, nullable=False), C("actor", S(24), nullable=False),
             C("local_id", I), C("prev_hash", S(64), nullable=False), C("hash", S(64), nullable=False)),
]


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for tabla in TABLAS:
        if not insp.has_table(tabla.name):
            tabla.create(bind)
            continue
        existentes = {c["name"] for c in insp.get_columns(tabla.name)}
        for col in tabla.columns:
            if col.name not in existentes and col.nullable:      # D5: columnas nuevas de versiones anteriores
                op.add_column(tabla.name, sa.Column(col.name, col.type, nullable=True))


def downgrade():
    for tabla in reversed(TABLAS):
        op.drop_table(tabla.name)
