"""Modelo de confiabilidad serie-paralelo de la cadena de aviso (requisito 4: disponibilidad mensual de 99,5% o más).

Cadena de un equipo: nodo ESP32 -> nube (VPS) -> canales. Nodo y nube van en serie. WhatsApp y correo van en paralelo:
basta que uno funcione para que el aviso llegue.

    A_canales = 1 - (1 - A_wa) * (1 - A_correo)
    A_sist    = A_nodo * A_nube * A_canales

SUPUESTOS (ninguno está medido en terreno):
  - A_nodo 0,998: supuesto del equipo. Incluye la energía y el WiFi del local.
  - A_nube 0,9999: valor de la lámina 13 de E2 para el VPS.
  - A_wa y A_correo 0,999: valores de la lámina 13 de E2 para cada canal.
  - Las fallas de cada componente son independientes entre sí.
  - En la simulación: tiempos entre fallas y de reparación exponenciales, con los tiempos de reparación (MTTR)
    de la tabla MTTR_H, también supuestos. El MTBF se deduce de A = MTBF / (MTBF + MTTR).

Partes:
  1. Cálculo analítico (el de E2) y horas de caída por mes.
  2. Alternativas de canales: solo correo, dos canales (diseño) y tres canales con SMS.
  3. Sensibilidad: disponibilidad mínima del nodo para cumplir la meta e importancia de cada componente.
  4. Simulación Monte Carlo de 20.000 meses: verifica el cálculo y mide qué fracción de meses queda bajo 99,5%,
     algo que el promedio no muestra. Repite con distintos MTTR del nodo.

Solo usa la biblioteca estándar. Uso (desde la raíz del repo): python mediciones/confiabilidad/modelo_disponibilidad.py
"""
import json
import os
import random

AQUI = os.path.dirname(os.path.abspath(__file__))
META = 0.995
HORAS_MES = 720
A = {"nodo": 0.998, "nube": 0.9999, "whatsapp": 0.999, "correo": 0.999}
A_SMS = 0.999                       # supuesto, solo para comparar la alternativa de E1 con 3 canales
MTTR_H = {"nodo": 2.0, "nube": 0.5, "whatsapp": 1.0, "correo": 1.0}
MESES = 20_000
SEMILLA = 2026


def a_sist(a, canales=("whatsapp", "correo")):
    falla_todos = 1.0
    for c in canales:
        falla_todos *= 1 - a[c]
    return a["nodo"] * a["nube"] * (1 - falla_todos)


def horas_caida(disp):
    return (1 - disp) * HORAS_MES


# Simulación por intervalos: cada componente alterna entre funcionando y caído

def caidas(rng, disp, mttr):
    """Intervalos (inicio, fin) en que el componente está caído durante un mes, partiendo en régimen estable."""
    mtbf = mttr * disp / (1 - disp)
    t, caido, iv = 0.0, rng.random() > disp, []
    while t < HORAS_MES:
        dur = rng.expovariate(1 / (mttr if caido else mtbf))
        if caido:
            iv.append((t, min(t + dur, HORAS_MES)))
        t += dur
        caido = not caido
    return iv


def union(*listas):
    iv = sorted(intervalo for lista in listas for intervalo in lista)
    out = []
    for a, b in iv:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def interseccion(l1, l2):
    out, i, j = [], 0, 0
    while i < len(l1) and j < len(l2):
        a, b = max(l1[i][0], l2[j][0]), min(l1[i][1], l2[j][1])
        if a < b:
            out.append((a, b))
        if l1[i][1] < l2[j][1]:
            i += 1
        else:
            j += 1
    return out


def simular(mttr, meses=MESES, semilla=SEMILLA, a=A):
    rng = random.Random(semilla)
    disp = []
    for _ in range(meses):
        c = {k: caidas(rng, a[k], mttr[k]) for k in a}
        abajo = union(c["nodo"], c["nube"], interseccion(c["whatsapp"], c["correo"]))
        disp.append(1 - sum(b - a for a, b in abajo) / HORAS_MES)
    disp.sort()
    media = sum(disp) / meses
    return {"meses": meses, "disponibilidad_media": media, "horas_caida_media": horas_caida(media),
            "meses_bajo_meta_pct": 100 * sum(d < META for d in disp) / meses,
            "percentil_5": disp[int(0.05 * meses)], "peor_mes": disp[0]}


def pct(x, d=2):
    return f"{100 * x:.{d}f}%".replace(".", ",")


