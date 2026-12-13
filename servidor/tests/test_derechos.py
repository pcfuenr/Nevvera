"""Flujo completo de los derechos de los titulares: formularios por derecho, autogestión de contacto, estados,
asignación del responsable, bandeja del operador, avisos, aislamiento entre locales y conservación del historial."""
import json

from sqlalchemy import delete, select

from nevvera import derechos, recuperar, servicio
from nevvera.modelos import (Consentimiento, Evento, Local, Membresia, Notificacion, SolicitudDerecho, SolicitudEvento,
                             Usuario)
from tests.conftest import T0

NOMBRE = {"tipo": "rectificacion", "campo": "nombre", "valor_correcto": "Javiera Soto Pérez"}


def pedir(env, datos, quien="encargado1"):
    return env.c.post("/api/derechos", json=datos, headers=env.usuario(quien))


def bitacora_integra(env):
    return env.c.get("/api/bitacora/verificar", headers=env.usuario("dueno")).json()["integra"]


def textos_bitacora(env):
    with env.db() as db:
        return [e.texto for e in db.scalars(select(Evento).order_by(Evento.n))]


# Autogestión de datos de contacto

def test_el_titular_corrige_su_correo_sin_solicitud_y_la_bitacora_no_guarda_el_valor(env):
    h = env.usuario()
    assert env.c.post("/api/perfil/correo", headers=h, json={"correo": "no-es-correo"}).status_code == 422
    r = env.c.post("/api/perfil/correo", headers=h, json={"correo": "javiera.nueva@ejemplo.cl"})
    assert r.status_code == 200 and r.json() == {"correo": "javiera.nueva@ejemplo.cl"}
    assert env.c.get("/api/yo", headers=h).json()["correo"] == "javiera.nueva@ejemplo.cl"
    assert env.c.get("/api/derechos", headers=h).json() == []          # no crea una solicitud
    assert "Correo actualizado para la persona N.º 2" in textos_bitacora(env)
    assert not any("javiera.nueva" in t for t in textos_bitacora(env))
    assert env.c.post("/api/perfil/correo", headers=h, json={"correo": ""}).json() == {"correo": None}
    assert bitacora_integra(env)


def test_rectificar_correo_o_telefono_remite_a_la_autogestion(env):
    for campo in ("correo", "telefono"):
        r = pedir(env, {"tipo": "rectificacion", "campo": campo, "valor_correcto": "x"})
        assert r.status_code == 422 and "usted mismo" in r.json()["detail"]
    with env.db() as db:
        assert db.scalars(select(SolicitudDerecho)).all() == []


# Rectificación

def test_la_rectificacion_exige_dato_y_valor_y_no_cambia_nada_al_enviarla(env):
    assert pedir(env, {"tipo": "rectificacion"}).status_code == 422
    assert pedir(env, {"tipo": "rectificacion", "campo": "nombre"}).status_code == 422
    assert pedir(env, {**NOMBRE, "valor_correcto": "Javiera Soto"}).status_code == 422     # igual al registrado
    assert pedir(env, {"tipo": "rectificacion", "campo": "otro"}).status_code == 422
    r = pedir(env, {**NOMBRE, "comentario": "Falta mi segundo apellido"}).json()
    assert r["estado"] == "recibida" and r["detalle"] == {
        "campo": "nombre", "valor_registrado": "Javiera Soto", "valor_correcto": "Javiera Soto Pérez",
        "comentario": "Falta mi segundo apellido"}
    with env.db() as db:
        assert db.get(Usuario, 2).nombre == "Javiera Soto"          # enviar no es resolver
    q = env.c.get("/api/derechos/pendientes", headers=env.usuario("dueno")).json()[0]
    assert q["datos_relevantes"] == {"nombre_registrado": "Javiera Soto"} and q["campo"] == "nombre"
    assert "correo" not in q and "telefono" not in q                    # minimización


def test_rectificacion_de_otro_dato_exige_describir_la_correccion(env):
    sid = pedir(env, {"tipo": "rectificacion", "campo": "otro",
                      "descripcion": "Mi horario real es de 09:00 a 18:00"}).json()["id"]
    dueno = env.usuario("dueno")
    assert env.c.post(f"/api/derechos/{sid}/resolver", headers=dueno, json={}).status_code == 422
    r = env.c.post(f"/api/derechos/{sid}/resolver", headers=dueno,
                   json={"resolucion": "Corregí el horario en Personas con acceso"})
    assert r.status_code == 200 and r.json()["resolucion"] == "Corregí el horario en Personas con acceso"


