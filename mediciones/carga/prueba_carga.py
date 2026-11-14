"""Medición de los requisitos de carga del MVP contra un servidor real, a escala de la presentación de E2.

Escala: 30 locales * 4 equipos = 120 nodos. Mide tres cosas:
  A. Ráfaga de reconexión: 120 nodos envían a la vez sus 4h atrasadas (57.600 lecturas).
     Requisito 1: absorber 200 lecturas por segundo o más y vaciar todo en 300s o menos.
  B. Régimen normal: 120 nodos enviando una lectura cada 30s. Se mide la latencia de cada envío.
  C. Latencia de alerta: desde que llega la lectura que completa 15min sobre el límite hasta que la alerta
     y sus avisos quedan guardados. Requisito 2: p95 de 60s o menos.

Método: levanta uvicorn con 1 proceso, siembra la base con 120 nodos, y manda las lecturas por HTTP real
desde esta misma máquina (sin red entre medio, así que mide el software y la base de datos, no internet).
Los datos de temperatura son sintéticos.

Uso (desde la raíz del repo): python mediciones/carga/prueba_carga.py [--db sqlite|postgres] [--url-postgres URL] [--concurrencia 16]
"""
import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.abspath(os.path.join(AQUI, "..", "..", "servidor"))   # carpeta del paquete nevvera
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine, func, select                  # noqa: E402
from sqlalchemy.orm import Session                                  # noqa: E402

from nevvera.modelos import Base, Equipo, Lectura, Local, Nodo, Usuario   # noqa: E402
from nevvera.servicio import sha                                   # noqa: E402

PUERTO = 8099
NODOS_POR_LOCAL = 4
NODOS_C = 40
LOCALES = 30


def sembrar(url):
    eng = create_engine(url)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    with Session(eng) as db:
        n = 0
        for l in range(1, LOCALES + 1):
            loc = Local(nombre=f"Local {l}")
            db.add(loc)
            db.flush()
            db.add(Usuario(local_id=loc.id, rol="encargado", nombre=f"Encargado {l}", correo=f"e{l}@ejemplo.cl",
                           telefono=f"+5690000{l:04d}", consent_wa=True, turno=1, key_hash=sha(f"clave{l}")))
            db.add(Usuario(local_id=loc.id, rol="encargado", nombre=f"Encargado B{l}", correo=f"b{l}@ejemplo.cl",
                           telefono=None, consent_wa=False, turno=2, key_hash=sha(f"claveb{l}")))
            for e in range(NODOS_POR_LOCAL):
                n += 1
                eq = Equipo(local_id=loc.id, nombre=f"Equipo {n}", tipo="vitrina", limite_c=5.0)
                db.add(eq)
                db.flush()
                db.add(Nodo(equipo_id=eq.id, token_hash=sha(f"tok{n}")))
        # Local aparte con los 40 nodos de la parte C. Así sus 15min sobre el límite no se cruzan con la ráfaga.
        loc = Local(nombre="Local C")
        db.add(loc)
        db.flush()
        db.add(Usuario(local_id=loc.id, rol="encargado", nombre="Encargado C", correo="c@ejemplo.cl",
                       telefono="+56900009999", consent_wa=True, turno=1, key_hash=sha("clavec")))
        db.add(Usuario(local_id=loc.id, rol="encargado", nombre="Encargado C2", correo="c2@ejemplo.cl",
                       telefono=None, consent_wa=False, turno=2, key_hash=sha("clavec2")))
        for k in range(1, NODOS_C + 1):
            eq = Equipo(local_id=loc.id, nombre=f"Equipo C{k}", tipo="vitrina", limite_c=5.0)
            db.add(eq)
            db.flush()
            db.add(Nodo(equipo_id=eq.id, token_hash=sha(f"tokc{k}")))
        db.commit()
    return eng


