# Nevvera

Sistema de monitoreo continuo de la cadena de frío con alerta temprana para comercios de alimentos. Los nodos ESP32 envían lecturas de temperatura cada 30 segundos, el servidor detecta excursiones sobre el límite, derivas lentas (CUSUM con filtro de pendiente) y cortes de comunicación, notifica por WhatsApp, SMS y correo con escalamiento según horario por persona, y permite confirmar y registrar acciones desde una aplicación web móvil (PWA). Todos los eventos quedan registrados en una bitácora encadenada con SHA-256 y son exportables en reportes CSV verificables.

## Funcionalidades principales

- **Ingesta resiliente:** API REST autenticada por nodo con idempotencia `(nodo, seq)` y buffer circular de 24 h (2.900 lecturas) en el ESP32 ante cortes de red.
- **Detección automática:** excursión sostenida según tolerancia configurable, deriva temprana mediante CUSUM tabular sobre medias horarias y alerta de silencio («sin datos») en ≤ 5 min.
- **Notificaciones y escalamiento:** envío en paralelo por WhatsApp Cloud API, SMS (Vonage) y correo SMTP/TLS, con consentimiento separado para WhatsApp y SMS, y escalamiento automático a los 10 min según el horario de cada encargado.
- **Alarma local sincronizada:** LED y buzzer en el nodo ESP32 con límite, tolerancia y silencio sincronizados desde el panel.
- **Panel móvil (PWA) y control de acceso:** roles por local (Dueño con 2FA TOTP, Encargado y Lector), gráficos de 24 h y 7 días, panel de operación de ingesta y gestión de derechos de datos personales (Ley 21.719).
- **Integridad y respaldos:** bitácora de solo agregado con hash SHA-256, reportes CSV con verificación de integridad y respaldos diarios cifrados con AES-256-GCM (con soporte para copia externa en Azure Blob Storage).

## Estructura del repositorio

| Ruta | Contenido |
|---|---|
| `servidor/` | API FastAPI + PostgreSQL/SQLite, motor CUSUM, vigilante, canales de aviso, migraciones Alembic, PWA (`nevvera/static/`), respaldos cifrados y pruebas (`tests/`). Incluye `Dockerfile`, `docker-compose.yml` y `docker-compose.produccion.yml`. |
| `firmware/` | Firmware del nodo ESP32 (buffer circular de 24 h, sincronización de reglas, alarma local con LED/buzzer) y suite de pruebas unitarias en C++. |
| `pruebas_panel/` | Pruebas extremo a extremo del panel en navegador con Playwright. |
| `simulador/` | Simulador de nodos para desarrollo y pruebas locales (escenarios `normal`, `deriva`, `excursion`, `silencio` y `corte`). |
| `mediciones/` | Scripts de benchmarking y evaluación técnica (carga de ingesta, detección CUSUM, disponibilidad, respaldos, latencia de notificaciones, despliegue y usabilidad). |
| `docs/` | Despliegue en el VPS, respaldos, migraciones, datos personales (Ley 21.719), derechos de los titulares y registro de defectos. |
| `LICENSE` | Licencia MIT del proyecto. |
| `THIRD_PARTY_LICENSES.md` | Inventario de licencias SPDX de dependencias directas, transitivas, imágenes Docker y firmware. |

## Cómo ejecutarlo

### Desarrollo local (Docker Compose)

```bash
cd servidor
docker compose up --build
```

El panel queda disponible en `http://localhost:8000` (y `https://localhost:8443` mediante Caddy).

### Producción

Los pasos completos están en `docs/despliegue_vps.md`. En resumen:

```bash
cd servidor
cp .env.ejemplo .env      # completar las credenciales y las variables de entorno

# Clave de los respaldos: crearla antes del primer "up" y guardar una copia fuera del servidor
docker compose run --rm --no-deps -v "$PWD/secretos:/secretos" app python -m nevvera.respaldo clave /secretos/respaldo.key

alias nv='docker compose -f docker-compose.yml -f docker-compose.produccion.yml --profile respaldo'
nv up -d --build
```

En producción usar siempre `nv`: `docker compose` sin el archivo de producción recrea la aplicación en modo demo, con claves de prueba y otra clave de base de datos.

### Solicitudes de derechos de la plataforma

Las solicitudes de los dueños (Ley 21.719) no llegan a la bandeja de ningún local: las atiende el operador desde el servidor.

```bash
# desde servidor/, con el alias nv de la sección Producción
nv exec app python -m nevvera.derechos listar
nv exec app python -m nevvera.derechos ver 12
nv exec app python -m nevvera.derechos revisar 12
nv exec app python -m nevvera.derechos antecedentes 12 "Qué falta para resolver"
nv exec app python -m nevvera.derechos resolver 12 "Respuesta para el titular"   # opciones: --nombre, --acoger
nv exec app python -m nevvera.derechos rechazar 12 "Motivo del rechazo"
```

### Respaldos cifrados y verificación de reportes

En producción los respaldos diarios (AES-256-GCM) ya quedan activos con `nv`. Ver `docs/respaldos.md`.

```bash
# En desarrollo: generar la clave y levantar el servicio de respaldos
cd servidor
python -m nevvera.respaldo clave secretos/respaldo.key
docker compose --profile respaldo up -d --build

# Verificar integridad de un reporte CSV exportado (código 0 si es íntegro)
python -m nevvera.verificar_reporte nevvera_reporte.csv
```

Para verificación completa contra los reportes emitidos por el servidor, usar `POST /api/reporte/verificar`.

### Pruebas y calidad

```bash
# Servidor (SQLite) con cobertura
cd servidor
pip install -r requirements-dev.txt
pytest --cov=nevvera

# Servidor contra PostgreSQL
NEVVERA_TEST_DB=postgresql+psycopg://usuario:clave@localhost:5432/base pytest --cov=nevvera

# Linter
ruff check .

# Panel web (Playwright / Chromium)
cd pruebas_panel
pip install -r requirements.txt
python -m playwright install chromium
python -m pytest -q

# Firmware (pruebas unitarias en C++)
cd firmware/test
g++ -std=c++17 -Wall -Wextra -o test_firmware test_firmware.cpp && ./test_firmware
```

La integración continua ejecuta las pruebas del servidor (SQLite y PostgreSQL), el linter, el firmware y las pruebas E2E del panel en cada push (`.github/workflows/ci.yml`).

## Simulador de nodos

Para desarrollo y pruebas sin hardware conectado, el simulador emula 4 equipos (`camara`, `congelador`, `carnes` y `pescados`) enviando lecturas cada 30 segundos:

```bash
# Ejecutar en vivo contra el servidor local
python simulador/simulador_nodos.py --escenario normal --vivo

# Modificar el estado en caliente desde otra terminal
python simulador/control.py carnes 7.5       # sube la vitrina de carnes a 7,5 °C
python simulador/control.py pescados apagar  # simula pérdida de conexión
python simulador/control.py todo normal      # vuelve todos los equipos a rango normal
```

## Licencia

Distribuido bajo licencia MIT. Ver `LICENSE` y `THIRD_PARTY_LICENSES.md` para el detalle de dependencias de terceros.