def test_el_dueno_puede_aplicar_un_nombre_distinto_al_pedido(env):
    sid = pedir(env, NOMBRE).json()["id"]
    r = env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario("dueno"),
                   json={"nombre": "Javiera Soto Pérez R.", "resolucion": "Según su carnet"})
    assert r.status_code == 200 and "nombre corregido" in r.json()["resolucion"]
    with env.db() as db:
        assert db.get(Usuario, 2).nombre == "Javiera Soto Pérez R."
    assert not any("Pérez" in t for t in textos_bitacora(env))


# Acceso

def test_el_acceso_formal_entrega_finalidades_origen_destinatarios_y_responsable(env):
    r = pedir(env, {"tipo": "acceso"}).json()
    assert r["estado"] == "atendida" and r["datos"]["nombre"] == "Javiera Soto"
    campos = {"dato", "finalidad", "base", "origen", "destinatarios", "conservacion"}
    assert r["informe"]["tratamientos"] and all(set(t) == campos for t in r["informe"]["tratamientos"])
    assert r["informe"]["locales"][0]["atiende_sus_solicitudes"].startswith("El dueño de")
    duenos = pedir(env, {"tipo": "acceso"}, "dueno").json()["informe"]["locales"][0]
    assert duenos["atiende_sus_solicitudes"] == "Nevvera (operador de la plataforma)"
    assert [e["estado"] for e in r["historial"]] == ["recibida", "atendida"]


# Supresión

def test_supresion_del_telefono_no_quita_el_acceso_ni_borra_historial(env):
    assert pedir(env, {"tipo": "supresion"}).status_code == 422
    assert pedir(env, {"tipo": "supresion", "alcances": ["todo"]}).status_code == 422
    sid = pedir(env, {"tipo": "supresion", "alcances": ["telefono"]}).json()["id"]
    q = env.c.get("/api/derechos/pendientes", headers=env.usuario("dueno")).json()[0]
    assert q["datos_relevantes"] == {"tiene_telefono": True, "tiene_correo": True}
    r = env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario("dueno"), json={})
    assert r.status_code == 200 and "teléfono borrado" in r.json()["resolucion"]
    with env.db() as db:
        persona = db.get(Usuario, 2)
        assert persona.telefono is None and persona.correo == "usuario2@ejemplo.cl"
        assert servicio.membresia_en(db, 2, 1) is not None                     # sigue con acceso
        assert db.scalars(select(Consentimiento).where(Consentimiento.usuario_id == 2)).all()   # historial intacto
    assert "Teléfono borrado para la persona N.º 2 por la solicitud 1" in textos_bitacora(env)
    assert bitacora_integra(env)


def test_un_dueno_no_puede_pedir_terminar_su_propio_acceso(env):
    r = pedir(env, {"tipo": "supresion", "alcances": ["acceso_local"]}, "dueno")
    assert r.status_code == 422 and "sin dueño" in r.json()["detail"]


def test_supresion_parcial_exige_explicar_lo_que_no_se_acoge(env):
    sid = pedir(env, {"tipo": "supresion", "alcances": ["telefono", "acceso_local"]}).json()["id"]
    dueno = env.usuario("dueno")
    ruta = f"/api/derechos/{sid}/resolver"
    assert env.c.post(ruta, headers=dueno, json={"acoger": ["telefono"]}).status_code == 422
    assert env.c.post(ruta, headers=dueno, json={"acoger": ["correo"]}).status_code == 422     # no lo pidió
    r = env.c.post(ruta, headers=dueno, json={"acoger": ["telefono"],
                                              "resolucion": "Su acceso se mantiene mientras dure su contrato"})
    assert r.status_code == 200
    with env.db() as db:
        assert db.get(Usuario, 2).telefono is None and servicio.membresia_en(db, 2, 1) is not None


