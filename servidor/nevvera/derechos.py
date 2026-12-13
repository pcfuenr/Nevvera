"""Derechos de los titulares (Ley 21.719): acceso, rectificación, supresión y oposición, de punta a punta.

Quién atiende cada solicitud (ver docs/derechos_titulares.md):
- Las del personal de un local (encargados y usuarios de lectura) las atiende el dueño de ese local. El comercio es
  el responsable del tratamiento y Nevvera el encargado (docs/cumplimiento_ley_21719.md).
- Las de un dueño las atiende el operador de Nevvera ("plataforma") con `python -m nevvera.derechos`, porque el
  dueño no puede resolver sobre sí mismo. Esta asignación está pendiente de confirmar con la organización.

Estados: recibida -> en_revision -> (antecedentes -> en_revision) -> atendida o rechazada. Atender una solicitud
ejecuta el cambio que pide, o exige describir la acción hecha cuando no hay un cambio automático; marcarla no basta.
Cada paso queda en el historial de la solicitud (solicitud_evento) y en la bitácora encadenada. La bitácora cita a
las personas por número y nunca guarda los valores pedidos, para poder seudonimizar sin romper la cadena.

Los cambios cotidianos de contacto (correo y teléfono) no necesitan una solicitud: el titular los hace en su perfil.
"""
import argparse
import json
import sys

from sqlalchemy import select

from . import servicio
from .modelos import Local, Membresia, SolicitudDerecho, SolicitudEvento, Usuario

TIPOS = {"acceso": "acceso", "rectificacion": "rectificación", "supresion": "supresión", "oposicion": "oposición"}
ESTADOS = {"recibida": "Recibida", "en_revision": "En revisión", "antecedentes": "Antecedentes solicitados",
           "atendida": "Atendida", "rechazada": "Rechazada"}
ABIERTAS = ("recibida", "en_revision", "antecedentes")
PLAZO_DIAS = 30
AVISO_DIAS = 20
PLATAFORMA = "plataforma"

# El titular los cambia en su perfil, sin solicitud
AUTOGESTION = {"correo": "correo", "telefono": "teléfono"}
CAMPOS_RECTIFICACION = {"nombre": "Nombre", "otro": "Otro dato"}
ALCANCES_SUPRESION = {
    "telefono": "Borrar el teléfono personal",
    "correo": "Borrar el correo",
    "acceso_local": "Terminar el acceso a este local",
}
TRATAMIENTOS_OPOSICION = {
    "whatsapp": "Avisos por WhatsApp",
    "sms": "Avisos por SMS",
    "correo": "Avisos por correo de este local",
}
# Claves del detalle que describen la solicitud sin datos personales: lo único que queda al seudonimizar
CLAVES_ESTRUCTURALES = ("campo", "alcances", "tratamientos", "anterior")

