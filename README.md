# Doublons vidéo

Outil Python en console pour retrouver les **vidéos en double d’après leur contenu** (son et image), garder la version la plus légère et ranger les doublons, les versions « peut-être coupée » et les extraits dans un sous-dossier `_doublons`. Rien n’est déplacé sans confirmation, et **rien n’est jamais supprimé**.

La comparaison ignore le nom, la date et le format du fichier. Elle reconnaît notamment les copies renommées, réencodées, redimensionnées ou recadrées, ainsi que les versions avec intro, logo, sous-titres, bandes noires, piste muette ou autre bande-son.

**Unicité et idempotence.** Deux fichiers sont le même contenu s’ils ont la même empreinte sonore (Chromaprint) et les mêmes images clés, ou, pour une copie exacte, la même taille et les mêmes octets. Relancer une analyse ne relit pas une vidéo inchangée : le cache SQLite retrouve l’empreinte par chemin, ou par taille + date si le fichier a seulement été renommé ou déplacé. Le dossier `_doublons` n’est jamais réanalysé.

## Fonctionnalités

- **Copies exactes** : deux fichiers de même taille et de mêmes octets sont identifiés comme doublons certains, même si l’image est trop uniforme pour une comparaison visuelle.
- **Réencodages, recadrages et correspondances audio/visuelles** : FFmpeg extrait les images clés, Chromaprint calcule l’empreinte sonore, et NumPy accélère les comparaisons (dHash, votes, corrélation).
- **Cache SQLite en mode WAL** : les empreintes sont mémorisées dans `empreintes.db`. Une vidéo déjà analysée n’est relue que si sa taille ou sa date a changé. Une vidéo simplement renommée ou déplacée est reconnue.
- **Mode SSD** (`--ssd`) : les gros fichiers (plus de 400 Mo) sont analysés en parallèle. Par défaut, ils sont lus un par un, ce qui convient mieux à un disque dur.
- **Comparer deux dossiers** (`--comparer A B`) : A est la référence, B le dossier contrôlé. Le rapport liste les vidéos de B déjà présentes dans A (avec la catégorie : copie exacte, doublon, peut-être coupée, extrait), celles uniquement dans A, uniquement dans B, et, avec `--internes`, les doublons internes à chaque dossier.
- **Menu console interactif** : analyser un dossier, comparer deux dossiers, activer le mode SSD, nettoyer ou vider le cache, quitter. Un chemin collé ou glissé à l’invite est analysé directement.
- **Affichage console affiné** : groupes avec `✓ garder`, `× ranger` et `• laisser`, tableaux encadrés, colonnes alignées, alerte jaune si une meilleure qualité est rangée, extraits triés du plus gros au plus petit (10 à l’écran, `--tout` pour tout afficher). L’affichage s’adapte à la largeur du terminal. Légende des couleurs dans le menu et le bilan.
- **Options en ligne de commande** : `--ssd`, `--tout`, `--comparer`, `--internes`, `--no-color`, `--nettoyer-cache`, `--vider-cache`, `-h` / `--help`.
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
run.bat --comparer "D:\Archive" "E:\Nouveau"
run.bat --comparer "D:\Archive" "E:\Nouveau" --internes
run.bat --no-color "D:\Vidéos"
run.bat --nettoyer-cache
run.bat --vider-cache
run.bat --help