def test_la_resolucion_con_sus_acciones_cabe_en_la_columna(env):
    """PostgreSQL rechaza lo que pasa de String(1000): la nota más larga permitida más las acciones debe caber."""
    env.c.post("/api/consentimiento", json={"whatsapp": True, "sms": True}, headers=env.usuario())
    dueno = env.usuario("dueno")
    pedidos = ({"tipo": "oposicion", "tratamientos": ["whatsapp", "sms", "correo"], "fundamento": "Ya no los necesito"},
               {"tipo": "supresion", "alcances": ["telefono", "correo", "acceso_local"]})
    for datos in pedidos:
        sid = pedir(env, datos).json()["id"]
        ruta = f"/api/derechos/{sid}/resolver"
        r = env.c.post(ruta, headers=dueno, json={"resolucion": "x" * (derechos.LARGO_NOTA + 1)})
        assert r.status_code == 422 and str(derechos.LARGO_NOTA) in r.json()["detail"]
        assert env.c.post(ruta, headers=dueno, json={"resolucion": "x" * derechos.LARGO_NOTA}).status_code == 200
        with env.db() as db:
            s = db.get(SolicitudDerecho, sid)
            assert "Acciones: " in s.resolucion and len(s.resolucion) <= SolicitudDerecho.resolucion.type.length
            textos = db.scalars(select(SolicitudEvento.texto).where(SolicitudEvento.solicitud_id == sid)).all()
            assert s.resolucion in textos


# Oposición

def test_oposicion_solo_a_whatsapp_no_toca_sms(env):
    env.c.post("/api/consentimiento", json={"sms": True}, headers=env.usuario())
    sid = pedir(env, {"tipo": "oposicion", "tratamientos": ["whatsapp"]}).json()["id"]
    assert env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario("dueno"), json={}).status_code == 200
    with env.db() as db:
        persona = db.get(Usuario, 2)
        assert persona.consent_wa is False and persona.consent_sms is True


def test_oposicion_a_un_canal_ya_desactivado_o_al_correo_sin_fundamento_se_rechaza(env):
    assert pedir(env, {"tipo": "oposicion", "tratamientos": ["sms"]}).status_code == 422       # nunca lo activó
    r = pedir(env, {"tipo": "oposicion", "tratamientos": ["correo"]})
    assert r.status_code == 422 and "por qué" in r.json()["detail"]


def test_oposicion_acogida_al_correo_deja_de_enviar_alertas_por_correo_solo_en_ese_local(env):
    sid = pedir(env, {"tipo": "oposicion", "tratamientos": ["correo"],
                      "fundamento": "Es mi correo personal y ya recibo WhatsApp"}).json()["id"]
    q = env.c.get("/api/derechos/pendientes", headers=env.usuario("dueno")).json()[0]
    assert q["detalle"]["fundamento"] == "Es mi correo personal y ya recibo WhatsApp"
    assert env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario("dueno"), json={}).status_code == 200
    with env.db() as db:
        assert db.get(Usuario, 2).correo == "usuario2@ejemplo.cl"           # el dato no se borra
        assert servicio.membresia_en(db, 2, 1).avisos_correo is False
    env.enviar(3, T0 - 1800, T0 - 1, lambda ts: 8.0)                       # excursión: avisa a Javiera, de turno
    avisos = [m for m in env.outbox() if "ALERTA" in m["texto"]]
    assert {m["destino"] for m in avisos if m["canal"] == "whatsapp"} == {"+56900000002"}
    assert not [m for m in avisos if m["canal"] == "correo"]


# Estados, antecedentes e historial

