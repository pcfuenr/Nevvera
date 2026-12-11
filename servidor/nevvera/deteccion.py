"""Detección estadística, sin base de datos ni librerías externas.

CUSUM sobre medias horarias, como en la lámina 7 de E2:
    z(t) = (media(t) - mu0) / sigma0
    S(t) = max(0, S(t-1) + z(t) - k)      alerta si S(t) > h
mu0 y sigma0 salen de las primeras horas de cada equipo (línea base de 3 días).
Con pendiente_min, la alarma exige además que las medias de las últimas horas suban al menos ese ritmo:
una deriva real sube de forma sostenida y el ruido no (ver mediciones/poc1_deteccion).
"""
import math


def cusum_serie(medias, base_n, k=0.5, h=4.77, desde=0, pendiente_min=None, ventana_pendiente=24):
    """medias: lista de medias horarias en orden cronológico.

    Devuelve None si aún no hay línea base completa. Si no, un dict con mu, sd, la lista S alineada
    con medias (0 en la línea base y antes de `desde`), alarma (S final sobre h) y primera (índice
    de la primera hora con S sobre h, o None). Con pendiente_min (°C por hora), alarma y primera
    exigen también que la pendiente de las últimas `ventana_pendiente` medias sea al menos esa.
    """
    if len(medias) <= base_n:
        return None
    base = medias[:base_n]
    mu = sum(base) / base_n
    sd = math.sqrt(sum((x - mu) ** 2 for x in base) / (base_n - 1)) if base_n > 1 else 0.0
    sd = max(sd, 0.05)
    s = 0.0
    serie = [0.0] * len(medias)
    primera = None
    def sube(i):
        if pendiente_min is None:
            return True
        if i + 1 < ventana_pendiente:
            return False
        p = pendiente(medias[i + 1 - ventana_pendiente:i + 1], ventana_pendiente)
        return p is not None and p >= pendiente_min

    for i in range(max(base_n, desde), len(medias)):
        z = (medias[i] - mu) / sd
        s = max(0.0, s + z - k)
        serie[i] = s
        if primera is None and s > h and sube(i):
            primera = i
    return {"mu": mu, "sd": sd, "S": serie, "alarma": serie[-1] > h and sube(len(medias) - 1),
            "primera": primera, "k": k, "h": h}


def ventana_deriva(serie_s, minimo=3, maximo=48):
    """Horas desde que empezó la deriva según el CUSUM: desde la última hora en que S valía 0.

    Es la estimación clásica del punto de cambio. Medir el ritmo solo en esas horas evita mezclarlo
    con las horas planas de antes, que lo harían parecer más lento de lo que es.
    """
    i = len(serie_s) - 1
    while i >= 0 and serie_s[i] > 0:
        i -= 1
    return max(minimo, min(len(serie_s) - 1 - i, maximo))


def pendiente(medias, ventana=12):
    """°C por hora de las últimas horas (regresión lineal). None si hay menos de 3 horas."""
    y = medias[-ventana:]
    n = len(y)
    if n < 3:
        return None
    xm = (n - 1) / 2
    ym = sum(y) / n
    sxx = sum((i - xm) ** 2 for i in range(n))
    return sum((i - xm) * (v - ym) for i, v in enumerate(y)) / sxx


def horas_al_limite(medias, limite, ventana=12):
    """Horas que faltan para llegar al límite si la tendencia sigue igual (regresión lineal de las últimas horas)."""
    pend = pendiente(medias, ventana)
    if pend is None or pend <= 0.001:
        return None
    return max(1.0, (limite - medias[-1]) / pend)


def duracion_excursion(lecturas_recientes, limite):
    """lecturas_recientes: lista de (ts, temp) de la más nueva a la más vieja.

    Devuelve cuántos segundos lleva la temperatura sobre el límite sin bajar de él, 0 si la última
    lectura está dentro del rango.
    """
    if not lecturas_recientes or lecturas_recientes[0][1] <= limite:
        return 0
    fin = lecturas_recientes[0][0]
    inicio = fin
    for ts, temp in lecturas_recientes:
        if temp <= limite:
            break
        inicio = ts
    return fin - inicio
