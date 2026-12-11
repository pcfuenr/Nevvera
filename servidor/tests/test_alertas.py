"""Pruebas de las alertas: excursión, silencio, deriva, escalamiento, confirmación y canales."""
import random
import threading
from types import SimpleNamespace

from sqlalchemy import select

from nevvera.modelos import Alerta, Evento, Notificacion
from tests.conftest import Entorno, T0


def crear_excursion(env, equipo=3):
    """Deja una alerta de excursión abierta y el reloj en el momento en que se creó."""
    env.enviar(equipo, T0 - 3600, T0 - 30, lambda ts: 3.2)
    env.t = T0 + 16 * 60
    r = env.enviar(equipo, T0, T0 + 16 * 60, lambda ts: 7.0)
    assert len(r["alertas_nuevas"]) == 1
    return r["alertas_nuevas"][0]


def tick(env):
    r = env.c.post("/api/dev/tick", json={}).json()
    env.esperar_avisos()
    return r


def test_excursion_alerta_recien_a_los_15min(env):
    env.enviar(3, T0 - 3600, T0 - 30, lambda ts: 3.2)
    env.t = T0 + 14 * 60
    assert env.enviar(3, T0, T0 + 14 * 60, lambda ts: 7.0)["alertas_nuevas"] == []
    env.t = T0 + 16 * 60
    r = env.enviar(3, T0 + 14 * 60 + 30, T0 + 16 * 60, lambda ts: 7.0)
    assert len(r["alertas_nuevas"]) == 1
    a = env.c.get("/api/alertas", headers=env.usuario()).json()[0]
    assert a["tipo"] == "excursion" and a["estado"] == "abierta" and "16min" in a["mensaje"]


def test_aviso_por_dos_canales_al_encargado_en_su_horario(env):
    crear_excursion(env)
    msgs = env.outbox()
    assert {m["canal"] for m in msgs} == {"correo", "whatsapp"}
    assert all(m["texto"].startswith("ALERTA CRÍTICA") for m in msgs)
    assert len({m["destino"] for m in msgs if m["canal"] == "whatsapp"}) == 1
    with env.db() as db:
        notis = db.scalars(select(Notificacion)).all()
        assert len(notis) == 2 and all(n.estado == "ok" for n in notis)


def test_sin_consentimiento_solo_llega_el_correo(env):
    assert env.c.post("/api/consentimiento", json={"whatsapp": False}, headers=env.usuario()).status_code == 200
    crear_excursion(env)
    assert {m["canal"] for m in env.outbox()} == {"correo"}


def test_sms_requiere_su_propio_consentimiento_y_se_puede_retirar(tmp_path, monkeypatch):
    monkeypatch.setenv("VONAGE_API_KEY", "simulado")
    env = Entorno(tmp_path)
    crear_excursion(env)
    assert "whatsapp" in {m["canal"] for m in env.outbox()}
    assert "sms" not in {m["canal"] for m in env.outbox()}

    h = env.usuario()
    assert env.c.post("/api/consentimiento", json={"sms": True}, headers=h).status_code == 200
    crear_excursion(env, equipo=4)
    assert sum(m["canal"] == "sms" for m in env.outbox()) == 1

    assert env.c.post("/api/consentimiento", json={"sms": False}, headers=h).status_code == 200
    crear_excursion(env, equipo=1)
    assert sum(m["canal"] == "sms" for m in env.outbox()) == 1
    env.cerrar()


def test_una_sola_alerta_por_episodio(env):
    aid = crear_excursion(env)
    env.t = T0 + 40 * 60
    assert env.enviar(3, T0 + 16 * 60 + 30, T0 + 40 * 60, lambda ts: 7.5)["alertas_nuevas"] == []
    env.c.post(f"/api/alertas/{aid}/abrir", headers=env.usuario())
    env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario(),
               json={"causa": "Puerta mal cerrada", "acciones": ["Cerré la puerta"]})
    env.t = T0 + 60 * 60
    assert env.enviar(3, T0 + 40 * 60 + 30, T0 + 60 * 60, lambda ts: 7.5)["alertas_nuevas"] == []