def test_ciclo_completo_con_antecedentes_y_historial(env):
    titular, dueno = env.usuario(), env.usuario("dueno")
    sid = pedir(env, {"tipo": "rectificacion", "campo": "otro", "descripcion": "Mi rol está mal"}).json()["id"]
    assert env.c.post(f"/api/derechos/{sid}/revisar", headers=dueno).json()["estado"] == "en_revision"
    assert env.c.post(f"/api/derechos/{sid}/revisar", headers=dueno).status_code == 409
    env.t += 60
    r = env.c.post(f"/api/derechos/{sid}/antecedentes", headers=dueno, json={"texto": "¿Qué rol debería tener?"})
    assert r.json()["estado"] == "antecedentes"
    assert env.c.post(f"/api/derechos/{sid}/resolver", headers=dueno,
                      json={"resolucion": "x"}).status_code == 409                # espera al titular
    mia = env.c.get("/api/derechos", headers=titular).json()[0]
    assert mia["antecedentes_pedidos"] == "¿Qué rol debería tener?" and mia["estado_texto"] == "Antecedentes solicitados"
    assert env.c.post(f"/api/derechos/{sid}/responder", headers=env.usuario("encargado2"),
                      json={"texto": "Intruso"}).status_code == 404
    env.t += 60
    assert env.c.post(f"/api/derechos/{sid}/responder", headers=titular,
                      json={"texto": "Encargado, no lectura"}).json()["estado"] == "en_revision"
    assert env.c.post(f"/api/derechos/{sid}/responder", headers=titular, json={"texto": "otra"}).status_code == 409
    env.t += 60
    env.c.post(f"/api/derechos/{sid}/resolver", headers=dueno, json={"resolucion": "Rol revisado: ya es encargada"})
    historial = env.c.get("/api/derechos", headers=titular).json()[0]["historial"]
    assert [(e["estado"], e["actor"]) for e in historial] == [
        ("recibida", "Usted"), ("en_revision", "Dueño del local"), ("antecedentes", "Dueño del local"),
        ("en_revision", "Usted"), ("atendida", "Dueño del local")]
    assert historial[3]["texto"] == "Encargado, no lectura" and historial[-1]["ts"] == T0 + 180
    assert env.c.get("/api/derechos/pendientes", headers=dueno).json() == []
    assert bitacora_integra(env)


def test_no_se_duplican_solicitudes_abiertas_del_mismo_derecho(env):
    primera = pedir(env, NOMBRE).json()["id"]
    r = pedir(env, {**NOMBRE, "valor_correcto": "Otra"})
    assert r.status_code == 409 and f"N.º {primera}" in r.json()["detail"]
    env.c.post(f"/api/derechos/{primera}/rechazar", headers=env.usuario("dueno"), json={"motivo": "Sin respaldo"})
    assert pedir(env, NOMBRE).status_code == 200                                  # cerrada, puede volver a pedir


# Responsable

def test_la_solicitud_de_un_dueno_va_a_la_plataforma_y_no_a_su_bandeja(env, capsys):
    r = pedir(env, {"tipo": "rectificacion", "campo": "nombre", "valor_correcto": "Pedro Muñoz Vera"}, "dueno").json()
    assert r["responsable"] == "plataforma" and r["responsable_texto"] == "Nevvera (operador de la plataforma)"
    dueno = env.usuario("dueno")
    assert env.c.get("/api/derechos/pendientes", headers=dueno).json() == []
    assert env.c.post(f"/api/derechos/{r['id']}/resolver", headers=dueno, json={}).status_code == 404

    assert derechos.main(["listar"], app=env.app) == 0
    assert f"{r['id']}\tRectificación\tRecibida\tpersona N.º 1" in capsys.readouterr().out
    assert derechos.main(["resolver", str(r["id"])], app=env.app) == 0
    with env.db() as db:
        assert db.get(Usuario, 1).nombre == "Pedro Muñoz Vera"
        assert db.get(SolicitudDerecho, r["id"]).resuelta_por_uid is None
    assert env.c.get("/api/derechos", headers=dueno).json()[0]["historial"][-1]["actor"] == "Nevvera"
    bit = env.c.get("/api/bitacora", headers=dueno).json()
    assert bit[0]["actor"] == "Nevvera (operador de la plataforma)"
    assert bitacora_integra(env)


def test_el_operador_no_atiende_solicitudes_que_corresponden_al_local(env, capsys):
    sid = pedir(env, NOMBRE).json()["id"]
    assert derechos.main(["resolver", str(sid)], app=env.app) == 1
    assert "la atiende el dueño del local" in capsys.readouterr().err
    assert derechos.main(["rechazar", str(sid), "x"], app=env.app) == 1


