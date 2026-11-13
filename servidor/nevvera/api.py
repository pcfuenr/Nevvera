"""API REST del MVP y servidor del panel. Se crea con crear_app() para poder probarla con otra base y otro reloj."""
import os
import threading
import time
from contextlib import asynccontextmanager, contextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from . import servicio
from .canales import crear_canales
from .config import Config
from .modelos import Alerta, Base, Equipo, Evento, Local, Nodo, Usuario
from .seed import sembrar

ESTATICOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


class LecturaIn(BaseModel):
    seq: int = Field(ge=0)
    ts: int = Field(gt=0)
    temp_c: float = Field(ge=-55, le=125)      # rango del sensor DS18B20


class LoteIn(BaseModel):
    lecturas: list[LecturaIn] = Field(min_length=1, max_length=5000)


class ConfirmarIn(BaseModel):
    causa: str
    acciones: list[str]


class ReglaIn(BaseModel):
    tolerancia_min: int = Field(ge=5, le=60)
    limite_c: float = Field(ge=-30, le=15)


class ConsentimientoIn(BaseModel):
    whatsapp: bool


class TickIn(BaseModel):
    ahora: int | None = None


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
    Base.metadata.create_all(engine)

    escritura = threading.RLock()       # un solo escritor a la vez, el MVP corre con 1 proceso
    canales = crear_canales(cfg)
    parar = threading.Event()

    @contextmanager
    def escribir():
        with escritura, Session(engine) as s:
            yield s
            s.commit()

    def vigilar():
        while not parar.wait(cfg.watchdog_segundos):
            try:
                with escribir() as db:
                    servicio.tick(db, cfg, canales, int(app.state.reloj()))
            except Exception as e:      # el vigilante nunca debe morir
                print("vigilante:", e)

    @asynccontextmanager
    async def vida(_):
        if cfg.watchdog_segundos > 0:
            threading.Thread(target=vigilar, daemon=True).start()
        yield
        parar.set()

    app = FastAPI(title="Nevvera MVP", version="0.1", lifespan=vida)
    app.state.cfg, app.state.reloj, app.state.engine, app.state.escribir = cfg, reloj, engine, escribir
    if cfg.dev:
        with escribir() as db:
            sembrar(db, cfg, demo=True)

    def usuario_de(db, request, roles=None):
        clave = request.headers.get("x-api-key")
        if not clave:
            raise HTTPException(401, "Falta la clave de acceso")
        u = db.scalars(select(Usuario).where(Usuario.key_hash == servicio.sha(clave))).first()
        if not u:
            raise HTTPException(401, "Clave de acceso inválida")
        if roles and u.rol not in roles:
            raise HTTPException(403, "Su rol no permite esta acción")
        return u

    def nodo_de(db, request):
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            raise HTTPException(401, "Falta el token del nodo")
        n = db.scalars(select(Nodo).where(Nodo.token_hash == servicio.sha(auth[7:]))).first()
        if not n or not n.activo:
            raise HTTPException(401, "Token de nodo inválido")
        return n

    def equipo_de(db, usuario, equipo_id):
        e = db.get(Equipo, equipo_id)
        if not e or e.local_id != usuario.local_id:       # ningún rol ve otro local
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
            if any(l.ts > ahora + 3600 for l in lote.lecturas):
                raise HTTPException(422, "Hay lecturas con hora en el futuro")
            aceptadas, duplicadas = servicio.ingerir(db, nodo, [l.model_dump() for l in lote.lecturas], ahora)
            nuevas = servicio.evaluar(db, cfg, canales, db.get(Equipo, nodo.equipo_id), ahora)
            ids = [a.id for a in nuevas]
        return {"aceptadas": aceptadas, "duplicadas": duplicadas, "alertas_nuevas": ids}

    @app.get("/api/yo")
    def yo(request: Request):
        with Session(engine) as db:
            u = usuario_de(db, request)
            return {"rol": u.rol, "rol_texto": servicio.ROLES_TXT[u.rol], "nombre": u.nombre,
                    "whatsapp": u.consent_wa, "local": db.get(Local, u.local_id).nombre}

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
            return {"local": db.get(Local, u.local_id).nombre, "ahora": ahora, "equipos": equipos,
                    "alertas_abiertas": abiertas,
                    "nodos": {"total": len(equipos), "reportando": sum(1 for e in equipos if e["reportando"])}}

    @app.get("/api/equipos/{equipo_id}/serie")
    def serie(equipo_id: int, request: Request, horas: int = 24):
        with Session(engine) as db:
            u = usuario_de(db, request)
            return servicio.serie_equipo(db, cfg, equipo_de(db, u, equipo_id), int(app.state.reloj()),
                                         max(1, min(horas, 168)))

    @app.put("/api/equipos/{equipo_id}/regla")
    def cambiar_regla(equipo_id: int, regla: ReglaIn, request: Request):
        with escribir() as db:
            u = usuario_de(db, request, ["dueno"])
            e = equipo_de(db, u, equipo_id)
            e.tolerancia_min, e.limite_c = regla.tolerancia_min, regla.limite_c
            servicio.registrar(db, "Configuración", f"Regla de {e.nombre}: límite {servicio.fmt(e.limite_c, 0)}°C "
                               f"y tolerancia de {e.tolerancia_min}min", "Dueño", int(app.state.reloj()))
        return {"ok": True}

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
                servicio.confirmar(db, a, u, datos.causa, datos.acciones, ahora)
            except ValueError as e:
                raise HTTPException(422, str(e))
            return servicio.alerta_dict(a, db.get(Equipo, a.equipo_id), cfg, ahora)

    @app.get("/api/bitacora")
    def bitacora(request: Request, limite: int = 50):
        with Session(engine) as db:
            usuario_de(db, request)
            filas = db.scalars(select(Evento).order_by(Evento.n.desc()).limit(max(1, min(limite, 500)))).all()
            return [{"n": e.n, "ts": e.ts, "tipo": e.tipo, "texto": e.texto, "actor": e.actor,
                     "hash": e.hash, "prev_hash": e.prev_hash} for e in filas]

    @app.get("/api/bitacora/verificar")
    def verificar(request: Request):
        with Session(engine) as db:
            usuario_de(db, request)
            return servicio.verificar_bitacora(db)

    @app.get("/api/reporte.csv", response_class=PlainTextResponse)
    def reporte(request: Request, horas: int = 24):
        with Session(engine) as db:
            u = usuario_de(db, request, ["dueno", "encargado"])
            return PlainTextResponse(servicio.reporte_csv(db, cfg, u.local_id, int(app.state.reloj()),
                                                          max(1, min(horas, 168))), media_type="text/csv")

    @app.post("/api/consentimiento")
    def consentimiento(datos: ConsentimientoIn, request: Request):
        with escribir() as db:
            u = usuario_de(db, request)
            u.consent_wa = datos.whatsapp
            servicio.registrar(db, "Consentimiento", "Consentimiento de WhatsApp " +
                               ("otorgado" if datos.whatsapp else "retirado"), servicio.ROLES_TXT[u.rol],
                               int(app.state.reloj()))
        return {"whatsapp": datos.whatsapp}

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
                return [json.loads(l) for l in f.readlines()[-40:]][::-1]

    if os.path.isdir(ESTATICOS):
        app.mount("/", StaticFiles(directory=ESTATICOS, html=True), name="panel")
    return app
