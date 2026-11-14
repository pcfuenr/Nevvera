// Pruebas en el PC de la lógica del nodo. Compilar y correr desde firmware/test:  g++ -std=c++17 -Wall -o test_firmware test_firmware.cpp && ./test_firmware
#include <assert.h>
#include <stdio.h>
#include "../nevvera_nodo/buffer_circular.h"
#include "../nevvera_nodo/alarma_local.h"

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

int main() {
  test_24h_caben_en_2880();
  test_lleno_pisa_la_mas_vieja_y_cuenta_perdidas();
  test_orden_y_descarte_por_lotes();
  test_si_el_envio_falla_no_se_pierde_nada();
  test_corte_de_24h_conserva_todo_y_uno_mayor_conserva_las_ultimas_24h();
  test_seq_es_estable_ante_reinicios();
  test_alarma_suena_a_los_15min_y_se_apaga_al_bajar();
  test_alarma_no_suena_por_una_apertura_breve();
  printf("8 pruebas del firmware OK\n");
  return 0;
}
