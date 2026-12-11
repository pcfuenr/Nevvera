"""API REST del MVP y servidor del panel. Se crea con crear_app() para poder probarla con otra base y otro reloj."""
import os
import threading
import time
import secrets
from datetime import datetime, timezone
from time import perf_counter
from typing import Literal
from contextlib import asynccontextmanager, contextmanager
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, event, select, or_, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from . import servicio
from .canales import crear_canales
from .config import Config
from .bd import migrar
from .modelos import (Alerta, Consentimiento, Equipo, Evento, Local, Membresia, Nodo, Usuario, SesionAcceso,
                      SolicitudDerecho)
from . import seguridad
import pyotp
import segno
from .seed import sembrar
from .operacion import MetricasIngesta

ESTATICOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


class PanelEstatico(StaticFiles):
    """Archivos del panel con "no-cache": el navegador revalida con el ETag en cada carga (304 si no cambió).
    Sin esto, el navegador guardaba app.js y admin.js por su cuenta y tras un despliegue seguía mostrando la
    versión anterior (D11)."""

    def file_response(self, *args, **kwargs):
        respuesta = super().file_response(*args, **kwargs)
        respuesta.headers["Cache-Control"] = "no-cache"
        return respuesta


class LecturaIn(BaseModel):
    seq: int = Field(ge=0)
    ts: int = Field(gt=0)
    temp_c: float = Field(ge=-55, le=125)      # rango del sensor DS18B20


class LoteIn(BaseModel):
    lecturas: list[LecturaIn] = Field(min_length=1, max_length=5000)


class ConfirmarIn(BaseModel):
    causa: str
    acciones: list[str]
    nota: str | None = Field(None, max_length=140)      # opcional y corta: sin texto libre extenso (§5.3)


class ReglaIn(BaseModel):
    tolerancia_min: int = Field(ge=1, le=60)
    limite_c: float = Field(ge=-30, le=40)      # sobre el recomendado exige aceptar_menos_exigente
    aceptar_menos_exigente: bool = False


class NombreIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)


class EquipoIn(ReglaIn):
    nombre: str = Field(min_length=1, max_length=80)
    tipo: Literal['camara', 'vitrina', 'congelador']


class LocalIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    clave: str = Field(max_length=256)
    codigo: str = Field(default='', max_length=12)
    local_id: int | None = None        # solo para quien trabaja en más de un local


class ElegirLocalIn(BaseModel):
    local_id: int


HORA = r"^([01]\d|2[0-3]):[0-5]\d$"


def minutos(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def horario_valido(desde, hasta):
    """Minutos de inicio y fin del horario de un encargado, o 422 si falta o no tiene duración."""
    if desde is None or hasta is None:
        raise HTTPException(422, "Indique el horario del encargado (desde y hasta)")
    if desde == hasta:
        raise HTTPException(422, "El horario debe empezar y terminar a distinta hora")
    return minutos(desde), minutos(hasta)


class MiembroIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=60)
    rol: Literal['encargado', 'lectura']           # un dueño nuevo se agrega con python -m nevvera.seed, no desde el panel
    horario_desde: str | None = Field(None, pattern=HORA)     # solo para encargados, "HH:MM" en hora local
    horario_hasta: str | None = Field(None, pattern=HORA)     # si es menor que desde, cruza la medianoche
    correo: str | None = Field(None, max_length=120)
    telefono: str | None = Field(None, max_length=32)


class HorarioIn(BaseModel):
    horario_desde: str = Field(pattern=HORA)
    horario_hasta: str = Field(pattern=HORA)


class CodigoIn(BaseModel):
    codigo: str = Field(max_length=12)


class ConsentimientoIn(BaseModel):
    whatsapp: bool | None = None
    sms: bool | None = None


class DerechoIn(BaseModel):
    tipo: str = Field(max_length=16)


class ResolverDerechoIn(BaseModel):
    nombre: str | None = Field(None, max_length=60)
    correo: str | None = Field(None, max_length=120)
    telefono: str | None = Field(None, max_length=32)


class RechazarDerechoIn(BaseModel):
    motivo: str = Field(min_length=1, max_length=500)


class TextoIn(BaseModel):
    texto: str = Field(max_length=6_000_000)      # un reporte de 366 días de varios equipos


class TickIn(BaseModel):
    ahora: int | None = None


PRIVACIDAD_VERSION = "1.0"           # única fuente: el panel la lee de /api/yo


class PrivacidadIn(BaseModel):
    version: str = Field(max_length=20)


class TelefonoIn(BaseModel):
    telefono: str | None = Field(None, max_length=32)


