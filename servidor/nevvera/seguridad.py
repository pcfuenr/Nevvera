"""TOTP estándar, secreto cifrado con AES-256-GCM y clave de cifrado separada de la base de datos.

El archivo de clave (NEVVERA_SECRET_KEY_FILE) guarda 32 bytes aleatorios en base64. Es el mismo formato que usaba
Fernet (AES-128) hasta la migración 0007, así una instalación existente conserva su archivo. La clave AES-256 se
deriva de esos 32 bytes con HKDF-SHA256, de modo que no se usa el mismo material que Fernet.

Formato del secreto guardado: "v2." + base64url(nonce de 12 bytes | texto cifrado con su etiqueta de 16 bytes).
"""
import base64
import os
from pathlib import Path

import pyotp
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIJO = "v2."
CONTEXTO = b"nevvera totp aes-256-gcm"     # info de HKDF y datos autenticados de cada secreto


def material(cfg):
    """Los 32 bytes del archivo de clave. Lo crea con permisos 600 la primera vez."""
    ruta = Path(cfg.secret_key_file)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as f:
            f.write(base64.urlsafe_b64encode(os.urandom(32)))
    return base64.urlsafe_b64decode(ruta.read_bytes().strip())


def clave_aes(crudo):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=CONTEXTO).derive(crudo)


def cifrar_con(crudo, texto):
    nonce = os.urandom(12)
    return PREFIJO + base64.urlsafe_b64encode(nonce + AESGCM(clave_aes(crudo)).encrypt(nonce, texto.encode(), CONTEXTO)).decode()


def descifrar_con(crudo, guardado):
    if not guardado.startswith(PREFIJO):
        raise ValueError("Secreto en un formato anterior: falta aplicar la migración 0007")
    datos = base64.urlsafe_b64decode(guardado[len(PREFIJO):])
    return AESGCM(clave_aes(crudo)).decrypt(datos[:12], datos[12:], CONTEXTO).decode()


def cifrar(cfg, texto):
    return cifrar_con(material(cfg), texto)


def descifrar(cfg, guardado):
    return descifrar_con(material(cfg), guardado)


def verificar_codigo(cfg, secreto, codigo, ahora, ultimo=None):
    if not codigo.isascii() or not codigo.isdigit() or len(codigo) != 6:
        return None
    totp = pyotp.TOTP(descifrar(cfg, secreto))
    paso = ahora // 30
    for contador in (paso, paso - 1, paso + 1):
        if (ultimo is None or contador > ultimo) and totp.verify(codigo, for_time=contador * 30):
            return contador
    return None