# Respuesta del derecho de acceso: qué se trata, para qué, con qué base, de dónde sale, a quién se comunica y cuánto
# se guarda. Resume el inventario de docs/cumplimiento_ley_21719.md; si cambia uno, hay que cambiar el otro.
TRATAMIENTOS = [
    {"dato": "Nombre", "finalidad": "Identificarle en el panel y atribuir sus acciones sobre las alertas",
     "base": "Contrato (dueño) o interés legítimo del comercio (personal)",
     "origen": "Lo ingresó el dueño del local al darle acceso, o usted al crear el local",
     "destinatarios": "Las personas con acceso a sus locales",
     "conservacion": "Hasta 30 días después de perder el acceso a todos sus locales; luego se reemplaza por un número"},
    {"dato": "Correo", "finalidad": "Enviarle los avisos de temperatura y el resultado de sus solicitudes",
     "base": "Contrato (dueño) o interés legítimo del comercio (personal)",
     "origen": "Usted o el dueño del local", "destinatarios": "El proveedor de correo del servicio",
     "conservacion": "Igual que el nombre; luego se borra"},
    {"dato": "Teléfono personal", "finalidad": "Enviarle avisos por WhatsApp y SMS",
     "base": "Su consentimiento, uno por canal, que puede retirar cuando quiera",
     "origen": "Usted o el dueño del local",
     "destinatarios": "Meta (WhatsApp) y Vonage (SMS), que pueden tratarlo fuera de Chile",
     "conservacion": "Igual que el nombre; luego se borra. Sin consentimiento no se usa"},
    {"dato": "Historial de consentimientos", "finalidad": "Demostrar cuándo otorgó y retiró cada consentimiento",
     "base": "Obligación legal", "origen": "Sus propias acciones en el panel", "destinatarios": "Nadie fuera de Nevvera",
     "conservacion": "Se conserva"},
    {"dato": "Rol, local y horario", "finalidad": "Controlar el acceso y decidir a quién avisar",
     "base": "Contrato o interés legítimo del comercio", "origen": "El dueño del local",
     "destinatarios": "El dueño del local", "conservacion": "Se conserva inactivo al terminar el acceso"},
    {"dato": "Credenciales", "finalidad": "Autenticarle", "base": "Seguridad del sistema",
     "origen": "Generadas por Nevvera", "destinatarios": "Nadie: la clave se guarda solo como hash",
     "conservacion": "Mientras tenga acceso; se invalidan al seudonimizar"},
    {"dato": "Recepción y confirmación de alertas, y bitácora",
     "finalidad": "Acreditar el control de la cadena de frío ante una fiscalización sanitaria",
     "base": "Interés legítimo del comercio y obligación sanitaria",
     "origen": "Sus acciones en el panel",
     "destinatarios": "El personal del local y, en los reportes, la autoridad sanitaria",
     "conservacion": "Mientras dure el servicio, citándole por número y no por nombre"},
    {"dato": "Solicitudes de derechos", "finalidad": "Responderlas y demostrar la respuesta",
     "base": "Obligación legal", "origen": "Usted", "destinatarios": "Quien atiende la solicitud",
     "conservacion": "Se conserva; al seudonimizar se borran los textos que usted escribió"},
    {"dato": "Respaldos cifrados", "finalidad": "Recuperar el servicio ante una falla", "base": "Seguridad",
     "origen": "Copia de la base", "destinatarios": "Azure guarda la copia cifrada y no puede leerla",
     "conservacion": "14 días en el servidor y 30 en la copia externa"},
]


class ErrorDerecho(Exception):
    """Error con el código HTTP que debe ver quien llama a la API."""

    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo, self.mensaje = codigo, mensaje


# Utilidades

# Nota de quien resuelve. Se guarda con las acciones ejecutadas en columnas de 1000 caracteres. El formulario de
# static/admin.js usa el mismo tope.
LARGO_NOTA = 850


def _texto(valor, largo, nombre, obligatorio=False):
    texto = (valor or "").strip()
    if obligatorio and not texto:
        raise ErrorDerecho(422, f"Indique {nombre}")
    if len(texto) > largo:
        raise ErrorDerecho(422, f"El texto de {nombre} supera los {largo} caracteres")
    return texto or None


def _lista(valores, permitidos, nombre):
    valores = list(valores or [])
    desconocidos = [v for v in valores if v not in permitidos]
    if desconocidos:
        raise ErrorDerecho(422, f"Opción no válida: {', '.join(map(str, desconocidos))}")
    elegidos = [k for k in permitidos if k in valores]          # sin repetidos y en el orden del formulario
    if not elegidos:
        raise ErrorDerecho(422, f"Indique {nombre}")
    return elegidos


def detalle_de(s):
    return json.loads(s.detalle) if s.detalle else {}


def _actor(acceso):
    return servicio.actor_usuario(acceso) if acceso is not None else PLATAFORMA


def _evento(db, s, estado, actor, ahora, texto=None):
    db.add(SolicitudEvento(solicitud_id=s.id, ts=ahora, estado=estado, actor=actor, texto=texto))
    db.flush()


def _encolar_correo(db, destino, texto):
    """El correo sale en segundo plano después del commit (ver escribir() en api.py). El texto no nombra a nadie."""
    pendientes = db.info.get("correos_pendientes")
    if destino and pendientes is not None:
        pendientes.append((destino, texto))


def _puede_entrar(db, usuario_id):
    return bool(servicio.membresias_activas(db, usuario_id))


def _avisar_titular(db, s, hecho, en_panel, respuesta="", correo_previo=None):
    """`hecho` cuenta qué pasó y `en_panel` dónde verlo. Quien ya no tiene acceso a ningún local no puede abrir el
    panel: su correo lleva la respuesta misma y, si la solicitud borró la dirección, sale una última vez a la que tenía."""
    persona = db.get(Usuario, s.usuario_id)
    if not persona or persona.seudonimizado_ts is not None:
        return
    if _puede_entrar(db, persona.id):
        _encolar_correo(db, persona.correo, f"{hecho} {en_panel}")
    else:
        _encolar_correo(db, persona.correo or correo_previo, f"{hecho} {respuesta}".strip())