def num(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


def main():
    res = {"supuestos": {"disponibilidad": A, "a_sms": A_SMS, "mttr_h": MTTR_H, "horas_mes": HORAS_MES,
                         "meta": META, "independencia": True}}
    txt = ["Modelo de confiabilidad serie-paralelo de la cadena de aviso. Valores supuestos, no medidos en terreno.",
           f"Supuestos: nodo {num(A['nodo'], 4)}, nube {num(A['nube'], 4)}, WhatsApp {num(A['whatsapp'], 3)}, "
           f"correo {num(A['correo'], 3)}, fallas independientes, mes de {HORAS_MES}h. Meta {pct(META, 1)} mensual.", ""]

    # 1. Analítico
    ac = 1 - (1 - A["whatsapp"]) * (1 - A["correo"])
    s = a_sist(A)
    res["analitico"] = {"a_canales": ac, "a_sist": s, "horas_caida_mes": horas_caida(s), "cumple": s >= META}
    txt += ["1. Cálculo analítico",
            f"A_canales = 1 - (1 - {num(A['whatsapp'], 3)}) * (1 - {num(A['correo'], 3)}) = {num(ac, 6)}",
            f"A_sist = {num(A['nodo'], 3)} * {num(A['nube'], 4)} * {num(ac, 6)} = {num(s, 5)} ~ {pct(s)}",
            f"Caída esperada: {num(horas_caida(s))}h por mes. La meta permite {num(horas_caida(META))}h. "
            f"{'Cumple' if s >= META else 'NO cumple'}.", ""]

    # 2. Alternativas de canales
    alt = {"solo correo": a_sist(A, ("correo",)), "WhatsApp y correo (diseño)": s,
           "WhatsApp, correo y SMS": a_sist({**A, "sms": A_SMS}, ("whatsapp", "correo", "sms"))}
    res["alternativas"] = {k: {"a_sist": v, "horas_caida_mes": horas_caida(v)} for k, v in alt.items()}
    txt += ["2. Alternativas de canales"] + [f"{k}: {pct(v, 3)}, {num(horas_caida(v))}h de caída por mes"
                                              for k, v in alt.items()]
    txt += ["Agregar SMS casi no cambia el resultado porque los canales ya no son el eslabón débil.", ""]

    # 3. Sensibilidad
    a_nodo_min = META / (A["nube"] * ac)
    importancia = {k: a_sist(A) / A[k] if k in ("nodo", "nube") else
                   A["nodo"] * A["nube"] * (1 - A["correo" if k == "whatsapp" else "whatsapp"]) for k in A}
    tabla = {f"{v:.3f}": a_sist({**A, "nodo": v}) for v in (0.990, 0.993, 0.995, 0.996, 0.998, 0.999)}
    res["sensibilidad"] = {"a_nodo_minimo": a_nodo_min, "importancia_birnbaum": importancia, "a_sist_segun_a_nodo": tabla}
    txt += ["3. Sensibilidad",
            f"Disponibilidad mínima del nodo para cumplir: {num(META, 3)} / ({num(A['nube'], 4)} * {num(ac, 6)}) "
            f"= {pct(a_nodo_min, 3)}, o sea {num(horas_caida(a_nodo_min))}h de caída del nodo por mes como máximo.",
            "Importancia de cada componente (cuánto sube A_sist por cada punto que sube el componente):"]
    txt += [f"  {k}: {num(v, 6)}" for k, v in importancia.items()]
    txt += ["El nodo y la nube pesan unas 1.000 veces más que cada canal. Mejorar el nodo (energía, WiFi) rinde más que",
            "agregar canales.", "A_sist según la disponibilidad del nodo:"]
    txt += [f"  nodo {num(float(k), 3)}: {pct(v, 3)} {'cumple' if v >= META else 'NO cumple'}" for k, v in tabla.items()]
    txt.append("")

    # 4. Monte Carlo
    base = simular(MTTR_H)
    res["montecarlo"] = {"mttr_h": MTTR_H, **base}
    txt += [f"4. Simulación Monte Carlo de {MESES} meses (semilla {SEMILLA})",
            f"MTTR supuestos: nodo {num(MTTR_H['nodo'], 1)}h, nube {num(MTTR_H['nube'], 1)}h, "
            f"WhatsApp y correo {num(MTTR_H['whatsapp'], 1)}h.",
            f"Disponibilidad media {pct(base['disponibilidad_media'], 3)} (analítico {pct(s, 3)}), "
            f"{num(base['horas_caida_media'])}h de caída media por mes.",
            f"Meses bajo la meta: {num(base['meses_bajo_meta_pct'], 1)}%. Percentil 5: {pct(base['percentil_5'], 3)}. "
            f"Peor mes: {pct(base['peor_mes'], 3)}.",
            "Con la misma disponibilidad media y otro MTTR del nodo (cada fila usa otra semilla):"]
    res["montecarlo_mttr_nodo"] = {}
    for m in (1, 2, 4, 8, 24):
        r = simular({**MTTR_H, "nodo": float(m)}, semilla=SEMILLA + m)
        res["montecarlo_mttr_nodo"][str(m)] = r
        txt.append(f"  MTTR del nodo {m}h: media {pct(r['disponibilidad_media'], 3)}, "
                   f"meses bajo la meta {num(r['meses_bajo_meta_pct'], 1)}%, peor mes {pct(r['peor_mes'], 2)}")
    txt.append("Con MTTR del nodo de 2h y otra disponibilidad del nodo:")
    res["montecarlo_a_nodo"] = {}
    for an in (0.998, 0.999, 0.9995):
        r = simular(MTTR_H, a={**A, "nodo": an})
        res["montecarlo_a_nodo"][str(an)] = r
        txt.append(f"  nodo {num(an, 4)}: media {pct(r['disponibilidad_media'], 3)}, "
                   f"meses bajo la meta {num(r['meses_bajo_meta_pct'], 1)}%")
    txt += ["Conclusión: el promedio cumple la meta, pero entre 5% y 15% de los meses quedan bajo 99,5%.",
            "Una sola falla del nodo de más de 3,6h basta para eso. Con MTTR largo esos meses son menos pero mucho peores.",
            "Reparar rápido no basta: con MTTR de 1h igual hay meses bajo la meta, porque el nodo falla más de una vez.",
            "Para cumplir casi todos los meses hay que subir la disponibilidad del nodo (energía y WiFi del local).",
            "El buffer de 24h y la alarma local no cuentan aquí, porque este modelo mide solo el aviso remoto."]

    with open(os.path.join(AQUI, "resultados_disponibilidad.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(os.path.join(AQUI, "resultados_disponibilidad.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(txt) + "\n")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
