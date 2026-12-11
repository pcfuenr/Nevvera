"""Pruebas de la Membresía (Usuario N:1 Local con rol y horario): alta y baja de personas, sesiones por local y
avisos solo a quienes tienen acceso vigente. Modelo de datos de E1 y E2, requisito RF-9."""
from sqlalchemy import select

from nevvera.modelos import Equipo, Local, Membresia, SesionAcceso, Usuario
from nevvera.servicio import sha
from tests.conftest import T0
from tests.test_alertas import crear_excursion

DUENO = {"x-api-key": "dueno-demo"}
JAVIERA = 2          # membresía de Javiera Soto, encargada de 08:00 a 20:00 (de turno a las 12:00 de T0)


def miembros(env):
    return {m["nombre"]: m for m in env.c.get("/api/miembros", headers=DUENO).json()}


def test_el_seed_deja_una_membresia_por_persona(env):
    m = miembros(env)
    assert {k: (v["rol"], v["horario_desde"], v["horario_hasta"], v["de_turno"]) for k, v in m.items()} == {
        "Pedro Muñoz": ("dueno", None, None, False), "Javiera Soto": ("encargado", "08:00", "20:00", True),
        "Camila Rojas": ("encargado", "20:00", "08:00", False), "Diego Fuentes": ("lectura", None, None, False)}
    assert all(v["activa"] for v in m.values())


def test_el_dueno_crea_un_local_y_recibe_membresia_de_dueno(env):
    token = env.c.post("/api/auth/sesion", json={"clave": "dueno-demo"}).json()["token"]
    headers = {"x-api-key": token}

    r = env.c.post("/api/locales", headers=headers, json={"nombre": "Panadería La Plaza"})

    assert r.status_code == 201
    assert r.json()["nombre"] == "Panadería La Plaza"
    local_id = r.json()["id"]
    yo = env.c.get("/api/yo", headers=headers).json()
    assert yo["local"] == "Panadería La Plaza" and yo["local_id"] == local_id
    assert {local["nombre"]: local["rol_texto"] for local in yo["locales"]} == {
        "Carnicería El Roble, Concepción": "Dueño", "Panadería La Plaza": "Dueño"}
    bitacora = env.c.get("/api/bitacora", headers=headers).json()
    assert [evento["texto"] for evento in bitacora[:2]] == [
        "Acceso otorgado a la persona N.º 1 (Dueño)", "Local creado"]
    with env.db() as db:
        membresia = db.scalars(select(Membresia).where(
            Membresia.usuario_id == 1, Membresia.local_id == local_id)).one()
        assert membresia.rol == "dueno" and membresia.activa
        assert membresia.horario_desde is None and membresia.horario_hasta is None


def test_solo_el_dueno_crea_locales_y_el_nombre_no_puede_estar_vacio(env):
    assert env.c.post("/api/locales", headers=DUENO, json={"nombre": "  "}).status_code == 422
    for quien in ("encargado1", "lectura"):
        assert env.c.post("/api/locales", headers=env.usuario(quien),
                          json={"nombre": "Local ajeno"}).status_code == 403


def test_el_dueno_agrega_un_encargado_y_su_clave_funciona_una_vez_entregada(env):
    r = env.c.post("/api/miembros", headers=DUENO, json={"nombre": "Ana Pérez", "rol": "encargado",
                                                         "horario_desde": "22:00", "horario_hasta": "06:30"})
    assert r.status_code == 201
    clave = r.json()["clave"]
    yo = env.c.get("/api/yo", headers={"x-api-key": clave}).json()
    assert yo["rol"] == "encargado" and yo["nombre"] == "Ana Pérez" and yo["whatsapp"] is False
    assert "clave" not in miembros(env)["Ana Pérez"]                     # no se vuelve a mostrar
    with env.db() as db:
        assert db.scalars(select(Usuario).where(Usuario.nombre == "Ana Pérez")).one().key_hash == sha(clave)
    assert env.c.get("/api/bitacora", headers=DUENO).json()[0]["texto"] == "Acceso otorgado a la persona N.º 5 (Encargado)"


