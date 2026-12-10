"""Pruebas del script de medición de latencia punta a punta hasta el teléfono (T-P5)."""
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import uvicorn

from nevvera.api import crear_app
from nevvera.config import Config

SCRIPT = Path(__file__).resolve().parents[2] / "mediciones" / "latencia_telefono" / "medir_latencia_telefono.py"
spec = importlib.util.spec_from_file_location("medir_latencia_telefono", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_parsear_recepcion_admite_cronometro_segundos_hora_y_fallo():
    ts = datetime(2026, 12, 10, 23, 59, 58, 500000).timestamp()

    assert mod.parsear_recepcion("", ts, elapsed_s=3.4567) == (3.457, "cronometro")
    assert mod.parsear_recepcion("4,25", ts) == (4.25, "manual_s")
    assert mod.parsear_recepcion("4.5", ts) == (4.5, "manual_s")
    assert mod.parsear_recepcion("00:00:02", ts) == (3.5, "hora_celular")           # cruce de medianoche
    assert mod.parsear_recepcion("23:59:58", ts) == (0.0, "hora_celular")           # reloj truncado al segundo
    assert mod.parsear_recepcion("fallo", ts) == (None, "fallo")

    with pytest.raises(ValueError):
        mod.parsear_recepcion("", ts, elapsed_s=None)
    with pytest.raises(ValueError):
        mod.parsear_recepcion("-1", ts)
    with pytest.raises(ValueError):
        mod.parsear_recepcion("23:59:40", ts)
    with pytest.raises(ValueError):
        mod.parsear_recepcion("99:99:99", ts)
    with pytest.raises(ValueError):
        mod.parsear_recepcion("hola", ts)


def test_resumir_y_texto_calculan_p50_p95_y_cumplimiento():
    muestras = [
        {"n": i, "alerta_id": i, "hora_envio": "20:00:00.000", "latencia_api_s": 0.02,
         "latencia_servidor_s": 0.25, "estado_servidor": "ok", "latencia_telefono_s": float(i),
         "entregada": True, "fuente": "cronometro"}
        for i in range(1, 21)
    ]
    r = mod.resumir(muestras)
    assert r["muestras"] == 20 and r["entregadas"] == 20 and r["fallidas"] == 0
    assert r["telefono_p50_s"] == 11.0 and r["telefono_p95_s"] == 19.0 and r["telefono_max_s"] == 20.0
    assert r["cumple"] is True
    txt = mod.texto(r, muestras, generado="10/12/2026 20:00")
    assert "CUMPLE la meta de 60 s" in txt and "p95 19.000 s" in txt and "0.161 s" in txt

    # Si falla una entrega o supera 60 s, no cumple.
    muestras_fallo = [*muestras[:19], {**muestras[19], "latencia_telefono_s": None, "entregada": False, "fuente": "fallo"}]
    assert mod.resumir(muestras_fallo)["cumple"] is False
    muestras_lentas = [{**m, "latencia_telefono_s": 65.0} for m in muestras]
    assert mod.resumir(muestras_lentas)["cumple"] is False
    with pytest.raises(ValueError):
        mod.resumir([])


def test_medir_contra_servidor_local_con_canal_sms_simulado(tmp_path, monkeypatch):
    recibidos = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers["Content-Length"])
            recibidos.append(json.loads(self.rfile.read(n)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"messages": [{"status": "0", "message-id": "m1"}]}')

        def log_message(self, *a):
            pass

    sms_srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=sms_srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("VONAGE_API_KEY", "k-prueba")
    monkeypatch.setenv("VONAGE_API_SECRET", "s-prueba")
    monkeypatch.setenv("VONAGE_API_URL", f"http://127.0.0.1:{sms_srv.server_address[1]}")

    db_url = f"sqlite:///{tmp_path / 'lat.db'}"
    mod.sembrar_local(db_url, "+56912345678", muestras=3).dispose()
    cfg = Config(database_url=db_url, canales="sms", dev=False, watchdog_segundos=0,
                 secret_key_file=str(tmp_path / "nevvera.key"))
    app = crear_app(cfg)
    puerto = mod.puerto_libre()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        base_url = f"http://127.0.0.1:{puerto}"
        mod.esperar_servidor(base_url, timeout_s=10.0)
        respuestas = iter(["2.1", "2.4", "2.8"])
        muestras = mod.medir_contra_servidor(
            base_url, muestras=3, canal="sms", modo="cronometro", pausa_s=0.0,
            entrada_fn=lambda _: next(respuestas), imprimir=lambda *_: None,
        )
        assert len(muestras) == 3 and len(recibidos) == 3
        assert all(m["estado_servidor"] == "ok" and m["entregada"] for m in muestras)
        assert all(r["to"] == "56912345678" for r in recibidos)
        r = mod.resumir(muestras)
        assert r["cumple"] is True and r["telefono_p95_s"] == 2.8
    finally:
        server.should_exit = True
        hilo.join(timeout=5.0)
        app.state.detener_avisos()
        app.state.engine.dispose()
        sms_srv.shutdown()
