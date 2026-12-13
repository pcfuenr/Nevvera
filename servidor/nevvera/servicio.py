"""Lógica del MVP: ingesta idempotente, detección, alertas, escalamiento, confirmación, bitácora y reporte.

Todas las funciones reciben la sesión de base de datos y la hora `ahora` (segundos Unix UTC), así las
pruebas pueden simular horas y días sin esperar.
"""
import hashlib
import csv
import io
import json
import secrets
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.dialects import postgresql, sqlite

from . import deteccion
from .modelos import (Alerta, Consentimiento, Equipo, Evento, Local, Lectura, MediaHoraria, Membresia, Nodo,
                      ReporteEmitido,
                      Notificacion, SesionAcceso, SolicitudDerecho, Usuario)

CAUSAS = ["Puerta mal cerrada", "Corte de luz", "Falla del compresor", "Mercadería recién cargada",
          "Descongelamiento", "No sé"]
ACCIONES = ["Cerré la puerta", "Revisé el equipo", "Moví la mercadería a otro equipo",
            "Llamé a servicio técnico", "Descarté mercadería dañada", "Revisé el nodo y el WiFi"]
ROLES_TXT = {"dueno": "Dueño", "encargado": "Encargado", "lectura": "Lectura"}
TITULO = {"excursion": "ALERTA CRÍTICA", "deriva": "AVISO TEMPRANO", "sin_datos": "SIN DATOS"}
GENESIS = "0" * 64


def sha(texto):
    return hashlib.sha256(texto.encode()).hexdigest()


def fmt(x, d=1):
    return f"{x:.{d}f}".replace(".", ",")


# Personas y acceso

class Acceso:
    """Un usuario actuando dentro de un local. El local, el rol y el horario salen de su Membresía en ese local; el
    resto (nombre, contacto, credenciales) se lee y se escribe en el Usuario."""
    __slots__ = ("usuario", "membresia")

    def __init__(self, usuario, membresia):
        object.__setattr__(self, "usuario", usuario)
        object.__setattr__(self, "membresia", membresia)

    local_id = property(lambda self: self.membresia.local_id)
    rol = property(lambda self: self.membresia.rol)

    def __getattr__(self, nombre):
        return getattr(self.usuario, nombre)

    def __setattr__(self, nombre, valor):
        setattr(self.usuario, nombre, valor)


def membresias_activas(db, usuario_id):
    return db.scalars(select(Membresia).where(Membresia.usuario_id == usuario_id, Membresia.activa)
                      .order_by(Membresia.id)).all()


def membresia_en(db, usuario_id, local_id, solo_activa=True):
    q = select(Membresia).where(Membresia.usuario_id == usuario_id, Membresia.local_id == local_id)
    m = db.scalars(q).first()
    return m if m and (m.activa or not solo_activa) else None


def personas_del_local(db, local_id):
    """Accesos de las personas con membresía activa en el local."""
    filas = db.execute(select(Usuario, Membresia).join(Membresia, Membresia.usuario_id == Usuario.id)
                       .where(Membresia.local_id == local_id, Membresia.activa).order_by(Membresia.id)).all()
    return [Acceso(u, m) for u, m in filas]


def rol_texto(db, usuario_id, local_id):
    m = membresia_en(db, usuario_id, local_id, solo_activa=False)
    return ROLES_TXT[m.rol] if m else "Sin acceso al local"


# Bitácora encadenada

def _hash_evento(prev, n, ts, tipo, texto, actor):
    return sha("|".join([prev, str(n), str(ts), tipo, texto, actor]))


def actor_usuario(usuario):
    return f"usuario:{usuario.id}"


def registrar(db, tipo, texto, actor, ts, local_id=None):
    if local_id is None and actor.startswith("usuario:"):       # sin local explícito: el de su primera membresía
        activas = membresias_activas(db, int(actor.split(":")[1]))
        local_id = activas[0].local_id if activas else None
    ult = db.scalars(select(Evento).order_by(Evento.n.desc()).limit(1)).first()
    prev = ult.hash if ult else GENESIS
    n = (ult.n if ult else 0) + 1
    db.add(Evento(n=n, ts=ts, tipo=tipo, texto=texto, actor=actor, local_id=local_id, prev_hash=prev,
                  hash=_hash_evento(prev, n, ts, tipo, texto, actor)))
    db.flush()


def verificar_bitacora(db):
    """Recalcula toda la cadena. Devuelve cuántos registros hay y en cuál se rompe, si se rompe."""
    prev, esperado, total = GENESIS, 1, 0
    for e in db.scalars(select(Evento).order_by(Evento.n)):
        total += 1
        if e.n != esperado or e.prev_hash != prev or e.hash != _hash_evento(prev, e.n, e.ts, e.tipo, e.texto, e.actor):
            return {"integra": False, "registros": total, "roto_en": e.n}
        prev, esperado = e.hash, esperado + 1
    return {"integra": True, "registros": total, "roto_en": None}


# Ingesta

def _insert_ignorar(db, tabla):
    d = db.get_bind().dialect.name
    ins = postgresql.insert if d == "postgresql" else sqlite.insert
    return ins(tabla).on_conflict_do_nothing(index_elements=["nodo_id", "seq"])