def test_si_los_canales_fallan_la_alerta_igual_se_crea_y_se_registra(tmp_path):
    env = Entorno(tmp_path, outbox="/no_existe/outbox.jsonl")
    crear_excursion(env)
    with env.db() as db:
        assert all(n.estado == "error" for n in db.scalars(select(Notificacion)))
        assert any("Falló el envío" in e.texto for e in db.scalars(select(Evento)))
    assert env.estado()["alertas_abiertas"][0]["tipo"] == "excursion"
    env.cerrar()


def test_silencio_de_un_nodo_alerta_a_los_4min_sin_duplicar(env):
    env.enviar(4, T0 - 600, T0, lambda ts: 1.8)
    env.t = T0 + 4 * 60 - 1
    assert tick(env)["alertas_nuevas"] == []
    env.t += 1
    nuevas = tick(env)["alertas_nuevas"]
    assert len(nuevas) == 1
    a = env.c.get("/api/alertas", headers=env.usuario()).json()[0]
    assert a["tipo"] == "sin_datos" and "no reporta hace 4min" in a["mensaje"]
    estado = env.estado()["equipos"][3]
    assert not estado["reportando"] and estado["lectura_vigente"]
    env.t = T0 + 20 * 60
    assert tick(env)["alertas_nuevas"] == []


def test_vigilante_detecta_el_silencio_dentro_de_5min(tmp_path, monkeypatch):
    """Ejecuta el vigilante de la app con un reloj simulado y el corte en la peor fase del ciclo."""
    from nevvera import api, servicio
    from nevvera.config import Config

    terminado = threading.Event()
    tick_real = servicio.tick

    def esperar(segundos):
        if env.t >= T0 + 6 * 60:
            terminado.set()
            return True
        env.t += segundos
        return False

    def tick_con_demora(db, cfg, canales, ahora):
        tick_real(db, cfg, canales, ahora)
        env.t += 6  # tiempo simulado de trabajo en cada revisión

    parada = SimpleNamespace(wait=esperar, set=terminado.set)
    monkeypatch.setattr(api, "threading", SimpleNamespace(
        Event=lambda: parada, RLock=threading.RLock, Thread=threading.Thread,
    ))
    monkeypatch.setattr(api, "time", SimpleNamespace(monotonic=lambda: env.t))
    monkeypatch.setattr(servicio, "tick", tick_con_demora)
    env = Entorno(tmp_path)
    try:
        env.enviar(4, T0, T0, lambda _: 1.8)
        env.cfg.watchdog_segundos = Config().watchdog_segundos
        env.t = T0 - 1  # el último contacto fue un segundo después del inicio del ciclo
        with env.c:
            assert terminado.wait(5), "El vigilante no terminó la simulación"
            alertas = env.c.get("/api/alertas", headers=env.usuario()).json()
        alerta, = [dato for dato in alertas if dato["tipo"] == "sin_datos"]
        demora = alerta["creada"] - T0
        assert demora <= 5 * 60
        assert demora == 269
        print(f"Silencio detectado en {demora}s con reloj simulado.")
    finally:
        env.app.state.engine.dispose()


def test_silencio_se_configura_por_variable_de_entorno(monkeypatch):
    from nevvera.config import Config

    monkeypatch.setenv("NEVVERA_SILENCIO_MIN", "3")
    assert Config.desde_entorno().silencio_min == 3


def test_silencio_confirmado_no_vuelve_a_alertar(env):
    env.enviar(4, T0 - 600, T0, lambda ts: 1.8)
    env.t = T0 + 5 * 60
    aid = tick(env)["alertas_nuevas"][0]
    env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario(),
               json={"causa": "Corte de luz", "acciones": ["Revisé el nodo y el WiFi"]})
    env.t = T0 + 30 * 60
    assert tick(env)["alertas_nuevas"] == []


