"""Datos iniciales. Con demo=True usa claves fijas y conocidas, SOLO para pruebas y demostraciones.

Con demo=False genera claves aleatorias y las devuelve una sola vez (se guardan solo como hash).
Los correos y teléfonos son ficticios.

Uso: python -m nevvera.seed [--demo]
"""
import secrets
import sys

from sqlalchemy import select

from .modelos import Consentimiento, Equipo, Local, Membresia, Nodo, Usuario

EQUIPOS = [("Cámara de mantención", "camara", 5), ("Congelador", "congelador", -18),
           ("Vitrina de carnes", "vitrina", 5), ("Vitrina de pescados", "vitrina", 5)]


def sembrar(db, cfg, demo=False):
    from .servicio import registrar, sha
    import time
    if db.scalars(select(Local)).first():
        return None
    clave = (lambda demo_clave: demo_clave) if demo else (lambda _: secrets.token_urlsafe(24))
    cred = {"usuarios": {}, "nodos": {}}
    loc = Local(nombre="Carnicería El Roble, Concepción")
    db.add(loc)
    db.flush()
    for i, (nombre, tipo, lim) in enumerate(EQUIPOS, 1):
        eq = Equipo(local_id=loc.id, nombre=nombre, tipo=tipo, limite_c=lim)
        db.add(eq)
        db.flush()
        tok = clave(f"nodo-e{i}-demo")
        db.add(Nodo(equipo_id=eq.id, token_hash=sha(tok)))
        cred["nodos"][nombre] = tok
    # Nombres ficticios, no corresponden a personas reales
    # Horario en minutos desde la medianoche: Javiera de 08:00 a 20:00 y Camila de 20:00 a 08:00
    usuarios = [("dueno", "Pedro Muñoz", None, "dueno-demo"), ("encargado", "Javiera Soto", (480, 1200), "encargado1-demo"),
                ("encargado", "Camila Rojas", (1200, 480), "encargado2-demo"), ("lectura", "Diego Fuentes", None, "lectura-demo")]
    ahora = int(time.time())
    for n, (rol, nombre, horario, kd) in enumerate(usuarios, 1):
        k = clave(kd)
        u = Usuario(nombre=nombre, correo=f"usuario{n}@ejemplo.cl",
                    telefono=f"+5690000000{n}", consent_wa=rol != "lectura", key_hash=sha(k))
        db.add(u)
        db.flush()
        desde_h, hasta_h = horario or (None, None)
        db.add(Membresia(usuario_id=u.id, local_id=loc.id, rol=rol, horario_desde=desde_h, horario_hasta=hasta_h,
                         activa=True, desde=ahora))
        if u.consent_wa:
            db.add(Consentimiento(usuario_id=u.id, canal="whatsapp", otorgado=True, ts=ahora))
        cred["usuarios"][nombre] = k
    registrar(db, "Sistema", "Inicio del monitoreo del local con 4 equipos", "Sistema", ahora)
    return cred


if __name__ == "__main__":
    from .api import crear_app
    from .config import Config
    c = Config.desde_entorno()
    app = crear_app(c)
    with app.state.escribir() as s:
        print(sembrar(s, c, demo="--demo" in sys.argv) or "La base ya tenía datos")
