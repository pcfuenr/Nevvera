"""Entorno de pruebas: API real con base SQLite temporal y un reloj que las pruebas controlan."""
import json
import math
import os
import random
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nevvera.api import crear_app          # noqa: E402
from nevvera.config import Config          # noqa: E402

T0 = 1730127600          # 2024-10-28 15:00 UTC = 12:00 en Santiago, turno 1


def ruido(sd, semilla):
    r = random.Random(semilla)
    return lambda: r.gauss(0, sd)


class Entorno:
    def __init__(self, tmp_path, outbox=None, url=None, **cfg_extra):
        self.t = T0
        url = url or os.getenv("NEVVERA_TEST_DB", f"sqlite:///{tmp_path}/t.db")     # con NEVVERA_TEST_DB las pruebas corren en PostgreSQL
        if url.startswith("postgresql"):
            from sqlalchemy import create_engine, text
            from nevvera.modelos import Base
            e = create_engine(url)
            Base.metadata.drop_all(e)
            with e.begin() as c:                # sin esto Alembic cree que la base ya está migrada
                c.execute(text("DROP TABLE IF EXISTS alembic_version"))
            e.dispose()
        self.cfg = Config(database_url=url, dev=True, watchdog_segundos=0,
                          outbox=outbox or str(tmp_path / "outbox.jsonl"), **cfg_extra)
        self.app = crear_app(self.cfg, reloj=lambda: self.t)
        self.c = TestClient(self.app)
        self.seq = {1: 0, 2: 0, 3: 0, 4: 0}
        self.ultimo = {}

    def nodo(self, i):
        return {"Authorization": f"Bearer nodo-e{i}-demo"}

    def usuario(self, quien="encargado1"):
        return {"x-api-key": f"{quien}-demo"}

    def enviar(self, i, desde, hasta, f, paso=30, esperar=True):
        """Envía lecturas del equipo i entre dos horas, con la temperatura que entregue f(ts)."""
        lect, ts = [], desde
        while ts <= hasta:
            lect.append({"seq": self.seq[i], "ts": ts, "temp_c": round(f(ts), 2)})
            self.seq[i] += 1
            ts += paso
        if lect:
            self.ultimo[i] = lect[-1]["ts"]
        resp = None
        for k in range(0, len(lect), 2000):
            resp = self.c.post("/api/lecturas", json={"lecturas": lect[k:k + 2000]}, headers=self.nodo(i))
            assert resp.status_code == 200, resp.text
        if esperar:
            self.esperar_avisos()
        return resp.json()

    def mantener(self, i, f):
        """Sigue enviando lecturas del equipo i hasta la hora actual del reloj de pruebas."""
        return self.enviar(i, self.ultimo[i] + 30, self.t, f)

    def estado(self, quien="encargado1"):
        return self.c.get("/api/estado", headers=self.usuario(quien)).json()

    def esperar_avisos(self, timeout=10.0):
        assert self.app.state.esperar_avisos(timeout), "Los avisos en segundo plano no terminaron a tiempo"

    def cerrar(self):
        self.app.state.detener_avisos()
        self.app.state.engine.dispose()

    def outbox(self):
        self.esperar_avisos()
        ruta = self.cfg.outbox
        if not os.path.exists(ruta):
            return []
        with open(ruta, encoding="utf-8") as f:
            return [json.loads(l) for l in f]

    def db(self):
        return Session(self.app.state.engine)

    def temp_normal(self, base=3.2, sd=0.15, semilla=1):
        r = random.Random(semilla)
        return lambda ts: base + 0.1 * math.sin(ts / 86400 * 2 * math.pi) + r.gauss(0, sd)


@pytest.fixture
def env(tmp_path):
    e = Entorno(tmp_path)
    yield e
    e.cerrar()                          # drena avisos y libera conexiones (en PostgreSQL evita tope de clientes)


@pytest.fixture
def env_corto(tmp_path):
    """Línea base de 24 horas, para pruebas de deriva más rápidas."""
    e = Entorno(tmp_path, base_horas=24)
    yield e
    e.cerrar()
