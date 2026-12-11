# Firmware del nodo (ESP32)

Un nodo por equipo de frío: lee la temperatura cada 30 s, la guarda en un buffer de 24 h (en RAM, pendiente pasarlo a
flash), la envía por HTTPS a `POST /api/lecturas` y hace sonar la alarma local si el equipo pasa más que la tolerancia
sobre su límite. El límite y la tolerancia parten con los de `config.h` y después siguen la regla del panel, que el
servidor manda en cada respuesta.

## Sensor

| Sensor | Rango | Exactitud | Uso |
|---|---|---|---|
| DS18B20 (sonda sumergible) | −55 a 125 °C | ±0,5 °C | El que pide el SRS. Predeterminado. |
| DHT11 | 0 a 50 °C | ±2 °C | Solo prototipo de banco. **No mide bajo cero: no sirve para congeladores.** |

Se elige en `config.h`: con `#define USAR_DHT11` usa el DHT11, sin él usa el DS18B20. El DHT11 también mide humedad,
pero el firmware no la lee ni la envía (humedad está fuera de alcance en el SRS).

## Conexiones (ESP32 DevKit)

Alimentar los sensores con **3,3 V**, no con 5 V: el pin de datos vuelve a la ESP32, que no tolera 5 V.

### DHT11

```
Módulo de 3 pines (trae la resistencia)      Sensor suelto de 4 pines (rejilla al frente, pines abajo, 1 a la izquierda)
  +  / VCC  ──── 3V3                            1 VCC   ──── 3V3
  OUT / S   ──── GPIO 4                         2 DATA  ──── GPIO 4  y resistencia de 10 kΩ a 3V3
  −  / GND  ──── GND                            3 NC    (sin conectar)
                                                4 GND   ──── GND
```

### DS18B20 (sonda de 3 cables)

```
  Rojo     (VDD)  ──── 3V3
  Amarillo (DATA) ──── GPIO 4  y resistencia de 4,7 kΩ a 3V3
  Negro    (GND)  ──── GND
```

### Alarma local

```
  LED     : GPIO 2 (el LED azul de la placa). Uno externo: GPIO 2 ── resistencia 220 Ω ── ánodo (pata larga); cátodo ── GND
  Buzzer  : buzzer ACTIVO de 3,3 V. Por corriente, mejor con transistor:
            GPIO 26 ── 1 kΩ ── base de un NPN (2N2222 o BC547); emisor ── GND; colector ── (−) del buzzer; (+) del buzzer ── 3V3
            (un módulo de buzzer con transistor se conecta directo: VCC ── 3V3, I/O ── GPIO 26, GND ── GND)
```

El LED se enciende con la alarma o cuando el nodo no tiene WiFi.

La alarma suena cuando el equipo lleva más que su tolerancia sobre el límite (con tolerancia 0, con la primera lectura
sobre el límite). La regla del panel llega en cada respuesta del servidor. Para apagar el buzzer, alguien confirma la
recepción de la alerta en el panel: el servidor responde `"silencio_ts"` con la hora de esa confirmación y la placa
calla el buzzer en su próximo envío (hasta 30 s), con el LED aún encendido. Solo lo calla si su excursión ya estaba en
curso a esa hora: si la temperatura volvió al rango y subió de nuevo después (por ejemplo durante un corte de red), es
otra excursión que nadie confirmó y sigue sonando, aunque la alerta anterior siga abierta en el servidor. Sin internet
el aviso de silencio no llega y el buzzer sigue sonando, que es justo para lo que está. Si la placa se reinicia en medio
de una excursión, cuenta una excursión nueva y vuelve a sonar.

## Compilar y grabar

Con [arduino-cli](https://arduino.github.io/arduino-cli/) (o el IDE de Arduino con las mismas bibliotecas):

```bash
arduino-cli config set board_manager.additional_urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core update-index && arduino-cli core install esp32:esp32
arduino-cli lib install "DHT sensor library" "Adafruit Unified Sensor" OneWire DallasTemperature

cp nevvera_nodo/config.h.ejemplo nevvera_nodo/config.h     # completar WiFi (2,4 GHz), URL, CA, token y sensor
arduino-cli compile --fqbn esp32:esp32:esp32 nevvera_nodo
arduino-cli upload  --fqbn esp32:esp32:esp32 -p COM4 nevvera_nodo       # el puerto que asigne Windows
arduino-cli monitor -p COM4 -c baudrate=115200                         # mensajes del nodo
```

Si la subida queda en `Connecting....`, mantener apretado el botón **BOOT** de la placa hasta que empiece a escribir.

## Probar contra el Docker local (modo demo)

1. Levantar el servidor con la IP del PC en la red local (la ESP32 y el PC deben estar en la misma red):
   `cd servidor && NEVVERA_IP_LAN=192.168.1.20 docker compose up -d` (PowerShell: `$env:NEVVERA_IP_LAN="192.168.1.20"`).
2. Copiar la CA interna de Caddy a `SERVIDOR_CA_PEM`:
   `docker compose exec proxy cat /data/caddy/pki/authorities/local/root.crt`.
3. En `config.h`: `SERVIDOR_URL "https://192.168.1.20:8443/api/lecturas"` y `TOKEN_NODO "nodo-e1-demo"` (Cámara de
   mantención, límite 5 °C).
4. Si Windows bloquea la conexión, permitir el puerto 8443 de entrada en el firewall para redes privadas.

Contra un servidor con Let's Encrypt la CA es ISRG Root X1 y el token es el que imprime `python -m nevvera.seed`.

## Pruebas en el PC

```bash
cd test && g++ -std=c++17 -Wall -Wextra -I../nevvera_nodo -o test_firmware test_firmware.cpp && ./test_firmware
```
