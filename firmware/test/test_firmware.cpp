// Pruebas en el PC de la lógica del nodo. Compilar y correr desde firmware/test:  g++ -std=c++17 -Wall -o test_firmware test_firmware.cpp && ./test_firmware
#include <assert.h>
#include <stdio.h>
#include "../nevvera_nodo/buffer_circular.h"
#include "../nevvera_nodo/alarma_local.h"
#include "../nevvera_nodo/lectura_sensor.h"
#include "../nevvera_nodo/ciclo.h"
#include "../nevvera_nodo/envio.h"
#include "../nevvera_nodo/regla_remota.h"

static Lectura lect(uint32_t ts, int16_t c) { return Lectura{ts / 30, ts, c}; }

static void test_24h_caben_en_2880() {
  BufferCircular<2880> b;
  for (uint32_t i = 0; i < 2880; i++) b.agregar(lect(1000000 + i * 30, 320));
  assert(b.cantidad() == 2880 && b.perdidas() == 0);
}

static void test_lleno_pisa_la_mas_vieja_y_cuenta_perdidas() {
  BufferCircular<2880> b;
  for (uint32_t i = 0; i < 2880 + 100; i++) b.agregar(lect(1000000 + i * 30, 320));
  assert(b.cantidad() == 2880 && b.perdidas() == 100);
  Lectura l[1];
  b.leer_lote(l, 1);
  assert(l[0].ts == 1000000 + 100 * 30);     // la más vieja que queda es la 101
}

static void test_orden_y_descarte_por_lotes() {
  BufferCircular<2880> b;
  for (uint32_t i = 0; i < 480; i++) b.agregar(lect(2000000 + i * 30, 300 + i));   // corte de 4h
  Lectura lote[500];
  size_t n = b.leer_lote(lote, 200);
  assert(n == 200 && lote[0].ts == 2000000 && lote[199].ts == 2000000 + 199 * 30);
  assert(b.cantidad() == 480);               // leer no saca nada
  b.descartar(n);                            // el servidor confirmó el lote
  assert(b.cantidad() == 280);
  n = b.leer_lote(lote, 500);
  assert(n == 280 && lote[0].ts == 2000000 + 200 * 30 && lote[279].centi == 300 + 479);
  b.descartar(n);
  assert(b.cantidad() == 0);
}

static void test_si_el_envio_falla_no_se_pierde_nada() {
  BufferCircular<2880> b;
  for (uint32_t i = 0; i < 50; i++) b.agregar(lect(3000000 + i * 30, 310));
  Lectura lote[500];
  b.leer_lote(lote, 500);                    // intento de envío que falla: no se llama a descartar
  b.leer_lote(lote, 500);
  assert(b.cantidad() == 50);
}

static void test_corte_de_24h_conserva_todo_y_uno_mayor_conserva_las_ultimas_24h() {
  BufferCircular<2880> b;
  for (uint32_t i = 0; i < 2880; i++) b.agregar(lect(i * 30, 300));
  assert(b.perdidas() == 0);
  for (uint32_t i = 2880; i < 2880 + 120; i++) b.agregar(lect(i * 30, 300));       // 1h más de corte
  assert(b.perdidas() == 120);
}

static void test_seq_es_estable_ante_reinicios() {
  assert(lect(1730127600, 300).seq == 1730127600 / 30);   // el mismo instante da el mismo seq
}

static void test_alarma_suena_a_los_15min_y_se_apaga_al_bajar() {
  AlarmaLocal a(500, 900);
  uint32_t t = 100000;
  for (int i = 0; i < 30; i++, t += 30) assert(!a.actualizar(t, 740));   // hasta 14min 30s sobre el límite
  assert(a.actualizar(t, 740));                                          // 15min
  t += 30;
  assert(a.actualizar(t, 740));
  t += 30;
  assert(!a.actualizar(t, 320));                                         // volvió al rango
  t += 30;
  assert(!a.actualizar(t, 740));                                         // la cuenta empieza de nuevo
}

static void test_alarma_no_suena_por_una_apertura_breve() {
  AlarmaLocal a(500, 900);
  uint32_t t = 0;
  for (int i = 0; i < 6; i++, t += 30) assert(!a.actualizar(t, 800));    // 3min con la puerta abierta
  for (int i = 0; i < 200; i++, t += 30) assert(!a.actualizar(t, 350));
}

