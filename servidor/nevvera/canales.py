"""Canales de aviso. En modo simulado escriben un archivo, en modo real usan SMTP y la API de WhatsApp.

Los canales reales (CanalSMTP y CanalWhatsApp) se probaron contra servidores locales que imitan al
servicio (formato del mensaje, cabeceras y flujo completo). NO se han probado contra Gmail ni contra Meta: eso
requiere credenciales, y WhatsApp Business pide verificar la empresa y aprobar una plantilla.
"""
import json
import os
import smtplib
import ssl
import threading
import urllib.error
import urllib.request
from email.message import EmailMessage


class CanalArchivo:
    """Canal simulado. Agrega una línea JSON por mensaje al archivo de salida.

    El archivo guarda destinos (correo y teléfono) y textos, así que se rota (brecha B8 de
    docs/cumplimiento_ley_21719.md): pasa a "<archivo>.<hora>" cuando supera max_bytes o cuando su primer aviso
    tiene más de `dias` días, y los rotados se borran cuando tienen más de `dias` días o hay más de `conservar`.
    Así ningún aviso queda más de 2 x `dias` días.
    """
    _lock = threading.Lock()

    def __init__(self, nombre, ruta, max_bytes=5 * 1024 * 1024, conservar=3, dias=15):
        self.nombre = nombre
        self.ruta = ruta
        self.max_bytes, self.conservar, self.dias = max_bytes, conservar, dias

    def enviar(self, destino, texto, ts):
        linea = json.dumps({"canal": self.nombre, "destino": destino, "texto": texto, "ts": ts}, ensure_ascii=False)
        with self._lock:
            self._rotar(ts)
            with open(self.ruta, "a", encoding="utf-8") as f:
                f.write(linea + "\n")

    def rotados(self):
        """Archivos rotados con su hora de rotación, del más nuevo al más viejo."""
        carpeta, base = os.path.split(os.path.abspath(self.ruta))
        salida = []
        for nombre in os.listdir(carpeta):
            sufijo = nombre[len(base) + 1:]
            if nombre.startswith(base + ".") and sufijo.isdigit():
                salida.append((int(sufijo), os.path.join(carpeta, nombre)))
        return sorted(salida, reverse=True)

    def _rotar(self, ahora):
        try:
            tam = os.path.getsize(self.ruta)
        except OSError:
            tam = 0
        if tam:
            with open(self.ruta, encoding="utf-8") as f:
                try:
                    primero = json.loads(f.readline())["ts"]
                except (ValueError, KeyError, TypeError):
                    primero = ahora
            if tam >= self.max_bytes or primero < ahora - self.dias * 86400:
                hora = ahora
                while os.path.exists(f"{self.ruta}.{hora}"):          # dos rotaciones en el mismo segundo
                    hora += 1
                os.replace(self.ruta, f"{self.ruta}.{hora}")
        for i, (hora, ruta) in enumerate(self.rotados()):
            if i >= self.conservar or hora < ahora - self.dias * 86400:
                os.remove(ruta)


def _activado(variable):
    """Lee una variable de sí o no, activada si está vacía. Un valor que no se entiende detiene el arranque, para que
    no desactive nada en silencio."""
    valor = (os.getenv(variable) or "1").strip().lower()
    if valor in ("1", "true", "si", "sí", "yes", "on"):
        return True
    if valor in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{variable} debe ser 1 o 0")


class CanalSMTP:
    nombre = "correo"

    def __init__(self):
        self.host = (os.getenv("SMTP_HOST") or "").strip()
        if not self.host:
            raise ValueError("Falta SMTP_HOST: defínalo o quite correo de NEVVERA_CANALES")
        self.puerto = int(os.getenv("SMTP_PORT") or "587")
        self.usuario = os.getenv("SMTP_USER") or None
        self.clave = os.getenv("SMTP_PASS") or None
        self.remitente = os.getenv("SMTP_FROM") or self.usuario or "nevvera@localhost"
        self.tls = _activado("SMTP_TLS")     # 0 solo para probar con un servidor local sin TLS

    def enviar(self, destino, texto, ts):
        msg = EmailMessage()
        msg["Subject"] = "Nevvera: " + texto.split(".")[0]
        msg["From"] = self.remitente
        msg["To"] = destino
        msg.set_content(texto)
        with smtplib.SMTP(self.host, self.puerto, timeout=15) as s:
            if self.tls:
                # Sin contexto, smtplib no revisa el certificado: la clave podría ir a un servidor suplantado
                s.starttls(context=ssl.create_default_context())
            if self.usuario:
                s.login(self.usuario, self.clave)
            s.send_message(msg)


_WA_FORMATOS = (
    ("ESCALADA", "🔴🚨 *ALERTA ESCALADA — SIN CONFIRMAR* 🚨🔴", "🌡️",
     "⚠️ *Nadie atendió el aviso inicial.* Riesgo alto de pérdida de cadena de frío. Actúe de inmediato."),
    ("PROBLEMA PERSISTENTE.", "🔥🚨 *PROBLEMA PERSISTENTE — EQUIPO SIN RECUPERAR* 🚨🔥", "🌡️",
     "⚠️ *La temperatura sigue fuera de rango tras la acción registrada.* Intervención urgente para evitar pérdida de mercadería."),
    ("ALERTA CRÍTICA.", "🚨 *ALERTA CRÍTICA — CADENA DE FRÍO EN RIESGO* 🚨", "🌡️",
     "⚠️ *Atención inmediata requerida:* revise el equipo ahora para evitar pérdida de mercadería. Si no confirma recepción, se escalará automáticamente."),
    ("SIN DATOS.", "📡🚨 *ALERTA SIN DATOS — EQUIPO SIN CONEXIÓN* 🚨📡", "⚠️",
     "🔌 *Verifique energía eléctrica, WiFi y estado físico del equipo de inmediato.*"),
    ("AVISO TEMPRANO.", "📈⚠️ *AVISO TEMPRANO — TEMPERATURA EN ALZA* ⚠️📈", "🌡️",
     "🛠️ *Revise sello, puerta y funcionamiento del equipo antes de perder la cadena de frío.*"),
)


