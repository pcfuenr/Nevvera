"""Recuperar el acceso de un dueño que perdió el celular con el autenticador.

Sin el autenticador el dueño no puede iniciar sesión, y nadie más en el local puede anular su verificación en dos
pasos. Este comando lo hace quien administra el servidor, después de confirmar en persona que es el dueño:

- anula su verificación en dos pasos (el secreto TOTP, el pendiente y el contador del último código),
- le genera una clave nueva, que se imprime UNA sola vez (solo se guarda su hash), y la clave anterior deja de servir,
- cierra todas sus sesiones abiertas y levanta el bloqueo por intentos fallidos,
- deja un registro en la bitácora de cada local donde es dueño.

En su próximo inicio de sesión el panel le pide activar de nuevo la verificación en dos pasos.

Uso (en el VPS, ver docs/despliegue_vps.md):
    python -m nevvera.recuperar listar          # dueños con su número de persona
    python -m nevvera.recuperar dueno N         # recupera el acceso de la persona N.º N
"""
import argparse
import secrets
import sys
import time

from sqlalchemy import select

from . import servicio
from .modelos import Local, Membresia, SesionAcceso, Usuario

ACTOR = "Administración"


class RecuperacionInvalida(Exception):
    pass


def duenos(db):
    """Dueños con acceso activo: (número de persona, nombre, local)."""
    filas = db.execute(select(Usuario.id, Usuario.nombre, Local.nombre)
                       .join(Membresia, Membresia.usuario_id == Usuario.id).join(Local, Local.id == Membresia.local_id)
                       .where(Membresia.rol == "dueno", Membresia.activa).order_by(Usuario.id, Local.id)).all()
    return [tuple(f) for f in filas]


def recuperar_dueno(db, usuario_id, ahora):
    """Anula el TOTP del dueño, le da una clave nueva y la devuelve. Solo para dueños con acceso activo."""
    u = db.get(Usuario, usuario_id)
    if not u or u.seudonimizado_ts:
        raise RecuperacionInvalida(f"No existe la persona N.º {usuario_id}")
    locales = [m.local_id for m in servicio.membresias_activas(db, u.id) if m.rol == "dueno"]
    if not locales:
        raise RecuperacionInvalida(f"La persona N.º {usuario_id} no es dueña de ningún local con acceso activo")
    clave = secrets.token_urlsafe(24)
    u.key_hash = servicio.sha(clave)
    u.totp_secret = u.totp_pending = u.totp_pending_ts = u.totp_ultimo = None
    u.auth_fallos, u.auth_bloqueo = 0, None
    for s in db.scalars(select(SesionAcceso).where(SesionAcceso.usuario_id == u.id)).all():
        db.delete(s)
    # La bitácora cita a la persona por número y no por nombre, igual que al otorgar el acceso
    for local_id in locales:
        servicio.registrar(db, "Seguridad", f"Acceso recuperado de la persona N.º {u.id} (Dueño): verificación en "
                           "dos pasos anulada, clave nueva y sesiones cerradas", ACTOR, ahora, local_id)
    return clave


def principal(argv=None):
    p = argparse.ArgumentParser(prog="python -m nevvera.recuperar", description="Recuperar el acceso de un dueño")
    sub = p.add_subparsers(dest="accion", required=True)
    sub.add_parser("listar", help="lista los dueños con su número de persona")
    d = sub.add_parser("dueno", help="anula el TOTP del dueño y le genera una clave nueva")
    d.add_argument("persona", type=int, help="número de persona (ver listar)")
    args = p.parse_args(argv)

    from .api import crear_app
    from .config import Config
    cfg = Config.desde_entorno()
    cfg.watchdog_segundos = 0
    app = crear_app(cfg, reenviar_avisos=False)
    try:
        if args.accion == "listar":
            with app.state.escribir() as db:
                filas = duenos(db)
            for n, nombre, local in filas:
                print(f"N.º {n}\t{nombre}\t{local}")
            if not filas:
                print("No hay dueños con acceso activo")
            return 0
        try:
            with app.state.escribir() as db:
                clave = recuperar_dueno(db, args.persona, int(time.time()))
        except RecuperacionInvalida as e:
            print(e, file=sys.stderr)
            return 1
        print(f"Clave nueva de la persona N.º {args.persona} (se muestra UNA sola vez, entréguela en persona):")
        print(clave)
        print("Al iniciar sesión deberá activar de nuevo la verificación en dos pasos.")
        return 0
    finally:
        app.state.engine.dispose()


if __name__ == "__main__":
    sys.exit(principal())