def ingerir(db, nodo, lecturas, ahora):
    """Guarda las lecturas nuevas. Una lectura repetida (mismo nodo y seq) se ignora. Devuelve (aceptadas, duplicadas)."""
    nodo.ultimo_contacto = ahora
    por_seq = {lectura["seq"]: lectura for lectura in lecturas}
    seqs = list(por_seq)
    existentes = set()
    for i in range(0, len(seqs), 500):
        existentes.update(db.scalars(select(Lectura.seq).where(Lectura.nodo_id == nodo.id,
                                                              Lectura.seq.in_(seqs[i:i + 500]))))
    nuevas = [lectura for seq, lectura in por_seq.items() if seq not in existentes]
    if nuevas:
        db.execute(_insert_ignorar(db, Lectura.__table__),
                   [{"nodo_id": nodo.id, "seq": lectura["seq"], "ts": lectura["ts"], "temp": lectura["temp_c"]}
                    for lectura in nuevas])
        acum = defaultdict(lambda: [0.0, 0])
        for lectura in nuevas:
            a = acum[lectura["ts"] // 3600]
            a[0] += lectura["temp_c"]
            a[1] += 1
        for hora, (suma, n) in acum.items():
            fila = db.get(MediaHoraria, (nodo.equipo_id, hora))
            if fila:
                fila.suma += suma
                fila.n += n
            else:
                db.add(MediaHoraria(equipo_id=nodo.equipo_id, hora=hora, suma=suma, n=n))
        mx = max(lectura["ts"] for lectura in nuevas)
        if nodo.ultima_ts is None or mx > nodo.ultima_ts:
            nodo.ultima_ts = mx
    db.flush()
    return len(nuevas), len(lecturas) - len(nuevas)


# Notificaciones

def minuto_local(cfg, ts):
    """Minutos desde la medianoche en la zona del local."""
    t = datetime.fromtimestamp(ts, ZoneInfo(cfg.zona))
    return t.hour * 60 + t.minute


def de_turno(membresia, minuto):
    """Si el encargado está en su horario a ese minuto del día. Un horario con desde > hasta cruza la medianoche."""
    desde, hasta = membresia.horario_desde, membresia.horario_hasta
    if desde is None or hasta is None:
        return False
    return desde <= minuto < hasta if desde < hasta else minuto >= desde or minuto < hasta


def hhmm(minutos):
    return None if minutos is None else f"{minutos // 60:02d}:{minutos % 60:02d}"


def _destinatarios(db, cfg, equipo, ts, escalamiento):
    """El aviso inicial va a los encargados que están en su horario (o al dueño si no hay ninguno). El
    escalamiento va a los demás encargados al crearse la alerta y al dueño.
    Para escalar, ts debe ser la creación de la alerta, aunque cambie el turno durante la espera."""
    usuarios = personas_del_local(db, equipo.local_id)
    minuto = minuto_local(cfg, ts)
    if escalamiento:
        elegidos = [u for u in usuarios if (u.rol == "encargado" and not de_turno(u.membresia, minuto)) or u.rol == "dueno"]
    else:
        elegidos = [u for u in usuarios if u.rol == "encargado" and de_turno(u.membresia, minuto)]
        if not elegidos:
            elegidos = [u for u in usuarios if u.rol == "dueno"]
    return elegidos


def _envios(canales, personas):
    """Por qué canales se puede avisar a cada persona: (usuario, canal, destino)."""
    envios = []
    for u in personas:
        if "correo" in canales and u.correo and u.membresia.avisos_correo:    # falso si acogieron su oposición
            envios.append((u.id, "correo", u.correo))
        if u.telefono:
            if u.consent_wa and "whatsapp" in canales:
                envios.append((u.id, "whatsapp", u.telefono))
            if u.consent_sms and "sms" in canales:
                envios.append((u.id, "sms", u.telefono))
    return envios


def preparar_aviso(db, cfg, canales, alerta, equipo, tipo, ahora):
    """Calcula el texto y los destinatarios dentro de la transacción, sin hacer llamadas de red."""
    prefijo = f"ESCALADA, sin confirmar a los {cfg.escalamiento_min}min. " if tipo == "escalamiento" else ""
    texto = f"{prefijo}{TITULO[alerta.tipo]}. {alerta.mensaje} Confirme en el panel."
    if tipo == "persistencia":
        texto = f"PROBLEMA PERSISTENTE. {equipo.nombre} sigue sobre el límite después de la acción registrada. Revise el equipo y el panel."
    destinatarios = _destinatarios(db, cfg, equipo, alerta.creada if tipo == "escalamiento" else ahora, tipo == "escalamiento")
    if tipo == "persistencia":
        destinatarios = list({u.id: u for u in destinatarios + _destinatarios(db, cfg, equipo, ahora, True)}.values())
    envios = _envios(canales, destinatarios)
    if tipo == "inicial" and not envios:
        # El encargado de turno no tiene ningún canal activo: se avisa al dueño ya, sin esperar el escalamiento
        envios = _envios(canales, [u for u in personas_del_local(db, equipo.local_id) if u.rol == "dueno"])
    return {"alerta_id": alerta.id, "local_id": equipo.local_id, "tipo": tipo, "ahora": ahora,
            "texto": texto, "envios": envios}


def despachar_aviso(canales, aviso):
    """Envía por todos los canales activos en paralelo (hasta 2 intentos por canal), sin bloquear la base."""
    envios = aviso["envios"]
    texto = aviso["texto"]
    ahora = aviso["ahora"]

    def enviar(e):
        _, canal, destino = e
        t0 = time.perf_counter()
        for _ in range(2):
            try:
                canales[canal].enviar(destino, texto, ahora)
                return "ok", int((time.perf_counter() - t0) * 1000)
            except Exception:
                pass
        return "error", int((time.perf_counter() - t0) * 1000)

    if not envios:
        return []
    with ThreadPoolExecutor(max_workers=len(envios)) as ex:
        return list(ex.map(enviar, envios))


def _tipo_evento_aviso(tipo):
    return {"persistencia": "Persistencia", "inicial": "Notificación"}.get(tipo, "Escalamiento")


def registrar_resultados_aviso(db, aviso, resultados):
    """Guarda cada intento en Notificacion y deja el resumen en la bitácora encadenada."""
    envios = aviso["envios"]
    alerta_id = aviso["alerta_id"]
    tipo = aviso["tipo"]
    ahora = aviso["ahora"]
    for (uid, canal, _), (estado, ms) in zip(envios, resultados):
        db.add(Notificacion(alerta_id=alerta_id, usuario_id=uid, canal=canal, tipo=tipo, ts=ahora,
                            estado=estado, latencia_ms=ms))
    ok = sorted({e[1] for e, r in zip(envios, resultados) if r[0] == "ok"})
    if not envios:
        resumen = "Sin destinatarios con canal activo"
    elif not ok:
        resumen = "Falló el envío por todos los canales"
    else:
        nombres = {"whatsapp": "WhatsApp", "sms": "SMS", "correo": "correo"}
        resumen = "Enviada por " + " y ".join(nombres[c] for c in ok)
    registrar(db, _tipo_evento_aviso(tipo), f"Alerta {alerta_id}. {resumen}", "Sistema", ahora, aviso["local_id"])


class ColaAvisos:
    """Envía avisos en hilos aparte para que la ingesta no espere a WhatsApp, SMS ni SMTP (T-P4)."""

    def __init__(self, canales, escribir, workers=4):
        self.canales, self.escribir, self._workers = canales, escribir, workers
        self._lock = threading.RLock()
        self._pool = None
        self._pendientes = set()
        self._detenido = False

    def encolar(self, aviso):
        self._enviar(self._ejecutar, aviso)

    def encolar_correo(self, destino, texto, ahora):
        """Correo suelto, fuera de las alertas (por ejemplo, el estado de una solicitud de derechos)."""
        if "correo" in self.canales:
            self._enviar(self._correo, destino, texto, ahora)

    def _enviar(self, funcion, *args):
        with self._lock:
            if self._detenido:
                return
            if self._pool is None:
                self._pool = ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="nevvera-avisos")
            fut = self._pool.submit(funcion, *args)
            self._pendientes.add(fut)
            fut.add_done_callback(self._finalizar)

    def _correo(self, destino, texto, ahora):
        try:
            self.canales["correo"].enviar(destino, texto, ahora)
        except Exception as e:          # sin el destino en el registro: es un dato personal
            print("correo:", type(e).__name__)

    def _finalizar(self, fut):
        with self._lock:
            self._pendientes.discard(fut)

    def _ejecutar(self, aviso):
        try:
            resultados = despachar_aviso(self.canales, aviso)
            with self.escribir() as db:
                registrar_resultados_aviso(db, aviso, resultados)
        except Exception as e:
            print("aviso:", e)
            try:
                with self.escribir() as db:
                    registrar(db, _tipo_evento_aviso(aviso["tipo"]),
                              f"Alerta {aviso['alerta_id']}. Error al enviar aviso en segundo plano: {e}",
                              "Sistema", aviso["ahora"], aviso["local_id"])
            except Exception as e2:
                print("aviso bitácora:", e2)

    def esperar(self, timeout=10.0):
        """Espera a que terminen todos los avisos encolados y queden guardados en la base."""
        limite = time.monotonic() + timeout
        while True:
            with self._lock:
                pendientes = list(self._pendientes)
            if not pendientes:
                return True
            restante = limite - time.monotonic()
            if restante <= 0 or wait(pendientes, timeout=restante)[1]:
                return False

    def detener(self, timeout=10.0):
        """Drena los avisos pendientes y cierra el pool de hilos."""
        self.esperar(timeout=timeout)
        with self._lock:
            self._detenido = True
            pool, self._pool = self._pool, None
        if pool:
            pool.shutdown(wait=True)


