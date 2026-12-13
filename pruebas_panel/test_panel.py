"""De punta a punta en el navegador: un nodo pasa su límite, el encargado entra al panel, recibe la alerta y registra
la acción. Datos simulados del modo demo."""
import time

from playwright.sync_api import expect

from conftest import post


def excursion(url, nodo):
    """20 min a 8 °C hasta ahora, como los mandaría el nodo después de un corte. Los equipos 1, 3 y 4 son de 5 °C."""
    ahora = int(time.time())
    lecturas = [{"seq": ts // 30, "ts": ts, "temp_c": 8.0} for ts in range(ahora - 1200, ahora + 1, 30)]
    r = post(url, "/api/lecturas", {"lecturas": lecturas}, {"Authorization": f"Bearer nodo-e{nodo}-demo"})
    assert len(r["alertas_nuevas"]) == 1
    return r["alertas_nuevas"][0]


def alerta(url, pagina, id_):
    return pagina.request.get(f"{url}/api/alertas/{id_}", headers={"x-api-key": "dueno-demo"}).json()


def entrar(pagina, boton):
    pagina.goto("/")
    pagina.get_by_role("button", name=boton, exact=True).click()
    aviso = pagina.get_by_role("button", name="Aceptar aviso de privacidad")
    expect(aviso.or_(pagina.get_by_role("button", name="Local", exact=True)).first).to_be_visible()
    if aviso.is_visible():                  # solo la primera vez que entra esa persona
        aviso.click()


def test_encargado_recibe_la_alerta_y_registra_la_accion(url, pagina):
    id_ = excursion(url, 1)
    entrar(pagina, "Encargada de día")

    pagina.get_by_role("button", name="Atender alerta de Cámara de mantención").click()
    expect(pagina.get_by_role("heading", name="Cámara de mantención")).to_be_visible()
    pagina.get_by_role("button", name="Confirmar recepción").click()
    expect(pagina.get_by_text("Recepción confirmada. Se detuvo el escalamiento.")).to_be_visible()
    expect(pagina.get_by_role("button", name="Confirmar recepción")).to_have_count(0)
    assert alerta(url, pagina, id_)["recibida_ts"]

    pagina.get_by_role("button", name="Registrar acción correctiva").click()
    expect(pagina.get_by_text("¿Qué pasó?")).to_be_visible()
    pagina.locator("button.opt").first.click()                       # una causa del catálogo
    expect(pagina.get_by_text("¿Qué hizo?")).to_be_visible()
    pagina.locator("button.opt.multi").first.click()                 # una acción del catálogo
    pagina.get_by_role("button", name="Siguiente").click()
    pagina.get_by_label("Nota (opcional)").fill("Prueba automática del panel")
    pagina.get_by_role("button", name="Registrar acción", exact=True).click()
    expect(pagina.get_by_role("heading", name="Acción registrada")).to_be_visible()

    a = alerta(url, pagina, id_)
    assert a["accion_ts"] and a["causa"] and a["acciones"] and a["nota"] == "Prueba automática del panel"
    assert a["estado"] == "abierta"          # la acción no cierra la excursión: falta que la temperatura se recupere


def test_solo_lectura_ve_la_alerta_pero_no_puede_confirmarla(url, pagina):
    id_ = excursion(url, 4)
    entrar(pagina, "Solo lectura")
    pagina.get_by_role("button", name="Atender alerta de Vitrina de pescados").click()
    expect(pagina.get_by_role("heading", name="Vitrina de pescados")).to_be_visible()
    expect(pagina.get_by_text("Su rol permite ver las alertas, pero no confirmarlas.")).to_be_visible()
    expect(pagina.get_by_role("button", name="Confirmar recepción")).to_have_count(0)
    expect(pagina.get_by_role("button", name="Registrar acción correctiva")).to_have_count(0)
    assert alerta(url, pagina, id_)["recibida_ts"] is None


def test_dueno_ve_las_metricas_de_ingesta_en_mi_local(url, pagina):
    nodo = {"Authorization": "Bearer nodo-e2-demo"}
    ahora = int(time.time())
    cuerpo = {"lecturas": [{"seq": ahora // 30, "ts": ahora, "temp_c": -20}]}
    assert post(url, "/api/lecturas", cuerpo, nodo)["aceptadas"] == 1

    entrar(pagina, "Dueño")
    pagina.get_by_role("button", name="Local", exact=True).click()
    panel = pagina.get_by_role("region", name="Operación de ingesta")
    expect(panel.get_by_text("Lecturas por segundo", exact=True)).to_be_visible()
    expect(panel.get_by_text("Latencia media", exact=True)).to_be_visible()
    contador = panel.locator(".row").filter(has_text="Lotes con error").locator("b")
    expect(contador).to_have_text("0")
    assert pagina.request.post("/api/lecturas", headers=nodo, data={"lecturas": []}).status == 422
    expect(contador).to_have_text("1", timeout=10_000)


def test_tomar_en_revision_no_borra_lo_que_el_dueno_lleva_escrito(url, pagina):
    r = pagina.request.post(f"{url}/api/derechos", headers={"x-api-key": "encargado2-demo"},
                            data={"tipo": "supresion", "alcances": ["telefono", "acceso_local"]})
    assert r.ok
    sid = r.json()["id"]
    entrar(pagina, "Dueño")
    pagina.get_by_role("button", name="Local", exact=True).click()
    pagina.get_by_text("Solicitudes de datos (1 pendientes)").click()
    resolucion = pagina.locator(f"#derecho-res-{sid}")
    acceso = pagina.locator(f"input[name='acoger-{sid}'][value='acceso_local']")
    telefono = pagina.locator(f"input[name='acoger-{sid}'][value='telefono']")
    resolucion.fill("Su acceso sigue mientras dure el contrato")
    pagina.locator("label", has=acceso).click()
    expect(acceso).not_to_be_checked()

    pagina.get_by_role("button", name="Tomar en revisión").click()
    expect(pagina.get_by_text("Solicitud en revisión")).to_be_visible()
    expect(pagina.get_by_role("button", name="Tomar en revisión")).to_have_count(0)
    expect(resolucion).to_have_value("Su acceso sigue mientras dure el contrato")
    expect(acceso).not_to_be_checked()               # si volviera marcada, resolver le quitaría el acceso
    expect(telefono).to_be_checked()

    pagina.get_by_role("button", name="Ejecutar y resolver").click()
    expect(pagina.get_by_text("Solicitud resuelta")).to_be_visible()
    s = pagina.request.get(f"{url}/api/derechos", headers={"x-api-key": "encargado2-demo"})
    assert s.ok and "acceso al local terminado" not in s.json()[0]["resolucion"]      # sigue con acceso


def test_al_enviar_una_solicitud_el_formulario_se_cierra(url, pagina):
    entrar(pagina, "Solo lectura")
    pagina.get_by_role("button", name="Local", exact=True).click()
    tipo = pagina.locator("#derecho-tipo")
    tipo.select_option("rectificacion")
    pagina.locator("#rect-campo").select_option("nombre")
    pagina.locator("#rect-valor").fill("Diego Fuentes Rojas")
    pagina.get_by_role("button", name="Enviar solicitud de rectificación").click()
    expect(pagina.get_by_text("Corregir el nombre «Diego Fuentes» por «Diego Fuentes Rojas»")).to_be_visible()
    expect(pagina.locator("#rect-campo")).to_have_count(0)
    expect(tipo).to_have_value("")
