"""Pruebas de los canales reales contra servidores locales que imitan a Gmail y a Meta.

No prueban los servicios reales: eso requiere credenciales y, en WhatsApp, una plantilla aprobada por Meta."""
import email
import json
import socket
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email import policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from aiosmtpd.controller import Controller
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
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


def servidor_http(codigo=200, cuerpo=b"{}", al_recibir=None):
    recibidos = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers["Content-Length"])
            recibidos.append((self.path, dict(self.headers), json.loads(self.rfile.read(n))))
            if al_recibir:
                al_recibir()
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
    monkeypatch.delenv("WA_PLANTILLA", raising=False)
    monkeypatch.delenv("NEVVERA_DOMINIO", raising=False)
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
    assert cuerpo["to"] == "56900000002" and cuerpo["type"] == "text"
    assert "ALERTA CRÍTICA" in cuerpo["text"]["body"] and "Texto." in cuerpo["text"]["body"]


def test_whatsapp_formatea_urgencia_y_enlace_del_panel(whatsapp, monkeypatch):
    monkeypatch.setenv("NEVVERA_DOMINIO", "nevvera.ejemplo.cl")
    casos = [
        ("ALERTA CRÍTICA. Vitrina lleva 5min sobre 5°C. Confirme en el panel.", "CADENA DE FRÍO EN RIESGO"),
        ("ESCALADA, sin confirmar a los 10min. ALERTA CRÍTICA. Vitrina. Confirme en el panel.", "ALERTA ESCALADA"),
        ("PROBLEMA PERSISTENTE. Vitrina sigue sobre el límite. Revise el equipo y el panel.", "PROBLEMA PERSISTENTE"),
        ("SIN DATOS. Vitrina no reporta hace 5min. Confirme en el panel.", "EQUIPO SIN CONEXIÓN"),
        ("AVISO TEMPRANO. Vitrina sube. Confirme en el panel.", "TEMPERATURA EN ALZA"),
    ]
    canal = CanalWhatsApp()
    for i, (texto, esperado) in enumerate(casos):
        canal.enviar("+56900000002", texto, T0 + i)
        cuerpo = whatsapp[i][2]["text"]["body"]
        assert esperado in cuerpo and "https://nevvera.ejemplo.cl/" in cuerpo
        assert "Confirme en el panel." not in cuerpo and "Revise el equipo y el panel." not in cuerpo
    canal.enviar("+56900000002", "Mensaje libre", T0 + 10)
    assert whatsapp[-1][2]["text"]["body"] == "Mensaje libre"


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
    env.cerrar()


