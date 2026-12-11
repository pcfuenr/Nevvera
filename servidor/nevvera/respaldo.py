"""Respaldos cifrados de la base (pendiente A3). Solo usa la biblioteca estándar y `cryptography`, así corre
también en el contenedor de respaldos (Dockerfile.respaldo), que no tiene el resto de la aplicación.

El respaldo nunca queda en claro en el disco: la salida de pg_dump se cifra mientras se lee, y la base SQLite se
copia en memoria antes de cifrarla. Cifrado AES-256-GCM por bloques de 1 MiB (construcción STREAM): cada bloque
lleva su número y si es el último en los datos autenticados, así se detecta un archivo alterado, cortado o con los
bloques cambiados de orden. La clave de 256 bits vive en un archivo aparte que NO se guarda junto a los respaldos.

Formato: "NVRSP1" | nonce base de 7 bytes | bloques. Cada bloque: largo (4 bytes) | texto cifrado con su etiqueta.

Uso (ver docs/respaldos.md):
    python -m nevvera.respaldo clave respaldo.key
    python -m nevvera.respaldo crear --url URL --clave respaldo.key --dir respaldos [--conservar 14]
    python -m nevvera.respaldo verificar --archivo respaldos/nevvera-...enc --clave respaldo.key
    python -m nevvera.respaldo restaurar --archivo respaldos/nevvera-...enc --clave respaldo.key --url URL
    python -m nevvera.respaldo ciclo --url URL --clave respaldo.key --dir respaldos --cada 86400 --conservar 14
    python -m nevvera.respaldo subir --archivo respaldos/nevvera-...enc --destino URL_CONTENEDOR_CON_SAS

Copia fuera del servidor: con NEVVERA_BACKUP_SUBIR_URL (la URL de un contenedor de Azure Blob Storage con un token
SAS que solo permite crear y escribir), `crear` y `ciclo` suben cada respaldo recién creado. Va cifrado, así que el
proveedor no puede leerlo. La URL lleva el token: nunca se imprime completa.
"""
import argparse
import base64
import hashlib
import os
import secrets
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIA = b"NVRSP1"
BLOQUE = 1 << 20          # 1 MiB de texto en claro por bloque
PREFIJO = "nevvera-"
EXTENSION = ".enc"


class RespaldoInvalido(Exception):
    """El archivo no es un respaldo, fue alterado o cortado, o la clave no corresponde."""


# Clave

def generar_clave(ruta):
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)      # no pisa una clave existente
    with os.fdopen(fd, "w") as f:
        f.write(base64.b64encode(secrets.token_bytes(32)).decode() + "\n")


def leer_clave(ruta):
    clave = base64.b64decode(Path(ruta).read_text().strip())
    if len(clave) != 32:
        raise ValueError("La clave de respaldo debe tener 32 bytes (AES-256)")
    return clave


# Cifrado por bloques

def _nonce(base, i, ultimo):
    return base + struct.pack(">I?", i, ultimo)          # 7 + 4 + 1 = 12 bytes


def cifrar(entrada, salida, clave):
    """Cifra el flujo `entrada` en `salida`. Devuelve los bytes en claro procesados."""
    aes, base = AESGCM(clave), secrets.token_bytes(7)
    salida.write(MAGIA + base)
    total, i, actual = 0, 0, entrada.read(BLOQUE)
    while True:
        siguiente = entrada.read(BLOQUE) if len(actual) == BLOQUE else b""
        ultimo = not siguiente
        c = aes.encrypt(_nonce(base, i, ultimo), actual, MAGIA)
        salida.write(struct.pack(">I", len(c)) + c)
        total += len(actual)
        if ultimo:
            return total
        actual, i = siguiente, i + 1


def descifrar(entrada, salida, clave):
    """Descifra hacia `salida` bloque a bloque. Falla con RespaldoInvalido ante cualquier alteración."""
    cab = entrada.read(len(MAGIA) + 7)
    if len(cab) != len(MAGIA) + 7 or not cab.startswith(MAGIA):
        raise RespaldoInvalido("No es un respaldo de Nevvera")
    aes, base, i, total = AESGCM(clave), cab[len(MAGIA):], 0, 0
    while True:
        largo = entrada.read(4)
        if len(largo) != 4:
            raise RespaldoInvalido("El respaldo está cortado: falta el último bloque")
        (n,) = struct.unpack(">I", largo)
        if n > BLOQUE + 16:
            raise RespaldoInvalido("Bloque de tamaño inválido")
        c = entrada.read(n)
        if len(c) != n:
            raise RespaldoInvalido("El respaldo está cortado")
        for ultimo in (False, True):
            try:
                claro = aes.decrypt(_nonce(base, i, ultimo), c, MAGIA)
                break
            except InvalidTag:
                continue
        else:
            raise RespaldoInvalido("El respaldo fue alterado o la clave no corresponde")
        salida.write(claro)
        total += len(claro)
        if ultimo:
            if entrada.read(1):
                raise RespaldoInvalido("Hay datos después del último bloque")
            return total
        i += 1


class _Descarte:
    def write(self, _):
        pass


# Bases de datos

