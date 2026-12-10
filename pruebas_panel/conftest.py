"""Levanta el servidor de verdad (uvicorn, modo demo, SQLite temporal, avisos simulados) y un navegador headless."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

SERVIDOR = Path(__file__).resolve().parent.parent / "servidor"


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def url(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("panel")
    puerto = puerto_libre()
    entorno = {**os.environ,
               "NEVVERA_DEV": "1",
               "NEVVERA_CANALES": "simulado",             # nunca a Gmail ni a Meta
               "DATABASE_URL": f"sqlite:///{(tmp / 'nevvera.db').as_posix()}",
               "NEVVERA_OUTBOX": str(tmp / "outbox.jsonl"),
               "NEVVERA_SECRET_KEY_FILE": str(tmp / "nevvera.key")}
    log = open(tmp / "uvicorn.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "nevvera.main:app", "--port", str(puerto),
                             "--workers", "1"], cwd=SERVIDOR, env=entorno, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{puerto}"
    for _ in range(120):
        try:
            urllib.request.urlopen(base + "/api/salud", timeout=1)
            break
        except OSError:
            if proc.poll() is not None:
                break
            time.sleep(0.25)
    else:
        proc.kill()
    if proc.poll() is not None:
        log.close()
        pytest.fail("El servidor no partió:\n" + (tmp / "uvicorn.log").read_text())
    yield base
    proc.terminate()
    proc.wait(10)
    log.close()


@pytest.fixture(scope="session")
def navegador():
    with sync_playwright() as p:
        ver = os.getenv("PANEL_VER") == "1"            # PANEL_VER=1 muestra el navegador, más lento
        nav = p.chromium.launch(headless=not ver, slow_mo=300 if ver else 0)
        yield nav
        nav.close()


@pytest.fixture
def pagina(navegador, url):
    ctx = navegador.new_context(base_url=url, locale="es-CL", viewport={"width": 390, "height": 844})   # celular
    pag = ctx.new_page()
    errores = []
    pag.on("pageerror", lambda e: errores.append(str(e)))
    yield pag
    ctx.close()
    assert errores == [], f"Errores de JavaScript en el panel: {errores}"


def post(url, ruta, cuerpo, cabeceras):
    req = urllib.request.Request(url + ruta, data=json.dumps(cuerpo).encode(), method="POST",
                                 headers={"content-type": "application/json", **cabeceras})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())
