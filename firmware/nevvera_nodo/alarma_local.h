// Alarma local del nodo: suena sin internet cuando el equipo lleva más de `tolerancia_s` sobre su límite.
// Es la misma regla de excursión del servidor, pero vive en el nodo. Parte con LIMITE_CENTI y TOLERANCIA_S de
// config.h y se actualiza con la regla que el servidor manda en cada respuesta (regla_remota.h).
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
  // Cambia la regla sin perder cuánto lleva sobre el límite. Devuelve true si algo cambió.
  bool configurar(int16_t limite_centi, uint32_t tolerancia_s) {
    if (limite_centi == limite_ && tolerancia_s == tol_) return false;
    limite_ = limite_centi;
    tol_ = tolerancia_s;
    return true;
  }
  int16_t limite() const { return limite_; }
  uint32_t tolerancia() const { return tol_; }

 private:
  int16_t limite_;
  uint32_t tol_, desde_ = 0;
  bool sobre_ = false;
};