static void test_lectura_se_redondea_y_no_se_trunca() {
  int16_t c = 0;
  assert(a_centi(4.996f, RANGO_DS18B20, &c) && c == 500);
  assert(a_centi(-18.25f, RANGO_DS18B20, &c) && c == -1825);
  assert(a_centi(3.2f, RANGO_DHT11, &c) && c == 320);
}

static void test_error_de_ds18b20_no_se_guarda() {
  int16_t c = 7;
  assert(!a_centi(-127.0f, RANGO_DS18B20, &c));
  assert(c == 7);                                  // no se toca el valor si la lectura es inválida
}

static void test_dht11_rechaza_nan_y_valores_fuera_de_su_rango() {
  int16_t c = 0;
  assert(!a_centi(NAN, RANGO_DHT11, &c));          // la biblioteca devuelve NaN si el sensor no responde
  assert(!a_centi(-18.0f, RANGO_DHT11, &c));       // no mide bajo cero
  assert(!a_centi(51.0f, RANGO_DHT11, &c));
  assert(a_centi(0.0f, RANGO_DHT11, &c) && c == 0);
  assert(a_centi(50.0f, RANGO_DHT11, &c) && c == 5000);
}

// Simula el loop() del nodo: cada vuelta dura 103 ms (delay(100) más lo demás) y cada medición tarda
// `envio_ms` en conectar y enviar.
static uint32_t mediciones_en_24h(uint32_t envio_ms, uint32_t* atraso_max_ms) {
  uint32_t marca = 0 - 30000u, n = 0;
  *atraso_max_ms = 0;
  for (uint32_t t = 0; t < 86400000u; t += 103) {
    if (!toca_medir(t, &marca, 30000)) continue;
    uint32_t atraso = t - n * 30000u;          // cuánto se corrió respecto del ciclo ideal
    if (atraso > *atraso_max_ms) *atraso_max_ms = atraso;
    n++;
    t += envio_ms;
  }
  return n;
}

static void test_envios_lentos_no_acumulan_atraso() {
  uint32_t atraso;
  // Antes la marca se tomaba al medir: cada ciclo se corría hasta una vuelta del loop y se saltaban ~5 al día.
  assert(mediciones_en_24h(0, &atraso) == 2880 && atraso < 103);
  assert(mediciones_en_24h(4123, &atraso) == 2880 && atraso < 103);
}

static void test_un_atraso_grande_no_dispara_mediciones_seguidas() {
  uint32_t marca = 0;
  assert(toca_medir(95000, &marca, 30000) && marca == 95000);   // un envío de 95 s: se resincroniza
  assert(!toca_medir(95100, &marca, 30000));                    // no mide de nuevo para ponerse al día
  assert(!toca_medir(124900, &marca, 30000));
  assert(toca_medir(125000, &marca, 30000) && marca == 125000);
}

static void test_ciclo_aguanta_la_vuelta_de_millis() {
  uint32_t marca = 0xFFFFFFFFu - 10000;                         // millis() vuelve a 0 cada ~49 días
  assert(!toca_medir(marca + 29999, &marca, 30000));
  assert(toca_medir(marca + 30050, &marca, 30000) && marca == 0xFFFFFFFFu - 10000 + 30000);
}

// Servidor de mentira para las pruebas del envío: rechaza con `codigo_malo` todo lote que traiga una lectura con
// ts >= `ts_malo` (como el 422 por hora adelantada) y guarda lo que acepta.
struct ServidorFalso {
  uint32_t ts_malo = 0xFFFFFFFFu;
  int codigo_malo = 422, caido = 0;     // caido != 0: responde eso a todo
  size_t aceptadas = 0, envios = 0;
  uint32_t ultima_ts = 0;
  int operator()(const Lectura* l, size_t n) {
    envios++;
    if (caido) return caido;
    for (size_t i = 0; i < n; i++) if (l[i].ts >= ts_malo && l[i].ts < ts_malo + 30) return codigo_malo;
    for (size_t i = 0; i < n; i++) assert(l[i].ts > ultima_ts || aceptadas == 0);   // en orden y sin repetir
    ultima_ts = l[n - 1].ts;
    aceptadas += n;
    return 200;
  }
};

