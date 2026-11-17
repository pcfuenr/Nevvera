"""Canales de aviso. En modo simulado escriben un archivo, en modo real usan SMTP y la API de WhatsApp.

Los canales reales (CanalSMTP y CanalWhatsApp) se probaron contra servidores locales que imitan al
servicio (formato del mensaje, cabeceras y flujo completo). NO se han probado contra Gmail ni contra Meta: eso
requiere credenciales, y WhatsApp Business pide verificar la empresa y aprobar una plantilla.
"""
import json
import os
import smtplib
import threading
import urllib.error
import urllib.request
from email.message import EmailMessage


class CanalArchivo:
    """Canal simulado. Agrega una línea JSON por mensaje al archivo de salida."""
    _lock = threading.Lock()

    def __init__(self, nombre, ruta):
        self.nombre = nombre
        self.ruta = ruta

    def enviar(self, destino, texto, ts):
        linea = json.dumps({"canal": self.nombre, "destino": destino, "texto": texto, "ts": ts}, ensure_ascii=False)
        with self._lock, open(self.ruta, "a", encoding="utf-8") as f:
            f.write(linea + "\n")


class CanalSMTP:
    nombre = "correo"

    def __init__(self):
        self.host = os.environ["SMTP_HOST"]
        self.puerto = int(os.getenv("SMTP_PORT", "587"))
        self.usuario = os.getenv("SMTP_USER")
        self.clave = os.getenv("SMTP_PASS")
        self.remitente = os.getenv("SMTP_FROM", self.usuario or "nevvera@localhost")
        self.tls = os.getenv("SMTP_TLS", "1") == "1"       # 0 solo para probar con un servidor local sin TLS

    def enviar(self, destino, texto, ts):
        msg = EmailMessage()
        msg["Subject"] = "Nevvera: " + texto.split(".")[0]
        msg["From"] = self.remitente
        msg["To"] = destino
        msg.set_content(texto)
        with smtplib.SMTP(self.host, self.puerto, timeout=15) as s:
            if self.tls:
                s.starttls()
            if self.usuario:
                s.login(self.usuario, self.clave)
            s.send_message(msg)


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

    def enviar(self, destino, texto, ts):
        mensaje = {"messaging_product": "whatsapp", "to": destino.lstrip("+")}
        if self.plantilla:
            mensaje.update(type="template", template={"name": self.plantilla, "language": {"code": self.idioma},
                           "components": [{"type": "body", "parameters": [{"type": "text", "text": texto}]}]})
        else:
            mensaje.update(type="text", text={"body": texto})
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
    c = {"correo": CanalArchivo("correo", cfg.outbox), "whatsapp": CanalArchivo("whatsapp", cfg.outbox)}
    if os.getenv("VONAGE_API_KEY"):
        c["sms"] = CanalArchivo("sms", cfg.outbox)
    return c
