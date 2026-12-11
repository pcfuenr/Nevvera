"""Derechos de los titulares y consentimiento (Ley 21.719), verificador de reportes y retención de 12 meses."""
import hashlib
import os
import subprocess
import sys

from sqlalchemy import select

from nevvera import servicio
from nevvera.modelos import (Alerta, Consentimiento, Evento, Lectura, Local, MediaHoraria, Membresia, ReporteEmitido, SesionAcceso,
                             SolicitudDerecho, Usuario)
from tests.conftest import T0

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# Datos personales

def test_derecho_de_acceso_entrega_los_datos_y_los_demas_quedan_registrados(env):
    h = env.usuario()
    r = env.c.post("/api/derechos", json={"tipo": "acceso"}, headers=h).json()
    assert r["estado"] == "atendida" and r["datos"]["rol"] == "Encargado"
    assert r["datos"]["consentimientos"][0]["otorgado"] is True
    s = env.c.post("/api/derechos", json={"tipo": "supresion"}, headers=h).json()
    assert s["estado"] == "recibida" and "datos" not in s
    assert env.c.post("/api/derechos", json={"tipo": "inventado"}, headers=h).status_code == 422
    assert [q["tipo"] for q in env.c.get("/api/derechos", headers=h).json()] == ["supresion", "acceso"]
    assert env.c.get("/api/bitacora/verificar", headers=h).json()["integra"]


def test_ver_mis_datos_no_crea_solicitudes_ni_registros(env):
    h = env.usuario()
    with env.db() as db:
        eventos = db.scalar(select(Evento.n).order_by(Evento.n.desc()))
    for _ in range(3):
        r = env.c.get("/api/mis-datos", headers=h)
        assert r.status_code == 200
    d = r.json()
    assert d["rol"] == "Encargado" and d["nombre"] == "Javiera Soto" and d["consentimientos"][0]["otorgado"] is True
    assert d["solicitudes"] == []
    with env.db() as db:
        assert db.scalars(select(SolicitudDerecho)).all() == []
        assert db.scalar(select(Evento.n).order_by(Evento.n.desc())) == eventos
    # Entrega lo mismo que la solicitud formal de acceso, que sí queda registrada
    formal = env.c.post("/api/derechos", json={"tipo": "acceso"}, headers=h).json()
    assert env.c.get("/api/mis-datos", headers=h).json() == formal["datos"]
    with env.db() as db:
        assert db.scalar(select(Evento.n).order_by(Evento.n.desc())) == eventos + 1


def test_ver_mis_datos_exige_sesion_y_muestra_solo_lo_propio(env):
    assert env.c.get("/api/mis-datos").status_code == 401
    assert env.c.get("/api/mis-datos", headers={"x-api-key": "inventada"}).status_code == 401
    assert env.c.get("/api/mis-datos", headers=env.usuario("encargado2")).json()["nombre"] == "Camila Rojas"
    assert env.c.get("/api/mis-datos", headers=env.usuario("lectura")).json()["rol"] == "Lectura"


def test_derechos_exige_acceso_y_cada_persona_ve_solo_lo_suyo(env):
    assert env.c.post("/api/derechos", json={"tipo": "acceso"}).status_code == 401
    env.c.post("/api/derechos", json={"tipo": "oposicion"}, headers=env.usuario())
    assert env.c.get("/api/derechos", headers=env.usuario("encargado2")).json() == []


def test_dueno_resuelve_rectificacion_y_solo_ve_solicitudes_de_su_local(env):
    pedir = env.c.post("/api/derechos", json={"tipo": "rectificacion"}, headers=env.usuario()).json()
    dueno = env.usuario("dueno")
    pendientes = env.c.get("/api/derechos/pendientes", headers=dueno)
    assert pendientes.status_code == 200
    assert [q["id"] for q in pendientes.json()] == [pedir["solicitud"]]
    assert env.c.get("/api/derechos/pendientes", headers=env.usuario()).status_code == 403
    with env.db() as db:
        otro = Local(nombre="Otro local")
        db.add(otro)
        db.flush()
        db.add(Membresia(usuario_id=1, local_id=otro.id, rol="dueno", activa=True, desde=env.t))
        db.commit()
        otro_id = otro.id
    sesion = env.c.post("/api/auth/sesion", json={"clave": "dueno-demo", "local_id": otro_id}).json()["token"]
    assert env.c.get("/api/derechos/pendientes", headers={"x-api-key": sesion}).json() == []

    r = env.c.post(f"/api/derechos/{pedir['solicitud']}/resolver", headers=dueno,
                   json={"nombre": "Javiera Soto Actualizada", "correo": "javiera@ejemplo.cl"})
    assert r.status_code == 200 and r.json()["estado"] == "atendida"
    assert env.c.get("/api/derechos", headers=env.usuario()).json()[0]["estado"] == "atendida"
    with env.db() as db:
        persona = db.get(Usuario, 2)
        assert (persona.nombre, persona.correo) == ("Javiera Soto Actualizada", "javiera@ejemplo.cl")
        solicitud = db.get(SolicitudDerecho, pedir["solicitud"])
        assert solicitud.resuelta_ts == env.t and solicitud.resuelta_por_uid == 1
    assert env.c.get("/api/bitacora/verificar", headers=dueno).json()["integra"]