def _avisar_responsables(db, cfg, s, texto):
    if s.responsable == PLATAFORMA:             # el operador no tiene bandeja en el panel
        _encolar_correo(db, getattr(cfg, "correo_operador", None),
                        f"{texto} Revísela en el servidor con python -m nevvera.derechos ver {s.id}")
        return
    if s.local_id is None:
        return
    for a in servicio.personas_del_local(db, s.local_id):
        if a.rol == "dueno" and a.id != s.usuario_id and a.correo:
            _encolar_correo(db, a.correo, f"{texto} Revísela en la bandeja de solicitudes del panel.")


def responsable_para(acceso):
    """El dueño de un local no atiende su propia solicitud: va al operador de la plataforma."""
    return PLATAFORMA if acceso.rol == "dueno" else "local"


def unico_dueno(db, usuario_id, local_id):
    """Cierto si el local quedaría sin dueño al quitar a esta persona."""
    return not any(a.rol == "dueno" and a.id != usuario_id for a in servicio.personas_del_local(db, local_id))


def responsable_texto(db, s):
    if s.responsable == PLATAFORMA:
        return "Nevvera (operador de la plataforma)"
    local = db.get(Local, s.local_id) if s.local_id else None
    return f"Dueño de {local.nombre}" if local else "Sin local asignado"


# Formulario del titular

def armar_detalle(db, acceso, tipo, datos):
    """Valida lo que pide el titular según el derecho y devuelve el detalle que se guarda con la solicitud."""
    comentario = _texto(datos.get("comentario"), 500, "el comentario")
    if tipo == "acceso":
        return {}
    if tipo == "rectificacion":
        campo = datos.get("campo")
        if campo in AUTOGESTION:
            raise ErrorDerecho(422, f"Su {AUTOGESTION[campo]} lo puede corregir usted mismo en Mis datos, sin una "
                                    "solicitud")
        if campo == "nombre":
            correcto = _texto(datos.get("valor_correcto"), 60, "el nombre correcto", True)
            if correcto == acceso.nombre:
                raise ErrorDerecho(422, "El nombre correcto es igual al que está registrado")
            return {"campo": "nombre", "valor_registrado": acceso.nombre, "valor_correcto": correcto,
                    "comentario": comentario}
        if campo == "otro":
            descripcion = _texto(datos.get("descripcion"), 500, "qué dato está mal y cuál es el valor correcto", True)
            return {"campo": "otro", "descripcion": descripcion, "comentario": comentario}
        raise ErrorDerecho(422, "Indique qué dato quiere corregir")
    if tipo == "supresion":
        alcances = _lista(datos.get("alcances"), ALCANCES_SUPRESION, "qué datos quiere suprimir")
        if "acceso_local" in alcances and acceso.rol == "dueno" and unico_dueno(db, acceso.id, acceso.local_id):
            raise ErrorDerecho(422, "El único dueño no puede terminar su propio acceso: el local quedaría sin dueño. "
                                    "Para cerrar el local, contacte a Nevvera")
        if "telefono" in alcances and not acceso.telefono:
            raise ErrorDerecho(422, "No hay un teléfono registrado para borrar")
        if "correo" in alcances and not acceso.correo:
            raise ErrorDerecho(422, "No hay un correo registrado para borrar")
        return {"alcances": alcances, "comentario": comentario}
    if tipo == "oposicion":
        tratamientos = _lista(datos.get("tratamientos"), TRATAMIENTOS_OPOSICION, "a qué tratamientos se opone")
        if "whatsapp" in tratamientos and not acceso.consent_wa:
            raise ErrorDerecho(422, "Ya no recibe avisos por WhatsApp")
        if "sms" in tratamientos and not acceso.consent_sms:
            raise ErrorDerecho(422, "Ya no recibe avisos por SMS")
        if "correo" in tratamientos and (not acceso.correo or not acceso.membresia.avisos_correo):
            raise ErrorDerecho(422, "Ya no recibe avisos por correo en este local")
        # WhatsApp y SMS se basan en su consentimiento; el correo, en el interés del comercio: ahí hay que ponderar
        fundamento = _texto(datos.get("fundamento"), 500, "por qué se opone a los avisos por correo",
                            obligatorio="correo" in tratamientos)
        return {"tratamientos": tratamientos, "fundamento": fundamento, "comentario": comentario}
    raise ErrorDerecho(422, "Tipo de solicitud no válido")


