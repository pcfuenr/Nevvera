"""Medición de los requisitos de carga del MVP contra un servidor real, a escala de la presentación de E2.

Escala: 30 locales * 4 equipos = 120 nodos. Mide tres cosas:
  A. Ráfaga de reconexión: 120 nodos envían a la vez sus 4h atrasadas (57.600 lecturas).
     Requisito 1: absorber 200 lecturas por segundo o más y vaciar todo en 300s o menos.
  B. Régimen normal: 120 nodos enviando una lectura cada 30s. Se mide la latencia de cada envío.
  C. Latencia de alerta: desde que llega la lectura que completa 15min sobre el límite hasta que la alerta
     y sus avisos quedan guardados. Requisito 2: p95 de 60s o menos.

Dos modos:
  Local (por defecto): levanta uvicorn con 1 proceso en esta máquina, siembra la base y manda las lecturas por
  HTTP sin red entre medio. Mide el software y la base de datos, no internet.
  Remoto (--servidor): mide un servidor ya desplegado, por ejemplo el VPS, a través de internet y de HTTPS.
  Antes hay que sembrar su base con --solo-sembrar (ver docs/despliegue_vps.md). La siembra BORRA esa base.
Los datos de temperatura son sintéticos.

Uso (desde la raíz del repo):
  python mediciones/carga/prueba_carga.py [--db sqlite|postgres] [--url-postgres URL] [--concurrencia 16]
  python mediciones/carga/prueba_carga.py --solo-sembrar --url-postgres URL --si-borrar
  python mediciones/carga/prueba_carga.py --servidor https://nevvera.ejemplo.cl --salida mediciones/carga/resultados_carga_vps
"""
import argparse
import json
import os
import platform
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.abspath(os.path.join(AQUI, "..", "..", "servidor"))   # carpeta del paquete nevvera
sys.path.insert(0, RAIZ)

from sqlalchemy import create_engine, func, select, text             # noqa: E402
from sqlalchemy.orm import Session                                  # noqa: E402

from nevvera.bd import migrar                                       # noqa: E402
from nevvera.modelos import Base, Equipo, Lectura, Local, Membresia, Nodo, Usuario   # noqa: E402
from nevvera.servicio import sha                                   # noqa: E402

PUERTO = 8099
NODOS_POR_LOCAL = 4
NODOS_C = 40
LOCALES = 30
CLAVE_C = "clavec"           # encargado del local C, para leer los avisos de la parte C en el modo remoto

BASE_URL = f"http://127.0.0.1:{PUERTO}"
CONTEXTO_TLS = None


def vaciar(eng):
    if eng.dialect.name == "postgresql":
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA public CASCADE"))
            c.execute(text("CREATE SCHEMA public"))
    else:
        Base.metadata.drop_all(eng)
        with eng.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS alembic_version"))


def persona(db, local_id, nombre, correo, telefono, horario_desde, horario_hasta, clave, ahora):
    u = Usuario(nombre=nombre, correo=correo, telefono=telefono, consent_wa=telefono is not None, key_hash=sha(clave))
    db.add(u)
    db.flush()
    db.add(Membresia(usuario_id=u.id, local_id=local_id, rol="encargado",
                     horario_desde=horario_desde, horario_hasta=horario_hasta, activa=True, desde=ahora))


def sembrar(url):
    """Borra la base y la deja con 30 locales de 4 nodos y un local C de 40 nodos, con tokens conocidos."""
    eng = create_engine(url)
    vaciar(eng)
    migrar(eng)
    ahora = int(time.time())
    with Session(eng) as db:
        n = 0
        for n_local in range(1, LOCALES + 1):
            loc = Local(nombre=f"Local {n_local}")
            db.add(loc)
            db.flush()
            persona(db, loc.id, f"Encargado {n_local}", f"e{n_local}@ejemplo.cl",
                    f"+5690000{n_local:04d}", 8 * 60, 20 * 60, f"clave{n_local}", ahora)
            persona(db, loc.id, f"Encargado B{n_local}", f"b{n_local}@ejemplo.cl",
                    None, 20 * 60, 8 * 60, f"claveb{n_local}", ahora)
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
        persona(db, loc.id, "Encargado C", "c@ejemplo.cl", "+56900009999", 8 * 60, 20 * 60, CLAVE_C, ahora)
        persona(db, loc.id, "Encargado C2", "c2@ejemplo.cl", None, 20 * 60, 8 * 60, "clavec2", ahora)
        for k in range(1, NODOS_C + 1):
            eq = Equipo(local_id=loc.id, nombre=f"Equipo C{k}", tipo="vitrina", limite_c=5.0)
            db.add(eq)
            db.flush()
            db.add(Nodo(equipo_id=eq.id, token_hash=sha(f"tokc{k}")))
        db.commit()
    return eng