def test_supresion_revoca_solo_la_membresia_del_local_y_cierra_solicitud(env):
    solicitud = env.c.post("/api/derechos", json={"tipo": "supresion"}, headers=env.usuario()).json()
    with env.db() as db:
        otro = Local(nombre="Otro local")
        db.add(otro)
        db.flush()
        db.add(Membresia(usuario_id=2, local_id=otro.id, rol="lectura", activa=True, desde=env.t))
        db.flush()
        otro_id = otro.id
        db.commit()

    r = env.c.post(f"/api/derechos/{solicitud['solicitud']}/resolver",
                   headers=env.usuario("dueno"), json={})
    assert r.status_code == 200
    with env.db() as db:
        membresias = db.scalars(select(Membresia).where(Membresia.usuario_id == 2).order_by(Membresia.id)).all()
        assert [(m.local_id, m.activa) for m in membresias] == [(1, False), (otro_id, True)]
    assert env.c.post(f"/api/derechos/{solicitud['solicitud']}/resolver",
                      headers=env.usuario("dueno"), json={}).status_code == 409


def test_oposicion_retira_whatsapp_y_avisa_desde_el_dia_20(env):
    env.c.post("/api/consentimiento", json={"sms": True}, headers=env.usuario())
    solicitud = env.c.post("/api/derechos", json={"tipo": "oposicion"}, headers=env.usuario()).json()
    env.t += 20 * 86400
    dueno = env.usuario("dueno")
    q = env.c.get("/api/derechos/pendientes", headers=dueno).json()[0]
    assert q["aviso_plazo"] is True and q["plazo_vencido"] is False
    assert q["dias_abierta"] == 20
    env.t += 10 * 86400
    q = env.c.get("/api/derechos/pendientes", headers=dueno).json()[0]
    assert q["plazo_vencido"] is True and q["dias_abierta"] == 30

    r = env.c.post(f"/api/derechos/{solicitud['solicitud']}/resolver", headers=dueno, json={})
    assert r.status_code == 200
    with env.db() as db:
        assert db.get(Usuario, 2).consent_wa is False and db.get(Usuario, 2).consent_sms is False
        historial = db.scalars(select(Consentimiento).where(Consentimiento.usuario_id == 2)
                               .order_by(Consentimiento.id)).all()
        assert [(c.canal, c.otorgado) for c in historial[-2:]] == [("whatsapp", False), ("sms", False)]
    assert env.c.get("/api/bitacora/verificar", headers=dueno).json()["integra"]


def test_dueno_puede_rechazar_supresion_y_oposicion_con_motivo_visible(env):
    dueno = env.usuario("dueno")
    for tipo in ("supresion", "oposicion"):
        solicitud = env.c.post("/api/derechos", json={"tipo": tipo}, headers=env.usuario()).json()
        ruta = f"/api/derechos/{solicitud['solicitud']}/rechazar"
        assert env.c.post(ruta, headers=dueno, json={"motivo": "   "}).status_code == 422
        rechazo = env.c.post(ruta, headers=dueno, json={"motivo": "No corresponde en este caso"})
        assert rechazo.status_code == 200 and rechazo.json()["estado"] == "rechazada"
        solicitante = env.c.get("/api/derechos", headers=env.usuario()).json()[0]
        assert solicitante["estado"] == "rechazada"
        assert solicitante["motivo_rechazo"] == "No corresponde en este caso"
        assert env.c.post(ruta, headers=dueno, json={"motivo": "Segundo intento"}).status_code == 409

    rectificacion = env.c.post("/api/derechos", json={"tipo": "rectificacion"},
                               headers=env.usuario()).json()["solicitud"]
    assert env.c.post(f"/api/derechos/{rectificacion}/rechazar", headers=dueno,
                      json={"motivo": "No corresponde"}).status_code == 409
    assert env.c.get("/api/bitacora/verificar", headers=dueno).json()["integra"]


