# Despliegue y reversa (RNF-P-3)

Meta: desplegar una versión nueva en ≤ 15 min y volver a la anterior en ≤ 5 min.

| Archivo | Qué mide | Dónde corre |
|---|---|---|
| `tiempos_ci.py` | Los despliegues reales que hizo el CI en el VPS: duración del job `desplegar` y tiempo desde el push a `main` hasta que el servidor responde. | En el PC, con `gh` autenticado: `python mediciones/despliegue/tiempos_ci.py` |
| `resultados_despliegue.txt` / `.json` | Salida de `tiempos_ci.py`. | |
| `medir_reversa.sh` | La reversa automática (una versión que no arranca, desplegada con el mismo `desplegar.sh` del CI) y la reversa manual (volver a desplegar la versión anterior), con un sondeo cada segundo para medir cuánto no respondió. | En la VM, usuario `nevvera`: `bash ~/nevvera/mediciones/despliegue/medir_reversa.sh` |
| `resultados_reversa.txt` | Salida de `medir_reversa.sh`, copiada desde `~/reversa_FECHA.txt` de la VM. | |

`medir_reversa.sh` deja el panel sin responder 1 a 2 minutos: avisar al equipo y no correrlo durante una demo. La versión rota es un commit local de la VM, nunca se sube a GitHub, y el script deja `~/nevvera` en la versión anterior aunque algo falle.

El tiempo total de `tiempos_ci.py` incluye las pruebas del CI y, cuando se mergean varios PR seguidos, la espera en la cola de despliegue (un despliegue a la vez).
