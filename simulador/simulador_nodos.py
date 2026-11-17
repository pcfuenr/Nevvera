"""Simulador de los 4 nodos de un local. Envía lecturas a la API igual que lo haría un ESP32.

DATOS SIMULADOS: no son mediciones de equipos reales.

Pasos: primero una precarga de historia (por defecto 96h, de las que 72h son la línea base del CUSUM)
y después, con --vivo, una lectura cada 30s por nodo hasta cortar con Ctrl+C.

Escenarios:
  normal     todo dentro de lo normal
  deriva     la vitrina de carnes sube 0,05°C por hora desde hace 18h, sin llegar al límite (aviso temprano)
  excursion  la vitrina de carnes lleva 20min sobre el límite
  silencio   el nodo de la vitrina de pescados deja de enviar hace 6min
  corte      todos los nodos pierden internet 4h y envían lo guardado de golpe al reconectar

Ejemplo (desde la raíz del repo): python simulador/simulador_nodos.py --escenario excursion --vivo
Contra un servidor real: --url https://... --tokens-archivo ~/.nevvera_tokens (los 4 tokens separados por coma).
En vivo lee en cada ciclo el archivo de control que escribe control.py, para cambiar un nodo a mano.
Solo usa la biblioteca estándar de Python.
"""
import argparse
import json
import math
import os
import random
import threading
import time
import urllib.request

EQUIPOS = [  # nombre, temperatura normal, límite
    ("Cámara de mantención", 2.8, 5.0), ("Congelador", -18.5, -15.0),
    ("Vitrina de carnes", 3.2, 5.0), ("Vitrina de pescados", 1.8, 5.0)]
PASO = 30
CONTROL_POR_DEFECTO = os.path.expanduser("~/.nevvera_sim_control.json")


def cargar_tokens(ruta):
    """Los 4 tokens reales de los nodos, en el orden de EQUIPOS, separados por coma o salto de línea."""
    with open(os.path.expanduser(ruta), encoding="utf-8") as f:
        partes = [t.strip() for t in f.read().replace("\n", ",").split(",") if t.strip()]
    if len(partes) != len(EQUIPOS):
        raise SystemExit(f"{ruta} debe tener {len(EQUIPOS)} tokens separados por coma, tiene {len(partes)}")
    return {i: t for i, t in enumerate(partes, 1)}


