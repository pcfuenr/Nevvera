from sqlalchemy import select
from nevvera.modelos import Alerta
from tests.test_alertas import crear_excursion, tick

ACCION = {"causa": "Corte de luz", "acciones": ["Revisé el equipo"]}

def test_accion_no_resuelve_y_persistencia_se_avisa_una_vez(env):
    aid = crear_excursion(env)
    d = env.c.post(f'/api/alertas/{aid}/confirmar', headers=env.usuario(), json=ACCION).json()
    assert d['estado'] == 'abierta' and d['resuelta_ts'] is None
    antes = len(env.outbox())
    env.t += 900
    env.mantener(3, lambda _: 7)
    tick(env)
    assert len(env.outbox()) > antes
    assert all(m['texto'].startswith('PROBLEMA PERSISTENTE') for m in env.outbox()[antes:])
    total = len(env.outbox())
    tick(env)
    assert len(env.outbox()) == total
    assert env.c.post(f'/api/alertas/{aid}/confirmar', headers=env.usuario(), json=ACCION).status_code == 422

def test_recuperacion_exige_cinco_minutos_continuos_y_nuevo_episodio(env):
    aid = crear_excursion(env)
    env.t += 30
    inicio = env.t
    env.enviar(3, inicio, inicio, lambda _: 3)
    env.t += 300
    env.enviar(3, env.t, env.t, lambda _: 3)  # Dos puntos aislados no prueban estabilidad.
    with env.db() as db:
        assert db.get(Alerta, aid).estado == 'abierta'
    env.t += 300
    env.enviar(3, env.t - 270, env.t, lambda _: 3)
    with env.db() as db:
        a = db.get(Alerta, aid)
        assert a.estado == 'resuelta' and a.resuelta_ts == env.t
    env.t += 30
    comienzo = env.t
    env.t += 960
    nuevas = env.enviar(3, comienzo, env.t, lambda _: 7)['alertas_nuevas']
    assert len(nuevas) == 1 and nuevas[0] != aid

def test_reactiva_cierre_antiguo_sin_borrar_accion(env):
    aid = crear_excursion(env)
    with env.db() as db:
        a = db.get(Alerta, aid)
        a.estado, a.confirmada_ts, a.causa = 'confirmada', env.t, 'Corte de luz'
        db.commit()
    env.t += 30
    env.enviar(3, env.t, env.t, lambda _: 7)
    with env.db() as db:
        a = db.get(Alerta, aid)
        assert a.estado == 'abierta' and a.accion_ts and a.causa == 'Corte de luz'
