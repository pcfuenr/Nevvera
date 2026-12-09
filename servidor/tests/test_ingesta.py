"""Pruebas de la ingesta: autenticación por nodo, idempotencia y validación."""
from sqlalchemy import func, select

from nevvera.modelos import Lectura
from tests.conftest import T0


def contar(env):
    with env.db() as db:
        return db.scalar(select(func.count()).select_from(Lectura))


def lote(desde, n):
    return {"lecturas": [{"seq": desde + i, "ts": T0 - 30 * (n - i), "temp_c": 3.0} for i in range(n)]}


def test_sin_token_o_token_malo_se_rechaza(env):
    assert env.c.post("/api/lecturas", json=lote(0, 3)).status_code == 401
    assert env.c.post("/api/lecturas", json=lote(0, 3), headers={"Authorization": "Bearer malo"}).status_code == 401


def test_acepta_lote_y_es_idempotente(env):
    r1 = env.c.post("/api/lecturas", json=lote(0, 10), headers=env.nodo(1)).json()
    assert r1["aceptadas"] == 10 and r1["duplicadas"] == 0
    r2 = env.c.post("/api/lecturas", json=lote(0, 10), headers=env.nodo(1)).json()
    assert r2["aceptadas"] == 0 and r2["duplicadas"] == 10
    assert contar(env) == 10


def test_reenvio_parcial_guarda_solo_lo_nuevo(env):
    env.c.post("/api/lecturas", json=lote(0, 10), headers=env.nodo(1))
    r = env.c.post("/api/lecturas", json=lote(5, 10), headers=env.nodo(1)).json()
    assert r["aceptadas"] == 5 and r["duplicadas"] == 5
    assert contar(env) == 15


def test_repetidas_dentro_del_mismo_lote(env):
    cuerpo = {"lecturas": [{"seq": 1, "ts": T0 - 60, "temp_c": 3.0}, {"seq": 1, "ts": T0 - 60, "temp_c": 3.0}]}
    r = env.c.post("/api/lecturas", json=cuerpo, headers=env.nodo(1)).json()
    assert r["aceptadas"] == 1 and r["duplicadas"] == 1


def test_el_mismo_seq_en_otro_nodo_es_otra_lectura(env):
    env.c.post("/api/lecturas", json=lote(0, 5), headers=env.nodo(1))
    r = env.c.post("/api/lecturas", json=lote(0, 5), headers=env.nodo(2)).json()
    assert r["aceptadas"] == 5


def test_un_nodo_solo_escribe_en_su_equipo(env):
    env.c.post("/api/lecturas", json=lote(0, 5), headers=env.nodo(2))
    equipos = {e["id"]: e for e in env.estado()["equipos"]}
    assert equipos[2]["temp"] is not None
    assert equipos[1]["temp"] is None and equipos[3]["temp"] is None


def test_lotes_desordenados_se_aceptan(env):
    cuerpo = lote(0, 6)
    cuerpo["lecturas"].reverse()
    assert env.c.post("/api/lecturas", json=cuerpo, headers=env.nodo(1)).json()["aceptadas"] == 6


def test_validacion_de_los_datos(env):
    mala_temp = {"lecturas": [{"seq": 1, "ts": T0, "temp_c": 200}]}
    assert env.c.post("/api/lecturas", json=mala_temp, headers=env.nodo(1)).status_code == 422
    futuro = {"lecturas": [{"seq": 1, "ts": T0 + 7200, "temp_c": 3}]}
    assert env.c.post("/api/lecturas", json=futuro, headers=env.nodo(1)).status_code == 422
    assert env.c.post("/api/lecturas", json={"lecturas": []}, headers=env.nodo(1)).status_code == 422
    assert contar(env) == 0


def test_rafaga_de_un_corte_de_4h_no_pierde_lecturas(env):
    """480 lecturas atrasadas por nodo (4h a una cada 30s) llegan juntas al reconectar."""
    for i in range(1, 5):
        r = env.enviar(i, T0 - 4 * 3600, T0 - 30, lambda ts: 3.0)
        assert r["aceptadas"] > 0
    assert contar(env) == 4 * 480


def test_la_respuesta_trae_la_regla_vigente_para_la_placa(env):
    r = env.c.post("/api/lecturas", json=lote(0, 1), headers=env.nodo(3)).json()
    assert r["regla"] == {"limite_c": 5.0, "tolerancia_min": 15}
    env.c.put("/api/equipos/3/regla", headers=env.usuario("dueno"),
              json={"limite_c": 30, "tolerancia_min": 1, "aceptar_menos_exigente": True})
    r = env.c.post("/api/lecturas", json=lote(1, 1), headers=env.nodo(3)).json()
    assert r["regla"] == {"limite_c": 30.0, "tolerancia_min": 1}
