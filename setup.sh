#!/usr/bin/env bash
# Installation de DOUBLONS VIDÉO (Linux / macOS) : vérifie Python et ffmpeg, crée .venv, installe les paquets.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo
echo "  ==== Installation de DOUBLONS VIDÉO ===="
echo

# ---- 1. Python 3.10 ou plus récent ----
PY=""
for candidat in python3 python; do
    if command -v "$candidat" >/dev/null 2>&1 &&
       "$candidat" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        PY="$candidat"
        break
    fi
done
if [ -z "$PY" ]; then
    echo "  [ERREUR] Python 3.10 ou plus récent est introuvable, ou la version installée est trop ancienne." >&2
    echo "           Debian/Ubuntu : sudo apt install python3 python3-venv" >&2
    echo "           Fedora        : sudo dnf install python3" >&2
    echo "           macOS         : brew install python" >&2
    exit 1
fi
echo "  [OK] Python $("$PY" -c 'import sys; print(sys.version.split()[0])')  -  commande : $PY"

# ---- 2. ffmpeg et ffprobe : simple avertissement, l'installation continue ----
if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
    echo "  [OK] ffmpeg et ffprobe trouvés"
    if ! grep -qi chromaprint < <(ffmpeg -hide_banner -muxers 2>/dev/null); then
        echo "  [ATTENTION] Ce ffmpeg ne gère pas Chromaprint : comparaison sur l'image seulement."
        echo "              Installe une version complète (macOS : brew install ffmpeg ; Linux : paquet ffmpeg de la distribution)."
    fi
else
    echo "  [ATTENTION] ffmpeg ou ffprobe est introuvable : le script en a besoin pour analyser les vidéos."
    echo "              Debian/Ubuntu : sudo apt install ffmpeg"
    echo "              Fedora        : sudo dnf install ffmpeg"
    echo "              macOS         : brew install ffmpeg"
    echo "              L'installation de Python continue quand même."
fi

# ---- 3. Environnement .venv : créé s'il manque, recréé s'il est cassé ----
if [ -e .venv ] && ! { [ -x .venv/bin/python ] && .venv/bin/python -c 'import sys' >/dev/null 2>&1; }; then
    echo "  [INFO] .venv est abîmé : il est recréé."
    rm -rf .venv
fi
if [ ! -x .venv/bin/python ]; then
    echo "  [...] Création de l'environnement .venv"
    if ! "$PY" -m venv .venv; then
        rm -rf .venv
        echo "  [ERREUR] Impossible de créer .venv. Debian/Ubuntu : sudo apt install python3-venv" >&2
        exit 1
    fi
fi
echo "  [OK] Environnement .venv prêt"

# ---- 4. Paquets Python ----
echo "  [...] Installation des paquets : numpy, wcwidth"
if ! .venv/bin/python -m pip install --quiet --disable-pip-version-check --upgrade pip ||
   ! .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt ||
   ! .venv/bin/python -c 'import numpy, wcwidth' >/dev/null 2>&1; then
    echo "  [ERREUR] L'installation des paquets a échoué. Vérifie la connexion Internet puis relance ./setup.sh" >&2
    exit 1
fi
echo "  [OK] Paquets installés (numpy $(.venv/bin/python -c 'import numpy; print(numpy.__version__)'))"
echo
echo "  Installation terminée. Lance : ./run.sh   (ou ./run.sh \"/chemin/des/vidéos\")"
echo