def test_nodos_sin_lecturas_no_generan_silencio(env):
    env.t = T0 + 3600
    assert tick(env)["alertas_nuevas"] == []


def test_escalamiento_a_los_10min_a_los_encargados_fuera_de_horario_y_al_dueno(env):
    aid = crear_excursion(env)
    antes = len(env.outbox())
    env.t += 9 * 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    assert len(env.outbox()) == antes
    env.t += 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    nuevos = env.outbox()[antes:]
    assert len(nuevos) == 4                                  # encargada de noche y dueño, por 2 canales
    assert all(m["texto"].startswith("ESCALADA") for m in nuevos)
    assert next(a for a in env.c.get("/api/alertas", headers=env.usuario()).json() if a["id"] == aid)["escalada"]
    env.t += 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    assert len(env.outbox()) == antes + 4                    # no se repite


def test_confirmar_antes_de_10min_detiene_el_escalamiento(env):
    aid = crear_excursion(env)
    antes = len(env.outbox())
    env.c.post(f"/api/alertas/{aid}/abrir", headers=env.usuario())
    env.t += 60
    env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario(),
               json={"causa": "Puerta mal cerrada", "acciones": ["Cerré la puerta"]})
    env.t += 11 * 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    assert len(env.outbox()) == antes


def test_confirmacion_mide_el_tiempo_desde_que_se_abre_la_alerta(env):
    aid = crear_excursion(env)
    env.t += 5
    env.c.post(f"/api/alertas/{aid}/abrir", headers=env.usuario())
    env.t += 74
    r = env.c.post(f"/api/alertas/{aid}/confirmar", headers=env.usuario(),
                   json={"causa": "Falla del compresor", "acciones": ["Llamé a servicio técnico", "Revisé el equipo"]})
    assert r.status_code == 200
    d = r.json()
    assert d["estado"] == "abierta" and d["accion_ts"] == env.t and d["t_conf_s"] == 74 and len(d["acciones"]) == 2


def test_confirmacion_solo_acepta_el_catalogo_cerrado_y_una_vez(env):
    aid = crear_excursion(env)
    h = env.usuario()
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h,
                      json={"causa": "Texto libre inventado", "acciones": ["Cerré la puerta"]}).status_code == 422
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h,
                      json={"causa": "Corte de luz", "acciones": []}).status_code == 422
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h,
                      json={"causa": "Corte de luz", "acciones": ["Hice algo raro"]}).status_code == 422
    ok = {"causa": "Corte de luz", "acciones": ["Revisé el equipo"]}
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h, json=ok).status_code == 200
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h, json=ok).status_code == 422


def test_el_rol_lectura_no_puede_abrir_ni_confirmar(env):
    aid = crear_excursion(env)
    h = env.usuario("lectura")
    assert env.c.post(f"/api/alertas/{aid}/abrir", headers=h).status_code == 403
    assert env.c.post(f"/api/alertas/{aid}/confirmar", headers=h,
                      json={"causa": "Corte de luz", "acciones": ["Revisé el equipo"]}).status_code == 403
    assert env.c.get("/api/estado", headers=h).status_code == 200


def test_el_historial_no_genera_alertas_en_vivo(env):
    env.t = T0 + 10 * 3600
    r = env.enviar(3, T0, T0 + 5 * 3600, lambda ts: 9.0)      # 5h de datos viejos sobre el límite
    assert r["alertas_nuevas"] == []


