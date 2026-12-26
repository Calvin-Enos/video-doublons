# Doublons vidéo

Outil Python en console pour retrouver les **vidéos en double d’après leur contenu** (son et image), garder la version la plus légère et ranger les doublons, les versions « peut-être coupée » et les extraits dans un sous-dossier `_doublons`. Rien n’est déplacé sans confirmation, et **rien n’est jamais supprimé**.

La comparaison ignore le nom, la date et le format du fichier. Elle reconnaît notamment les copies renommées, réencodées, redimensionnées ou recadrées, ainsi que les versions avec intro, logo, sous-titres, bandes noires, piste muette ou autre bande-son.

## Fonctionnalités

- **Copies exactes** : deux fichiers de même taille et de mêmes octets sont identifiés comme doublons certains, même si l’image est trop uniforme pour une comparaison visuelle.
- **Réencodages, recadrages et correspondances audio/visuelles** : FFmpeg extrait les images clés, Chromaprint calcule l’empreinte sonore, et NumPy accélère les comparaisons (dHash, votes, corrélation).
- **Cache SQLite en mode WAL** : les empreintes sont mémorisées dans `empreintes.db`. Une vidéo déjà analysée n’est relue que si sa taille ou sa date a changé. Une vidéo simplement renommée ou déplacée est reconnue.
- **Mode SSD** (`--ssd`) : les gros fichiers (plus de 400 Mo) sont analysés en parallèle. Par défaut, ils sont lus un par un, ce qui convient mieux à un disque dur.
- **Menu console interactif** : analyser un dossier, activer le mode SSD, nettoyer ou vider le cache, quitter. Un chemin collé ou glissé à l’invite est analysé directement.
- **Affichage console affiné** : groupes avec `✓ garder`, `× ranger` et `• laisser`, colonnes alignées, alerte jaune si une meilleure qualité est rangée, extraits triés du plus gros au plus petit (10 à l’écran, `--tout` pour tout afficher). L’affichage s’adapte à la largeur du terminal.
- **Options en ligne de commande** : `--ssd`, `--tout`, `--nettoyer-cache`, `--vider-cache`, `-h` / `--help`.
- **Rangement prudent** : après confirmation, les doublons ordinaires, les versions « peut-être coupée » (plus courtes que ★ de plus de 5 %) et les extraits (moins de 80 % de la vidéo complète) vont dans `_doublons`. Restent en place : la version ★ et les vidéos complètes, les versions plus longues de plus de 5 %, celles avec un autre son (ou avec du son quand ★ est muette), les liens physiques, et les paires « À vérifier ».
- **Scripts clé en main** : `setup.bat` / `run.bat` sous Windows, `setup.sh` / `run.sh` sous Linux et macOS.

Sont reconnus : copies renommées, réencodées, redimensionnées ou changées de format ; ajouts (intro, fin, publicité, logo, sous-titres, bandes noires) ; copies sans son ou avec un autre son (VF/VO, musique remplacée).

Ne sont pas reconnus comme doublons : vidéo accélérée ou ralentie, image en miroir ou fortement zoomée. Si le son est resté le même, ces deux derniers cas apparaissent dans « À vérifier ».

## Prérequis