def test_un_dueno_de_otro_local_no_ve_ni_resuelve_la_solicitud(env):
    sid = pedir(env, NOMBRE).json()["id"]
    with env.db() as db:
        otro = Local(nombre="Pescadería Lota")
        db.add(otro)
        db.flush()
        persona = Usuario(nombre="Dueña de otro local", key_hash=servicio.sha("otra-duena"))
        db.add(persona)
        db.flush()
        db.add(Membresia(usuario_id=persona.id, local_id=otro.id, rol="dueno", activa=True, desde=env.t))
        db.commit()
    ajena = {"x-api-key": "otra-duena"}
    assert env.c.get("/api/derechos/pendientes", headers=ajena).json() == []
    for accion, cuerpo in (("revisar", None), ("antecedentes", {"texto": "x"}), ("resolver", {}),
                           ("rechazar", {"motivo": "x"})):
        assert env.c.post(f"/api/derechos/{sid}/{accion}", headers=ajena, json=cuerpo).status_code == 404
    for quien in ("encargado2", "lectura"):
        assert env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario(quien), json={}).status_code == 403
    with env.db() as db:
        assert db.get(Usuario, 2).nombre == "Javiera Soto"


# Avisos

def test_avisos_por_correo_al_responsable_y_al_titular_sin_nombres(env):
    sid = pedir(env, NOMBRE).json()["id"]
    correos = [m for m in env.outbox() if m["canal"] == "correo"]
    assert [m["destino"] for m in correos] == ["usuario1@ejemplo.cl"]             # el dueño del local
    assert f"(número {sid})" in correos[0]["texto"] and "Javiera" not in correos[0]["texto"]
    env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario("dueno"), json={})
    correos = [m for m in env.outbox() if m["canal"] == "correo"]
    assert correos[-1]["destino"] == "usuario2@ejemplo.cl" and "fue atendida" in correos[-1]["texto"]
    assert "Javiera" not in correos[-1]["texto"]


def test_la_plataforma_recibe_el_aviso_en_el_correo_del_operador(env):
    env.cfg.correo_operador = "derechos@nevvera.example"
    pedir(env, {"tipo": "supresion", "alcances": ["telefono"]}, "dueno")
    assert [m["destino"] for m in env.outbox() if m["canal"] == "correo"] == ["derechos@nevvera.example"]


# Conservación y seudonimización

def test_al_seudonimizar_se_borran_los_textos_del_titular_y_se_conserva_la_respuesta(env):
    dueno = env.usuario("dueno")
    sid = pedir(env, {**NOMBRE, "comentario": "Mi segundo apellido"}).json()["id"]
    env.c.post(f"/api/derechos/{sid}/antecedentes", headers=dueno, json={"texto": "¿Tiene su carnet?"})
    env.c.post(f"/api/derechos/{sid}/responder", headers=env.usuario(), json={"texto": "Sí, número 12.345.678-9"})
    env.c.post(f"/api/derechos/{sid}/resolver", headers=dueno, json={})
    membresia = env.c.get("/api/derechos/pendientes", headers=dueno).json()
    assert membresia == []
    with env.db() as db:
        m = servicio.membresia_en(db, 2, 1)
        servicio.revocar_membresia(db, m, "usuario:1", env.t)
        db.commit()
    env.t += (env.cfg.baja_dias + 1) * 86400
    with env.db() as db:
        servicio.retencion(db, env.cfg, env.t)
        db.commit()
        s = db.get(SolicitudDerecho, sid)
        assert json.loads(s.detalle) == {"campo": "nombre", "depurado": True}
        assert s.estado == "atendida" and s.resolucion == "Acciones: nombre corregido."
        eventos = db.scalars(select(SolicitudEvento).where(SolicitudEvento.solicitud_id == sid)
                             .order_by(SolicitudEvento.id)).all()
        assert [e.estado for e in eventos] == ["recibida", "antecedentes", "en_revision", "atendida"]
        assert eventos[1].texto == "¿Tiene su carnet?" and eventos[2].texto is None
    assert bitacora_integra(env)


def test_si_el_encargado_de_turno_queda_sin_canales_el_aviso_inicial_va_al_dueno(env):
    h = env.usuario()
    env.c.post("/api/perfil/correo", headers=h, json={"correo": ""})
    env.c.post("/api/consentimiento", headers=h, json={"whatsapp": False})
    env.enviar(3, T0 - 1800, T0 - 1, lambda ts: 8.0)
    avisos = [m for m in env.outbox() if "ALERTA" in m["texto"]]
    assert {m["destino"] for m in avisos} == {"usuario1@ejemplo.cl", "+56900000001"}       # sin esperar 10 min