def crear_app(cfg=None, reloj=time.time):
    cfg = cfg or Config.desde_entorno()
    if cfg.database_url.endswith(":memory:"):
        engine = create_engine(cfg.database_url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    elif cfg.database_url.startswith("sqlite"):
        engine = create_engine(cfg.database_url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _pragmas(conn, _):
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
    else:
        engine = create_engine(cfg.database_url, pool_size=10, pool_pre_ping=True)
    migrar(engine, secret_key_file=cfg.secret_key_file)          # migraciones de Alembic pendientes, ver docs/migraciones.md

    escritura = threading.RLock()       # un solo escritor a la vez, el MVP corre con 1 proceso
    canales = crear_canales(cfg)
    metricas_ingesta = MetricasIngesta()
    parar = threading.Event()
    cola_avisos = None

    @contextmanager
    def escribir():
        pendientes = []
        with escritura, Session(engine) as s:
            s.info["avisos_pendientes"] = pendientes
            try:
                yield s
                s.commit()
            except Exception:
                s.rollback()
                raise
        for aviso in pendientes:
            cola_avisos.encolar(aviso)

    cola_avisos = servicio.ColaAvisos(canales, escribir)

    def vigilar():
        intervalo = cfg.watchdog_segundos
        espera = intervalo
        while not parar.wait(espera):
            inicio = time.monotonic()
            try:
                with escribir() as db:
                    ahora = int(app.state.reloj())
                    servicio.tick(db, cfg, canales, ahora)
                    if ahora - app.state.ultima_retencion > 86400:      # una vez al día
                        servicio.retencion(db, cfg, ahora)
                        app.state.ultima_retencion = ahora
            except Exception as e:      # el vigilante nunca debe morir
                print("vigilante:", e)
            # El trabajo de este ciclo cuenta dentro del intervalo entre revisiones.
            espera = max(0, intervalo - (time.monotonic() - inicio))

    @asynccontextmanager
    async def vida(_):
        if cfg.watchdog_segundos > 0:
            threading.Thread(target=vigilar, daemon=True).start()
        yield
        parar.set()
        cola_avisos.detener()

    app = FastAPI(title="Nevvera MVP", version="0.1", lifespan=vida)
    async def medir_ingesta(request, call_next):
        inicio = perf_counter()
        codigo = 500
        try:
            response = await call_next(request)
            codigo = response.status_code
            return response
        finally:
            duracion_ms = (perf_counter() - inicio) * 1000
            local_id = getattr(request.state, "local_ingesta", None)
            if local_id is None and codigo in (400, 422):
                # FastAPI puede rechazar el cuerpo antes de que la ruta identifique al nodo.
                local_id = await run_in_threadpool(local_ingesta_invalida, request)
            if local_id is not None:
                metricas_ingesta.registrar(
                    local_id, codigo, getattr(request.state, "lecturas_aceptadas", 0), duracion_ms,
                )

    @app.middleware("http")
    async def no_cache_api(request, call_next):
        if request.method == "POST" and request.url.path == "/api/lecturas":
            response = await medir_ingesta(request, call_next)
        else:
            response = await call_next(request)
        if request.url.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    app.state.cfg, app.state.reloj, app.state.engine, app.state.escribir = cfg, reloj, engine, escribir
    app.state.cola_avisos = cola_avisos
    app.state.esperar_avisos = cola_avisos.esperar
    app.state.detener_avisos = cola_avisos.detener
    app.state.ultima_retencion = 0
    if cfg.dev:
        with escribir() as db:
            sembrar(db, cfg, demo=True)
    with escribir() as db:
        servicio.reenviar_pendientes(db, cfg, canales, int(app.state.reloj()))

    def usuario_de(db, request, roles=None):
        clave = request.headers.get("x-api-key")
        if not clave:
            raise HTTPException(401, "Falta la clave de acceso")
        digest = servicio.sha(clave)
        sesion = db.get(SesionAcceso, digest)
        if sesion and sesion.expira <= int(app.state.reloj()):
            sesion = None
        u = db.get(Usuario, sesion.usuario_id) if sesion else None
        if not u:
            u = db.scalars(select(Usuario).where(Usuario.key_hash == digest)).first()
            if u and u.totp_secret:
                raise HTTPException(401, "Ingrese su clave y el código de verificación")
        if not u:
            raise HTTPException(401, "Clave de acceso inválida")
        m = (servicio.membresia_en(db, u.id, sesion.local_id) if sesion and sesion.local_id
             else next(iter(servicio.membresias_activas(db, u.id)), None))
        if not m:                                   # acceso revocado en este local, aunque la sesión siga vigente
            raise HTTPException(401, "Su acceso a este local fue revocado")
        u = servicio.Acceso(u, m)
        privacidad_pendiente = u.privacidad_version != PRIVACIDAD_VERSION or u.privacidad_aceptada_ts is None
        if not cfg.dev and privacidad_pendiente and request.url.path not in (
                '/api/yo', '/api/privacidad/aceptar', '/api/auth/local', '/api/auth/totp/preparar',
                '/api/auth/totp/activar', '/api/auth/salir'):
            raise HTTPException(403, 'Acepte el aviso de privacidad antes de continuar')
        if u.rol == 'dueno' and not cfg.dev and not u.totp_secret and request.url.path not in (
                '/api/yo', '/api/privacidad/aceptar', '/api/auth/totp/preparar', '/api/auth/totp/activar', '/api/auth/salir'):
            raise HTTPException(403, 'Active la verificación en dos pasos desde Mi local')
        if roles and u.rol not in roles:
            denegado(u, request)
            raise HTTPException(403, "Su rol no permite esta acción")
        return u

    def denegado(u, request):
        # Transacción propia: el rechazo de la operación no revierte la auditoría.
        with escribir() as audit:
            servicio.registrar(audit, "Acceso denegado", request.method + ' ' + request.url.path,
                               servicio.actor_usuario(u), int(app.state.reloj()), u.local_id)

    def nueva_sesion(db, u, ahora, local_id):
        for s in db.scalars(select(SesionAcceso).where(SesionAcceso.expira <= ahora)).all():
            db.delete(s)
        token = secrets.token_urlsafe(32)
        db.add(SesionAcceso(token_hash=servicio.sha(token), usuario_id=u.id, expira=ahora + 8 * 3600, local_id=local_id))
        return token

    def fallo_codigo(db, u, ahora):
        u.auth_fallos = (u.auth_fallos or 0) + 1
        if u.auth_fallos >= 5:
            u.auth_bloqueo, u.auth_fallos = ahora + 300, 0
        servicio.registrar(db, 'Acceso denegado', 'Código de verificación inválido', servicio.actor_usuario(u), ahora)
        return JSONResponse({'detail': 'Código inválido o ya utilizado. Tras 5 intentos se bloquea durante 5 min.'}, status_code=401)

    @app.post('/api/auth/sesion')
    def iniciar_sesion(datos: LoginIn):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = db.scalars(select(Usuario).where(Usuario.key_hash == servicio.sha(datos.clave))).first()
            if not u:
                raise HTTPException(401, 'Credenciales inválidas')
            if u.auth_bloqueo and u.auth_bloqueo > ahora:
                raise HTTPException(429, 'Espere 5 minutos antes de volver a intentar')
            if u.totp_secret:
                contador = seguridad.verificar_codigo(cfg, u.totp_secret, datos.codigo, ahora, u.totp_ultimo)
                if contador is None:
                    return fallo_codigo(db, u, ahora)
                u.totp_ultimo = contador
            activas = servicio.membresias_activas(db, u.id)
            m = next((x for x in activas if x.local_id == datos.local_id), None) if datos.local_id else next(iter(activas), None)
            if not m:
                raise HTTPException(403, 'No tiene acceso a ese local' if datos.local_id else 'Su acceso fue revocado')
            u.auth_fallos, u.auth_bloqueo = 0, None
            token = nueva_sesion(db, u, ahora, m.local_id)
            servicio.registrar(db, 'Sesión', 'Inicio de sesión', servicio.actor_usuario(u), ahora, m.local_id)
            return {'token': token}

    @app.post('/api/auth/local')
    def elegir_local(datos: ElegirLocalIn, request: Request):
        """Cambia el local de la sesión actual, para quien tiene membresía en más de uno."""
        with escribir() as db:
            u = usuario_de(db, request)
            sesion = db.get(SesionAcceso, servicio.sha(request.headers.get('x-api-key', '')))
            if not sesion:
                raise HTTPException(409, 'Inicie sesión para cambiar de local')
            if not servicio.membresia_en(db, u.id, datos.local_id):
                raise HTTPException(403, 'No tiene acceso a ese local')
            sesion.local_id = datos.local_id
            servicio.registrar(db, 'Sesión', 'Cambio de local', servicio.actor_usuario(u), int(app.state.reloj()), datos.local_id)
        return {'local_id': datos.local_id}

    @app.post('/api/auth/salir')
    def cerrar_sesion(request: Request):
        with escribir() as db:
            usuario_de(db, request)
            sesion = db.get(SesionAcceso, servicio.sha(request.headers.get('x-api-key', '')))
            if sesion:
                db.delete(sesion)
        return {'ok': True}

    @app.post('/api/auth/totp/preparar')
    def preparar_totp(request: Request):
        with escribir() as db:
            u = usuario_de(db, request, ['dueno'])
            if u.totp_secret:
                raise HTTPException(409, 'La verificación ya está activada')
            secret = pyotp.random_base32()
            u.totp_pending = seguridad.cifrar(cfg, secret)
            u.totp_pending_ts = int(app.state.reloj())
            uri = pyotp.TOTP(secret).provisioning_uri(name=u.nombre, issuer_name='Nevvera')
            # QR como SVG generado aquí: el panel no carga bibliotecas externas y el secreto no sale a terceros
            qr = segno.make(uri, error='m').svg_inline(scale=5, border=2, dark='#19313e', light='#ffffff')
            return {'secreto': secret, 'uri': uri, 'qr_svg': qr}

    @app.post('/api/auth/totp/activar')
    def activar_totp(datos: CodigoIn, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ['dueno'])
            if u.auth_bloqueo and u.auth_bloqueo > ahora:
                raise HTTPException(429, 'Espere 5 minutos antes de volver a intentar')
            if u.totp_secret or not u.totp_pending or ahora - u.totp_pending_ts > 600:
                raise HTTPException(409, 'Vuelva a iniciar la configuración')
            contador = seguridad.verificar_codigo(cfg, u.totp_pending, datos.codigo, ahora)
            if contador is None:
                return fallo_codigo(db, u, ahora)
            u.totp_secret, u.totp_pending, u.totp_ultimo = u.totp_pending, None, contador
            u.auth_fallos, u.auth_bloqueo = 0, None
            for s in db.scalars(select(SesionAcceso).where(SesionAcceso.usuario_id == u.id)).all():
                db.delete(s)
            token = nueva_sesion(db, u, ahora, u.local_id)
            servicio.registrar(db, 'Seguridad', 'Verificación en dos pasos activada', servicio.actor_usuario(u), ahora, u.local_id)
            return {'token': token}

    def nodo_de(db, request):
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            raise HTTPException(401, "Falta el token del nodo")
        n = db.scalars(select(Nodo).where(Nodo.token_hash == servicio.sha(auth[7:]))).first()
        if not n or not n.activo:
            raise HTTPException(401, "Token de nodo inválido")
        return n

    def local_ingesta_invalida(request):
        try:
            with Session(engine) as db:
                nodo = nodo_de(db, request)
                return db.scalar(select(Equipo.local_id).where(Equipo.id == nodo.equipo_id))
        except (HTTPException, SQLAlchemyError):
            # Sin un nodo identificado, no se puede atribuir el error a un local.
            return None

    def equipo_de(db, usuario, equipo_id):
        e = db.get(Equipo, equipo_id)
        if not e or e.local_id != usuario.local_id:       # ningún rol ve otro local
            raise HTTPException(404, "Equipo no encontrado")
        return e

    def equipo_vigente(db, usuario, equipo_id):
        e = equipo_de(db, usuario, equipo_id)
        if e.baja_ts is not None:                         # un equipo eliminado se consulta, pero no se modifica
            raise HTTPException(404, "Equipo no encontrado")
        return e

    def alerta_de(db, usuario, alerta_id):
        a = db.get(Alerta, alerta_id)
        if not a or db.get(Equipo, a.equipo_id).local_id != usuario.local_id:
            raise HTTPException(404, "Alerta no encontrada")
        return a

    @app.get("/api/salud")
    def salud():
        return {"ok": True, "demo": cfg.dev, "version": "0.1"}

    @app.post("/api/lecturas")
    def recibir_lecturas(lote: LoteIn, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            nodo = nodo_de(db, request)
            equipo = db.get(Equipo, nodo.equipo_id)
            request.state.local_ingesta = equipo.local_id
            if any(lectura.ts > ahora + cfg.desfase_max_s for lectura in lote.lecturas):
                raise HTTPException(422, "Hay lecturas con hora en el futuro")
            aceptadas, duplicadas = servicio.ingerir(db, nodo, [lectura.model_dump() for lectura in lote.lecturas], ahora)
            nuevas = servicio.evaluar(db, cfg, canales, equipo, ahora)
            ids = [a.id for a in nuevas]
            # La regla vigente va en la respuesta para que la alarma local de la placa siga lo que se cambie en el panel.
            regla = {"limite_c": equipo.limite_c, "tolerancia_min": equipo.tolerancia_min}
            silencio = servicio.silencio_ts(db, equipo)    # cuándo se confirmó la recepción en el panel, o None
        request.state.lecturas_aceptadas = aceptadas
        return {"aceptadas": aceptadas, "duplicadas": duplicadas, "alertas_nuevas": ids, "regla": regla,
                "silencio_ts": silencio}

    @app.get("/api/yo")
    def yo(request: Request):
        with Session(engine) as db:
            u = usuario_de(db, request)
            return {"rol": u.rol, "rol_texto": servicio.ROLES_TXT[u.rol], "nombre": u.nombre,
                    "dos_pasos": bool(u.totp_secret), "requiere_dos_pasos": u.rol == 'dueno' and not cfg.dev and not u.totp_secret,
                    "whatsapp": u.consent_wa, "sms": u.consent_sms, "telefono": u.telefono,
                    "privacidad_requerida": u.privacidad_version != PRIVACIDAD_VERSION or u.privacidad_aceptada_ts is None,
                    "privacidad_aceptada_ts": u.privacidad_aceptada_ts,
                    "privacidad_version": u.privacidad_version,
                    "privacidad_vigente": PRIVACIDAD_VERSION,
                    "local": db.get(Local, u.local_id).nombre, "local_id": u.local_id,
                    "locales": [{"id": m.local_id, "nombre": db.get(Local, m.local_id).nombre,
                                 "rol_texto": servicio.ROLES_TXT[m.rol]} for m in servicio.membresias_activas(db, u.id)]}

    @app.get("/api/estado")
    def estado(request: Request):
        ahora = int(app.state.reloj())
        with Session(engine) as db:
            u = usuario_de(db, request)
            equipos = servicio.estado_equipos(db, cfg, u.local_id, ahora)
            abiertas = []
            for a in db.scalars(select(Alerta).where(Alerta.estado == "abierta").order_by(Alerta.id.desc())):
                eq = db.get(Equipo, a.equipo_id)
                if eq.local_id == u.local_id:
                    abiertas.append(servicio.alerta_dict(a, eq, cfg, ahora))
            estado_local = {"local": db.get(Local, u.local_id).nombre, "ahora": ahora, "equipos": equipos,
                            "alertas_abiertas": abiertas,
                            "nodos": {"total": len(equipos), "reportando": sum(1 for e in equipos if e["reportando"])}}
            if u.rol == "dueno":
                estado_local["operacion"] = metricas_ingesta.resumen(u.local_id)
            return estado_local

    @app.get("/api/equipos/{equipo_id}/serie")
    def serie(equipo_id: int, request: Request, horas: int = 24):
        with Session(engine) as db:
            u = usuario_de(db, request)
            return servicio.serie_equipo(db, cfg, equipo_de(db, u, equipo_id), int(app.state.reloj()),
                                         max(1, min(horas, 168)))

    @app.get("/api/equipos/{equipo_id}/lecturas")
    def lecturas(equipo_id: int, request: Request, minutos: int = 120):
        with Session(engine) as db:
            u = usuario_de(db, request)
            return servicio.lecturas_recientes(db, equipo_de(db, u, equipo_id), int(app.state.reloj()),
                                               max(5, min(minutos, 1440)))

    @app.put("/api/equipos/{equipo_id}/regla")
    def cambiar_regla(equipo_id: int, regla: ReglaIn, request: Request):
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            e = equipo_vigente(db, u, equipo_id)
            validar_limite(e.tipo, regla)
            e.tolerancia_min, e.limite_c = regla.tolerancia_min, regla.limite_c
            servicio.registrar(db, "Configuración", f"Regla de {e.nombre}: límite {servicio.fmt(e.limite_c, 0)}°C "
                               f"y tolerancia de {e.tolerancia_min}min", servicio.actor_usuario(u), int(app.state.reloj()), u.local_id)
        return {"ok": True}

    @app.put("/api/equipos/{equipo_id}/nombre")
    def renombrar_equipo(equipo_id: int, datos: NombreIn, request: Request):
        """El dueño cambia el nombre visible del equipo. El sensor no cambia: sigue con la misma clave."""
        nombre = datos.nombre.strip()
        if not nombre:
            raise HTTPException(422, "Indique el nombre del equipo")
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            e = equipo_vigente(db, u, equipo_id)
            if nombre != e.nombre:
                anterior, e.nombre = e.nombre, nombre
                servicio.registrar(db, "Configuración", f"Equipo {e.id} renombrado: {anterior} → {nombre}",
                                   servicio.actor_usuario(u), int(app.state.reloj()), u.local_id)
            return {"id": e.id, "nombre": e.nombre}

    def validar_limite(tipo, regla):
        recomendado = -18 if tipo == 'congelador' else 5
        if regla.limite_c > recomendado and not regla.aceptar_menos_exigente:
            raise HTTPException(422, f"El límite recomendado es {recomendado} °C. Confirme explícitamente un valor menos exigente.")

    @app.post('/api/locales', status_code=201)
    def crear_local(datos: LocalIn, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ['dueno'])
            nombre = datos.nombre.strip()
            if not nombre:
                raise HTTPException(422, 'Indique el nombre del local')
            local = Local(nombre=nombre)
            db.add(local)
            db.flush()
            db.add(Membresia(usuario_id=u.id, local_id=local.id, rol='dueno', activa=True, desde=ahora))
            sesion = db.get(SesionAcceso, servicio.sha(request.headers.get('x-api-key', '')))
            if sesion:
                sesion.local_id = local.id
            servicio.registrar(db, 'Configuración', 'Local creado', servicio.actor_usuario(u), ahora, local.id)
            servicio.registrar(db, 'Acceso', f'Acceso otorgado a la persona N.º {u.id} (Dueño)',
                               servicio.actor_usuario(u), ahora, local.id)
            return {'id': local.id, 'nombre': local.nombre}

    @app.put('/api/local')
    def editar_local(datos: LocalIn, request: Request):
        with escribir() as db:
            u = usuario_de(db, request, ['dueno'])
            nombre = datos.nombre.strip()
            if not nombre:
                raise HTTPException(422, 'Indique el nombre del local')
            db.get(Local, u.local_id).nombre = nombre
            servicio.registrar(db, 'Configuración', 'Nombre del local actualizado', servicio.actor_usuario(u), int(app.state.reloj()), u.local_id)
        return {'ok': True}

    @app.post('/api/equipos', status_code=201)
    def crear_equipo(datos: EquipoIn, request: Request):
        with escribir() as db:
            u = usuario_de(db, request, ['dueno'])
            validar_limite(datos.tipo, datos)
            nombre = datos.nombre.strip()
            if not nombre:
                raise HTTPException(422, 'Indique el nombre del equipo')
            eq = Equipo(local_id=u.local_id, nombre=nombre, tipo=datos.tipo,
                        limite_c=datos.limite_c, tolerancia_min=datos.tolerancia_min)
            db.add(eq)
            db.flush()
            token = secrets.token_urlsafe(32)
            db.add(Nodo(equipo_id=eq.id, token_hash=servicio.sha(token)))
            servicio.registrar(db, 'Configuración', f'Equipo {eq.id} registrado: {eq.nombre}', servicio.actor_usuario(u), int(app.state.reloj()), u.local_id)
            return {'id': eq.id, 'token_nodo': token}

    def cambiar_equipo(equipo_id, request, accion, roles=("dueno",)):
        with escribir() as db:
            u = usuario_de(db, request, list(roles))
            accion(db, equipo_vigente(db, u, equipo_id), u, int(app.state.reloj()))
        return {"ok": True}

    PAUSAN = ("dueno", "encargado")     # el encargado pausa y reanuda (p. ej. una limpieza); eliminar y las reglas son del dueño

    @app.post("/api/equipos/{equipo_id}/pausar")
    def pausar_equipo(equipo_id: int, request: Request):
        """Pausar cierra las alertas abiertas del equipo. Por eso el encargado no puede pausar un equipo con una alerta
        abierta: sería silenciarla antes de que escale al dueño. El dueño sí puede."""
        with escribir() as db:
            u = usuario_de(db, request, list(PAUSAN))
            eq = equipo_vigente(db, u, equipo_id)
            if u.rol == "encargado" and servicio.tiene_alerta_abierta(db, eq):
                raise HTTPException(409, "El equipo tiene una alerta abierta. Atiéndala hasta que se resuelva o pida "
                                         "al dueño que lo pause.")
            servicio.pausar(db, eq, u, int(app.state.reloj()))
        return {"ok": True}

    @app.post("/api/equipos/{equipo_id}/reanudar")
    def reanudar_equipo(equipo_id: int, request: Request):
        return cambiar_equipo(equipo_id, request, servicio.reanudar, PAUSAN)

    @app.post("/api/equipos/{equipo_id}/eliminar")
    def eliminar_equipo(equipo_id: int, request: Request):
        return cambiar_equipo(equipo_id, request, servicio.dar_de_baja)

    @app.post("/api/equipos/{equipo_id}/rotar-token")
    def rotar_token_equipo(equipo_id: int, request: Request):
        """El dueño invalida el token del nodo del equipo y recibe uno nuevo una sola vez (T-P3)."""
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            eq = equipo_vigente(db, u, equipo_id)
            try:
                token = servicio.rotar_token_nodo(db, eq, u, ahora)
            except ValueError as e:
                raise HTTPException(409, str(e))
            return {"id": eq.id, "nombre": eq.nombre, "token_nodo": token}

    @app.get("/api/alertas")
    def alertas(request: Request, estado: str = "todas"):
        ahora = int(app.state.reloj())
        with Session(engine) as db:
            u = usuario_de(db, request)
            q = select(Alerta).order_by(Alerta.id.desc()).limit(100)
            if estado != "todas":
                q = select(Alerta).where(Alerta.estado == estado).order_by(Alerta.id.desc()).limit(100)
            salida = []
            for a in db.scalars(q):
                eq = db.get(Equipo, a.equipo_id)
                if eq.local_id == u.local_id:
                    salida.append(servicio.alerta_dict(a, eq, cfg, ahora))
            return salida

    @app.get("/api/catalogo")
    def catalogo():
        return {"causas": servicio.CAUSAS, "acciones": servicio.ACCIONES}

    @app.get("/api/alertas/{alerta_id}")
    def alerta(alerta_id: int, request: Request):
        with Session(engine) as db:
            u = usuario_de(db, request)
            return servicio.alerta_detalle(db, cfg, alerta_de(db, u, alerta_id), int(app.state.reloj()))

    @app.post("/api/alertas/{alerta_id}/recibir")
    def recibir(alerta_id: int, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ["dueno", "encargado"])
            a = alerta_de(db, u, alerta_id)
            try:
                servicio.recibir(db, a, u, ahora)
            except ValueError as e:
                raise HTTPException(422, str(e))
            return servicio.alerta_detalle(db, cfg, a, ahora)

    @app.post("/api/alertas/{alerta_id}/abrir")
    def abrir(alerta_id: int, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ["dueno", "encargado"])
            a = alerta_de(db, u, alerta_id)
            servicio.abrir_alerta(db, a, u, ahora)
            return servicio.alerta_dict(a, db.get(Equipo, a.equipo_id), cfg, ahora)

    @app.post("/api/alertas/{alerta_id}/confirmar")
    def confirmar(alerta_id: int, datos: ConfirmarIn, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ["dueno", "encargado"])
            a = alerta_de(db, u, alerta_id)
            try:
                servicio.confirmar(db, a, u, datos.causa, datos.acciones, ahora, datos.nota)
            except ValueError as e:
                raise HTTPException(422, str(e))
            return servicio.alerta_dict(a, db.get(Equipo, a.equipo_id), cfg, ahora)

    @app.get("/api/bitacora")
    def bitacora(request: Request, limite: int = 50):
        with Session(engine) as db:
            u = usuario_de(db, request)
            unico = db.scalar(select(func.count()).select_from(Local)) == 1
            filtro = or_(Evento.local_id == u.local_id, Evento.local_id.is_(None)) if unico else Evento.local_id == u.local_id
            filas = db.scalars(select(Evento).where(filtro).order_by(Evento.n.desc()).limit(max(1, min(limite, 500)))).all()
            def nombre_actor(actor):
                persona = db.get(Usuario, int(actor.split(':')[1])) if actor.startswith('usuario:') else None
                m = servicio.membresia_en(db, persona.id, u.local_id, solo_activa=False) if persona else None
                return f'{persona.nombre} ({servicio.ROLES_TXT[m.rol]})' if m else actor
            return [{"n": e.n, "ts": e.ts, "tipo": e.tipo, "texto": e.texto, "actor": nombre_actor(e.actor),
                     "hash": e.hash, "prev_hash": e.prev_hash} for e in filas]

    @app.get("/api/bitacora/verificar")
    def verificar(request: Request):
        with Session(engine) as db:
            usuario_de(db, request)
            return servicio.verificar_bitacora(db)

    @app.get("/api/reporte.csv", response_class=PlainTextResponse)
    def reporte(request: Request, horas: int = 24, desde: str | None = None, hasta: str | None = None):
        """Las últimas `horas` horas, o de `desde` a `hasta` (fechas AAAA-MM-DD en UTC, ambos días incluidos).
        Como máximo 366 días. Cada reporte entregado queda guardado con su SHA-256 y en la bitácora."""
        ahora = int(app.state.reloj())
        inicio = fin = None
        if desde or hasta:
            try:
                inicio = int(datetime.strptime(desde or "", "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
                fin = int(datetime.strptime(hasta or "", "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) + 86400
            except ValueError:
                raise HTTPException(422, "Indique desde y hasta como fechas AAAA-MM-DD")
            if fin <= inicio:
                raise HTTPException(422, "La fecha final es anterior a la inicial")
            if fin - inicio > servicio.MAX_DIAS_REPORTE * 86400:
                raise HTTPException(422, f"El período no puede pasar de {servicio.MAX_DIAS_REPORTE} días")
            fin = min(fin, ahora // 3600 * 3600)          # solo horas completas: un día en curso no se reporta a medias
            if fin <= inicio:
                raise HTTPException(422, "El período todavía no tiene horas completas")
        horas = max(1, min(horas, servicio.MAX_DIAS_REPORTE * 24))
        with Session(engine) as db:                     # el CSV se arma sin el candado: no frena la ingesta
            u = usuario_de(db, request, ["dueno", "encargado"])
            local_id = u.local_id
            texto = servicio.reporte_csv(db, cfg, local_id, ahora, horas, inicio, fin)
        with escribir() as db:                         # solo para guardar el hash y la bitácora
            emitido = servicio.registrar_reporte(db, db.get(Usuario, u.id), local_id, texto, ahora, horas, inicio, fin)
            return PlainTextResponse(texto, media_type="text/csv", headers={"X-Reporte": str(emitido.id)})

    @app.post("/api/consentimiento")
    def consentimiento(datos: ConsentimientoIn, request: Request):
        if datos.whatsapp is None and datos.sms is None:
            raise HTTPException(422, "Indique al menos un canal de consentimiento")
        with escribir() as db:
            u = usuario_de(db, request)
            ahora = int(app.state.reloj())
            if datos.whatsapp is not None:
                servicio.cambiar_consentimiento(db, u, datos.whatsapp, ahora)
            if datos.sms is not None:
                servicio.cambiar_consentimiento(db, u, datos.sms, ahora, canal="sms")
            return {"whatsapp": u.consent_wa, "sms": u.consent_sms}

    @app.post("/api/derechos")
    def pedir_derecho(datos: DerechoIn, request: Request):
        with escribir() as db:
            u = usuario_de(db, request)
            try:
                return servicio.solicitar_derecho(db, u, datos.tipo, int(app.state.reloj()))
            except ValueError as e:
                raise HTTPException(422, str(e))

    @app.get("/api/mis-datos")
    def mis_datos(request: Request):
        """Consulta de los datos propios desde el panel. La solicitud formal de acceso es POST /api/derechos."""
        with Session(engine) as db:
            return servicio.datos_propios(db, usuario_de(db, request))

    @app.get("/api/derechos")
    def mis_derechos(request: Request):
        with Session(engine) as db:
            u = usuario_de(db, request)
            return [{"id": q.id, "tipo": q.tipo, "ts": q.ts, "estado": q.estado,
                     "resuelta_ts": q.resuelta_ts, "motivo_rechazo": q.motivo_rechazo} for q in
                    db.scalars(select(SolicitudDerecho).where(SolicitudDerecho.usuario_id == u.id).order_by(SolicitudDerecho.id.desc()))]

    @app.get("/api/derechos/pendientes")
    def derechos_pendientes(request: Request):
        ahora = int(app.state.reloj())
        with Session(engine) as db:
            u = usuario_de(db, request, ["dueno"])
            filas = db.execute(select(SolicitudDerecho, Usuario)
                               .join(Usuario, Usuario.id == SolicitudDerecho.usuario_id)
                               .where(SolicitudDerecho.local_id == u.local_id,
                                      SolicitudDerecho.estado == "recibida")
                               .order_by(SolicitudDerecho.ts, SolicitudDerecho.id)).all()
            salida = []
            for q, persona in filas:
                membresia = servicio.membresia_en(db, persona.id, u.local_id, solo_activa=False)
                vence_ts = q.ts + 30 * 86400
                dias_abierta = max(0, (ahora - q.ts) // 86400)
                salida.append({
                    "id": q.id, "tipo": q.tipo, "ts": q.ts, "estado": q.estado,
                    "usuario_id": persona.id, "nombre": persona.nombre, "correo": persona.correo,
                    "telefono": persona.telefono,
                    "membresia_id": membresia.id if membresia else None,
                    "activa": membresia.activa if membresia else False,
                    "seudonimizada": persona.seudonimizado_ts is not None,
                    "vence_ts": vence_ts, "dias_abierta": dias_abierta,
                    "aviso_plazo": dias_abierta >= 20, "plazo_vencido": ahora >= vence_ts,
                })
            return salida

    def revocar_acceso(db, dueno, membresia, ahora):
        if not membresia.activa:
            raise HTTPException(409, "El acceso ya estaba revocado")
        if membresia.usuario_id == dueno.id:
            raise HTTPException(409, "No puede revocar su propio acceso")
        membresia.activa, membresia.hasta = False, ahora
        for sesion in db.scalars(select(SesionAcceso).where(
                SesionAcceso.usuario_id == membresia.usuario_id,
                SesionAcceso.local_id == membresia.local_id)).all():
            db.delete(sesion)
        persona = db.get(Usuario, membresia.usuario_id)
        servicio.registrar(db, "Acceso",
                           f"Acceso revocado a la persona N.º {persona.id} ({servicio.ROLES_TXT[membresia.rol]})",
                           servicio.actor_usuario(dueno), ahora, dueno.local_id)
        return miembro_dict(membresia, persona)

    @app.post("/api/derechos/{solicitud_id}/resolver")
    def resolver_derecho(solicitud_id: int, datos: ResolverDerechoIn, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            solicitud = db.get(SolicitudDerecho, solicitud_id)
            if not solicitud or solicitud.local_id != u.local_id:
                raise HTTPException(404, "Solicitud no encontrada")
            if solicitud.estado != "recibida":
                raise HTTPException(409, "La solicitud ya fue atendida")

            persona = db.get(Usuario, solicitud.usuario_id)
            membresia = servicio.membresia_en(db, persona.id, u.local_id, solo_activa=False)
            if solicitud.tipo == "rectificacion":
                if persona.seudonimizado_ts is not None:       # sus datos ya se borraron: no se vuelven a guardar (D16)
                    raise HTTPException(409, "Los datos de esta persona ya se borraron tras su baja. Rechace la solicitud")
                nombre = (datos.nombre or "").strip()
                if not nombre:
                    raise HTTPException(422, "Indique el nombre corregido")
                persona.nombre = nombre
                persona.correo = (datos.correo or "").strip() or None
                if datos.telefono is not None:
                    persona.telefono = normalizar_telefono(datos.telefono)
                texto = f"Rectificación aplicada en la solicitud {solicitud.id} para la persona N.º {persona.id}"
            elif solicitud.tipo == "supresion":
                if not membresia:
                    raise HTTPException(409, "La persona no tiene una membresía en este local")
                if membresia.activa:
                    revocar_acceso(db, u, membresia, ahora)
                texto = f"Supresión atendida en la solicitud {solicitud.id} para la persona N.º {persona.id}"
            elif solicitud.tipo == "oposicion":
                if not membresia:
                    raise HTTPException(409, "La persona no tiene una membresía en este local")
                for canal, atributo, nombre in (("whatsapp", "consent_wa", "WhatsApp"),
                                                ("sms", "consent_sms", "SMS")):
                    setattr(persona, atributo, False)
                    db.add(Consentimiento(usuario_id=persona.id, canal=canal, otorgado=False, ts=ahora))
                    servicio.registrar(db, "Consentimiento", f"Consentimiento de {nombre} retirado por solicitud de oposición",
                                       servicio.actor_usuario(u), ahora, u.local_id)
                texto = f"Oposición atendida en la solicitud {solicitud.id} para la persona N.º {persona.id}"
            else:
                raise HTTPException(409, "Este tipo de solicitud no admite resolución desde el local")

            solicitud.estado = "atendida"
            solicitud.resuelta_ts = ahora
            solicitud.resuelta_por_uid = u.id
            servicio.registrar(db, "Solicitud de derecho", texto, servicio.actor_usuario(u), ahora, u.local_id)
            return {"id": solicitud.id, "tipo": solicitud.tipo, "estado": solicitud.estado,
                    "resuelta_ts": solicitud.resuelta_ts}

    @app.post("/api/derechos/{solicitud_id}/rechazar")
    def rechazar_derecho(solicitud_id: int, datos: RechazarDerechoIn, request: Request):
        ahora = int(app.state.reloj())
        motivo = datos.motivo.strip()
        if not motivo:
            raise HTTPException(422, "Indique el motivo del rechazo")
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            solicitud = db.get(SolicitudDerecho, solicitud_id)
            if not solicitud or solicitud.local_id != u.local_id:
                raise HTTPException(404, "Solicitud no encontrada")
            if solicitud.estado != "recibida":
                raise HTTPException(409, "La solicitud ya fue atendida")
            seudonimizada = db.get(Usuario, solicitud.usuario_id).seudonimizado_ts is not None
            if solicitud.tipo not in ("supresion", "oposicion") and not (solicitud.tipo == "rectificacion" and seudonimizada):
                raise HTTPException(409, "Solo se pueden rechazar solicitudes de supresión u oposición")

            solicitud.estado = "rechazada"
            solicitud.resuelta_ts = ahora
            solicitud.resuelta_por_uid = u.id
            solicitud.motivo_rechazo = motivo
            servicio.registrar(
                db, "Solicitud de derecho",
                f"Solicitud {solicitud.id} de {solicitud.tipo} rechazada para la persona N.º {solicitud.usuario_id}",
                servicio.actor_usuario(u), ahora, u.local_id)
            return {"id": solicitud.id, "tipo": solicitud.tipo, "estado": solicitud.estado,
                    "resuelta_ts": solicitud.resuelta_ts, "motivo_rechazo": solicitud.motivo_rechazo}

    def miembro_dict(m, persona):
        minuto = servicio.minuto_local(cfg, int(app.state.reloj()))
        return {"id": m.id, "nombre": persona.nombre, "rol": m.rol, "rol_texto": servicio.ROLES_TXT[m.rol],
                "horario_desde": servicio.hhmm(m.horario_desde), "horario_hasta": servicio.hhmm(m.horario_hasta),
                "de_turno": m.activa and m.rol == "encargado" and servicio.de_turno(m, minuto),
                "activa": m.activa, "desde": m.desde, "hasta": m.hasta, "telefono": persona.telefono}

    @app.get("/api/miembros")
    def miembros(request: Request):
        """Personas con acceso al local, también las revocadas (quedan en la bitácora)."""
        with Session(engine) as db:
            u = usuario_de(db, request, ["dueno"])
            filas = db.execute(select(Membresia, Usuario).join(Usuario, Membresia.usuario_id == Usuario.id)
                               .where(Membresia.local_id == u.local_id).order_by(Membresia.id)).all()
            return [miembro_dict(m, p) for m, p in filas]

    @app.post("/api/miembros", status_code=201)
    def agregar_miembro(datos: MiembroIn, request: Request):
        """El dueño da acceso a un encargado o a un usuario de lectura. La clave se entrega una sola vez."""
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            nombre = datos.nombre.strip()
            if not nombre:
                raise HTTPException(422, "Indique el nombre")
            desde_h, hasta_h = (horario_valido(datos.horario_desde, datos.horario_hasta) if datos.rol == "encargado"
                                else (None, None))
            clave = secrets.token_urlsafe(24)
            telefono = normalizar_telefono(datos.telefono)
            persona = Usuario(nombre=nombre, correo=(datos.correo or "").strip() or None,
                              telefono=telefono, consent_wa=False,
                              key_hash=servicio.sha(clave))
            db.add(persona)
            db.flush()
            m = Membresia(usuario_id=persona.id, local_id=u.local_id, rol=datos.rol,
                          horario_desde=desde_h, horario_hasta=hasta_h, activa=True, desde=ahora)
            db.add(m)
            db.flush()
            # La bitácora no se puede editar: cita a la persona por número y no por nombre, así su nombre se puede
            # seudonimizar después de la baja sin romper la cadena (Ley 21.719, ver docs/cumplimiento_ley_21719.md)
            servicio.registrar(db, "Acceso", f"Acceso otorgado a la persona N.º {persona.id} ({servicio.ROLES_TXT[m.rol]})",
                               servicio.actor_usuario(u), ahora, u.local_id)
            return {**miembro_dict(m, persona), "clave": clave}

    @app.put("/api/miembros/{membresia_id}/horario")
    def cambiar_horario(membresia_id: int, datos: HorarioIn, request: Request):
        """El dueño fija el horario de un encargado: recibe los avisos en su horario y los escalamientos fuera de él."""
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            m = db.get(Membresia, membresia_id)
            if not m or m.local_id != u.local_id or not m.activa:
                raise HTTPException(404, "Persona no encontrada")
            if m.rol != "encargado":
                raise HTTPException(422, "Solo los encargados tienen horario")
            m.horario_desde, m.horario_hasta = horario_valido(datos.horario_desde, datos.horario_hasta)
            servicio.registrar(db, "Configuración", f"Horario de la persona N.º {m.usuario_id}: de {datos.horario_desde} "
                               f"a {datos.horario_hasta}", servicio.actor_usuario(u), int(app.state.reloj()), u.local_id)
            return miembro_dict(m, db.get(Usuario, m.usuario_id))

    @app.post("/api/miembros/{membresia_id}/revocar")
    def revocar_miembro(membresia_id: int, request: Request):
        """Quita el acceso al local sin borrar a la persona ni su historial. Cierra sus sesiones en el local."""
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            m = db.get(Membresia, membresia_id)
            if not m or m.local_id != u.local_id:
                raise HTTPException(404, "Persona no encontrada")
            return revocar_acceso(db, u, m, ahora)

    @app.post("/api/reporte/verificar")
    def verificar_reporte(datos: TextoIn):
        """Abierto a cualquiera: compara el hash del archivo con su contenido y con los reportes emitidos.
        No entrega datos del reporte ni guarda nada."""
        with Session(engine) as db:
            return servicio.verificar_reporte(db, datos.texto)

    @app.post("/api/privacidad/aceptar")
    def aceptar_privacidad(datos: PrivacidadIn, request: Request):
        ahora = int(app.state.reloj())
        with escribir() as db:
            u = usuario_de(db, request)
            if datos.version != PRIVACIDAD_VERSION:
                raise HTTPException(422, "Esa no es la versión vigente del aviso de privacidad")
            u.privacidad_aceptada_ts = ahora
            u.privacidad_version = datos.version
            servicio.registrar(db, "Consentimiento",
                               f"Aviso de privacidad versión {datos.version} aceptado",
                               servicio.actor_usuario(u), ahora, u.local_id)
        return {"aceptada": True, "version": datos.version, "ts": ahora}

    @app.post("/api/miembros/{membresia_id}/telefono")
    def actualizar_telefono_miembro(membresia_id: int, datos: TelefonoIn, request: Request):
        telefono = normalizar_telefono(datos.telefono)
        ahora = int(app.state.reloj())
        with escribir() as db:
            dueno = usuario_de(db, request, ["dueno"])
            membresia = db.get(Membresia, membresia_id)
            if not membresia or membresia.local_id != dueno.local_id:
                raise HTTPException(404, "Persona no encontrada")
            if not membresia.activa:                # revocada o seudonimizada: no se le vuelven a cargar datos
                raise HTTPException(409, "La persona ya no tiene acceso a este local")
            persona = db.get(Usuario, membresia.usuario_id)
            persona.telefono = telefono
            accion = "actualizado" if telefono else "retirado"
            servicio.registrar(db, "Datos personales",
                               f"Teléfono {accion} para la persona N.º {persona.id} por el dueño",
                               servicio.actor_usuario(dueno), ahora, dueno.local_id)
            return miembro_dict(membresia, persona)

    @app.post("/api/perfil/telefono")
    def actualizar_mi_telefono(datos: TelefonoIn, request: Request):
        telefono = normalizar_telefono(datos.telefono)
        with escribir() as db:
            u = usuario_de(db, request)
            u.telefono = telefono
            accion = "actualizado" if telefono else "retirado"
            servicio.registrar(db, "Datos personales",
                               f"Teléfono personal {accion} para la persona N.º {u.id}",
                               servicio.actor_usuario(u), int(app.state.reloj()), u.local_id)
        return {"telefono": telefono}

    def normalizar_telefono(valor):
        """Normaliza teléfonos móviles chilenos a formato E.164 (+569XXXXXXXX)."""
        texto = (valor or '').strip()
        if not texto:
            return None
        limpio = ''.join(c for c in texto if c.isdigit())
        if texto.startswith('+'):
            limpio = '+' + limpio
        elif texto.startswith('56'):
            limpio = '+' + limpio
        elif limpio.startswith('9'):
            limpio = '+56' + limpio
        else:
            limpio = '+' + limpio
        if not re.fullmatch(r'\+569\d{8}', limpio):
            raise HTTPException(422, 'Formato de teléfono no válido. Use +56912345678')
        return limpio

    if cfg.dev:
        @app.post("/api/dev/tick")
        def dev_tick(datos: TickIn | None = None):
            ahora = datos.ahora if datos and datos.ahora else int(app.state.reloj())
            with escribir() as db:
                nuevas = servicio.tick(db, cfg, canales, ahora)
                return {"alertas_nuevas": [a.id for a in nuevas]}

        @app.get("/api/dev/outbox")
        def dev_outbox():
            if not os.path.exists(cfg.outbox):
                return []
            with open(cfg.outbox, encoding="utf-8") as f:
                import json
                return [json.loads(linea) for linea in f.readlines()[-40:]][::-1]

    if os.path.isdir(ESTATICOS):
        app.mount("/", PanelEstatico(directory=ESTATICOS, html=True), name="panel")
    return app
