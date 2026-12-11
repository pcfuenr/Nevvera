# Nevvera

Monitoreo de la cadena de frío para pymes de alimentos: los nodos ESP32 envían la temperatura, el servidor detecta excursiones, deriva (CUSUM) y silencio, avisa por WhatsApp y correo, y el encargado confirma desde una PWA. Todo queda en una bitácora encadenada con SHA-256.

Proyecto Informático 2026-2, DIICC UdeC, grupo G10.

## Estructura

| Carpeta | Contenido |
|---|---|
| `servidor/` | API FastAPI + PostgreSQL, motor CUSUM, vigilante, alertas, PWA (`nevvera/static`) y pruebas (`tests/`). Incluye `Dockerfile` y `docker-compose.yml`. |
| `firmware/` | Firmware del nodo ESP32 + DS18B20 (buffer circular de 24 h y alarma local) y sus pruebas en el PC. |
| `pruebas_panel/` | Prueba del panel en el navegador (Playwright): el encargado recibe una alerta y registra la acción. |
| `simulador/` | Simulador de los nodos de un local (escenarios normal, deriva, excursión, silencio y corte). Datos simulados. |
| `mediciones/carga/` | Prueba de carga a escala de 120 nodos y sus resultados (requisitos 1 y 2). |
| `mediciones/poc1_deteccion/` | PoC-1: generador físico de un refrigerador y evaluación del CUSUM (recall, anticipación, falsas alarmas). |
| `mediciones/confiabilidad/` | Modelo de disponibilidad serie-paralelo de la cadena de aviso (requisito 4), con sensibilidad y simulación Monte Carlo. Valores supuestos. |
| `mediciones/respaldo/` | Tiempo de respaldo y restauración cifrados con 30 días de 120 nodos. Datos sintéticos. |
| `mediciones/usabilidad/` | Prueba con 3 a 5 usuarios de RNF-U-2 (confirmar una alerta en 90 s): protocolo, script que dispara la alerta, planilla y resumen. Mientras tanto, una estimación KLM y un recorrido experto (`evaluacion.md`), que no reemplazan a la prueba. |
| `mediciones/despliegue/` | Tiempos de despliegue reales del CI en el VPS y medición de la reversa (RNF-P-3). |
| `docs/defectos.md` | Registro de defectos corregidos y pendientes abiertos. |
| `docs/migraciones.md` | Migraciones de la base con Alembic y cómo agregar una. |
| `docs/respaldos.md` | Respaldos cifrados: puesta en marcha, restauración y simulacro. |
| `docs/despliegue_vps.md` | Despliegue en un VPS con HTTPS real (`docker-compose.produccion.yml`) y medición de carga remota. |
| `docs/cumplimiento_ley_21719.md` | Inventario de datos personales, matriz de roles, derechos de los titulares y brechas. |

## Cómo correrlo

```bash
# Servidor + PostgreSQL
cd servidor && docker compose up --build        # http://localhost:8000 y HTTPS en https://localhost:8443

# Respaldo cifrado diario (requiere la clave, ver docs/respaldos.md)
cd servidor && python -m nevvera.respaldo clave secretos/respaldo.key && docker compose --profile respaldo up -d --build

# Verificar que un reporte CSV no fue alterado (sale con código 0 si es íntegro). Fuera de línea solo revisa que el
# código calce con el contenido; la verificación completa es POST /api/reporte/verificar, que además lo compara con
# los reportes que emitió el servidor.
cd servidor && python -m nevvera.verificar_reporte nevvera_reporte.csv

# Pruebas del servidor (con cobertura)
cd servidor && pip install -r requirements-dev.txt && pytest --cov=nevvera

# Las mismas pruebas en PostgreSQL
NEVVERA_TEST_DB=postgresql+psycopg://usuario:clave@localhost:5432/base pytest --cov=nevvera

# Pruebas del panel en Chromium (ver pruebas_panel/README.md)
cd pruebas_panel && pip install -r requirements.txt && python -m playwright install chromium && python -m pytest -q

# Simulador (desde la raíz del repo, con el servidor arriba). Ver la sección Simulación
python simulador/simulador_nodos.py --escenario excursion --vivo

# Prueba de carga (desde la raíz del repo). Contra un servidor desplegado: --servidor https://dominio
python mediciones/carga/prueba_carga.py --db sqlite

# Medición de respaldo y restauración (borra la base indicada, usar una de prueba)
python mediciones/respaldo/medir_respaldo.py --url postgresql+psycopg://usuario@localhost:5432/prueba --dias 30

# Modelo de disponibilidad (desde la raíz del repo, solo biblioteca estándar)
python mediciones/confiabilidad/modelo_disponibilidad.py

# Pruebas del firmware en el PC
cd firmware/test && g++ -std=c++17 -Wall -o test_firmware test_firmware.cpp && ./test_firmware
```

Las pruebas del servidor (SQLite y PostgreSQL) y del firmware corren solas en GitHub Actions con cada push (`.github/workflows/ci.yml`).

## Simulación

Como todavía no hay sensores reales instalados, un **simulador hace de los 4 nodos** del local (cámara, congelador, vitrina de carnes y vitrina de pescados). Manda una temperatura cada 30 segundos al servidor, igual que lo haría un ESP32. Los datos son inventados: hay que decirlo al mostrarlos.

### Cambiar los valores mientras corre

Con el simulador corriendo en vivo, desde la raíz del repo:

```bash
python3 simulador/control.py carnes 7.5      # la vitrina de carnes sube a 7,5 °C
python3 simulador/control.py pescados apagar # la vitrina de pescados deja de enviar
python3 simulador/control.py todo normal     # todo vuelve a la normalidad
```

El panel lo muestra en menos de 30 segundos. Los nombres son `camara`, `congelador`, `carnes` y `pescados`.

### Antes de la demo

La alerta de temperatura aparece cuando el equipo lleva su **tolerancia** sobre el límite: 15 minutos por defecto y 5 como mínimo. No se alcanza a ver en vivo, así que conviene subir la temperatura unos minutos antes de mostrar la demo (con la tolerancia en 5 minutos desde *Local*) y llegar con la alerta ya creada. Al terminar: `python3 simulador/control.py todo normal` y la tolerancia de vuelta a 15.
