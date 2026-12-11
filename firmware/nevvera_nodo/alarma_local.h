// Alarma local del nodo: suena sin internet cuando el equipo lleva más de `tolerancia_s` sobre su límite.
// Es la misma regla de excursión del servidor, pero vive en el nodo. Parte con LIMITE_CENTI y TOLERANCIA_S de
// config.h y se actualiza con la regla que el servidor manda en cada respuesta (regla_remota.h).
#pragma once
#include <stdint.h>

class AlarmaLocal {
 public:
  AlarmaLocal(int16_t limite_centi, uint32_t tolerancia_s) : limite_(limite_centi), tol_(tolerancia_s) {}
  // Devuelve true si la alarma está activa (el LED se enciende). El buzzer, además, puede estar silenciado (buzzer()).
  bool actualizar(uint32_t ts, int16_t centi) {
    if (centi > limite_) {
      if (!sobre_) { sobre_ = true; desde_ = ts; }
    } else {
      sobre_ = false;
      silenciada_ = false;           // el silencio vale solo para esta excursión: la próxima vuelve a sonar
    }
    activa_ = sobre_ && (ts - desde_) >= tol_;
    return activa_;
  }
  // Alguien confirmó en el panel la recepción de la excursión en curso ("silenciar" en la respuesta del servidor):
  // el buzzer se apaga hasta que la temperatura vuelva al rango. Sin internet no llega y el buzzer sigue sonando.
  void silenciar(bool silencio) { silenciada_ = silencio && sobre_; }
  bool buzzer() const { return activa_ && !silenciada_; }
  bool silenciada() const { return silenciada_; }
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
  bool sobre_ = false, activa_ = false, silenciada_ = false;
};
