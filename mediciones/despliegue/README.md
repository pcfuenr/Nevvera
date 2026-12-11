# Despliegue y reversa (RNF-P-3)

Meta: desplegar una versión nueva en ≤ 15 min y volver a la anterior en ≤ 5 min.

| Archivo | Qué mide | Dónde corre |
|---|---|---|
| `tiempos_ci.py` | Los despliegues reales que hizo el CI en el VPS (solo los jobs cuyo paso `Desplegar` corrió): duración del job `desplegar` y tiempo desde el push a `main` hasta que el servidor responde. Si el run se reintentó, se cuenta desde el reintento. | En el PC, con `gh` autenticado: `python mediciones/despliegue/tiempos_ci.py` |
| `resultados_despliegue.txt` / `.json` | Salida de `tiempos_ci.py`. | |
| `medir_reversa.sh` | La reversa automática (una versión que no arranca, desplegada con el mismo `desplegar.sh` del CI) y la reversa manual (desplegar la versión de `main` previa al último cambio de la app y volver a la actual), con un sondeo cada segundo para medir cuánto no respondió. | En la VM, usuario `nevvera`: `bash ~/nevvera/mediciones/despliegue/medir_reversa.sh` |
| `resultados_reversa.txt` | Salida de `medir_reversa.sh`, copiada desde `~/reversa_FECHA.txt` de la VM. | |

`medir_reversa.sh` deja el panel sin responder 2 a 4 minutos en total: avisar al equipo y no correrlo durante una demo. La versión rota es un commit local de la VM, nunca se sube a GitHub, y el script deja `~/nevvera` en la versión con que partió aunque algo falle. La reversa manual se salta si entre la versión previa y la actual hay migraciones, o si tienen el mismo código de la app (Docker no recrearía el contenedor).

El script toma el mismo candado que `solo_despliegue.sh` (`~/despliegue.lock`): si se mergea un PR mientras se mide, el despliegue del CI espera a que la medición termine. Para eso la copia de `~/bin/solo_despliegue.sh` en la VM tiene que estar al día:

```bash
cp ~/nevvera/servidor/despliegue/solo_despliegue.sh ~/bin/
```

El tiempo total de `tiempos_ci.py` incluye las pruebas del CI y, cuando se mergean varios PR seguidos, la espera en la cola de despliegue (un despliegue a la vez).
