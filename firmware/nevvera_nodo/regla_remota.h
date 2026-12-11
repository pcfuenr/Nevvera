// Lee la regla del equipo que manda el servidor al responder POST /api/lecturas, por ejemplo
// {"aceptadas":1,...,"regla":{"limite_c":30.0,"tolerancia_min":1}}. C++ puro, sin bibliotecas, así se prueba en el PC.
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// Busca `clave` (con sus comillas) desde `desde` y deja en `valor` el número que viene después de los dos puntos.
inline bool leer_numero(const char* desde, const char* clave, float* valor) {
  const char* p = strstr(desde, clave);
  if (!p) return false;
  p += strlen(clave);
  while (*p == ' ') p++;
  if (*p++ != ':') return false;
  char* fin;
  float v = strtof(p, &fin);
  if (fin == p || isnan(v)) return false;
  *valor = v;
  return true;
}

// Lee "silenciar":true de la respuesta: alguien confirmó en el panel la recepción de la excursión en curso.
// Cualquier otra cosa (false, ausente en un servidor antiguo, cuerpo cortado) se toma como no silenciar.
inline bool leer_silencio(const char* json) {
  const char* p = json ? strstr(json, "\"silenciar\"") : nullptr;
  if (!p) return false;
  p += strlen("\"silenciar\"");
  while (*p == ' ') p++;
  if (*p++ != ':') return false;
  while (*p == ' ') p++;
  return strncmp(p, "true", 4) == 0;
}

// Devuelve false si la respuesta no trae una regla válida (servidor antiguo, cuerpo cortado o fuera de rango);
// en ese caso la placa sigue con la que tenía.
inline bool leer_regla(const char* json, int16_t* limite_centi, uint32_t* tolerancia_s) {
  const char* r = json ? strstr(json, "\"regla\"") : nullptr;
  float limite, tolerancia;
  if (!r || !leer_numero(r, "\"limite_c\"", &limite) || !leer_numero(r, "\"tolerancia_min\"", &tolerancia))
    return false;
  if (limite < -30 || limite > 40 || tolerancia < 1 || tolerancia > 60) return false;   // los rangos del servidor
  *limite_centi = (int16_t)lroundf(limite * 100.0f);
  *tolerancia_s = (uint32_t)lroundf(tolerancia) * 60;
  return true;
}
