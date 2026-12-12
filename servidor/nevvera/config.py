"""Configuración del MVP de Nevvera. Cada valor se puede cambiar con una variable de entorno.

La alerta de silencio tiene un umbral menor a 5min para dejar margen al vigilante (RNF-D-3).
Escalamiento a los 10min, línea base de 3 días (72 horas), CUSUM con k de 0,5. La deriva usa h de 2,5
y exige que las medias suban al menos 0,01 °C por hora en 24 horas: con h 4,77 solo el 62,7 % de las derivas
simuladas avisaba con 24 h o más, y bajar h sin el filtro de pendiente daba derivas falsas a diario
(ver mediciones/poc1_deteccion).
"""
import os
from dataclasses import dataclass


@dataclass
class Config:
    database_url: str = "sqlite:///nevvera.db"
    canales: str = "simulado"          # simulado escribe en un archivo, real usa SMTP y WhatsApp Cloud API, o una lista: whatsapp,sms
    outbox: str = "outbox.jsonl"
    outbox_max_mb: int = 5             # el archivo simulado se rota al pasar este tamaño (brecha B8)
    outbox_conservar: int = 3          # archivos rotados que se guardan
    outbox_dias: int = 15              # también se rota y se borra por antigüedad: ningún aviso dura más de 30 días
    dev: bool = False                  # habilita las claves demo y las rutas /api/dev
    watchdog_segundos: int = 30        # cada cuánto corre el vigilante, 0 lo desactiva
    silencio_min: int = 4            # tiempo sin contacto antes de alertar
    vigencia_lectura_min: int = 5    # edad máxima de la temperatura para considerarla reciente
    escalamiento_min: int = 10
    recuperacion_min: int = 5          # máximo de tiempo continuo bajo el límite para resolver una excursión (el
                                       # equipo usa su tolerancia si es menor, ver servicio.minutos_recuperacion)
    persistencia_min: int = 15         # aviso único si sigue alta después de registrar la acción
    base_horas: int = 72
    min_lecturas_hora: int = 20        # una hora con menos lecturas no cuenta para CUSUM
    k: float = 0.5
    h: float = 2.5
    pendiente_min: float = 0.01        # °C por hora; la deriva solo se avisa si la temperatura sube a este ritmo
    ventana_pendiente: int = 24        # horas en que se mide esa pendiente
    retencion_dias: int = 365          # las lecturas se borran a los 12 meses, queda la media horaria
    baja_dias: int = 30                # una persona sin acceso a ningún local se seudonimiza a los 30 días (E1 §5.3)
    desfase_max_s: int = 300           # adelanto máximo del reloj del nodo. Más adelanto se rechaza (422)
    ventana_vivo_min: int = 10         # datos más viejos que esto se consideran historial, no alertan
    zona: str = "America/Santiago"
    secret_key_file: str = "data/nevvera.key"
    correo_operador: str = ""          # recibe el aviso de las solicitudes de derechos que atiende la plataforma

    @classmethod
    def desde_entorno(cls):
        c = cls()
        c.database_url = os.getenv("DATABASE_URL", c.database_url)
        c.canales = os.getenv("NEVVERA_CANALES", c.canales)
        c.outbox = os.getenv("NEVVERA_OUTBOX", c.outbox)
        c.outbox_max_mb = max(1, int(os.getenv("NEVVERA_OUTBOX_MAX_MB", c.outbox_max_mb)))
        c.outbox_conservar = max(0, int(os.getenv("NEVVERA_OUTBOX_CONSERVAR", c.outbox_conservar)))
        c.outbox_dias = max(1, int(os.getenv("NEVVERA_OUTBOX_DIAS", c.outbox_dias)))
        c.dev = os.getenv("NEVVERA_DEV", "0") == "1"
        c.secret_key_file = os.getenv("NEVVERA_SECRET_KEY_FILE", c.secret_key_file)
        c.correo_operador = os.getenv("NEVVERA_CORREO_OPERADOR", c.correo_operador)
        c.watchdog_segundos = int(os.getenv("NEVVERA_WATCHDOG_S", c.watchdog_segundos))
        c.silencio_min = max(1, int(os.getenv("NEVVERA_SILENCIO_MIN", c.silencio_min)))
        c.base_horas = int(os.getenv("NEVVERA_BASE_HORAS", c.base_horas))
        c.k = float(os.getenv("NEVVERA_CUSUM_K", c.k))
        c.h = float(os.getenv("NEVVERA_CUSUM_H", c.h))
        c.pendiente_min = float(os.getenv("NEVVERA_DERIVA_PENDIENTE", c.pendiente_min))
        c.recuperacion_min = max(1, int(os.getenv("NEVVERA_RECUPERACION_MIN", c.recuperacion_min)))
        c.persistencia_min = max(1, int(os.getenv("NEVVERA_PERSISTENCIA_MIN", c.persistencia_min)))
        c.retencion_dias = max(1, int(os.getenv("NEVVERA_RETENCION_DIAS", c.retencion_dias)))
        c.baja_dias = max(1, int(os.getenv("NEVVERA_BAJA_DIAS", c.baja_dias)))
        c.desfase_max_s = max(0, int(os.getenv("NEVVERA_DESFASE_S", c.desfase_max_s)))
        return c