def test_un_encargado_necesita_horario_y_no_se_crean_duenos_desde_el_panel(env):
    for horario in ({}, {"horario_desde": "08:00"}, {"horario_desde": "08:00", "horario_hasta": "08:00"},
                    {"horario_desde": "24:00", "horario_hasta": "08:00"}, {"horario_desde": "8:00", "horario_hasta": "20:00"}):
        r = env.c.post("/api/miembros", headers=DUENO, json={"nombre": "Ana", "rol": "encargado", **horario})
        assert r.status_code == 422, horario
    lectura = env.c.post("/api/miembros", headers=DUENO, json={"nombre": "Ana", "rol": "lectura", "horario_desde": "08:00",
                                                                 "horario_hasta": "20:00"}).json()
    assert lectura["horario_desde"] is None                     # el horario solo aplica a encargados
    assert env.c.post("/api/miembros", headers=DUENO, json={"nombre": "Ana", "rol": "dueno"}).status_code == 422


def test_solo_el_dueno_administra_personas(env):
    for quien in ("encargado1", "lectura"):
        h = env.usuario(quien)
        assert env.c.get("/api/miembros", headers=h).status_code == 403
        assert env.c.post("/api/miembros", headers=h, json={"nombre": "X", "rol": "lectura"}).status_code == 403
        assert env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=h).status_code == 403


def test_revocar_quita_el_acceso_y_cierra_sus_sesiones_sin_borrar_el_historial(env):
    token = env.c.post("/api/auth/sesion", json={"clave": "encargado1-demo"}).json()["token"]
    aid = crear_excursion(env)
    env.c.post(f"/api/alertas/{aid}/recibir", headers={"x-api-key": token})
    r = env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO)
    assert r.status_code == 200 and r.json()["activa"] is False and r.json()["hasta"] == env.t
    assert env.c.get("/api/yo", headers=env.usuario("encargado1")).status_code == 401
    assert env.c.get("/api/yo", headers={"x-api-key": token}).status_code == 401
    assert env.c.post("/api/auth/sesion", json={"clave": "encargado1-demo"}).status_code == 403
    with env.db() as db:
        assert db.scalars(select(SesionAcceso).where(SesionAcceso.usuario_id == 2)).all() == []
        assert db.get(Usuario, 2) is not None                               # la persona sigue existiendo
    bit = env.c.get("/api/bitacora", headers=DUENO).json()
    assert bit[0]["texto"] == "Acceso revocado a la persona N.º 2 (Encargado)"
    assert any(e["actor"] == "Javiera Soto (Encargado)" for e in bit[1:])  # sus acciones pasadas siguen con nombre
    assert env.c.get(f"/api/alertas/{aid}", headers=DUENO).json()["recibida_por"] == "Javiera Soto (Encargado)"
    assert env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO).status_code == 409


def test_el_dueno_no_puede_revocarse_a_si_mismo(env):
    assert env.c.post("/api/miembros/1/revocar", headers=DUENO).status_code == 409


def test_una_persona_revocada_ya_no_recibe_avisos(env):
    env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO)
    crear_excursion(env)
    destinos = {m["destino"] for m in env.outbox() if m["canal"] == "correo"}
    assert destinos == {"usuario1@ejemplo.cl"}        # sin encargado en su horario, avisa al dueño


def otro_local_para_javiera(env, rol="dueno"):
    with env.db() as db:
        loc = Local(nombre="Pescadería La Caleta")
        db.add(loc)
        db.flush()
        db.add(Equipo(local_id=loc.id, nombre="Vitrina de mariscos", tipo="vitrina", limite_c=5))
        db.add(Membresia(usuario_id=2, local_id=loc.id, rol=rol, activa=True, desde=T0))
        db.commit()
        return loc.id