def test_rectificar_no_devuelve_los_datos_de_una_persona_seudonimizada(env):
    """D16: resolver una rectificación antigua volvía a guardar el nombre y el correo ya borrados."""
    solicitud = env.c.post("/api/derechos", json={"tipo": "rectificacion"}, headers=env.usuario()).json()["solicitud"]
    dueno = env.usuario("dueno")
    pendiente = env.c.get("/api/derechos/pendientes", headers=dueno).json()[0]
    assert pendiente["seudonimizada"] is False
    assert env.c.post(f"/api/miembros/{pendiente['membresia_id']}/revocar", headers=dueno).status_code == 200
    env.t += (env.cfg.baja_dias + 1) * 86400
    with env.db() as db:
        servicio.retencion(db, env.cfg, env.t)
        db.commit()

    assert env.c.get("/api/derechos/pendientes", headers=dueno).json()[0]["seudonimizada"] is True
    r = env.c.post(f"/api/derechos/{solicitud}/resolver", headers=dueno,
                   json={"nombre": "Javiera Soto", "correo": "javiera@ejemplo.cl"})
    assert r.status_code == 409
    with env.db() as db:
        persona = db.get(Usuario, 2)
        assert (persona.nombre, persona.correo) == ("Persona retirada N.º 2", None)
    # La solicitud se puede cerrar con un rechazo, para que no quede pendiente para siempre
    assert env.c.post(f"/api/derechos/{solicitud}/rechazar", headers=dueno,
                      json={"motivo": "Datos ya borrados"}).status_code == 200
    assert env.c.get("/api/derechos/pendientes", headers=dueno).json() == []
    assert env.c.get("/api/bitacora/verificar", headers=dueno).json()["integra"]


def test_cada_cambio_de_consentimiento_queda_en_el_historial(env):
    h = env.usuario()
    env.c.post("/api/consentimiento", json={"whatsapp": False}, headers=h)
    env.t += 60
    env.c.post("/api/consentimiento", json={"whatsapp": True}, headers=h)
    with env.db() as db:
        filas = db.scalars(select(Consentimiento).where(Consentimiento.usuario_id == 2).order_by(Consentimiento.id)).all()
    assert [f.otorgado for f in filas] == [True, False, True] and filas[2].ts - filas[1].ts == 60


def test_consentimiento_sms_es_independiente_y_deja_historial_por_canal(env):
    h = env.usuario()
    assert env.c.get("/api/yo", headers=h).json()["sms"] is False
    assert env.c.post("/api/consentimiento", json={}, headers=h).status_code == 422
    activado = env.c.post("/api/consentimiento", json={"sms": True}, headers=h)
    assert activado.status_code == 200 and activado.json() == {"whatsapp": True, "sms": True}
    assert env.c.get("/api/yo", headers=h).json()["whatsapp"] is True
    env.t += 60
    retirado = env.c.post("/api/consentimiento", json={"sms": False}, headers=h)
    assert retirado.status_code == 200 and retirado.json()["sms"] is False
    with env.db() as db:
        persona = db.get(Usuario, 2)
        historial = db.scalars(select(Consentimiento).where(
            Consentimiento.usuario_id == 2, Consentimiento.canal == "sms"
        ).order_by(Consentimiento.id)).all()
        assert persona.consent_wa is True and persona.consent_sms is False
        assert [(c.otorgado, c.ts) for c in historial] == [(True, env.t - 60), (False, env.t)]


# Verificador de reportes

def reporte(env):
    env.enviar(3, T0 - 7200, T0 - 1, lambda ts: 3.2)
    env.t = T0
    return env.c.get("/api/reporte.csv", headers=env.usuario()).text


def test_el_verificador_por_api_distingue_un_reporte_alterado(env):
    csv = reporte(env)
    assert env.c.post("/api/reporte/verificar", json={"texto": csv}).json()["integro"] is True
    assert env.c.post("/api/reporte/verificar", json={"texto": csv.replace("3.20", "9.90")}).json()["integro"] is False
    r = env.c.post("/api/reporte/verificar", json={"texto": "hora,equipo\n"}).json()
    assert r["integro"] is False and "sha256" in r["motivo"]