# Linux / macOS
./run.sh
./run.sh "/chemin/des/vidéos"
./run.sh --ssd "/chemin/des/vidéos"
./run.sh --tout "/chemin/des/vidéos"
./run.sh --comparer "/chemin/archive" "/chemin/nouveau"
./run.sh --comparer "/chemin/archive" "/chemin/nouveau" --internes
./run.sh --no-color "/chemin/des/vidéos"
./run.sh --nettoyer-cache
./run.sh --vider-cache --ssd "/chemin/des/vidéos"
./run.sh --help
```

Appel direct du script Python (l’environnement `.venv` doit déjà contenir NumPy) :

```bash
.venv/bin/python video_doublons_optimise.py --help
.venv/bin/python video_doublons_optimise.py --ssd "/chemin/des/vidéos"
.venv/bin/python video_doublons_optimise.py --tout "/chemin/des/vidéos"
.venv/bin/python video_doublons_optimise.py --comparer "/chemin/archive" "/chemin/nouveau"
.venv/bin/python video_doublons_optimise.py --no-color "/chemin/des/vidéos"
```

Sous Windows, l’interpréteur de l’environnement est `.venv\Scripts\python.exe`.

| Option | Effet |
|---|---|
| `--ssd` | Vidéos sur SSD : les gros fichiers (> 400 Mo) sont analysés en parallèle |
| `--tout` | Affiche tous les extraits (par défaut, seuls les 10 plus gros sont affichés ; le récapitulatif `.txt` les liste tous) |
| `--comparer A B` | Compare B à la référence A. Simulation par défaut. En cas de rangement, seuls les doublons de B vont dans `B/_doublons` ; A n’est jamais modifié, sans écrasement |
| `--internes` | Avec `--comparer` : cherche aussi les doublons internes à A et à B. Les fichiers de A restent en place |
| `--no-color` | Désactive les couleurs. La variable d’environnement `NO_COLOR` est aussi respectée |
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
| `5` | Comparer deux dossiers (A référence, B comparé) |
| `q` | Quitter |

## Affichage

- **Groupes** : `✓ garder`, `× ranger`, `• laisser`, colonnes alignées. Si une vidéo rangée a une meilleure définition que celle gardée, le titre du groupe le signale en jaune : `! meilleure qualité rangée (720p → 138p)`. L’étiquette `peut-être coupée` est aussi en jaune.
- **Extraits** : triés du plus gros au plus petit, 10 au plus à l’écran (`--tout` pour tout afficher). Les extraits laissés en place sont marqués `• laisser` avec la raison.
- **Largeur** : l’affichage s’adapte au terminal (60, 80, 120 colonnes) ; les tableaux tronquent les noms trop longs et les sous-titres passent à la ligne.
- **Confirmation** : `Déplacer 26 vidéos (845 Mo) dans _doublons ? [o/N] :` — Entrée seule = non. Tant que tu n’as pas confirmé, le mode reste une simulation.
- La barre de progression du déplacement disparaît une fois terminée ; le résumé final rappelle le mode et le cache.

### Légende des couleurs

| Couleur | Sens |
|---|---|
| Vert | Unique, OK, original conservé, succès |
| Jaune | Avertissement, simulation, correspondance probable (`peut-être coupée`) |
| Orange | Doublon trouvé, candidat à déplacer |
| Rouge | Erreur, copie exacte à traiter |
| Bleu | Titres, informations, statistiques, en-têtes de tableaux |

Les couleurs ANSI sont activées sous Windows. `--no-color` ou `NO_COLOR` les coupe.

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
python -m pytest test_video_doublons.py test_rangement_extraits.py test_ui_video_doublons.py test_comparer_repertoires.py
```

Les tests de `test_video_doublons.py` comparent `video_doublons_optimise.py` à l’implémentation de référence `script-optim/original.py`. Les cas marqués `integration` utilisent FFmpeg, ffprobe et la vidéothèque synthétique produite par `script-optim/make_videos.sh`.

`test_rangement_extraits.py` vérifie le rangement dans `_doublons` : doublons ordinaires, versions « peut-être coupée », extraits (y compris une chaîne d’extraits), ainsi que les cas qui restent en place (autre son, « À vérifier », refus de confirmation).

`test_ui_video_doublons.py` vérifie l’affichage console affiné : pluriels, alerte de meilleure qualité rangée, extraits limités à 10 (ou tous avec `--tout`), largeur responsive, confirmation `[o/N]`, barre de déplacement passagère, palette de couleurs, `--no-color` et tableaux sans débordement à 60/80/120 colonnes.

`test_comparer_repertoires.py` vérifie le mode deux dossiers : options `--comparer` / `--internes` / `--no-color`, classement (déjà dans A, uniques), simulation, rangement des seuls fichiers de B sans toucher A, et absence d’écrasement.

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
├── test_comparer_repertoires.py # Tests de la comparaison de deux dossiers
├── bench_video_doublons.py      # Banc d’essai
├── README.md
└── .gitignore
```

Fichiers et dossiers créés à l’usage, non versionnés : `.venv/`, `recap doublons/`, caches pytest et bytecode Python.