static void test_clasifica_las_respuestas_del_servidor() {
  assert(clasificar(200) == Respuesta::CONFIRMADO);
  assert(clasificar(422) == Respuesta::RECHAZADO && clasificar(413) == Respuesta::RECHAZADO);
  assert(clasificar(400) == Respuesta::RECHAZADO);
  assert(clasificar(401) == Respuesta::REINTENTAR);         // token malo: no se bota nada, hay que corregir config.h
  assert(clasificar(429) == Respuesta::REINTENTAR && clasificar(408) == Respuesta::REINTENTAR);
  assert(clasificar(404) == Respuesta::REINTENTAR && clasificar(405) == Respuesta::REINTENTAR);   // URL mal escrita
  assert(clasificar(403) == Respuesta::REINTENTAR);
  assert(clasificar(500) == Respuesta::REINTENTAR && clasificar(502) == Respuesta::REINTENTAR);
  assert(clasificar(-1) == Respuesta::REINTENTAR);          // sin conexión (HTTPClient da negativos)
}

static void test_una_lectura_rechazada_no_traba_el_buffer() {
  BufferCircular<2880> b;
  static Lectura lote[500];
  for (uint32_t i = 0; i < 500; i++) b.agregar(lect(1000000 + i * 30, 320));
  ServidorFalso srv;
  srv.ts_malo = 1000000 + 300 * 30;                         // la lectura 301 viene con la hora mala
  EnvioPorLotes envio(500);
  envio.enviar(b, lote, srv, 30);
  assert(b.cantidad() == 0 && srv.aceptadas == 499);
  assert(envio.rechazadas() == 1 && envio.ultima_rechazada().ts == srv.ts_malo);
  assert(srv.envios <= 25);                                 // parte el lote a la mitad, no manda de a una
}

static void test_despues_de_aislar_la_mala_vuelve_al_lote_completo() {
  BufferCircular<2880> b;
  static Lectura lote[500];
  for (uint32_t i = 0; i < 1500; i++) b.agregar(lect(2000000 + i * 30, 320));
  ServidorFalso srv;
  srv.ts_malo = 2000000;                                    // la primera es la mala
  EnvioPorLotes envio(500);
  envio.enviar(b, lote, srv, 30);
  assert(b.cantidad() == 0 && srv.aceptadas == 1499 && envio.rechazadas() == 1);
  assert(srv.envios <= 9 + 3 + 1);                          // 9 para aislarla, 3 lotes de 500 y uno chico
}

static void test_sin_red_o_con_error_del_servidor_no_se_bota_nada() {
  int codigos[] = {-1, 401, 404, 405, 500, 503, 429};
  for (int c : codigos) {
    BufferCircular<2880> b;
    static Lectura lote[500];
    for (uint32_t i = 0; i < 100; i++) b.agregar(lect(3000000 + i * 30, 320));
    ServidorFalso srv;
    srv.caido = c;
    EnvioPorLotes envio(500);
    assert(envio.enviar(b, lote, srv, 12) == c);
    assert(b.cantidad() == 100 && envio.rechazadas() == 0 && srv.envios == 1);   // un intento y espera al ciclo
  }
}

static void test_el_envio_respeta_el_maximo_de_intentos_por_ciclo() {
  BufferCircular<2880> b;
  static Lectura lote[500];
  for (uint32_t i = 0; i < 2880; i++) b.agregar(lect(4000000 + i * 30, 320));
  ServidorFalso srv;
  srv.codigo_malo = 413;
  srv.ts_malo = 4000000 + 10 * 30;
  EnvioPorLotes envio(500);
  envio.enviar(b, lote, srv, 4);                            // no alcanza a aislarla en 4 intentos
  assert(srv.envios == 4 && envio.rechazadas() == 0 && b.cantidad() > 0);
  envio.enviar(b, lote, srv, 30);                           // sigue en el ciclo siguiente donde quedó
  envio.enviar(b, lote, srv, 30);
  assert(b.cantidad() == 0 && srv.aceptadas == 2879 && envio.rechazadas() == 1);
}

// Corte de WiFi simulado en el PC: 1 h normal, el corte, y 2 h normales. En cada ciclo de 30 s se mide y se intenta
// enviar como en loop(). Durante el corte el servidor no responde (código negativo, como HTTPClient sin red).
struct ResultadoCorte {
  uint32_t generadas, recibidas, perdidas_buffer, ciclos_para_ponerse_al_dia;
};

