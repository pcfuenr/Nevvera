#!/usr/bin/env bash
# Mide la reversa del despliegue en el VPS (RNF-P-3, meta <= 5 min). Corre en la VM, como el usuario nevvera:
#     bash ~/nevvera/mediciones/despliegue/medir_reversa.sh
#
# 1. Reversa automática: despliega una versión que no arranca (un commit local, nunca se sube a GitHub) con el mismo
#    servidor/despliegue/desplegar.sh que usa el CI, y cronometra hasta que vuelve a responder la versión anterior.
# 2. Reversa manual: vuelve a desplegar la versión actual, como se haría a mano si una versión pasa /api/salud pero
#    trae un error, y cronometra hasta que responde.
# Un sondeo cada segundo a https://DOMINIO/api/salud mide cuánto tiempo no respondió.
#
# ATENCIÓN: deja el panel sin responder 1 a 2 minutos. Avisar al equipo y no correrlo durante una demo.
# El resultado queda en ~/reversa_FECHA.txt; copiarlo a mediciones/despliegue/resultados_reversa.txt.
set -euo pipefail

cd "$HOME/nevvera"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Hay cambios sin commit en ~/nevvera: no se mide para no perderlos." >&2
  exit 1
fi
set -a; . servidor/.env; set +a
url="https://$NEVVERA_DOMINIO/api/salud"
curl -fsS -m 5 "$url" >/dev/null || { echo "El servidor no responde antes de medir: no se mide." >&2; exit 1; }

anterior=$(git rev-parse HEAD)
salida="$HOME/reversa_$(date +%Y%m%d_%H%M%S).txt"
sondeo=$(mktemp)

responde() { curl -fsS -m 2 "$url" >/dev/null 2>&1; }
esperar() {                                # hasta que responda, como máximo 10 min
  for _ in $(seq 600); do responde && return 0; sleep 1; done
  return 1
}
caido_s() {                                # segundos sin respuesta en el sondeo, entre dos marcas de tiempo
  awk -v a="$1" -v b="$2" '$1 >= a && $1 <= b && $2 == "caido" {n++} END {print n + 0}' "$sondeo"
}
dejar_como_estaba() {                      # pase lo que pase, ~/nevvera termina en la versión anterior
  kill "$pid" 2>/dev/null || true
  if [ "$(git rev-parse HEAD)" != "$anterior" ]; then
    git reset -q --hard "$anterior"
    servidor/despliegue/desplegar.sh "$anterior" || true
  fi
}

( while :; do
    if responde; then echo "$(date +%s) ok"; else echo "$(date +%s) caido"; fi >> "$sondeo"
    sleep 1
  done ) &
pid=$!
trap dejar_como_estaba EXIT

# 1. Reversa automática con una versión que no arranca
echo 'raise SystemExit("Falla simulada para medir la reversa (mediciones/despliegue)")' >> servidor/nevvera/main.py
git -c user.name=medicion -c user.email=medicion@localhost commit -q -am "Falla simulada para medir la reversa"
t0=$(date +%s)
if servidor/despliegue/desplegar.sh "$anterior"; then
  auto="NO volvió atrás: desplegar.sh aceptó la versión rota"
else
  auto="volvió sola a la versión anterior"
fi
esperar || auto="$auto, pero no volvió a responder en 10 min"
t1=$(date +%s)
[ "$(git rev-parse HEAD)" = "$anterior" ] || auto="$auto (quedó en otro commit)"

# 2. Reversa manual: volver a desplegar la versión anterior
sleep 5
t2=$(date +%s)
servidor/despliegue/desplegar.sh "$anterior" >/dev/null
esperar
t3=$(date +%s)
sleep 3

{
  echo "Reversa del despliegue en el VPS (RNF-P-3, meta <= 5 min). Medido en la VM el $(date '+%d/%m/%Y %H:%M') sobre $(git log --oneline -1 "$anterior")."
  echo ""
  echo "1. Reversa automática (versión que no arranca, desplegar.sh del CI): $auto."
  echo "   Desde el despliegue de la versión rota hasta que responde la anterior: $((t1 - t0)) s"
  echo "   Sin responder: ≈ $(caido_s "$t0" "$t1") s (incluye ~60 s que desplegar.sh espera a /api/salud antes de volver atrás)"
  echo "2. Reversa manual (volver a desplegar la versión anterior): $((t3 - t2)) s, sin responder ≈ $(caido_s "$t2" "$t3") s"
  echo ""
  if [ $((t1 - t0)) -le 300 ] && [ $((t3 - t2)) -le 300 ]; then echo "Resultado: CUMPLE la meta de reversa."
  else echo "Resultado: NO CUMPLE la meta de reversa."; fi
} | tee "$salida"
echo "Guardado en $salida"
