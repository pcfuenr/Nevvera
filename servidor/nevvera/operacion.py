"""Resumen de ingesta por local, para el proceso único de Nevvera."""
from collections import defaultdict, deque
from dataclasses import dataclass
from threading import Lock
from time import monotonic

VENTANA_S = 60


@dataclass
class _Segundo:
    ts: int
    lecturas: int = 0
    lotes_exitosos: int = 0
    latencia_ms: float = 0
    errores: int = 0


class MetricasIngesta:
    def __init__(self):
        self._locales = defaultdict(lambda: deque(maxlen=VENTANA_S))
        self._lock = Lock()

    def registrar(self, local_id, codigo, lecturas_aceptadas, duracion_ms):
        with self._lock:
            ts = int(monotonic())
            segundos = self._locales[local_id]
            if not segundos or segundos[-1].ts != ts:
                segundos.append(_Segundo(ts))
            actual = segundos[-1]
            if codigo >= 400:
                actual.errores += 1
            else:
                actual.lecturas += lecturas_aceptadas
                actual.lotes_exitosos += 1
                actual.latencia_ms += duracion_ms

    def resumen(self, local_id):
        with self._lock:
            desde = int(monotonic()) - VENTANA_S + 1
            activos = [s for s in self._locales.get(local_id, ()) if s.ts >= desde]
            lecturas = sum(s.lecturas for s in activos)
            lotes = sum(s.lotes_exitosos for s in activos)
            latencia = sum(s.latencia_ms for s in activos)
            errores = sum(s.errores for s in activos)
        return {
            "local_id": local_id,
            "ventana_s": VENTANA_S,
            "lecturas_por_s": round(lecturas / VENTANA_S, 2),
            "latencia_media_ms": round(latencia / lotes, 2) if lotes else None,
            "errores": errores,
        }
