"""Pausar, reanudar y eliminar un equipo (T-T6), y los límites que permite su regla."""
import pytest
from sqlalchemy import func, select

from nevvera import servicio
from nevvera.modelos import Alerta, Equipo, Lectura, Local, Membresia, Usuario

from tests import test_alertas
from tests.conftest import T0


def accion(env, nombre, equipo=3, quien="dueno"):
    return env.c.post(f"/api/equipos/{equipo}/{nombre}", headers=env.usuario(quien))


def equipo(env, i=3):
    return next((e for e in env.estado()["equipos"] if e["id"] == i), None)


def avanzar(env, segundos, temp, i=3):
    """Avanza el reloj de a 30 s enviando una lectura cada vez, como un nodo real. Devuelve las alertas creadas."""
    nuevas = []
    for _ in range(segundos // 30):
        env.t += 30
        nuevas += env.enviar(i, env.t, env.t, lambda ts: temp)["alertas_nuevas"]
        tick(env)
    return nuevas


def tick(env):
    """Corre el vigilante y devuelve cuántas alertas creó."""
    return len(test_alertas.tick(env)["alertas_nuevas"])


def alertas(env):
    with env.db() as db:
        return [(a.tipo, a.estado) for a in db.scalars(select(Alerta).where(Alerta.equipo_id == 3).order_by(Alerta.id))]


def integra(env):
    return env.c.get("/api/bitacora/verificar", headers=env.usuario()).json()["integra"]


def con_excursion(env):
    nuevas = avanzar(env, 16 * 60, 9)
    assert len(nuevas) == 1
    return nuevas[0]


@pytest.mark.parametrize("cambio, codigo", [
    ({}, 201), ({"aceptar_menos_exigente": False}, 422), ({"limite_c": 40}, 201), ({"limite_c": 40.1}, 422),
    ({"tolerancia_min": 0}, 422)])
def test_un_equipo_admite_hasta_40_grados_y_un_minuto_si_el_dueno_lo_acepta(env, cambio, codigo):
    datos = {"nombre": "Nodo de demostración", "tipo": "camara", "limite_c": 30, "tolerancia_min": 1,
             "aceptar_menos_exigente": True, **cambio}
    assert env.c.post("/api/equipos", json=datos, headers=env.usuario("dueno")).status_code == codigo


def test_con_un_minuto_de_tolerancia_alerta_al_minuto_sobre_30_grados(env):
    env.c.put("/api/equipos/3/regla", headers=env.usuario("dueno"),
              json={"limite_c": 30, "tolerancia_min": 1, "aceptar_menos_exigente": True})
    assert avanzar(env, 300, 26) == []
    assert avanzar(env, 60, 35) == []              # dos lecturas: lleva 30 s sobre el límite
    assert len(avanzar(env, 30, 35)) == 1
    # Se resuelve con el mismo minuto bajo el límite, no con los 5 min de los equipos con más tolerancia.
    assert len(avanzar(env, 60, 26)) == 0 and alertas(env) == [("excursion", "abierta")]   # 30 s bajo el límite
    avanzar(env, 30, 26)
    assert alertas(env) == [("excursion", "resuelta")]
    textos = [e["texto"] for e in env.c.get("/api/bitacora", headers=env.usuario()).json()]
    assert any("permaneció 1 min dentro del rango" in x for x in textos)


@pytest.mark.parametrize("tolerancia, minutos", [(0, 1), (1, 1), (3, 3), (5, 5), (15, 5), (60, 5)])
def test_la_recuperacion_dura_lo_mismo_que_la_tolerancia_hasta_5_min(env, tolerancia, minutos):
    eq = Equipo(nombre="x", local_id=1, limite_c=5, tolerancia_min=tolerancia)
    assert servicio.minutos_recuperacion(env.app.state.cfg, eq) == minutos


def test_la_placa_recibe_la_hora_en_que_se_confirmo_la_recepcion(env):
    silencio = lambda temp: env.enviar(3, env.t, env.t, lambda ts: temp)["silencio_ts"]   # noqa: E731
    aid = con_excursion(env)
    env.t += 30
    assert silencio(9) is None                       # nadie la ha visto: la placa sigue sonando
    assert env.c.post(f"/api/alertas/{aid}/recibir", headers=env.usuario()).status_code == 200
    recibida = env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()["recibida_ts"]
    env.t += 30
    assert silencio(9) == recibida                   # la placa calla el buzzer si su excursión empezó antes de esa hora
    # Bajada breve y nueva subida: la alerta sigue abierta y el servidor manda la misma hora. La placa ve que su
    # excursión nueva empezó después de la confirmación y no la silencia (test_firmware.cpp).
    env.t += 30
    assert silencio(3) == recibida
    env.t += 30
    assert silencio(9) == recibida and alertas(env) == [("excursion", "abierta")]
    avanzar(env, 6 * 60, 3)                          # se recupera y la alerta se resuelve
    assert alertas(env) == [("excursion", "resuelta")]
    env.t += 30
    assert silencio(3) is None
    avanzar(env, 16 * 60, 9)                         # una excursión nueva no hereda la confirmación anterior
    env.t += 30
    assert silencio(9) is None


def test_un_equipo_pausado_guarda_lecturas_pero_no_alerta(env):
    avanzar(env, 60, 3)
    assert accion(env, "pausar").status_code == 200
    assert avanzar(env, 30 * 60, 9) == []
    q = equipo(env)
    assert q["pausado"] and q["temp"] == 9 and q["sobre_desde"] is None
    env.t += 3600                                   # el nodo se desenchufa
    assert tick(env) == 0 and alertas(env) == [] and env.outbox() == []
    with env.db() as db:
        assert db.scalar(select(func.count()).select_from(Lectura).where(Lectura.nodo_id == 3)) == 62


def test_pausar_cierra_las_alertas_y_detiene_los_avisos(env):
    aid = con_excursion(env)
    avisos = len(env.outbox())
    accion(env, "pausar")
    assert alertas(env) == [("excursion", "cerrada")] and env.estado()["alertas_abiertas"] == []
    env.t += 3600
    tick(env)
    assert len(env.outbox()) == avisos
    d = env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()
    assert d["causa"] == "Equipo pausado" and d["resuelta_ts"]
    assert env.c.post(f"/api/alertas/{aid}/recibir", headers=env.usuario()).status_code == 422
    textos = [e["texto"] for e in env.c.get("/api/bitacora", headers=env.usuario()).json()]
    assert any("cerrada sin verificar recuperación" in t for t in textos) and integra(env)


def test_pausar_conserva_la_accion_que_ya_se_registro(env):
    aid = con_excursion(env)
    env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario(),
               json={"causa": "Corte de luz", "acciones": ["Revisé el equipo"]})
    accion(env, "pausar")
    d = env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()
    assert (d["estado"], d["causa"], d["acciones"]) == ("cerrada", "Corte de luz", ["Revisé el equipo"])


