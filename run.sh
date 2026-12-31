#!/usr/bin/env bash
# Lance DOUBLONS VIDÉO (Linux / macOS). Au premier lancement, setup.sh est exécuté automatiquement.
#   ./run.sh    ./run.sh "/chemin/vidéos"    ./run.sh --ssd "/chemin"    ./run.sh --comparer A B
#   ./run.sh --no-color "/chemin"    ./run.sh --nettoyer-cache    ./run.sh --help
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VPY="$SCRIPT_DIR/.venv/bin/python"

if [ ! -x "$VPY" ] || ! "$VPY" -c 'import numpy' >/dev/null 2>&1; then
    echo "  Premier lancement : installation de l'environnement Python..."
    "$SCRIPT_DIR/setup.sh"
fi

# pas de cd : les chemins relatifs passés en argument restent valables
exec "$VPY" "$SCRIPT_DIR/video_doublons_optimise.py" "$@"