def test_deriva_se_avisa_con_mas_de_24h_de_anticipacion(env_corto):
    env = env_corto
    base, pend, limite = 3.2, 0.05, 5.0
    r = random.Random(7)
    inicio = T0 - 30 * 3600                       # 30h de datos normales, 24h cuentan como línea base
    inicio_deriva = T0

    def temp(ts):
        sube = pend * (ts - inicio_deriva) / 3600 if ts > inicio_deriva else 0
        return base + sube + r.gauss(0, 0.1)

    detectada = None
    for hora in range(30 + 60):
        desde = inicio + hora * 3600
        env.t = desde + 3600
        resp = env.enviar(3, desde, desde + 3599, temp)
        if resp["alertas_nuevas"]:
            detectada = hora
            break
    assert detectada is not None and detectada >= 30, "no debe haber falsa alarma antes de la deriva"
    horas_de_deriva = detectada - 30 + 1
    temp_al_detectar = base + pend * horas_de_deriva
    assert temp_al_detectar < limite
    assert (limite - temp_al_detectar) / pend >= 24
    a = env.c.get("/api/alertas", headers=env.usuario()).json()[0]
    assert a["tipo"] == "deriva" and "llegaría a 5°C" in a["mensaje"]
    eq = env.estado()["equipos"][2]
    assert eq["estado"] == "deriva" and abs(eq["pendiente_c_dia"] - pend * 24) < 0.3   # ≈ 1,2°C por día
    assert {m["texto"].split(".")[0] for m in env.outbox()} == {"AVISO TEMPRANO"}


def test_vaciar_el_historial_tras_un_corte_no_cuenta_como_silencio(env):
    """Un nodo que reconecta y envía 4h atrasadas está reportando, aunque sus lecturas sean viejas."""
    env.enviar(4, T0 - 4 * 3600, T0 - 3 * 3600, lambda ts: 1.8)
    env.t = T0 + 600
    env.enviar(4, T0 - 3 * 3600 + 30, T0, lambda ts: 1.8)
    assert tick(env)["alertas_nuevas"] == []
    assert env.estado()["equipos"][3]["reportando"] is True


def test_nodo_con_reloj_adelantado_igual_alerta(env):
    """Defecto D7: con el reloj del nodo 20s adelantado no se creaba la alerta de excursión."""
    adelanto = 20
    env.enviar(3, T0 - 3600 + adelanto, T0 - 30 + adelanto, lambda ts: 3.2)
    env.t = T0 + 16 * 60
    r = env.enviar(3, T0 + adelanto, T0 + 16 * 60 + adelanto, lambda ts: 7.0)
    assert len(r["alertas_nuevas"]) == 1


def test_lectura_con_mas_adelanto_del_tolerado_se_rechaza(env):
    """Más de 5min de adelanto se rechaza. El nodo deja de reportar y salta el aviso de silencio."""
    ok = {"lecturas": [{"seq": 1, "ts": T0 + env.cfg.desfase_max_s, "temp_c": 3}]}
    assert env.c.post("/api/lecturas", json=ok, headers=env.nodo(1)).status_code == 200
    malo = {"lecturas": [{"seq": 2, "ts": T0 + env.cfg.desfase_max_s + 1, "temp_c": 3}]}
    assert env.c.post("/api/lecturas", json=malo, headers=env.nodo(1)).status_code == 422


def test_tolerancia_cero_alerta_con_la_primera_lectura_sobre_el_limite(env):
    """Con tolerancia 0 (demo) se creaba una alerta con la temperatura en rango: «lleva 0min, marca 3,3°C»."""
    from nevvera.modelos import Equipo
    with env.db() as db:
        db.get(Equipo, 3).tolerancia_min = 0
        db.commit()
    env.t = T0
    assert env.enviar(3, T0 - 600, T0, lambda ts: 3.3)["alertas_nuevas"] == []
    env.t = T0 + 30
    r = env.enviar(3, T0 + 30, T0 + 30, lambda ts: 7.5)
    assert len(r["alertas_nuevas"]) == 1


# Horario de cada encargado (T-N6)

def fijar_horario(env, membresia, desde, hasta):
    r = env.c.put(f"/api/miembros/{membresia}/horario", headers=env.usuario("dueno"),
                  json={"horario_desde": desde, "horario_hasta": hasta})
    assert r.status_code == 200, r.text
    return r.json()