def test_tras_una_oposicion_el_titular_puede_volver_a_recibir_avisos_por_correo(env):
    h = env.usuario()
    sid = pedir(env, {"tipo": "oposicion", "tratamientos": ["correo"], "fundamento": "Uso WhatsApp"}).json()["id"]
    env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario("dueno"), json={})
    env.c.post("/api/perfil/correo", headers=h, json={"correo": ""})
    assert env.c.post("/api/perfil/avisos-correo", headers=h).status_code == 409           # no hay a dónde enviarlos
    env.c.post("/api/perfil/correo", headers=h, json={"correo": "javiera@ejemplo.cl"})
    with env.db() as db:
        assert servicio.membresia_en(db, 2, 1).avisos_correo is False                      # guardar el correo no basta
    for _ in range(2):
        assert env.c.post("/api/perfil/avisos-correo", headers=h).json() == {"avisos_correo": True}
    env.enviar(3, T0 - 1800, T0 - 1, lambda ts: 8.0)
    assert "javiera@ejemplo.cl" in {m["destino"] for m in env.outbox() if "ALERTA" in m["texto"]}
    assert sum("Avisos por correo reactivados" in t for t in textos_bitacora(env)) == 1
    assert bitacora_integra(env)


def test_al_borrar_el_telefono_se_retiran_los_consentimientos_y_un_numero_nuevo_no_recibe_avisos(env):
    h, dueno = env.usuario(), env.usuario("dueno")
    membresia = next(m["id"] for m in env.c.get("/api/miembros", headers=dueno).json() if m["nombre"] == "Javiera Soto")

    def por_solicitud():
        sid = pedir(env, {"tipo": "supresion", "alcances": ["telefono"]}).json()["id"]
        r = env.c.post(f"/api/derechos/{sid}/resolver", headers=dueno, json={}).json()
        assert "avisos por WhatsApp desactivados" in r["resolucion"]

    vias = (por_solicitud, lambda: env.c.post("/api/perfil/telefono", headers=h, json={"telefono": ""}),
            lambda: env.c.post(f"/api/miembros/{membresia}/telefono", headers=dueno, json={"telefono": ""}))
    for borrar in vias:
        borrar()
        env.c.post(f"/api/miembros/{membresia}/telefono", headers=dueno, json={"telefono": "+56987654321"})
        assert env.c.get("/api/yo", headers=h).json()["whatsapp"] is False
        with env.db() as db:
            ultimo = db.scalars(select(Consentimiento).where(Consentimiento.usuario_id == 2)
                                .order_by(Consentimiento.id.desc())).first()
            assert (ultimo.canal, ultimo.otorgado) == ("whatsapp", False)
        env.c.post("/api/consentimiento", headers=h, json={"whatsapp": True})       # para la vía siguiente
    env.c.post("/api/consentimiento", headers=h, json={"whatsapp": False})
    env.enviar(3, T0 - 1800, T0 - 1, lambda ts: 8.0)
    assert "+56987654321" not in {m["destino"] for m in env.outbox()}
    assert bitacora_integra(env)


def test_quien_pierde_el_acceso_recibe_la_respuesta_completa_por_correo(env):
    h, dueno = env.usuario(), env.usuario("dueno")
    sid = pedir(env, {"tipo": "supresion", "alcances": ["correo", "acceso_local"]}).json()["id"]
    r = env.c.post(f"/api/derechos/{sid}/resolver", headers=dueno, json={"resolucion": "Gracias por su trabajo"})
    assert r.status_code == 200 and env.c.get("/api/derechos", headers=h).status_code == 401     # ya no puede entrar
    ultimo = [m for m in env.outbox() if m["canal"] == "correo"][-1]
    assert ultimo["destino"] == "usuario2@ejemplo.cl"                      # la dirección que tenía: después se borró
    assert "Gracias por su trabajo" in ultimo["texto"] and "correo borrado" in ultimo["texto"]
    assert "panel" not in ultimo["texto"]
    with env.db() as db:
        assert db.get(Usuario, 2).correo is None


