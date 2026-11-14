"""Derechos de los titulares y consentimiento (Ley 21.719), verificador de reportes y retención de 12 meses."""
import os
import subprocess
import sys

from sqlalchemy import select

from nevvera import servicio
from nevvera.modelos import Consentimiento, Evento, Lectura, MediaHoraria, SesionAcceso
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


def test_derechos_exige_acceso_y_cada_persona_ve_solo_lo_suyo(env):
    assert env.c.post("/api/derechos", json={"tipo": "acceso"}).status_code == 401
    env.c.post("/api/derechos", json={"tipo": "oposicion"}, headers=env.usuario())
    assert env.c.get("/api/derechos", headers=env.usuario("encargado2")).json() == []


def test_cada_cambio_de_consentimiento_queda_en_el_historial(env):
    h = env.usuario()
    env.c.post("/api/consentimiento", json={"whatsapp": False}, headers=h)
    env.t += 60
    env.c.post("/api/consentimiento", json={"whatsapp": True}, headers=h)
    with env.db() as db:
        filas = db.scalars(select(Consentimiento).where(Consentimiento.usuario_id == 2).order_by(Consentimiento.id)).all()
    assert [f.otorgado for f in filas] == [True, False, True] and filas[2].ts - filas[1].ts == 60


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
        assert [l.seq for l in db.scalars(select(Lectura))] == [2]
        assert db.get(MediaHoraria, (1, vieja // 3600)) is not None
        assert db.get(SesionAcceso, "x" * 64) is None
        assert any("Retención" in e.texto for e in db.scalars(select(Evento)))
    assert env.c.get("/api/bitacora/verificar", headers=env.usuario()).json()["integra"]