def correos_avisados(env, desde=0):
    return {m["destino"] for m in env.outbox()[desde:] if m["canal"] == "correo"}


def test_cada_encargado_recibe_el_aviso_en_su_propio_horario(env):
    # T0 es 12:00 en Santiago. Javiera (usuario2) de 13:00 a 21:00 y Camila (usuario3) de 06:00 a 14:00
    fijar_horario(env, 2, "13:00", "21:00")
    assert fijar_horario(env, 3, "06:00", "14:00")["de_turno"] is True
    aid = crear_excursion(env)              # se crea a las 12:16
    assert correos_avisados(env) == {"usuario3@ejemplo.cl"}
    d = env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()
    assert set(d["escala_a"]) == {"Javiera Soto", "Pedro Muñoz"}
    antes = len(env.outbox())
    env.t += 10 * 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    assert correos_avisados(env, antes) == {"usuario2@ejemplo.cl", "usuario1@ejemplo.cl"}


def test_horarios_que_se_cruzan_avisan_a_ambos_encargados(env):
    fijar_horario(env, 3, "11:00", "15:00")
    crear_excursion(env)
    assert correos_avisados(env) == {"usuario2@ejemplo.cl", "usuario3@ejemplo.cl"}


def test_escalamiento_al_cambiar_turno_avisa_al_encargado_que_no_recibio_la_alerta(env):
    fijar_horario(env, 2, "08:00", "12:20")
    fijar_horario(env, 3, "12:20", "08:00")
    aid = crear_excursion(env)  # 12:16: el primer aviso va a Javiera.
    assert correos_avisados(env) == {"usuario2@ejemplo.cl"}
    esperado = {"Camila Rojas", "Pedro Muñoz"}
    assert set(env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()["escala_a"]) == esperado
    antes = len(env.outbox())
    env.t += 9 * 60  # 12:25: Camila ya está de turno, pero todavía debe recibir el escalamiento.
    assert set(env.c.get(f"/api/alertas/{aid}", headers=env.usuario()).json()["escala_a"]) == esperado
    env.t += 60
    env.mantener(3, lambda ts: 7.0)
    tick(env)
    assert correos_avisados(env, antes) == {"usuario3@ejemplo.cl", "usuario1@ejemplo.cl"}


def test_horario_que_cruza_la_medianoche(env):
    from nevvera.servicio import de_turno
    from nevvera.modelos import Membresia
    noche = Membresia(horario_desde=22 * 60, horario_hasta=6 * 60 + 30)
    assert [de_turno(noche, h * 60) for h in (21, 22, 23, 0, 6, 7, 12)] == [False, True, True, True, True, False, False]
    assert de_turno(noche, 6 * 60 + 29) and not de_turno(noche, 6 * 60 + 30)
    assert not de_turno(Membresia(), 600)
    # A las 12:16 nadie está en su horario: el aviso inicial va al dueño
    fijar_horario(env, 2, "22:00", "06:30")
    crear_excursion(env)
    assert correos_avisados(env) == {"usuario1@ejemplo.cl"}


def test_solo_el_dueno_cambia_horarios_de_encargados_de_su_local_y_queda_en_la_bitacora(env):
    cuerpo = {"horario_desde": "09:00", "horario_hasta": "17:00"}
    assert env.c.put("/api/miembros/2/horario", headers=env.usuario(), json=cuerpo).status_code == 403
    assert env.c.put("/api/miembros/4/horario", headers=env.usuario("dueno"), json=cuerpo).status_code == 422   # lectura
    assert env.c.put("/api/miembros/99/horario", headers=env.usuario("dueno"), json=cuerpo).status_code == 404
    assert env.c.put("/api/miembros/2/horario", headers=env.usuario("dueno"),
                     json={"horario_desde": "09:00", "horario_hasta": "09:00"}).status_code == 422
    m = fijar_horario(env, 2, "09:00", "17:00")
    assert (m["horario_desde"], m["horario_hasta"]) == ("09:00", "17:00")
    bit = env.c.get("/api/bitacora", headers=env.usuario("dueno")).json()
    assert bit[0]["texto"] == "Horario de la persona N.º 2: de 09:00 a 17:00" and bit[0]["actor"] == "Pedro Muñoz (Dueño)"
    env.c.post("/api/miembros/2/revocar", headers=env.usuario("dueno"))
    assert env.c.put("/api/miembros/2/horario", headers=env.usuario("dueno"), json=cuerpo).status_code == 404