def crear(db, cfg, acceso, tipo, datos, ahora):
    """Registra la solicitud del titular. El acceso se responde al instante con el informe; las demás quedan
    recibidas y se avisa a quien debe atenderlas."""
    if tipo not in TIPOS:
        raise ErrorDerecho(422, "Tipo de solicitud no válido")
    detalle = armar_detalle(db, acceso, tipo, datos)
    if tipo != "acceso":
        abierta = db.scalars(select(SolicitudDerecho).where(
            SolicitudDerecho.usuario_id == acceso.id, SolicitudDerecho.local_id == acceso.local_id,
            SolicitudDerecho.tipo == tipo, SolicitudDerecho.estado.in_(ABIERTAS))).first()
        if abierta:
            raise ErrorDerecho(409, f"Ya tiene una solicitud de {TIPOS[tipo]} en curso (N.º {abierta.id}). "
                                    "Revise su estado en Mis solicitudes")
    actor = servicio.actor_usuario(acceso)
    s = SolicitudDerecho(usuario_id=acceso.id, local_id=acceso.local_id, tipo=tipo, ts=ahora, estado="recibida",
                         responsable=responsable_para(acceso), detalle=json.dumps(detalle, ensure_ascii=False))
    db.add(s)
    db.flush()
    _evento(db, s, "recibida", actor, ahora)
    servicio.registrar(db, "Solicitud de derecho", f"Solicitud {s.id} de {tipo} de datos personales registrada",
                       actor, ahora, acceso.local_id)
    if tipo == "acceso":
        s.estado, s.resuelta_ts = "atendida", ahora
        s.resolucion = "Informe de acceso entregado en el panel al momento de la solicitud"
        _evento(db, s, "atendida", "Sistema", ahora, s.resolucion)
        informe = informe_acceso(db, acceso)
        return {**solicitud_dict(db, s, acceso.id), "solicitud": s.id, "datos": informe["datos"], "informe": informe}
    _avisar_responsables(db, cfg, s, f"Nueva solicitud de {TIPOS[tipo]} de datos personales (número {s.id}). "
                                     f"El plazo es de {PLAZO_DIAS} días corridos.")
    return {**solicitud_dict(db, s, acceso.id), "solicitud": s.id}


def informe_acceso(db, usuario):
    """Respuesta al derecho de acceso: los datos de la persona y, por cada dato, finalidad, base, origen,
    destinatarios y plazo de conservación, más quién responde por ellos en cada local."""
    atencion = []
    for m in db.scalars(select(Membresia).where(Membresia.usuario_id == usuario.id).order_by(Membresia.id)):
        local = db.get(Local, m.local_id)
        atencion.append({"local": local.nombre, "activa": m.activa,
                         "responsable": f"El comercio {local.nombre}, a través de su dueño",
                         "atiende_sus_solicitudes": "Nevvera (operador de la plataforma)" if m.rol == "dueno"
                         else f"El dueño de {local.nombre}"})
    return {"datos": servicio.datos_propios(db, usuario), "tratamientos": TRATAMIENTOS, "locales": atencion,
            "encargado": "Nevvera opera la plataforma y trata los datos por encargo de cada comercio"}


def responder_antecedentes(db, cfg, sid, acceso, texto, ahora):
    """El titular entrega lo que le pidieron; la solicitud vuelve a revisión."""
    s = db.get(SolicitudDerecho, sid)
    if not s or s.usuario_id != acceso.id:
        raise ErrorDerecho(404, "Solicitud no encontrada")
    if s.estado != "antecedentes":
        raise ErrorDerecho(409, "Esta solicitud no espera antecedentes")
    texto = _texto(texto, 1000, "los antecedentes", True)
    s.estado = "en_revision"
    _evento(db, s, "en_revision", servicio.actor_usuario(acceso), ahora, texto)
    servicio.registrar(db, "Solicitud de derecho", f"Antecedentes entregados en la solicitud {s.id}",
                       servicio.actor_usuario(acceso), ahora, s.local_id)
    _avisar_responsables(db, cfg, s, f"El titular entregó los antecedentes de la solicitud {s.id}.")
    return s


# Bandeja del responsable. acceso es el dueño que actúa, o None cuando actúa el operador de la plataforma