def post(token, lecturas):
    req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}/api/lecturas",
                                 data=json.dumps({"lecturas": lecturas}).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    t0 = time.perf_counter()
    r = json.loads(urllib.request.urlopen(req, timeout=120).read())
    return time.perf_counter() - t0, r


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite", choices=["sqlite", "postgres"])
    ap.add_argument("--url-postgres", default="postgresql+psycopg://postgres:nevvera@127.0.0.1:55432/postgres")
    ap.add_argument("--concurrencia", type=int, default=16)
    ap.add_argument("--salida", default=None)
    a = ap.parse_args()

    tmp = tempfile.mkdtemp()
    url = a.url_postgres if a.db == "postgres" else f"sqlite:///{tmp}/carga.db"
    eng = sembrar(url)
    nodos = LOCALES * NODOS_POR_LOCAL
    env = dict(os.environ, DATABASE_URL=url, NEVVERA_WATCHDOG_S="0", NEVVERA_OUTBOX=f"{tmp}/outbox.jsonl", NEVVERA_DEV="0")
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "nevvera.main:app", "--port", str(PUERTO), "--workers", "1",
                            "--log-level", "warning"], cwd=RAIZ, env=env)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PUERTO}/api/salud", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        ahora = int(time.time()) // 30 * 30
        res = {"fecha": time.strftime("%Y-%m-%d %H:%M"), "base": a.db, "nodos": nodos, "concurrencia": a.concurrencia,
               "maquina": f"{platform.processor() or platform.machine()}, {os.cpu_count()} núcleos, Python {platform.python_version()}"}

        # A. Ráfaga de reconexión tras 4h sin internet
        por_nodo = 4 * 3600 // 30
        cargas = [(f"tok{k}", [{"seq": ahora // 30 - por_nodo + j, "ts": ahora - (por_nodo - j) * 30, "temp_c": 3.0 + (j % 7) * 0.01}
                               for j in range(por_nodo)]) for k in range(1, nodos + 1)]
        t0 = time.perf_counter()
        with ThreadPoolExecutor(a.concurrencia) as ex:
            lat = list(ex.map(lambda c: post(*c), cargas))
        vaciado = time.perf_counter() - t0
        total = nodos * por_nodo
        with Session(eng) as db:
            guardadas = db.scalar(select(func.count()).select_from(Lectura))
        res["A_rafaga"] = {"lecturas_enviadas": total, "lecturas_guardadas": guardadas, "vaciado_s": round(vaciado, 2),
                           "lecturas_por_s": round(total / vaciado), "latencia_envio_p50_s": round(pct([l[0] for l in lat], 50), 3),
                           "latencia_envio_p95_s": round(pct([l[0] for l in lat], 95), 3),
                           "meta": "200 lect/s o más y vaciado de 300s o menos",
                           "cumple": total / vaciado >= 200 and vaciado <= 300 and guardadas == total}

        # B. Régimen normal: 2 rondas de una lectura por nodo, separadas por 30s
        lat_b = []
        for ronda in range(2):
            inicio = time.time()
            ts = int(time.time())          # hora real. La API rechaza lecturas con más de 5min de adelanto
            with ThreadPoolExecutor(a.concurrencia) as ex:
                lat_b += [l[0] for l in ex.map(lambda k: post(f"tok{k}", [{"seq": ts // 30, "ts": ts, "temp_c": 3.1}]),
                                              range(1, nodos + 1))]
            if ronda == 0:
                time.sleep(max(0, 30 - (time.time() - inicio)))
        res["B_regimen_normal"] = {"envios": len(lat_b), "latencia_p50_s": round(pct(lat_b, 50), 4),
                                   "latencia_p95_s": round(pct(lat_b, 95), 4), "latencia_max_s": round(max(lat_b), 4)}

        # C. Latencia de alerta de excursión: se dejan 14min sobre el límite y la última lectura completa los 15min.
        #    Usa horas reales que terminan 30s atrás, porque el servidor solo alerta con lecturas de los últimos 5min.
        lat_c = []
        creadas = 0
        base = int(time.time()) // 30 * 30 - 31 * 30
        for k in range(1, NODOS_C + 1):
            post(f"tokc{k}", [{"seq": 10_000_000 + j, "ts": base + j * 30, "temp_c": 7.4} for j in range(28)])   # 13,5min
            t, r = post(f"tokc{k}", [{"seq": 10_000_100 + j, "ts": base + (28 + j) * 30, "temp_c": 7.4} for j in range(3)])
            lat_c.append(t)
            creadas += len(r["alertas_nuevas"])
        avisos = 0
        if os.path.exists(f"{tmp}/outbox.jsonl"):           # sin alertas no hay archivo, el resultado dirá NO cumple
            with open(f"{tmp}/outbox.jsonl", encoding="utf-8") as f:
                avisos = sum(1 for _ in f)
        res["C_latencia_alerta"] = {"muestras": len(lat_c), "alertas_creadas": creadas, "avisos_enviados": avisos,
                                    "p50_s": round(pct(lat_c, 50), 3), "p95_s": round(pct(lat_c, 95), 3),
                                    "max_s": round(max(lat_c), 3), "meta": "p95 de 60s o menos",
                                    "cumple": creadas == len(lat_c) and pct(lat_c, 95) <= 60}
    finally:
        srv.terminate()
        srv.wait(10)

    salida = a.salida or os.path.join(AQUI, f"resultados_carga_{a.db}")
    json.dump(res, open(salida + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    A, B, C = res["A_rafaga"], res["B_regimen_normal"], res["C_latencia_alerta"]
    txt = [f"Medición de carga. Base {a.db}, {nodos} nodos, {res['fecha']}. Datos sintéticos, cliente y servidor en la misma máquina.",
           f"Máquina: {res['maquina']}",
           f"A. Ráfaga de {A['lecturas_enviadas']} lecturas: vaciado en {A['vaciado_s']}s, {A['lecturas_por_s']} lecturas por segundo, "
           f"guardadas {A['lecturas_guardadas']}. Latencia por envío p50 {A['latencia_envio_p50_s']}s y p95 {A['latencia_envio_p95_s']}s. "
           f"Meta {A['meta']}: {'cumple' if A['cumple'] else 'NO cumple'}.",
           f"B. Régimen normal: {B['envios']} envíos, latencia p50 {B['latencia_p50_s']}s, p95 {B['latencia_p95_s']}s, máxima {B['latencia_max_s']}s.",
           f"C. Alerta de excursión, {C['muestras']} muestras: alertas creadas {C['alertas_creadas']}, avisos {C['avisos_enviados']}. "
           f"Latencia p50 {C['p50_s']}s, p95 {C['p95_s']}s, máxima {C['max_s']}s. Meta {C['meta']}: {'cumple' if C['cumple'] else 'NO cumple'}."]
    open(salida + ".txt", "w", encoding="utf-8").write("\n".join(txt) + "\n")
    print("\n".join(txt))


if __name__ == "__main__":
    main()