def test_avisos_en_segundo_plano_no_pierden_notificaciones_en_rafaga(env):
    """Varias alertas disparadas seguidas sin esperar entre sí registran todas sus notificaciones y mantienen la bitácora íntegra."""
    for equipo in (1, 3, 4):
        env.enviar(equipo, T0 - 3600, T0 - 30, lambda ts: 3.2, esperar=False)
    env.t = T0 + 16 * 60
    creadas = []
    for equipo in (1, 3, 4):
        r = env.enviar(equipo, T0, T0 + 16 * 60, lambda ts: 7.5, esperar=False)
        creadas += r["alertas_nuevas"]
    assert len(creadas) == 3
    env.esperar_avisos()
    assert len(env.outbox()) == 6
    with env.db() as db:
        notis = db.scalars(select(Notificacion)).all()
        assert len(notis) == 6 and {n.alerta_id for n in notis} == set(creadas)
        assert all(n.estado == "ok" for n in notis)
    assert env.c.get("/api/bitacora/verificar", headers=env.usuario()).json()["integra"] is True


def test_al_arrancar_reenvia_alertas_abiertas_sin_notificacion(tmp_path):
    """Si el proceso cae tras guardar una alerta y antes de enviarla, al arrancar reenvía solo las pendientes."""
    url, outbox = f"sqlite:///{tmp_path / 'reinicio.db'}", str(tmp_path / "outbox.jsonl")
    env1 = Entorno(tmp_path, url=url, outbox=outbox)
    ya_avisada = crear_excursion(env1, equipo=1)
    antes = len(env1.outbox())
    with env1.db() as db:
        huerfana = Alerta(equipo_id=3, tipo="excursion", estado="abierta", creada=T0 + 960,
                          mensaje="Vitrina de carnes lleva 16min sobre 5°C. Ahora marca 7,5°C.")
        cerrada = Alerta(equipo_id=4, tipo="excursion", estado="resuelta", creada=T0 + 960,
                         resuelta_ts=T0 + 1300, mensaje="Ya resuelta.")
        db.add_all([huerfana, cerrada])
        db.commit()
        huerfana_id, cerrada_id = huerfana.id, cerrada.id
    env1.cerrar()

    env2 = Entorno(tmp_path, url=url, outbox=outbox)
    try:
        env2.esperar_avisos()
        nuevos = env2.outbox()[antes:]
        assert len(nuevos) == 2 and all("Vitrina de carnes" in m["texto"] for m in nuevos)
        with env2.db() as db:
            por_alerta = {}
            for n in db.scalars(select(Notificacion)):
                por_alerta.setdefault(n.alerta_id, []).append(n.estado)
            assert por_alerta[ya_avisada] == ["ok", "ok"]
            assert por_alerta[huerfana_id] == ["ok", "ok"]
            assert cerrada_id not in por_alerta
        assert env2.c.get("/api/bitacora/verificar", headers=env2.usuario()).json()["integra"] is True
    finally:
        env2.cerrar()

    # Un segundo reinicio no duplica el aviso porque ya tiene Notificacion registrada.
    env3 = Entorno(tmp_path, url=url, outbox=outbox)
    try:
        env3.esperar_avisos()
        assert len(env3.outbox()) == antes + 2
    finally:
        env3.cerrar()
