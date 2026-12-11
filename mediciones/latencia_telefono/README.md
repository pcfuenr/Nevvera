# Latencia de alertas hasta el teléfono (T-P5)

Mide la latencia punta a punta de **20 alertas reales** desde que el servidor recibe la lectura que completa la excursión hasta que el mensaje llega al teléfono (requisito 2: `p95 <= 60 s`).

Complementa la medición de carga en `mediciones/carga/` (que solo llegaba hasta el servidor, `p95 0,161 s`), corriendo siempre contra un **servidor local** sin tocar el VPS ni la base de producción.

## Cómo correrlo

1. Configurar en la terminal las variables del canal SMS local (las de la pasarela Android de **T-P1** o Vonage; nunca subir claves ni `.env` al repositorio).
2. Ejecutar desde la raíz del repositorio usando el Python de `servidor/.venv`:

```powershell
# Modo cronómetro (por defecto): presiona Enter apenas suena el SMS en el celular
.\servidor\.venv\Scripts\python.exe mediciones\latencia_telefono\medir_latencia_telefono.py --telefono +56912345678

# Modo hora del celular: ingresa la hora de recepción (HH:MM:SS) que muestra el teléfono
.\servidor\.venv\Scripts\python.exe mediciones\latencia_telefono\medir_latencia_telefono.py --telefono +56912345678 --modo hora

# Prueba en seco sin enviar SMS reales (solo valida el flujo local):
.\servidor\.venv\Scripts\python.exe mediciones\latencia_telefono\medir_latencia_telefono.py --telefono +56912345678 --canal simulado --modo servidor --muestras 3 --pausa 0
```

En modo cronómetro también puedes escribir directamente los segundos medidos en un cronómetro externo (ej. `4.2`), una hora `HH:MM:SS`, o `fallo` si un mensaje no llegó.

## Qué genera

- `resultados_latencia_telefono.json`: detalle por muestra (`latencia_api_s`, `latencia_servidor_s`, `latencia_telefono_s`) y resumen (`p50`, `p95`, `max`, `cumple`).
- `resultados_latencia_telefono.txt`: resumen legible listo para incorporar al informe.
