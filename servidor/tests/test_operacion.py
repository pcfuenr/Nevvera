"""Métricas de ingesta del panel de operación (RNF-M-3)."""
from fastapi.testclient import TestClient

from nevvera import api, operacion, servicio
from tests.test_ingesta import contar, lote


def test_operacion_resume_lecturas_latencia_y_errores_del_ultimo_minuto(env, monkeypatch):
    reloj = [100]
    monkeypatch.setattr(operacion, "monotonic", lambda: reloj[0])
    instantes = iter((1, 1.02, 2, 2.04, 3, 3.08, 4, 4.1, 5, 5.29, 6, 6.03))
    monkeypatch.setattr(api, "perf_counter", instantes.__next__)
    assert env.estado("dueno")["operacion"] == {
        "local_id": 1, "ventana_s": 60, "lecturas_por_s": 0, "latencia_media_ms": None, "errores": 0,
    }

    h = env.nodo(1)
    cuerpo = lote(0, 60)
    assert env.c.post("/api/lecturas", json=cuerpo, headers=h).json()["aceptadas"] == 60
    assert env.c.post("/api/lecturas", json=cuerpo, headers=h).json()["duplicadas"] == 60
    futuro = {"lecturas": [{"seq": 60, "ts": env.t + env.cfg.desfase_max_s + 1, "temp_c": 3}]}
    assert env.c.post("/api/lecturas", json=futuro, headers=h).status_code == 422
    assert env.c.post("/api/lecturas", json={"lecturas": []}, headers=h).status_code == 422
    assert env.c.post("/api/lecturas", content="{", headers={**h, "content-type": "application/json"}).status_code == 422
    assert env.c.post("/api/lecturas", json={"lecturas": []}).status_code == 422

    esperado = {"local_id": 1, "ventana_s": 60, "lecturas_por_s": 1, "latencia_media_ms": 30, "errores": 3}
    reloj[0] += 59
    assert env.estado("dueno")["operacion"] == esperado
    reloj[0] += 1
    assert env.estado("dueno")["operacion"] == {
        **esperado, "lecturas_por_s": 0, "latencia_media_ms": None, "errores": 0,
    }


def test_operacion_solo_muestra_metricas_al_dueno_de_su_local_activo(env):
    assert env.c.post("/api/lecturas", json=lote(0, 60), headers=env.nodo(1)).status_code == 200
    assert "operacion" not in env.estado("encargado1")
    assert "operacion" not in env.estado("lectura")
    assert env.c.get("/api/estado").status_code == 401

    sesion = env.c.post("/api/auth/sesion", json={"clave": "dueno-demo"})
    h = {"x-api-key": sesion.json()["token"]}
    local = env.c.post("/api/locales", json={"nombre": "Otro local"}, headers=h)
    assert local.status_code == 201
    otro = local.json()["id"]
    datos = env.c.get("/api/estado", headers=h).json()["operacion"]
    assert datos["local_id"] == otro and datos["lecturas_por_s"] == 0

    nuevo = env.c.post("/api/equipos", headers=h, json={
        "nombre": "Cámara", "tipo": "camara", "limite_c": 5, "tolerancia_min": 15,
    })
    assert nuevo.status_code == 201
    nodo = {"Authorization": "Bearer " + nuevo.json()["token_nodo"]}
    assert env.c.post("/api/lecturas", json=lote(0, 120), headers=nodo).status_code == 200
    assert env.c.get("/api/estado", headers=h).json()["operacion"]["lecturas_por_s"] == 2

    assert env.c.post("/api/auth/local", headers=h, json={"local_id": 1}).status_code == 200
    datos = env.c.get("/api/estado", headers=h).json()["operacion"]
    assert datos["local_id"] == 1 and datos["lecturas_por_s"] == 1


def test_operacion_cuenta_un_error_interno_sin_sumar_lecturas_revertidas(env, monkeypatch):
    def fallar(*args):
        raise RuntimeError("Error simulado")

    monkeypatch.setattr(servicio, "evaluar", fallar)
    with TestClient(env.app, raise_server_exceptions=False) as cliente:
        respuesta = cliente.post("/api/lecturas", json=lote(0, 60), headers=env.nodo(1))
        assert respuesta.status_code == 500
    assert contar(env) == 0
    datos = env.estado("dueno")["operacion"]
    assert datos["errores"] == 1 and datos["lecturas_por_s"] == 0 and datos["latencia_media_ms"] is None