static ResultadoCorte simular_corte(uint32_t minutos_corte) {
  BufferCircular<CAPACIDAD_BUFFER> b;
  static Lectura lote[500];
  ServidorFalso srv;
  EnvioPorLotes envio(500);
  uint32_t antes = 120, corte = minutos_corte * 2, despues = 240, t = 1800000000u;
  ResultadoCorte r{0, 0, 0, 0};
  for (uint32_t k = 0; k < antes + corte + despues; k++, t += 30) {
    b.agregar(lect(t, 320));
    r.generadas++;
    bool sin_red = k >= antes && k < antes + corte;
    srv.caido = sin_red ? -1 : 0;
    envio.enviar(b, lote, srv, 12);
    if (!sin_red && k >= antes + corte && b.cantidad() > 0) r.ciclos_para_ponerse_al_dia++;
  }
  assert(b.cantidad() == 0);                     // al final no queda nada pendiente
  r.recibidas = srv.aceptadas;
  r.perdidas_buffer = b.perdidas();
  printf("  corte de %4u min: %5u lecturas, %5u recibidas, %4u perdidas, al dia en %u ciclo(s) extra\n",
         (unsigned)minutos_corte, (unsigned)r.generadas, (unsigned)r.recibidas,
         (unsigned)(r.generadas - r.recibidas), (unsigned)r.ciclos_para_ponerse_al_dia);
  return r;
}

static void test_cortes_de_wifi_de_1h_4h_y_24h_no_pierden_lecturas() {
  uint32_t minutos[] = {60, 240, 1440};
  for (uint32_t m : minutos) {
    ResultadoCorte r = simular_corte(m);
    assert(r.recibidas == r.generadas && r.perdidas_buffer == 0);
    assert(r.ciclos_para_ponerse_al_dia == 0);   // el atraso se envía en el primer ciclo con red
  }
}

static void test_un_corte_de_25h_pierde_solo_lo_que_no_cabe() {
  ResultadoCorte r = simular_corte(1500);        // 3000 lecturas sin red, más la que se toma al volver
  assert(r.generadas - r.recibidas == 3001 - CAPACIDAD_BUFFER && r.perdidas_buffer == 3001 - CAPACIDAD_BUFFER);
}

static void test_si_se_corta_la_luz_el_buffer_en_ram_se_pierde() {
  // Hoy el buffer vive en RAM (issue #43): un reinicio durante el corte bota todo lo pendiente.
  BufferCircular<CAPACIDAD_BUFFER>* b = new BufferCircular<CAPACIDAD_BUFFER>();
  for (uint32_t i = 0; i < 240; i++) b->agregar(lect(1800000000u + i * 30, 320));   // 2 h sin red
  assert(b->cantidad() == 240);
  delete b;                                      // corte de luz: la ESP32 parte con la RAM vacía
  b = new BufferCircular<CAPACIDAD_BUFFER>();
  assert(b->cantidad() == 0);
  delete b;
}

static void test_lee_la_regla_que_manda_el_servidor() {
  int16_t lim = 0;
  uint32_t tol = 0;
  assert(leer_regla("{\"aceptadas\":1,\"duplicadas\":0,\"alertas_nuevas\":[],"
                    "\"regla\":{\"limite_c\":30.0,\"tolerancia_min\":1}}", &lim, &tol));
  assert(lim == 3000 && tol == 60);
  assert(leer_regla("{\"regla\": {\"limite_c\": -18.5, \"tolerancia_min\": 15}}", &lim, &tol));
  assert(lim == -1850 && tol == 900);
  assert(leer_regla("{\"regla\":{\"limite_c\":4.996,\"tolerancia_min\":15}}", &lim, &tol) && lim == 500);
}

static void test_una_respuesta_sin_regla_o_mala_no_cambia_nada() {
  int16_t lim = 500;
  uint32_t tol = 900;
  assert(!leer_regla("{\"aceptadas\":1,\"duplicadas\":0,\"alertas_nuevas\":[]}", &lim, &tol));   // servidor antiguo
  assert(!leer_regla("", &lim, &tol) && !leer_regla(nullptr, &lim, &tol));
  assert(!leer_regla("{\"regla\":{\"limite_c\":30.0,\"toler", &lim, &tol));                    // cuerpo cortado
  assert(!leer_regla("{\"regla\":{\"limite_c\":null,\"tolerancia_min\":15}}", &lim, &tol));
  assert(!leer_regla("{\"regla\":{\"limite_c\":80,\"tolerancia_min\":15}}", &lim, &tol));       // fuera de rango
  assert(!leer_regla("{\"regla\":{\"limite_c\":5,\"tolerancia_min\":-1}}", &lim, &tol));
  assert(!leer_regla("{\"limite_c\":30,\"tolerancia_min\":1}", &lim, &tol));                    // sin "regla"
  assert(lim == 500 && tol == 900);
}

