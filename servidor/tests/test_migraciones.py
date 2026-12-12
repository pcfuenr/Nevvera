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
    assert revision(motor) == "0012"
    assert diferencias(motor) == []


def test_migrar_dos_veces_no_cambia_nada(motor):
    migrar(motor)
    migrar(motor)
    assert revision(motor) == "0012" and diferencias(motor) == []


def test_la_0009_agrega_sms_desactivado_sin_cambiar_el_consentimiento_existente(motor):
    base_0001_con_un_local(motor)
    migrar(motor, "0008")
    with motor.begin() as c:
        c.execute(text("INSERT INTO usuario (id, nombre, consent_wa, key_hash) VALUES "
                       "(3, 'Persona existente', true, :k)"), {"k": sha("clave-existente")})
    migrar(motor)
    with motor.connect() as c:
        assert c.execute(text("SELECT consent_wa, consent_sms FROM usuario WHERE id = 3")).one() == (True, False)
    assert revision(motor) == "0012" and diferencias(motor) == []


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


def test_la_0011_pasa_cada_turno_a_un_horario_y_la_bajada_lo_devuelve(motor):
    base_0001_con_un_local(motor)
    migrar(motor, "0010")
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
        command.downgrade(cfg, "0010")
    with motor.connect() as c:
        filas = c.execute(text("SELECT usuario_id, turno FROM membresia ORDER BY usuario_id")).all()
    assert [tuple(f) for f in filas] == [(1, None), (2, 1), (3, 1)]       # 10:00 a 15:00 incluye el mediodía


def base_0006_con_totp_fernet(engine, clave):
    """Una base en 0006 con un dueño que tiene el secreto TOTP y uno pendiente cifrados con Fernet (AES-128)."""
    from cryptography.fernet import Fernet
    migrar(engine, "0006")
    f = Fernet(clave)
    with engine.begin() as c:
        c.execute(text("INSERT INTO usuario (id, nombre, consent_wa, key_hash, totp_secret, totp_pending) VALUES "
                       "(1, 'Dueña', false, :k1, :s, :p), (2, 'Sin TOTP', false, :k2, NULL, NULL)"),
                  {"k1": sha("clave-duena"), "k2": sha("clave-otra"), "s": f.encrypt(b"JBSWY3DPEHPK3PXP").decode(),
                   "p": f.encrypt(b"KRSXG5CTMVRXEZLU").decode()})


def secretos(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT totp_secret, totp_pending FROM usuario WHERE id = 1")).one()


def test_la_0007_vuelve_a_cifrar_los_secretos_totp_con_aes_256(motor, tmp_path):
    from cryptography.fernet import Fernet
    from nevvera import seguridad
    ruta = tmp_path / "nevvera.key"
    ruta.write_bytes(Fernet.generate_key())
    base_0006_con_totp_fernet(motor, ruta.read_bytes())
    migrar(motor, secret_key_file=str(ruta))
    cfg = Config(secret_key_file=str(ruta))
    secreto, pendiente = secretos(motor)
    assert secreto.startswith("v2.") and pendiente.startswith("v2.")
    assert seguridad.descifrar(cfg, secreto) == "JBSWY3DPEHPK3PXP" and seguridad.descifrar(cfg, pendiente) == "KRSXG5CTMVRXEZLU"
    # Bajar a 0006 deja los secretos como Fernet otra vez y volver a subir los recupera
    with motor.begin() as conexion:
        alembic_cfg = config_alembic()
        alembic_cfg.attributes.update(connection=conexion, secret_key_file=str(ruta))
        command.downgrade(alembic_cfg, "0006")
    secreto, _ = secretos(motor)
    assert not secreto.startswith("v2.") and Fernet(ruta.read_bytes()).decrypt(secreto.encode()) == b"JBSWY3DPEHPK3PXP"
    migrar(motor, secret_key_file=str(ruta))
    assert seguridad.descifrar(cfg, secretos(motor)[0]) == "JBSWY3DPEHPK3PXP"


def test_la_0007_no_cambia_nada_si_falta_la_clave(motor, tmp_path):
    from cryptography.fernet import Fernet
    base_0006_con_totp_fernet(motor, Fernet.generate_key())
    antes = secretos(motor)
    with pytest.raises(RuntimeError, match="archivo de clave"):
        migrar(motor, secret_key_file=str(tmp_path / "no-existe.key"))
    assert revision(motor) == "0006" and secretos(motor) == antes


def test_la_0007_sin_secretos_no_necesita_la_clave(motor, tmp_path):
    migrar(motor, secret_key_file=str(tmp_path / "no-existe.key"))
    assert revision(motor) == "0012" and not (tmp_path / "no-existe.key").exists()


def test_la_0012_completa_las_solicitudes_anteriores_sin_cambiar_su_estado(motor):
    """Las solicitudes previas reciben el detalle del flujo antiguo y un historial; las de un dueño pasan a la
    plataforma, y nadie pierde la posibilidad de recibir avisos por correo."""
    base_0001_con_un_local(motor)
    migrar(motor, "0011")
    with motor.begin() as c:
        c.execute(text("INSERT INTO solicitud_derecho (id, usuario_id, local_id, tipo, ts, estado, resuelta_ts, "
                       "resuelta_por_uid, motivo_rechazo) VALUES "
                       "(1, 2, 1, 'oposicion', 100, 'recibida', NULL, NULL, NULL), "
                       "(2, 2, 1, 'supresion', 200, 'rechazada', 300, 1, 'No procede'), "
                       "(3, 1, 1, 'rectificacion', 400, 'recibida', NULL, NULL, NULL)"))
    migrar(motor)
    with motor.connect() as c:
        filas = c.execute(text("SELECT id, estado, responsable, detalle FROM solicitud_derecho ORDER BY id")).all()
        eventos = c.execute(text("SELECT solicitud_id, estado, actor, texto FROM solicitud_evento ORDER BY id")).all()
        correo = c.execute(text("SELECT DISTINCT avisos_correo FROM membresia")).scalars().all()
    assert [(f.id, f.estado, f.responsable) for f in filas] == [
        (1, "recibida", "local"), (2, "rechazada", "local"), (3, "recibida", "plataforma")]
    assert '"tratamientos": ["whatsapp", "sms"]' in filas[0].detalle and '"anterior": true' in filas[2].detalle
    assert [tuple(e) for e in eventos] == [
        (1, "recibida", "usuario:2", None), (2, "recibida", "usuario:2", None),
        (2, "rechazada", "usuario:1", "No procede"), (3, "recibida", "usuario:1", None)]
    assert correo == [True]
    assert diferencias(motor) == []
