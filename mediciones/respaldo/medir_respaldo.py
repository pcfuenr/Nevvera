"""Mide cuánto tarda respaldar, verificar y restaurar la base con el volumen de la meta de diseño (pendiente A3).

Llena una base PostgreSQL con D días de lecturas de 120 nodos (una cada 30s, 2.880 por nodo y día) generadas en
el servidor con generate_series, y cronometra nevvera.respaldo: crear, verificar y restaurar tras borrar la base.
Los datos son sintéticos; se mide el software y el disco de la máquina, no la red ni un VPS.

ATENCIÓN: borra todo el contenido de la base indicada (DROP SCHEMA public CASCADE). Usar una base de prueba.

Uso (desde la raíz del repo, con pg_dump y pg_restore en el PATH):
    python mediciones/respaldo/medir_respaldo.py --url postgresql+psycopg://usuario@localhost:5432/prueba --dias 30
"""
import argparse
import json
import os
import platform
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "servidor"))

from sqlalchemy import create_engine, text  # noqa: E402

from nevvera import respaldo  # noqa: E402
from nevvera.bd import migrar  # noqa: E402

NODOS = 120
POR_DIA = 2880


def vaciar(engine):
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))


def llenar(engine, dias):
    fin = int(time.time()) // 30 * 30
    inicio = fin - dias * 86400
    with engine.begin() as c:
        c.execute(text("INSERT INTO local (id, nombre) VALUES (1, 'Local de medición')"))
        c.execute(text("INSERT INTO equipo (id, local_id, nombre, tipo, limite_c, tolerancia_min, cusum_desde) "
                       "SELECT g, 1, 'Equipo ' || g, 'vitrina', 5, 15, 0 FROM generate_series(1, :n) g"), {"n": NODOS})
        c.execute(text("INSERT INTO nodo (id, equipo_id, token_hash, activo) "
                       "SELECT g, g, md5(g::text) || md5((g + 1000)::text), true FROM generate_series(1, :n) g"),
                  {"n": NODOS})
        # Lecturas: (nodo, seq = ts / 30, ts, temperatura alrededor de 3,2 °C)
        c.execute(text("INSERT INTO lectura (nodo_id, seq, ts, temp) "
                       "SELECT n, t / 30, t, round((3.2 + 0.3 * sin(t / 13751.0) + random() * 0.3)::numeric, 2) "
                       "FROM generate_series(1, :n) n, generate_series(:i, :f - 30, 30) t"),
                  {"n": NODOS, "i": inicio, "f": fin})
        c.execute(text("ANALYZE"))
        return c.execute(text("SELECT count(*) FROM lectura")).scalar()


def cronometrar(f):
    t = time.perf_counter()
    r = f()
    return r, round(time.perf_counter() - t, 2)


def principal():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--dias", type=int, default=30)
    ap.add_argument("--salida", default=str(Path(__file__).with_name("resultados_respaldo")))
    a = ap.parse_args()
    if not shutil.which("pg_dump"):
        sys.exit("Falta pg_dump en el PATH")

    engine = create_engine(a.url)
    vaciar(engine)
    migrar(engine)
    lecturas, t_llenar = cronometrar(lambda: llenar(engine, a.dias))
    with engine.connect() as c:
        tam_base = c.execute(text("SELECT pg_database_size(current_database())")).scalar()
    engine.dispose()

    clave = secrets.token_bytes(32)
    with tempfile.TemporaryDirectory() as d:
        archivo, t_crear = cronometrar(lambda: respaldo.crear(a.url, clave, d))
        tam_respaldo = archivo.stat().st_size
        _, t_verificar = cronometrar(lambda: respaldo.verificar(archivo, clave))
        engine = create_engine(a.url)
        vaciar(engine)
        engine.dispose()
        _, t_restaurar = cronometrar(lambda: respaldo.restaurar(archivo, clave, a.url))

    engine = create_engine(a.url)
    with engine.connect() as c:
        restauradas = c.execute(text("SELECT count(*) FROM lectura")).scalar()
        version = c.execute(text("SHOW server_version")).scalar()
    engine.dispose()

    mb = lambda b: round(b / 1e6, 1)  # noqa: E731
    miles = lambda n: f"{n:,}".replace(",", ".")  # noqa: E731
    por_dia = lambda s: round(s / a.dias, 3)  # noqa: E731
    r = {
        "datos": "sintéticos", "nodos": NODOS, "dias": a.dias, "lecturas": lecturas,
        "lecturas_restauradas": restauradas, "postgresql": version, "maquina": f"{platform.system()} {platform.machine()}, {os.cpu_count()} núcleos",
        "base_mb": mb(tam_base), "respaldo_cifrado_mb": mb(tam_respaldo),
        "segundos": {"llenar": t_llenar, "crear": t_crear, "verificar": t_verificar, "restaurar": t_restaurar},
        "extrapolado_12_meses_lineal_s": {"crear": round(por_dia(t_crear) * 365), "restaurar": round(por_dia(t_restaurar) * 365)},
    }
    Path(a.salida + ".json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    lineas = [
        f"Respaldo cifrado de la base, {a.dias} días de {NODOS} nodos ({miles(lecturas)} lecturas, datos sintéticos).",
        f"PostgreSQL {version}, {r['maquina']}. Mide software y disco local, no red ni VPS.",
        "",
        f"Tamaño de la base:            {r['base_mb']} MB",
        f"Tamaño del respaldo cifrado:  {r['respaldo_cifrado_mb']} MB (pg_dump custom comprime antes de cifrar)",
        f"Crear respaldo (pg_dump + AES-256-GCM):  {t_crear} s",
        f"Verificar (descifrar todo):              {t_verificar} s",
        f"Restaurar tras borrar la base:           {t_restaurar} s",
        f"Lecturas restauradas: {miles(restauradas)} de {miles(lecturas)} ({'todas' if restauradas == lecturas else 'FALTAN'})",
        "",
        f"Extrapolación lineal a 12 meses (supuesto, no medido): crear ~{r['extrapolado_12_meses_lineal_s']['crear']} s, "
        f"restaurar ~{r['extrapolado_12_meses_lineal_s']['restaurar']} s.",
    ]
    Path(a.salida + ".txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print("\n".join(lineas))


if __name__ == "__main__":
    principal()