def recalcular(csv, de, a):
    """Lo que haría alguien que altera el reporte: cambia una cifra y vuelve a calcular el SHA-256."""
    cuerpo = csv.rstrip("\n").rsplit("\n", 1)[0].replace(de, a)
    return cuerpo + "\nsha256," + hashlib.sha256(cuerpo.encode()).hexdigest() + "\n"


def test_un_reporte_alterado_con_el_hash_recalculado_no_pasa(env):
    csv = reporte(env)
    falso = recalcular(csv, "3.20", "4.10")
    r = env.c.post("/api/reporte/verificar", json={"texto": falso}).json()
    assert r["esperado"] == r["calculado"]                       # el código sí calza con el contenido...
    assert r["integro"] is False and r["emitido"] is False       # ...pero el servidor nunca emitió ese reporte
    assert "no emitió" in r["motivo"]
    bueno = env.c.post("/api/reporte/verificar", json={"texto": csv}).json()
    assert bueno["integro"] is True and bueno["emitido"] is True and bueno["reporte"]["n"] == 1


def test_cada_reporte_emitido_queda_guardado_y_en_la_bitacora_sin_duplicar(env):
    csv = reporte(env)
    assert env.c.get("/api/reporte.csv", headers=env.usuario()).text == csv      # el mismo reporte otra vez
    with env.db() as db:
        emitidos = db.scalars(select(ReporteEmitido)).all()
        assert len(emitidos) == 1 and emitidos[0].hash == csv.rstrip("\n").rsplit(",", 1)[1]
        assert (emitidos[0].desde, emitidos[0].hasta) == (T0 - 24 * 3600, T0)
    bit = env.c.get("/api/bitacora", headers=env.usuario("dueno")).json()
    assert sum(e["tipo"] == "Reporte" for e in bit) == 1
    assert bit[0]["tipo"] == "Reporte" and "Reporte N.º 1 emitido" in bit[0]["texto"]
    assert env.c.get("/api/bitacora/verificar", headers=env.usuario("dueno")).json()["integra"]


def test_reporte_por_fechas_de_mas_de_7_dias(env):
    env.enviar(3, T0 - 20 * 86400, T0 - 20 * 86400 + 3600, lambda ts: 3.2)    # lecturas de hace 20 días
    env.enviar(3, T0 - 7200, T0 - 1, lambda ts: 3.2)
    env.t = T0                                                                # T0 = 2024-10-28 15:00 UTC
    h = env.usuario()
    semana = env.c.get("/api/reporte.csv", headers=h, params={"horas": 168}).text
    mes = env.c.get("/api/reporte.csv", headers=h, params={"desde": "2024-10-01", "hasta": "2024-10-28"})
    assert mes.status_code == 200 and mes.headers["X-Reporte"]
    assert "2024-10-08" in mes.text and "2024-10-08" not in semana
    assert "2024-10-28 14:00" in mes.text and "2024-10-28 15:00" not in mes.text   # solo horas completas
    largo = env.c.get("/api/reporte.csv", headers=h, params={"horas": 30 * 24}).text
    assert "2024-10-08" in largo


def test_el_periodo_registrado_cubre_la_alerta_de_la_hora_en_curso(env):
    """Una alerta de hace minutos sale en el reporte y queda dentro del período guardado."""
    env.enviar(3, T0 - 1800, T0 - 1, lambda ts: 8.0)                          # excursión de hace minutos
    env.t = T0 + 600
    csv = env.c.get("/api/reporte.csv", headers=env.usuario()).text
    assert "excursion" in csv.split("\nalerta,", 1)[1]
    with env.db() as db:
        alerta = db.scalars(select(Alerta)).first()
        emitido = db.scalars(select(ReporteEmitido)).one()
        assert emitido.desde <= alerta.creada <= emitido.hasta == T0 + 600


def test_reporte_por_fechas_rechaza_periodos_invalidos(env):
    h = env.usuario()
    for params in ({"desde": "2024-10-10"}, {"desde": "2024-10-10", "hasta": "ayer"},
                   {"desde": "2024-10-10", "hasta": "2024-10-01"}, {"desde": "2023-01-01", "hasta": "2024-10-01"},
                   {"desde": "2024-11-01", "hasta": "2024-11-02"}):
        assert env.c.get("/api/reporte.csv", headers=h, params=params).status_code == 422, params
    assert env.c.get("/api/reporte.csv", headers=env.usuario("lectura"), params={"desde": "2024-10-01",
                                                                                 "hasta": "2024-10-02"}).status_code == 403


