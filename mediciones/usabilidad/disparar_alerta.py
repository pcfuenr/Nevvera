"""Dispara una alerta de excursión para la prueba con usuarios (RNF-U-2) y lee después cuánto tardó la confirmación.

DATOS SIMULADOS: los cuatro nodos los envía este script, no hay sensores. Requiere un servidor en modo demostración
(NEVVERA_DEV=1, como el docker-compose.yml local), porque usa las claves demo de los nodos y del encargado.

Uso (desde la raíz del repo, ver protocolo.md):
    python mediciones/usabilidad/disparar_alerta.py disparar [--url http://localhost:8000]
        Llena la última hora de los 4 equipos con temperaturas normales, salvo la vitrina de carnes, que lleva
        16 min a 7 °C: la alerta aparece en el panel en menos de 5 s. Luego sigue enviando lecturas cada 30 s
        (la vitrina sigue alta) para que no salten alertas de "sin datos". Ctrl+C para terminar.
    python mediciones/usabilidad/disparar_alerta.py resultado [--url http://localhost:8000]
        Muestra la última alerta: cuándo se abrió, cuándo se confirmó y el t_conf_s que midió el servidor.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

EQUIPO_ALERTA = 3                       # vitrina de carnes, límite 5 °C
NORMAL = {1: 3.2, 2: -20.0, 3: 3.4, 4: 2.8}
ALTA = 7.0
MINUTOS_ALTA = 16                       # la tolerancia por defecto es 15 min
CLAVE_ENCARGADO = "encargado1-demo"


def llamar(url, ruta, cuerpo=None, cabeceras=None):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(url.rstrip("/") + ruta, data=datos, method="POST" if datos else "GET",
                                 headers={"Content-Type": "application/json", **(cabeceras or {})})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def temperatura(nodo, ts, desde_alta):
    return ALTA if nodo == EQUIPO_ALERTA and ts >= desde_alta else NORMAL[nodo]


def lote(nodo, desde, hasta, desde_alta):
    """Lecturas cada 30 s. El seq es la hora, así una segunda ejecución no choca con las lecturas ya guardadas."""
    return [{"seq": ts, "ts": ts, "temp_c": temperatura(nodo, ts, desde_alta)} for ts in range(desde, hasta + 1, 30)]


def enviar(llamada, nodo, lecturas):
    if not lecturas:
        return []
    r = llamada("/api/lecturas", {"lecturas": lecturas}, {"Authorization": f"Bearer nodo-e{nodo}-demo"})
    return r.get("alertas_nuevas", [])


def disparar(llamada, ahora):
    """Carga la última hora de los 4 nodos. Devuelve las alertas nuevas y la hora desde la que la vitrina está alta."""
    if not llamada("/api/salud", None, None).get("demo"):
        raise ValueError("La prueba solo se ejecuta contra un servidor en modo demostración")
    ahora -= ahora % 30
    desde_alta = ahora - MINUTOS_ALTA * 60
    nuevas = []
    for nodo in NORMAL:
        nuevas += enviar(llamada, nodo, lote(nodo, ahora - 3600, ahora, desde_alta))
    return nuevas, desde_alta


def mantener(llamada, ultimo, ahora, desde_alta):
    """Envía las lecturas que faltan desde la última hasta ahora. Devuelve la hora de la última enviada."""
    ahora -= ahora % 30
    for nodo in NORMAL:
        enviar(llamada, nodo, lote(nodo, ultimo + 30, ahora, desde_alta))
    return max(ultimo, ahora)


def ultima_alerta(llamada):
    alertas = llamada("/api/alertas", None, {"x-api-key": CLAVE_ENCARGADO})
    return next((a for a in alertas if a["equipo_id"] == EQUIPO_ALERTA and a["tipo"] == "excursion"), None)


def hora(ts):
    return time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "-"


def principal(argv=None):
    p = argparse.ArgumentParser(description="Alerta para la prueba con usuarios (RNF-U-2)")
    p.add_argument("accion", choices=["disparar", "resultado"])
    p.add_argument("--url", default="http://localhost:8000")
    args = p.parse_args(argv)

    def llamada(ruta, cuerpo, cabeceras):
        return llamar(args.url, ruta, cuerpo, cabeceras)

    try:
        if args.accion == "resultado":
            a = ultima_alerta(llamada)
            if not a:
                print("No hay alertas")
                return 1
            print(f"Alerta {a['id']} ({a['equipo']}): creada {hora(a['creada'])}, abierta {hora(a['t_apertura'])}, "
                  f"confirmada {hora(a['confirmada_ts'])}, t_conf_s={a['t_conf_s'] if a['t_conf_s'] is not None else '-'}")
            return 0
        nuevas, desde_alta = disparar(llamada, int(time.time()))
        if not nuevas:
            print("No se creó una alerta nueva. ¿El servidor está en modo demostración y con la base vacía?")
            return 1
        print(f"Alerta {nuevas[0]} creada a las {hora(time.time())}. Aparece en el panel en menos de 5 s.")
        print("Sigo enviando lecturas cada 30 s. Ctrl+C para terminar.", flush=True)
        ultimo = int(time.time())
        ultimo -= ultimo % 30
        while True:
            time.sleep(30)
            ultimo = mantener(llamada, ultimo, int(time.time()), desde_alta)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    except urllib.error.URLError as e:
        print(f"No se pudo conectar con {args.url}: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(principal())
