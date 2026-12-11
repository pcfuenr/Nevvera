#!/usr/bin/env bash
# Mide la reversa del despliegue en el VPS (RNF-P-3, meta <= 5 min). Corre en la VM, como el usuario nevvera:
#     bash ~/nevvera/mediciones/despliegue/medir_reversa.sh
#
# 1. Reversa automática: despliega una versión que no arranca (un commit local, nunca se sube a GitHub) con el mismo
#    servidor/despliegue/desplegar.sh que usa el CI, y cronometra hasta que vuelve a responder la versión anterior.
# 2. Reversa manual: despliega de verdad la versión previa de la app, como se haría a mano si una versión pasa
#    /api/salud pero trae un error, y cronometra hasta que responde. Después vuelve a la actual y también lo
#    cronometra. La versión previa es la de main antes del último merge que cambió la app (servidor/nevvera,
#    requirements.txt o Dockerfile): si el código fuera igual, Docker no recrea el contenedor y no se mide nada.
#    Se salta si entre las dos versiones hay migraciones: bajar el código con la base ya migrada no arranca.
# Un sondeo cada segundo a https://DOMINIO/api/salud, con marca de tiempo, mide cuánto tiempo no respondió.
#
# Toma el mismo candado que solo_despliegue.sh (~/despliegue.lock): si el CI quiere desplegar mientras se mide,
# espera a que la medición termine, y la medición no parte si hay un despliegue en curso.
#
# ATENCIÓN: deja el panel sin responder 2 a 4 minutos en total. Avisar al equipo y no correrlo durante una demo.
# El resultado queda en ~/reversa_FECHA.txt; copiarlo a mediciones/despliegue/resultados_reversa.txt.
set -euo pipefail

cd "$HOME/nevvera"
exec 9>"$HOME/despliegue.lock"
flock -n 9 || { echo "Hay un despliegue en curso (candado ~/despliegue.lock): probar en unos minutos." >&2; exit 1; }
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Hay cambios sin commit en ~/nevvera: no se mide para no perderlos." >&2
  exit 1
fi
set -a; . servidor/.env; set +a
url="https://$NEVVERA_DOMINIO/api/salud"
curl -fsS -m 5 "$url" >/dev/null || { echo "El servidor no responde antes de medir: no se mide." >&2; exit 1; }

anterior=$(git rev-parse HEAD)
app="servidor/nevvera servidor/requirements.txt servidor/Dockerfile"
ultimo_cambio=$(git log --first-parent -1 --format=%H "$anterior" -- $app)
previa=$(git rev-parse "$ultimo_cambio^1")
salida="$HOME/reversa_$(date +%Y%m%d_%H%M%S).txt"
sondeo=$(mktemp)
rota=""

responde() { curl -fsS -m 2 "$url" >/dev/null 2>&1; }
esperar() {                                # hasta que responda, como máximo 10 min
  for _ in $(seq 600); do responde && return 0; sleep 1; done
  return 1
}
caido_s() {                                # segundos sin respuesta entre dos marcas: del primer fallo al primer ok
  awk -v a="$1" -v b="$2" '$1 >= a && $1 <= b {
      if ($2 == "caido" && !ini) ini = $1
      if ($2 == "ok" && ini && !fin) fin = $1
    } END { if (!ini) print 0; else print (fin ? fin : b) - ini }' "$sondeo"
}
desplegar_version() {                      # deja ~/nevvera en $1 y lo despliega; si no responde, desplegar.sh vuelve a $2
  git reset -q --hard "$1"
  servidor/despliegue/desplegar.sh "$2"
}
recreado() {                               # "sí" si el contenedor de la app partió después de la marca $1
  local id inicio
  id=$(docker ps -q --filter label=com.docker.compose.service=app | head -1) || true
  inicio=$(docker inspect -f '{{.State.StartedAt}}' "$id" 2>/dev/null | xargs -r date +%s -d 2>/dev/null) || true
  if [ -z "$inicio" ]; then echo "?"; elif [ "$inicio" -ge "$1" ]; then echo "sí"; else echo "NO"; fi
}
dejar_como_estaba() {                      # pase lo que pase, ~/nevvera termina en la versión con que partió
  kill "$pid" 2>/dev/null || true
  rm -f "$sondeo"
  # Con el candado tomado ningún despliegue del CI pudo cambiar HEAD; igual solo se corrigen los commits que puso
  # este script (la falla simulada o la versión previa), nunca uno que no conoce.
  actual=$(git rev-parse HEAD)
  if [ "$actual" = "$rota" ] || [ "$actual" = "$previa" ]; then
    desplegar_version "$anterior" "$anterior" || true
  elif [ "$actual" != "$anterior" ]; then
    echo "ATENCIÓN: ~/nevvera quedó en $actual, que no puso este script. Revisar a mano." >&2
  fi
}

