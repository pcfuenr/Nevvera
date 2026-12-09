"""Pruebas de las migraciones de Alembic (pendiente A7): el esquema que crean coincide con los modelos, una base
anterior conserva sus datos y la 0002 traspasa el rol y el turno de cada usuario a su Membresía."""
import os

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from nevvera.api import crear_app
from nevvera.bd import config_alembic, migrar
from nevvera.config import Config
from nevvera.modelos import Base
from nevvera.servicio import sha

from alembic import command


@pytest.fixture
def motor(tmp_path):
    """Motor sobre una base vacía: SQLite temporal, o la de NEVVERA_TEST_DB si está definida."""
    url = os.getenv("NEVVERA_TEST_DB", f"sqlite:///{tmp_path}/m.db")
    e = create_engine(url)
    if url.startswith("postgresql"):
        with e.begin() as c:
            c.execute(text("DROP SCHEMA public CASCADE"))
            c.execute(text("CREATE SCHEMA public"))
    yield e
    e.dispose()


def diferencias(engine):
    with engine.connect() as c:
        return compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata)


def revision(engine):
    with engine.connect() as c:
        return MigrationContext.configure(c).get_current_revision()


def test_las_migraciones_crean_exactamente_el_esquema_de_los_modelos(motor):
    migrar(motor)
    assert revision(motor) == "0007"
    assert diferencias(motor) == []


def test_migrar_dos_veces_no_cambia_nada(motor):
    migrar(motor)
    migrar(motor)
    assert revision(motor) == "0007" and diferencias(motor) == []


def test_0004_asigna_solicitudes_anteriores_solo_si_el_local_es_inequivoco(motor):
    base_0001_con_un_local(motor)
    migrar(motor, "0003")
    with motor.begin() as c:
        c.execute(text("INSERT INTO solicitud_derecho (id, usuario_id, tipo, ts, estado) VALUES "
                       "(1, 1, 'rectificacion', 50, 'recibida'), "
                       "(2, 2, 'supresion', 100, 'recibida'), (3, 2, 'oposicion', 200, 'recibida')"))
        c.execute(text("INSERT INTO local (id, nombre) VALUES (2, 'Segundo local')"))
        c.execute(text("INSERT INTO membresia (usuario_id, local_id, rol, activa, desde) VALUES (2, 2, 'lectura', true, 100)"))
    migrar(motor)
    with motor.connect() as c:
        filas = c.execute(text("SELECT id, local_id FROM solicitud_derecho ORDER BY id")).all()
    assert [tuple(f) for f in filas] == [(1, 1), (2, None), (3, None)]


def base_0001_con_un_local(engine):
    """Una base en el esquema anterior a la Membresía, con el rol y el turno guardados en el usuario."""
    migrar(engine, "0001")
    with engine.begin() as c:
        c.execute(text("INSERT INTO local (id, nombre) VALUES (1, 'Carnicería vieja')"))
        c.execute(text("INSERT INTO usuario (id, local_id, rol, nombre, consent_wa, turno, key_hash) VALUES "
                       "(1, 1, 'dueno', 'Dueña', false, NULL, :k1), (2, 1, 'encargado', 'Turno noche', true, 2, :k2)"),
                  {"k1": sha("clave-duena"), "k2": sha("clave-noche")})


def test_la_0002_traspasa_rol_y_turno_a_la_membresia(motor):
    base_0001_con_un_local(motor)
    migrar(motor, "0002")
    with motor.connect() as c:
        filas = c.execute(text("SELECT usuario_id, local_id, rol, turno, activa FROM membresia ORDER BY usuario_id")).all()
    assert [tuple(f) for f in filas] == [(1, 1, "dueno", None, True), (2, 1, "encargado", 2, True)]
    assert {"local_id", "rol", "turno"}.isdisjoint({c["name"] for c in inspect(motor).get_columns("usuario")})
    migrar(motor)
    assert diferencias(motor) == []


def test_una_base_migrada_sigue_funcionando_con_la_aplicacion(motor, tmp_path):
    base_0001_con_un_local(motor)
    url = motor.url.render_as_string(hide_password=False)
    app = crear_app(Config(database_url=url, watchdog_segundos=0, outbox=str(tmp_path / "o.jsonl")))
    from fastapi.testclient import TestClient
    c = TestClient(app)
    yo = c.get("/api/yo", headers={"x-api-key": "clave-noche"}).json()
    assert (yo["rol"], yo["local"]) == ("encargado", "Carnicería vieja")
    app.state.engine.dispose()


def test_bajar_a_0001_y_volver_a_subir_conserva_a_las_personas(motor):
    base_0001_con_un_local(motor)
    migrar(motor)
    cfg = config_alembic()
    with motor.begin() as c:
        cfg.attributes["connection"] = c
        command.downgrade(cfg, "0001")
    with motor.connect() as c:
        assert [tuple(f) for f in c.execute(text("SELECT id, rol, turno FROM usuario ORDER BY id"))] == [
            (1, "dueno", None), (2, "encargado", 2)]
    migrar(motor)
    assert diferencias(motor) == []


def test_la_0007_pasa_cada_turno_a_un_horario_y_la_bajada_lo_devuelve(motor):
    base_0001_con_un_local(motor)
    migrar(motor, "0006")
    with motor.begin() as c:
        c.execute(text("INSERT INTO usuario (id, nombre, consent_wa, key_hash) VALUES (3, 'Turno día', false, :k)"),
                  {"k": sha("clave-dia")})
        c.execute(text("INSERT INTO membresia (usuario_id, local_id, rol, turno, activa, desde) VALUES "
                       "(3, 1, 'encargado', 1, true, 0)"))
    migrar(motor)
    with motor.connect() as c:
        filas = c.execute(text("SELECT usuario_id, horario_desde, horario_hasta FROM membresia ORDER BY usuario_id")).all()
    assert [tuple(f) for f in filas] == [(1, None, None), (2, 1200, 480), (3, 480, 1200)]
    assert "turno" not in {c["name"] for c in inspect(motor).get_columns("membresia")}
    cfg = config_alembic()
    with motor.begin() as c:
        cfg.attributes["connection"] = c
        c.execute(text("UPDATE membresia SET horario_desde = 600, horario_hasta = 900 WHERE usuario_id = 2"))
        command.downgrade(cfg, "0006")
    with motor.connect() as c:
        filas = c.execute(text("SELECT usuario_id, turno FROM membresia ORDER BY usuario_id")).all()
    assert [tuple(f) for f in filas] == [(1, None), (2, 1), (3, 1)]       # 10:00 a 15:00 incluye el mediodía
