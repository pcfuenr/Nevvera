"""Configuración del MVP de Nevvera. Cada valor se puede cambiar con una variable de entorno.

Los valores por defecto salen de la presentación de E2: silencio de 5min, escalamiento a los 10min,
línea base de 3 días (72 horas), CUSUM con k de 0,5 y h de 4,77.
"""
import os
from dataclasses import dataclass


@dataclass
class Config:
    database_url: str = "sqlite:///nevvera.db"
    canales: str = "simulado"          # simulado escribe en un archivo, real usa SMTP y WhatsApp Cloud API
    outbox: str = "outbox.jsonl"
    dev: bool = False                  # habilita las claves demo y las rutas /api/dev
    watchdog_segundos: int = 30        # cada cuánto corre el vigilante, 0 lo desactiva
    silencio_min: int = 5
    escalamiento_min: int = 10
    base_horas: int = 72
    min_lecturas_hora: int = 20        # una hora con menos lecturas no cuenta para CUSUM
    k: float = 0.5
    h: float = 4.77
    ventana_vivo_min: int = 10         # datos más viejos que esto se consideran historial, no alertan
    zona: str = "America/Santiago"
    turno1_desde: int = 8
    turno1_hasta: int = 20

    @classmethod
    def desde_entorno(cls):
        c = cls()
        c.database_url = os.getenv("DATABASE_URL", c.database_url)
        c.canales = os.getenv("NEVVERA_CANALES", c.canales)
        c.outbox = os.getenv("NEVVERA_OUTBOX", c.outbox)
        c.dev = os.getenv("NEVVERA_DEV", "0") == "1"
        c.watchdog_segundos = int(os.getenv("NEVVERA_WATCHDOG_S", c.watchdog_segundos))
        c.base_horas = int(os.getenv("NEVVERA_BASE_HORAS", c.base_horas))
        return c
