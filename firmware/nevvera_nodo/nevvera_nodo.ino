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
#include "envio.h"
#include "regla_remota.h"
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
BufferCircular<CAPACIDAD_BUFFER> buffer;                 // 24 h de respaldo y un margen
AlarmaLocal alarma(LIMITE_CENTI, TOLERANCIA_S);
static Lectura lote[LOTE_MAX];                           // fuera de la pila: son 6 KB y la de loop() tiene 8 KB
EnvioPorLotes envio(LOTE_MAX);
uint32_t ultima_medicion_ms = 0;
bool suena = false;

void conectar() {
  if (WiFi.status() == WL_CONNECTED) return;
  Serial.printf("WiFi: conectando a %s\n", WIFI_SSID);
  WiFi.disconnect();                 // corta el intento anterior; si no, begin() falla con "sta is connecting"
  WiFi.begin(WIFI_SSID, WIFI_CLAVE);
  for (int i = 0; i < 20 && WiFi.status() != WL_CONNECTED; i++) delay(250);
  if (WiFi.status() == WL_CONNECTED) Serial.printf("WiFi: conectado, IP %s\n", WiFi.localIP().toString().c_str());
  else Serial.println("WiFi: sin conexion, se reintenta en el proximo ciclo");
}

// Si el servidor manda la regla del equipo y cambió en el panel, la alarma local pasa a usarla.
void aplicar_regla(const char* respuesta) {
  int16_t limite;
  uint32_t tolerancia;
  if (leer_regla(respuesta, &limite, &tolerancia) && alarma.configurar(limite, tolerancia))
    Serial.printf("Regla del panel: limite %.2f C, tolerancia %u min\n", limite / 100.0, (unsigned)(tolerancia / 60));
}

// Hace el POST de un lote y devuelve el código HTTP (negativo si no hubo conexión).
int enviar_lote(const Lectura* l, size_t n) {
  String json = "{\"lecturas\":[";
  for (size_t i = 0; i < n; i++) {
    if (i) json += ",";
    json += "{\"seq\":" + String(l[i].seq) + ",\"ts\":" + String(l[i].ts) +
            ",\"temp_c\":" + String(l[i].centi / 100.0, 2) + "}";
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
  String respuesta = codigo == 200 ? http.getString() : String();
  http.end();
  Serial.printf("Envio: %u lecturas, respuesta %d\n", (unsigned)n, codigo);
  if (codigo == 200) {
    aplicar_regla(respuesta.c_str());
    bool antes = alarma.silenciada();
    alarma.aplicar_silencio(leer_silencio(respuesta.c_str()));
    if (alarma.silenciada() != antes)
      Serial.println(alarma.silenciada() ? "Alarma: silenciada desde el panel (el LED sigue encendido)" : "Alarma: sin silencio");
    digitalWrite(PIN_BUZZER, alarma.buzzer());
  }
  return codigo;
}

// Envía lo pendiente (ver envio.h). Con 200 se saca del buffer; sin red, 401 o 5xx se reintenta en el próximo ciclo;
// si el servidor rechaza una lectura (422 por la hora, por ejemplo) se descarta solo esa y queda en el log.
void enviar_pendientes() {
  if (WiFi.status() != WL_CONNECTED) return;
  size_t antes = envio.rechazadas();
  envio.enviar(buffer, lote, enviar_lote, 12);
  if (envio.rechazadas() != antes) {
    const Lectura& r = envio.ultima_rechazada();
    Serial.printf("Envio: el servidor rechazo %u lectura(s), se descartan. Ultima: ts %u, %.2f C. Total %u\n",
                  (unsigned)(envio.rechazadas() - antes), (unsigned)r.ts, r.centi / 100.0,
                  (unsigned)envio.rechazadas());
  }
}

void actualizar_led() { digitalWrite(PIN_LED, suena || WiFi.status() != WL_CONNECTED); }

void medir() {
  float t = leer_sensor();
  int16_t centi;
  if (!a_centi(t, RANGO, &centi)) {
    Serial.printf("Sensor %s: lectura invalida (%.2f), revise la conexion\n", NOMBRE_SENSOR, t);
    actualizar_led();                 // igual muestra si se cayó el WiFi
    return;
  }
  time_t ahora = time(nullptr);
  if (ahora < 1700000000) {           // sin hora de NTP no se guarda: el servidor necesita la hora real
    Serial.printf("Sensor %s: %.2f C (sin hora NTP aun, no se guarda)\n", NOMBRE_SENSOR, centi / 100.0);
    return;
  }
  Lectura l{(uint32_t)ahora / PASO_S, (uint32_t)ahora, centi};
  buffer.agregar(l);
  suena = alarma.actualizar(l.ts, l.centi);
  digitalWrite(PIN_BUZZER, alarma.buzzer());
  actualizar_led();
  Serial.printf("Sensor %s: %.2f C, ts %u, en buffer %u, perdidas %u%s\n", NOMBRE_SENSOR, centi / 100.0,
                (unsigned)l.ts, (unsigned)buffer.cantidad(), (unsigned)buffer.perdidas(),
                suena ? (alarma.buzzer() ? ", ALARMA" : ", ALARMA silenciada") : "");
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
