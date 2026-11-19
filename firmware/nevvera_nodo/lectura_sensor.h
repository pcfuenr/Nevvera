// Validación y conversión de la lectura del sensor a centésimas de grado. C++ puro, sin Arduino, así se prueba en el PC.
// Una lectura fuera del rango que el sensor mide de verdad es un error de lectura y no se guarda.
#pragma once
#include <math.h>
#include <stdint.h>

struct RangoSensor {
  float min_c, max_c;
};

// DS18B20: -55 a 125 °C (el -127 que devuelve la biblioteca al fallar queda fuera).
static const RangoSensor RANGO_DS18B20 = {-55.0f, 125.0f};
// DHT11: 0 a 50 °C, ±2 °C. No mide bajo cero: no sirve para congeladores.
static const RangoSensor RANGO_DHT11 = {0.0f, 50.0f};

// Devuelve false si la lectura no es válida (NaN o fuera de rango). Si es válida, deja en `centi` el valor redondeado.
inline bool a_centi(float t, RangoSensor rango, int16_t* centi) {
  if (isnan(t) || t < rango.min_c || t > rango.max_c) return false;
  *centi = (int16_t)lroundf(t * 100.0f);
  return true;
}
