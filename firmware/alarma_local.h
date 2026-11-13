// Alarma local del nodo: suena sin internet cuando el equipo lleva más de `tolerancia_s` sobre su límite.
// Es la misma regla de excursión del servidor (5°C por 15min), pero vive en el nodo.
#pragma once
#include <stdint.h>

class AlarmaLocal {
 public:
  AlarmaLocal(int16_t limite_centi, uint32_t tolerancia_s) : limite_(limite_centi), tol_(tolerancia_s) {}
  // Devuelve true si el buzzer debe sonar.
  bool actualizar(uint32_t ts, int16_t centi) {
    if (centi > limite_) {
      if (!sobre_) { sobre_ = true; desde_ = ts; }
    } else {
      sobre_ = false;
    }
    return sobre_ && (ts - desde_) >= tol_;
  }

 private:
  int16_t limite_;
  uint32_t tol_, desde_ = 0;
  bool sobre_ = false;
};