def para_responsable(db, sid, acceso):
    s = db.get(SolicitudDerecho, sid)
    if not s:
        raise ErrorDerecho(404, "Solicitud no encontrada")
    if acceso is None:
        if s.responsable != PLATAFORMA:
            raise ErrorDerecho(404, "Solicitud no encontrada: la atiende el dueño del local")
    elif s.responsable != "local" or s.local_id != acceso.local_id or s.usuario_id == acceso.id:
        raise ErrorDerecho(404, "Solicitud no encontrada")      # de otro local, de la plataforma o propia
    return s


def revisar(db, cfg, sid, acceso, ahora):
    s = para_responsable(db, sid, acceso)
    if s.estado != "recibida":
        raise ErrorDerecho(409, "Solo una solicitud recibida pasa a revisión")
    s.estado = "en_revision"
    _evento(db, s, "en_revision", _actor(acceso), ahora)
    servicio.registrar(db, "Solicitud de derecho", f"Solicitud {s.id} en revisión", _actor(acceso), ahora, s.local_id)
    return s


def pedir_antecedentes(db, cfg, sid, acceso, texto, ahora):
    s = para_responsable(db, sid, acceso)
    if s.estado not in ("recibida", "en_revision"):
        raise ErrorDerecho(409, "Solo se piden antecedentes a una solicitud recibida o en revisión")
    if not _puede_entrar(db, s.usuario_id):
        raise ErrorDerecho(409, "La persona ya no tiene acceso al panel y no podría responder. Resuelva o rechace la "
                                "solicitud con lo que tiene")
    texto = _texto(texto, 500, "qué antecedentes necesita", True)
    s.estado = "antecedentes"
    _evento(db, s, "antecedentes", _actor(acceso), ahora, texto)
    servicio.registrar(db, "Solicitud de derecho", f"Antecedentes pedidos al titular en la solicitud {s.id}",
                       _actor(acceso), ahora, s.local_id)
    _avisar_titular(db, s, f"Su solicitud {s.id} de {TIPOS[s.tipo]} necesita antecedentes.",
                    "Respóndalos en Mis datos personales del panel.")
    return s


def rechazar(db, cfg, sid, acceso, motivo, ahora):
    s = para_responsable(db, sid, acceso)
    if s.estado not in ABIERTAS:
        raise ErrorDerecho(409, "La solicitud ya fue atendida")
    motivo = _texto(motivo, 500, "el motivo del rechazo", True)
    s.estado, s.resuelta_ts, s.motivo_rechazo = "rechazada", ahora, motivo
    s.resuelta_por_uid = acceso.id if acceso is not None else None
    _evento(db, s, "rechazada", _actor(acceso), ahora, motivo)
    servicio.registrar(db, "Solicitud de derecho",
                       f"Solicitud {s.id} de {s.tipo} rechazada para la persona N.º {s.usuario_id}",
                       _actor(acceso), ahora, s.local_id)
    _avisar_titular(db, s, f"Su solicitud {s.id} de {TIPOS[s.tipo]} fue rechazada.",
                    "Vea el motivo en Mis datos personales del panel.", f"Motivo: {motivo}")
    return s


