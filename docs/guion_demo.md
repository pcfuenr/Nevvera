# Guion de la demo (T-R3)

La demo muestra el ciclo completo con el nodo real contra el VPS: la temperatura sube, llega la alerta al teléfono, alguien la confirma y registra la acción, la temperatura vuelve y la alerta se cierra sola. Todo queda en la bitácora y en el reporte.

**Ojo con los tiempos.** La excursión alerta recién cuando la temperatura lleva sobre el límite el tiempo de tolerancia del equipo (5 min en la regla de la demo). Por eso la falla se provoca en el **minuto 0–2** y la alerta se muestra cerca del **minuto 8**. Lo que va entremedio se usa para presentar el panel.

Tiempos del servidor (`servidor/nevvera/config.py`): escalamiento a los 10 min si nadie confirma la recepción; la excursión se resuelve con 5 min seguidos bajo el límite; un aviso de persistencia si sigue alta 15 min después de registrar la acción; "sin datos" a los 5 min sin lecturas.

## Antes de empezar (30 min antes)

| Qué | Cómo se comprueba |
|---|---|
| El VPS tiene la última versión de `main` y responde | `https://DOMINIO/api/salud` responde y el último despliegue del CI está en verde. Ensayar con lo que esté en `main` ese día. |
| El nodo real envía por el hotspot de 2,4 GHz | En el panel, su equipo muestra lecturas de hace menos de 1 min. |
| **No hay alertas abiertas** | En el panel, Alertas vacío. Si hay alguna, confirmarla y registrar la acción ("Preparación de la demo"); las de excursión se cierran solas tras 5 min bajo el límite. Empezar con alertas viejas abiertas confunde la demo y dispara escalamientos. |
| Los equipos que no se usan no molestan | Pausar los equipos sin nodo para que no alerten "sin datos" en medio de la demo (Local → Configurar → Pausar). |
| Los avisos llegan al teléfono de la demo | El aviso va al encargado del turno de esa hora (turno 1 de 8 a 20 h, hora de Santiago; si no hay, al dueño). Esa persona tiene teléfono, consentimiento de WhatsApp y, si se muestra SMS, también el de SMS (cada canal pide el suyo). Mandar una prueba el día anterior. |
| El sensor está estable bajo el límite | Sensor en hielo al menos 10 min antes, para que la temperatura esté bajo 5 °C y no haya una excursión anterior sin resolver. |
| Plan B listo | Notebook con `docker compose up` en modo demo y el simulador (T-B3), por si falla internet o el VPS. |

## Guion minuto a minuto

| Minuto | Qué se hace | Qué se muestra |
|---|---|---|
| 0–2 | **Falla a pedido:** sacar el sensor del hielo y dejarlo al aire (el ambiente está sobre 5 °C). | Panel: estado general, equipos y gráfico en vivo. |
| 2–7 | Mientras sube y corre la tolerancia, presentar el panel. | Gráfico del equipo pasando el límite; reglas por equipo (límite y tolerancia); historial y bitácora. |
| ≈ 7–8 | El servidor abre la alerta y manda el aviso. | **El teléfono recibe el WhatsApp (y el SMS si está activo).** En el panel aparece la alerta abierta. |
| 8–10 | Abrir la alerta, **Confirmar recepción** (detiene el escalamiento) y registrar causa y acciones. Volver el sensor al hielo. | Detalle de la alerta y el tiempo de confirmación. |
| 10–15 | Esperar la recuperación (5 min seguidos bajo el límite). Mientras, mostrar el reporte. | Historial: reporte CSV con su SHA-256, verificación de la bitácora encadenada. |
| ≈ 15 | La alerta se cierra sola. | Alerta resuelta, con todo el ciclo en la bitácora. |

Si sobra tiempo: mostrar el escalamiento dejando una alerta sin confirmar 10 min (llega el aviso al dueño y al encargado del otro turno), o desconectar el nodo para la alerta "sin datos" (5 min).

## Plan B: falla con el simulador

Si el nodo real no está disponible, la misma falla se provoca con el simulador contra el Docker local (o contra el VPS con los tokens de los nodos):

```bash
python simulador/simulador_nodos.py --escenario normal --vivo         # deja corriendo, una lectura cada 30 s
python simulador/control.py vitrina-carnes 7.5                        # minuto 0–2: la vitrina de carnes sube a 7,5 °C
python simulador/control.py vitrina-carnes normal                     # minuto 8–10: vuelve a lo normal
```

El simulador aplica el cambio en su siguiente ciclo (≤ 30 s). Los tiempos del guion son los mismos.

## Ensayos

Ensayar al menos 2 veces con cronómetro, con lo que esté en `main`. Anotar aquí cada ensayo:

| Fecha | Versión (`main`) | Sensor sobre 5 °C (min desde que sale del hielo) | Alerta en el teléfono (min) | Cierre automático (min) | Problemas |
|---|---|---|---|---|---|
| | | | | | |
| | | | | | |
