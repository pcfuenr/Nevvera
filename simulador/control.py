"""Cambia a mano lo que envía simulador_nodos.py mientras corre en vivo (lo aplica en su siguiente ciclo de 30s).

DATOS SIMULADOS: sirve para demostraciones, no reemplaza a un nodo real.

Uso (desde la raíz del repo):
  python3 simulador/control.py vitrina-carnes 7.5    la vitrina de carnes marca ~7,5 °C
  python3 simulador/control.py pescados apagar       el nodo deja de enviar: "sin datos" a los 5 min
  python3 simulador/control.py vitrina-carnes normal vuelve al escenario del simulador
  python3 simulador/control.py todo normal           quita todos los cambios
  python3 simulador/control.py estado                muestra lo fijado

Nodos: camara, congelador, carnes (vitrina-carnes), pescados (vitrina-pescados), todo.
"""
import argparse
import json
import os

from simulador_nodos import CONTROL_POR_DEFECTO, EQUIPOS

NODOS = {"camara": 1, "camara-mantencion": 1, "congelador": 2, "carnes": 3, "vitrina-carnes": 3,
         "pescados": 4, "vitrina-pescados": 4}


def actualizar(control, nodo, accion):
    """Devuelve el control nuevo. accion: una temperatura en °C, "apagar" o "normal"."""
    nuevo = dict(control)
    if nodo == "todo":
        if accion != "normal":
            raise ValueError('Con "todo" solo se puede usar "normal"')
        return {}
    if nodo not in NODOS:
        raise ValueError(f"Nodo desconocido: {nodo}. Use uno de: {', '.join(NODOS)} o todo")
    clave = str(NODOS[nodo])
    if accion == "normal":
        nuevo.pop(clave, None)
    elif accion == "apagar":
        nuevo[clave] = {"apagado": True}
    else:
        try:
            temp = float(accion.replace(",", "."))
        except ValueError:
            raise ValueError(f'Acción no válida: {accion}. Use una temperatura, "apagar" o "normal"') from None
        if not -55 < temp < 125:
            raise ValueError("La sonda DS18B20 mide entre -55 y 125 °C")
        nuevo[clave] = {"temp": temp}
    return nuevo


def leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def guardar(ruta, control):
    """Escribe en un archivo temporal y lo reemplaza, así el simulador nunca lee un archivo a medias."""
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(control, f)
    os.replace(tmp, ruta)


def describir(control):
    if not control:
        return "Sin cambios manuales: todos los nodos siguen el escenario del simulador."
    lineas = []
    for clave, c in sorted(control.items()):
        nombre = EQUIPOS[int(clave) - 1][0]
        lineas.append(f"{nombre}: " + ("apagado" if c.get("apagado") else f"{c['temp']} °C"))
    return "\n".join(lineas)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("nodo")
    p.add_argument("accion", nargs="?")
    p.add_argument("--archivo", default=CONTROL_POR_DEFECTO)
    a = p.parse_args()
    control = leer(a.archivo)
    if a.nodo != "estado":
        if not a.accion:
            p.error("Falta la acción: una temperatura, apagar o normal")
        try:
            control = actualizar(control, a.nodo, a.accion)
        except ValueError as e:
            p.error(str(e))
        guardar(a.archivo, control)
    print(describir(control))


if __name__ == "__main__":
    main()