def leer_control(ruta):
    """Lo que control.py dejó para cada nodo: {1: {"temp": 7.5}, 4: {"apagado": True}}. Vacío si no hay o está roto."""
    try:
        with open(ruta, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def aplicar_control(i, ts, temp, control):
    """None si el nodo está apagado a mano; si no, la temperatura a enviar (fijada a mano o la del escenario)."""
    c = control.get(i)
    if not c:
        return temp
    if c.get("apagado"):
        return None
    if "temp" in c:
        return round(c["temp"] + random.Random(ts * 10 + i).gauss(0, 0.1), 2)
    return temp


def temperatura(i, ts, ahora, escenario):
    """Temperatura del equipo i (1 a 4) a la hora ts. Determinista: la misma hora da el mismo valor."""
    nombre, base, limite = EQUIPOS[i - 1]
    r = random.Random(ts * 10 + i)
    # Como el refrigerador de la PoC: el termostato tapa casi todo el ciclo del día y cada hora varía
    # por carga y compresor. Un ciclo de ±0,12 °C sin esa variación daba una deriva falsa cada madrugada.
    carga = random.Random((ts // 3600) * 10 + i).gauss(0, 0.08)
    t = base + 0.03 * math.sin(ts / 86400 * 2 * math.pi) + carga + r.gauss(0, 0.12)
    if (ts // 600) % 14 == i and r.random() < 0.9 and (ts % 600) < 180:    # puerta abierta unos 3min cada ~2h
        t += 1.8 * (1 - (ts % 600) / 180)
    if i == 3 and escenario == "deriva" and ts > ahora - 18 * 3600:
        t += 0.05 * (ts - (ahora - 18 * 3600)) / 3600
    if i == 3 and escenario == "excursion" and ts > ahora - 20 * 60:
        t = 7.4 + r.gauss(0, 0.1)
    return round(t, 2)


def enviar(url, token, lecturas):
    req = urllib.request.Request(url + "/api/lecturas", data=json.dumps({"lecturas": lecturas}).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def lotes(i, desde, hasta, ahora, escenario):
    """El número de secuencia sale de la hora (ts // 30), así un reinicio del simulador no repite números."""
    ts, lote = desde, []
    while ts <= hasta:
        lote.append({"seq": ts // PASO, "ts": ts, "temp_c": temperatura(i, ts, ahora, escenario)})
        ts += PASO
        if len(lote) == 1000:
            yield lote
            lote = []
    if lote:
        yield lote


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--escenario", default="normal", choices=["normal", "deriva", "excursion", "silencio", "corte"])
    p.add_argument("--precarga-horas", type=int, default=96)
    p.add_argument("--vivo", action="store_true", help="sigue enviando una lectura cada 30s")
    p.add_argument("--token-formato", default="nodo-e{i}-demo", help="token de cada nodo, con {i} del 1 al 4")
    p.add_argument("--tokens-archivo", help="archivo con los 4 tokens reales separados por coma (reemplaza --token-formato)")
    p.add_argument("--control", default=CONTROL_POR_DEFECTO, help="archivo que escribe control.py")
    a = p.parse_args()

    ahora = int(time.time()) // PASO * PASO
    inicio = ahora - a.precarga_horas * 3600
    tok = cargar_tokens(a.tokens_archivo) if a.tokens_archivo else {i: a.token_formato.format(i=i) for i in range(1, 5)}
    corte = 4 * 3600 if a.escenario == "corte" else 0
    silencio = 6 * 60 if a.escenario == "silencio" else 0
    print(f"Precarga de {a.precarga_horas}h para 4 nodos, escenario {a.escenario} (datos simulados)")
    for i in range(1, 5):
        fin = ahora - (silencio if (a.escenario == "silencio" and i == 4) else corte)
        n = 0
        for lote in lotes(i, inicio, fin, ahora, a.escenario):
            r = enviar(a.url, tok[i], lote)
            n += r["aceptadas"]
        print(f"  nodo {i}: {n} lecturas aceptadas")
    if a.escenario == "corte":
        print("Corte de internet de 4h simulado. Enviando lo guardado de golpe...")
        t0 = time.perf_counter()
        hilos = []
        for i in range(1, 5):
            def tarea(i=i):
                for lote in lotes(i, ahora - corte + PASO, ahora, ahora, a.escenario):
                    enviar(a.url, tok[i], lote)
            hilos.append(threading.Thread(target=tarea))
            [h.start() for h in hilos[-1:]]
        [h.join() for h in hilos]
        print(f"Vaciado de {4 * (corte // PASO)} lecturas en {time.perf_counter() - t0:.1f}s")
    if a.vivo:
        print(f"En vivo, una lectura cada 30s por nodo. Control manual: {a.control}. Ctrl+C para cortar.", flush=True)
        sig = ahora + PASO
        try:
            while True:
                time.sleep(max(0, sig - time.time()))
                control = leer_control(a.control)
                for i in range(1, 5):
                    if a.escenario == "silencio" and i == 4:
                        continue
                    t = aplicar_control(i, sig, temperatura(i, sig, ahora, a.escenario), control)
                    if t is None:
                        continue
                    try:
                        enviar(a.url, tok[i], [{"seq": sig // PASO, "ts": sig, "temp_c": t}])
                    except Exception as e:      # un corte de red no detiene el simulador, como un nodo real
                        print(f"nodo {i}: no se pudo enviar ({e})", flush=True)
                sig += PASO
        except KeyboardInterrupt:
            print("Fin.")


if __name__ == "__main__":
    main()