( exec 9>&-                                # el sondeo no se queda con el candado
  while :; do
    if responde; then echo "$(date +%s) ok"; else echo "$(date +%s) caido"; fi >> "$sondeo"
    sleep 1
  done ) &
pid=$!
trap dejar_como_estaba EXIT

# 1. Reversa automática con una versión que no arranca. Sale en la primera línea de main.py, antes de crear la app,
#    así no toca la base ni manda avisos.
sed -i '1i raise SystemExit("Falla simulada para medir la reversa (mediciones/despliegue)")' servidor/nevvera/main.py
git -c user.name=medicion -c user.email=medicion@localhost commit -q -am "Falla simulada para medir la reversa"
rota=$(git rev-parse HEAD)
t0=$(date +%s)
if servidor/despliegue/desplegar.sh "$anterior"; then
  auto="NO volvió atrás: desplegar.sh aceptó la versión rota"
else
  auto="volvió sola a la versión anterior"
fi
esperar || auto="$auto, pero no volvió a responder en 10 min"
t1=$(date +%s)
[ "$(git rev-parse HEAD)" = "$anterior" ] || auto="$auto (quedó en otro commit)"
sleep 5

# 2. Reversa manual: desplegar la versión previa de la app y después volver a la actual.
if [ -n "$(git diff --name-only "$previa" "$anterior" -- servidor/nevvera/migraciones)" ]; then
  manual="no se midió: entre $(git rev-parse --short "$previa") y $(git rev-parse --short "$anterior") hay migraciones"
  t2=0; t3=0; t4=0; t5=0
elif git diff --quiet "$previa" "$anterior" -- $app; then
  manual="no se midió: $(git rev-parse --short "$previa") tiene el mismo código de la app que la actual"
  t2=0; t3=0; t4=0; t5=0
else
  t2=$(date +%s)
  desplegar_version "$previa" "$anterior" >/dev/null
  esperar
  t3=$(date +%s)
  ida=$(recreado "$t2")
  sleep 5
  t4=$(date +%s)
  desplegar_version "$anterior" "$previa" >/dev/null
  esperar
  t5=$(date +%s)
  vuelta=$(recreado "$t4")
  manual="a $(git log --oneline -1 "$previa"): $((t3 - t2)) s, sin responder ≈ $(caido_s "$t2" "$t3") s (contenedor recreado: $ida)"
  manual="$manual"$'\n'"   De vuelta a la actual: $((t5 - t4)) s, sin responder ≈ $(caido_s "$t4" "$t5") s (contenedor recreado: $vuelta)"
fi
sleep 3

{
  echo "Reversa del despliegue en el VPS (RNF-P-3, meta <= 5 min). Medido en la VM el $(date '+%d/%m/%Y %H:%M') sobre $(git log --oneline -1 "$anterior")."
  echo ""
  echo "1. Reversa automática (versión que no arranca, desplegar.sh del CI): $auto."
  echo "   Desde el despliegue de la versión rota hasta que responde la anterior: $((t1 - t0)) s"
  echo "   Sin responder: ≈ $(caido_s "$t0" "$t1") s (incluye ~60 s que desplegar.sh espera a /api/salud antes de volver atrás)"
  echo "2. Reversa manual (desplegar la versión previa de la app) $manual"
  echo ""
  if [ $((t1 - t0)) -le 300 ] && [ $((t3 - t2)) -le 300 ] && [ $((t5 - t4)) -le 300 ]; then
    if [ "$t2" -eq 0 ]; then
      echo "Resultado: CUMPLE la meta de reversa, solo para la automática (la manual no se midió)."
    else
      echo "Resultado: CUMPLE la meta de reversa."
    fi
  else
    echo "Resultado: NO CUMPLE la meta de reversa."
  fi
  echo "En producción la reversa manual además necesita revertir el commit en GitHub; si no, el próximo despliegue del CI vuelve a subir la versión con error."
} | tee "$salida"
echo "Guardado en $salida"
