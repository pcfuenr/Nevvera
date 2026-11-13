"""PoC-1 con el motor de detección del MVP (nevvera/deteccion.py) sobre un refrigerador SIMULADO.

DATOS SIMULADOS, no son mediciones de equipos reales. El generador es generador_refrigerador.py
(termostato con histéresis, aperturas de puerta, reposición de mercadería y tres fallas).

Qué se mide, con los parámetros de la presentación (medias horarias, k 0,5, h 4,77, línea base de 72h):
  1. Falsas alarmas por semana en un equipo sin falla (14 días, se cuentan después de la línea base).
  2. Degradación del compresor: recall y cuánto antes de cruzar 5°C avisa el CUSUM.
  3. Corte de energía de 2h a 5h y puerta abierta de 15 a 45min: retraso de la alerta por excursión (5°C por 15min).
Después de cada alarma la suma se reinicia, igual que cuando el encargado confirma una deriva.

Uso (desde mediciones/poc1_deteccion): python poc1_motor_mvp.py 400 12 resultados_poc1_motor_mvp
     (400 semillas, 12 procesos). Necesita numpy.
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "servidor"))
import generador_refrigerador as g                                    # noqa: E402
from nevvera import deteccion                                         # noqa: E402

DT = g.DT                      # minutos por muestra (30s)
POR_HORA = int(60 / DT)
BASE_H = 72
LIMITE = g.THR


def horarias(y):
    n = len(y) // POR_HORA * POR_HORA
    return list(y[:n].reshape(-1, POR_HORA).mean(1))


COMBOS = [(0.5, 4.77), (0.5, 4.0), (0.5, 3.0), (0.25, 4.0), (0.25, 3.0), (0.5, 2.0)]    # (k, h), el primero es el del MVP


def alarmas_cusum(medias, k=0.5, h=4.77):
    """Horas (índice) en que el CUSUM del MVP alarma, reiniciando la suma después de cada alarma."""
    horas, desde = [], 0
    while True:
        r = deteccion.cusum_serie(medias, BASE_H, k, h, desde)
        if r is None or r["primera"] is None:
            return horas
        horas.append(r["primera"])
        desde = r["primera"] + 1


def excursion(y, t0_min):
    """Minuto en que la excursión (sobre 5°C por 15min seguidos) dispara la alerta, después de t0."""
    run = 0
    for i in range(int(t0_min / DT), len(y)):
        run = run + 1 if y[i] > LIMITE else 0
        if run * DT >= 15:
            return i * DT
    return None


def una_semilla(seed):
    rng = np.random.default_rng(9000 + seed)
    out = {}
    _, y = g.simulate(14, rng)
    mh = horarias(y)
    out["fa_semana"] = len([a for a in alarmas_cusum(mh) if a >= BASE_H]) / ((14 * 24 - BASE_H) / 168)
    out["fa_combo"] = [len([a for a in alarmas_cusum(mh, k, h) if a >= BASE_H]) / ((14 * 24 - BASE_H) / 168) for k, h in COMBOS]
    base = g.BASE_DAYS * 1440
    # degradación: el compresor pierde 15% por día desde el día 3
    T, y = g.simulate(g.BASE_DAYS + 9, rng, "degrade", base, rate=0.15)
    al = [a for a in alarmas_cusum(horarias(y)) if a >= BASE_H]
    mm = np.convolve(T, np.ones(POR_HORA) / POR_HORA, mode="valid")
    i5 = np.argmax(mm[int(base / DT):] > LIMITE) if mm[int(base / DT):].max() > LIMITE else None
    out["deg_alarma_dias"] = (al[0] * 60 - base) / 1440 if al else None
    out["deg_cruce_dias"] = None if i5 is None else i5 * DT / 1440
    mh = horarias(y)
    out["deg_combo"] = []
    for k, h in COMBOS:
        a2 = [a for a in alarmas_cusum(mh, k, h) if a >= BASE_H]
        out["deg_combo"].append(None if not a2 or i5 is None else i5 * DT / 1440 - (a2[0] * 60 - base) / 1440)
    # corte de energía
    fs = base + rng.uniform(0, 1440)
    dur = rng.uniform(120, 300)
    T, y = g.simulate(5, rng, "outage", fs, dur)
    t = excursion(y, fs)
    out["corte_retraso_min"] = None if t is None else t - fs
    # puerta abierta
    fs = base + rng.uniform(10 * 60, 17 * 60)
    dur = rng.uniform(15, 45)
    T, y = g.simulate(5, rng, "door", fs, dur)
    t = excursion(y, fs)
    out["puerta_retraso_min"] = None if t is None else t - fs
    out["puerta_dur"] = dur
    return out


def med(v):
    v = [x for x in v if x is not None]
    return float(np.median(v)) if v else float("nan")


def main():
    n, w, salida = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    with ProcessPoolExecutor(max_workers=w) as ex:
        res = list(ex.map(una_semilla, range(n)))
    json.dump(res, open(salida + ".json", "w"))
    fa = np.mean([r["fa_semana"] for r in res])
    sin_fa = np.mean([r["fa_semana"] == 0 for r in res]) * 100
    deg = [r for r in res if r["deg_alarma_dias"] is not None]
    ant = [(r["deg_cruce_dias"] - r["deg_alarma_dias"]) for r in deg if r["deg_cruce_dias"] is not None]
    ant24 = np.mean([a >= 1 for a in ant]) * 100 if ant else float("nan")
    cortes = [r["corte_retraso_min"] for r in res]
    puertas = [r["puerta_retraso_min"] for r in res if r["puerta_dur"] >= 16]
    txt = [f"PoC-1 con el motor del MVP. {n} semillas, refrigerador simulado. Datos simulados.",
           "Parámetros: medias horarias, k 0,5, h 4,77, línea base de 72h, reinicio de la suma tras cada alarma.",
           f"Falsas alarmas por semana en un equipo sin falla: media {fa:.3f}. Semillas sin ninguna falsa alarma: {sin_fa:.1f}%.",
           f"Degradación del compresor: recall {len(deg) / n * 100:.1f}%. Alarma mediana a los {med([r['deg_alarma_dias'] for r in deg]):.2f} días de iniciada la falla.",
           f"Anticipación respecto del cruce de 5°C: mediana {med(ant) * 24:.1f}h. Con 24h o más de anticipación: {ant24:.1f}% de los casos con alarma.",
           f"Corte de energía: alerta de excursión con retraso mediano de {med(cortes):.0f}min desde el inicio del corte.",
           f"Puerta abierta de más de 16min: alerta con retraso mediano de {med(puertas):.0f}min desde que se abre."]
    txt.append("")
    txt.append("Sensibilidad a k y h (mismos datos). Meta del requisito 3: 24h o más de anticipación en 95% de las derivas, 1 falsa alarma por semana o menos.")
    txt.append("k, h: falsas alarmas por semana, derivas con 24h o más de anticipación")
    for j, (k, h) in enumerate(COMBOS):
        fa_j = np.mean([r["fa_combo"][j] for r in res])
        ok_j = np.mean([(r["deg_combo"][j] is not None and r["deg_combo"][j] >= 1) for r in res]) * 100
        txt.append(f"  k {k}, h {h}: {fa_j:.3f} por semana, {ok_j:.1f}%" + ("  (valores del MVP)" if j == 0 else ""))
    open(salida + ".txt", "w", encoding="utf-8").write("\n".join(txt) + "\n")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
