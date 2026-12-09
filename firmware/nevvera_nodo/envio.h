// Envío del buffer por lotes y qué hacer con la respuesta del servidor. C++ puro, sin Arduino, así se prueba en el PC.
#pragma once
#include <stddef.h>
#include "buffer_circular.h"

enum class Respuesta { CONFIRMADO, REINTENTAR, RECHAZADO };

// 200: el servidor guardó el lote. 401 (token), 408, 429, 5xx o sin red (código negativo): se reintenta después,
// sin perder nada. Cualquier otro 4xx (422 por una hora adelantada, 413, 400) no se arregla reintentando igual.
inline Respuesta clasificar(int codigo) {
  if (codigo == 200) return Respuesta::CONFIRMADO;
  if (codigo >= 400 && codigo < 500 && codigo != 401 && codigo != 408 && codigo != 429) return Respuesta::RECHAZADO;
  return Respuesta::REINTENTAR;
}

// Si el servidor rechaza un lote, lo parte a la mitad hasta dar con la lectura mala, la descarta y sigue con el
// resto. Así una lectura mala no deja el buffer trabado para siempre.
class EnvioPorLotes {
 public:
  explicit EnvioPorLotes(size_t max) : max_(max), tam_(max) {}

  // `post(lote, n)` hace el POST y devuelve el código HTTP. Hace a lo más `intentos` envíos por llamada para no
  // atrasar la medición siguiente. Devuelve el último código.
  template <size_t N, typename Enviar>
  int enviar(BufferCircular<N>& buffer, Lectura* lote, Enviar&& post, int intentos) {
    int codigo = 0;
    while (buffer.cantidad() > 0 && intentos-- > 0) {
      size_t n = buffer.leer_lote(lote, tam_);
      codigo = post(lote, n);
      Respuesta r = clasificar(codigo);
      if (r == Respuesta::REINTENTAR) break;
      if (r == Respuesta::CONFIRMADO) {
        buffer.descartar(n);
      } else if (n == 1) {
        ultima_rechazada_ = lote[0];
        rechazadas_++;
        buffer.descartar(1);
        tam_ = max_;                      // aislada la mala, vuelve al lote completo
      } else {
        tam_ = (n + 1) / 2;
      }
    }
    return codigo;
  }

  size_t rechazadas() const { return rechazadas_; }
  const Lectura& ultima_rechazada() const { return ultima_rechazada_; }

 private:
  size_t max_, tam_, rechazadas_ = 0;
  Lectura ultima_rechazada_{0, 0, 0};
};
