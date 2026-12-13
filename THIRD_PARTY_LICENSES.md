# Licencias de terceros

Nevvera se publica bajo la licencia MIT (ver `LICENSE`). Este archivo lista los componentes de terceros que usa, con su versión y su licencia (identificador SPDX). Ninguno impone condiciones incompatibles con la licencia MIT del proyecto: el código de Nevvera solo los usa como bibliotecas, sin modificarlos.

Las licencias de los paquetes de Python se tomaron de los metadatos de cada paquete instalado (`importlib.metadata`), con las versiones fijadas en `servidor/requirements.txt`.

## Servidor (Python, en producción)

Dependencias directas:

| Componente | Versión | Licencia |
|---|---|---|
| FastAPI | 0.162.0 | MIT |
| Uvicorn (`uvicorn[standard]`) | 0.54.0 | BSD-3-Clause |
| SQLAlchemy | 2.1.8 | MIT |
| psycopg / psycopg-binary | 3.3.7 | LGPL-3.0-only |
| Alembic | 1.20.1 | MIT |
| pyotp | 2.10.0 | MIT |
| segno | 1.6.6 | BSD-3-Clause |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause |
| OpenTelemetry API | 1.45.2 | Apache-2.0 |

Dependencias transitivas:

| Componente | Versión | Licencia |
|---|---|---|
| Starlette | 1.10.0 | BSD-3-Clause |
| Pydantic / pydantic-core | 2.14.3 / 2.50.4 | MIT |
| annotated-types | 0.8.0 | MIT |
| annotated-doc | 0.0.6 | MIT |
| typing-inspection | 0.4.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| AnyIO | 4.16.0 | MIT |
| idna | 3.20 | BSD-3-Clause |
| h11 | 0.16.0 | MIT |
| httptools | 0.9.0 | MIT |
| websockets | 17.4 | BSD-3-Clause |
| watchfiles | 1.3.0 | MIT |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| PyYAML | 6.0.3 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| Mako | 1.4.3 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| cffi | 2.1.1 | MIT-0 |
| pycparser | 3.12 | BSD-3-Clause |
| tzdata | 2026.6 | Apache-2.0 |

psycopg (LGPL-3.0) se usa sin modificar y se enlaza como biblioteca, así que no obliga a cambiar la licencia del código de Nevvera. Si se distribuye una imagen que lo incluya, hay que mantener su aviso de licencia y permitir reemplazarlo por otra versión, lo que ya se cumple porque se instala desde PyPI.

## Desarrollo y pruebas (no van en producción)

| Componente | Versión | Licencia |
|---|---|---|
| pytest | 9.2.0 | MIT |
| pytest-cov | 7.1.0 | MIT |
| httpx | 0.28.1 | BSD-3-Clause |
| aiosmtpd | 1.4.6 | Apache-2.0 |
| Ruff | 0.14.10 | MIT |
| Playwright para Python | 1.65.3 | Apache-2.0 |

## Infraestructura (imágenes de Docker)

| Componente | Imagen | Licencia |
|---|---|---|
| PostgreSQL 16 | `postgres:16-alpine` | PostgreSQL |
| Caddy 2 | `caddy:2-alpine` | Apache-2.0 |
| Python 3.12 | `python:3.12-slim` | PSF-2.0 (el sistema base Debian incluye paquetes con sus propias licencias libres) |

## Firmware del nodo (ESP32)

| Componente | Versión | Licencia |
|---|---|---|
| Núcleo Arduino-ESP32 (`esp32:esp32`) | la que instala `arduino-cli` | LGPL-2.1 |
| DHT sensor library (Adafruit) | la que instala `arduino-cli` | MIT |
| Adafruit Unified Sensor | la que instala `arduino-cli` | Apache-2.0 |
| OneWire | 2.3.8 | Licencia tipo MIT (aviso de Jim Studt en `OneWire.cpp`) |
| DallasTemperature | 4.0.6 | MIT |

## Panel web

| Componente | Uso | Licencia |
|---|---|---|
| Fuente Inter | Se carga desde Google Fonts | SIL OFL 1.1 |
| Gráficos, estilos e íconos del panel | Código propio | MIT (este proyecto) |

## Servicios externos

Meta WhatsApp Cloud API, Vonage, Microsoft Azure y el servidor SMTP son servicios. No se distribuye su código, así que se rigen por sus términos de servicio y no por una licencia de software.
