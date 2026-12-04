"""Asocia solicitudes a un local y guarda su resolución.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("solicitud_derecho") as t:
        t.add_column(sa.Column("local_id", sa.Integer, nullable=True))
        t.add_column(sa.Column("resuelta_ts", sa.BigInteger, nullable=True))
        t.add_column(sa.Column("resuelta_por_uid", sa.Integer, nullable=True))
        t.create_foreign_key("fk_solicitud_derecho_local_id", "local", ["local_id"], ["id"])
        t.create_foreign_key("fk_solicitud_derecho_resuelta_por_uid", "usuario", ["resuelta_por_uid"], ["id"])
        t.create_index("ix_solicitud_derecho_local_id", ["local_id"])

    op.execute("""
        UPDATE solicitud_derecho
        SET local_id = (
            SELECT m.local_id FROM membresia m
            WHERE m.usuario_id = solicitud_derecho.usuario_id
            ORDER BY m.id LIMIT 1
        )
        WHERE (
            SELECT COUNT(*) FROM membresia m
            WHERE m.usuario_id = solicitud_derecho.usuario_id
        ) = 1
    """)


def downgrade():
    with op.batch_alter_table("solicitud_derecho") as t:
        t.drop_index("ix_solicitud_derecho_local_id")
        t.drop_constraint("fk_solicitud_derecho_resuelta_por_uid", type_="foreignkey")
        t.drop_constraint("fk_solicitud_derecho_local_id", type_="foreignkey")
        t.drop_column("resuelta_por_uid")
        t.drop_column("resuelta_ts")
        t.drop_column("local_id")
