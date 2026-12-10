#!/usr/bin/env bash
# Comando forzado de la llave de despliegue del CI en ~/.ssh/authorized_keys del VPS.
# Esa llave solo puede recibir el push de main y lanzar el despliegue: no abre una consola.
# Se copia FUERA del repositorio (~/bin), así un push no puede ampliar lo permitido.
set -euo pipefail
case "${SSH_ORIGINAL_COMMAND:-}" in
  "git-receive-pack 'nevvera.git'")
    exec git-receive-pack "$HOME/nevvera.git" ;;
  desplegar)
    # Un despliegue a la vez: comparte el candado con mediciones/despliegue/medir_reversa.sh. Si hay una medición
    # en curso, espera a que termine (como máximo 15 min) en vez de desplegar encima.
    exec 9>"$HOME/despliegue.lock"
    flock -w 900 9 || { echo "Otro despliegue o medición tiene el candado hace 15 min" >&2; exit 1; }
    cd "$HOME/nevvera"
    anterior=$(git rev-parse HEAD)
    git fetch -q origin
    git reset -q --hard origin/main      # sigue a main tal cual; .env y secretos/ no están en git y no se tocan
    exec servidor/despliegue/desplegar.sh "$anterior" ;;
  *)
    echo "Comando no permitido para la llave de despliegue" >&2
    exit 1 ;;
esac
