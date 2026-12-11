"""Pruebas de la bitácora encadenada, el reporte, los roles y el aislamiento entre locales."""
import hashlib

from sqlalchemy import select

from nevvera.modelos import Equipo, Evento, Local, Membresia, Usuario
from nevvera.servicio import sha
from tests.conftest import T0
from tests.test_alertas import crear_excursion


def verificar(env):
    return env.c.get("/api/bitacora/verificar", headers=env.usuario()).json()


def test_bitacora_integra_tras_una_alerta(env):
    crear_excursion(env)
    r = verificar(env)
    assert r["integra"] is True and r["registros"] >= 3


def test_bitacora_detecta_un_evento_alterado(env):
    crear_excursion(env)
    with env.db() as db:
        db.get(Evento, 2).texto = "texto cambiado a mano"
        db.commit()
    r = verificar(env)
    assert r["integra"] is False and r["roto_en"] == 2


def test_bitacora_detecta_un_evento_borrado(env):
    crear_excursion(env)
    with env.db() as db:
        db.delete(db.get(Evento, 2))
        db.commit()
    assert verificar(env)["integra"] is False


def test_bitacora_detecta_cambio_en_el_ultimo_registro(env):
    crear_excursion(env)
    with env.db() as db:
        ultimo = db.scalars(select(Evento).order_by(Evento.n.desc())).first()
        ultimo.actor = "Otro"
        db.commit()
    assert verificar(env)["integra"] is False


def test_reporte_csv_trae_un_hash_verificable(env):
    env.enviar(3, T0 - 7200, T0 - 1, lambda ts: 3.2)
    env.t = T0
    r = env.c.get("/api/reporte.csv", headers=env.usuario())
    assert r.status_code == 200 and "Vitrina de carnes" in r.text
    cuerpo, ultima = r.text.rstrip("\n").rsplit("\n", 1)
    assert ultima == "sha256," + hashlib.sha256(cuerpo.encode()).hexdigest()
    alterado = cuerpo.replace("3.20", "9.90")
    assert alterado != cuerpo and ultima != "sha256," + hashlib.sha256(alterado.encode()).hexdigest()


def test_reporte_incluye_las_alertas_y_su_tiempo_de_confirmacion(env):
    aid = crear_excursion(env)
    env.c.post(f"/api/alertas/{aid}/abrir", headers=env.usuario())
    env.t += 60
    env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario(),
               json={"causa": "Puerta mal cerrada", "acciones": ["Cerré la puerta"]})
    csv = env.c.get("/api/reporte.csv", headers=env.usuario()).text
    assert f"{aid},Vitrina de carnes,excursion" in csv and ",60,Puerta mal cerrada,Cerré la puerta" in csv


def test_el_rol_lectura_no_exporta_reportes(env):
    assert env.c.get("/api/reporte.csv", headers=env.usuario("lectura")).status_code == 403


def test_sin_clave_se_rechaza_todo(env):
    for ruta in ["/api/estado", "/api/yo", "/api/alertas", "/api/bitacora", "/api/reporte.csv"]:
        assert env.c.get(ruta).status_code == 401
        assert env.c.get(ruta, headers={"x-api-key": "mala"}).status_code == 401


def test_el_dueno_renombra_un_equipo_y_queda_en_la_bitacora(env):
    dueno = env.usuario("dueno")
    assert env.c.put("/api/equipos/3/nombre", json={"nombre": "Vitrina demo"}, headers=env.usuario("encargado1")).status_code == 403
    assert env.c.put("/api/equipos/3/nombre", json={"nombre": "   "}, headers=dueno).status_code == 422
    r = env.c.put("/api/equipos/3/nombre", json={"nombre": "  Vitrina demo "}, headers=dueno)
    assert r.status_code == 200 and r.json() == {"id": 3, "nombre": "Vitrina demo"}
    assert any(q["nombre"] == "Vitrina demo" for q in env.c.get("/api/estado", headers=dueno).json()["equipos"])
    assert env.c.put("/api/equipos/999/nombre", json={"nombre": "X"}, headers=dueno).status_code == 404
    with env.db() as db:
        assert db.scalars(select(Evento).where(Evento.texto.like("Equipo 3 renombrado:%"))).first() is not None


def test_solo_el_dueno_cambia_las_reglas_y_queda_registrado(env):
    cuerpo = {"tolerancia_min": 20, "limite_c": 6, "aceptar_menos_exigente": True}
    assert env.c.put("/api/equipos/3/regla", json=cuerpo, headers=env.usuario("encargado1")).status_code == 403
    assert env.c.put("/api/equipos/3/regla", json={"tolerancia_min": 0, "limite_c": 5},
                     headers=env.usuario("dueno")).status_code == 422
    assert env.c.put("/api/equipos/3/regla", json=cuerpo, headers=env.usuario("dueno")).status_code == 200
    bit = env.c.get("/api/bitacora", headers=env.usuario("dueno")).json()
    assert bit[0]["tipo"] == "Configuración" and bit[0]["actor"] == "Pedro Muñoz (Dueño)"
    assert verificar(env)["integra"]


def test_consentimiento_de_whatsapp_queda_en_la_bitacora(env):
    env.c.post("/api/consentimiento", json={"whatsapp": False}, headers=env.usuario())
    assert env.c.get("/api/yo", headers=env.usuario()).json()["whatsapp"] is False
    assert "retirado" in env.c.get("/api/bitacora", headers=env.usuario()).json()[0]["texto"]


def test_ningun_rol_ve_otro_local(env):
    aid = crear_excursion(env)
    with env.db() as db:
        loc = Local(nombre="Otro local")
        db.add(loc)
        db.flush()
        db.add(Equipo(local_id=loc.id, nombre="Equipo ajeno", tipo="camara", limite_c=5))
        otro = Usuario(nombre="Otro dueño", correo="x@ejemplo.cl", key_hash=sha("otro"))
        db.add(otro)
        db.flush()
        db.add(Membresia(usuario_id=otro.id, local_id=loc.id, rol="dueno", activa=True, desde=T0))
        db.commit()
    h = {"x-api-key": "otro"}
    assert [e["nombre"] for e in env.c.get("/api/estado", headers=h).json()["equipos"]] == ["Equipo ajeno"]
    assert env.c.get("/api/equipos/3/serie", headers=h).status_code == 404
    assert env.c.get("/api/alertas", headers=h).json() == []
    assert env.c.post(f"/api/alertas/{aid}/abrir", headers=h).status_code == 404
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h,
                      json={"causa": "Corte de luz", "acciones": ["Revisé el equipo"]}).status_code == 404


def test_las_claves_se_guardan_solo_como_hash(env):
    with env.db() as db:
        for u in db.scalars(select(Usuario)):
            assert len(u.key_hash) == 64 and "demo" not in u.key_hash


def test_el_catalogo_es_cerrado_y_publico(env):
    c = env.c.get("/api/catalogo").json()
    assert "Puerta mal cerrada" in c["causas"] and "Cerré la puerta" in c["acciones"]
