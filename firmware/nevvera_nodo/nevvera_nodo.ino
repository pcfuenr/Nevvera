// Nodo Nevvera para ESP32 con sonda DS18B20 (predeterminada, la del SRS) o DHT11 (prototipo, ver config.h).
// La lógica del buffer, la alarma y la validación de lecturas (buffer_circular.h, alarma_local.h, lectura_sensor.h)
// tiene pruebas en el PC, ver ../test/test_firmware.cpp.
// Bibliotecas: WiFi y HTTPClient (vienen con el núcleo esp32); OneWire y DallasTemperature para DS18B20;
// "DHT sensor library" y "Adafruit Unified Sensor" (Adafruit) para DHT11.
// PENDIENTE: el buffer vive en RAM, se pierde si el nodo se queda sin energía. El diseño pide flash (LittleFS o NVS).
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <time.h>
#include "config.h"
#include "buffer_circular.h"
#include "alarma_local.h"
#include "lectura_sensor.h"
#include "ciclo.h"
#ifndef SERVIDOR_CA_PEM
#error "Configure SERVIDOR_CA_PEM con la CA del servidor HTTPS en config.h"
#endif

#if defined(USAR_DHT11)
#include <DHT.h>
DHT dht(PIN_SONDA, DHT11);
static const RangoSensor RANGO = RANGO_DHT11;
static const char* NOMBRE_SENSOR = "DHT11";
void iniciar_sensor() { dht.begin(); }
float leer_sensor() { return dht.readTemperature(); }   // NaN si falla; la humedad no se usa
#else
#include <OneWire.h>
#include <DallasTemperature.h>
OneWire bus(PIN_SONDA);
DallasTemperature sonda(&bus);
static const RangoSensor RANGO = RANGO_DS18B20;
static const char* NOMBRE_SENSOR = "DS18B20";
void iniciar_sensor() { sonda.begin(); }
float leer_sensor() {
  sonda.requestTemperatures();
  return sonda.getTempCByIndex(0);                       // -127 si falla
}
#endif

static const uint32_t PASO_S = 30;
static const size_t LOTE_MAX = 500;
BufferCircular<2880> buffer;                             // 24h de respaldo
AlarmaLocal alarma(LIMITE_CENTI, TOLERANCIA_S);
static Lectura lote[LOTE_MAX];                           // fuera de la pila: son 6 KB y la de loop() tiene 8 KB
uint32_t ultima_medicion_ms = 0;

void conectar() {
  if (WiFi.status() == WL_CONNECTED) return;
  Serial.printf("WiFi: conectando a %s\n", WIFI_SSID);
  WiFi.disconnect();                 // corta el intento anterior; si no, begin() falla con "sta is connecting"
  WiFi.begin(WIFI_SSID, WIFI_CLAVE);
  for (int i = 0; i < 20 && WiFi.status() != WL_CONNECTED; i++) delay(250);
  if (WiFi.status() == WL_CONNECTED) Serial.printf("WiFi: conectado, IP %s\n", WiFi.localIP().toString().c_str());
  else Serial.println("WiFi: sin conexion, se reintenta en el proximo ciclo");
}

// Envía un lote. Solo si el servidor responde 200 se sacan las lecturas del buffer.
void enviar_pendientes() {
  if (WiFi.status() != WL_CONNECTED) return;
  while (buffer.cantidad() > 0) {
    size_t n = buffer.leer_lote(lote, LOTE_MAX);
    String json = "{\"lecturas\":[";
    for (size_t i = 0; i < n; i++) {
      if (i) json += ",";
      json += "{\"seq\":" + String(lote[i].seq) + ",\"ts\":" + String(lote[i].ts) +
              ",\"temp_c\":" + String(lote[i].centi / 100.0, 2) + "}";
    }
    json += "]}";
    WiFiClientSecure cliente;
    cliente.setCACert(SERVIDOR_CA_PEM);
    HTTPClient http;
    http.setTimeout(10000);
    http.begin(cliente, SERVIDOR_URL);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("Authorization", String("Bearer ") + TOKEN_NODO);
    int codigo = http.POST(json);
    http.end();
    Serial.printf("Envio: %u lecturas, respuesta %d\n", (unsigned)n, codigo);
    if (codigo != 200) return;   // se reintenta en la próxima vuelta, el servidor ignora los repetidos
    buffer.descartar(n);
  }
}

void medir() {
  float t = leer_sensor();
  int16_t centi;
  if (!a_centi(t, RANGO, &centi)) {
    Serial.printf("Sensor %s: lectura invalida (%.2f), revise la conexion\n", NOMBRE_SENSOR, t);
    return;
  }
  time_t ahora = time(nullptr);
  if (ahora < 1700000000) {           // sin hora de NTP no se guarda: el servidor necesita la hora real
    Serial.printf("Sensor %s: %.2f C (sin hora NTP aun, no se guarda)\n", NOMBRE_SENSOR, centi / 100.0);
    return;
  }
  Lectura l{(uint32_t)ahora / PASO_S, (uint32_t)ahora, centi};
  buffer.agregar(l);
  bool suena = alarma.actualizar(l.ts, l.centi);
  digitalWrite(PIN_BUZZER, suena);
  digitalWrite(PIN_LED, suena || WiFi.status() != WL_CONNECTED);
  Serial.printf("Sensor %s: %.2f C, ts %u, en buffer %u, perdidas %u%s\n", NOMBRE_SENSOR, centi / 100.0,
                (unsigned)l.ts, (unsigned)buffer.cantidad(), (unsigned)buffer.perdidas(), suena ? ", ALARMA" : "");
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.printf("\nNevvera nodo, sensor %s en GPIO %d\n", NOMBRE_SENSOR, PIN_SONDA);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED, OUTPUT);
  iniciar_sensor();
  WiFi.mode(WIFI_STA);               // la conexión la hace el primer ciclo de loop()
  configTime(0, 0, "pool.ntp.org", "time.google.com");   // reloj en UTC
  ultima_medicion_ms = millis() - PASO_S * 1000UL;        // la primera medición va de inmediato
}

void loop() {
  // Una medición cada 30 s contados con millis(); el tiempo que tarda el envío no corre el ciclo (ver ciclo.h).
  if (toca_medir(millis(), &ultima_medicion_ms, PASO_S * 1000UL)) {
    conectar();
    medir();
    enviar_pendientes();
  }
  delay(100);
}