def formatear_whatsapp(texto, dominio=None):
    """Da formato visual de urgencia para WhatsApp en texto libre (negritas, iconos y enlace al panel)."""
    for prefijo, titulo, icono, pie in _WA_FORMATOS:
        if texto.startswith(prefijo):
            detalle = texto if prefijo == "ESCALADA" else texto[len(prefijo):].strip()
            for cierre in (" Confirme en el panel.", " Revise el equipo y el panel."):
                detalle = detalle.removesuffix(cierre)
            dom = (dominio or "").strip().removeprefix("https://").removeprefix("http://").rstrip("/")
            enlace = f"👉 *Confirmar en el panel:* https://{dom}/" if dom else "👉 *Confirme recepción de inmediato en el panel de Nevvera.*"
            return f"{titulo}\n\n{icono} {detalle}\n\n{pie}\n\n{enlace}"
    return texto


class CanalWhatsApp:
    """WhatsApp Business Cloud API. Fuera de la ventana de 24h con el cliente, Meta solo deja enviar mensajes de plantilla
    aprobada: con WA_PLANTILLA definida se envía esa plantilla y el texto de la alerta va como su variable {{1}}."""
    nombre = "whatsapp"

    def __init__(self):
        self.token = os.environ["WA_TOKEN"]
        self.telefono_id = os.environ["WA_PHONE_ID"]
        self.base = os.getenv("WA_API_BASE", "https://graph.facebook.com/v20.0")
        self.plantilla = os.getenv("WA_PLANTILLA")
        self.idioma = os.getenv("WA_IDIOMA", "es")
        self.dominio = os.getenv("NEVVERA_DOMINIO")

    def enviar(self, destino, texto, ts):
        mensaje = {"messaging_product": "whatsapp", "to": destino.lstrip("+")}
        if self.plantilla:
            mensaje.update(type="template", template={"name": self.plantilla, "language": {"code": self.idioma},
                           "components": [{"type": "body", "parameters": [{"type": "text", "text": texto}]}]})
        else:
            mensaje.update(type="text", text={"body": formatear_whatsapp(texto, self.dominio)})
        req = urllib.request.Request(f"{self.base}/{self.telefono_id}/messages", data=json.dumps(mensaje).encode(),
                                     headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15).read()


class CanalSMS:
    """SMS vía Vonage (https://dashboard.nexmo.com): 2 EUR de prueba gratis sin tarjeta ni app."""
    nombre = "sms"

    def __init__(self):
        self.api_key = os.environ["VONAGE_API_KEY"]
        self.api_secret = os.environ["VONAGE_API_SECRET"]
        self.remitente = os.getenv("VONAGE_FROM", "Nevvera")
        self.url = os.getenv("VONAGE_API_URL", "https://rest.nexmo.com/sms/json")

    def enviar(self, destino, texto, ts):
        cuerpo = {"api_key": self.api_key, "api_secret": self.api_secret,
                  "from": self.remitente, "to": destino.lstrip("+"), "text": texto,
                  "type": "unicode"}          # tildes y °C; sin esto llegan cambiados
        req = urllib.request.Request(self.url, data=json.dumps(cuerpo).encode(),
                                     headers={"Content-Type": "application/json"})
        resp = json.loads(urllib.request.urlopen(req, timeout=15).read())
        msg = (resp.get("messages") or [{}])[0]
        if msg.get("status") != "0":
            raise RuntimeError(msg.get("error-text", "Error al enviar SMS"))


REALES = {"correo": CanalSMTP, "whatsapp": CanalWhatsApp, "sms": CanalSMS}


def crear_canales(cfg):
    """simulado escribe en un archivo; real usa correo y WhatsApp (y SMS si hay clave de Vonage); o una lista de
    canales reales separados por coma, como "whatsapp" o "whatsapp,sms", para activar cada uno sin los demás."""
    if cfg.canales != "simulado":
        nombres = ["correo", "whatsapp"] if cfg.canales == "real" else [n.strip() for n in cfg.canales.split(",") if n.strip()]
        if cfg.canales == "real" and os.getenv("VONAGE_API_KEY"):
            nombres.append("sms")
        desconocidos = sorted(set(nombres) - set(REALES))
        if desconocidos or not nombres:
            raise ValueError(f"NEVVERA_CANALES no reconoce {', '.join(desconocidos) or 'un valor vacío'}: "
                             "use simulado, real o una lista de correo, whatsapp y sms")
        return {n: REALES[n]() for n in nombres}
    opciones = dict(max_bytes=cfg.outbox_max_mb * 1024 * 1024, conservar=cfg.outbox_conservar, dias=cfg.outbox_dias)
    c = {"correo": CanalArchivo("correo", cfg.outbox, **opciones), "whatsapp": CanalArchivo("whatsapp", cfg.outbox, **opciones)}
    if os.getenv("VONAGE_API_KEY"):
        c["sms"] = CanalArchivo("sms", cfg.outbox, **opciones)
    return c
