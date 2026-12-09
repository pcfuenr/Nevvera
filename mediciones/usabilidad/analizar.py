"""Resume la prueba con usuarios (RNF-U-2: una persona confirma una alerta en 90 s o menos).

Lee resultados.csv (una fila por participante, ver protocolo.md) y escribe resultados_usabilidad.txt y .json.
La meta se cumple si TODAS las personas confirman en 90 s o menos, sin ayuda. Quien no termina o necesita
ayuda cuenta como un caso que no cumple.

Uso (desde la raíz del repo):
    python mediciones/usabilidad/analizar.py [--csv mediciones/usabilidad/resultados.csv]
"""
import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
META_S = 90
COLUMNAS = ["participante", "fecha", "perfil", "dispositivo", "t_cronometro_s", "t_conf_s_servidor", "completo",
            "ayuda", "errores", "comentarios"]


def si(valor):
    return valor.strip().lower() in ("si", "sí", "s", "1", "true")


def numero(valor):
    valor = valor.strip().replace(",", ".")
    return float(valor) if valor else None


def leer(ruta):
    with open(ruta, encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        faltan = [c for c in COLUMNAS if c not in (lector.fieldnames or [])]
        if faltan:
            raise ValueError(f"Faltan columnas en {ruta}: {', '.join(faltan)}")
        filas = [fila for fila in lector if fila["participante"].strip()]
    for fila in filas:
        if numero(fila["t_cronometro_s"]) is None and si(fila["completo"]):
            raise ValueError(f"{fila['participante']}: falta el tiempo del cronómetro")
    return filas


def resumir(filas):
    casos = []
    for f in filas:
        t = numero(f["t_cronometro_s"])
        completo, ayuda = si(f["completo"]), si(f["ayuda"])
        casos.append({"participante": f["participante"].strip(), "perfil": f["perfil"].strip(), "t_s": t,
                      "t_conf_s_servidor": numero(f["t_conf_s_servidor"]), "completo": completo, "ayuda": ayuda,
                      "errores": int(numero(f["errores"]) or 0), "cumple": completo and not ayuda and t is not None and t <= META_S})
    tiempos = [c["t_s"] for c in casos if c["completo"] and c["t_s"] is not None]
    return {
        "meta_s": META_S, "participantes": len(casos), "completaron": sum(c["completo"] for c in casos),
        "cumplen": sum(c["cumple"] for c in casos), "con_ayuda": sum(c["ayuda"] for c in casos),
        "errores_total": sum(c["errores"] for c in casos),
        "t_mediana_s": statistics.median(tiempos) if tiempos else None,
        "t_media_s": round(statistics.mean(tiempos), 1) if tiempos else None,
        "t_min_s": min(tiempos) if tiempos else None, "t_max_s": max(tiempos) if tiempos else None,
        "muestra_suficiente": len(casos) >= 3,
        "cumple_rnf_u_2": len(casos) >= 3 and all(c["cumple"] for c in casos),
        "casos": casos}


def fmt(x):
    return "-" if x is None else (f"{x:.0f}" if float(x).is_integer() else f"{x:.1f}").replace(".", ",")


def texto(r):
    lineas = [f"Prueba con usuarios, RNF-U-2: confirmar una alerta en {r['meta_s']} s o menos", "",
              f"Participantes: {r['participantes']}. Completaron: {r['completaron']}. Con ayuda: {r['con_ayuda']}. "
              f"En {r['meta_s']} s o menos y sin ayuda: {r['cumplen']}.",
              f"Tiempo (cronómetro, quienes completaron): mediana {fmt(r['t_mediana_s'])} s, media {fmt(r['t_media_s'])} s, "
              f"mínimo {fmt(r['t_min_s'])} s, máximo {fmt(r['t_max_s'])} s. Errores en total: {r['errores_total']}.", ""]
    for c in r["casos"]:
        lineas.append(f"  {c['participante']} ({c['perfil'] or 'sin perfil'}): {fmt(c['t_s'])} s, servidor {fmt(c['t_conf_s_servidor'])} s, "
                      f"{'completó' if c['completo'] else 'no completó'}{', con ayuda' if c['ayuda'] else ''}, "
                      f"{c['errores']} errores -> {'cumple' if c['cumple'] else 'NO cumple'}")
    lineas.append("")
    if not r["muestra_suficiente"]:
        lineas.append("Resultado: muestra insuficiente (se necesitan al menos 3 personas).")
    else:
        lineas.append(f"Resultado: {'CUMPLE' if r['cumple_rnf_u_2'] else 'NO CUMPLE'} RNF-U-2.")
    return "\n".join(lineas) + "\n"


def principal(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--csv", default=str(AQUI / "resultados.csv"))
    p.add_argument("--salida", default=str(AQUI / "resultados_usabilidad"))
    args = p.parse_args(argv)
    try:
        r = resumir(leer(args.csv))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if not r["participantes"]:
        print(f"{args.csv} no tiene participantes todavía", file=sys.stderr)
        return 1
    t = texto(r)
    Path(args.salida + ".txt").write_text(t, encoding="utf-8")
    Path(args.salida + ".json").write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(t, end="")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