def notificar(db, cfg, canales, alerta, equipo, tipo, ahora):
    """Envía por los canales activos (correo, WhatsApp, SMS) al mismo tiempo. WhatsApp y SMS solo si la persona dio su consentimiento.

    Si la sesión registra `avisos_pendientes` en `db.info`, el envío se difiere a segundo plano tras el commit (T-P4).
    """
    aviso = preparar_aviso(db, cfg, canales, alerta, equipo, tipo, ahora)
    pendientes = db.info.get("avisos_pendientes")
    if pendientes is not None and aviso["envios"]:
        pendientes.append(aviso)
        return
    resultados = despachar_aviso(canales, aviso)
    registrar_resultados_aviso(db, aviso, resultados)


def reenviar_pendientes(db, cfg, canales, ahora):
    """Al arrancar, reenvía el aviso inicial de alertas abiertas que quedaron sin ninguna Notificacion (T-P4)."""
    con_aviso = select(Notificacion.id).where(Notificacion.alerta_id == Alerta.id).exists()
    huerfanas = db.scalars(
        select(Alerta).where(Alerta.estado == "abierta", Alerta.recibida_ts.is_(None), ~con_aviso).order_by(Alerta.id)
    ).all()
    reenviadas = []
    for a in huerfanas:
        eq = db.get(Equipo, a.equipo_id)
        if not eq or not vigilado(eq):
            continue
        if not preparar_aviso(db, cfg, canales, a, eq, "inicial", ahora)["envios"]:
            continue
        notificar(db, cfg, canales, a, eq, "inicial", ahora)
        reenviadas.append(a.id)
    return reenviadas


# Alertas

def _abierta(db, equipo_id, tipo):
    return db.scalars(select(Alerta).where(Alerta.equipo_id == equipo_id, Alerta.tipo == tipo,
                                           Alerta.estado == "abierta")).first()


def _hay_alerta_desde(db, equipo_id, tipo, desde):
    return db.scalars(select(Alerta).where(Alerta.equipo_id == equipo_id, Alerta.tipo == tipo,
                                           Alerta.creada >= desde)).first()


def _crear_alerta(db, cfg, canales, equipo, tipo, mensaje, ahora):
    a = Alerta(equipo_id=equipo.id, tipo=tipo, creada=ahora, mensaje=mensaje)
    db.add(a)
    db.flush()
    registrar(db, "Alerta", f"Alerta {a.id}. {TITULO[tipo]} en {equipo.nombre}. {mensaje}", "Sistema", ahora, equipo.local_id)
    notificar(db, cfg, canales, a, equipo, "inicial", ahora)
    return a


def reciente(cfg, ts, ahora):
    """La lectura está dentro del plazo de vigencia. Acepta el adelanto de reloj que también acepta la API,
    así un nodo con el reloj unos segundos adelantado sigue alertando (defecto D7)."""
    return ts is not None and -cfg.desfase_max_s <= ahora - ts < cfg.vigencia_lectura_min * 60


def cerrar_silencio_recuperado(db, cfg, nodo, ahora):
    """Cierra solo el silencio recuperado con contacto y lecturas recientes.

    La descarga de historial viejo no basta. No registra una acción humana ni
    modifica las alertas de temperatura del mismo equipo.
    """
    if nodo.ultimo_contacto is None or nodo.ultima_ts is None:
        return
    if not (0 <= ahora - nodo.ultimo_contacto < cfg.silencio_min * 60 and reciente(cfg, nodo.ultima_ts, ahora)):
        return
    alerta = _abierta(db, nodo.equipo_id, "sin_datos")
    if not alerta or nodo.ultima_ts <= alerta.creada or nodo.ultimo_contacto <= alerta.creada:
        return
    alerta.estado = "recuperada"
    alerta.confirmada_ts = ahora
    alerta.causa = "Conexión restablecida (cierre automático)"
    alerta.rol_conf = "sistema"
    equipo = db.get(Equipo, nodo.equipo_id)
    registrar(db, "Recuperación", f"Alerta {alerta.id} cerrada automáticamente. "
              f"{equipo.nombre} volvió a enviar lecturas recientes.", "Sistema", ahora, equipo.local_id)


def medias_cerradas(db, cfg, equipo_id, ahora):
    """Medias horarias de las horas ya cerradas con suficientes lecturas, en orden."""
    filas = db.execute(select(MediaHoraria.hora, MediaHoraria.suma, MediaHoraria.n)
                       .where(MediaHoraria.equipo_id == equipo_id, MediaHoraria.hora < ahora // 3600,
                              MediaHoraria.n >= cfg.min_lecturas_hora).order_by(MediaHoraria.hora)).all()
    return [f[0] for f in filas], [f[1] / f[2] for f in filas]