def test_si_whatsapp_falla_el_correo_igual_sale(tmp_path, smtp, monkeypatch):
    srv, _ = servidor_http(500)
    monkeypatch.setenv("WA_TOKEN", "t")
    monkeypatch.setenv("WA_PHONE_ID", "1")
    monkeypatch.setenv("WA_API_BASE", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.delenv("WA_PLANTILLA", raising=False)
    env = Entorno(tmp_path, canales="real")
    crear_excursion(env)
    assert len(smtp.sobres) == 1
    with env.db() as db:
        assert {n.canal: n.estado for n in db.scalars(select(Notificacion))} == {"correo": "ok", "whatsapp": "error"}
    assert "Enviada por correo" in env.c.get("/api/bitacora", headers=env.usuario()).json()[0]["texto"]
    env.cerrar()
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
    assert env.c.post("/api/consentimiento", json={"sms": True}, headers=env.usuario()).status_code == 200
    crear_excursion(env)
    assert len(recibidos) == 1 and recibidos[0][2]["to"] == "56900000002"
    with env.db() as db:
        assert {n.canal: n.estado for n in db.scalars(select(Notificacion))} == {"sms": "ok"}
    assert "Enviada por SMS" in env.c.get("/api/bitacora", headers=env.usuario()).json()[0]["texto"]
    env.cerrar()
    srv.shutdown()


def test_canal_lento_no_bloquea_la_ingesta_y_registra_notificacion(tmp_path, monkeypatch):
    """T-P4: un proveedor SMS lento no retrasa POST /api/lecturas y al terminar queda la Notificacion y la bitácora."""
    en_curso, liberar = threading.Event(), threading.Event()
    srv, recibidos = servidor_http(200, b'{"messages": [{"status": "0"}]}',
                                   al_recibir=lambda: (en_curso.set(), liberar.wait(timeout=5.0)))
    monkeypatch.setenv("VONAGE_API_KEY", "v-key")
    monkeypatch.setenv("VONAGE_API_SECRET", "v-sec")
    monkeypatch.setenv("VONAGE_API_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    env = Entorno(tmp_path, canales="sms")
    try:
        assert env.c.post("/api/consentimiento", json={"sms": True}, headers=env.usuario()).status_code == 200
        env.enviar(3, T0 - 3600, T0 - 30, lambda ts: 3.2)
        env.t = T0 + 16 * 60
        lecturas = [{"seq": 500 + j, "ts": T0 + j * 30, "temp_c": 7.5} for j in range(33)]

        t0 = time.perf_counter()
        r = env.c.post("/api/lecturas", json={"lecturas": lecturas}, headers=env.nodo(3))
        assert r.status_code == 200 and len(r.json()["alertas_nuevas"]) == 1
        assert time.perf_counter() - t0 < 0.5

        assert en_curso.wait(timeout=2.0)
        otra = env.c.post("/api/lecturas", json={"lecturas": [{"seq": 1, "ts": env.t, "temp_c": 3.0}]}, headers=env.nodo(1))
        assert otra.status_code == 200

        liberar.set()
        env.esperar_avisos()
        assert len(recibidos) == 1 and recibidos[0][2]["to"] == "56900000002"
        with env.db() as db:
            notis = db.scalars(select(Notificacion)).all()
            assert len(notis) == 1 and notis[0].canal == "sms" and notis[0].estado == "ok"
        assert "Enviada por SMS" in env.c.get("/api/bitacora", headers=env.usuario()).json()[0]["texto"]
        assert env.c.get("/api/bitacora/verificar", headers=env.usuario()).json()["integra"] is True
    finally:
        liberar.set()
        env.cerrar()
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


@pytest.mark.parametrize("host", [None, "", "  "])
def test_correo_sin_smtp_host_falla_al_arrancar(monkeypatch, host):
    """docker-compose.produccion.yml entrega SMTP_HOST vacío si falta en .env."""
    if host is None:
        monkeypatch.delenv("SMTP_HOST", raising=False)
    else:
        monkeypatch.setenv("SMTP_HOST", host)
    with pytest.raises(ValueError, match="SMTP_HOST"):
        crear_canales(Config(canales="correo"))


def test_smtp_tls_vacio_queda_activado(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.ejemplo.cl")
    monkeypatch.setenv("SMTP_TLS", "")
    assert CanalSMTP().tls is True
    monkeypatch.setenv("SMTP_TLS", "0")
    assert CanalSMTP().tls is False


def test_smtp_tls_acepta_true_y_rechaza_lo_que_no_entiende(monkeypatch):
    """Antes cualquier texto distinto de 1, también true, apagaba el cifrado sin avisar."""
    monkeypatch.setenv("SMTP_HOST", "smtp.ejemplo.cl")
    for valor, esperado in (("true", True), ("SI", True), ("false", False)):
        monkeypatch.setenv("SMTP_TLS", valor)
        assert CanalSMTP().tls is esperado
    monkeypatch.setenv("SMTP_TLS", "starttls")
    with pytest.raises(ValueError, match="SMTP_TLS"):
        CanalSMTP()


def certificado_de(nombre, tmp_path):
    clave = ec.generate_private_key(ec.SECP256R1())
    sujeto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nombre)])
    hoy = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(sujeto).issuer_name(sujeto).public_key(clave.public_key())
            .serial_number(1).not_valid_before(hoy - timedelta(days=1)).not_valid_after(hoy + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(nombre)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(clave, hashes.SHA256()))
    ruta = tmp_path / "cert.pem"
    ruta.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + clave.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return str(ruta)


def test_correo_no_se_envia_si_el_certificado_del_servidor_no_es_de_confianza(tmp_path, monkeypatch):
    ruta = certificado_de("localhost", tmp_path)
    contexto = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    contexto.load_cert_chain(ruta)
    rec, puerto = Recolector(), puerto_libre()
    ctl = Controller(rec, hostname="127.0.0.1", port=puerto, tls_context=contexto)
    ctl.start()
    try:
        monkeypatch.setenv("SMTP_HOST", "localhost")
        monkeypatch.setenv("SMTP_PORT", str(puerto))
        monkeypatch.setenv("SMTP_TLS", "1")
        with pytest.raises(ssl.SSLCertVerificationError):
            CanalSMTP().enviar("destino@ejemplo.cl", "ALERTA. Prueba.", T0)
        assert rec.sobres == []
        monkeypatch.setenv("SSL_CERT_FILE", ruta)              # con una autoridad conocida sí sale
        CanalSMTP().enviar("destino@ejemplo.cl", "ALERTA. Prueba.", T0)
        assert len(rec.sobres) == 1
    finally:
        ctl.stop()


