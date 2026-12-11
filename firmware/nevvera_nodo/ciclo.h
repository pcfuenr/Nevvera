// Ciclo de medición con millis(). C++ puro, sin Arduino, así se prueba en el PC.
#pragma once
#include <stdint.h>

// Dice si toca medir. Si toca, corre `marca_ms` un paso exacto, así un envío lento no atrasa el ciclo siguiente.
// Si el atraso ya pasa de un paso (por ejemplo, un envío largo tras un corte), vuelve a partir desde `ahora_ms`
// en vez de medir varias veces seguidas para ponerse al día. La resta sin signo aguanta la vuelta de millis().
inline bool toca_medir(uint32_t ahora_ms, uint32_t* marca_ms, uint32_t paso_ms) {
  uint32_t pasado = ahora_ms - *marca_ms;
  if (pasado < paso_ms) return false;
  if (pasado >= 2 * paso_ms) *marca_ms = ahora_ms;
  else *marca_ms += paso_ms;
  return true;
}