def test_al_reanudar_solo_cuenta_lo_que_pasa_desde_ese_momento(env):
    avanzar(env, 60, 3)
    accion(env, "pausar")
    avanzar(env, 30 * 60, 9)
    env.t += 10
    accion(env, "reanudar")
    assert not equipo(env)["pausado"] and equipo(env)["sobre_desde"] is None
    assert avanzar(env, 15 * 60, 9) == []
    assert len(avanzar(env, 60, 9)) == 1
    with env.db() as db:
        assert db.get(Equipo, 3).cusum_desde > T0 // 3600


def test_al_reanudar_un_nodo_desconectado_avisa_tras_el_plazo_de_silencio(env):
    avanzar(env, 60, 3)
    env.t += 600
    assert tick(env) == 1
    accion(env, "pausar")
    env.t += 3600
    accion(env, "reanudar")
    env.t += env.cfg.silencio_min * 60 - 1
    assert tick(env) == 0
    env.t += 1
    assert tick(env) == 1
    assert tick(env) == 0 and alertas(env) == [("sin_datos", "cerrada"), ("sin_datos", "abierta")]


def test_repetir_pausar_o_reanudar_no_cambia_nada(env):
    def eventos():
        return len(env.c.get("/api/bitacora", headers=env.usuario()).json())
    antes = eventos()
    assert accion(env, "reanudar").status_code == 200 and eventos() == antes
    accion(env, "pausar")
    assert accion(env, "pausar").status_code == 200 and eventos() == antes + 1


