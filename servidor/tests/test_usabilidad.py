"""Herramientas de la prueba con usuarios (RNF-U-2): la alerta se dispara bien y el resumen aplica la meta de 90 s."""
import importlib.util
import json
from pathlib import Path

import pytest

CARPETA = Path(__file__).resolve().parents[2] / "mediciones" / "usabilidad"


def cargar(nombre):
    spec = importlib.util.spec_from_file_location(nombre, CARPETA / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


disparar_alerta = cargar("disparar_alerta")
analizar = cargar("analizar")


def llamada_de(env):
    def llamada(ruta, cuerpo, cabeceras):
        r = env.c.post(ruta, json=cuerpo, headers=cabeceras) if cuerpo is not None else env.c.get(ruta, headers=cabeceras)
        assert r.status_code == 200, r.text
        return r.json()
    return llamada


def test_disparar_crea_una_sola_excursion_en_la_vitrina_y_ninguna_de_sin_datos(env):
    llamada = llamada_de(env)
    nuevas, desde_alta = disparar_alerta.disparar(llamada, env.t)
    assert len(nuevas) == 1
    a = disparar_alerta.ultima_alerta(llamada)
    assert a["id"] == nuevas[0] and a["tipo"] == "excursion" and a["equipo_id"] == disparar_alerta.EQUIPO_ALERTA
    # Mientras sigue enviando, los demás equipos no caen en "sin datos" ni se repite la alerta
    ultimo = env.t - env.t % 30
    for _ in range(20):
        env.t += 30
        ultimo = disparar_alerta.mantener(llamada, ultimo, env.t, desde_alta)
        env.c.post("/api/dev/tick", json={})
    assert [x["id"] for x in env.c.get("/api/alertas", headers=env.usuario()).json()] == nuevas
    # Volver a disparar sobre la misma base no duplica lecturas ni crea otra alerta
    assert disparar_alerta.disparar(llamada, env.t)[0] == []


def test_resultado_trae_el_tiempo_que_midio_el_servidor(env):
    llamada = llamada_de(env)
    aid = disparar_alerta.disparar(llamada, env.t)[0][0]
    h = env.usuario()
    env.c.post(f"/api/alertas/{aid}/abrir", headers=h)
    env.t += 42
    causa = env.c.get("/api/catalogo").json()["causas"][0]
    r = env.c.post(f"/api/alertas/{aid}/confirmar", headers=h, json={"causa": causa, "acciones": ["Cerré la puerta"]})
    assert r.status_code == 200, r.text
    assert disparar_alerta.ultima_alerta(llamada)["t_conf_s"] == 42


def test_no_carga_datos_simulados_en_un_servidor_sin_modo_demo():
    rutas = []

    def llamada(ruta, cuerpo, cabeceras):
        rutas.append(ruta)
        return {"demo": False}

    with pytest.raises(ValueError, match="demostración"):
        disparar_alerta.disparar(llamada, 1730127600)
    assert rutas == ["/api/salud"]


def test_resultado_ignora_alertas_ajenas_a_la_prueba():
    filas = [{"id": 3, "tipo": "sin_datos", "equipo_id": 3},
             {"id": 2, "tipo": "excursion", "equipo_id": 1},
             {"id": 1, "tipo": "excursion", "equipo_id": 3, "t_conf_s": 42}]
    assert disparar_alerta.ultima_alerta(lambda *args: filas)["t_conf_s"] == 42
    assert disparar_alerta.ultima_alerta(lambda *args: filas[:2]) is None


def escribir_csv(tmp_path, filas):
    ruta = tmp_path / "resultados.csv"
    ruta.write_text(",".join(analizar.COLUMNAS) + "\n" + "".join(f + "\n" for f in filas), encoding="utf-8")
    return ruta


def test_cumple_solo_si_todas_confirman_en_90_s_sin_ayuda(tmp_path):
    base = ["P1,2026-12-10,carnicería,Android,45,40,si,no,0,", "P2,2026-12-10,estudiante,iPhone,\"61,5\",55,sí,no,1,\"dudó, luego bien\"",
            "P3,2026-12-10,pescadería,Android,90,85,si,no,0,"]
    r = analizar.resumir(analizar.leer(escribir_csv(tmp_path, base)))
    assert r["cumple_rnf_u_2"] and r["cumplen"] == 3 and r["t_max_s"] == 90 and r["t_mediana_s"] == 61.5
    assert r["errores_total"] == 1
    for mala in ("P4,2026-12-10,x,y,91,80,si,no,0,", "P4,2026-12-10,x,y,30,25,si,si,0,", "P4,2026-12-10,x,y,,,no,si,2,"):
        r = analizar.resumir(analizar.leer(escribir_csv(tmp_path, base + [mala])))
        assert not r["cumple_rnf_u_2"] and r["cumplen"] == 3
    # Con menos de 3 personas no hay conclusión aunque todas cumplan
    assert not analizar.resumir(analizar.leer(escribir_csv(tmp_path, base[:2])))["cumple_rnf_u_2"]


def test_analizar_escribe_el_resumen_y_rechaza_planillas_incompletas(tmp_path, capsys):
    ruta = escribir_csv(tmp_path, ["P1,2026-12-10,a,b,30,28,si,no,0,", "P2,2026-12-10,a,b,40,35,si,no,0,",
                                   "P3,2026-12-10,a,b,50,47,si,no,0,"])
    salida = str(tmp_path / "res")
    assert analizar.principal(["--csv", str(ruta), "--salida", salida]) == 0
    assert "CUMPLE RNF-U-2" in Path(salida + ".txt").read_text(encoding="utf-8")
    assert json.loads(Path(salida + ".json").read_text(encoding="utf-8"))["participantes"] == 3
    assert analizar.principal(["--csv", str(escribir_csv(tmp_path, [])), "--salida", salida]) == 1
    assert analizar.principal(["--csv", str(escribir_csv(tmp_path, ["P1,2026-12-10,a,b,,,si,no,0,"])), "--salida", salida]) == 1
    (tmp_path / "mala.csv").write_text("participante,fecha\nP1,2026-12-10\n", encoding="utf-8")
    assert analizar.principal(["--csv", str(tmp_path / "mala.csv"), "--salida", salida]) == 1
    capsys.readouterr()


@pytest.mark.parametrize("columna,valor", [
    ("t_cronometro_s", "-1"), ("t_cronometro_s", "NaN"), ("t_cronometro_s", "-inf"),
    ("t_conf_s_servidor", "inf"), ("ayuda", ""), ("ayuda", "pendiente"),
    ("completo", ""), ("errores", "0.5"), ("errores", ""), ("participante", ""),
])
def test_el_resumen_no_certifica_resultados_invalidos(columna, valor):
    fila = dict(zip(analizar.COLUMNAS, ["P1", "2026-12-10", "estudiante", "Android", "30", "25", "si", "no", "0", ""]))
    fila[columna] = valor
    with pytest.raises(ValueError):
        analizar.resumir([fila])


def test_tres_filas_de_la_misma_persona_no_son_tres_participantes(tmp_path):
    filas = ["P1,2026-12-10,a,b,30,28,si,no,0,"] * 3
    with pytest.raises(ValueError, match="único"):
        analizar.resumir(analizar.leer(escribir_csv(tmp_path, filas)))


def test_rechaza_filas_truncadas_y_acepta_csv_con_bom(tmp_path):
    ruta = escribir_csv(tmp_path, ["P1,2026-12-10"])
    with pytest.raises(ValueError, match="columnas"):
        analizar.leer(ruta)
    ruta = escribir_csv(tmp_path, ["P1,2026-12-10,a,b,30,28,si,no,0,"])
    ruta.write_text(ruta.read_text(encoding="utf-8"), encoding="utf-8-sig")
    assert analizar.resumir(analizar.leer(ruta))["participantes"] == 1


def test_estimacion_klm_es_coherente_con_el_flujo_del_panel(tmp_path, capsys):
    klm = cargar("estimacion_klm")
    app_js = (Path(__file__).resolve().parents[1] / "nevvera" / "static" / "app.js").read_text(encoding="utf-8")
    for boton in ("Atender alerta", "Confirmar recepción", "Registrar acción correctiva", "Siguiente", "Registrar acción"):
        assert boton in app_js        # si cambia el flujo del panel, hay que actualizar el modelo
    habitual, _ = klm.estimar(primera_vez=False)
    lenta, _ = klm.estimar(primera_vez=True, palabras_min=120)
    assert habitual < klm.estimar(primera_vez=True, palabras_min=200)[0] < lenta < klm.estimar(True, 120, errores=2)[0]
    salida = str(tmp_path / "klm")
    assert klm.principal(salida) == 0
    assert "NO ES UNA PRUEBA CON USUARIOS" in Path(salida + ".txt").read_text(encoding="utf-8")
    assert len(json.loads(Path(salida + ".json").read_text(encoding="utf-8"))["escenarios"]) == 4
    capsys.readouterr()
