"""Pruebas de los canales reales contra servidores locales que imitan a Gmail y a Meta.

No prueban los servicios reales: eso requiere credenciales y, en WhatsApp, una plantilla aprobada por Meta."""
import email
import json
import socket
import threading
from email import policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from aiosmtpd.controller import Controller
from sqlalchemy import select

from nevvera.canales import CanalSMTP, CanalSMS, CanalWhatsApp, crear_canales
from nevvera.config import Config
from nevvera.modelos import Notificacion
from tests.conftest import Entorno, T0
from tests.test_alertas import crear_excursion


def puerto_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Recolector:
    def __init__(self):
        self.sobres = []

    async def handle_DATA(self, server, session, envelope):
        self.sobres.append(envelope)
        return "250 OK"


@pytest.fixture
def smtp(monkeypatch):
    rec, puerto = Recolector(), puerto_libre()
    ctl = Controller(rec, hostname="127.0.0.1", port=puerto)
    ctl.start()
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", str(puerto))
    monkeypatch.setenv("SMTP_TLS", "0")
    monkeypatch.setenv("SMTP_FROM", "alertas@nevvera.ejemplo.cl")
    yield rec
    ctl.stop()


def servidor_http(codigo=200, cuerpo=b"{}"):
    recibidos = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers["Content-Length"])
            recibidos.append((self.path, dict(self.headers), json.loads(self.rfile.read(n))))
            self.send_response(codigo)
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, recibidos


@pytest.fixture
def whatsapp(monkeypatch):
    srv, recibidos = servidor_http()
    monkeypatch.setenv("WA_TOKEN", "token-de-prueba")
    monkeypatch.setenv("WA_PHONE_ID", "12345")
    monkeypatch.setenv("WA_API_BASE", f"http://127.0.0.1:{srv.server_address[1]}")
    yield recibidos
    srv.shutdown()


def test_correo_real_llega_al_servidor_smtp_con_tildes_y_destinatario(smtp):
    CanalSMTP().enviar("destino@ejemplo.cl", "ALERTA CRÍTICA. Vitrina de carnes lleva 16min sobre 5°C.", T0)
    assert len(smtp.sobres) == 1
    s = smtp.sobres[0]
    msg = email.message_from_bytes(s.content, policy=policy.default)
    assert s.rcpt_tos == ["destino@ejemplo.cl"] and msg["From"] == "alertas@nevvera.ejemplo.cl"
    assert msg["Subject"].startswith("Nevvera: ALERTA CRÍTICA")
    assert "16min sobre 5°C" in msg.get_content()


def test_whatsapp_envia_texto_con_el_token_y_el_telefono_sin_signo_mas(whatsapp):
    CanalWhatsApp().enviar("+56900000002", "ALERTA CRÍTICA. Texto.", T0)
    ruta, cabeceras, cuerpo = whatsapp[0]
    assert ruta == "/12345/messages" and cabeceras["Authorization"] == "Bearer token-de-prueba"
    assert cuerpo["to"] == "56900000002" and cuerpo["type"] == "text" and cuerpo["text"]["body"].startswith("ALERTA")


def test_whatsapp_con_plantilla_pasa_el_texto_como_variable(whatsapp, monkeypatch):
    monkeypatch.setenv("WA_PLANTILLA", "alerta_nevvera")
    CanalWhatsApp().enviar("+56900000002", "ALERTA CRÍTICA. Texto.", T0)
    cuerpo = whatsapp[0][2]
    assert cuerpo["type"] == "template" and cuerpo["template"]["name"] == "alerta_nevvera"
    assert cuerpo["template"]["components"][0]["parameters"][0]["text"] == "ALERTA CRÍTICA. Texto."


def test_whatsapp_falla_si_el_servicio_responde_error(monkeypatch):
    srv, _ = servidor_http(500)
    monkeypatch.setenv("WA_TOKEN", "t")
    monkeypatch.setenv("WA_PHONE_ID", "1")
    monkeypatch.setenv("WA_API_BASE", f"http://127.0.0.1:{srv.server_address[1]}")
    with pytest.raises(Exception):
        CanalWhatsApp().enviar("+56900000002", "texto", T0)
    srv.shutdown()


