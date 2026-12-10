"""Tiempos de despliegue reales en el VPS (RNF-P-3, meta <= 15 min), sacados del historial del CI de GitHub.

Cada push a main corre las pruebas y, si pasan, el job `desplegar` envía main al VPS y ejecuta
servidor/despliegue/desplegar.sh (reconstruye y espera a que /api/salud responda). Por cada despliegue se miden:
  - job: lo que dura el job `desplegar` (push al VPS, reconstrucción y espera de /api/salud);
  - total: desde el push a main hasta que el servidor responde con la versión nueva (pruebas incluidas).
    Si el run se reintentó, el job es del último intento y se cuenta desde que partió ese intento, no desde el push.

Mide despliegues reales, no simulados. La reversa se mide aparte con medir_reversa.sh en el VPS.

Uso (desde la raíz del repo, con gh autenticado):
    python mediciones/despliegue/tiempos_ci.py --limite 60
"""
import argparse
import json
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
META_S = 15 * 60


def gh(*args, intentos=3):
    for i in range(intentos):                     # la API de GitHub a veces falla sola: se reintenta
        r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
        if r.returncode == 0:
            return json.loads(r.stdout)
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"gh {' '.join(args)}: {r.stderr.strip()}")


def segundos(desde, hasta):
    inicio = datetime.fromisoformat(desde.replace("Z", "+00:00"))
    fin = datetime.fromisoformat(hasta.replace("Z", "+00:00"))
    return (fin - inicio).total_seconds()


def despliegues(limite):
    """Los despliegues que corrieron (exitosos o fallidos), del más nuevo al más viejo."""
    salida = []
    for run in gh("run", "list", "--workflow", "ci.yml", "--branch", "main", "--event", "push",
                  "--limit", str(limite), "--json", "databaseId,startedAt,attempt,displayTitle,headSha"):
        jobs = gh("run", "view", str(run["databaseId"]), "--json", "jobs")["jobs"]
        job = next((j for j in jobs if j["name"] == "desplegar"), None)
        if job and desplego(job):
            salida.append({"commit": run["headSha"][:7], "titulo": run["displayTitle"], "push": run["startedAt"],
                           "intento": run["attempt"], "inicio": job["startedAt"], "fin": job["completedAt"],
                           "resultado": job["conclusion"]})
    return salida


def desplego(job):
    """Si el job llegó a desplegar. Sin secrets el job termina en success pero el paso Desplegar queda skipped;
    con las pruebas en rojo el job ni corre."""
    paso = next((p for p in job.get("steps", []) if p["name"] == "Desplegar"), None)
    return bool(paso and paso["conclusion"] in ("success", "failure") and job.get("completedAt"))


def resumir(lista):
    if not lista:
        raise ValueError("No hay despliegues en el historial")
    job = [segundos(d["inicio"], d["fin"]) for d in lista]
    total = [segundos(d["push"], d["fin"]) for d in lista]
    return {"despliegues": len(lista), "fallidos": sum(d["resultado"] != "success" for d in lista),
            "reintentos": sum(d.get("intento", 1) > 1 for d in lista),
            "desde": min(d["push"] for d in lista)[:10], "hasta": max(d["push"] for d in lista)[:10],
            "job_mediana_s": statistics.median(job), "job_max_s": max(job),
            "total_mediana_s": statistics.median(total), "total_max_s": max(total),
            "meta_s": META_S, "cumple": max(total) <= META_S}


def texto(r, lista, generado=None):
    generado = generado or datetime.now().strftime("%d/%m/%Y %H:%M")
    lineas = [f"Despliegues reales en el VPS desde el CI de GitHub (RNF-P-3, meta <= {META_S // 60} min). "
              f"Generado el {generado}.",
              f"{r['despliegues']} despliegues entre {r['desde']} y {r['hasta']}, {r['fallidos']} fallidos "
              f"(el job terminó en error: push, ssh o reversa) y {r['reintentos']} con reintento del CI (se cuenta "
              "desde que partió el reintento).",
              "",
              f"Job desplegar (push al VPS, reconstrucción y /api/salud): mediana {r['job_mediana_s']:.0f} s, "
              f"máximo {r['job_max_s']:.0f} s",
              f"Desde el push a main hasta que responde (pruebas incluidas): mediana {r['total_mediana_s'] / 60:.1f} min, "
              f"máximo {r['total_max_s'] / 60:.1f} min",
              f"Resultado: {'CUMPLE' if r['cumple'] else 'NO CUMPLE'} la meta de despliegue.",
              "", "commit   job    total     intento  resultado  título"]
    for d in lista:
        lineas.append(f"{d['commit']}  {segundos(d['inicio'], d['fin']):4.0f} s  {segundos(d['push'], d['fin']) / 60:4.1f} min"
                      f"  {d.get('intento', 1):7}  {d['resultado']:9}  {d['titulo'][:70]}")
    return "\n".join(lineas) + "\n"


def principal(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limite", type=int, default=60, help="cuántas ejecuciones del CI revisar")
    ap.add_argument("--salida", default=str(CARPETA / "resultados_despliegue"))
    a = ap.parse_args(argv)
    lista = despliegues(a.limite)
    r = resumir(lista)
    r["generado"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    Path(a.salida + ".json").write_text(json.dumps({"resumen": r, "despliegues": lista}, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    informe = texto(r, lista)
    Path(a.salida + ".txt").write_text(informe, encoding="utf-8")
    print(informe)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
