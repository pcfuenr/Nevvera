# Nevvera

Monitoreo de la cadena de frío para pymes de alimentos: los nodos ESP32 envían la temperatura, el servidor detecta excursiones, deriva (CUSUM) y silencio, avisa por WhatsApp y correo, y el encargado confirma desde una PWA. Todo queda en una bitácora encadenada con SHA-256.

Proyecto Informático 2026-2, DIICC UdeC, grupo G10.

## Estructura

| Carpeta | Contenido |
|---|---|
| `servidor/` | API FastAPI + PostgreSQL, motor CUSUM, vigilante, alertas, PWA (`nevvera/static`) y pruebas (`tests/`). Incluye `Dockerfile` y `docker-compose.yml`. |
| `firmware/` | Firmware del nodo ESP32 + DS18B20 (buffer circular de 24 h y alarma local) y sus pruebas en el PC. |
| `simulador/` | Simulador de los nodos de un local (escenarios normal, deriva, excursión, silencio y corte). Datos simulados. |
| `mediciones/carga/` | Prueba de carga a escala de 120 nodos y sus resultados (requisitos 1 y 2). |
| `mediciones/poc1_deteccion/` | PoC-1: generador físico de un refrigerador y evaluación del CUSUM (recall, anticipación, falsas alarmas). |
| `mediciones/confiabilidad/` | Modelo de disponibilidad serie-paralelo de la cadena de aviso (requisito 4), con sensibilidad y simulación Monte Carlo. Valores supuestos. |
| `docs/defectos.md` | Registro de defectos corregidos y pendientes abiertos. |

## Cómo correrlo

```bash
# Servidor + PostgreSQL
cd servidor && docker compose up --build        # http://localhost:8000 y HTTPS en https://localhost:8443

# Verificar que un reporte CSV no fue alterado (sale con código 0 si es íntegro)
cd servidor && python -m nevvera.verificar_reporte nevvera_reporte.csv

# Pruebas del servidor (con cobertura)
cd servidor && pip install -r requirements-dev.txt && pytest --cov=nevvera

# Las mismas pruebas en PostgreSQL
NEVVERA_TEST_DB=postgresql+psycopg://usuario:clave@localhost:5432/base pytest --cov=nevvera

# Simulador (desde la raíz del repo, con el servidor arriba)
python simulador/simulador_nodos.py --escenario excursion --vivo

# Prueba de carga (desde la raíz del repo)
python mediciones/carga/prueba_carga.py --db sqlite

# Modelo de disponibilidad (desde la raíz del repo, solo biblioteca estándar)
python mediciones/confiabilidad/modelo_disponibilidad.py

# Pruebas del firmware en el PC
cd firmware/test && g++ -std=c++17 -Wall -o test_firmware test_firmware.cpp && ./test_firmware
```

Las pruebas del servidor (SQLite y PostgreSQL) y del firmware corren solas en GitHub Actions con cada push (`.github/workflows/ci.yml`).
