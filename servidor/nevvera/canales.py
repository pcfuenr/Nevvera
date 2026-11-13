"""Canales de aviso. En modo simulado escriben un archivo, en modo real usan SMTP y la API de WhatsApp.

Los canales reales (CanalSMTP y CanalWhatsApp) están escritos pero NO se han probado contra servicios
reales: requieren credenciales, y WhatsApp Business pide verificar la empresa y aprobar plantillas.
"""
import json
import os
import smtplib
import threading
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

    def enviar(self, destino, texto, ts):
        msg = EmailMessage()
        msg["Subject"] = "Nevvera: " + texto.split(".")[0]
        msg["From"] = self.remitente
        msg["To"] = destino
        msg.set_content(texto)
        with smtplib.SMTP(self.host, self.puerto, timeout=15) as s:
            s.starttls()
            if self.usuario:
                s.login(self.usuario, self.clave)
            s.send_message(msg)


class CanalWhatsApp:
    nombre = "whatsapp"

    def __init__(self):
        self.token = os.environ["WA_TOKEN"]
        self.telefono_id = os.environ["WA_PHONE_ID"]

    def enviar(self, destino, texto, ts):
        cuerpo = json.dumps({"messaging_product": "whatsapp", "to": destino, "type": "text",
                             "text": {"body": texto}}).encode()
        req = urllib.request.Request(f"https://graph.facebook.com/v20.0/{self.telefono_id}/messages", data=cuerpo,
                                     headers={"Authorization": "Bearer " + self.token,
                                              "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15).read()


def crear_canales(cfg):
    if cfg.canales == "real":
        return {"correo": CanalSMTP(), "whatsapp": CanalWhatsApp()}
    return {"correo": CanalArchivo("correo", cfg.outbox), "whatsapp": CanalArchivo("whatsapp", cfg.outbox)}
