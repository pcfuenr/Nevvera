"""Vuelve a cifrar los secretos TOTP con AES-256-GCM (antes Fernet, que usa AES-128). Cambia datos, no el esquema.

Usa el archivo de clave de la aplicación (NEVVERA_SECRET_KEY_FILE): la aplicación lo entrega al migrar
(nevvera/bd.py) y desde la terminal se toma de la variable de entorno. Si hay secretos y falta el archivo, la
migración falla sin cambiar nada, porque sin la clave nadie podría volver a iniciar sesión con su TOTP.

Las funciones de cifrado están copiadas aquí y no importadas de nevvera.seguridad, para que la migración siga
igual aunque el código de la aplicación cambie después.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09
"""
import base64
import os
from pathlib import Path

import sqlalchemy as sa
from alembic import context, op
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

PREFIJO = "v2."
CONTEXTO = b"nevvera totp aes-256-gcm"
COLUMNAS = ("totp_secret", "totp_pending")


def clave_cruda():
    ruta = context.config.attributes.get("secret_key_file") or os.getenv("NEVVERA_SECRET_KEY_FILE", "data/nevvera.key")
    if not Path(ruta).exists():
        raise RuntimeError(f"Hay secretos TOTP cifrados pero no se encuentra el archivo de clave {ruta}. "
                           "Defina NEVVERA_SECRET_KEY_FILE con la ruta correcta antes de migrar.")
    return Path(ruta).read_bytes().strip()


def aes(crudo):
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=CONTEXTO).derive(base64.urlsafe_b64decode(crudo)))


def a_aes256(crudo, valor):
    if valor.startswith(PREFIJO):
        return valor                                    # ya migrado
    texto = Fernet(crudo).decrypt(valor.encode())
    nonce = os.urandom(12)
    return PREFIJO + base64.urlsafe_b64encode(nonce + aes(crudo).encrypt(nonce, texto, CONTEXTO)).decode()


def a_fernet(crudo, valor):
    if not valor.startswith(PREFIJO):
        return valor
    datos = base64.urlsafe_b64decode(valor[len(PREFIJO):])
    return Fernet(crudo).encrypt(aes(crudo).decrypt(datos[:12], datos[12:], CONTEXTO)).decode()


def convertir(funcion):
    conexion = op.get_bind()
    usuario = sa.table("usuario", sa.column("id", sa.Integer), *(sa.column(c, sa.Text) for c in COLUMNAS))
    filas = conexion.execute(sa.select(usuario).where(sa.or_(*(usuario.c[c].isnot(None) for c in COLUMNAS)))).all()
    if not filas:
        return
    crudo = clave_cruda()
    for fila in filas:          # corre dentro de la transacción de la migración: si una fila falla, no queda nada a medias
        cambios = {c: funcion(crudo, getattr(fila, c)) for c in COLUMNAS if getattr(fila, c) is not None}
        conexion.execute(usuario.update().where(usuario.c.id == fila.id).values(**cambios))


def upgrade():
    convertir(a_aes256)


def downgrade():
    convertir(a_fernet)
