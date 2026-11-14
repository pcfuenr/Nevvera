"""TOTP estándar, secreto cifrado y clave de cifrado separada de la base de datos."""
import os
from pathlib import Path
import pyotp
from cryptography.fernet import Fernet


def cifrador(cfg):
    ruta = Path(cfg.secret_key_file)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as f:
            f.write(Fernet.generate_key())
    return Fernet(ruta.read_bytes())


def verificar_codigo(cfg, secreto, codigo, ahora, ultimo=None):
    if not codigo.isascii() or not codigo.isdigit() or len(codigo) != 6:
        return None
    totp = pyotp.TOTP(cifrador(cfg).decrypt(secreto.encode()).decode())
    paso = ahora // 30
    for contador in (paso, paso - 1, paso + 1):
        if (ultimo is None or contador > ultimo) and totp.verify(codigo, for_time=contador * 30):
            return contador
    return None
