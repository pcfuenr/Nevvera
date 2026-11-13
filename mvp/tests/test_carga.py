"""Prueba de rendimiento pequeña: la API debe absorber más de 200 lecturas por segundo (requisito 1)."""
import time

from tests.conftest import T0


def test_la_ingesta_supera_las_200_lecturas_por_segundo(env):
    total, lote = 12000, 500
    t0 = time.perf_counter()
    for i in range(total // lote):
        cuerpo = {"lecturas": [{"seq": i * lote + j, "ts": T0 - 30 * (total - i * lote - j), "temp_c": 3.0}
                               for j in range(lote)]}
        r = env.c.post("/api/lecturas", json=cuerpo, headers=env.nodo(1))
        assert r.status_code == 200 and r.json()["aceptadas"] == lote
    ritmo = total / (time.perf_counter() - t0)
    print(f"\nIngesta: {ritmo:.0f} lecturas por segundo")
    assert ritmo >= 200
