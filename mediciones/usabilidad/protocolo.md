# Prueba con usuarios: confirmar una alerta en 90 s (RNF-U-2)

Mientras no se haga esta prueba, hay una estimación por modelo (KLM) y un recorrido experto del flujo en `evaluacion.md`. No reemplazan a la prueba.

Meta: una persona que recibe una alerta en el celular la confirma en 90 s o menos. Se prueba con 3 a 5 personas, idealmente al menos una que trabaje en una carnicería o pescadería. Se cronometra a cada una, se anotan los errores y los comentarios, y se corrige en el panel lo que se pueda.

## Qué se necesita

- Un computador con una instancia exclusiva de demostración (`docker compose -p nevvera-usabilidad up` en `servidor/`, con `NEVVERA_DEV=1` y claves demo). No usar el VPS: la prueba crea alertas y lecturas falsas. Los puertos 8000 y 8443 deben estar libres.
- El celular de la persona, o uno prestado, en la misma red wifi que el computador.
- Un cronómetro (el del celular de quien dirige la prueba).
- Esta guía y `resultados.csv` abiertos para anotar.

## Antes de cada participante

Cada persona empieza con la base vacía, así todas ven la misma pantalla.

1. En `servidor/`: `docker compose -p nevvera-usabilidad down -v` y luego `docker compose -p nevvera-usabilidad up -d --build`. Esto borra solo los volúmenes del proyecto de prueba; conservar siempre `-p nevvera-usabilidad`. Esperar a que `http://localhost:8000` responda.
2. Averiguar la IP del computador en la red (`ipconfig` en Windows) y abrir en el celular `http://IP:8000`.
3. Iniciar sesión con la clave `encargado1-demo` (encargada de turno), aceptar el aviso de privacidad y dejar el celular en la pantalla de Inicio, sobre la mesa. El inicio de sesión y el aviso no forman parte del tiempo medido.
4. Leerle a la persona el guion (abajo). No mostrarle el panel antes.

## Guion para la persona

> Vas a hacer de encargado de turno de una carnicería. Los refrigeradores tienen un sensor que avisa al celular si algo anda mal. En algún momento va a llegar una alerta: cuando la veas, haz lo que harías en tu trabajo para avisar que la viste y registrar qué hiciste. Supón que revisaste la vitrina y la puerta estaba mal cerrada, y que la cerraste. Te voy a tomar el tiempo, pero lo que se evalúa es la aplicación, no a ti. Si te quedas atascado, dilo en voz alta; no te voy a ayudar salvo que lo pidas.

## Durante la prueba

1. En el computador, desde la raíz del repo: `python mediciones/usabilidad/disparar_alerta.py disparar`. Crea una alerta de excursión en la vitrina de carnes (16 min a 7 °C) y sigue enviando lecturas cada 30 s. No cerrar la ventana hasta terminar.
2. **Iniciar el cronómetro cuando la alerta aparece en la pantalla del celular** (el panel se actualiza cada 5 s).
3. No hablar ni señalar. Anotar en silencio cada error: tocar algo que no lleva a confirmar, volver atrás, dudar más de 10 s sin tocar nada, o elegir una causa o acción que no corresponde al guion.
4. **Detener el cronómetro cuando la persona toca "Registrar acción"** y el panel muestra que quedó registrada.
5. Si a los 3 min no ha terminado, o pide ayuda, ayudarla y anotar `completo` o `ayuda` según corresponda.
6. En el computador: Ctrl+C para detener el envío, y luego `python mediciones/usabilidad/disparar_alerta.py resultado`. Anotar el `t_conf_s` que midió el servidor (desde que abrió la alerta hasta que registró la acción).

## Preguntas al terminar (2 a 3 min)

1. ¿Qué fue lo más difícil o lo que más te hizo dudar?
2. ¿Había algo en la pantalla que no entendiste?
3. Del 1 al 5, ¿qué tan fácil fue? ¿Lo usarías en tu trabajo?
4. (Si trabaja en el rubro) ¿Qué causa o acción echaste de menos en las listas?

## Qué anotar en `resultados.csv`

Una fila por persona. No anotar nombres ni datos de contacto: cada persona es `P1`, `P2`, etc. (Ley 21.719, minimización).

| Columna | Valor |
|---|---|
| `participante` | P1, P2, ... |
| `fecha` | AAAA-MM-DD |
| `perfil` | Por ejemplo "carnicería", "pescadería", "estudiante", "sin experiencia en el rubro" |
| `dispositivo` | Modelo o tipo de celular y navegador |
| `t_cronometro_s` | Segundos del cronómetro, desde que aparece la alerta hasta "Registrar acción" |
| `t_conf_s_servidor` | El `t_conf_s` que muestra `disparar_alerta.py resultado` |
| `completo` | `si` si llegó a registrar la acción, `no` si no |
| `ayuda` | `si` si hubo que ayudarle, `no` si lo hizo sola |
| `errores` | Cantidad de errores anotados en el paso 3 |
| `comentarios` | Respuestas a las preguntas y lo observado, entre comillas si tiene comas |

## Resultado

Con todas las filas anotadas, desde la raíz del repo:

```
python mediciones/usabilidad/analizar.py
```

Escribe `resultados_usabilidad.txt` y `resultados_usabilidad.json` en esta carpeta. La meta se cumple si las 3 a 5 personas confirman en 90 s o menos sin ayuda. Quien no termina o necesita ayuda cuenta como un caso que no cumple.

## Después

- Revisar los errores repetidos y los comentarios. Lo que se pueda arreglar en el panel (`servidor/nevvera/static/`) se corrige en el mismo PR, y se anota qué se cambió y por qué en la sección siguiente.
- Si se corrige algo importante, conviene repetir la prueba con una persona nueva para confirmar que ayudó.

## Correcciones hechas a partir de la prueba

Pendiente: se completa después de la prueba. Las correcciones que salieron de la evaluación sin usuarios están en `evaluacion.md`.
