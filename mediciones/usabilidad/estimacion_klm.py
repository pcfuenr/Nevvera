"""Estimación del tiempo para confirmar una alerta con el modelo KLM (RNF-U-2: 90 s o menos).

ESTIMACIÓN POR MODELO, NO ES UNA PRUEBA CON USUARIOS. El Keystroke-Level Model (Card, Moran y Newell, 1980) suma
el tiempo de cada operación elemental que exige la interfaz: prepararse mentalmente (M), apuntar con el dedo (P),
tocar (T), leer (L) y esperar al sistema (R). Sirve para comparar diseños y anticipar si la meta es alcanzable; no
captura confusiones, errores ni el contexto de un local con clientes. Los parámetros están abajo y se pueden cambiar.

El flujo sale de servidor/nevvera/static/app.js: el cronómetro parte cuando la alerta se ve en Inicio y termina al
tocar "Registrar acción" (el t_conf_s del servidor mide desde que se abre la alerta).

Uso (desde la raíz del repo):
    python mediciones/usabilidad/estimacion_klm.py
Escribe resultados_klm.txt y resultados_klm.json en esta carpeta.
"""
import json
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
META_S = 90

# Parámetros clásicos del KLM (Card, Moran y Newell, 1980), con el toque como la pulsación de un botón
M = 1.35            # preparación mental antes de decidir
P = 1.1             # llevar el dedo al objetivo
T = 0.2             # tocar
R = 0.5             # respuesta del servidor por pantalla, supuesto para una red móvil
PALABRAS_MIN = {"lectura rápida": 200, "lectura lenta": 120}

# Pasos del flujo: (pantalla, toque, palabras que lee quien lo usa por primera vez, espera al servidor)
FLUJO = [
    ("Inicio", "Atender alerta", 25, True),                      # banner: título, explicación, equipo y botón
    ("Detalle de la alerta", "Confirmar recepción", 45, True),   # estado, aviso enviado, plazo de escalamiento
    ("Detalle de la alerta", "Registrar acción correctiva", 0, True),
    ("Paso 1 de 3", "Elegir la causa", 20, False),               # pregunta y 6 causas
    ("Paso 2 de 3", "Elegir una acción", 25, False),             # pregunta, aclaración y 6 acciones
    ("Paso 2 de 3", "Siguiente", 0, False),                      # sigue a la acción sin decidir de nuevo: sin M
    ("Paso 3 de 3", "Registrar acción", 35, True),               # resumen, nota opcional y aviso de privacidad
]
SIN_M = {"Siguiente"}


def estimar(primera_vez, palabras_min=200, errores=0):
    """Segundos estimados. primera_vez duplica la preparación mental y suma la lectura de cada pantalla.
    Cada error es un toque equivocado más volver atrás (2 toques con su preparación)."""
    m = M * (2 if primera_vez else 1)
    detalle = []
    for pantalla, toque, palabras, espera in FLUJO:
        t = (0 if toque in SIN_M else m) + P + T + (palabras * 60 / palabras_min if primera_vez else 0) + (R if espera else 0)
        detalle.append({"pantalla": pantalla, "toque": toque, "s": round(t, 2)})
    for i in range(errores):
        detalle.append({"pantalla": "Error", "toque": f"toque equivocado y Atrás ({i + 1})", "s": round(2 * (m + P + T), 2)})
    return round(sum(d["s"] for d in detalle), 1), detalle


ESCENARIOS = [
    ("Usuario habitual (conoce el panel)", dict(primera_vez=False)),
    ("Primera vez, lectura rápida", dict(primera_vez=True, palabras_min=PALABRAS_MIN["lectura rápida"])),
    ("Primera vez, lectura lenta", dict(primera_vez=True, palabras_min=PALABRAS_MIN["lectura lenta"])),
    ("Primera vez, lectura lenta y 2 errores", dict(primera_vez=True, palabras_min=PALABRAS_MIN["lectura lenta"], errores=2)),
]


def calcular():
    filas = []
    for nombre, kw in ESCENARIOS:
        total, detalle = estimar(**kw)
        filas.append({"escenario": nombre, "s": total, "cumple": total <= META_S, "detalle": detalle})
    return {"meta_s": META_S, "toques": len(FLUJO), "parametros": {"M": M, "P": P, "T": T, "R": R},
            "escenarios": filas, "nota": "Estimación por modelo KLM, no es una prueba con usuarios."}


def texto(r):
    def fmt(x):
        return f"{x:.1f}".replace(".", ",")
    lineas = ["Estimación KLM del tiempo para confirmar una alerta (RNF-U-2, meta 90 s)",
              "ESTIMACIÓN POR MODELO, NO ES UNA PRUEBA CON USUARIOS.", "",
              f"Flujo de {r['toques']} toques: " + " > ".join(t for _, t, _, _ in FLUJO) + ".",
              "Parámetros: " + ", ".join(f"{k} {v:g} s".replace(".", ",") for k, v in r["parametros"].items()) + ".", ""]
    for e in r["escenarios"]:
        lineas.append(f"  {e['escenario']}: {fmt(e['s'])} s -> {'dentro' if e['cumple'] else 'FUERA'} de la meta")
    peor = max(r["escenarios"], key=lambda e: e["s"])
    lineas += ["", f"El peor escenario modelado da {fmt(peor['s'])} s, con {fmt(META_S - peor['s'])} s de margen."
               if peor["cumple"] else f"El peor escenario modelado da {fmt(peor['s'])} s y supera la meta.",
               "Falta confirmarlo con personas reales siguiendo protocolo.md."]
    return "\n".join(lineas) + "\n"


def principal(salida=str(AQUI / "resultados_klm")):
    r = calcular()
    t = texto(r)
    Path(salida + ".txt").write_text(t, encoding="utf-8")
    Path(salida + ".json").write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(t, end="")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
