"""Control manual del simulador (simulador/control.py) y tokens reales por archivo."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "simulador"))
import control  # noqa: E402
import simulador_nodos as sim  # noqa: E402


def test_control_fija_apaga_y_vuelve_a_normal():
    c = control.actualizar({}, "vitrina-carnes", "7,5")
    assert c == {"3": {"temp": 7.5}}
    c = control.actualizar(c, "pescados", "apagar")
    assert c == {"3": {"temp": 7.5}, "4": {"apagado": True}}
    c = control.actualizar(c, "carnes", "normal")
    assert c == {"4": {"apagado": True}}
    assert control.actualizar(c, "todo", "normal") == {}


@pytest.mark.parametrize("nodo, accion", [("bodega", "5"), ("carnes", "caliente"), ("carnes", "200"), ("todo", "5")])
def test_control_rechaza_lo_que_no_entiende(nodo, accion):
    with pytest.raises(ValueError):
        control.actualizar({}, nodo, accion)


def test_el_simulador_aplica_lo_que_dejo_el_control(tmp_path):
    ruta = str(tmp_path / "control.json")
    control.guardar(ruta, {"3": {"temp": 7.5}, "4": {"apagado": True}})
    c = sim.leer_control(ruta)
    assert abs(sim.aplicar_control(3, 1_800_000_000, 3.2, c) - 7.5) < 0.5
    assert sim.aplicar_control(4, 1_800_000_000, 1.8, c) is None
    assert sim.aplicar_control(1, 1_800_000_000, 2.8, c) == 2.8      # sin control sigue el escenario


def test_un_control_ausente_o_roto_no_cambia_nada(tmp_path):
    assert sim.leer_control(str(tmp_path / "no_existe.json")) == {}
    roto = tmp_path / "roto.json"
    roto.write_text("{a medias", encoding="utf-8")
    assert sim.leer_control(str(roto)) == {}


def test_tokens_reales_desde_archivo(tmp_path):
    ruta = tmp_path / "tokens"
    ruta.write_text("t1,t2,\nt3,t4\n", encoding="utf-8")
    assert sim.cargar_tokens(str(ruta)) == {1: "t1", 2: "t2", 3: "t3", 4: "t4"}
    ruta.write_text("t1,t2,t3", encoding="utf-8")
    with pytest.raises(SystemExit):
        sim.cargar_tokens(str(ruta))
