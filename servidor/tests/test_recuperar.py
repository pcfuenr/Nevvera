"""Recuperar el acceso de un dueño que perdió el autenticador (T-N1)."""
import pyotp
import pytest
from sqlalchemy import select

from nevvera import recuperar, servicio
from nevvera.modelos import Evento, Membresia, SesionAcceso, Usuario
from tests.test_coherencia_e1 import preparar


def id_dueno(env):
    with env.db() as db:
        return db.scalars(select(Membresia.usuario_id).where(Membresia.rol == "dueno")).one()


def recuperar_ahora(env, persona):
    with env.app.state.escribir() as db:
        return recuperar.recuperar_dueno(db, persona, env.t)


def test_recuperar_anula_totp_cambia_clave_y_cierra_sesiones(env, tmp_path):
    secret, sesion = preparar(env, tmp_path)
    env.cfg.dev = False                        # fuera de demo el dueño sin TOTP solo puede volver a enrolarse
    clave = recuperar_ahora(env, id_dueno(env))
    # La sesión abierta y la clave anterior ya no sirven, aunque se tenga el código del autenticador perdido
    assert env.c.get("/api/yo", headers=sesion).status_code == 401
    env.t += 30
    assert env.c.post("/api/auth/sesion", json={"clave": "dueno-demo", "codigo": pyotp.TOTP(secret).at(env.t)}).status_code == 401
    # Con la clave nueva entra sin código, y el panel le exige activar otra vez la verificación
    r = env.c.post("/api/auth/sesion", json={"clave": clave})
    assert r.status_code == 200
    h = {"x-api-key": r.json()["token"]}
    yo = env.c.get("/api/yo", headers=h).json()
    assert not yo["dos_pasos"] and yo["requiere_dos_pasos"]
    assert env.c.get("/api/estado", headers=h).status_code == 403
    nuevo = env.c.post("/api/auth/totp/preparar", headers=h).json()["secreto"]
    assert nuevo != secret
    assert env.c.post("/api/auth/totp/activar", headers=h, json={"codigo": pyotp.TOTP(nuevo).at(env.t)}).status_code == 200


def test_recuperar_queda_en_la_bitacora_sin_el_nombre(env, tmp_path):
    preparar(env, tmp_path)
    persona = id_dueno(env)
    recuperar_ahora(env, persona)
    with env.db() as db:
        e = db.scalars(select(Evento).order_by(Evento.n.desc())).first()
        nombre = db.get(Usuario, persona).nombre
        assert e.tipo == "Seguridad" and e.actor == "Administración" and e.local_id is not None
        assert f"N.º {persona}" in e.texto and nombre not in e.texto
        assert servicio.verificar_bitacora(db)["integra"]


def test_recuperar_levanta_el_bloqueo_por_intentos(env, tmp_path):
    preparar(env, tmp_path)
    for _ in range(5):
        env.c.post("/api/auth/sesion", json={"clave": "dueno-demo", "codigo": "000000"})
    clave = recuperar_ahora(env, id_dueno(env))
    assert env.c.post("/api/auth/sesion", json={"clave": clave}).status_code == 200


def test_solo_recupera_a_duenos_con_acceso_activo(env):
    with env.db() as db:
        encargado = db.scalars(select(Membresia.usuario_id).where(Membresia.rol == "encargado")).first()
        antes = db.scalar(select(Evento.n).order_by(Evento.n.desc()))
    for persona in (encargado, 999):
        with pytest.raises(recuperar.RecuperacionInvalida):
            recuperar_ahora(env, persona)
    with env.db() as db:
        assert db.scalar(select(Evento.n).order_by(Evento.n.desc())) == antes
    # Un dueño al que se le revocó el acceso tampoco
    with env.db() as db:
        m = db.scalars(select(Membresia).where(Membresia.rol == "dueno")).one()
        m.activa = False
        db.commit()
        dueno = m.usuario_id
    with pytest.raises(recuperar.RecuperacionInvalida):
        recuperar_ahora(env, dueno)


def test_comando_lista_duenos_y_entrega_la_clave_una_vez(env, tmp_path, monkeypatch, capsys):
    secret, _ = preparar(env, tmp_path)
    monkeypatch.setenv("DATABASE_URL", env.cfg.database_url)
    monkeypatch.setenv("NEVVERA_SECRET_KEY_FILE", env.cfg.secret_key_file)
    monkeypatch.setenv("NEVVERA_OUTBOX", env.cfg.outbox)
    monkeypatch.delenv("NEVVERA_DEV", raising=False)
    persona = id_dueno(env)
    assert recuperar.principal(["listar"]) == 0
    assert f"N.º {persona}\t" in capsys.readouterr().out
    assert recuperar.principal(["dueno", str(persona)]) == 0
    clave = capsys.readouterr().out.splitlines()[1]
    with env.db() as db:
        u = db.get(Usuario, persona)
        assert u.key_hash == servicio.sha(clave) and u.totp_secret is None
        assert not db.scalars(select(SesionAcceso).where(SesionAcceso.usuario_id == persona)).all()
    assert recuperar.principal(["dueno", "999"]) == 1