def abrir(req, timeout=120):
    return urllib.request.urlopen(req, timeout=timeout, context=CONTEXTO_TLS)


def post(token, lecturas):
    req = urllib.request.Request(f"{BASE_URL}/api/lecturas", data=json.dumps({"lecturas": lecturas}).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    t0 = time.perf_counter()
    r = json.loads(abrir(req).read())
    return time.perf_counter() - t0, r


def get(ruta, clave):
    return json.loads(abrir(urllib.request.Request(f"{BASE_URL}{ruta}", headers={"x-api-key": clave})).read())


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


def esperar_servidor():
    for _ in range(60):
        try:
            abrir(f"{BASE_URL}/api/salud", timeout=5)
            return
        except Exception:
            time.sleep(0.5)
    sys.exit(f"El servidor {BASE_URL} no responde")


def medir(a, nodos, contar_guardadas, contar_avisos):
    ahora = int(time.time()) // 30 * 30
    res = {"fecha": time.strftime("%Y-%m-%d %H:%M"), "base": a.db if not a.servidor else "la del servidor",
           "servidor": a.servidor or "local", "nodos": nodos, "concurrencia": a.concurrencia,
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
    guardadas = contar_guardadas(lat)
    latencias = [duracion for duracion, _ in lat]
    res["A_rafaga"] = {"lecturas_enviadas": total, "lecturas_guardadas": guardadas, "vaciado_s": round(vaciado, 2),
                       "lecturas_por_s": round(total / vaciado), "latencia_envio_p50_s": round(pct(latencias, 50), 3),
                       "latencia_envio_p95_s": round(pct(latencias, 95), 3),
                       "meta": "200 lect/s o más y vaciado de 300s o menos",
                       "cumple": total / vaciado >= 200 and vaciado <= 300 and guardadas == total}

    # B. Régimen normal: 2 rondas de una lectura por nodo, separadas por 30s
    lat_b = []
    for ronda in range(2):
        inicio = time.time()
        ts = int(time.time())          # hora real. La API rechaza lecturas con más de 5min de adelanto
        with ThreadPoolExecutor(a.concurrencia) as ex:
            envios = ex.map(lambda k: post(f"tok{k}", [{"seq": ts // 30, "ts": ts, "temp_c": 3.1}]),
                            range(1, nodos + 1))
            lat_b.extend(duracion for duracion, _ in envios)
        if ronda == 0:
            time.sleep(max(0, 30 - (time.time() - inicio)))
    res["B_regimen_normal"] = {"envios": len(lat_b), "latencia_p50_s": round(pct(lat_b, 50), 4),
                               "latencia_p95_s": round(pct(lat_b, 95), 4), "latencia_max_s": round(max(lat_b), 4)}

    # C. Latencia de alerta de excursión: se dejan 14min sobre el límite y la última lectura completa los 15min.
    #    Usa horas reales que terminan 30s atrás, porque el servidor solo alerta con lecturas de los últimos 5min.
    lat_c, ids = [], []
    base = int(time.time()) // 30 * 30 - 31 * 30
    for k in range(1, NODOS_C + 1):
        post(f"tokc{k}", [{"seq": 10_000_000 + j, "ts": base + j * 30, "temp_c": 7.4} for j in range(28)])   # 13,5min
        t, r = post(f"tokc{k}", [{"seq": 10_000_100 + j, "ts": base + (28 + j) * 30, "temp_c": 7.4} for j in range(3)])
        lat_c.append(t)
        ids += r["alertas_nuevas"]
    res["C_latencia_alerta"] = {"muestras": len(lat_c), "alertas_creadas": len(ids), "avisos_enviados": contar_avisos(ids),
                                "p50_s": round(pct(lat_c, 50), 3), "p95_s": round(pct(lat_c, 95), 3),
                                "max_s": round(max(lat_c), 3), "meta": "p95 de 60s o menos",
                                "cumple": len(ids) == len(lat_c) and pct(lat_c, 95) <= 60}
    return res


def main():
    global BASE_URL, CONTEXTO_TLS
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite", choices=["sqlite", "postgres"])
    ap.add_argument("--url-postgres", default="postgresql+psycopg://postgres:nevvera@127.0.0.1:55432/postgres")
    ap.add_argument("--concurrencia", type=int, default=16)
    ap.add_argument("--salida", default=None)
    ap.add_argument("--servidor", help="URL de un servidor ya desplegado y sembrado, por ejemplo https://nevvera.ejemplo.cl")
    ap.add_argument("--no-verificar-tls", action="store_true",
                    help="acepta certificados no confiables. Solo para probar contra Caddy con tls internal")
    ap.add_argument("--solo-sembrar", action="store_true", help="siembra la base de --url-postgres y termina")
    ap.add_argument("--si-borrar", action="store_true", help="confirma que --solo-sembrar puede borrar esa base")
    a = ap.parse_args()
    nodos = LOCALES * NODOS_POR_LOCAL

    if a.solo_sembrar:
        if not a.si_borrar:
            sys.exit("--solo-sembrar BORRA la base indicada. Agregue --si-borrar para confirmar.")
        sembrar(a.url_postgres).dispose()
        print(f"Base sembrada para la prueba de carga: {LOCALES} locales de {NODOS_POR_LOCAL} nodos y un local C de {NODOS_C} nodos.")
        return

    srv, tmp = None, tempfile.mkdtemp()
    if a.servidor:
        BASE_URL = a.servidor.rstrip("/")
        if a.no_verificar_tls:
            CONTEXTO_TLS = ssl._create_unverified_context()
        esperar_servidor()

        def contar_guardadas(lat):            # lo que el servidor confirma haber guardado en cada respuesta
            return sum(r["aceptadas"] + r["duplicadas"] for _, r in lat)

        def contar_avisos(ids):               # avisos registrados por el servidor para cada alerta nueva
            return sum(len(av["canales"]) for i in ids for av in get(f"/api/alertas/{i}", CLAVE_C)["avisos"])
    else:
        url = a.url_postgres if a.db == "postgres" else f"sqlite:///{tmp}/carga.db"
        eng = sembrar(url)
        env = dict(os.environ, DATABASE_URL=url, NEVVERA_WATCHDOG_S="0", NEVVERA_OUTBOX=f"{tmp}/outbox.jsonl", NEVVERA_DEV="0")
        srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "nevvera.main:app", "--port", str(PUERTO), "--workers", "1",
                                "--log-level", "warning"], cwd=RAIZ, env=env)
        esperar_servidor()

        def contar_guardadas(_):
            with Session(eng) as db:
                return db.scalar(select(func.count()).select_from(Lectura))

        def contar_avisos(_):
            if not os.path.exists(f"{tmp}/outbox.jsonl"):       # sin alertas no hay archivo, el resultado dirá NO cumple
                return 0
            with open(f"{tmp}/outbox.jsonl", encoding="utf-8") as f:
                return sum(1 for _ in f)
    try:
        res = medir(a, nodos, contar_guardadas, contar_avisos)
    finally:
        if srv:
            srv.terminate()
            srv.wait(10)

    salida = a.salida or os.path.join(AQUI, f"resultados_carga_{'vps' if a.servidor else a.db}")
    json.dump(res, open(salida + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    A, B, C = res["A_rafaga"], res["B_regimen_normal"], res["C_latencia_alerta"]
    donde = (f"Servidor {res['servidor']}, cliente en esta máquina, a través de internet y HTTPS." if a.servidor
             else f"Base {a.db}, cliente y servidor en la misma máquina.")
    txt = [f"Medición de carga. {nodos} nodos, {res['fecha']}. Datos sintéticos. {donde}",
           f"Máquina del cliente: {res['maquina']}",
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
