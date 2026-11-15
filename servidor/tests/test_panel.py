"""Pruebas de lo que usa el panel: recepción separada de la acción (RF-7), detalle de la alerta con avisos y
escalamiento, lecturas recientes para el gráfico, datos extra del estado y la migración de columnas."""
from sqlalchemy import create_engine, select, text

from nevvera import deteccion
from nevvera.api import crear_app
from nevvera.config import Config
from nevvera.bd import migrar
from nevvera.modelos import Evento
from tests.conftest import T0
from tests.test_alertas import crear_excursion, tick

ACCION = {"causa": "Puerta mal cerrada", "acciones": ["Cerré la puerta"]}


def test_recibir_detiene_el_escalamiento_y_la_alerta_sigue_abierta(env):
    aid = crear_excursion(env)
    antes = len(env.outbox())
    r = env.c.post(f"/api/alertas/{aid}/recibir", headers=env.usuario())
    assert r.status_code == 200
    d = r.json()
    assert d["estado"] == "abierta" and d["recibida_ts"] == env.t and d["recibida_por"] == "Javiera Soto (Encargado)"
    assert d["restante_s"] == 0 and d["escala_a"] == []
    env.t += 15 * 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    assert len(env.outbox()) == antes                              # no escaló
    assert env.estado()["alertas_abiertas"][0]["id"] == aid        # sigue abierta hasta registrar la acción
    with env.db() as db:
        assert any(e.tipo == "Recepción" for e in db.scalars(select(Evento)))


def test_recibir_dos_veces_no_cambia_nada_y_no_sirve_en_una_alerta_cerrada(env):
    aid = crear_excursion(env)
    h = env.usuario()
    primera = env.c.post(f"/api/alertas/{aid}/recibir", headers=h).json()["recibida_ts"]
    env.t += 30
    assert env.c.post(f"/api/alertas/{aid}/recibir", headers=h).json()["recibida_ts"] == primera
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h, json=ACCION).status_code == 200
    env.t += 330
    env.enviar(3, env.t - 300, env.t, lambda _: 3)
    assert env.c.post(f"/api/alertas/{aid}/recibir", headers=h).status_code == 422


def test_el_rol_lectura_no_puede_recibir(env):
    aid = crear_excursion(env)
    assert env.c.post(f"/api/alertas/{aid}/recibir", headers=env.usuario("lectura")).status_code == 403


def test_registrar_la_accion_sin_recibir_antes_tambien_marca_la_recepcion(env):
    aid = crear_excursion(env)
    d = env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario("dueno"), json=ACCION).json()
    assert d["estado"] == "abierta" and d["accion_ts"] == env.t and d["recibida_ts"] == env.t


def test_detalle_dice_a_quien_se_aviso_y_a_quien_se_escalara(env):
    aid = crear_excursion(env)
    d = env.c.get(f"/api/alertas/{aid}", headers=env.usuario("lectura")).json()
    assert d["avisos"] == [{"tipo": "inicial", "nombre": "Javiera Soto", "rol": "Encargado", "ts": env.t,
                            "canales": ["correo", "whatsapp"], "fallidos": []}]
    assert d["escala_ts"] == d["creada"] + 600
    assert sorted(d["escala_a"]) == ["Camila Rojas", "Pedro Muñoz"]
    env.t += 10 * 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    d = env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()
    escalados = [a for a in d["avisos"] if a["tipo"] == "escalamiento"]
    assert sorted(a["nombre"] for a in escalados) == ["Camila Rojas", "Pedro Muñoz"]
    assert d["escalada"] and d["escala_a"] == []


def test_detalle_de_una_alerta_de_otro_local_no_existe(env):
    assert env.c.get("/api/alertas/999", headers=env.usuario()).status_code == 404


def test_nota_opcional_y_corta(env):
    aid = crear_excursion(env)
    h = env.usuario()
    larga = {**ACCION, "nota": "x" * 141}
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h, json=larga).status_code == 422
    d = env.c.post(f"/api/alertas/{aid}/confirmar", headers=h, json={**ACCION, "nota": "  Quedó junta  "}).json()
    assert d["nota"] == "Quedó junta"
    with env.db() as db:
        assert any("Nota: Quedó junta" in e.texto for e in db.scalars(select(Evento)))


