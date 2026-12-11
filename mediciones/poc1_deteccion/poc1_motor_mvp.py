"""PoC-1 con el motor de detección del MVP (nevvera/deteccion.py) sobre un refrigerador SIMULADO.

DATOS SIMULADOS, no son mediciones de equipos reales. El generador es generador_refrigerador.py
(termostato con histéresis, aperturas de puerta, reposición de mercadería y tres fallas).

Qué se mide, con los parámetros de producción (medias horarias, k 0,5, h 2,5, pendiente de 0,01 °C/h en 24 h,
línea base de 72h):
  1. Falsas alarmas por semana en un equipo sin falla (14 días, se cuentan después de la línea base).
  2. Degradación del compresor: recall y cuánto antes de cruzar 5°C avisa el CUSUM.
  3. Corte de energía de 2h a 5h y puerta abierta de 15 a 45min: retraso de la alerta por excursión (5°C por 15min).
Después de cada alarma la suma se reinicia, igual que cuando el encargado confirma una deriva.
  4. Sensibilidad a k y h, con y sin el filtro de pendiente, y a cómo se estima la línea base (media y desviación,
     mediana y MAD, recorte del 10 % superior). La meta de falsas alarmas es por local: se multiplica por 4 equipos.
  5. Falsas alarmas con el simulador de la demo (simulador/simulador_nodos.py, escenario normal, 2 x 60 días y
     4 equipos). Su ruido es más parejo que el de este generador y da muchas más falsas alarmas con el mismo h.

Uso (desde mediciones/poc1_deteccion): python poc1_motor_mvp.py 400 12 resultados_poc1_motor_mvp
     (400 semillas, 12 procesos). Necesita numpy.
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path[:0] = [os.path.join(RAIZ, "servidor"), os.path.join(RAIZ, "simulador")]
import generador_refrigerador as g                                    # noqa: E402
import simulador_nodos as sim_demo                                    # noqa: E402
from nevvera.config import Config                                     # noqa: E402
from nevvera import deteccion                                         # noqa: E402

DT = g.DT                      # minutos por muestra (30s)
POR_HORA = int(60 / DT)
BASE_H = 72
LIMITE = g.THR


def horarias(y):
    n = len(y) // POR_HORA * POR_HORA
    return list(y[:n].reshape(-1, POR_HORA).mean(1))


_CFG = Config()
K, H, PEND, VENT = _CFG.k, _CFG.h, _CFG.pendiente_min, _CFG.ventana_pendiente     # los de producción
VARIANTES_DEMO = [("k 0,5, h 4,77, sin filtro (valor original)", 0.5, 4.77, None),
                  ("k 0,5, h 3,0, sin filtro", 0.5, 3.0, None),
                  ("k 0,5, h 2,5, sin filtro", 0.5, 2.5, None),
                  (f"k {K}, h {H}, pendiente {PEND} °C/h en {VENT} h (producción)", K, H, PEND)]
COMBOS_PEND = [(0.5, 3.0, 0.01), (0.5, 2.5, 0.01), (0.4, 3.0, 0.008), (0.4, 2.5, 0.01), (0.5, 2.5, 0.012)]
EQUIPOS_POR_LOCAL = 4
COMBOS = [(0.5, 4.77), (0.5, 4.0), (0.5, 3.5), (0.5, 3.0), (0.5, 2.8), (0.5, 2.5), (0.5, 2.0),
          (0.6, 3.0), (0.6, 2.5), (0.75, 2.5), (0.25, 4.0), (0.25, 3.0)]      # (k, h)


def base_media(b):
    mu = sum(b) / len(b)
    return mu, (sum((x - mu) ** 2 for x in b) / (len(b) - 1)) ** 0.5


def base_mad(b):
    a = sorted(b)
    med = float(np.median(a))
    return med, 1.4826 * float(np.median([abs(x - med) for x in a]))


def base_recorte(b):
    return base_media(sorted(b)[:len(b) - len(b) // 10])


LINEAS_BASE = {"media y desviación": base_media, "mediana y 1,4826 x MAD": base_mad, "recorte del 10 % superior": base_recorte}
COMBOS_BASE = [(0.5, 3.0), (0.5, 2.5), (0.5, 2.0), (0.25, 3.0)]


def alarmas_cusum(medias, k=K, h=H, pend=PEND):
    """Horas (índice) en que el CUSUM del servidor alarma, reiniciando la suma después de cada alarma.
    pend None es el CUSUM sin filtro de pendiente."""
    horas, desde = [], 0
    while True:
        r = deteccion.cusum_serie(medias, BASE_H, k, h, desde, pend, VENT)
        if r is None or r["primera"] is None:
            return horas
        horas.append(r["primera"])
        desde = r["primera"] + 1


def alarmas_linea_base(medias, estimador, k, h):
    """Igual que alarmas_cusum, pero con otra forma de estimar mu y sigma en la línea base (no es lo de producción)."""
    mu, sd = estimador(medias[:BASE_H])
    sd, s, horas = max(sd, 0.05), 0.0, []
    for i in range(BASE_H, len(medias)):
        s = max(0.0, s + (medias[i] - mu) / sd - k)
        if s > h:
            horas.append(i)
            s = 0.0
    return horas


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
    out["fa_combo"] = [len([a for a in alarmas_cusum(mh, k, h, None) if a >= BASE_H]) / ((14 * 24 - BASE_H) / 168) for k, h in COMBOS]
    out["fa_pend"] = [len([a for a in alarmas_cusum(mh, k, h, p) if a >= BASE_H]) / ((14 * 24 - BASE_H) / 168) for k, h, p in COMBOS_PEND]
    out["fa_base"] = {n: [len(alarmas_linea_base(mh, f, k, h)) / ((14 * 24 - BASE_H) / 168) for k, h in COMBOS_BASE]
                      for n, f in LINEAS_BASE.items()}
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
        a2 = [a for a in alarmas_cusum(mh, k, h, None) if a >= BASE_H]
        out["deg_combo"].append(None if not a2 or i5 is None else i5 * DT / 1440 - (a2[0] * 60 - base) / 1440)
    out["deg_pend"] = []
    for k, h, p in COMBOS_PEND:
        a2 = [a for a in alarmas_cusum(mh, k, h, p) if a >= BASE_H]
        out["deg_pend"].append(None if not a2 or i5 is None else i5 * DT / 1440 - (a2[0] * 60 - base) / 1440)
    out["deg_base"] = {}
    for n, f in LINEAS_BASE.items():
        out["deg_base"][n] = []
        for k, h in COMBOS_BASE:
            a2 = alarmas_linea_base(mh, f, k, h)
            out["deg_base"][n].append(None if not a2 or i5 is None else i5 * DT / 1440 - (a2[0] * 60 - base) / 1440)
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


def serie_demo(args):
    """Medias horarias de un equipo del simulador de la demo en su escenario normal (sin fallas)."""
    i, t0, dias = args
    return [sum(sim_demo.temperatura(i, t0 + hh * 3600 + kk * 30, 0, "normal") for kk in range(120)) / 120
            for hh in range(dias * 24)]


def med(v):
    v = [x for x in v if x is not None]
    return float(np.median(v)) if v else float("nan")


def main():
    n, w, salida = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    with ProcessPoolExecutor(max_workers=w) as ex:
        res = list(ex.map(una_semilla, range(n)))
        t0s, dias_demo = [1_763_000_000 // 3600 * 3600, 1_790_000_000 // 3600 * 3600], 60
        demo = list(ex.map(serie_demo, [(i, t0, dias_demo) for t0 in t0s for i in range(1, 5)]))
    json.dump(res, open(salida + ".json", "w"))
    fa = np.mean([r["fa_semana"] for r in res])
    sin_fa = np.mean([r["fa_semana"] == 0 for r in res]) * 100
    deg = [r for r in res if r["deg_alarma_dias"] is not None]
    ant = [(r["deg_cruce_dias"] - r["deg_alarma_dias"]) for r in deg if r["deg_cruce_dias"] is not None]
    ant24 = np.mean([r["deg_cruce_dias"] is not None and r["deg_cruce_dias"] - r["deg_alarma_dias"] >= 1
                     for r in deg] + [False] * (n - len(deg))) * 100    # sobre todas las derivas, como la tabla
    cortes = [r["corte_retraso_min"] for r in res]
    puertas = [r["puerta_retraso_min"] for r in res if r["puerta_dur"] >= 16]
    txt = [f"PoC-1 con el motor del MVP. {n} semillas, refrigerador simulado. Datos simulados.",
           f"Parámetros de producción: medias horarias, k {K}, h {H}, pendiente de {PEND} °C/h en {VENT}h, línea base de 72h, reinicio de la suma tras cada alarma.",
           f"Falsas alarmas por semana en un equipo sin falla: media {fa:.3f} ({fa * EQUIPOS_POR_LOCAL:.2f} por local de {EQUIPOS_POR_LOCAL} equipos). Semillas sin ninguna falsa alarma: {sin_fa:.1f}%.",
           f"Degradación del compresor: recall {len(deg) / n * 100:.1f}%. Alarma mediana a los {med([r['deg_alarma_dias'] for r in deg]):.2f} días de iniciada la falla.",
           f"Anticipación respecto del cruce de 5°C: mediana {med(ant) * 24:.1f}h. Con 24h o más de anticipación: {ant24:.1f}% de las derivas.",
           f"Corte de energía: alerta de excursión con retraso mediano de {med(cortes):.0f}min desde el inicio del corte.",
           f"Puerta abierta de más de 16min: alerta con retraso mediano de {med(puertas):.0f}min desde que se abre."]
    txt.append("")
    txt.append("Sensibilidad a k y h sin filtro de pendiente (mismos datos). Meta: 24h o más de anticipación en 95% de las derivas")
    txt.append("y 1 falsa alarma por semana y local o menos.")
    txt.append("k, h: falsas alarmas por semana por equipo y por local, derivas con 24h o más de anticipación")
    for j, (k, h) in enumerate(COMBOS):
        fa_j = np.mean([r["fa_combo"][j] for r in res])
        ok_j = np.mean([(r["deg_combo"][j] is not None and r["deg_combo"][j] >= 1) for r in res]) * 100
        nota = "  (valor original)" if (k, h) == (0.5, 4.77) else ""
        nota += "  supera 1 por local" if fa_j * EQUIPOS_POR_LOCAL > 1 else ""
        txt.append(f"  k {k}, h {h}: {fa_j:.3f} por equipo, {fa_j * EQUIPOS_POR_LOCAL:.2f} por local, {ok_j:.1f}%{nota}")
    txt.append("")
    txt.append(f"Con filtro de pendiente en {VENT}h (k, h, pendiente en °C/h):")
    for j, (k, h, p) in enumerate(COMBOS_PEND):
        fa_j = np.mean([r["fa_pend"][j] for r in res])
        ok_j = np.mean([(r["deg_pend"][j] is not None and r["deg_pend"][j] >= 1) for r in res]) * 100
        nota = "  (producción)" if (k, h, p) == (K, H, PEND) else ""
        txt.append(f"  k {k}, h {h}, pendiente {p}: {fa_j * EQUIPOS_POR_LOCAL:.2f} por local, {ok_j:.1f}%{nota}")
    txt.append("")
    txt.append("Línea base estimada de otra forma (mismos datos). Achicar sigma sube por igual la sensibilidad a la deriva y")
    txt.append("las falsas alarmas: ningún estimador mejora a la media y desviación con el mismo número de falsas alarmas.")
    for nombre in LINEAS_BASE:
        for j, (k, h) in enumerate(COMBOS_BASE):
            fa_j = np.mean([r["fa_base"][nombre][j] for r in res])
            ok_j = np.mean([(r["deg_base"][nombre][j] is not None and r["deg_base"][nombre][j] >= 1) for r in res]) * 100
            txt.append(f"  {nombre}, k {k}, h {h}: {fa_j * EQUIPOS_POR_LOCAL:.2f} por local, {ok_j:.1f}%")
    semanas_local = len(t0s) * (dias_demo * 24 - BASE_H) / 168
    txt.append("")
    txt.append(f"Simulador de la demo, escenario normal: falsas alarmas por semana y local ({len(t0s)} x {dias_demo} días, 4 equipos).")
    for nombre, k, h, p in VARIANTES_DEMO:
        f = sum(len(alarmas_cusum(m, k, h, p)) for m in demo)
        txt.append(f"  {nombre}: {f / semanas_local:.2f}")
    txt.append("")
    txt.append("Conclusión: bajar h sin filtro sube la anticipación en este generador, pero en el simulador de la demo da")
    txt.append("derivas falsas casi a diario. El filtro de pendiente mantiene las falsas alarmas bajo 1 por local en los dos")
    txt.append("y sube la anticipación respecto de h 4,77. El 95% no se alcanza solo calibrando este método; los datos son")
    txt.append("simulados y la calibración hay que confirmarla con equipos reales.")
    open(salida + ".txt", "w", encoding="utf-8").write("\n".join(txt) + "\n")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
