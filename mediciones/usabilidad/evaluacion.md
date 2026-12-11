# Evaluación sin usuarios del flujo de confirmación (RNF-U-2)

**Esto es una estimación por modelo y un recorrido experto, no una prueba con usuarios.** La prueba con 3 a 5 personas que pide RNF-U-2 no se ha hecho; el protocolo para hacerla está en `protocolo.md`. Mientras tanto, esta evaluación anticipa si la meta de 90 s es alcanzable y dónde se pierde el tiempo.

## Método

1. Recorrido del flujo en el panel (`servidor/nevvera/static/app.js`), desde que la alerta aparece en Inicio hasta "Registrar acción".
2. Estimación del tiempo con el Keystroke-Level Model (Card, Moran y Newell, 1980): se suma el tiempo de cada operación que exige la pantalla (prepararse, apuntar, tocar, leer y esperar al servidor). Script: `estimacion_klm.py`. Resultados: `resultados_klm.txt` y `.json`.

## Flujo actual

7 toques: Atender alerta > Confirmar recepción > Registrar acción correctiva > causa > acción > Siguiente > Registrar acción.

## Resultado de la estimación

| Escenario | Tiempo estimado | Meta de 90 s |
|---|---|---|
| Usuario habitual (conoce el panel) | 19,2 s | Dentro |
| Primera vez, lectura rápida (200 palabras/min) | 72,3 s | Dentro |
| Primera vez, lectura lenta (120 palabras/min) | 102,3 s | Fuera |
| Primera vez, lectura lenta y 2 errores | 118,3 s | Fuera |

Los toques en sí toman unos 20 s. Lo que decide si se cumple la meta es **la lectura la primera vez**: unas 150 palabras repartidas en el detalle de la alerta (~45) y la pantalla de revisión (~35), sobre todo. Quien ya usó el panel una vez queda muy por debajo de la meta.

## Hallazgos

| N | Hallazgo | Efecto estimado | Estado |
|---|---|---|---|
| H1 | El contador "X s de 90 s" del registro partía al tocar "Registrar acción correctiva", pero el servidor mide `t_conf_s` desde que se abre la alerta. La persona veía menos tiempo del que quedaba registrado. | Mostraba de menos el tiempo de la lectura del detalle (10 a 20 s la primera vez) | Corregido: el contador parte al abrir la alerta (`iniciarAccion` en `app.js`) |
| H2 | "Confirmar recepción" es el botón principal del detalle, aunque registrar la acción ya marca la recepción (`servicio.confirmar`). Quien sabe qué hizo toca un botón de más. | ~2,7 s la primera vez | Abierto: decisión de diseño del equipo. Confirmar primero tiene sentido cuando la persona aún no revisa el equipo, porque detiene el escalamiento. |
| H3 | El detalle de la alerta tiene unas 45 palabras antes de los botones (estado, avisos enviados, plazo de escalamiento). En un celular los botones pueden quedar bajo el gráfico. | ~13 s con lectura rápida, ~22 s con lectura lenta | Abierto: subir los botones sobre el gráfico en pantallas angostas |
| H4 | La pantalla de revisión (paso 3) repite lo elegido y agrega el aviso de privacidad (~35 palabras) antes de "Registrar acción". | ~10 s con lectura rápida, ~17 s con lectura lenta | Abierto: se podría acortar el texto o mostrar el aviso solo la primera vez |

## Limitaciones

- El KLM supone que la persona sabe qué hacer y no se equivoca más allá de los errores modelados. No captura confusiones con el vocabulario, el estrés de una alerta real ni un local con clientes.
- Las palabras por pantalla son un conteo aproximado del texto que arma `app.js` con los datos demo, y los 0,5 s de respuesta del servidor son un supuesto para una red móvil.
- Por eso RNF-U-2 queda **sin validar con usuarios** (pendiente A10 en `docs/defectos.md`).