def test_rechazo_y_antecedentes_cuando_la_persona_ya_no_tiene_acceso(env):
    dueno = env.usuario("dueno")
    sid = pedir(env, NOMBRE).json()["id"]
    membresia = next(m["id"] for m in env.c.get("/api/miembros", headers=dueno).json() if m["nombre"] == "Javiera Soto")
    env.c.post(f"/api/miembros/{membresia}/revocar", headers=dueno)
    r = env.c.post(f"/api/derechos/{sid}/antecedentes", headers=dueno, json={"texto": "¿Segundo apellido?"})
    assert r.status_code == 409 and "no podría responder" in r.json()["detail"]
    env.c.post(f"/api/derechos/{sid}/rechazar", headers=dueno, json={"motivo": "Falta respaldo"})
    ultimo = [m for m in env.outbox() if m["canal"] == "correo"][-1]
    assert ultimo["destino"] == "usuario2@ejemplo.cl" and "Motivo: Falta respaldo" in ultimo["texto"]


def test_borrar_solo_el_correo_no_escribe_mas_a_esa_direccion(env):
    sid = pedir(env, {"tipo": "supresion", "alcances": ["correo"]}).json()["id"]
    env.c.post(f"/api/derechos/{sid}/resolver", headers=env.usuario("dueno"), json={})
    assert "usuario2@ejemplo.cl" not in {m["destino"] for m in env.outbox()}       # ve el resultado en el panel


# Consola del operador

def test_acoger_vacio_en_la_consola_no_acoge_todo(env, capsys):
    sid = pedir(env, {"tipo": "supresion", "alcances": ["telefono", "correo"]}, "dueno").json()["id"]
    assert derechos.main(["resolver", str(sid), "Se mantiene el correo", "--acoger", ""], app=env.app) == 1
    assert "Indique qué se acoge" in capsys.readouterr().err
    with env.db() as db:
        persona = db.get(Usuario, 1)
        assert persona.telefono and persona.correo and db.get(SolicitudDerecho, sid).estado == "recibida"


def test_la_consola_no_repite_avisos_que_el_servidor_esta_enviando(env, monkeypatch, capsys):
    for variable, valor in (("DATABASE_URL", env.cfg.database_url), ("NEVVERA_OUTBOX", env.cfg.outbox),
                            ("NEVVERA_SECRET_KEY_FILE", env.cfg.secret_key_file), ("NEVVERA_DEV", "0")):
        monkeypatch.setenv(variable, valor)
    env.enviar(3, T0 - 1800, T0 - 1, lambda ts: 8.0)
    enviados = len(env.outbox())
    with env.db() as db:                          # como se ve la base mientras el aviso todavía está saliendo
        db.execute(delete(Notificacion))
        db.commit()
    assert enviados and derechos.main(["listar"]) == 0 and recuperar.principal(["listar"]) == 0
    assert len(env.outbox()) == enviados


def test_un_dueno_puede_dejar_el_local_si_queda_otro(env, capsys):
    assert env.c.get("/api/yo", headers=env.usuario("dueno")).json()["unico_dueno"] is True
    with env.db() as db:
        socia = Usuario(nombre="Socia", key_hash=servicio.sha("socia-clave"))
        db.add(socia)
        db.flush()
        db.add(Membresia(usuario_id=socia.id, local_id=1, rol="dueno", activa=True, desde=env.t))
        db.commit()
    salir = {"tipo": "supresion", "alcances": ["acceso_local"]}
    assert env.c.get("/api/yo", headers=env.usuario("dueno")).json()["unico_dueno"] is False
    uno = pedir(env, salir, "dueno").json()["id"]
    dos = env.c.post("/api/derechos", json=salir, headers={"x-api-key": "socia-clave"}).json()["id"]
    assert derechos.main(["resolver", str(uno)], app=env.app) == 0
    assert derechos.main(["resolver", str(dos)], app=env.app) == 1              # ahora es la única que queda
    assert "sin dueño" in capsys.readouterr().err
    with env.db() as db:
        assert servicio.membresia_en(db, 1, 1) is None and servicio.membresia_en(db, socia_id(db), 1) is not None


def socia_id(db):
    return db.scalars(select(Usuario.id).where(Usuario.nombre == "Socia")).one()
