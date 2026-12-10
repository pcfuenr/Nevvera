"""Herramientas de mediciones/despliegue (RNF-P-3): el resumen de los tiempos del CI y la sintaxis de los scripts de bash."""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

CARPETA = Path(__file__).resolve().parents[2] / "mediciones" / "despliegue"
spec = importlib.util.spec_from_file_location("tiempos_ci", CARPETA / "tiempos_ci.py")
tiempos_ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tiempos_ci)


def despliegue(push, inicio, fin, resultado="success"):
    return {"commit": "abc1234", "titulo": "Merge", "push": push, "inicio": inicio, "fin": fin, "resultado": resultado}


def test_resumen_mide_el_job_y_el_total_desde_el_push():
    lista = [despliegue("2026-12-09T20:27:00Z", "2026-12-09T20:29:49Z", "2026-12-09T20:30:40Z"),
             despliegue("2026-12-10T02:45:00Z", "2026-12-10T02:47:17Z", "2026-12-10T02:47:28Z"),
             despliegue("2026-12-10T03:00:00Z", "2026-12-10T03:02:00Z", "2026-12-10T03:03:00Z", "failure")]
    r = tiempos_ci.resumir(lista)
    assert r["despliegues"] == 3 and r["fallidos"] == 1
    assert r["job_mediana_s"] == 51 and r["job_max_s"] == 60
    assert r["total_max_s"] == 220 and r["cumple"]
    assert (r["desde"], r["hasta"]) == ("2026-12-09", "2026-12-10")
    informe = tiempos_ci.texto(r, lista, generado="10/12/2026 12:00")
    assert "CUMPLE la meta" in informe and "Generado el 10/12/2026 12:00" in informe


def test_solo_cuenta_jobs_que_llegaron_a_desplegar():
    def job(desplegar, conclusion="success"):
        return {"conclusion": conclusion, "completedAt": "2026-12-10T03:00:00Z",
                "steps": [{"name": "Llave del despliegue", "conclusion": "success"},
                          {"name": "Desplegar", "conclusion": desplegar}]}
    assert tiempos_ci.desplego(job("success"))
    assert tiempos_ci.desplego(job("failure", "failure"))
    assert not tiempos_ci.desplego(job("skipped"))            # sin secrets: el job queda en success igual
    assert not tiempos_ci.desplego({"conclusion": "skipped", "completedAt": None, "steps": []})


def test_cuenta_los_reintentos():
    d = despliegue("2026-12-09T20:00:00Z", "2026-12-09T20:02:00Z", "2026-12-09T20:03:00Z")
    assert tiempos_ci.resumir([d, {**d, "intento": 4}])["reintentos"] == 1


def test_resumen_no_cumple_si_un_despliegue_pasa_de_15_min():
    r = tiempos_ci.resumir([despliegue("2026-12-09T20:00:00Z", "2026-12-09T20:10:00Z", "2026-12-09T20:16:00Z")])
    assert not r["cumple"]
    with pytest.raises(ValueError):
        tiempos_ci.resumir([])


@pytest.mark.skipif(not shutil.which("bash"), reason="sin bash")
def test_scripts_de_despliegue_son_bash_valido():
    for nombre in ("mediciones/despliegue/medir_reversa.sh", "servidor/despliegue/solo_despliegue.sh"):
        script = (CARPETA.parents[1] / nombre).read_text(encoding="utf-8")
        # Sin CRLF: en Windows git puede dejar el archivo con CRLF y el bash de WSL no lo acepta.
        entrada = script.replace("\r\n", "\n").encode("utf-8")
        assert subprocess.run([shutil.which("bash"), "-n"], input=entrada).returncode == 0, nombre