| Outil | Rôle | Installation |
|---|---|---|
| **Python 3.10+** | Exécuter le script | Windows : `winget install Python.Python.3.13` (ou [python.org](https://www.python.org/downloads/), en cochant « Add python.exe to PATH »). Debian/Ubuntu : `sudo apt install python3 python3-venv`. macOS : `brew install python`. |
| **FFmpeg** et **ffprobe** | Lire les vidéos et extraire les images clés | Windows : `winget install Gyan.FFmpeg`. Debian/Ubuntu : `sudo apt install ffmpeg`. macOS : `brew install ffmpeg`. |
| **Chromaprint** (via FFmpeg) | Empreinte sonore | Inclus dans une version complète de FFmpeg (paquet `ffmpeg` des distributions, build Gyan « full »). Sans Chromaprint, la comparaison se fait sur l’image seulement. |
| **fpcalc** (Chromaprint) | Facultatif | Le script s’appuie sur le muxeur Chromaprint de FFmpeg. L’outil autonome `fpcalc` n’est pas requis. |

Les paquets Python (`numpy>=2`, `wcwidth`) sont listés dans `requirements.txt` et installés automatiquement dans `.venv`.

## Installation et lancement clé en main

Clone le dépôt, puis place-toi à sa racine.

### Windows

1. Double-clique sur `run.bat`. Au premier lancement, l’environnement `.venv` est créé et les paquets sont installés (connexion Internet requise).
2. Un menu s’affiche : colle ou glisse le chemin d’un dossier, ou choisis une option.

Autres façons de lancer :

- glisser un dossier sur `run.bat` : il est analysé directement ;
- `setup.bat` : installe ou répare l’environnement sans rien lancer.

### Linux / macOS

```bash
chmod +x setup.sh run.sh   # si les droits d’exécution ont été perdus
./setup.sh                 # installe ou répare l’environnement, sans rien lancer
./run.sh                   # installe .venv au premier lancement, puis ouvre le menu
./run.sh "/chemin/des/vidéos"
```

Le dossier `.venv` n’est pas fourni dans le dépôt : il dépend du système et est créé sur ta machine. Pour le réparer, supprime `.venv` et relance `run.bat` ou `./run.sh`.

## Utilisation en ligne de commande

Après installation de l’environnement :

```bash
# Windows
run.bat
run.bat "D:\Vidéos"
run.bat --ssd "D:\Vidéos"
run.bat --tout "D:\Vidéos"
run.bat --nettoyer-cache
run.bat --vider-cache
run.bat --help

# Linux / macOS
./run.sh
./run.sh "/chemin/des/vidéos"
./run.sh --ssd "/chemin/des/vidéos"
./run.sh --tout "/chemin/des/vidéos"
./run.sh --nettoyer-cache
./run.sh --vider-cache --ssd "/chemin/des/vidéos"
./run.sh --help
```

Appel direct du script Python (l’environnement `.venv` doit déjà contenir NumPy) :

```bash
.venv/bin/python video_doublons_optimise.py --help
.venv/bin/python video_doublons_optimise.py --ssd "/chemin/des/vidéos"
.venv/bin/python video_doublons_optimise.py --tout "/chemin/des/vidéos"
```

Sous Windows, l’interpréteur de l’environnement est `.venv\Scripts\python.exe`.

| Option | Effet |
|---|---|
| `--ssd` | Vidéos sur SSD : les gros fichiers (> 400 Mo) sont analysés en parallèle |
| `--tout` | Affiche tous les extraits (par défaut, seuls les 10 plus gros sont affichés ; le récapitulatif `.txt` les liste tous) |
| `--nettoyer-cache` | Oublie les vidéos disparues ou modifiées, puis compacte le cache |
| `--vider-cache` | Efface toutes les empreintes mémorisées (tout sera relu) |
| `-h`, `--help` | Affiche l’aide complète |

Seules, les options de cache s’exécutent puis le script se termine. Avec un dossier, le cache est entretenu d’abord, puis le dossier est analysé. Les sous-dossiers sont toujours inclus. Le dossier `_doublons` n’est jamais analysé.

### Menu

| Choix | Action |
|---|---|
| `1` | Analyser un dossier (ou colle directement son chemin) |
| `2` | Activer / désactiver le mode SSD |
| `3` | Nettoyer le cache (vidéos disparues ou modifiées) |
| `4` | Vider le cache (confirmation demandée) |
| `q` | Quitter |

## Affichage

- **Groupes** : `✓ garder`, `× ranger`, `• laisser`, colonnes alignées. Si une vidéo rangée a une meilleure définition que celle gardée, le titre du groupe le signale en jaune : `! meilleure qualité rangée (720p → 138p)`. L’étiquette `peut-être coupée` est aussi en jaune.
- **Extraits** : triés du plus gros au plus petit, 10 au plus à l’écran (`--tout` pour tout afficher). Les extraits laissés en place sont marqués `• laisser` avec la raison.
- **Largeur** : l’affichage s’adapte au terminal (étroit, standard, large) ; les sous-titres passent à la ligne au lieu d’être coupés.
- **Confirmation** : `Déplacer 26 vidéos (845 Mo) dans _doublons ? [o/N] :` — Entrée seule = non.
- La barre de progression du déplacement disparaît une fois terminée ; le résumé final rappelle le mode et le cache.

## Cache et sécurité

- **Emplacement du cache** : `%LOCALAPPDATA%\video_doublons` sous Windows, `~/.cache/video_doublons` sous Linux et macOS. La base `empreintes.db` utilise le journal WAL (`empreintes.db-wal`, `empreintes.db-shm`).
- **Nettoyage** (`--nettoyer-cache` ou choix `3`) : oublie les empreintes des vidéos disparues ou modifiées, ainsi que les images repères orphelines, puis compacte la base. Les vidéos d’un disque débranché sont conservées.
- **Vidage** (`--vider-cache` ou choix `4`) : efface toutes les empreintes. La prochaine analyse relira chaque vidéo. Le menu demande une confirmation.
- **Récapitulatifs** : chaque analyse écrit un fichier « original = doublons » dans le dossier `recap doublons` à côté du script.
- **Aucun fichier n’est supprimé.** Après confirmation, les doublons ordinaires, les versions « peut-être coupée » et les extraits peuvent être déplacés vers `_doublons`, en conservant la même arborescence. Aucun écrasement.
- **Annuler un rangement** : remets le contenu de `_doublons` dans le dossier analysé. Les sous-dossiers sont les mêmes.
- Restent en place : la version ★ (la plus légère, sauf version muette ou coupée s’il existe mieux) et les vidéos complètes d’un extrait, les versions plus longues de plus de 5 %, celles avec un autre son (ou avec du son quand ★ est muette), les liens physiques, et les paires « À vérifier ».

## Tests

Installe les dépendances du projet et pytest, puis lance la suite :

```bash
python3 -m venv .venv
# Windows : .venv\Scripts\activate
source .venv/bin/activate
python -m pip install -r requirements.txt pytest
python -m pytest test_video_doublons.py test_rangement_extraits.py test_ui_video_doublons.py
```

Les tests de `test_video_doublons.py` comparent `video_doublons_optimise.py` à l’implémentation de référence `script-optim/original.py`. Les cas marqués `integration` utilisent FFmpeg, ffprobe et la vidéothèque synthétique produite par `script-optim/make_videos.sh`.

`test_rangement_extraits.py` vérifie le rangement dans `_doublons` : doublons ordinaires, versions « peut-être coupée », extraits (y compris une chaîne d’extraits), ainsi que les cas qui restent en place (autre son, « À vérifier », refus de confirmation).

`test_ui_video_doublons.py` vérifie l’affichage console affiné : pluriels, alerte de meilleure qualité rangée, extraits limités à 10 (ou tous avec `--tout`), largeur responsive, confirmation `[o/N]`, et barre de déplacement passagère.

Banc d’essai (comparaison de performances, hors pytest) :

```bash
python bench_video_doublons.py
```

## Structure du projet

```
.
├── video_doublons_optimise.py   # Script principal
├── requirements.txt             # numpy>=2, wcwidth
├── setup.bat / run.bat          # Installation et lancement Windows
├── setup.sh / run.sh            # Installation et lancement Linux / macOS
├── test_video_doublons.py       # Tests pytest
├── test_rangement_extraits.py   # Tests du rangement (doublons, coupées, extraits)
├── test_ui_video_doublons.py    # Tests de l’affichage console
├── bench_video_doublons.py      # Banc d’essai
├── README.md
└── .gitignore
```

Fichiers et dossiers créés à l’usage, non versionnés : `.venv/`, `recap doublons/`, caches pytest et bytecode Python.
