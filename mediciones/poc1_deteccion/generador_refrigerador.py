"""Generador fisico simple de un refrigerador para la PoC-1. Datos simulados, no son mediciones.

Simulación física simple de un refrigerador con termostato (histéresis), aperturas de puerta, reposición de
mercadería y tres fallas (corte de energía, puerta abierta, degradación lenta del compresor).
Detectores: umbral con persistencia (regla simple) y CUSUM sobre el nivel de temperatura.
Tambien trae un CUSUM sobre el ciclo de trabajo del compresor (se descarto en las pruebas).
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

DT = 0.5                     # minutos por muestra (30 s)
K = 1.0 / (8 * 60)           # fuga térmica, constante de tiempo 8 h con carga
C0 = 0.25                    # °C/min de enfriamiento del compresor encendido
T_LO, T_HI = 1.5, 4.0        # histéresis del termostato
SIG = 0.15                   # ruido del sensor (°C)
THR = 5.0                    # límite de refrigeración (RSA: 0-5 °C)
BASE_DAYS = 3                # días de aprendizaje por equipo
H_LEVEL = [4, 6, 8, 10, 12]
H_DUTY = [3, 4, 5, 6, 8]
P_LIST = [15, 30, 60]


def simulate(days, rng, fault=None, fstart=None, dur=None, rate=None):
    n = int(days * 1440 / DT)
    t = np.arange(n) * DT
    f = np.ones(n)
    for d in range(days):
        for _ in range(rng.poisson(12)):                         # aperturas breves de puerta
            a = d * 1440 + rng.uniform(8 * 60, 20 * 60)
            b = a + rng.uniform(20, 90) / 60.0
            i0, i1 = int(a / DT), int(b / DT) + 1
            f[i0:i1] = np.maximum(f[i0:i1], 20.0)
        for _ in range(rng.poisson(0.5)):                        # reposición de mercadería (puerta abierta 5-15 min)
            a = d * 1440 + rng.uniform(8 * 60, 20 * 60)
            b = a + rng.uniform(5, 15)
            i0, i1 = int(a / DT), int(b / DT) + 1
            f[i0:i1] = np.maximum(f[i0:i1], 6.0)
    tamb = 20 + 3 * np.sin(2 * np.pi * ((t / 60) - 15) / 24)
    c = np.full(n, C0)
    allowed = np.ones(n, bool)
    if fault == "outage":
        i0 = int(fstart / DT)
        allowed[i0:i0 + int(dur / DT)] = False
    elif fault == "door":
        i0 = int(fstart / DT)
        i1 = i0 + int(dur / DT)
        f[i0:i1] = np.maximum(f[i0:i1], 20.0)
    elif fault == "degrade":
        since = np.maximum(0.0, (t - fstart) / 1440)
        c = C0 * np.clip(1 - rate * since, 0.2, 1.0)
    T = np.empty(n)
    T[0] = rng.uniform(T_LO, T_HI)
    u = 0
    for i in range(1, n):
        Ti = T[i - 1]
        if allowed[i]:
            if u == 0 and Ti >= T_HI:
                u = 1
            elif u == 1 and Ti <= T_LO:
                u = 0
        else:
            u = 0
        T[i] = Ti + DT * (K * f[i] * (tamb[i] - Ti) - c[i] * u)
    y = T + rng.normal(0, SIG, n)
    return T, y


def persistence(y, P, start=0, refr_min=120):
    need = int(round(P / DT))
    refr = int(refr_min / DT)
    cnt, i, out, n = 0, start, [], len(y)
    while i < n:
        cnt = cnt + 1 if y[i] > THR else 0
        if cnt >= need:
            out.append(i * DT)
            cnt = 0
            i += refr
            continue
        i += 1
    return out


def cusum(z, h, unit_min, start=0, k=0.5, refr=12):
    S, j, out, n = 0.0, start, [], len(z)
    while j < n:
        S = max(0.0, S + z[j] - k)
        if S > h:
            out.append((j + 1) * unit_min)
            S = 0.0
            j += refr
            continue
        j += 1
    return out


def features(y):
    m = y[:len(y) // 20 * 20].reshape(-1, 20).mean(1)           # bloques de 10 min
    z = (m - m[:BASE_DAYS * 144].mean()) / m[:BASE_DAYS * 144].std()
    sl = np.diff(m) / 10.0                                       # °C/min
    flag = (sl < -0.06).astype(float)                            # "enfriando" ≈ compresor encendido
    w = flag[:len(flag) // 18 * 18].reshape(-1, 18).mean(1)      # ventanas de 3 h
    mu, sd = w[:BASE_DAYS * 8].mean(), max(w[:BASE_DAYS * 8].std(), 0.03)
    zd = (w - mu) / sd
    return z, zd


def all_alarms(y, start_min):
    z, zd = features(y)
    res = {}
    s_blk = int(start_min / 10)
    s_win = int(start_min / 180)
    for P in P_LIST:
        res[f"P{P}"] = persistence(y, P, start=int(start_min / DT))
    for h in H_LEVEL:
        res[f"CL{h}"] = cusum(z, h, 10, start=s_blk)
    for h in H_DUTY:
        res[f"CD{h}"] = cusum(zd, h, 180, start=s_win)
    return res


def one_seed(seed):
    rng = np.random.default_rng(1000 + seed)
    out = {}
    # 1) falsas alarmas: 14 días sin falla, se cuentan las alarmas después del aprendizaje
    _, y = simulate(14, rng)
    al = all_alarms(y, BASE_DAYS * 1440)
    out["fa_week"] = {k: len(v) / (14 - BASE_DAYS) * 7 for k, v in al.items()}
    # 2) corte de energía (2-5 h)
    fs = BASE_DAYS * 1440 + rng.uniform(0, 1440)
    dur = rng.uniform(120, 300)
    T, y = simulate(5, rng, "outage", fs, dur)
    al = all_alarms(y, BASE_DAYS * 1440)
    out["outage"] = {k: next((a - fs for a in v if a >= fs), None) for k, v in al.items()}
    out["outage_dur"] = dur
    i5 = np.argmax(T[int(fs / DT):] > THR)
    out["outage_cross5"] = i5 * DT if T[int(fs / DT):].max() > THR else None
    # 3) puerta abierta 15-45 min en horario comercial
    fs = BASE_DAYS * 1440 + rng.uniform(10 * 60, 17 * 60)
    dur = rng.uniform(15, 45)
    T, y = simulate(5, rng, "door", fs, dur)
    al = all_alarms(y, BASE_DAYS * 1440)
    out["door"] = {k: next((a - fs for a in v if a >= fs), None) for k, v in al.items()}
    # 4) degradación del compresor: pierde 15 % de capacidad por día desde el día 3
    fs = BASE_DAYS * 1440
    T, y = simulate(BASE_DAYS + 9, rng, "degrade", fs, rate=0.15)
    al = all_alarms(y, BASE_DAYS * 1440)
    out["degrade"] = {k: next(((a - fs) / 1440 for a in v if a >= fs), None) for k, v in al.items()}
    hr = int(60 / DT)                                            # media móvil de 1 h de la temperatura real
    mm = np.convolve(T, np.ones(hr) / hr, mode="valid")
    idx = np.argmax(mm[int(fs / DT):] > THR) if mm[int(fs / DT):].max() > THR else None
    out["degrade_loss"] = None if idx is None else idx * DT / 1440
    return out


if __name__ == "__main__":
    n = int(sys.argv[1])
    with ProcessPoolExecutor(max_workers=int(sys.argv[2])) as ex:
        res = list(ex.map(one_seed, range(n)))
    json.dump(res, open(sys.argv[3], "w"))
    print("listo", len(res))
