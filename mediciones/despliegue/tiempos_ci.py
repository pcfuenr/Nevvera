"""Tiempos de despliegue reales en el VPS (RNF-P-3, meta <= 15 min), sacados del historial del CI de GitHub.

Cada push a main corre las pruebas y, si pasan, el job `desplegar` envía main al VPS y ejecuta
servidor/despliegue/desplegar.sh (reconstruye y espera a que /api/salud responda). Por cada despliegue se miden:
  - job: lo que dura el job `desplegar` (push al VPS, reconstrucción y espera de /api/salud);
  - total: desde el push a main hasta que el servidor responde con la versión nueva (pruebas incluidas).

Mide despliegues reales, no simulados. La reversa se mide aparte con medir_reversa.sh en el VPS.

Uso (desde la raíz del repo, con gh autenticado):
    python mediciones/despliegue/tiempos_ci.py --limite 60
"""
import argparse
import json
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
META_S = 15 * 60


def gh(*args):
    return json.loads(subprocess.run(["gh", *args], check=True, capture_output=True, text=True,
                                     encoding="utf-8").stdout)


def segundos(desde, hasta):
    f = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00"))
    return (f(hasta) - f(desde)).total_seconds()


def despliegues(limite):
    """Los despliegues que corrieron (exitosos o con reversa), del más nuevo al más viejo."""
    salida = []
    for run in gh("run", "list", "--workflow", "ci.yml", "--branch", "main", "--event", "push",
                  "--limit", str(limite), "--json", "databaseId,createdAt,displayTitle,headSha"):
        jobs = gh("run", "view", str(run["databaseId"]), "--json", "jobs")["jobs"]
        job = next((j for j in jobs if j["name"] == "desplegar"), None)
        if not job or job["conclusion"] not in ("success", "failure") or not job.get("completedAt"):
            continue                              # saltado (sin secrets) o pruebas en rojo: no hubo despliegue
        salida.append({"commit": run["headSha"][:7], "titulo": run["displayTitle"], "push": run["createdAt"],
                       "inicio": job["startedAt"], "fin": job["completedAt"], "resultado": job["conclusion"]})
    return salida


def resumir(lista):
    if not lista:
        raise ValueError("No hay despliegues en el historial")
    job = [segundos(d["inicio"], d["fin"]) for d in lista]
    total = [segundos(d["push"], d["fin"]) for d in lista]
    return {"despliegues": len(lista), "fallidos": sum(d["resultado"] != "success" for d in lista),
            "desde": min(d["push"] for d in lista)[:10], "hasta": max(d["push"] for d in lista)[:10],
            "job_mediana_s": statistics.median(job), "job_max_s": max(job),
            "total_mediana_s": statistics.median(total), "total_max_s": max(total),
            "meta_s": META_S, "cumple": max(total) <= META_S}


def texto(r, lista):
    lineas = [f"Despliegues reales en el VPS desde el CI de GitHub (RNF-P-3, meta <= {META_S // 60} min).",
              f"{r['despliegues']} despliegues entre {r['desde']} y {r['hasta']}, {r['fallidos']} con reversa.",
              "",
              f"Job desplegar (push al VPS, reconstrucción y /api/salud): mediana {r['job_mediana_s']:.0f} s, "
              f"máximo {r['job_max_s']:.0f} s",
              f"Desde el push a main hasta que responde (pruebas incluidas): mediana {r['total_mediana_s'] / 60:.1f} min, "
              f"máximo {r['total_max_s'] / 60:.1f} min",
              f"Resultado: {'CUMPLE' if r['cumple'] else 'NO CUMPLE'} la meta de despliegue.",
              "", "commit   job    total  resultado  título"]
    for d in lista:
        lineas.append(f"{d['commit']}  {segundos(d['inicio'], d['fin']):4.0f} s  {segundos(d['push'], d['fin']) / 60:4.1f} min"
                      f"  {d['resultado']:9}  {d['titulo'][:70]}")
    return "\n".join(lineas) + "\n"


def principal(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limite", type=int, default=60, help="cuántas ejecuciones del CI revisar")
    ap.add_argument("--salida", default=str(CARPETA / "resultados_despliegue"))
    a = ap.parse_args(argv)
    lista = despliegues(a.limite)
    r = resumir(lista)
    Path(a.salida + ".json").write_text(json.dumps({"resumen": r, "despliegues": lista}, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    Path(a.salida + ".txt").write_text(texto(r, lista), encoding="utf-8")
    print(texto(r, lista))
    return 0


if __name__ == "__main__":
    sys.exit(principal())