def test_alerta_completa_con_canales_reales_llega_por_correo_y_whatsapp(tmp_path, smtp, whatsapp):
    env = Entorno(tmp_path, canales="real")
    crear_excursion(env)
    assert len(smtp.sobres) == 1 and smtp.sobres[0].rcpt_tos == ["usuario2@ejemplo.cl"]
    assert len(whatsapp) == 1 and whatsapp[0][2]["to"] == "56900000002"
    assert "ALERTA CRÍTICA" in whatsapp[0][2]["text"]["body"]
    with env.db() as db:
        assert {n.canal: n.estado for n in db.scalars(select(Notificacion))} == {"correo": "ok", "whatsapp": "ok"}
    env.app.state.engine.dispose()


def test_si_whatsapp_falla_el_correo_igual_sale(tmp_path, smtp, monkeypatch):
    srv, _ = servidor_http(500)
    monkeypatch.setenv("WA_TOKEN", "t")
    monkeypatch.setenv("WA_PHONE_ID", "1")
    monkeypatch.setenv("WA_API_BASE", f"http://127.0.0.1:{srv.server_address[1]}")
    env = Entorno(tmp_path, canales="real")
    crear_excursion(env)
    assert len(smtp.sobres) == 1
    with env.db() as db:
        assert {n.canal: n.estado for n in db.scalars(select(Notificacion))} == {"correo": "ok", "whatsapp": "error"}
    assert "Enviada por correo" in env.c.get("/api/bitacora", headers=env.usuario()).json()[0]["texto"]
    env.app.state.engine.dispose()
    srv.shutdown()


def test_sms_envia_por_vonage_y_falla_si_status_no_es_cero(monkeypatch):
    srv_ok, recibidos = servidor_http(200, b'{"messages": [{"status": "0", "message-id": "m1"}]}')
    monkeypatch.setenv("VONAGE_API_KEY", "v-key")
    monkeypatch.setenv("VONAGE_API_SECRET", "v-sec")
    monkeypatch.setenv("VONAGE_API_URL", f"http://127.0.0.1:{srv_ok.server_address[1]}")
    CanalSMS().enviar("+56900000002", "ALERTA CRÍTICA. Texto.", T0)
    assert recibidos[0][2] == {"api_key": "v-key", "api_secret": "v-sec", "from": "Nevvera",
                               "to": "56900000002", "text": "ALERTA CRÍTICA. Texto.", "type": "unicode"}
    srv_ok.shutdown()

    srv_err, _ = servidor_http(200, b'{"messages": [{"status": "29", "error-text": "Non White-listed Destination"}]}')
    monkeypatch.setenv("VONAGE_API_URL", f"http://127.0.0.1:{srv_err.server_address[1]}")
    with pytest.raises(RuntimeError, match="Non White-listed Destination"):
        CanalSMS().enviar("+56900000002", "texto", T0)
    srv_err.shutdown()


def test_alerta_en_modo_sms_envia_y_registra_en_bitacora(tmp_path, monkeypatch):
    srv, recibidos = servidor_http(200, b'{"messages": [{"status": "0"}]}')
    monkeypatch.setenv("VONAGE_API_KEY", "v-key")
    monkeypatch.setenv("VONAGE_API_SECRET", "v-sec")
    monkeypatch.setenv("VONAGE_API_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    env = Entorno(tmp_path, canales="sms")
    crear_excursion(env)
    assert len(recibidos) == 1 and recibidos[0][2]["to"] == "56900000002"
    with env.db() as db:
        assert {n.canal: n.estado for n in db.scalars(select(Notificacion))} == {"sms": "ok"}
    assert "Enviada por SMS" in env.c.get("/api/bitacora", headers=env.usuario()).json()[0]["texto"]
    env.app.state.engine.dispose()
    srv.shutdown()


def test_canales_por_lista_sin_exigir_los_demas(monkeypatch):
    """Con NEVVERA_CANALES=whatsapp,sms no hace falta configurar el correo."""
    for v in ("SMTP_HOST", "VONAGE_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("WA_TOKEN", "t")
    monkeypatch.setenv("WA_PHONE_ID", "1")
    assert set(crear_canales(Config(canales="whatsapp"))) == {"whatsapp"}
    monkeypatch.setenv("VONAGE_API_KEY", "k")
    monkeypatch.setenv("VONAGE_API_SECRET", "s")
    assert set(crear_canales(Config(canales="whatsapp, sms"))) == {"whatsapp", "sms"}
    with pytest.raises(ValueError, match="wsp"):
        crear_canales(Config(canales="whatsapp,wsp"))
