// Buffer circular de lecturas para el nodo. Guarda hasta N lecturas y, si se llena, pisa las más viejas.
// Con una lectura cada 30 s, 2880 son 24 h justas. Es C++ puro, sin Arduino, así se prueba en el PC.
#pragma once
#include <stddef.h>
#include <stdint.h>

// 24 h más 10 min de margen: con 2880 justas, en un corte de 24 h la lectura que se toma al volver la red pisaba
// la más vieja (RNF-D-2 pide 0 pérdidas hasta 24 h). Son unos 240 bytes más de RAM.
static const size_t CAPACIDAD_BUFFER = 2900;

struct Lectura {
  uint32_t seq;      // ts / 30, único por nodo y estable si el nodo se reinicia
  uint32_t ts;       // segundos Unix, de NTP
  int16_t centi;     // temperatura en centésimas de grado, 3,20°C = 320
};

template <size_t N>
class BufferCircular {
 public:
  void agregar(const Lectura& l) {
    datos_[(inicio_ + cuenta_) % N] = l;
    if (cuenta_ < N) {
      cuenta_++;
    } else {
      inicio_ = (inicio_ + 1) % N;   // lleno: se pierde la más vieja
      perdidas_++;
    }
  }
  size_t cantidad() const { return cuenta_; }
  size_t perdidas() const { return perdidas_; }
  // Copia hasta `max` lecturas, de la más vieja a la más nueva, sin sacarlas del buffer.
  size_t leer_lote(Lectura* destino, size_t max) const {
    size_t n = cuenta_ < max ? cuenta_ : max;
    for (size_t i = 0; i < n; i++) destino[i] = datos_[(inicio_ + i) % N];
    return n;
  }
  // Se llama solo cuando el servidor confirmó el lote (HTTP 200). Si el envío falla no se llama y no se pierde nada.
  void descartar(size_t n) {
    if (n > cuenta_) n = cuenta_;
    inicio_ = (inicio_ + n) % N;
    cuenta_ -= n;
  }

 private:
  Lectura datos_[N];
  size_t inicio_ = 0, cuenta_ = 0, perdidas_ = 0;
};
