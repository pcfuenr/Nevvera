"""Pruebas del núcleo estadístico (CUSUM, excursión y tendencia). Sin base de datos."""
import random

import pytest

from nevvera import deteccion


def test_cusum_sin_deriva_no_alarma():
    r = random.Random(3)
    medias = [3.0 + r.gauss(0, 0.1) for _ in range(72)] + [3.0 + r.gauss(0, 0.1) for _ in range(24)]
    res = deteccion.cusum_serie(medias, 72)
    assert res["alarma"] is False and res["primera"] is None


def test_cusum_detecta_deriva_lenta_antes_del_limite():
    r = random.Random(4)
    base = [3.0 + r.gauss(0, 0.1) for _ in range(72)]
    deriva = [3.0 + 0.04 * i + r.gauss(0, 0.1) for i in range(1, 60)]
    res = deteccion.cusum_serie(base + deriva, 72)
    assert res["alarma"] is True
    temp_al_alarmar = (base + deriva)[res["primera"]]
    assert temp_al_alarmar < 5.0                                   # avisa antes de cruzar el límite
    assert (5.0 - temp_al_alarmar) / 0.04 >= 24                    # con al menos 24h de anticipación


def test_cusum_sin_linea_base_completa_devuelve_none():
    assert deteccion.cusum_serie([3.0] * 10, 72) is None


def test_cusum_reinicio_ignora_horas_anteriores():
    r = random.Random(5)
    base = [3.0 + r.gauss(0, 0.1) for _ in range(72)]
    deriva = [5.0] * 10
    assert deteccion.cusum_serie(base + deriva, 72)["alarma"] is True
    assert deteccion.cusum_serie(base + deriva, 72, desde=len(base) + len(deriva))["alarma"] is False


def test_cusum_arl0_cercano_a_31_dias():
    """Verifica por simulación que h = 4,77 y k = 0,5 dan una falsa alarma cada ~31 días (742h) con datos normales.

    Es el valor de diseño original. Con el h = 3,0 de producción y datos normales independientes el ARL0 baja a
    ~118h; en el refrigerador simulado las falsas alarmas son muchas menos (ver mediciones/poc1_deteccion).
    Se usa una línea base larga (1000h) para que el error al estimar mu y sigma sea mínimo.
    """
    r = random.Random(11)
    largos = []
    for _ in range(400):
        medias = [r.gauss(0, 1) for _ in range(1000 + 4000)]
        res = deteccion.cusum_serie(medias, 1000, 0.5, 4.77)
        largos.append((res["primera"] - 1000) if res["primera"] is not None else 4000)
    arl0 = sum(largos) / len(largos)
    assert 600 <= arl0 <= 900, arl0


@pytest.mark.parametrize("ritmo", [0.015, 0.02, 0.04])
def test_produccion_avisa_la_deriva_con_24h_o_mas(ritmo):
    """Con la configuración de producción (h 2,5 y filtro de pendiente) una deriva lineal avisa con 24h o más de
    anticipación. En una deriva lineal puede avisar algunas horas después que h 4,77, porque la pendiente se mide
    en 24 horas; la ganancia está en la degradación del compresor simulada (ver mediciones/poc1_deteccion)."""
    from nevvera.config import Config
    cfg = Config()
    r = random.Random(6)
    medias = [3.0 + r.gauss(0, 0.1) for _ in range(72)] + [3.0 + ritmo * i + r.gauss(0, 0.1) for i in range(1, 200)]
    res = deteccion.cusum_serie(medias, 72, cfg.k, cfg.h, 0, cfg.pendiente_min, cfg.ventana_pendiente)
    assert res["primera"] is not None
    horas_de_deriva = res["primera"] - 71
    assert (5.0 - 3.0) / ritmo - horas_de_deriva >= 24


def test_filtro_de_pendiente_ignora_un_escalon_que_no_sigue_subiendo():
    """Un salto que se queda plano (por ejemplo, el equipo recién cargado) acumula S, pero no sube a 0,01 °C/h."""
    r = random.Random(7)
    medias = [3.0 + r.gauss(0, 0.1) for _ in range(72)] + [3.4 + r.gauss(0, 0.1) for _ in range(48)]
    sin_filtro = deteccion.cusum_serie(medias, 72, 0.5, 2.5)
    con_filtro = deteccion.cusum_serie(medias, 72, 0.5, 2.5, 0, 0.01, 24)
    assert sin_filtro["alarma"] is True
    assert con_filtro["alarma"] is False and con_filtro["S"][-1] > 2.5


def test_duracion_excursion():
    ahora = 10_000
    sobre = [(ahora - 30 * i, 7.0) for i in range(40)]                 # 20min sobre el límite
    assert deteccion.duracion_excursion(sobre, 5.0) == 30 * 39
    con_bajada = [(ahora, 7.0), (ahora - 30, 7.0), (ahora - 60, 3.0), (ahora - 90, 7.0)]
    assert deteccion.duracion_excursion(con_bajada, 5.0) == 30       # la bajada corta la racha
    assert deteccion.duracion_excursion([(ahora, 4.0)], 5.0) == 0
    assert deteccion.duracion_excursion([], 5.0) == 0


def test_horas_al_limite():
    sube = [3.0 + 0.05 * i for i in range(12)]
    assert abs(deteccion.horas_al_limite(sube, 5.0) - (5.0 - sube[-1]) / 0.05) < 0.5
    assert deteccion.horas_al_limite([3.0] * 12, 5.0) is None
    assert deteccion.horas_al_limite([3.0, 3.1], 5.0) is None