def test_quien_trabaja_en_dos_locales_elige_uno_y_cada_uno_tiene_su_rol(env):
    otro = otro_local_para_javiera(env, rol="lectura")
    t1 = env.c.post("/api/auth/sesion", json={"clave": "encargado1-demo"}).json()["token"]
    yo = env.c.get("/api/yo", headers={"x-api-key": t1}).json()
    assert yo["local"] == "Carnicería El Roble, Concepción" and yo["rol"] == "encargado"
    assert {local["nombre"] for local in yo["locales"]} == {"Carnicería El Roble, Concepción", "Pescadería La Caleta"}

    t2 = env.c.post("/api/auth/sesion", json={"clave": "encargado1-demo", "local_id": otro}).json()["token"]
    h2 = {"x-api-key": t2}
    assert [e["nombre"] for e in env.c.get("/api/estado", headers=h2).json()["equipos"]] == ["Vitrina de mariscos"]
    assert env.c.get("/api/yo", headers=h2).json()["rol"] == "lectura"
    aid = crear_excursion(env)
    assert env.c.get(f"/api/alertas/{aid}", headers=h2).status_code == 404     # la alerta es del otro local
    assert env.c.post(f"/api/alertas/{aid}/recibir", headers=h2).status_code == 403   # y ahí solo tiene lectura

    assert env.c.post("/api/auth/local", headers={"x-api-key": t1}, json={"local_id": otro}).status_code == 200
    assert env.c.get("/api/yo", headers={"x-api-key": t1}).json()["local"] == "Pescadería La Caleta"


def test_no_se_entra_ni_se_cambia_a_un_local_sin_membresia(env):
    with env.db() as db:
        loc = Local(nombre="Local ajeno")
        db.add(loc)
        db.commit()
        ajeno = loc.id
    assert env.c.post("/api/auth/sesion", json={"clave": "encargado1-demo", "local_id": ajeno}).status_code == 403
    t = env.c.post("/api/auth/sesion", json={"clave": "encargado1-demo"}).json()["token"]
    assert env.c.post("/api/auth/local", headers={"x-api-key": t}, json={"local_id": ajeno}).status_code == 403


def test_revocar_en_un_local_no_afecta_al_otro(env):
    otro = otro_local_para_javiera(env)
    t2 = env.c.post("/api/auth/sesion", json={"clave": "encargado1-demo", "local_id": otro}).json()["token"]
    env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO)
    assert env.c.get("/api/yo", headers={"x-api-key": t2}).json()["local"] == "Pescadería La Caleta"
    assert env.c.get("/api/yo", headers=env.usuario("encargado1")).json()["local"] == "Pescadería La Caleta"


def test_el_dueno_no_ve_ni_revoca_personas_de_otro_local(env):
    otro = otro_local_para_javiera(env)
    with env.db() as db:
        mid = db.scalars(select(Membresia).where(Membresia.local_id == otro)).one().id
    assert env.c.post(f"/api/miembros/{mid}/revocar", headers=DUENO).status_code == 404
    assert len(miembros(env)) == 4


def test_el_acceso_a_mis_datos_incluye_las_membresias(env):
    otro_local_para_javiera(env)
    d = env.c.post("/api/derechos", headers=env.usuario("encargado1"), json={"tipo": "acceso"}).json()["datos"]
    assert [(m["local"], m["rol"]) for m in d["membresias"]] == [
        ("Carnicería El Roble, Concepción", "Encargado"), ("Pescadería La Caleta", "Dueño")]


# Baja y seudonimización (E1 §5.3: cuentas hasta 30 días tras la baja, con su historial seudonimizado)

def retencion(env):
    from nevvera import servicio
    with env.db() as db:
        servicio.retencion(db, env.cfg, env.t)
        db.commit()