def resolver(db, cfg, sid, acceso, datos, ahora):
    """Atiende la solicitud ejecutando lo que pide. `datos` puede traer `resolucion` (texto para el titular),
    `nombre` (rectificación: el valor a aplicar, si difiere del pedido) y `acoger` (supresión y oposición: la parte
    que se acoge, si no es todo; lo que no se acoge debe explicarse en la resolución)."""
    s = para_responsable(db, sid, acceso)
    if s.estado == "antecedentes":
        raise ErrorDerecho(409, "La solicitud espera antecedentes del titular. Puede rechazarla si no llegan")
    if s.estado not in ("recibida", "en_revision"):
        raise ErrorDerecho(409, "La solicitud ya fue atendida")
    persona = db.get(Usuario, s.usuario_id)
    correo_previo = persona.correo
    detalle = detalle_de(s)
    nota = _texto(datos.get("resolucion"), LARGO_NOTA, "la resolución")
    actor = _actor(acceso)
    if s.tipo == "rectificacion":
        acciones = _rectificar(db, s, persona, detalle, datos, nota)
        bitacora = f"Rectificación aplicada en la solicitud {s.id} para la persona N.º {persona.id}"
    elif s.tipo in ("supresion", "oposicion"):
        clave, opciones = (("alcances", ALCANCES_SUPRESION) if s.tipo == "supresion"
                           else ("tratamientos", TRATAMIENTOS_OPOSICION))
        pedidos = detalle.get(clave) or []
        acoger = pedidos if datos.get("acoger") is None else _lista(datos.get("acoger"), opciones, "qué se acoge")
        if set(acoger) - set(pedidos):
            raise ErrorDerecho(422, "Solo se puede acoger lo que pidió el titular")
        if set(acoger) != set(pedidos) and not nota:
            raise ErrorDerecho(422, "Explique en la resolución por qué no se acoge todo lo pedido")
        aplicar = _suprimir if s.tipo == "supresion" else _oponer
        acciones = aplicar(db, s, persona, acoger, actor, ahora)
        bitacora = f"{TIPOS[s.tipo].capitalize()} atendida en la solicitud {s.id} para la persona N.º {persona.id}"
    else:
        raise ErrorDerecho(409, "Este tipo de solicitud no se resuelve desde la bandeja")
    s.estado, s.resuelta_ts = "atendida", ahora
    s.resuelta_por_uid = acceso.id if acceso is not None else None
    hecho = ("Acciones: " + "; ".join(acciones) + ".") if acciones else None
    s.resolucion = " ".join(t for t in (nota, hecho) if t) or None
    _evento(db, s, "atendida", actor, ahora, s.resolucion)
    servicio.registrar(db, "Solicitud de derecho", bitacora, actor, ahora, s.local_id)
    _avisar_titular(db, s, f"Su solicitud {s.id} de {TIPOS[s.tipo]} fue atendida.",
                    "Vea el resultado en Mis datos personales del panel.", f"Resultado: {s.resolucion}", correo_previo)
    return s


def _rectificar(db, s, persona, detalle, datos, nota):
    if persona.seudonimizado_ts is not None:            # sus datos ya se borraron: no se vuelven a guardar (D16)
        raise ErrorDerecho(409, "Los datos de esta persona ya se borraron tras su baja. Rechace la solicitud")
    campo = detalle.get("campo")
    nombre = _texto(datos.get("nombre"), 60, "el nombre corregido")
    if campo == "nombre":
        nombre = nombre or detalle.get("valor_correcto")
        if not nombre:
            raise ErrorDerecho(422, "Indique el nombre corregido")
    elif not nota:
        raise ErrorDerecho(422, "Describa en la resolución la corrección que hizo")
    if nombre:
        persona.nombre = nombre
        return ["nombre corregido"]
    return []


def _suprimir(db, s, persona, alcances, actor, ahora):
    acciones = []
    for campo in ("telefono", "correo"):
        if campo in alcances and getattr(persona, campo):
            setattr(persona, campo, None)
            acciones.append(f"{AUTOGESTION[campo]} borrado")
            servicio.registrar(db, "Datos personales", f"{AUTOGESTION[campo].capitalize()} borrado para la persona "
                               f"N.º {persona.id} por la solicitud {s.id}", actor, ahora, s.local_id)
    if "telefono" in alcances:
        acciones += [f"avisos por {c} desactivados" for c in servicio.retirar_consentimientos(
            db, persona, actor, ahora, s.local_id, "al borrar el teléfono")]
    if "acceso_local" in alcances:
        m = servicio.membresia_en(db, persona.id, s.local_id, solo_activa=False) if s.local_id else None
        if not m:
            raise ErrorDerecho(409, "La persona no tiene una membresía en este local")
        if m.rol == "dueno" and unico_dueno(db, persona.id, s.local_id):
            raise ErrorDerecho(409, "No se puede terminar el acceso del único dueño: el local quedaría sin dueño")
        if m.activa:
            servicio.revocar_membresia(db, m, actor, ahora)
        acciones.append("acceso al local terminado")
    if not acciones:
        acciones.append("los datos pedidos ya no estaban registrados")
    return acciones


