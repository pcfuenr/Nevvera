// Nodo Nevvera para ESP32 con sonda DS18B20.
// ESTADO: escrito pero NO compilado ni probado en hardware. La lógica del buffer y de la alarma
// (buffer_circular.h y alarma_local.h) sí tiene pruebas en el PC, ver ../test/test_firmware.cpp.
// Bibliotecas: OneWire, DallasTemperature, WiFi, HTTPClient (incluidas o instalables desde el gestor de Arduino).
// PENDIENTE: el buffer vive en RAM, se pierde si el nodo se queda sin energía. El diseño pide flash (LittleFS o NVS).
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <time.h>
#include "config.h"
#include "buffer_circular.h"
#include "alarma_local.h"
#ifndef SERVIDOR_CA_PEM
#error "Configure SERVIDOR_CA_PEM con la CA del servidor HTTPS en config.h"
#endif

static const uint32_t PASO_S = 30;
static const size_t LOTE_MAX = 500;
BufferCircular<2880> buffer;                       // 24h de respaldo
AlarmaLocal alarma(LIMITE_CENTI, TOLERANCIA_S);
OneWire bus(PIN_SONDA);
DallasTemperature sonda(&bus);
uint32_t ultimo_envio_ms = 0;

void conectar() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.begin(WIFI_SSID, WIFI_CLAVE);
  for (int i = 0; i < 20 && WiFi.status() != WL_CONNECTED; i++) delay(250);
}

// Envía un lote. Solo si el servidor responde 200 se sacan las lecturas del buffer.
void enviar_pendientes() {
  if (WiFi.status() != WL_CONNECTED) return;
  while (buffer.cantidad() > 0) {
    Lectura lote[LOTE_MAX];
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
    http.begin(cliente, SERVIDOR_URL);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("Authorization", String("Bearer ") + TOKEN_NODO);
    int codigo = http.POST(json);
    http.end();
    if (codigo != 200) return;   // se reintenta en la próxima vuelta, el servidor ignora los repetidos
    buffer.descartar(n);
  }
}

void setup() {
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_LED, OUTPUT);
  sonda.begin();
  conectar();
  configTime(0, 0, "pool.ntp.org");   // reloj en UTC
}

void loop() {
  time_t ahora = time(nullptr);
  if (ahora > 1700000000) {           // el reloj ya se sincronizó
    sonda.requestTemperatures();
    float t = sonda.getTempCByIndex(0);
    if (t > -55 && t < 125) {         // -127 es el error de lectura de la sonda
      Lectura l{(uint32_t)ahora / PASO_S, (uint32_t)ahora, (int16_t)(t * 100)};
      buffer.agregar(l);
      bool suena = alarma.actualizar(l.ts, l.centi);
      digitalWrite(PIN_BUZZER, suena);
      digitalWrite(PIN_LED, suena || WiFi.status() != WL_CONNECTED);
    }
  }
  conectar();
  enviar_pendientes();
  delay(PASO_S * 1000);
}
