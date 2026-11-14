"""El regreso de datos cierra el silencio, sin inventar confirmaciones humanas."""
from sqlalchemy import select

from nevvera import servicio
from nevvera.modelos import Alerta, Evento, Nodo
from tests.conftest import T0
from tests.test_alertas import crear_excursion, tick


def silencio(env):
    env.enviar(4, T0, T0, lambda _: 2)
    env.t = T0 + 300
    return tick(env)["alertas_nuevas"][0]


def test_recuperacion_cierra_una_vez_y_conserva_historial(env):
    aid = silencio(env)
    env.t += 30
    env.enviar(4, env.t, env.t, lambda _: 2)
    d = env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()
    assert d["estado"] == "recuperada" and d["confirmada_ts"] == env.t
    assert d["recibida_ts"] is None and d["t_conf_s"] is None and d["acciones"] == []
    assert env.estado()["alertas_abiertas"] == []
    antes = len(env.outbox())
    # Reenviar una lectura duplicada no repite el cierre.
    env.c.post('/api/lecturas', headers=env.nodo(4), json={"lecturas": [
        {"seq": env.seq[4] - 1, "ts": env.t, "temp_c": 2}]})
    tick(env)
    with env.db() as db:
        eventos = db.scalars(select(Evento).where(Evento.tipo == "Recuperación")).all()
        assert len(eventos) == 1 and eventos[0].actor == "Sistema"
        assert servicio.verificar_bitacora(db)["integra"]
    env.t += 600
    env.enviar(4, env.t, env.t, lambda _: 2)
    tick(env)
    assert len(env.outbox()) == antes  # No escala la alerta recuperada.


def test_historial_antiguo_no_cierra_la_alerta(env):
    aid = silencio(env)
    env.t += 600
    env.enviar(4, T0 + 30, T0 + 60, lambda _: 2)
    tick(env)
    with env.db() as db:
        assert db.get(Alerta, aid).estado == "abierta"


def test_otro_corte_genera_una_alerta_nueva(env):
    aid = silencio(env)
    env.t += 30
    env.enviar(4, env.t, env.t, lambda _: 2)
    env.t += 300
    nuevos = tick(env)["alertas_nuevas"]
    assert len(nuevos) == 1 and nuevos[0] != aid


def test_recuperacion_no_cierra_excursion_del_mismo_equipo(env):
    excursion = crear_excursion(env)
    env.t += 300
    aid = tick(env)["alertas_nuevas"][0]
    env.t += 30
    env.enviar(3, env.t, env.t, lambda _: 7)
    with env.db() as db:
        assert db.get(Alerta, aid).estado == "recuperada"
        assert db.get(Alerta, excursion).estado == "abierta"


def test_vigilante_recupera_alertas_previas_y_preserva_recepcion(env):
    aid = silencio(env)
    env.c.post(f"/api/alertas/{aid}/recibir", headers=env.usuario())
    recibida = env.t
    env.t += 30
    # Datos recibidos antes de instalar la nueva política; reconciliar en tick.
    with env.db() as db:
        nodo = db.scalars(select(Nodo).where(Nodo.equipo_id == 4)).one()
        servicio.ingerir(db, nodo, [{"seq": 999, "ts": env.t, "temp_c": 2}], env.t)
        db.commit()
    tick(env)
    with env.db() as db:
        a = db.get(Alerta, aid)
        assert a.estado == "recuperada" and a.recibida_ts == recibida
        assert a.t_conf_s is None