def test_a_los_30_dias_de_la_baja_la_persona_queda_seudonimizada_y_su_historial_intacto(env):
    env.c.post("/api/consentimiento", json={"sms": True}, headers=env.usuario("encargado1"))
    aid = crear_excursion(env)
    env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario("encargado1"),
               json={"causa": "Puerta mal cerrada", "acciones": ["Cerré la puerta"]})
    env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO)
    env.t += 29 * 86400
    retencion(env)
    with env.db() as db:
        assert db.get(Usuario, 2).nombre == "Javiera Soto"          # todavía dentro del plazo
    env.t += 2 * 86400
    retencion(env)
    with env.db() as db:
        u = db.get(Usuario, 2)
        assert (u.nombre, u.correo, u.telefono, u.consent_wa, u.consent_sms) == (
            "Persona retirada N.º 2", None, None, False, False)
        assert u.seudonimizado_ts == env.t and u.key_hash != sha("encargado1-demo")
    bit = env.c.get("/api/bitacora", headers=DUENO, params={"limite": 500}).json()
    assert bit[0]["texto"] == "Persona N.º 2 seudonimizada a los 30 días de su baja"
    assert not any("Javiera" in e["texto"] or "Javiera" in e["actor"] for e in bit)
    assert env.c.get("/api/bitacora/verificar", headers=DUENO).json()["integra"]
    assert env.c.get(f"/api/alertas/{aid}", headers=DUENO).json()["causa"] == "Puerta mal cerrada"   # la acción sigue
    assert "Javiera" not in env.c.get("/api/reporte.csv", headers=DUENO, params={"horas": 168}).text


def test_no_se_seudonimiza_a_quien_sigue_con_acceso_en_otro_local(env):
    otro_local_para_javiera(env)
    env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO)
    env.t += 60 * 86400
    retencion(env)
    with env.db() as db:
        assert db.get(Usuario, 2).nombre == "Javiera Soto" and db.get(Usuario, 2).seudonimizado_ts is None


def test_la_seudonimizacion_se_hace_una_sola_vez(env):
    env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO)
    env.t += 31 * 86400
    retencion(env)
    env.t += 86400
    retencion(env)
    bit = env.c.get("/api/bitacora", headers=DUENO, params={"limite": 500}).json()
    assert sum(e["tipo"] == "Datos personales" for e in bit) == 1


def test_telefono_se_valida_guarda_y_queda_en_la_bitacora(env):
    assert env.c.post("/api/perfil/telefono", headers=env.usuario(),
                      json={"telefono": "123"}).status_code == 422

    r = env.c.post("/api/perfil/telefono", headers=env.usuario(),
                   json={"telefono": "9 1234 5678"})
    assert r.status_code == 200 and r.json()["telefono"] == "+56912345678"

    r = env.c.post(f"/api/miembros/{JAVIERA}/telefono", headers=DUENO,
                   json={"telefono": "+56 9 8765 4321"})
    assert r.status_code == 200 and r.json()["telefono"] == "+56987654321"

    with env.db() as db:
        assert db.get(Usuario, 2).telefono == "+56987654321"
        assert db.get(Usuario, 2).consent_wa is True

    bit = env.c.get("/api/bitacora", headers=DUENO).json()
    assert bit[0]["tipo"] == "Datos personales"
    assert "Teléfono" in bit[0]["texto"]


def test_telefono_opcional_se_guarda_al_agregar_miembro(env):
    r = env.c.post("/api/miembros", headers=DUENO,
                   json={"nombre": "Ana Pérez", "rol": "lectura", "telefono": "+56911112222"})
    assert r.status_code == 201
    persona = miembros(env)["Ana Pérez"]
    assert persona["telefono"] == "+56911112222"


def test_solo_el_dueno_edita_el_telefono_de_otro_miembro(env):
    assert env.c.post(f"/api/miembros/{JAVIERA}/telefono", headers=env.usuario("encargado1"),
                      json={"telefono": "+56911112222"}).status_code == 403
    assert env.c.post("/api/perfil/telefono", headers=env.usuario("encargado1"),
                      json={"telefono": "+56911112222"}).status_code == 200


def test_no_se_carga_telefono_a_quien_ya_no_tiene_acceso(env):
    assert env.c.post(f"/api/miembros/{JAVIERA}/revocar", headers=DUENO).status_code == 200
    r = env.c.post(f"/api/miembros/{JAVIERA}/telefono", headers=DUENO, json={"telefono": "+56911112222"})
    assert r.status_code == 409
    with env.db() as db:
        assert db.get(Usuario, 2).telefono != "+56911112222"