def _oponer(db, s, persona, tratamientos, actor, ahora):
    acciones = [f"avisos por {c} desactivados" for c in servicio.retirar_consentimientos(
        db, persona, actor, ahora, s.local_id, "por solicitud de oposición", tratamientos)]
    if "correo" in tratamientos:
        m = servicio.membresia_en(db, persona.id, s.local_id, solo_activa=False) if s.local_id else None
        if not m:
            raise ErrorDerecho(409, "La persona no tiene una membresía en este local")
        if m.avisos_correo:
            m.avisos_correo = False
            servicio.registrar(db, "Datos personales", f"Avisos por correo desactivados para la persona N.º "
                               f"{persona.id} en este local por solicitud de oposición", actor, ahora, s.local_id)
            acciones.append("avisos por correo de este local desactivados")
    if not acciones:
        acciones.append("los tratamientos pedidos ya estaban desactivados")
    return acciones


# Lectura

def _actor_texto(db, actor, s, titular_ve):
    if actor == PLATAFORMA:
        return "Nevvera"
    if actor == f"usuario:{s.usuario_id}":
        return "Usted" if titular_ve else "Titular"
    if actor.startswith("usuario:"):
        return "Dueño del local"
    return actor


def solicitud_dict(db, s, quien_ve, ahora=None):
    """La solicitud como la ve el titular (quien_ve == s.usuario_id) o quien la atiende."""
    titular_ve = quien_ve == s.usuario_id
    historial = db.scalars(select(SolicitudEvento).where(SolicitudEvento.solicitud_id == s.id)
                           .order_by(SolicitudEvento.id)).all()
    pedido = next((e.texto for e in reversed(historial) if e.estado == "antecedentes"), None)
    d = {"id": s.id, "tipo": s.tipo, "tipo_texto": TIPOS.get(s.tipo, s.tipo).capitalize(), "ts": s.ts,
         "estado": s.estado, "estado_texto": ESTADOS.get(s.estado, s.estado), "responsable": s.responsable,
         "responsable_texto": responsable_texto(db, s), "detalle": detalle_de(s), "resolucion": s.resolucion,
         "motivo_rechazo": s.motivo_rechazo, "resuelta_ts": s.resuelta_ts, "vence_ts": s.ts + PLAZO_DIAS * 86400,
         "antecedentes_pedidos": pedido if s.estado == "antecedentes" else None,
         "historial": [{"ts": e.ts, "estado": e.estado, "estado_texto": ESTADOS.get(e.estado, e.estado),
                        "actor": _actor_texto(db, e.actor, s, titular_ve), "texto": e.texto} for e in historial]}
    if ahora is not None:
        dias = max(0, (ahora - s.ts) // 86400)
        d.update(dias_abierta=dias, aviso_plazo=dias >= AVISO_DIAS, plazo_vencido=ahora >= d["vence_ts"])
    return d


def de_titular(db, usuario_id):
    filas = db.scalars(select(SolicitudDerecho).where(SolicitudDerecho.usuario_id == usuario_id)
                       .order_by(SolicitudDerecho.id.desc())).all()
    return [solicitud_dict(db, s, usuario_id) for s in filas]


def _con_titular(db, s, ahora, local_id):
    """Solo los datos del titular que hacen falta para decidir esta solicitud (minimización)."""
    persona = db.get(Usuario, s.usuario_id)
    m = servicio.membresia_en(db, persona.id, local_id, solo_activa=False) if local_id else None
    d = solicitud_dict(db, s, None, ahora)
    relevante = {}
    det = d["detalle"]
    if s.tipo == "rectificacion":
        relevante["nombre_registrado"] = persona.nombre
    elif s.tipo == "supresion":
        relevante.update(tiene_telefono=bool(persona.telefono), tiene_correo=bool(persona.correo))
    elif s.tipo == "oposicion":
        relevante.update(whatsapp=persona.consent_wa, sms=persona.consent_sms,
                         correo=bool(persona.correo) and bool(m and m.avisos_correo))
    d.update(usuario_id=persona.id, nombre=persona.nombre, rol_texto=servicio.ROLES_TXT[m.rol] if m else "Sin acceso",
             membresia_id=m.id if m else None, activa=bool(m and m.activa),
             seudonimizada=persona.seudonimizado_ts is not None, datos_relevantes=relevante,
             campo=det.get("campo"))
    return d


def pendientes_local(db, acceso, ahora):
    filas = db.scalars(select(SolicitudDerecho).where(
        SolicitudDerecho.local_id == acceso.local_id, SolicitudDerecho.responsable == "local",
        SolicitudDerecho.usuario_id != acceso.id, SolicitudDerecho.estado.in_(ABIERTAS))
        .order_by(SolicitudDerecho.ts, SolicitudDerecho.id)).all()
    return [_con_titular(db, s, ahora, acceso.local_id) for s in filas]


def pendientes_plataforma(db, ahora):
    filas = db.scalars(select(SolicitudDerecho).where(
        SolicitudDerecho.responsable == PLATAFORMA, SolicitudDerecho.estado.in_(ABIERTAS))
        .order_by(SolicitudDerecho.ts, SolicitudDerecho.id)).all()
    return [_con_titular(db, s, ahora, s.local_id) for s in filas]


def depurar_titular(db, usuario_id):
    """Al seudonimizar: quita de las solicitudes los textos que escribió el titular y los valores pedidos. Quedan el
    tipo, el alcance, los estados y la respuesta, que demuestran que se atendió."""
    for s in db.scalars(select(SolicitudDerecho).where(SolicitudDerecho.usuario_id == usuario_id)):
        detalle = detalle_de(s)
        s.detalle = json.dumps({**{k: detalle[k] for k in CLAVES_ESTRUCTURALES if k in detalle}, "depurado": True},
                               ensure_ascii=False)
        for e in db.scalars(select(SolicitudEvento).where(SolicitudEvento.solicitud_id == s.id,
                                                          SolicitudEvento.actor == f"usuario:{usuario_id}")):
            e.texto = None


# Línea de comandos del operador de la plataforma

def main(argv=None, app=None):
    """Bandeja del operador de Nevvera para las solicitudes que la plataforma atiende (las de los dueños).

    python -m nevvera.derechos listar
    python -m nevvera.derechos ver N
    python -m nevvera.derechos revisar N
    python -m nevvera.derechos antecedentes N "qué falta"
    python -m nevvera.derechos resolver N ["resolución"] [--nombre "Nombre"] [--acoger correo,telefono]
    python -m nevvera.derechos rechazar N "motivo"
    """
    p = argparse.ArgumentParser(prog="python -m nevvera.derechos", description=main.__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("listar")
    for orden in ("ver", "revisar"):
        sub.add_parser(orden).add_argument("id", type=int)
    for orden, campo in (("antecedentes", "texto"), ("rechazar", "motivo")):
        q = sub.add_parser(orden)
        q.add_argument("id", type=int)
        q.add_argument(campo)
    q = sub.add_parser("resolver")
    q.add_argument("id", type=int)
    q.add_argument("resolucion", nargs="?")
    q.add_argument("--nombre")
    q.add_argument("--acoger", help="lista separada por comas")
    a = p.parse_args(argv)

    propia = app is None
    if propia:
        from .api import crear_app
        from .config import Config
        app = crear_app(Config.desde_entorno(), reenviar_avisos=False)
    cfg, ahora = app.state.cfg, int(app.state.reloj())
    try:
        with app.state.escribir() as db:
            if a.orden == "listar":
                filas = pendientes_plataforma(db, ahora)
                if not filas:
                    print("No hay solicitudes pendientes para la plataforma.")
                for d in filas:
                    aviso = " PLAZO VENCIDO" if d["plazo_vencido"] else (" aviso de plazo" if d["aviso_plazo"] else "")
                    print(f"{d['id']}\t{d['tipo_texto']}\t{d['estado_texto']}\tpersona N.º {d['usuario_id']}\t"
                          f"{d['dias_abierta']} días{aviso}")
                return 0
            if a.orden == "ver":
                print(json.dumps(_con_titular(db, para_responsable(db, a.id, None), ahora,
                                              db.get(SolicitudDerecho, a.id).local_id), ensure_ascii=False, indent=2))
                return 0
            if a.orden == "revisar":
                s = revisar(db, cfg, a.id, None, ahora)
            elif a.orden == "antecedentes":
                s = pedir_antecedentes(db, cfg, a.id, None, a.texto, ahora)
            elif a.orden == "rechazar":
                s = rechazar(db, cfg, a.id, None, a.motivo, ahora)
            else:
                acoger = [x.strip() for x in a.acoger.split(",") if x.strip()] if a.acoger is not None else None
                s = resolver(db, cfg, a.id, None, {"resolucion": a.resolucion, "nombre": a.nombre, "acoger": acoger},
                             ahora)
            print(f"Solicitud {s.id}: {ESTADOS[s.estado]}")
            return 0
    except ErrorDerecho as e:
        print(f"Error: {e.mensaje}", file=sys.stderr)
        return 1
    finally:
        if propia:
            app.state.detener_avisos()


if __name__ == "__main__":
    sys.exit(main())
