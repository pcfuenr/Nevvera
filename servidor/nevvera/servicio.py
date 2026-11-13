"""Lógica del MVP: ingesta idempotente, detección, alertas, escalamiento, confirmación, bitácora y reporte.

Todas las funciones reciben la sesión de base de datos y la hora `ahora` (segundos Unix UTC), así las
pruebas pueden simular horas y días sin esperar.
"""
import hashlib
import json
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite

from . import deteccion
from .modelos import Alerta, Equipo, Evento, Lectura, MediaHoraria, Nodo, Notificacion, Usuario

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


# Bitácora encadenada

def _hash_evento(prev, n, ts, tipo, texto, actor):
    return sha("|".join([prev, str(n), str(ts), tipo, texto, actor]))


def registrar(db, tipo, texto, actor, ts):
    ult = db.scalars(select(Evento).order_by(Evento.n.desc()).limit(1)).first()
    prev = ult.hash if ult else GENESIS
    n = (ult.n if ult else 0) + 1
    db.add(Evento(n=n, ts=ts, tipo=tipo, texto=texto, actor=actor, prev_hash=prev,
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
    por_seq = {l["seq"]: l for l in lecturas}
    seqs = list(por_seq)
    existentes = set()
    for i in range(0, len(seqs), 500):
        existentes.update(db.scalars(select(Lectura.seq).where(Lectura.nodo_id == nodo.id,
                                                              Lectura.seq.in_(seqs[i:i + 500]))))
    nuevas = [l for s, l in por_seq.items() if s not in existentes]
    if nuevas:
        db.execute(_insert_ignorar(db, Lectura.__table__),
                   [{"nodo_id": nodo.id, "seq": l["seq"], "ts": l["ts"], "temp": l["temp_c"]} for l in nuevas])
        acum = defaultdict(lambda: [0.0, 0])
        for l in nuevas:
            a = acum[l["ts"] // 3600]
            a[0] += l["temp_c"]
            a[1] += 1
        for hora, (suma, n) in acum.items():
            fila = db.get(MediaHoraria, (nodo.equipo_id, hora))
            if fila:
                fila.suma += suma
                fila.n += n
            else:
                db.add(MediaHoraria(equipo_id=nodo.equipo_id, hora=hora, suma=suma, n=n))
        mx = max(l["ts"] for l in nuevas)
        if nodo.ultima_ts is None or mx > nodo.ultima_ts:
            nodo.ultima_ts = mx
    db.flush()
    return len(nuevas), len(lecturas) - len(nuevas)


# Notificaciones

def turno_de(cfg, ts):
    hora = datetime.fromtimestamp(ts, ZoneInfo(cfg.zona)).hour
    return 1 if cfg.turno1_desde <= hora < cfg.turno1_hasta else 2


def _destinatarios(db, cfg, equipo, ts, escalamiento):
    usuarios = db.scalars(select(Usuario).where(Usuario.local_id == equipo.local_id)).all()
    turno = turno_de(cfg, ts)
    if escalamiento:
        elegidos = [u for u in usuarios if (u.rol == "encargado" and u.turno != turno) or u.rol == "dueno"]
    else:
        elegidos = [u for u in usuarios if u.rol == "encargado" and u.turno == turno]
        if not elegidos:
            elegidos = [u for u in usuarios if u.rol == "dueno"]
    return elegidos


def notificar(db, cfg, canales, alerta, equipo, tipo, ahora):
    """Envía por correo y WhatsApp al mismo tiempo. WhatsApp solo si la persona dio su consentimiento."""
    prefijo = f"ESCALADA, sin confirmar a los {cfg.escalamiento_min}min. " if tipo == "escalamiento" else ""
    texto = f"{prefijo}{TITULO[alerta.tipo]}. {alerta.mensaje} Confirme en el panel."
    envios = []
    for u in _destinatarios(db, cfg, equipo, ahora, tipo == "escalamiento"):
        if u.correo:
            envios.append((u.id, "correo", u.correo))
        if u.consent_wa and u.telefono:
            envios.append((u.id, "whatsapp", u.telefono))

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

    resultados = []
    if envios:
        with ThreadPoolExecutor(max_workers=len(envios)) as ex:
            resultados = list(ex.map(enviar, envios))
    for (uid, canal, _), (estado, ms) in zip(envios, resultados):
        db.add(Notificacion(alerta_id=alerta.id, usuario_id=uid, canal=canal, tipo=tipo, ts=ahora,
                            estado=estado, latencia_ms=ms))
    ok = sorted({e[1] for e, r in zip(envios, resultados) if r[0] == "ok"})
    if not envios:
        resumen = "Sin destinatarios con canal activo"
    elif not ok:
        resumen = "Falló el envío por todos los canales"
    else:
        resumen = "Enviada por " + " y ".join("WhatsApp" if c == "whatsapp" else "correo" for c in ok)
    registrar(db, "Notificación" if tipo == "inicial" else "Escalamiento", f"Alerta {alerta.id}. {resumen}",
              "Sistema", ahora)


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
    registrar(db, "Alerta", f"Alerta {a.id}. {TITULO[tipo]} en {equipo.nombre}. {mensaje}", "Sistema", ahora)
    notificar(db, cfg, canales, a, equipo, "inicial", ahora)
    return a


def medias_cerradas(db, cfg, equipo_id, ahora):
    """Medias horarias de las horas ya cerradas con suficientes lecturas, en orden."""
    filas = db.execute(select(MediaHoraria.hora, MediaHoraria.suma, MediaHoraria.n)
                       .where(MediaHoraria.equipo_id == equipo_id, MediaHoraria.hora < ahora // 3600,
                              MediaHoraria.n >= cfg.min_lecturas_hora).order_by(MediaHoraria.hora)).all()
    return [f[0] for f in filas], [f[1] / f[2] for f in filas]


def evaluar(db, cfg, canales, equipo, ahora):
    """Revisa un equipo después de recibir lecturas. Solo alerta con datos recientes, no con historial."""
    nodo = db.scalars(select(Nodo).where(Nodo.equipo_id == equipo.id)).first()
    if not nodo or nodo.ultima_ts is None or ahora - nodo.ultima_ts > cfg.ventana_vivo_min * 60:
        return []
    creadas = []
    ult = [(r[0], r[1]) for r in db.execute(select(Lectura.ts, Lectura.temp).where(Lectura.nodo_id == nodo.id)
                                           .order_by(Lectura.ts.desc()).limit(400)).all()]
    dur = deteccion.duracion_excursion(ult, equipo.limite_c)
    if dur >= equipo.tolerancia_min * 60 and not _abierta(db, equipo.id, "excursion") \
            and not _hay_alerta_desde(db, equipo.id, "excursion", ult[0][0] - dur):
        msg = f"{equipo.nombre} lleva {dur // 60}min sobre {fmt(equipo.limite_c, 0)}°C. Ahora marca {fmt(ult[0][1])}°C."
        creadas.append(_crear_alerta(db, cfg, canales, equipo, "excursion", msg, ahora))
    if ult and ult[0][1] <= equipo.limite_c and not _abierta(db, equipo.id, "deriva"):
        horas, medias = medias_cerradas(db, cfg, equipo.id, ahora)
        desde = next((i for i, hh in enumerate(horas) if hh >= equipo.cusum_desde), len(horas))
        res = deteccion.cusum_serie(medias, cfg.base_horas, cfg.k, cfg.h, desde)
        if res and res["alarma"] and horas[-1] >= ahora // 3600 - 3:
            hl = deteccion.horas_al_limite(medias, equipo.limite_c)
            ritmo = f"Al ritmo actual llegaría a {fmt(equipo.limite_c, 0)}°C en unas {round(hl)}h." if hl else \
                "La temperatura sube de forma sostenida."
            msg = f"{equipo.nombre} sube de forma sostenida. {ritmo} Revise el sello y la puerta hoy."
            creadas.append(_crear_alerta(db, cfg, canales, equipo, "deriva", msg, ahora))
    return creadas


def tick(db, cfg, canales, ahora):
    """Vigilante. Crea alertas por silencio de un nodo y escala las alertas sin confirmar."""
    nuevas = []
    for nodo in db.scalars(select(Nodo).where(Nodo.activo.is_(True))).all():
        if nodo.ultimo_contacto is None or ahora - nodo.ultimo_contacto < cfg.silencio_min * 60:
            continue
        eq = db.get(Equipo, nodo.equipo_id)
        if not _abierta(db, eq.id, "sin_datos") and not _hay_alerta_desde(db, eq.id, "sin_datos", nodo.ultimo_contacto):
            msg = f"{eq.nombre} no reporta hace {(ahora - nodo.ultimo_contacto) // 60}min. Puede ser un corte de luz o de WiFi."
            nuevas.append(_crear_alerta(db, cfg, canales, eq, "sin_datos", msg, ahora))
    for a in db.scalars(select(Alerta).where(Alerta.estado == "abierta", Alerta.escalada_ts.is_(None))).all():
        if ahora - a.creada >= cfg.escalamiento_min * 60:
            a.escalada_ts = ahora
            notificar(db, cfg, canales, a, db.get(Equipo, a.equipo_id), "escalamiento", ahora)
    return nuevas


def abrir_alerta(db, alerta, usuario, ahora):
    if alerta.t_apertura is None:
        alerta.t_apertura = ahora
        registrar(db, "Panel", f"Alerta {alerta.id} abierta en el panel", ROLES_TXT[usuario.rol], ahora)


def confirmar(db, alerta, usuario, causa, acciones, ahora):
    if alerta.estado != "abierta":
        raise ValueError("La alerta ya fue confirmada")
    if causa not in CAUSAS:
        raise ValueError("La causa no está en el catálogo")
    if not acciones or any(a not in ACCIONES for a in acciones):
        raise ValueError("Las acciones no están en el catálogo")
    alerta.estado = "confirmada"
    alerta.confirmada_ts = ahora
    alerta.causa = causa
    alerta.acciones = json.dumps(acciones, ensure_ascii=False)
    alerta.rol_conf = usuario.rol
    if alerta.t_apertura is not None:
        alerta.t_conf_s = max(0, ahora - alerta.t_apertura)
    if alerta.tipo == "deriva":
        db.get(Equipo, alerta.equipo_id).cusum_desde = ahora // 3600
    tiempo = f"en {alerta.t_conf_s}s" if alerta.t_conf_s is not None else "sin abrir el panel"
    registrar(db, "Acción", f"Alerta {alerta.id} confirmada {tiempo}. Causa: {causa.lower()}. "
                            f"Acciones: {', '.join(a.lower() for a in acciones)}", ROLES_TXT[usuario.rol], ahora)


# Consultas para el panel

def alerta_dict(a, equipo, cfg, ahora):
    return {"id": a.id, "equipo_id": a.equipo_id, "equipo": equipo.nombre, "tipo": a.tipo, "estado": a.estado,
            "titulo": TITULO[a.tipo], "mensaje": a.mensaje, "creada": a.creada, "escalada": a.escalada_ts is not None,
            "t_apertura": a.t_apertura, "confirmada_ts": a.confirmada_ts, "t_conf_s": a.t_conf_s, "causa": a.causa,
            "acciones": json.loads(a.acciones) if a.acciones else [],
            "restante_s": max(0, cfg.escalamiento_min * 60 - (ahora - a.creada)) if a.estado == "abierta" else 0}


def estado_equipos(db, cfg, local_id, ahora):
    salida = []
    for eq in db.scalars(select(Equipo).where(Equipo.local_id == local_id).order_by(Equipo.id)).all():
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
        salida.append({"id": eq.id, "nombre": eq.nombre, "limite_c": eq.limite_c, "tolerancia_min": eq.tolerancia_min,
                       "temp": ult[1] if ult else None, "ts": ult[0] if ult else None, "estado": estado,
                       "alerta_id": alerta.id if alerta else None, "ultima_hace_s": hace,
                       "reportando": contacto is not None and contacto < cfg.silencio_min * 60})
    return salida


def serie_equipo(db, cfg, equipo, ahora, horas=24):
    hs, medias = medias_cerradas(db, cfg, equipo.id, ahora)
    desde = next((i for i, hh in enumerate(hs) if hh >= equipo.cusum_desde), len(hs))
    res = deteccion.cusum_serie(medias, cfg.base_horas, cfg.k, cfg.h, desde)
    puntos = []
    for i in range(max(0, len(hs) - horas), len(hs)):
        puntos.append({"hora": hs[i] * 3600, "media": round(medias[i], 3),
                       "S": round(res["S"][i], 3) if res else None})
    hl = deteccion.horas_al_limite(medias, equipo.limite_c) if medias else None
    return {"equipo": equipo.nombre, "limite_c": equipo.limite_c, "k": cfg.k, "h": cfg.h, "puntos": puntos,
            "linea_base_lista": res is not None, "horas_base": cfg.base_horas, "horas_disponibles": len(hs),
            "mu": round(res["mu"], 3) if res else None, "sd": round(res["sd"], 3) if res else None,
            "alarma": bool(res and res["alarma"]), "horas_al_limite": round(hl, 1) if hl else None}


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


def reporte_csv(db, cfg, local_id, ahora, horas=24):
    """Reporte para fiscalización. La última línea es el SHA-256 de todo lo anterior."""
    filas = ["hora_utc,equipo,temperatura_media_C,lecturas"]
    h1 = ahora // 3600
    equipos = db.scalars(select(Equipo).where(Equipo.local_id == local_id).order_by(Equipo.id)).all()
    for eq in equipos:
        for m in db.scalars(select(MediaHoraria).where(MediaHoraria.equipo_id == eq.id,
                                                      MediaHoraria.hora >= h1 - horas, MediaHoraria.hora < h1)
                            .order_by(MediaHoraria.hora)):
            filas.append(f"{_iso(m.hora * 3600)},{eq.nombre},{m.suma / m.n:.2f},{m.n}")
    filas.append("alerta,equipo,tipo,creada_utc,confirmada_utc,t_conf_s,causa,acciones")
    for a in db.scalars(select(Alerta).where(Alerta.creada >= ahora - horas * 3600).order_by(Alerta.id)):
        eq = db.get(Equipo, a.equipo_id)
        if eq.local_id != local_id:
            continue
        acc = " / ".join(json.loads(a.acciones)) if a.acciones else ""
        filas.append(f"{a.id},{eq.nombre},{a.tipo},{_iso(a.creada)},{_iso(a.confirmada_ts) if a.confirmada_ts else ''},"
                     f"{a.t_conf_s if a.t_conf_s is not None else ''},{a.causa or ''},{acc}")
    cuerpo = "\n".join(filas)
    return cuerpo + "\nsha256," + sha(cuerpo) + "\n"