static void test_la_alarma_toma_la_regla_nueva_sin_perder_la_cuenta() {
  AlarmaLocal a(500, 900);
  uint32_t t = 0;
  for (int i = 0; i < 4; i++, t += 30) assert(!a.actualizar(t, 740));   // 1 min 30 s sobre 5 °C
  assert(a.configurar(500, 60));                                        // en el panel bajan la tolerancia a 1 min
  assert(!a.configurar(500, 60));                                       // la misma regla no cuenta como cambio
  assert(a.actualizar(t, 740));                                         // ya lleva más de 1 min: suena
  assert(a.configurar(3000, 60));                                       // suben el límite a 30 °C
  t += 30;
  assert(!a.actualizar(t, 740));                                        // 7,4 °C ya no está sobre el límite
  for (int i = 0; i < 2; i++) assert(!a.actualizar(t += 30, 3100));
  assert(a.actualizar(t += 30, 3100));                                  // 1 min sobre 30 °C
  assert(a.limite() == 3000 && a.tolerancia() == 60);
}

static void test_con_tolerancia_0_suena_con_la_primera_lectura_sobre_el_limite() {
  int16_t lim = 0;
  uint32_t tol = 99;
  assert(leer_regla("{\"regla\":{\"limite_c\":30.1,\"tolerancia_min\":0}}", &lim, &tol) && lim == 3010 && tol == 0);
  AlarmaLocal a(3010, 60);
  assert(a.configurar(lim, tol));
  uint32_t t = 3000000;
  assert(!a.actualizar(t, 3000));                    // bajo el límite
  t += 30;
  assert(a.actualizar(t, 3020) && a.buzzer());       // la primera lectura sobre el límite ya suena
  t += 30;
  assert(!a.actualizar(t, 3010) && !a.buzzer());     // justo en el límite no cuenta como sobre
}

static void test_lee_el_silencio_que_manda_el_servidor() {
  assert(leer_silencio("{\"aceptadas\":1,\"regla\":{\"limite_c\":30.1,\"tolerancia_min\":1},\"silencio_ts\":1796951480}")
         == 1796951480u);
  assert(leer_silencio("{\"silencio_ts\": 1796951480}") == 1796951480u);
  assert(leer_silencio("{\"silencio_ts\":null}") == 0);
  assert(leer_silencio("{\"aceptadas\":1,\"regla\":{\"limite_c\":30.1,\"tolerancia_min\":1}}") == 0);   // servidor antiguo
  assert(leer_silencio("{\"silencio_ts\":-5}") == 0 && leer_silencio("{\"silencio_ts\":") == 0);
  assert(leer_silencio("") == 0 && leer_silencio(nullptr) == 0);
}

// Respuesta del servidor con la hora en que se confirmó la recepción (0 = null).
static uint32_t respuesta(char* buf, size_t n, uint32_t confirmada) {
  if (confirmada) snprintf(buf, n, "{\"aceptadas\":1,\"silencio_ts\":%u}", (unsigned)confirmada);
  else snprintf(buf, n, "{\"aceptadas\":1,\"silencio_ts\":null}");
  return leer_silencio(buf);
}

static void test_confirmar_apaga_el_buzzer_pero_no_el_led_hasta_volver_al_rango() {
  AlarmaLocal a(3010, 60);
  char r[96];
  uint32_t t = 1000000;
  a.aplicar_silencio(respuesta(r, sizeof r, t));                         // sin excursión no hay nada que silenciar
  assert(!a.silenciada());
  for (int i = 0; i < 2; i++, t += 30) assert(!a.actualizar(t, 4000));   // 30 s sobre el límite
  assert(a.actualizar(t, 4000) && a.buzzer());                           // al minuto suena
  const uint32_t confirmada = t + 20;
  a.aplicar_silencio(respuesta(r, sizeof r, confirmada));                // confirmaron la recepción en el panel
  assert(!a.buzzer() && a.silenciada());
  for (int i = 0; i < 4; i++) {                                          // sigue alta: LED encendido, buzzer callado,
    t += 30;                                                             // y el servidor repite la misma hora
    assert(a.actualizar(t, 4100) && !a.buzzer());
    a.aplicar_silencio(respuesta(r, sizeof r, confirmada));
    assert(a.silenciada());
  }
  a.aplicar_silencio(respuesta(r, sizeof r, 0));                         // la alerta se cerró (pausa): vuelve a sonar
  assert(a.buzzer());
  t += 30;
  assert(!a.actualizar(t, 2500) && !a.buzzer() && !a.silenciada());      // volvió al rango
}