def test_eliminar_invalida_el_nodo_y_conserva_la_historia(env):
    aid = con_excursion(env)
    assert accion(env, "eliminar").status_code == 200
    assert equipo(env) is None and len(env.estado()["equipos"]) == 3
    lectura = {"lecturas": [{"seq": 99999, "ts": env.t, "temp_c": 9}]}
    assert env.c.post("/api/lecturas", json=lectura, headers=env.nodo(3)).status_code == 401
    env.t += 3600
    assert tick(env) == 0 and alertas(env) == [("excursion", "cerrada")]
    # Lo anterior se sigue viendo, pero el equipo ya no se puede cambiar.
    nombre = env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()["equipo"]
    assert env.c.get("/api/equipos/3/lecturas", headers=env.usuario()).status_code == 200
    csv = env.c.get("/api/reporte.csv", headers=env.usuario("dueno")).text
    assert f",{nombre},9.00," in csv and f"{aid},{nombre},excursion," in csv and "Equipo eliminado" in csv
    for ruta in ("pausar", "reanudar", "eliminar"):
        assert accion(env, ruta).status_code == 404
    assert env.c.put("/api/equipos/3/regla", json={"limite_c": 5, "tolerancia_min": 15},
                     headers=env.usuario("dueno")).status_code == 404
    assert integra(env)


def otro_local(env, rol):
    """Una persona con el rol indicado en otro local, con la clave "otro"."""
    with env.db() as db:
        loc, otro = Local(nombre="Otro local"), Usuario(nombre="Otra persona", key_hash=servicio.sha("otro"))
        db.add_all([loc, otro])
        db.flush()
        db.add(Membresia(usuario_id=otro.id, local_id=loc.id, rol=rol, activa=True, desde=T0))
        db.commit()
    return {"x-api-key": "otro"}


def test_el_encargado_pausa_y_reanuda_y_queda_en_la_bitacora(env):
    assert accion(env, "pausar", quien="encargado1").status_code == 200
    assert equipo(env)["pausado"]
    assert accion(env, "reanudar", quien="encargado1").status_code == 200
    assert not equipo(env)["pausado"]
    bit = env.c.get("/api/bitacora", headers=env.usuario("dueno")).json()
    for texto in ("pausado", "reanudado"):
        assert any(e["tipo"] == "Configuración" and f"Equipo 3 {texto}" in e["texto"]
                   and e["actor"] == "Javiera Soto (Encargado)" for e in bit)
    assert integra(env)


def test_el_encargado_no_puede_silenciar_una_alerta_abierta_pausando(env):
    aid = con_excursion(env)
    r = accion(env, "pausar", quien="encargado1")
    assert r.status_code == 409 and "alerta abierta" in r.json()["detail"]
    assert alertas(env) == [("excursion", "abierta")] and not equipo(env)["pausado"]
    env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario(),          # con la acción registrada tampoco:
               json={"causa": "Corte de luz", "acciones": ["Revisé el equipo"]})  # la excursión sigue sin resolverse
    assert accion(env, "pausar", quien="encargado1").status_code == 409
    assert integra(env)


def test_el_dueno_si_pausa_un_equipo_con_alerta_abierta(env):
    con_excursion(env)
    assert accion(env, "pausar").status_code == 200
    assert alertas(env) == [("excursion", "cerrada")] and equipo(env)["pausado"]


@pytest.mark.parametrize("ruta", ["pausar", "reanudar"])
def test_lectura_no_pausa_ni_reanuda_y_el_intento_queda_auditado(env, ruta):
    assert env.c.post(f"/api/equipos/3/{ruta}").status_code == 401
    assert accion(env, ruta, quien="lectura").status_code == 403
    bit = env.c.get("/api/bitacora", headers=env.usuario("dueno")).json()
    assert any(e["tipo"] == "Acceso denegado" and f"/api/equipos/3/{ruta}" in e["texto"] for e in bit)
    assert env.c.post(f"/api/equipos/3/{ruta}", headers=otro_local(env, "encargado")).status_code == 404
    assert not equipo(env)["pausado"]


def test_solo_el_dueno_del_local_elimina(env):
    assert env.c.post("/api/equipos/3/eliminar").status_code == 401
    assert accion(env, "eliminar", quien="encargado1").status_code == 403
    assert accion(env, "eliminar", quien="lectura").status_code == 403
    assert env.c.post("/api/equipos/3/eliminar", headers=otro_local(env, "dueno")).status_code == 404
    assert equipo(env) is not None
