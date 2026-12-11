"""Medición de latencia de alertas hasta el teléfono (T-P5, requisito 2: p95 <= 60 s).

Dispara 20 alertas contra un servidor local (sin tocar el VPS) usando el canal SMS configurado en el
entorno (pasarela Android de T-P1 o Vonage) y mide el tiempo desde la lectura hasta la recepción en el
celular (con Enter como cronómetro o ingresando la hora HH:MM:SS del teléfono).

Uso (desde la raíz del repo):
  python mediciones/latencia_telefono/medir_latencia_telefono.py --telefono +56912345678
  python mediciones/latencia_telefono/medir_latencia_telefono.py --telefono +56912345678 --modo hora
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

CARPETA = Path(__file__).resolve().parent
SERVIDOR = CARPETA.parents[1] / "servidor"
if str(SERVIDOR) not in sys.path:
    sys.path.insert(0, str(SERVIDOR))

from sqlalchemy import create_engine                                                # noqa: E402
from sqlalchemy.orm import Session                                                  # noqa: E402

from nevvera.bd import migrar                                                       # noqa: E402
from nevvera.modelos import Consentimiento, Equipo, Local, Membresia, Nodo, Usuario # noqa: E402
from nevvera.servicio import sha                                                    # noqa: E402

META_S = 60.0
REF_SERVIDOR_P95_S = 0.161
CLAVE = "clave-medicion-latencia"
HORA_RE = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})(?:[.,](\d{1,6}))?$")


def pct(valores, p):
    if not valores:
        return None
    v = sorted(valores)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sembrar_local(url, telefono, muestras):
    """Base SQLite temporal con encargados en ambos turnos y `muestras` equipos independientes."""
    tel = "+" + "".join(c for c in telefono if c.isdigit())
    if not re.fullmatch(r"\+569\d{8}", tel):
        raise ValueError("Teléfono inválido. Use +56912345678")
    eng = create_engine(url)
    migrar(eng)
    ahora = int(time.time())
    with Session(eng) as db:
        loc = Local(nombre="Local medición latencia")
        db.add(loc)
        db.flush()
        for etiqueta, h_desde, h_hasta, clave in (("T1", 8 * 60, 20 * 60, CLAVE), ("T2", 20 * 60, 8 * 60, CLAVE + "-t2")):
            u = Usuario(nombre=f"Encargado {etiqueta}", correo=f"med{etiqueta.lower()}@ejemplo.cl", telefono=tel,
                        consent_wa=True, consent_sms=True, key_hash=sha(clave),
                        privacidad_aceptada_ts=ahora, privacidad_version="1.0")
            db.add(u)
            db.flush()
            db.add(Membresia(usuario_id=u.id, local_id=loc.id, rol="encargado",
                             horario_desde=h_desde, horario_hasta=h_hasta, activa=True, desde=ahora))
            db.add_all([Consentimiento(usuario_id=u.id, canal=c, otorgado=True, ts=ahora) for c in ("sms", "whatsapp")])
        for k in range(1, muestras + 1):
            eq = Equipo(local_id=loc.id, nombre=f"Equipo {k}", tipo="vitrina", limite_c=5.0, tolerancia_min=15)
            db.add(eq)
            db.flush()
            db.add(Nodo(equipo_id=eq.id, token_hash=sha(f"tok-lat-{k}")))
        db.commit()
    return eng


def parsear_recepcion(entrada, ts_envio, elapsed_s=None):
    """Interpreta Enter (cronómetro), segundos (4.2), hora del celular (HH:MM:SS) o 'fallo'."""
    raw = (entrada or "").strip()
    if not raw:
        if elapsed_s is None:
            raise ValueError("Ingrese HH:MM:SS, segundos o 'fallo'")
        return round(max(0.0, float(elapsed_s)), 3), "cronometro"
    if raw.lower() in ("fallo", "f", "no", "error"):
        return None, "fallo"
    if m := HORA_RE.match(raw):
        hh, mm, ss, frac = int(m[1]), int(m[2]), int(m[3]), m[4] or "0"
        if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
            raise ValueError("Hora fuera de rango (HH:MM:SS)")
        dt_env = datetime.fromtimestamp(ts_envio)
        diff = (dt_env.replace(hour=hh, minute=mm, second=ss, microsecond=int(frac.ljust(6, "0")[:6])) - dt_env).total_seconds()
        if diff < -43200:                                   # cruce de medianoche
            diff += 86400
        elif -1.0 <= diff < 0.0:                            # reloj del celular truncado al segundo
            diff = 0.0
        if diff < 0:
            raise ValueError("La hora es anterior al envío")
        return round(diff, 3), "hora_celular"
    try:
        seg = float(raw.replace(",", "."))
    except ValueError as e:
        raise ValueError("Use Enter, segundos (4.5), HH:MM:SS o 'fallo'") from e
    if seg < 0:
        raise ValueError("Los segundos no pueden ser negativos")
    return round(seg, 3), "manual_s"


def http_json(url, data=None, headers=None, timeout=30):
    cuerpo = json.dumps(data).encode() if data is not None else None
    cab = {**({"Content-Type": "application/json"} if cuerpo is not None else {}), **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(url, data=cuerpo, headers=cab), timeout=timeout) as r:
        return json.loads(r.read())


def esperar_servidor(base_url, timeout_s=30.0):
    limite = time.monotonic() + timeout_s
    while time.monotonic() < limite:
        try:
            http_json(f"{base_url}/api/salud", timeout=3)
            return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"El servidor {base_url} no respondió")


def esperar_notificacion(base_url, alerta_id, canal, t0, timeout_s=35.0):
    esperado = "whatsapp" if canal == "simulado" else canal
    limite = time.monotonic() + timeout_s
    while time.monotonic() < limite:
        for av in http_json(f"{base_url}/api/alertas/{alerta_id}", headers={"x-api-key": CLAVE}, timeout=5).get("avisos", []):
            if av.get("tipo") == "inicial" and (esperado in av["canales"] or esperado in av["fallidos"]):
                return round(time.perf_counter() - t0, 3), ("ok" if esperado in av["canales"] else "error")
        time.sleep(0.05)
    return round(time.perf_counter() - t0, 3), "timeout"


def medir_contra_servidor(base_url, muestras=20, canal="sms", modo="cronometro", pausa_s=3.0,
                          entrada_fn=input, imprimir=print):
    """Envía `muestras` alertas de excursión una a una y mide API, servidor y entrega al celular."""
    salida = []
    for k in range(1, muestras + 1):
        base = int(time.time()) // 30 * 30 - 31 * 30
        hdr = {"Authorization": f"Bearer tok-lat-{k}"}
        http_json(f"{base_url}/api/lecturas",
                  {"lecturas": [{"seq": 1000 * k + j, "ts": base + j * 30, "temp_c": 7.4} for j in range(28)]}, hdr)
        cierre = [{"seq": 1000 * k + 28 + j, "ts": base + (28 + j) * 30, "temp_c": 7.4} for j in range(3)]
        ts_envio, t0 = time.time(), time.perf_counter()
        resp = http_json(f"{base_url}/api/lecturas", {"lecturas": cierre}, hdr)
        lat_api = round(time.perf_counter() - t0, 4)
        aid = resp["alertas_nuevas"][0]
        lat_srv, est = esperar_notificacion(base_url, aid, canal, t0)
        hora_env = datetime.fromtimestamp(ts_envio).strftime("%H:%M:%S.%f")[:-3]

        if modo == "servidor":
            lat_tel, fuente = (lat_srv, "servidor") if est == "ok" else (None, "fallo")
        else:
            aviso = (f"[{k}/{muestras}] Alerta #{aid} enviada {hora_env} (srv: {est} {lat_srv:.3f}s). "
                     + ("Enter al llegar, segundos, HH:MM:SS o 'fallo': " if modo == "cronometro"
                        else "Hora HH:MM:SS en el celular, segundos o 'fallo': "))
            while True:
                try:
                    lat_tel, fuente = parsear_recepcion(entrada_fn(aviso), ts_envio,
                                                        time.perf_counter() - t0 if modo == "cronometro" else None)
                    break
                except ValueError as e:
                    imprimir(f"  {e}")

        salida.append({"n": k, "alerta_id": aid, "hora_envio": hora_env, "latencia_api_s": lat_api,
                       "latencia_servidor_s": lat_srv, "estado_servidor": est,
                       "latencia_telefono_s": lat_tel, "entregada": lat_tel is not None, "fuente": fuente})
        if k < muestras and pausa_s > 0:
            time.sleep(pausa_s)
    return salida


def resumir(muestras, canal="sms", modo="cronometro"):
    if not muestras:
        raise ValueError("No hay muestras para resumir")
    api = [m["latencia_api_s"] for m in muestras]
    srv = [m["latencia_servidor_s"] for m in muestras]
    tel = [m["latencia_telefono_s"] for m in muestras if m["latencia_telefono_s"] is not None]
    fallidas = len(muestras) - len(tel)
    p95 = round(pct(tel, 95), 3) if tel else None
    return {"canal": canal, "modo": modo, "muestras": len(muestras), "entregadas": len(tel), "fallidas": fallidas,
            "api_p50_s": round(pct(api, 50), 4), "api_p95_s": round(pct(api, 95), 4),
            "servidor_p50_s": round(pct(srv, 50), 3), "servidor_p95_s": round(pct(srv, 95), 3),
            "telefono_p50_s": round(pct(tel, 50), 3) if tel else None, "telefono_p95_s": p95,
            "telefono_max_s": round(max(tel), 3) if tel else None,
            "referencia_servidor_p95_s": REF_SERVIDOR_P95_S, "meta_s": META_S,
            "cumple": fallidas == 0 and p95 is not None and p95 <= META_S}


def texto(r, muestras, generado=None):
    generado = generado or datetime.now().strftime("%d/%m/%Y %H:%M")

    def fmt_s(v):
        return f"{v:.3f} s" if v is not None else "sin entregas"
    lineas = [
        f"Latencia de alertas hasta el teléfono (T-P5, meta p95 <= {int(r['meta_s'])} s). Generado el {generado}.",
        f"Canal: {r['canal']} | Modo: {r['modo']} | Muestras: {r['muestras']} (ok: {r['entregadas']}, fallos: {r['fallidas']}).",
        f"Referencia solo servidor: p95 {r['referencia_servidor_p95_s']:.3f} s.",
        f"API: p50 {r['api_p50_s']:.4f} s, p95 {r['api_p95_s']:.4f} s | Servidor: p50 {r['servidor_p50_s']:.3f} s, p95 {r['servidor_p95_s']:.3f} s",
        f"Teléfono: p50 {fmt_s(r['telefono_p50_s'])}, p95 {fmt_s(r['telefono_p95_s'])}, máx {fmt_s(r['telefono_max_s'])}",
        f"Resultado: {'CUMPLE' if r['cumple'] else 'NO CUMPLE'} la meta de {int(r['meta_s'])} s.",
        "", " n  alerta  hora_envio    api_s    srv_s  srv   tel_s    fuente",
    ]
    for m in muestras:
        tel = f"{m['latencia_telefono_s']:6.3f}" if m["latencia_telefono_s"] is not None else " FALLO"
        lineas.append(f"{m['n']:2d}  {m['alerta_id']:6d}  {m['hora_envio']:12s}  {m['latencia_api_s']:6.4f}  "
                      f"{m['latencia_servidor_s']:6.3f}  {m['estado_servidor']:5s} {tel}  {m['fuente']}")
    return "\n".join(lineas) + "\n"


def principal(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--telefono", required=True, help="Destino en formato +569XXXXXXXX")
    ap.add_argument("--muestras", type=int, default=20)
    ap.add_argument("--canal", default="sms", choices=["sms", "whatsapp", "simulado"])
    ap.add_argument("--modo", default="cronometro", choices=["cronometro", "hora", "servidor"])
    ap.add_argument("--pausa", type=float, default=3.0)
    ap.add_argument("--puerto", type=int, default=0)
    ap.add_argument("--salida", default=str(CARPETA / "resultados_latencia_telefono"))
    a = ap.parse_args(argv)

    puerto, tmp = a.puerto or puerto_libre(), tempfile.mkdtemp(prefix="nevvera_lat_")
    db_url = f"sqlite:///{Path(tmp) / 'latencia.db'}"
    sembrar_local(db_url, a.telefono, a.muestras).dispose()
    env = dict(os.environ, DATABASE_URL=db_url, NEVVERA_CANALES=a.canal, NEVVERA_DEV="0",
               NEVVERA_WATCHDOG_S="0", NEVVERA_OUTBOX=str(Path(tmp) / "outbox.jsonl"),
               NEVVERA_SECRET_KEY_FILE=str(Path(tmp) / "nevvera.key"))
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "nevvera.main:app", "--host", "127.0.0.1",
                            "--port", str(puerto), "--workers", "1", "--log-level", "warning"],
                           cwd=str(SERVIDOR), env=env)
    try:
        esperar_servidor(f"http://127.0.0.1:{puerto}")
        muestras = medir_contra_servidor(f"http://127.0.0.1:{puerto}", a.muestras, a.canal, a.modo, a.pausa)
    finally:
        srv.terminate()
        srv.wait(timeout=10)

    res = resumir(muestras, a.canal, a.modo)
    res["fecha"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    Path(a.salida + ".json").write_text(json.dumps({"resumen": res, "muestras": muestras}, ensure_ascii=False, indent=2), encoding="utf-8")
    informe = texto(res, muestras)
    Path(a.salida + ".txt").write_text(informe, encoding="utf-8")
    print("\n" + informe)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
