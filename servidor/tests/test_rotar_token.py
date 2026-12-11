"""Pruebas de rotación del token de un nodo desde el panel (T-P3)."""
from sqlalchemy import func, select

from nevvera import servicio
from nevvera.modelos import Lectura, Local, Membresia, Nodo, Usuario
from tests.conftest import T0


def rotar(env, equipo=3, quien="dueno"):
    return env.c.post(f"/api/equipos/{equipo}/rotar-token", headers=env.usuario(quien))


def test_rotar_token_invalida_el_anterior_y_permite_seguir_ingiriendo(env):
    env.enviar(3, T0 - 60, T0, lambda ts: 3.1)

    r = rotar(env, equipo=3)
    assert r.status_code == 200
    datos = r.json()
    nuevo = datos["token_nodo"]
    assert datos["id"] == 3 and datos["nombre"] == "Vitrina de carnes" and len(nuevo) >= 32 and nuevo != "nodo-e3-demo"

    # El token anterior deja de servir de inmediato.
    lectura = {"lecturas": [{"seq": 1000, "ts": T0 + 30, "temp_c": 3.4}]}
    assert env.c.post("/api/lecturas", json=lectura, headers=env.nodo(3)).status_code == 401

    # El token nuevo funciona sobre el mismo equipo y conserva el historial previo.
    ok = env.c.post("/api/lecturas", json=lectura, headers={"Authorization": f"Bearer {nuevo}"})
    assert ok.status_code == 200 and ok.json()["aceptadas"] == 1
    with env.db() as db:
        assert db.scalar(select(func.count()).select_from(Lectura).where(Lectura.nodo_id == 3)) == 4
        assert db.get(Nodo, 3).token_hash == servicio.sha(nuevo)

    # Una segunda rotación invalida el primer token rotado.
    r2 = rotar(env, equipo=3)
    assert r2.status_code == 200 and r2.json()["token_nodo"] != nuevo
    lectura2 = {"lecturas": [{"seq": 1001, "ts": T0 + 60, "temp_c": 3.5}]}
    assert env.c.post("/api/lecturas", json=lectura2, headers={"Authorization": f"Bearer {nuevo}"}).status_code == 401
    assert env.c.post("/api/lecturas", json=lectura2,
                      headers={"Authorization": f"Bearer {r2.json()['token_nodo']}"}).status_code == 200


def test_rotar_token_registra_en_bitacora_sin_exponer_el_secreto(env):
    r = rotar(env, equipo=3)
    assert r.status_code == 200
    nuevo = r.json()["token_nodo"]

    bitacora = env.c.get("/api/bitacora", headers=env.usuario("dueno")).json()
    assert any("Token del nodo rotado para el equipo 3: Vitrina de carnes" in e["texto"] for e in bitacora)
    assert all(nuevo not in e["texto"] for e in bitacora)
    assert env.c.get("/api/bitacora/verificar", headers=env.usuario("dueno")).json()["integra"] is True


def test_solo_el_dueno_del_local_puede_rotar_token_de_equipo_vigente(env):
    assert env.c.post("/api/equipos/3/rotar-token").status_code == 401
    assert rotar(env, equipo=3, quien="encargado1").status_code == 403
    assert rotar(env, equipo=3, quien="lectura").status_code == 403
    assert rotar(env, equipo=999, quien="dueno").status_code == 404

    # Dueño de otro local no puede rotar un equipo que no le pertenece.
    with env.db() as db:
        loc, otro = Local(nombre="Otro local"), Usuario(nombre="Otro dueño", key_hash=servicio.sha("otro-dueno"))
        db.add_all([loc, otro])
        db.flush()
        db.add(Membresia(usuario_id=otro.id, local_id=loc.id, rol="dueno", activa=True, desde=T0))
        db.commit()
    assert env.c.post("/api/equipos/3/rotar-token", headers={"x-api-key": "otro-dueno"}).status_code == 404

    # Un equipo pausado sí puede rotar su token; uno eliminado ya no.
    assert env.c.post("/api/equipos/3/pausar", headers=env.usuario("dueno")).status_code == 200
    assert rotar(env, equipo=3).status_code == 200
    assert env.c.post("/api/equipos/3/eliminar", headers=env.usuario("dueno")).status_code == 200
    assert rotar(env, equipo=3).status_code == 404


def test_rotar_token_falla_si_no_hay_nodo_activo(env):
    with env.db() as db:
        db.get(Nodo, 3).activo = False
        db.commit()
    assert rotar(env, equipo=3).status_code == 409


def test_panel_expone_accion_rotar_token(env):
    js = env.c.get("/admin.js").text
    assert "rotarTokenNodo" in js and "/rotar-token" in js