def inicio_cusum(db, equipo):
    """Hora desde la que suma el CUSUM. Las horas de una excursión ya resuelta no cuentan como deriva:
    sin esto la suma quedaba días sobre h y avisaba una deriva que no existía (defecto D12)."""
    fin = db.scalar(select(func.max(Alerta.resuelta_ts)).where(
        Alerta.equipo_id == equipo.id, Alerta.tipo == "excursion", Alerta.resuelta_ts.is_not(None)))
    return max(equipo.cusum_desde or 0, fin // 3600 + 1 if fin else 0)


def cusum_equipo(db, cfg, equipo, ahora):
    """Medias horarias del equipo y su CUSUM, contando solo desde el último reinicio de la suma."""
    horas, medias = medias_cerradas(db, cfg, equipo.id, ahora)
    inicio = inicio_cusum(db, equipo)
    desde = next((i for i, hh in enumerate(horas) if hh >= inicio), len(horas))
    return horas, medias, deteccion.cusum_serie(medias, cfg.base_horas, cfg.k, cfg.h, desde,
                                                cfg.pendiente_min, cfg.ventana_pendiente)


def ventana_ritmo(res):
    """Horas a usar para medir el ritmo de subida: desde el inicio de la deriva si hay alarma, si no las últimas 12."""
    return deteccion.ventana_deriva(res["S"]) if res and res["alarma"] else 12


def minutos_recuperacion(cfg, equipo):
    """Tiempo continuo bajo el límite para dar por resuelta una excursión: el mismo que la tolerancia del equipo, con
    `recuperacion_min` como máximo. Así un equipo que alerta al minuto también se resuelve al minuto, y uno con 15 min
    de tolerancia sigue esperando 5."""
    return min(cfg.recuperacion_min, max(1, equipo.tolerancia_min))


def silencio_ts(db, equipo):
    """Hora en que alguien confirmó en el panel la recepción de la excursión abierta del equipo, o None.
    La placa solo calla su buzzer si su propia excursión ya estaba en curso a esa hora (AlarmaLocal::aplicar_silencio):
    si la temperatura volvió al rango y subió de nuevo después, es otra excursión y suena, aunque la alerta anterior
    siga abierta aquí. Sin internet la placa no recibe nada y el buzzer sigue sonando."""
    return db.scalars(select(Alerta.recibida_ts).where(
        Alerta.equipo_id == equipo.id, Alerta.tipo == "excursion", Alerta.estado == "abierta",
        Alerta.recibida_ts.is_not(None)).order_by(Alerta.id.desc())).first()


def seguir_excursion(db, cfg, canales, nodo, ahora):
    """Acción y resolución son eventos distintos; solo datos continuos prueban recuperación."""
    if nodo.ultima_ts is None or nodo.ultimo_contacto is None or not (
            reciente(cfg, nodo.ultima_ts, ahora)
            and 0 <= ahora - nodo.ultimo_contacto < cfg.silencio_min * 60):
        return
    eq = db.get(Equipo, nodo.equipo_id)
    ultima = db.execute(select(Lectura.ts, Lectura.temp).where(Lectura.nodo_id == nodo.id,
                       Lectura.ts <= ahora + cfg.desfase_max_s).order_by(Lectura.ts.desc()).limit(1)).first()
    if not ultima:
        return
    a = _abierta(db, eq.id, "excursion")
    if not a and ultima.temp > eq.limite_c:
        # Compatibilidad: la versión anterior cerraba al registrar la acción.
        anterior = db.scalars(select(Alerta).where(Alerta.equipo_id == eq.id,
            Alerta.tipo == "excursion").order_by(Alerta.id.desc()).limit(1)).first()
        if anterior and anterior.estado == "confirmada" and anterior.accion_ts is None:
            bajo = db.execute(select(Lectura.ts).where(Lectura.nodo_id == nodo.id,
                Lectura.ts >= anterior.creada, Lectura.ts <= ahora + cfg.desfase_max_s, Lectura.temp <= eq.limite_c).limit(1)).first()
            if not bajo:
                a = anterior
                a.estado, a.accion_ts = "abierta", a.confirmada_ts
                registrar(db, "Seguimiento", f"Alerta {a.id} reactivada: la acción registrada no recuperó la temperatura de {eq.nombre}.", "Sistema", ahora, eq.local_id)
    if not a:
        return
    if ultima.temp <= eq.limite_c:
        minutos = minutos_recuperacion(cfg, eq)
        ventana = minutos * 60
        filas = db.execute(select(Lectura.ts, Lectura.temp).where(Lectura.nodo_id == nodo.id,
            Lectura.ts >= max(a.creada, ultima.ts - ventana - 90), Lectura.ts <= ultima.ts)
            .order_by(Lectura.ts.desc())).all()
        desde = previa = ultima.ts
        for ts, temp in filas:
            if temp > eq.limite_c or previa - ts > 90:
                break
            desde = previa = ts
        if ultima.ts - desde >= ventana:
            a.estado, a.resuelta_ts = "resuelta", ahora
            registrar(db, "Recuperación", f"Alerta {a.id} resuelta: {eq.nombre} permaneció {minutos} min dentro del rango.", "Sistema", ahora, eq.local_id)
    elif a.accion_ts is not None and a.persistencia_ts is None and ahora - a.accion_ts >= cfg.persistencia_min * 60:
        a.persistencia_ts = ahora
        notificar(db, cfg, canales, a, eq, "persistencia", ahora)


def vigilado(equipo):
    return equipo.pausado_ts is None and equipo.baja_ts is None


def evaluar(db, cfg, canales, equipo, ahora):
    """Revisa un equipo después de recibir lecturas. Solo alerta con datos recientes, no con historial."""
    if not vigilado(equipo):
        return []
    nodo = db.scalars(select(Nodo).where(Nodo.equipo_id == equipo.id)).first()
    if nodo:
        cerrar_silencio_recuperado(db, cfg, nodo, ahora)
        seguir_excursion(db, cfg, canales, nodo, ahora)
        seguir_deriva(db, cfg, nodo, ahora)
    if not nodo or not reciente(cfg, nodo.ultima_ts, ahora):
        return []
    creadas = []
    # Lo que pasó durante una pausa no cuenta para la excursión.
    ult = [(r[0], r[1]) for r in db.execute(select(Lectura.ts, Lectura.temp).where(
        Lectura.nodo_id == nodo.id, Lectura.ts >= (equipo.vigilar_desde or 0))
        .order_by(Lectura.ts.desc()).limit(400)).all()]
    dur = deteccion.duracion_excursion(ult, equipo.limite_c)
    # Exige una lectura sobre el límite: con tolerancia 0, dur = 0 también vale para una lectura normal.
    if ult and ult[0][1] > equipo.limite_c and dur >= equipo.tolerancia_min * 60 \
            and not _abierta(db, equipo.id, "excursion") \
            and not _hay_alerta_desde(db, equipo.id, "excursion", ult[0][0] - dur):
        msg = f"{equipo.nombre} lleva {dur // 60}min sobre {fmt(equipo.limite_c, 0)}°C. Ahora marca {fmt(ult[0][1])}°C."
        creadas.append(_crear_alerta(db, cfg, canales, equipo, "excursion", msg, ahora))
    if ult and ult[0][1] <= equipo.limite_c and not _abierta(db, equipo.id, "deriva") \
            and not _abierta(db, equipo.id, "excursion"):          # la excursión ya está avisando
        horas, medias, res = cusum_equipo(db, cfg, equipo, ahora)
        if res and res["alarma"] and horas[-1] >= ahora // 3600 - 3:
            hl = deteccion.horas_al_limite(medias, equipo.limite_c, ventana_ritmo(res))
            ritmo = f"Al ritmo actual llegaría a {fmt(equipo.limite_c, 0)}°C en unas {round(hl)}h." if hl else \
                "La temperatura sube de forma sostenida."
            msg = f"{equipo.nombre} sube de forma sostenida. {ritmo} Revise el sello y la puerta hoy."
            creadas.append(_crear_alerta(db, cfg, canales, equipo, "deriva", msg, ahora))
    return creadas


def seguir_deriva(db, cfg, nodo, ahora):
    """No reinicia el detector al actuar. Exige tres horas completas de recuperación."""
    a = _abierta(db, nodo.equipo_id, "deriva")
    if not a or not reciente(cfg, nodo.ultima_ts, ahora):
        return
    eq = db.get(Equipo, nodo.equipo_id)
    ultima = db.scalars(select(Lectura).where(Lectura.nodo_id == nodo.id, Lectura.ts == nodo.ultima_ts)).first()
    if ultima is None or ultima.temp > eq.limite_c:
        return
    hs, medias, res = cusum_equipo(db, cfg, eq, ahora)
    esperadas = list(range(ahora // 3600 - 3, ahora // 3600))
    if (res and hs[-3:] == esperadas and hs[-3] * 3600 >= a.creada
            and all(s < cfg.h for s in res["S"][-3:])
            and all(m <= min(eq.limite_c, res["mu"] + res["sd"]) for m in medias[-3:])):
        a.estado, a.resuelta_ts = "resuelta", ahora
        registrar(db, "Recuperación", f"Alerta {a.id} resuelta: {eq.nombre} recuperó su comportamiento habitual durante 3 horas completas.", "Sistema", ahora, eq.local_id)


def tick(db, cfg, canales, ahora):
    """Vigilante. Crea alertas por silencio de un nodo y escala las alertas sin confirmar."""
    nuevas = []
    for nodo in db.scalars(select(Nodo).where(Nodo.activo.is_(True))).all():
        eq = db.get(Equipo, nodo.equipo_id)
        if not vigilado(eq):
            continue
        cerrar_silencio_recuperado(db, cfg, nodo, ahora)
        seguir_excursion(db, cfg, canales, nodo, ahora)
        seguir_deriva(db, cfg, nodo, ahora)
        if nodo.ultimo_contacto is None:
            continue
        desde = max(nodo.ultimo_contacto, eq.vigilar_desde or 0)      # al reanudar se espera de nuevo el plazo completo
        if ahora - desde < cfg.silencio_min * 60:
            continue
        if not _abierta(db, eq.id, "sin_datos") and not _hay_alerta_desde(db, eq.id, "sin_datos", desde):
            msg = f"{eq.nombre} no reporta hace {(ahora - nodo.ultimo_contacto) // 60}min. Puede ser un corte de luz o de WiFi."
            nuevas.append(_crear_alerta(db, cfg, canales, eq, "sin_datos", msg, ahora))
    for a in db.scalars(select(Alerta).where(Alerta.estado == "abierta",
                                             Alerta.recibida_ts.is_(None))).all():
        if ahora - (a.ultimo_aviso_ts or a.escalada_ts or a.creada) >= cfg.escalamiento_min * 60:
            a.escalada_ts = a.escalada_ts or ahora
            a.ultimo_aviso_ts = ahora
            notificar(db, cfg, canales, a, db.get(Equipo, a.equipo_id), "escalamiento", ahora)
    return nuevas


def abrir_alerta(db, alerta, usuario, ahora):
    if alerta.t_apertura is None:
        alerta.t_apertura = ahora
        registrar(db, "Panel", f"Alerta {alerta.id} abierta en el panel", actor_usuario(usuario), ahora, usuario.local_id)


def recibir(db, alerta, usuario, ahora):
    """Paso 1 de RF-7: la persona confirma que vio la alerta. Se detiene el escalamiento, pero la alerta
    sigue abierta mientras persista la condición. Repetirlo no cambia nada."""
    if alerta.estado != "abierta":
        raise ValueError("La alerta ya fue cerrada")
    if alerta.recibida_ts is not None:
        return
    alerta.recibida_ts, alerta.recibida_uid = ahora, usuario.id
    registrar(db, "Recepción", f"Alerta {alerta.id} recibida. Se detuvo el escalamiento",
              actor_usuario(usuario), ahora, usuario.local_id)


def confirmar(db, alerta, usuario, causa, acciones, ahora, nota=None):
    """Registra la acción; excursión y deriva esperan recuperación medida para cerrarse."""
    if alerta.estado != "abierta" or alerta.accion_ts is not None:
        raise ValueError("La alerta ya fue confirmada")
    if causa not in CAUSAS:
        raise ValueError("La causa no está en el catálogo")
    if not acciones or any(a not in ACCIONES for a in acciones):
        raise ValueError("Las acciones no están en el catálogo")
    nota = (nota or "").strip() or None
    if nota and len(nota) > 140:
        raise ValueError("La nota no puede pasar de 140 caracteres")
    if alerta.recibida_ts is None:                 # registrar la acción implica que se vio la alerta
        alerta.recibida_ts, alerta.recibida_uid = ahora, usuario.id
    alerta.estado = "abierta" if alerta.tipo in ("excursion", "deriva") else "confirmada"
    alerta.accion_ts = ahora
    if alerta.tipo not in ("excursion", "deriva"):
        alerta.resuelta_ts = ahora
    alerta.confirmada_ts = ahora
    alerta.causa = causa
    alerta.acciones = json.dumps(acciones, ensure_ascii=False)
    alerta.nota = nota
    alerta.rol_conf = usuario.rol
    if alerta.t_apertura is not None:
        alerta.t_conf_s = max(0, ahora - alerta.t_apertura)
    tiempo = f"en {alerta.t_conf_s}s" if alerta.t_conf_s is not None else "sin abrir el panel"
    registrar(db, "Acción", f"Alerta {alerta.id} confirmada {tiempo}. Causa: {causa.lower()}. "
                            f"Acciones: {', '.join(a.lower() for a in acciones)}" + (f". Nota: {nota}" if nota else ""),
              actor_usuario(usuario), ahora, usuario.local_id)


# Pausa y baja de equipos

def _cerrar_alertas(db, equipo, motivo, ahora):
    """Cierra las alertas abiertas sin decir que el equipo se recuperó. Conserva la acción si ya se registró."""
    for a in db.scalars(select(Alerta).where(Alerta.equipo_id == equipo.id, Alerta.estado == "abierta")
                        .order_by(Alerta.id)).all():
        a.estado, a.resuelta_ts = "cerrada", ahora
        a.causa = a.causa or motivo
        registrar(db, "Cierre", f"Alerta {a.id} cerrada sin verificar recuperación. {motivo}: {equipo.nombre}.",
                  "Sistema", ahora, equipo.local_id)


def tiene_alerta_abierta(db, equipo):
    return db.scalars(select(Alerta.id).where(Alerta.equipo_id == equipo.id, Alerta.estado == "abierta")).first() is not None


def pausar(db, equipo, usuario, ahora):
    """Deja de vigilar el equipo (RF-3). Sus lecturas se siguen guardando. Repetirlo no cambia nada."""
    if equipo.pausado_ts is not None:
        return
    equipo.pausado_ts = ahora
    registrar(db, "Configuración", f"Equipo {equipo.id} pausado: {equipo.nombre}", actor_usuario(usuario), ahora, equipo.local_id)
    _cerrar_alertas(db, equipo, "Equipo pausado", ahora)


def reanudar(db, equipo, usuario, ahora):
    """Vuelve a vigilar desde ahora: lo que pasó durante la pausa no genera alertas."""
    if equipo.pausado_ts is None:
        return
    equipo.pausado_ts, equipo.vigilar_desde = None, ahora
    equipo.cusum_desde = ahora // 3600 + 1
    registrar(db, "Configuración", f"Equipo {equipo.id} reanudado: {equipo.nombre}", actor_usuario(usuario), ahora, equipo.local_id)


def dar_de_baja(db, equipo, usuario, ahora):
    """Saca el equipo del panel e invalida el token de su nodo. La historia queda para los reportes."""
    equipo.baja_ts = ahora
    for nodo in db.scalars(select(Nodo).where(Nodo.equipo_id == equipo.id)).all():
        nodo.activo = False
    registrar(db, "Configuración", f"Equipo {equipo.id} eliminado: {equipo.nombre}", actor_usuario(usuario), ahora, equipo.local_id)
    _cerrar_alertas(db, equipo, "Equipo eliminado", ahora)


def rotar_token_nodo(db, equipo, usuario, ahora):
    """Invalida el token actual del nodo del equipo y genera uno nuevo que se entrega una sola vez (T-P3)."""
    nodo = db.scalars(select(Nodo).where(Nodo.equipo_id == equipo.id, Nodo.activo.is_(True))).first()
    if not nodo:
        raise ValueError("El equipo no tiene un nodo activo")
    token = secrets.token_urlsafe(32)
    nodo.token_hash = sha(token)
    registrar(db, "Configuración", f"Token del nodo rotado para el equipo {equipo.id}: {equipo.nombre}",
              actor_usuario(usuario), ahora, equipo.local_id)
    return token


# Consultas para el panel

def alerta_dict(a, equipo, cfg, ahora):
    return {"id": a.id, "equipo_id": a.equipo_id, "equipo": equipo.nombre, "tipo": a.tipo, "estado": a.estado,
            "titulo": TITULO[a.tipo], "mensaje": a.mensaje, "creada": a.creada, "escalada": a.escalada_ts is not None,
            "t_apertura": a.t_apertura, "confirmada_ts": a.confirmada_ts, "t_conf_s": a.t_conf_s, "causa": a.causa,
            "accion_ts": a.accion_ts, "resuelta_ts": a.resuelta_ts, "persistencia_ts": a.persistencia_ts,
            "recuperacion_min": minutos_recuperacion(cfg, equipo),
            "recuperacion_texto": "3 horas completas con tendencia normal" if a.tipo == "deriva" else f"{minutos_recuperacion(cfg, equipo)} min estables dentro del rango",
            "acciones": json.loads(a.acciones) if a.acciones else [], "nota": a.nota, "recibida_ts": a.recibida_ts,
            "restante_s": max(0, cfg.escalamiento_min * 60 - (ahora - a.creada))
            if a.estado == "abierta" and a.recibida_ts is None else 0}


def alerta_detalle(db, cfg, a, ahora):
    """La alerta con a quién se avisó (por qué canal y a qué hora) y a quién se avisará si nadie la recibe."""
    eq = db.get(Equipo, a.equipo_id)
    d = alerta_dict(a, eq, cfg, ahora)
    avisos = {}
    for n, u in db.execute(select(Notificacion, Usuario).join(Usuario, Notificacion.usuario_id == Usuario.id)
                           .where(Notificacion.alerta_id == a.id).order_by(Notificacion.id)).all():
        e = avisos.setdefault((n.tipo, u.id), {"tipo": n.tipo, "nombre": u.nombre, "rol": rol_texto(db, u.id, eq.local_id),
                                               "ts": n.ts, "canales": [], "fallidos": []})
        (e["canales"] if n.estado == "ok" else e["fallidos"]).append(n.canal)
    d["avisos"] = list(avisos.values())
    d["escala_ts"] = a.creada + cfg.escalamiento_min * 60
    pendiente = a.estado == "abierta" and a.recibida_ts is None and a.escalada_ts is None
    d["escala_a"] = [u.nombre for u in _destinatarios(db, cfg, eq, a.creada, True)] if pendiente else []
    u = db.get(Usuario, a.recibida_uid) if a.recibida_uid else None
    d["recibida_por"] = f"{u.nombre} ({rol_texto(db, u.id, eq.local_id)})" if u else None
    return d


def lecturas_recientes(db, equipo, ahora, minutos):
    """Lecturas crudas de los últimos `minutos`, de la más vieja a la más nueva, como pares [ts, temp]."""
    nodo = db.scalars(select(Nodo).where(Nodo.equipo_id == equipo.id)).first()
    desde = ahora - minutos * 60
    filas = db.execute(select(Lectura.ts, Lectura.temp).where(Lectura.nodo_id == nodo.id, Lectura.ts >= desde,
                                                              Lectura.ts <= ahora).order_by(Lectura.ts)).all() if nodo else []
    return {"equipo": equipo.nombre, "limite_c": equipo.limite_c, "desde": desde, "hasta": ahora,
            "lecturas": [[ts, temp] for ts, temp in filas]}


def estado_equipos(db, cfg, local_id, ahora):
    salida = []
    for eq in db.scalars(select(Equipo).where(Equipo.local_id == local_id, Equipo.baja_ts.is_(None))
                         .order_by(Equipo.id)).all():
        nodo = db.scalars(select(Nodo).where(Nodo.equipo_id == eq.id)).first()
        ult = db.execute(select(Lectura.ts, Lectura.temp).where(Lectura.nodo_id == nodo.id)
                         .order_by(Lectura.ts.desc()).limit(1)).first() if nodo else None
        abiertas = db.scalars(select(Alerta).where(Alerta.equipo_id == eq.id, Alerta.estado == "abierta")).all()
        tipos = {a.tipo: a for a in abiertas}
        estado, alerta = "normal", None
        for t in ("excursion", "sin_datos", "deriva"):
            if t in tipos:
                estado, alerta = t, tipos[t]
                break
        hace = ahora - nodo.ultima_ts if nodo and nodo.ultima_ts else None
        contacto = ahora - nodo.ultimo_contacto if nodo and nodo.ultimo_contacto else None
        sobre_desde = None
        if ult and ult[1] > eq.limite_c and vigilado(eq) and ult[0] >= (eq.vigilar_desde or 0):
            # desde cuándo está sobre el límite sin bajar
            rec = db.execute(select(Lectura.ts, Lectura.temp).where(Lectura.nodo_id == nodo.id,
                                                                    Lectura.ts >= (eq.vigilar_desde or 0))
                             .order_by(Lectura.ts.desc()).limit(400)).all()
            sobre_desde = ult[0] - deteccion.duracion_excursion([(r[0], r[1]) for r in rec], eq.limite_c)
        pend_dia = None
        if estado == "deriva":                        # ritmo de subida, solo cuando hay deriva
            _, medias, res = cusum_equipo(db, cfg, eq, ahora)
            p = deteccion.pendiente(medias, ventana_ritmo(res))
            pend_dia = round(p * 24, 2) if p is not None else None
        salida.append({"id": eq.id, "nombre": eq.nombre, "limite_c": eq.limite_c, "tolerancia_min": eq.tolerancia_min,
                       "temp": ult[1] if ult else None, "ts": ult[0] if ult else None, "estado": estado,
                       "alerta_id": alerta.id if alerta else None, "accion_ts": alerta.accion_ts if alerta else None, "ultima_hace_s": hace,
                       "tipo": eq.tipo, "pausado": eq.pausado_ts is not None,
                       "lectura_vigente": hace is not None and 0 <= hace < cfg.vigencia_lectura_min * 60,
                       "vigencia_s": cfg.vigencia_lectura_min * 60,
                       "reportando": contacto is not None and 0 <= contacto < cfg.silencio_min * 60,
                       "sobre_desde": sobre_desde, "pendiente_c_dia": pend_dia})
    return salida


def serie_equipo(db, cfg, equipo, ahora, horas=24):
    hs, medias, res = cusum_equipo(db, cfg, equipo, ahora)
    puntos = []
    for i in range(max(0, len(hs) - horas), len(hs)):
        puntos.append({"hora": hs[i] * 3600, "media": round(medias[i], 3),
                       "S": round(res["S"][i], 3) if res else None})
    hl = deteccion.horas_al_limite(medias, equipo.limite_c, ventana_ritmo(res)) if medias else None
    return {"equipo": equipo.nombre, "limite_c": equipo.limite_c, "k": cfg.k, "h": cfg.h, "puntos": puntos,
            "linea_base_lista": res is not None, "horas_base": cfg.base_horas, "horas_disponibles": len(hs),
            "mu": round(res["mu"], 3) if res else None, "sd": round(res["sd"], 3) if res else None,
            "alarma": bool(res and res["alarma"]), "horas_al_limite": round(hl, 1) if hl else None}


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


MAX_DIAS_REPORTE = 366


def reporte_csv(db, cfg, local_id, ahora, horas=24, desde=None, hasta=None):
    """Reporte para fiscalización. La última línea es el SHA-256 de todo lo anterior.
    Período: las últimas `horas` horas completas, o [desde, hasta) en segundos UTC si se indican."""
    filas = [["hora_utc", "equipo", "temperatura_media_C", "lecturas"]]
    if desde is None:
        h0, h1 = ahora // 3600 - horas, ahora // 3600
        a0, a1 = ahora - horas * 3600, ahora + 1      # alertas hasta el momento de emitir, para no ocultar la última
    else:
        h0, h1, a0, a1 = desde // 3600, hasta // 3600, desde, hasta
    equipos = db.scalars(select(Equipo).where(Equipo.local_id == local_id).order_by(Equipo.id)).all()
    for eq in equipos:
        for m in db.scalars(select(MediaHoraria).where(MediaHoraria.equipo_id == eq.id,
                                                      MediaHoraria.hora >= h0, MediaHoraria.hora < h1)
                            .order_by(MediaHoraria.hora)):
            filas.append([_iso(m.hora * 3600), eq.nombre, f"{m.suma / m.n:.2f}", m.n])
    filas.append(["alerta", "equipo", "tipo", "creada_utc", "confirmada_utc", "t_conf_s", "causa", "acciones"])
    for a in db.scalars(select(Alerta).where(Alerta.creada >= a0, Alerta.creada < a1).order_by(Alerta.id)):
        eq = db.get(Equipo, a.equipo_id)
        if eq.local_id != local_id:
            continue
        acc = " / ".join(json.loads(a.acciones)) if a.acciones else ""
        cierre = a.resuelta_ts or (a.confirmada_ts if a.estado != "abierta" else None)
        filas.append([a.id, eq.nombre, a.tipo, _iso(a.creada), _iso(cierre) if cierre else '',
                      a.t_conf_s if a.t_conf_s is not None else '', a.causa or '', acc])
    salida = io.StringIO(newline='')
    csv.writer(salida, lineterminator='\n').writerows(filas)
    cuerpo = salida.getvalue().removesuffix('\n')
    return cuerpo + "\nsha256," + sha(cuerpo) + "\n"


def registrar_reporte(db, usuario, local_id, texto, ahora, horas=24, desde=None, hasta=None):
    """Guarda el SHA-256 de un reporte ya generado, para que la verificación lo compare con lo emitido.
    Va aparte de reporte_csv para que el CSV se arme sin tomar el candado de escritura.
    Un reporte idéntico a uno ya emitido (mismo local y mismo hash) no se vuelve a registrar."""
    codigo = texto.rstrip("\n").rsplit(",", 1)[1]
    if desde is None:
        desde, hasta = ahora - horas * 3600, ahora     # el período de las alertas; las temperaturas, en horas completas
    previo = db.scalars(select(ReporteEmitido).where(ReporteEmitido.local_id == local_id,
                                                     ReporteEmitido.hash == codigo)).first()
    if previo:
        return previo
    r = ReporteEmitido(local_id=local_id, usuario_id=usuario.id, desde=desde, hasta=hasta, hash=codigo, ts=ahora)
    db.add(r)
    db.flush()
    registrar(db, "Reporte", f"Reporte N.º {r.id} emitido ({_iso(desde)} a {_iso(hasta)} UTC), SHA-256 {codigo[:12]}…",
              actor_usuario(usuario), ahora, local_id)
    return r


# Datos personales (Ley 21.719) y retención

def cambiar_consentimiento(db, usuario, otorgado, ahora, canal="whatsapp"):
    """Cambia el consentimiento y deja el cambio en el historial y en la bitácora."""
    campos = {"whatsapp": ("consent_wa", "WhatsApp"), "sms": ("consent_sms", "SMS")}
    if canal not in campos:
        raise ValueError("Canal de consentimiento no válido")
    atributo, nombre = campos[canal]
    setattr(usuario, atributo, otorgado)
    db.add(Consentimiento(usuario_id=usuario.id, canal=canal, otorgado=otorgado, ts=ahora))
    registrar(db, "Consentimiento", f"Consentimiento de {nombre} " + ("otorgado" if otorgado else "retirado"),
              actor_usuario(usuario), ahora, usuario.local_id)


def retirar_consentimientos(db, persona, actor, ahora, local_id, motivo, canales=("whatsapp", "sms")):
    """Retira los consentimientos activos de esos canales, con su historial. Devuelve los canales retirados. Se usa al
    acoger una oposición y al borrar el teléfono: el consentimiento no puede pasar a un número que se cargue después."""
    retirados = []
    for canal, atributo, nombre in (("whatsapp", "consent_wa", "WhatsApp"), ("sms", "consent_sms", "SMS")):
        if canal in canales and getattr(persona, atributo):
            setattr(persona, atributo, False)
            db.add(Consentimiento(usuario_id=persona.id, canal=canal, otorgado=False, ts=ahora))
            registrar(db, "Consentimiento", f"Consentimiento de {nombre} retirado {motivo}", actor, ahora, local_id)
            retirados.append(nombre)
    return retirados


def revocar_membresia(db, membresia, actor, ahora):
    """Quita el acceso al local sin borrar a la persona: la membresía queda inactiva y se cierran sus sesiones ahí."""
    membresia.activa, membresia.hasta = False, ahora
    for sesion in db.scalars(select(SesionAcceso).where(SesionAcceso.usuario_id == membresia.usuario_id,
                                                        SesionAcceso.local_id == membresia.local_id)).all():
        db.delete(sesion)
    registrar(db, "Acceso", f"Acceso revocado a la persona N.º {membresia.usuario_id} ({ROLES_TXT[membresia.rol]})",
              actor, ahora, membresia.local_id)


def datos_propios(db, usuario):
    """Lo que Nevvera guarda de la persona. Solo lectura: no crea solicitudes ni registros en la bitácora."""
    return {
        "nombre": usuario.nombre, "rol": ROLES_TXT[usuario.rol], "correo": usuario.correo, "telefono": usuario.telefono,
        "membresias": [{"local_id": m.local_id, "local": db.get(Local, m.local_id).nombre, "rol": ROLES_TXT[m.rol],
                        "activa": m.activa,
                        "desde": m.desde, "hasta": m.hasta, "avisos_correo": m.avisos_correo} for m in
                       db.scalars(select(Membresia).where(Membresia.usuario_id == usuario.id).order_by(Membresia.id))],
        "consentimientos": [{"canal": c.canal, "otorgado": c.otorgado, "ts": c.ts} for c in
                            db.scalars(select(Consentimiento).where(Consentimiento.usuario_id == usuario.id).order_by(Consentimiento.id))],
        "solicitudes": [{"id": q.id, "tipo": q.tipo, "ts": q.ts, "estado": q.estado} for q in
                        db.scalars(select(SolicitudDerecho).where(SolicitudDerecho.usuario_id == usuario.id).order_by(SolicitudDerecho.id))]}


def retencion(db, cfg, ahora):
    """Borra las lecturas de más de 12 meses y las sesiones vencidas, y seudonimiza a quienes llevan más de
    `baja_dias` sin acceso a ningún local. La media horaria se conserva para los reportes."""
    n = db.execute(delete(Lectura).where(Lectura.ts < ahora - cfg.retencion_dias * 86400)).rowcount
    db.execute(delete(SesionAcceso).where(SesionAcceso.expira < ahora))
    if n:
        registrar(db, "Sistema", f"Retención: {n} lecturas de más de {cfg.retencion_dias} días resumidas en medias horarias",
                  "Sistema", ahora)
    for u in db.scalars(select(Usuario).where(Usuario.seudonimizado_ts.is_(None))).all():
        ms = db.scalars(select(Membresia).where(Membresia.usuario_id == u.id).order_by(Membresia.id)).all()
        if ms and not any(m.activa for m in ms) and max(m.hasta or 0 for m in ms) < ahora - cfg.baja_dias * 86400:
            seudonimizar(db, cfg, u, ms[-1].local_id, ahora)
    return n


def seudonimizar(db, cfg, usuario, local_id, ahora):
    """Quita lo que identifica a la persona y conserva su historial. Alertas, notificaciones y bitácora la citan
    por número (usuario:N), así que la cadena de hashes no cambia. El historial de consentimientos se conserva
    porque demuestra cuándo se otorgó y retiró (E1 §5.3)."""
    usuario.nombre = f"Persona retirada N.º {usuario.id}"
    usuario.correo = usuario.telefono = None
    usuario.consent_wa = usuario.consent_sms = False
    usuario.key_hash = sha(secrets.token_urlsafe(32))         # nadie conoce esta clave: la cuenta queda inutilizable
    usuario.totp_secret = usuario.totp_pending = usuario.totp_pending_ts = usuario.totp_ultimo = None
    usuario.seudonimizado_ts = ahora
    db.execute(delete(SesionAcceso).where(SesionAcceso.usuario_id == usuario.id))
    from .derechos import depurar_titular        # evita el import circular: derechos usa este módulo
    depurar_titular(db, usuario.id)
    registrar(db, "Datos personales", f"Persona N.º {usuario.id} seudonimizada a los {cfg.baja_dias} días de su baja",
              "Sistema", ahora, local_id)


def verificar_reporte(db, texto):
    """Comprueba que un reporte CSV no fue alterado: el SHA-256 debe coincidir con el contenido (ver
    nevvera/verificar_reporte.py) y además con un reporte que este servidor emitió. Si alguien cambia una cifra y
    recalcula el hash, el contenido coincide pero el servidor nunca emitió ese código."""
    from .verificar_reporte import verificar
    r = verificar(texto)
    if not r["integro"]:
        return {**r, "emitido": False}
    emitido = db.scalars(select(ReporteEmitido).where(ReporteEmitido.hash == r["esperado"])
                         .order_by(ReporteEmitido.id)).first()
    if not emitido:
        return {**r, "integro": False, "emitido": False,
                "motivo": "El código coincide con el contenido, pero este servidor no emitió ningún reporte con ese "
                          "código: el archivo pudo ser alterado y el código recalculado"}
    return {**r, "emitido": True, "reporte": {"n": emitido.id, "emitido_utc": _iso(emitido.ts),
                                              "desde_utc": _iso(emitido.desde), "hasta_utc": _iso(emitido.hasta)}}