static void test_una_confirmacion_anterior_no_silencia_una_subida_nueva() {
  // Revisión de #106: excursión confirmada; durante un corte de red la placa pasa más de 6 min en rango y la
  // temperatura vuelve a subir; al reconectar, el servidor aún tiene abierta la alerta anterior y manda su hora.
  AlarmaLocal a(3010, 60);
  char r[96];
  uint32_t t = 2000000;
  for (int i = 0; i < 3; i++, t += 30) a.actualizar(t, 4000);
  const uint32_t confirmada = t;
  a.aplicar_silencio(respuesta(r, sizeof r, confirmada));
  assert(a.silenciada() && !a.buzzer());
  for (int i = 0; i < 13; i++) { t += 30; a.actualizar(t, 2500); }       // sin red: 6,5 min dentro del rango
  for (int i = 0; i < 3; i++) { t += 30; a.actualizar(t, 4000); }        // sube de nuevo y suena
  assert(a.buzzer());
  a.aplicar_silencio(respuesta(r, sizeof r, confirmada));                // reconecta: la confirmación es anterior
  assert(a.actualizar(t, 4000) && a.buzzer() && !a.silenciada());        // a esta subida, así que sigue sonando
  // Lo mismo con una bajada breve, antes de que el servidor alcance a cerrar la alerta anterior.
  const uint32_t otra = t;
  a.aplicar_silencio(respuesta(r, sizeof r, otra));
  assert(!a.buzzer());
  t += 30; a.actualizar(t, 2900);                                         // 30 s en rango
  for (int i = 0; i < 3; i++) { t += 30; a.actualizar(t, 4000); }
  a.aplicar_silencio(respuesta(r, sizeof r, otra));
  assert(a.buzzer() && !a.silenciada());
}

int main() {
  setvbuf(stdout, nullptr, _IONBF, 0);
  test_24h_caben_en_2880();
  test_lleno_pisa_la_mas_vieja_y_cuenta_perdidas();
  test_orden_y_descarte_por_lotes();
  test_si_el_envio_falla_no_se_pierde_nada();
  test_corte_de_24h_conserva_todo_y_uno_mayor_conserva_las_ultimas_24h();
  test_seq_es_estable_ante_reinicios();
  test_alarma_suena_a_los_15min_y_se_apaga_al_bajar();
  test_alarma_no_suena_por_una_apertura_breve();
  test_lectura_se_redondea_y_no_se_trunca();
  test_error_de_ds18b20_no_se_guarda();
  test_dht11_rechaza_nan_y_valores_fuera_de_su_rango();
  test_envios_lentos_no_acumulan_atraso();
  test_un_atraso_grande_no_dispara_mediciones_seguidas();
  test_ciclo_aguanta_la_vuelta_de_millis();
  test_clasifica_las_respuestas_del_servidor();
  test_una_lectura_rechazada_no_traba_el_buffer();
  test_despues_de_aislar_la_mala_vuelve_al_lote_completo();
  test_sin_red_o_con_error_del_servidor_no_se_bota_nada();
  test_el_envio_respeta_el_maximo_de_intentos_por_ciclo();
  test_cortes_de_wifi_de_1h_4h_y_24h_no_pierden_lecturas();
  test_un_corte_de_25h_pierde_solo_lo_que_no_cabe();
  test_si_se_corta_la_luz_el_buffer_en_ram_se_pierde();
  test_lee_la_regla_que_manda_el_servidor();
  test_una_respuesta_sin_regla_o_mala_no_cambia_nada();
  test_la_alarma_toma_la_regla_nueva_sin_perder_la_cuenta();
  test_lee_el_silencio_que_manda_el_servidor();
  test_confirmar_apaga_el_buzzer_pero_no_el_led_hasta_volver_al_rango();
  test_una_confirmacion_anterior_no_silencia_una_subida_nueva();
  test_con_tolerancia_0_suena_con_la_primera_lectura_sobre_el_limite();
  printf("29 pruebas del firmware OK\n");
  return 0;
}