def test_lecturas_recientes_solo_de_la_ventana_pedida(env):
    env.t = T0
    env.enviar(3, T0 - 3 * 3600, T0, lambda ts: 3.0)
    d = env.c.get("/api/equipos/3/lecturas?minutos=120", headers=env.usuario("lectura")).json()
    assert d["limite_c"] == 5.0 and d["desde"] == T0 - 7200 and d["hasta"] == T0
    assert len(d["lecturas"]) == 241 and d["lecturas"][0][0] == T0 - 7200 and d["lecturas"][-1] == [T0, 3.0]
    assert env.c.get("/api/equipos/99/lecturas", headers=env.usuario()).status_code == 404
    assert env.c.get("/api/equipos/3/lecturas").status_code == 401


def test_estado_dice_desde_cuando_esta_sobre_el_limite(env):
    crear_excursion(env)
    eq = env.estado()["equipos"][2]
    assert eq["estado"] == "excursion" and eq["sobre_desde"] == T0
    assert env.estado()["equipos"][0]["sobre_desde"] is None


def test_pendiente_en_grados_por_hora():
    assert deteccion.pendiente([1.0, 2.0]) is None
    assert abs(deteccion.pendiente([3.0, 3.05, 3.1, 3.15]) - 0.05) < 1e-9


def test_ventana_de_deriva_parte_donde_la_suma_dejo_de_valer_cero():
    assert deteccion.ventana_deriva([0, 0, 0, 0.5, 1.2, 2.0, 3.1, 4.0]) == 5
    assert deteccion.ventana_deriva([0, 0, 0.2]) == 3                     # mínimo 3 horas
    assert deteccion.ventana_deriva([0.0] + [1.0] * 100) == 48            # máximo 48 horas


def test_migrar_agrega_columnas_nuevas_a_una_base_vieja(tmp_path):
    url = f"sqlite:///{tmp_path}/vieja.db"
    e = create_engine(url)
    migrar(e, "0001")                         # una base de antes de Alembic: esquema 0001 sin alembic_version
    with e.begin() as c:                      # y la tabla alerta tal como era antes de estas columnas
        c.execute(text("DROP TABLE alembic_version"))
        c.execute(text("DROP TABLE alerta"))
        c.execute(text("CREATE TABLE alerta (id INTEGER PRIMARY KEY, equipo_id INTEGER, tipo VARCHAR(12), "
                       "estado VARCHAR(12), creada BIGINT, mensaje TEXT, escalada_ts BIGINT, t_apertura BIGINT, "
                       "confirmada_ts BIGINT, t_conf_s INTEGER, causa VARCHAR(60), acciones TEXT, rol_conf VARCHAR(12))"))
        c.execute(text("INSERT INTO alerta (id, equipo_id, tipo, estado, creada, mensaje) "
                       "VALUES (1, 1, 'excursion', 'abierta', 1, 'vieja')"))
    e.dispose()
    app = crear_app(Config(database_url=url, dev=True, watchdog_segundos=0, outbox=str(tmp_path / "o.jsonl")))
    with app.state.engine.connect() as c:
        columnas = {r[1] for r in c.execute(text("PRAGMA table_info(alerta)"))}
        assert {"recibida_ts", "recibida_uid", "nota"} <= columnas
        assert c.execute(text("SELECT mensaje FROM alerta WHERE id = 1")).scalar() == "vieja"   # no se pierden datos


def test_el_panel_se_revalida_en_cada_carga(env):
    """D11: sin Cache-Control el navegador seguía usando admin.js viejo después de un despliegue."""
    for ruta in ("/", "/app.js", "/admin.js", "/styles.css", "/sw.js"):
        r = env.c.get(ruta)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    etag = env.c.get("/admin.js").headers["etag"]
    assert env.c.get("/admin.js", headers={"if-none-match": etag}).status_code == 304