def _es_sqlite(url):
    return url.startswith("sqlite")


def _ruta_sqlite(url):
    return url.split("///", 1)[1]


def _url_libpq(url):
    """postgresql+psycopg://... (SQLAlchemy) a postgresql://... (pg_dump y pg_restore)."""
    esquema, resto = url.split("://", 1)
    return "postgresql://" + resto if esquema.startswith("postgresql") else url


def _volcado_sqlite(url):
    """La base completa como bytes, copiada en memoria con la API de respaldo de SQLite (consistente aunque la
    aplicación esté escribiendo, y sin un archivo intermedio en claro)."""
    origen = sqlite3.connect(_ruta_sqlite(url))
    memoria = sqlite3.connect(":memory:")
    try:
        origen.backup(memoria)
        return memoria.serialize()
    finally:
        origen.close()
        memoria.close()


def crear(url, clave, directorio, conservar=None, ahora=None):
    """Crea un respaldo cifrado y devuelve su ruta. Con `conservar` borra los más antiguos que sobren."""
    directorio = Path(directorio)
    directorio.mkdir(parents=True, exist_ok=True)
    marca = datetime.fromtimestamp(ahora or time.time(), timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destino = directorio / f"{PREFIJO}{marca}{EXTENSION}"
    temporal = destino.with_suffix(".parcial")
    try:
        with open(temporal, "wb") as salida:
            if _es_sqlite(url):
                import io
                cifrar(io.BytesIO(_volcado_sqlite(url)), salida, clave)
            else:
                with tempfile.TemporaryFile() as err:      # stderr a un archivo: una tubería llena trabaría a pg_dump
                    p = subprocess.Popen(["pg_dump", "--format=custom", "--no-owner", "--dbname", _url_libpq(url)],
                                         stdout=subprocess.PIPE, stderr=err)
                    cifrar(p.stdout, salida, clave)
                    p.stdout.close()
                    if p.wait() != 0:
                        err.seek(0)
                        raise RuntimeError(f"pg_dump falló: {err.read().decode(errors='replace').strip()}")
            salida.flush()
            os.fsync(salida.fileno())
        os.replace(temporal, destino)          # un respaldo a medias nunca queda con el nombre final
    finally:
        temporal.unlink(missing_ok=True)
    if conservar:
        rotar(directorio, conservar)
    return destino


def rotar(directorio, conservar):
    """Deja los `conservar` respaldos más nuevos. Devuelve los que borró."""
    todos = sorted(Path(directorio).glob(f"{PREFIJO}*{EXTENSION}"))
    sobran = todos[:-conservar] if conservar > 0 else []
    for f in sobran:
        f.unlink()
    return sobran


def _sin_token(url):
    """La URL sin el token SAS, para los mensajes."""
    return url.split("?", 1)[0]


def subir(archivo, destino, intentos=3, espera_s=5, timeout_s=300):
    """Sube el respaldo como blob al contenedor de Azure `destino` (URL con token SAS). Devuelve la URL del blob sin
    el token. Manda el MD5 para que Azure rechace un archivo que llegó distinto. Reintenta ante errores de red o 5xx."""
    archivo = Path(archivo)
    base, _, token = destino.partition("?")
    url = f"{base.rstrip('/')}/{archivo.name}" + (f"?{token}" if token else "")
    md5 = hashlib.md5()
    with open(archivo, "rb") as f:
        for trozo in iter(lambda: f.read(BLOQUE), b""):
            md5.update(trozo)
    cabeceras = {"x-ms-blob-type": "BlockBlob", "x-ms-version": "2023-11-03",
                 "Content-Type": "application/octet-stream", "Content-Length": str(archivo.stat().st_size),
                 "Content-MD5": base64.b64encode(md5.digest()).decode()}
    ultimo = None
    for i in range(intentos):
        try:
            with open(archivo, "rb") as f:
                req = urllib.request.Request(url, data=f, method="PUT", headers=cabeceras)
                with urllib.request.urlopen(req, timeout=timeout_s):
                    return _sin_token(url)
        except urllib.error.HTTPError as e:
            ultimo = f"HTTP {e.code}"
            if e.code < 500:                       # permiso, token vencido o MD5 distinto: reintentar no sirve
                break
        except (urllib.error.URLError, OSError) as e:
            ultimo = type(e).__name__ + (f": {e.reason}" if isinstance(e, urllib.error.URLError) else "")
        if i + 1 < intentos:
            time.sleep(espera_s * (i + 1))
    raise RuntimeError(f"no se pudo subir {archivo.name} a {_sin_token(url)} ({ultimo})")


def verificar(archivo, clave):
    """Descifra todo sin escribir nada. Devuelve los bytes en claro; falla si el respaldo no es íntegro."""
    with open(archivo, "rb") as entrada:
        return descifrar(entrada, _Descarte(), clave)


def restaurar(archivo, clave, url):
    """Restaura el respaldo en la base de `url`. En PostgreSQL reemplaza las tablas existentes (--clean)."""
    import io
    if _es_sqlite(url):
        claro = io.BytesIO()
        with open(archivo, "rb") as entrada:
            descifrar(entrada, claro, clave)
        # Los bytes descifrados ya son un archivo SQLite completo. Se escriben aparte y se reemplaza la base de una
        # vez; los -wal y -shm viejos se borran para que SQLite no mezcle páginas de la base anterior.
        ruta = Path(_ruta_sqlite(url))
        temporal = ruta.with_name(ruta.name + ".restaurando")
        temporal.write_bytes(claro.getvalue())
        for sufijo in ("-wal", "-shm"):
            Path(str(ruta) + sufijo).unlink(missing_ok=True)
        os.replace(temporal, ruta)
        return
    # Se verifica antes de tocar la base: si el archivo está alterado, la base queda como estaba
    verificar(archivo, clave)
    with tempfile.TemporaryFile() as err, open(archivo, "rb") as entrada:
        p = subprocess.Popen(["pg_restore", "--clean", "--if-exists", "--no-owner", "--single-transaction",
                              "--dbname", _url_libpq(url)], stdin=subprocess.PIPE, stderr=err)
        descifrar(entrada, p.stdin, clave)
        p.stdin.close()
        if p.wait() != 0:
            err.seek(0)
            raise RuntimeError(f"pg_restore falló: {err.read().decode(errors='replace').strip()}")


def principal(argv=None):
    ap = argparse.ArgumentParser(prog="python -m nevvera.respaldo", description="Respaldos cifrados de Nevvera")
    sub = ap.add_subparsers(dest="orden", required=True)
    sub.add_parser("clave", help="genera una clave nueva").add_argument("ruta")
    for nombre in ("crear", "ciclo"):
        p = sub.add_parser(nombre)
        p.add_argument("--url", default=os.getenv("DATABASE_URL"))
        p.add_argument("--clave", default=os.getenv("NEVVERA_BACKUP_KEY_FILE"))
        p.add_argument("--dir", default=os.getenv("NEVVERA_BACKUP_DIR", "respaldos"))
        p.add_argument("--conservar", type=int, default=int(os.getenv("NEVVERA_BACKUP_CONSERVAR", "14")))
        p.add_argument("--subir", default=os.getenv("NEVVERA_BACKUP_SUBIR_URL") or None,
                       help="URL del contenedor de Azure con token SAS (o NEVVERA_BACKUP_SUBIR_URL)")
        if nombre == "ciclo":
            p.add_argument("--cada", type=int, default=int(os.getenv("NEVVERA_BACKUP_CADA_S", "86400")))
    p = sub.add_parser("subir")
    p.add_argument("--archivo", required=True)
    p.add_argument("--destino", default=os.getenv("NEVVERA_BACKUP_SUBIR_URL"))
    p = sub.add_parser("verificar")
    p.add_argument("--archivo", required=True)
    p.add_argument("--clave", default=os.getenv("NEVVERA_BACKUP_KEY_FILE"))
    p = sub.add_parser("restaurar")
    p.add_argument("--archivo", required=True)
    p.add_argument("--clave", default=os.getenv("NEVVERA_BACKUP_KEY_FILE"))
    p.add_argument("--url", default=os.getenv("DATABASE_URL"))
    a = ap.parse_args(argv)

    if a.orden == "subir":
        if not a.destino:
            ap.error("falta --destino o NEVVERA_BACKUP_SUBIR_URL")
        try:
            print(f"Subido a {subir(a.archivo, a.destino)}")
        except RuntimeError as e:
            print(f"Copia externa fallida: {e}", file=sys.stderr)
            return 1
        return 0
    if a.orden == "clave":
        generar_clave(a.ruta)
        print(f"Clave creada en {a.ruta}. Guarde una copia FUERA del servidor: sin ella los respaldos no se pueden abrir.")
        return 0
    if not a.clave:
        ap.error("falta --clave o NEVVERA_BACKUP_KEY_FILE")
    clave = leer_clave(a.clave)
    try:
        if a.orden == "crear":
            archivo = crear(a.url, clave, a.dir, a.conservar)
            print(archivo)
            if a.subir:
                print(f"Subido a {subir(archivo, a.subir)}")
        elif a.orden == "verificar":
            print(f"Íntegro: {verificar(a.archivo, clave)} bytes en claro")
        elif a.orden == "restaurar":
            restaurar(a.archivo, clave, a.url)
            print("Restaurado. Revise la bitácora en el panel (Historial > Verificar) antes de volver a operar.")
        elif a.orden == "ciclo":
            while True:
                archivo = None
                try:                         # un respaldo o una copia fallida no detiene los siguientes
                    archivo = crear(a.url, clave, a.dir, a.conservar)
                    print(archivo, flush=True)
                    if a.subir:
                        print(f"Subido a {subir(archivo, a.subir)}", flush=True)
                except Exception as e:
                    if archivo:              # el respaldo local quedó; solo falló la copia afuera
                        print(f"Copia externa fallida (el respaldo local {archivo} sí quedó): {e}",
                              file=sys.stderr, flush=True)
                    else:
                        print(f"respaldo fallido: {e}", file=sys.stderr, flush=True)
                time.sleep(a.cada)
    except RespaldoInvalido as e:
        print(f"Respaldo inválido: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(principal())
