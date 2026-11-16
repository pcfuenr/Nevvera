#!/usr/bin/env bash
# Reconstruye el servidor con la versión que ya está en ~/nevvera (la deja ahí solo_despliegue.sh).
# Uso: desplegar.sh <commit anterior>. Si el servidor no responde, vuelve a ese commit y falla (el CI queda en rojo).
set -euo pipefail

anterior="$1"
cd "$HOME/nevvera/servidor"
echo "Desplegando $(git log --oneline -1)"
set -a; . ./.env; set +a              # NEVVERA_DOMINIO y el resto de la configuración
compose() { docker compose -f docker-compose.yml -f docker-compose.produccion.yml --profile respaldo "$@"; }
salud() { curl -fsS --retry 20 --retry-delay 3 --retry-all-errors "https://$NEVVERA_DOMINIO/api/salud" >/dev/null; }

compose up -d --build
if salud; then
  docker image prune -f >/dev/null
  echo "Listo: https://$NEVVERA_DOMINIO responde"
else
  echo "El servidor no responde. Vuelvo a $anterior" >&2
  git reset -q --hard "$anterior"
  compose up -d --build
  exit 1
fi