def test_el_verificador_de_linea_de_comandos_usa_el_codigo_de_salida(env, tmp_path):
    csv = reporte(env)
    bueno, malo = tmp_path / "bueno.csv", tmp_path / "malo.csv"
    bueno.write_text(csv, encoding="utf-8")
    malo.write_text(csv.replace("3.20", "9.90"), encoding="utf-8")
    ok = subprocess.run([sys.executable, "-m", "nevvera.verificar_reporte", str(bueno)], cwd=RAIZ, capture_output=True, text=True)
    mal = subprocess.run([sys.executable, "-m", "nevvera.verificar_reporte", str(malo)], cwd=RAIZ, capture_output=True, text=True)
    assert ok.returncode == 0 and "ÍNTEGRO" in ok.stdout
    assert mal.returncode == 1 and "ALTERADO" in mal.stdout


# Retención de 12 meses

def test_la_retencion_borra_lecturas_de_mas_de_12_meses_y_deja_la_media_horaria(env):
    vieja, reciente = T0 - 400 * 86400, T0 - 10 * 86400
    with env.app.state.escribir() as db:
        db.add_all([Lectura(nodo_id=1, seq=1, ts=vieja, temp=3.0), Lectura(nodo_id=1, seq=2, ts=reciente, temp=3.0),
                    MediaHoraria(equipo_id=1, hora=vieja // 3600, suma=3.0, n=1),
                    SesionAcceso(token_hash="x" * 64, usuario_id=1, expira=T0 - 1)])
        db.flush()
        assert servicio.retencion(db, env.cfg, T0) == 1
    with env.db() as db:
        assert [lectura.seq for lectura in db.scalars(select(Lectura))] == [2]
        assert db.get(MediaHoraria, (1, vieja // 3600)) is not None
        assert db.get(SesionAcceso, "x" * 64) is None
        assert any("Retención" in e.texto for e in db.scalars(select(Evento)))
    assert env.c.get("/api/bitacora/verificar", headers=env.usuario()).json()["integra"]


def test_el_aviso_de_privacidad_se_pide_una_vez_y_se_guarda(env):
    h = env.usuario()
    yo = env.c.get("/api/yo", headers=h).json()
    assert yo["privacidad_requerida"] is True and yo["privacidad_vigente"] == "1.0"

    r = env.c.post("/api/privacidad/aceptar", headers=h,
                   json={"version": "1.0"})
    assert r.status_code == 200
    assert r.json()["aceptada"] is True

    yo = env.c.get("/api/yo", headers=h).json()
    assert yo["privacidad_requerida"] is False
    assert yo["privacidad_version"] == "1.0"

    with env.db() as db:
        persona = db.get(Usuario, 2)
        assert persona.privacidad_aceptada_ts == env.t
        assert persona.privacidad_version == "1.0"
    bit = env.c.get("/api/bitacora", headers=h).json()
    assert bit[0]["texto"] == "Aviso de privacidad versión 1.0 aceptado"


def test_el_aviso_de_privacidad_requiere_version_actual(env):
    env.cfg.dev = False
    h = env.usuario()
    assert env.c.post("/api/privacidad/aceptar", headers=h,
                      json={"version": "2.0"}).status_code == 422

    env.c.post("/api/privacidad/aceptar", headers=h,
               json={"version": "1.0"})
    with env.db() as db:
        db.get(Usuario, 2).privacidad_version = "0.9"
        db.commit()
    assert env.c.get("/api/yo", headers=h).json()["privacidad_requerida"] is True
    assert env.c.get("/api/estado", headers=h).status_code == 403


def test_sin_aceptar_privacidad_no_se_pueden_usar_apis(env):
    env.cfg.dev = False
    h = env.usuario()
    assert env.c.get("/api/estado", headers=h).status_code == 403
    assert env.c.get("/api/miembros", headers=h).status_code == 403

    r = env.c.post("/api/privacidad/aceptar", headers=h,
                   json={"version": "1.0"})
    assert r.status_code == 200
    assert env.c.get("/api/estado", headers=h).status_code == 200