# Rotación del archivo de avisos del modo simulado (brecha B8)

def lineas(ruta):
    with open(ruta, encoding="utf-8") as f:
        return [json.loads(linea) for linea in f]


def test_outbox_rota_por_tamano_y_conserva_solo_los_ultimos(tmp_path):
    from nevvera.canales import CanalArchivo
    ruta = str(tmp_path / "outbox.jsonl")
    canal = CanalArchivo("correo", ruta, max_bytes=300, conservar=2, dias=15)
    for i in range(40):
        canal.enviar("persona@ejemplo.cl", f"Aviso {i}", T0 + i)
    rotados = canal.rotados()
    assert len(rotados) == 2 and all(r[0] >= T0 for r in rotados)
    actual = lineas(ruta)
    assert actual[-1]["texto"] == "Aviso 39" and actual[0]["texto"] != "Aviso 0"
    assert all(len(open(r[1], "rb").read()) <= 300 + 100 for r in rotados)
    vistos = [aviso["texto"] for r in reversed(rotados) for aviso in lineas(r[1])]
    vistos.extend(aviso["texto"] for aviso in actual)
    assert vistos == [f"Aviso {i}" for i in range(40 - len(vistos), 40)]      # sin perder ni repetir los recientes


def test_outbox_rota_y_borra_por_antiguedad(tmp_path):
    from nevvera.canales import CanalArchivo
    ruta = str(tmp_path / "outbox.jsonl")
    canal = CanalArchivo("whatsapp", ruta, conservar=3, dias=15)
    canal.enviar("+56900000001", "Aviso viejo", T0)
    canal.enviar("+56900000001", "Aviso del día", T0 + 3600)
    assert canal.rotados() == []
    canal.enviar("+56900000001", "Aviso 16 días después", T0 + 16 * 86400)
    assert [aviso["texto"] for aviso in lineas(ruta)] == ["Aviso 16 días después"]
    assert [aviso["texto"] for aviso in lineas(canal.rotados()[0][1])] == ["Aviso viejo", "Aviso del día"]
    canal.enviar("+56900000001", "Aviso 32 días después", T0 + 32 * 86400)
    # El rotado a los 16 días tiene más de 15 días: se borró. Ningún aviso dura más de 30 días.
    textos = [aviso["texto"] for r in canal.rotados() for aviso in lineas(r[1])]
    textos.extend(aviso["texto"] for aviso in lineas(ruta))
    assert textos == ["Aviso 16 días después", "Aviso 32 días después"]
    otro = tmp_path / "outbox.jsonl.copia"            # archivos que no son rotados no se tocan
    otro.write_text("x")
    canal.enviar("+56900000001", "Otro", T0 + 33 * 86400)
    assert otro.exists()


def test_outbox_usa_la_configuracion(tmp_path, monkeypatch):
    monkeypatch.delenv("NEVVERA_CANALES", raising=False)
    monkeypatch.setenv("NEVVERA_OUTBOX_MAX_MB", "2")
    monkeypatch.setenv("NEVVERA_OUTBOX_CONSERVAR", "1")
    monkeypatch.setenv("NEVVERA_OUTBOX_DIAS", "7")
    cfg = Config.desde_entorno()
    cfg.outbox = str(tmp_path / "o.jsonl")
    canal = crear_canales(cfg)["correo"]
    assert (canal.max_bytes, canal.conservar, canal.dias) == (2 * 1024 * 1024, 1, 7)


def test_error_inesperado_en_hilo_de_aviso_queda_en_la_bitacora(env, monkeypatch):
    from nevvera import servicio
    monkeypatch.setattr(servicio, "despachar_aviso", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("falla en hilo")))
    aid = crear_excursion(env)
    bitacora = env.c.get("/api/bitacora", headers=env.usuario()).json()
    assert any(f"Alerta {aid}. Error al enviar aviso en segundo plano: falla en hilo" in e["texto"] for e in bitacora)
    assert env.c.get("/api/bitacora/verificar", headers=env.usuario()).json()["integra"] is True
