#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
video_doublons.py — Retrouver les vidéos en double d'après leur contenu
=======================================================================

Déplacement des doublons
  • Rien n'est déplacé avant ta confirmation, et rien n'est jamais supprimé.
  • But : gagner de la place. La version la plus légère (★) reste à sa place, par exemple
    le 240p plutôt que le 480p ou le 1080p ; les autres vont dans le sous-dossier « _doublons », en
    gardant la même arborescence. Aucun écrasement.
  • Une version muette ou coupée n'est ★ que s'il n'y a pas mieux.
  • Vont aussi dans « _doublons » : les versions « peut-être coupée » (plus courtes que ★ de
    plus de 5 %, entre 80 % et 95 % de sa durée) et les extraits (moins de 80 % de l'autre
    vidéo : épisode d'une compilation, version coupée…). Seul l'extrait, la vidéo la plus
    courte, est rangé ; la vidéo complète reste en place. Un extrait qui est lui-même la vidéo
    complète d'un extrait encore plus court est rangé aussi (chaîne) : la plus longue reste.
  • Restent en place : les versions plus longues que ★ de plus de 5 % (scènes en plus), celles
    avec un autre son, celles avec du son quand ★ est muette, les liens physiques, et les
    vidéos « À vérifier ».
  • Chaque analyse écrit un récapitulatif « original = doublons » avec les chemins
    complets, dans le dossier « recap doublons » à côté du script. Les vidéos rangées y sont
    notées doublon, « peut-être coupée » ou extrait, avec leur nouvel emplacement.
  • Pour revenir en arrière : remets le contenu de « _doublons » dans le dossier analysé,
    les sous-dossiers sont les mêmes.

Ce qui est comparé : le SON (empreinte Chromaprint) et l'IMAGE (images clés),
jamais le nom, la date ou le format. Sont donc reconnus :
  • les copies renommées, réencodées, redimensionnées ou changées de format
  • les ajouts : intro, fin, publicité au milieu, logo, sous-titres, bandes noires
  • les copies sans son, ou avec un autre son (VF/VO, musique remplacée)
Non reconnus : vidéo accélérée/ralentie, image en miroir ou fortement zoomée
(si le son est resté le même, ces deux dernières apparaissent dans « À vérifier »).

Rapidité : la première analyse lit chaque vidéo en entier (une fois). Les empreintes
sont mémorisées (%LOCALAPPDATA%\\video_doublons), même après un Ctrl+C : seules les
vidéos nouvelles ou modifiées sont relues la fois suivante. Une vidéo renommée ou changée
de dossier est reconnue (même taille, même date) : elle n'est pas relue.
Les fichiers sont lus sur le disque l'un après l'autre, puis analysés en parallèle : un
disque externe est bien plus rapide ainsi. Le temps passé sur chaque vidéo est affiché.

Utilisation
  python video_doublons.py      (ou double-clic, ou glisser un dossier sur le script)
  python video_doublons.py "D:\\Vidéos"            analyse directement ce dossier
  python video_doublons.py --ssd "D:\\Vidéos"      disque SSD : gros fichiers lus en parallèle
  python video_doublons.py --tout "D:\\Vidéos"     affiche tous les extraits (sinon les 10 plus gros)
  python video_doublons.py --nettoyer-cache        oublie les vidéos disparues ou modifiées
  python video_doublons.py --vider-cache           efface toutes les empreintes mémorisées
  python video_doublons.py --comparer A B          compare le dossier B à la référence A
  python video_doublons.py --comparer A B --internes   + doublons internes à chaque dossier
  python video_doublons.py --no-color              désactive les couleurs
  python video_doublons.py --help                  aide

Aucune option n'est nécessaire : sans rien, un menu simple propose les mêmes réglages.
Les sous-dossiers sont toujours inclus. Nécessite ffmpeg et ffprobe (avec Chromaprint, comme
la version « full » de winget install Gyan.FFmpeg), Python 3.10+ et :
    python -m pip install "numpy>=2" wcwidth        (wcwidth est facultatif)
"""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

if sys.version_info < (3, 10):
    sys.exit("Python 3.10 ou plus récent est nécessaire.")
try:
    import numpy as np
except ImportError:  # message clair plutôt qu'une trace Python
    sys.exit("Ce script a besoin de numpy :  python -m pip install \"numpy>=2\" wcwidth")
if not hasattr(np, "bitwise_count"):
    sys.exit("numpy 2.0 ou plus récent est nécessaire :  python -m pip install -U \"numpy>=2\"")
try:  # facultatif : largeur exacte des emoji et accents combinés dans le terminal
    from wcwidth import wcswidth as _wcswidth, wcwidth as _wcwidth
except ImportError:
    _wcswidth = _wcwidth = None  # type: ignore[assignment]

# ════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ════════════════════════════════════════════════════════════════════

EXT_VIDEOS = {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v",
              ".mpg", ".mpeg", ".ts", ".m2ts", ".vob"}
NB_PARALLELE = os.cpu_count() or 4
LECTURE_ANTICIPEE_MAX = 400 * 1024 ** 2   # au-delà, la vidéo n'est pas chargée d'avance en mémoire vive
DOSSIER_CACHE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "video_doublons"
VERSION_EMPREINTE = 1            # à augmenter si le calcul des empreintes change

# --- son ---
PAS_SON = 1365 / 11025           # durée d'une valeur Chromaprint (≈ 0,124 s)
BLOC_SON = 32                    # comparaison par blocs d'environ 4 s
ERREUR_SON_MAX = 0.30            # part de bits différents tolérée (hasard ≈ 0,5)
PART_SON_MIN = 0.60              # part de la vidéo courte retrouvée dans la longue
# --- image ---
COTE = 64                        # vignettes carrées en gris
ECART_HASH_MAX = 10              # bits différents (sur 64) entre deux images clés semblables
NB_REPERES = 12                  # images comparées pour confirmer un doublon
RESSEMBLANCE_MIN = 0.92          # corrélation entre deux images entières…
PART_AJOUT = 0.25                # …ou, sans les 25 % qui diffèrent le plus (logo, sous-titres),
RESSEMBLANCE_AJOUT = 0.97        #    corrélation du reste
PART_IMAGE_MIN = 0.70            # part des repères qui doivent correspondre
# --- général ---
SEUIL_EXTRAIT = 0.8              # sous 80 % de la durée de l'autre : extrait, épisode d'une compilation
                                 # ou version coupée, jamais un doublon
PART_COUPE_MAX = 0.05            # plus de 5 % d'écart de durée avec ★ : scènes en plus (gardée) ou
                                 # « peut-être coupée » (plus courte : rangée dans « _doublons »)
PANIER_MAX = 64                  # valeur présente partout (silence, noir…) : ignorée
NB_DECALAGES = 4                 # décalages essayés (coupure ou pub au milieu)
DOSSIER_DOUBLONS = "_doublons"   # jamais analysé
DOSSIER_RECAP = Path(__file__).resolve().parent / "recap doublons"   # survit à la suppression de « _doublons »
NB_ILLISIBLES = 10               # fichiers illisibles détaillés à l'écran
FFMPEG_DELAI_MIN = 900           # s : au-delà, un ffmpeg bloqué est arrêté (l'original attendait sans fin)
FFMPEG_DEBIT_MIN = 5 * 1024 ** 2 # o/s : lecture la plus lente envisagée (clé USB 2…) pour ce délai
TAILLE_IMAGE = COTE * COTE
CHROMAPRINT = True               # ffmpeg sait-il calculer les empreintes sonores ? (vérifié au démarrage)

# ════════════════════════════════════════════════════════════════════
# CONSOLE (couleurs + tableau qui gère les caractères japonais/chinois)
# ════════════════════════════════════════════════════════════════════

# Palette : vert = unique / OK / original conservé, jaune = alerte / simulation / peut-être coupée,
# orange = doublon / candidat à ranger, rouge = erreur / copie exacte à traiter,
# bleu = titres, informations, statistiques, en-têtes. « lien » : chemins cliquables.
COULEURS = {"titre": "\033[1;34m", "ok": "\033[32m", "warn": "\033[33m", "err": "\033[31m",
            "dim": "\033[2m", "gras": "\033[1m", "info": "\033[34m", "lien": "\033[1;4;94m",
            "ranger": "\033[38;5;208m", "ranger_doux": "\033[2;38;5;208m",
            "exact": "\033[31m", "stats": "\033[34m"}
LARGEUR_MAX = 96                 # largeur d'affichage bornée, même sur un très grand terminal
MAX_EXTRAITS_AFFICHE = 10        # extraits montrés à l'écran (le reste : --tout ou le récapitulatif)
AFFICHER_TOUT = False            # --tout : tous les extraits
_couleurs_actives = True
_niveau_couleur = 0              # 0 = aucune, 1 = 16 couleurs, 2 = 256, 3 = truecolor
_ANSI = re.compile(r"\x1b\]8;;.*?\x1b\\|\x1b\[[0-9;]*m")


def _activer_ansi_windows():
    """Active les séquences ANSI dans la console Windows (cmd, PowerShell)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            return
    except Exception:
        pass
    os.system("")


def _detecter_niveau_couleur() -> int:
    """3 truecolor, 2 palette 256, 1 seize couleurs ANSI."""
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return 3
    term = os.environ.get("TERM", "")
    if "256color" in term or os.name == "nt" or sys.stdout.isatty():
        return 2
    if term and term != "dumb":
        return 1
    return 1


def _appliquer_palette():
    """Orange en truecolor ou 256 couleurs ; repli jaune si le terminal est trop limité."""
    if _niveau_couleur >= 3:
        orange, orange_doux = "\033[38;2;255;140;0m", "\033[2;38;2;255;140;0m"
    elif _niveau_couleur >= 2:
        orange, orange_doux = "\033[38;5;208m", "\033[2;38;5;208m"
    else:
        orange, orange_doux = "\033[33m", "\033[2;33m"
    COULEURS["ranger"] = orange
    COULEURS["ranger_doux"] = orange_doux


def init_console(couleurs: bool):
    global _couleurs_actives, _niveau_couleur
    # NO_COLOR (même vide) et --no-color coupent toute couleur, y compris hors terminal.
    if (not couleurs) or ("NO_COLOR" in os.environ):
        _couleurs_actives = False
        _niveau_couleur = 0
    else:
        _couleurs_actives = sys.stdout.isatty()
        _niveau_couleur = _detecter_niveau_couleur() if _couleurs_actives else 0
        _appliquer_palette()
    _activer_ansi_windows()
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def sans_ansi(texte: str) -> str:
    return _ANSI.sub("", texte)


def largeur_visible(texte: str) -> int:
    return largeur(sans_ansi(texte))


def sty(texte: str, style: str = "") -> str:
    if not _couleurs_actives or not style:
        return texte
    return COULEURS.get(style, "") + texte + "\033[0m"


def lien(texte: str, cible: Path) -> str:
    """Texte cliquable (Ctrl+clic) dans Windows Terminal et VS Code ; texte normal ailleurs."""
    if not _couleurs_actives:
        return texte
    return f"\033]8;;{cible.as_uri()}\033\\{texte}\033]8;;\033\\"


_INVISIBLES = re.compile("[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def propre(texte: str) -> str:
    """Nom affichable sans danger : un nom de fichier peut contenir des codes de contrôle
    (séquences ANSI qui réécrivent l'écran ou créent un faux lien) ou des caractères qui inversent
    le sens d'écriture (« film\u202e4pm.exe » s'affiche « filmexe.mp4 »). Ils sont remplacés par «\ufffd»."""
    return _INVISIBLES.sub("\ufffd", texte)


def _largeur_car(c: str) -> int:
    if _wcwidth is not None:
        n = _wcwidth(c)
        if n >= 0:
            return n
    if unicodedata.combining(c):
        return 0
    return 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1


def largeur(texte: str) -> int:
    """Colonnes occupées dans le terminal : japonais/chinois/emoji = 2, accents combinés = 0."""
    if _wcswidth is not None:
        n = _wcswidth(texte)
        if n >= 0:
            return n
    return sum(map(_largeur_car, texte))


def ajuster(texte: str, w: int, align: str = "<") -> str:
    texte = propre(texte)
    n = largeur(texte)
    if n > w:  # coupe en une seule passe (l'original recalculait la largeur à chaque caractère)
        garde, n = [], 0
        for c in texte:
            lc = _largeur_car(c)
            if n + lc > w - 1:
                break
            garde.append(c)
            n += lc
        texte, n = "".join(garde) + "…", n + 1
    espace = " " * max(w - n, 0)
    return espace + texte if align == ">" else texte + espace


def couper_milieu(texte: str, w: int) -> str:
    """« Une vidéo très longue partie 2.mp4 » → « Une vid…partie 2.mp4 » (on garde la fin)."""
    texte = propre(texte)
    if largeur(texte) <= w:
        return texte
    fin, nf = [], 0
    for c in reversed(texte):
        lc = _largeur_car(c)
        if nf + lc > int(w * 0.6):
            break
        fin.append(c)
        nf += lc
    debut, nd = [], 0
    for c in texte:
        lc = _largeur_car(c)
        if nd + lc + nf > w - 1:
            break
        debut.append(c)
        nd += lc
    return "".join(debut) + "…" + "".join(reversed(fin))


def nombre(n: int) -> str:
    """6895 → « 6 895 » (séparateur de milliers : espace)."""
    return f"{n:,}".replace(",", " ")


def pl(n: int, singulier: str, pluriel: Optional[str] = None) -> str:
    """Pluriel français : pl(1, "vidéo") → « 1 vidéo », pl(26, "vidéo") → « 26 vidéos »,
    pl(6895, "vidéo") → « 6 895 vidéos ». En français, 0 et 1 restent au singulier."""
    mot = singulier if abs(n) < 2 else (pluriel if pluriel is not None else singulier + "s")
    return f"{nombre(n)} {mot}"


def accord(n: int, singulier: str, pluriel: Optional[str] = None) -> str:
    """Mot accordé sans le nombre : accord(1, "rangée") → « rangée », accord(3, "rangée") → « rangées »."""
    return singulier if abs(n) < 2 else (pluriel if pluriel is not None else singulier + "s")


def largeur_affichage() -> int:
    """Largeur utilisable : celle du terminal, bornée à LARGEUR_MAX (96 par défaut si inconnue)."""
    return max(20, min(shutil.get_terminal_size((96, 24)).columns, LARGEUR_MAX))


def palier_affichage() -> str:
    """« etroit » (< 70 colonnes), « standard » (70 à 100) ou « large » (> 100), selon le terminal réel."""
    colonnes = shutil.get_terminal_size((96, 24)).columns
    return "etroit" if colonnes < 70 else "standard" if colonnes <= 100 else "large"


def replier(texte: str, w: int) -> List[str]:
    """Coupe un texte en lignes d'au plus w colonnes, entre les mots : jamais tronqué à droite."""
    lignes, courante = [], ""
    for mot in texte.split():
        essai = f"{courante} {mot}" if courante else mot
        if courante and largeur(essai) > w:
            lignes.append(courante)
            courante = mot
        else:
            courante = essai
    lignes.append(courante)
    return lignes


def _largeurs_colonnes(entetes, lignes, aligns, budget: int) -> List[int]:
    """Largeurs de colonnes qui tiennent dans budget (somme des contenus, hors bordures)."""
    n = len(entetes)
    if n == 0:
        return []
    brutes = [max(largeur_visible(str(l[i])) for l in [entetes] + list(lignes)) for i in range(n)]
    if sum(brutes) <= budget:
        return [max(1, w) for w in brutes]
    mini = [min(brutes[i], 3 if aligns[i] == ">" else 4) for i in range(n)]
    if sum(mini) >= budget:
        # terminal vraiment trop étroit : on répartit le peu de place, au moins 1 par colonne
        w = [1] * n
        reste = max(0, budget - n)
        i = 0
        while reste:
            w[i % n] += 1
            reste -= 1
            i += 1
        return w
    w = brutes[:]
    while sum(w) > budget:
        i = max(range(n), key=lambda k: (w[k] - mini[k], w[k]))
        if w[i] <= mini[i]:
            break
        w[i] -= 1
    return w


def _budget_tableau(n_colonnes: int, cadre: bool) -> int:
    """Place restante pour le contenu des colonnes, dans la largeur d'affichage."""
    utile = largeur_affichage()
    # indent 2 ; cadre : n+1 barres + 2 espaces par colonne ; léger : 2 espaces entre colonnes
    overhead = 2 + ((n_colonnes + 1) + 2 * n_colonnes if cadre else 2 * max(n_colonnes - 1, 0))
    return max(n_colonnes, utile - overhead)


def tableau(entetes, lignes, aligns, styles):
    """Tableau encadré ; styles : un style par ligne. Colonnes tronquées, largeur bornée."""
    n = len(entetes)
    w = _largeurs_colonnes(entetes, lignes, aligns, _budget_tableau(n, True))

    def sep(g, m, d):
        return "  " + sty(g + m.join("─" * (x + 2) for x in w) + d, "dim")

    def ligne(cells, style):
        b = sty("│", "dim")
        cellules = []
        for i, c in enumerate(cells):
            texte = ajuster(couper_milieu(str(c), w[i]) if largeur_visible(str(c)) > w[i] else str(c),
                            w[i], aligns[i])
            cellules.append(f" {sty(texte, style)} ")
        return "  " + b + b.join(cellules) + b

    print(sep("┌", "┬", "┐"))
    print(ligne(entetes, "titre"))
    print(sep("├", "┼", "┤"))
    for l, style in zip(lignes, styles):
        print(ligne(l, style))
    print(sep("└", "┴", "┘"))


def legende_couleurs():
    """Légende compacte de la palette, repliée si le terminal est étroit."""
    morceaux = [
        sty("vert", "ok") + " unique / OK / original conservé",
        sty("jaune", "warn") + " alerte / simulation / peut-être coupée",
        sty("orange", "ranger") + " doublon / candidat à ranger",
        sty("rouge", "err") + " erreur / copie exacte à traiter",
        sty("bleu", "titre") + " titres / infos / statistiques",
    ]
    utile = largeur_affichage() - 2
    print()
    print("  " + sty("Légende", "titre"))
    ligne = ""
    for m in morceaux:
        essai = f"{ligne}  ·  {m}" if ligne else m
        if ligne and largeur_visible(essai) > utile:
            print("  " + ligne)
            ligne = m
        else:
            ligne = essai
    if ligne:
        print("  " + ligne)


SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_dernier_affichage = 0.0


def progression(etape: str, i: int, n: int, nom: str = "", style: str = "info", effacer_a_la_fin: bool = False):
    """Animation sur une ligne : ⠹ Analyse   [██████░░░░░░]  42/120  35%  nom-du-fichier…"""
    global _dernier_affichage
    if not sys.stdout.isatty():
        return
    maintenant = time.monotonic()
    if i < n and maintenant - _dernier_affichage < 0.04:  # ~25 images/s, pas plus
        return
    _dernier_affichage = maintenant
    pct = i / n if n else 1.0
    plein, reste = divmod(int(24 * 8 * pct), 8)  # la barre avance par huitièmes de case
    barre = "█" * plein + ("▏▎▍▌▋▊▉"[reste - 1] if reste else "")
    rot = "✓" if i >= n else SPINNER[int(maintenant * 12) % len(SPINNER)]
    tete = f"   {sty(rot, 'ok' if i >= n else style)} {etape:<10} " \
           f"{sty(barre, style)}{sty('░' * (24 - len(barre)), 'dim')}  {i:>{len(str(n))}}/{n}  " \
           f"{f'{int(pct * 1000) / 10:.1f}'.replace('.', ','):>5}%  "
    try:
        place = os.get_terminal_size().columns - 3 - (len(etape) + 2 + 10 + 24 + 2 * len(str(n)) + 14)
    except OSError:
        place = 40
    queue = sty(ajuster(nom, max(place, 0)), "dim") if place > 5 and i < n else " " * max(place, 0)
    if i >= n and effacer_a_la_fin:  # barre passagère : elle laisse la place au résumé final
        print("\r\033[2K", end="", flush=True)
        return
    print("\r" + tete + queue, end="" if i < n else "\n", flush=True)


def effacer_ligne():
    """Efface la ligne courante (barre de progression) si la sortie est un terminal."""
    if sys.stdout.isatty():
        print("\r\033[2K", end="", flush=True)

# ════════════════════════════════════════════════════════════════════
# FFMPEG
# ════════════════════════════════════════════════════════════════════

_en_cours: set = set()
_verrou = threading.Lock()
_arret = threading.Event()


def lancer(cmd: List[str], delai: Optional[float] = None) -> Tuple[int, bytes, bytes]:
    """Lance ffmpeg/ffprobe ; un Ctrl+C l'arrête tout de suite (voir tout_arreter).
    Code -1 : délai dépassé (processus tué) ; -2 : impossible de lancer le programme."""
    with _verrou:
        if _arret.is_set():
            raise InterruptedError
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:  # programme disparu, trop de processus ouverts… : erreur de CE fichier seulement
            return -2, b"", str(e).encode()
        _en_cours.add(p)
    try:
        out, err = p.communicate(timeout=delai)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        return -1, out, err
    finally:
        with _verrou:
            _en_cours.discard(p)
    if _arret.is_set():  # résultat tronqué : surtout ne pas le mémoriser
        raise InterruptedError
    return p.returncode, out, err


def tout_arreter():
    with _verrou:
        _arret.set()
        for p in _en_cours:
            p.kill()


def en_parallele(etape: str, fonction, elements: list, recevoir, compte_rendu=None,
                 si_erreur: Optional[Callable] = None):
    """Applique fonction à chaque élément en parallèle, avec animation ; recevoir(élément, résultat).
    compte_rendu(élément, résultat) : ligne affichée au-dessus de la barre dès qu'un élément est fini.
    si_erreur(élément, exception) : résultat de remplacement quand fonction plante sur UN élément ;
    sans lui, l'exception arrête tout (l'original perdait alors toute l'analyse en cours)."""
    if not elements:
        return
    _arret.clear()

    def proteger(e):
        try:
            return fonction(e)
        except InterruptedError:
            raise
        except Exception as exc:
            if si_erreur is None or _arret.is_set():
                raise
            return si_erreur(e, exc)

    pool = ThreadPoolExecutor(max_workers=NB_PARALLELE)
    try:
        taches = {pool.submit(proteger, e): e for e in elements}
        restantes, faits, debut, estimation = set(taches), 0, time.monotonic(), ""
        while restantes:
            # attente courte : sous Windows, une attente sans fin bloquerait le Ctrl+C
            finies, restantes = wait(restantes, timeout=0.15, return_when=FIRST_COMPLETED)
            for t in finies:
                resultat = t.result()
                recevoir(taches[t], resultat)
                faits += 1
                reste = (time.monotonic() - debut) / faits * (len(elements) - faits)
                estimation = f" · reste ~{formater_duree(reste)}"
                if compte_rendu and sys.stdout.isatty():
                    print("\r\033[2K" + compte_rendu(taches[t], resultat))
            # le temps écoulé change chaque seconde : on voit que le script travaille
            progression(etape, faits, len(elements), formater_duree(time.monotonic() - debut) + estimation)
    except BaseException:
        tout_arreter()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


# ════════════════════════════════════════════════════════════════════
# EMPREINTES
# ════════════════════════════════════════════════════════════════════

def _variete_son(son: np.ndarray) -> int:
    return len(np.unique(son))


@dataclass(eq=False)
class Video:
    chemin: Path
    taille: int
    mtime: int
    duree: float = 0.0
    largeur: int = 0
    hauteur: int = 0
    codec: str = "?"
    bords: Tuple[int, int, int, int] = (0, COTE, 0, COTE)   # zone utile, sans bandes noires
    son: np.ndarray = field(default_factory=lambda: np.zeros(0, np.uint32), repr=False)    # une valeur / 0,124 s
    temps: np.ndarray = field(default_factory=lambda: np.zeros(0, np.float64), repr=False)  # instant de chaque image clé
    hashs: np.ndarray = field(default_factory=lambda: np.zeros(0, np.uint64), repr=False)   # 0 = image unie

    memo: str = ""                # chemin sous lequel ses empreintes sont mémorisées
    secondes: float = 0.0         # temps passé à la lire et à l'analyser
    _son_vu: Optional[np.ndarray] = field(default=None, repr=False)
    _son_ok: bool = field(default=False, repr=False)

    @property
    def a_du_son(self) -> bool:
        """Plus de 3 valeurs sonores distinctes. Mémorisé : l'original reparcourait tout le son
        (≈ 58 000 valeurs pour 2 h) à chaque appel, et il y en a beaucoup (tri des groupes, comparaisons)."""
        if self._son_vu is not self.son:
            self._son_ok = _variete_son(self.son) > 3
            self._son_vu = self.son
        return self._son_ok

    @property
    def debit(self) -> float:
        return self.taille / self.duree if self.duree else 0.0


def _en_images(vignettes) -> np.ndarray:
    """bytes, liste de bytes ou tableau → tableau (N, COTE, COTE) d'octets."""
    if isinstance(vignettes, np.ndarray):
        return vignettes.reshape(-1, COTE, COTE)
    if isinstance(vignettes, (bytes, bytearray, memoryview)):
        vignettes = [vignettes]
    brut = b"".join(bytes(v[:TAILLE_IMAGE]) for v in vignettes)
    return np.frombuffer(brut, np.uint8).reshape(-1, COTE, COTE)


def grilles(images: np.ndarray, bords, w: int, h: int) -> np.ndarray:
    """Moyenne de la zone utile de chaque vignette sur une grille w × h → tableau (N, h, w).
    Toutes les vignettes d'un coup (np.add.reduceat sur les lignes puis les colonnes) : sommes
    entières exactes, donc résultat identique au calcul case par case de l'original."""
    haut, bas, gauche, droite = (int(x) for x in bords)
    xs = [gauche + (droite - gauche) * i // w for i in range(w + 1)]
    ys = [haut + (bas - haut) * i // h for i in range(h + 1)]
    x0, y0 = np.array(xs[:-1]), np.array(ys[:-1])
    x1, y1 = np.maximum(np.array(xs[1:]), x0 + 1), np.maximum(np.array(ys[1:]), y0 + 1)
    aires = (y1 - y0)[:, None] * (x1 - x0)[None, :]
    if droite - gauche >= w and bas - haut >= h:  # cas normal : cases contiguës, au moins 1 pixel
        zone = images[:, haut:bas, gauche:droite]
        lignes = np.add.reduceat(zone, y0 - haut, axis=1, dtype=np.int32)
        return np.add.reduceat(lignes, x0 - gauche, axis=2, dtype=np.int32) / aires
    # zone minuscule (cases qui se chevauchent) : image intégrale
    integrale = np.zeros((len(images), COTE + 1, COTE + 1), np.int64)
    integrale[:, 1:, 1:] = images.astype(np.int64).cumsum(1).cumsum(2)
    sommes = (integrale[:, y1[:, None], x1] - integrale[:, y0[:, None], x1]
              - integrale[:, y1[:, None], x0] + integrale[:, y0[:, None], x0])
    return sommes / aires


def reduire(vignette: bytes, bords, w: int, h: int) -> np.ndarray:
    """Moyenne de la zone utile d'UNE vignette sur une grille w × h (à plat, ligne par ligne)."""
    return grilles(_en_images(vignette), bords, w, h)[0].ravel()


def hash_images(images, bords) -> np.ndarray:
    """Empreinte 64 bits (dHash) de chaque vignette : chaque zone est-elle plus claire que sa voisine ?
    0 si l'image est unie. Vectorisé : toutes les images clés d'une vidéo en un seul calcul."""
    images = _en_images(images)
    if not len(images):
        return np.zeros(0, np.uint64)
    g = grilles(images, bords, 9, 8)                                  # (N, 8, 9)
    bits = (g[:, :, :8] > g[:, :, 1:]).reshape(len(g), 64)            # même ordre de bits que l'original
    h = np.ascontiguousarray(np.packbits(bits, axis=1)).view(">u8").ravel().astype(np.uint64)
    plat = g.reshape(len(g), -1)
    h[plat.max(1) - plat.min(1) < 12] = 0
    return h


def hash_image(vignette: bytes, bords) -> int:
    return int(hash_images(vignette, bords)[0])


def trouver_bords(vignettes) -> Tuple[int, int, int, int]:
    """Bandes noires : lignes/colonnes noires dans au moins 90 % des images non noires."""
    images = _en_images(vignettes)
    if not len(images):
        return 0, COTE, 0, COTE
    utiles = images[images.reshape(len(images), -1).max(1) > 40]
    if len(utiles) > 200:
        utiles = utiles[::len(utiles) // 200]
    if not len(utiles):
        return 0, COTE, 0, COTE
    lignes = (utiles.max(axis=2) <= 20).sum(0)     # chaque ligne : noire dans combien d'images ?
    colonnes = (utiles.max(axis=1) <= 20).sum(0)

    def zone(noirs):
        a, b = 0, COTE
        while a < COTE and noirs[a] >= 0.9 * len(utiles):
            a += 1
        while b > a and noirs[b - 1] >= 0.9 * len(utiles):
            b -= 1
        return (a, b) if b - a >= COTE * 0.4 else (0, COTE)

    (h, b), (g, d) = zone(lignes), zone(colonnes)
    return int(h), int(b), int(g), int(d)  # entiers Python : JSON du cache


RE_TEMPS = re.compile(rb"^\[Parsed_showinfo[^\n]*? pts_time:\s*(-?[\d.]+)", re.M)


def chromaprint_disponible() -> bool:
    """Ce ffmpeg sait-il calculer les empreintes sonores ? Sinon l'original échouait sur TOUTES les
    vidéos avec son (« aucune image lisible »), sans dire pourquoi."""
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-muxers"], capture_output=True, timeout=30,
                           stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return re.search(rb"^\s*E\s+chromaprint\b", r.stdout, re.M) is not None


def empreinte(v: Video) -> str:
    """Remplit v en une seule lecture du fichier. Retourne "" ou la raison de l'échec."""
    code, out, _ = lancer(["ffprobe", "-v", "error", "-show_entries",
                           "format=duration:stream=codec_type,codec_name,width,height,duration"
                           ":stream_disposition=attached_pic", "-of", "json", str(v.chemin)], 60)
    try:
        data = json.loads(out.decode("utf-8", "replace")) if code == 0 else {}
    except ValueError:
        data = {}
    pistes = data.get("streams", [])
    video = next((s for s in pistes if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        return "délai dépassé (ffprobe)" if code == -1 else "fichier abîmé ou pas une vidéo"
    a_du_son = any(s.get("codec_type") == "audio" for s in pistes) and CHROMAPRINT
    for s in [data.get("format", {})] + pistes:
        try:
            v.duree = float(s["duration"])
            break
        except (KeyError, ValueError, TypeError):
            pass
    v.codec = video.get("codec_name", "?")
    v.largeur, v.hauteur = int(video.get("width") or 0), int(video.get("height") or 0)

    with tempfile.TemporaryDirectory(prefix="doublons_", ignore_cleanup_errors=True) as tmp:
        fichier_son = os.path.join(tmp, "son.bin")
        # seules les images clés sont décodées (au plus une par seconde) : bien plus rapide
        cmd = ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info", "-threads", "1",
               "-skip_frame", "nokey", "-i", str(v.chemin), "-map", "0:V:0", "-vf",
               "select='isnan(prev_selected_t)+gte(t-prev_selected_t,1)',"
               f"scale={COTE}:{COTE}:flags=area,format=gray,showinfo=checksum=0",
               "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"]
        if a_du_son:
            cmd += ["-map", "0:a:0", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "11025",
                    "-f", "chromaprint", "-fp_format", "raw", fichier_son]
        # garde-fou : un fichier qui bloque ffmpeg (disque qui décroche…) ne bloque plus tout le script
        code, out, err = lancer(cmd, max(FFMPEG_DELAI_MIN, v.taille / FFMPEG_DEBIT_MIN))
        try:
            brut = Path(fichier_son).read_bytes()
        except OSError:
            brut = b""
    if code == -1:
        return "délai dépassé : ffmpeg ne répondait plus"
    v.son = np.frombuffer(brut, np.uint32, count=len(brut) // 4).copy()
    n = len(out) // TAILLE_IMAGE
    temps = [float(t) for t in RE_TEMPS.findall(err)][:n]
    if not temps:
        return "aucune image lisible" + (f" (ffmpeg code {code})" if code else "")
    images = np.frombuffer(out, np.uint8, count=n * TAILLE_IMAGE).reshape(n, COTE, COTE)
    v.bords = trouver_bords(images)
    v.temps = np.array(temps, np.float64)
    v.hashs = hash_images(images[:len(temps)], v.bords)
    if not v.duree:  # conteneur sans durée (enregistrement coupé net…)
        v.duree = max(temps[-1], len(v.son) * PAS_SON)
    if v.duree <= 0:
        return "durée inconnue"
    # ffmpeg s'est arrêté en route (erreur de lecture, disque débranché) : l'original mémorisait cette
    # empreinte tronquée pour toujours (même taille, même date) ; ici la vidéo sera relue la prochaine fois
    if code != 0 and temps[-1] < v.duree - max(30.0, 0.1 * v.duree):
        return f"lecture interrompue à {formater_duree(temps[-1])} (ffmpeg code {code})"
    return ""


_disque = threading.Lock()   # verrou disque dur : un seul fichier lu à la fois
MODE_SSD = False             # --ssd : pas de verrou, tous les fichiers (même > 400 Mo) en parallèle


def lire_et_analyser(v: Video) -> str:
    """Disque dur (par défaut) : un seul fichier à la fois est lu sur le disque ; Windows le garde en
    mémoire vive, d'où ffmpeg le relit aussitôt. Huit lectures mêlées feraient sans cesse bouger la
    tête du disque ; au-delà de 400 Mo, toute l'analyse se fait sous le verrou.
    SSD (--ssd) : pas de tête à déplacer, chaque vidéo est analysée directement, en parallèle."""
    if MODE_SSD:
        debut = time.monotonic()
        raison = empreinte(v)
        v.secondes = time.monotonic() - debut
        return raison
    with _disque:
        debut = time.monotonic()
        if v.taille > LECTURE_ANTICIPEE_MAX:
            raison = empreinte(v)
            v.secondes = time.monotonic() - debut
            return raison
        try:
            with open(v.chemin, "rb", buffering=0) as fh:
                while fh.read(4 * 1024 ** 2) and not _arret.is_set():
                    pass
        except OSError:
            pass  # ffprobe donnera la raison
    raison = empreinte(v)
    v.secondes = time.monotonic() - debut
    return raison


class Cache:
    """Empreintes mémorisées dans une base SQLite, enregistrées au fur et à mesure.
    Format identique à l'original : un cache existant reste valable."""

    def __init__(self):
        self.db = None
        try:
            DOSSIER_CACHE.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(DOSSIER_CACHE / "empreintes.db", timeout=10)
            try:  # journal WAL : une écriture par vidéo sans attendre un fsync complet à chaque fois
                self.db.execute("PRAGMA journal_mode=WAL")
                self.db.execute("PRAGMA synchronous=NORMAL")
            except sqlite3.Error:
                pass
            self.db.execute("CREATE TABLE IF NOT EXISTS empreintes (chemin TEXT PRIMARY KEY, taille INTEGER, "
                            "mtime INTEGER, version INTEGER, infos TEXT, son BLOB, temps BLOB, hashs BLOB)")
            self.db.execute("CREATE TABLE IF NOT EXISTS reperes (chemin TEXT, instant REAL, image BLOB, "
                            "PRIMARY KEY (chemin, instant))")
            self.db.execute("CREATE INDEX IF NOT EXISTS par_fichier ON empreintes (taille, mtime)")
        except (OSError, sqlite3.Error):
            self.db = None  # simple confort : on s'en passe

    def lire(self, v: Video) -> bool:
        if not self.db:
            return False
        try:
            # même taille et même date (à la fraction de seconde) : même fichier, où qu'il soit rangé
            r = self.db.execute("SELECT infos, son, temps, hashs, chemin FROM empreintes WHERE taille=? "
                                "AND mtime=? AND version=? ORDER BY chemin=? DESC LIMIT 1",
                                (v.taille, v.mtime, VERSION_EMPREINTE, str(v.chemin))).fetchone()
            if not r:
                return False
            duree, largeur_, hauteur, codec, bords = json.loads(r[0])
            son = np.frombuffer(r[1], np.uint32).copy()
            temps = np.frombuffer(r[2], np.float64).copy()
            hashs = np.frombuffer(r[3], np.uint64).copy()
            if not len(temps) or len(temps) != len(hashs):
                return False  # entrée abîmée : on relit la vidéo
            v.duree, v.largeur, v.hauteur, v.codec, v.bords = duree, largeur_, hauteur, codec, tuple(bords)
            v.son, v.temps, v.hashs, v.memo = son, temps, hashs, r[4]
            return True
        except (sqlite3.Error, ValueError, TypeError):
            return False

    def ecrire(self, v: Video):
        v.memo = str(v.chemin)
        if not self.db:
            return
        try:
            with self.db:
                self.db.execute("DELETE FROM reperes WHERE chemin=?", (str(v.chemin),))  # ancienne version
                self.db.execute("INSERT OR REPLACE INTO empreintes VALUES (?,?,?,?,?,?,?,?)",
                                (str(v.chemin), v.taille, v.mtime, VERSION_EMPREINTE,
                                 json.dumps([v.duree, v.largeur, v.hauteur, v.codec, list(v.bords)]),
                                 np.ascontiguousarray(v.son, np.uint32).tobytes(),
                                 np.ascontiguousarray(v.temps, np.float64).tobytes(),
                                 np.ascontiguousarray(v.hashs, np.uint64).tobytes()))
        except sqlite3.Error:
            pass

    def lire_reperes(self, videos: List[Video]):
        try:
            for v in videos if self.db else ():
                for t, image in self.db.execute("SELECT instant, image FROM reperes WHERE chemin=?",
                                                (v.memo,)):
                    _reperes[v.chemin, t] = np.frombuffer(image, np.float64).copy()
        except (sqlite3.Error, ValueError, TypeError):
            pass

    def ecrire_reperes(self, videos: List[Video], connus: set):
        memo = {v.chemin: v.memo for v in videos}
        try:
            if self.db:
                with self.db:
                    self.db.executemany("INSERT OR REPLACE INTO reperes VALUES (?,?,?)",
                                        [(memo[c], t, np.asarray(g, np.float64).tobytes())
                                         for (c, t), g in list(_reperes.items())
                                         if g is not None and (c, t) not in connus and memo.get(c)])
        except sqlite3.Error:
            pass

    def fermer(self):
        if self.db:
            self.db.close()


# ════════════════════════════════════════════════════════════════════
# ENTRETIEN DU CACHE (--nettoyer-cache, --vider-cache)
# ════════════════════════════════════════════════════════════════════

def _fichiers_cache() -> List[Path]:
    base = DOSSIER_CACHE / "empreintes.db"
    return [base, base.with_name(base.name + "-wal"), base.with_name(base.name + "-shm")]


def _poids_cache() -> int:
    return sum(p.stat().st_size for p in _fichiers_cache() if p.is_file())


def _compacter(db: sqlite3.Connection):
    """VACUUM puis remise à zéro du journal WAL : la place libérée revient vraiment au disque."""
    db.execute("VACUUM")
    try:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass


def _disque_present(p: Path) -> bool:
    """Le lecteur de ce chemin est-il branché ? (« E:\\ » d'un disque externe débranché : non)"""
    return not p.anchor or Path(p.anchor).exists()


def nettoyer_cache() -> Dict[str, int]:
    """Supprime les empreintes des vidéos disparues ou modifiées (taille ou date différente), leurs
    images repères et les repères orphelins, puis compacte la base.
    Les vidéos d'un disque absent (lecteur externe débranché) sont conservées : on ne peut rien conclure.
    Retourne {"verifiees", "supprimees", "disque_absent", "reperes", "avant", "apres"} (tailles en octets)."""
    res = {"verifiees": 0, "supprimees": 0, "disque_absent": 0, "reperes": 0, "avant": 0, "apres": 0}
    if not _fichiers_cache()[0].is_file():
        return res
    res["avant"] = _poids_cache()
    cache = Cache()
    if not cache.db:
        raise sqlite3.OperationalError("cache illisible")
    try:
        db = cache.db
        perimees = []
        lignes = db.execute("SELECT chemin, taille, mtime FROM empreintes").fetchall()
        for chemin, taille, mtime in lignes:
            p = Path(chemin)
            if not _disque_present(p):
                res["disque_absent"] += 1
                continue
            try:
                st = p.stat()
                valide = p.is_file() and (st.st_size, st.st_mtime_ns) == (taille, mtime)
            except OSError:
                valide = False
            if not valide:
                perimees.append((chemin,))
        res["verifiees"] = len(lignes)
        with db:
            db.executemany("DELETE FROM empreintes WHERE chemin=?", perimees)
            res["reperes"] = db.execute(
                "DELETE FROM reperes WHERE chemin NOT IN (SELECT chemin FROM empreintes)").rowcount
        res["supprimees"] = len(perimees)
        _compacter(db)
    finally:
        cache.fermer()
    res["apres"] = _poids_cache()
    return res


def vider_cache() -> Dict[str, int]:
    """Efface toutes les empreintes et images repères, puis compacte la base."""
    res = {"empreintes": 0, "reperes": 0, "avant": 0, "apres": 0}
    if not _fichiers_cache()[0].is_file():
        return res
    res["avant"] = _poids_cache()
    cache = Cache()
    if not cache.db:
        raise sqlite3.OperationalError("cache illisible")
    try:
        with cache.db:
            res["empreintes"] = cache.db.execute("DELETE FROM empreintes").rowcount
            res["reperes"] = cache.db.execute("DELETE FROM reperes").rowcount
        _compacter(cache.db)
    finally:
        cache.fermer()
    res["apres"] = _poids_cache()
    return res


def entretenir_cache(vider: bool, nettoyer: bool) -> bool:
    """Lance --vider-cache ou --nettoyer-cache et affiche le bilan. False en cas d'erreur."""
    emplacement = DOSSIER_CACHE / "empreintes.db"
    try:
        if vider:
            r = vider_cache()
            if not r["avant"]:
                print(sty(f"  ✓ Aucun cache à vider ({propre(str(emplacement))} n'existe pas).", "ok"))
                return True
            ne, nr = r['empreintes'], r['reperes']
            print(sty(f"  ✓ Cache vidé : {pl(ne, 'empreinte')} et {pl(nr, 'image repère', 'images repères')} "
                      f"{accord(ne + nr, 'effacée')}, {formater_taille(max(r['avant'] - r['apres'], 0))} "
                      f"{accord(max(r['avant'] - r['apres'], 0), 'libéré')}.", "ok"))
            print(sty("     Les vidéos seront entièrement relues à la prochaine analyse.", "dim"))
        else:
            r = nettoyer_cache()
            if not r["avant"]:
                print(sty(f"  ✓ Aucun cache à nettoyer ({propre(str(emplacement))} n'existe pas).", "ok"))
                return True
            print(sty(f"  ✓ Cache nettoyé : {pl(r['verifiees'], 'empreinte')} {accord(r['verifiees'], 'vérifiée')}, "
                      f"{nombre(r['supprimees'])} {accord(r['supprimees'], 'supprimée')} "
                      f"(vidéo disparue ou modifiée), {pl(r['reperes'], 'image repère', 'images repères')} "
                      f"{accord(r['reperes'], 'supprimée')}.", "ok"))
            print(sty(f"     Taille : {formater_taille(r['avant'])} → {formater_taille(r['apres'])} "
                      f"({formater_taille(max(r['avant'] - r['apres'], 0))} "
                      f"{accord(max(r['avant'] - r['apres'], 0), 'libéré')}).", "dim"))
            if r["disque_absent"]:
                nd = r['disque_absent']
                print(sty(f"     {pl(nd, 'empreinte')} {accord(nd, 'conservée')} : "
                          f"{'son' if nd < 2 else 'leur'} disque n'est pas branché.", "warn"))
        return True
    except (OSError, sqlite3.Error) as e:
        print(sty(f"  × Entretien du cache impossible : {e}", "err"))
        return False


def _est_sous(chemin: Path, dossier: Path) -> bool:
    try:
        chemin.resolve().relative_to(dossier.resolve())
        return True
    except (OSError, ValueError):
        return False


def lister(dossier: Path, erreurs: Optional[List[Tuple[Path, str]]] = None,
           exclure: Optional[List[Path]] = None) -> List[Path]:
    """Vidéos du dossier et de ses sous-dossiers. Les sous-dossiers illisibles (droits…) sont signalés
    dans erreurs au lieu d'être ignorés en silence comme dans l'original.
    exclure : dossiers à ne pas parcourir (l'autre racine, si les deux arbres se chevauchent)."""
    res, tty, k = [], sys.stdout.isatty(), 0
    exclus = []
    for p in exclure or []:
        try:
            exclus.append(p.resolve())
        except OSError:
            exclus.append(p)

    def signaler(e: OSError):
        if erreurs is not None:
            erreurs.append((Path(e.filename or dossier), f"dossier illisible ({e.strerror or e})"))

    def saute(p: Path) -> bool:
        try:
            r = p.resolve()
        except OSError:
            r = p
        return any(r == e or _est_sous(r, e) for e in exclus)

    for k, (racine, dirs, fichiers) in enumerate(os.walk(dossier, onerror=signaler), 1):
        dirs[:] = [d for d in dirs if d != DOSSIER_DOUBLONS and not saute(Path(racine) / d)]
        res += [Path(racine) / f for f in fichiers if os.path.splitext(f)[1].lower() in EXT_VIDEOS]
        if tty:
            rot = SPINNER[int(time.monotonic() * 12) % len(SPINNER)]
            print(f"\r   {sty(rot, 'info')} Recherche  {pl(k, 'dossier')} {accord(k, 'parcouru')}, "
                  f"{pl(len(res), 'vidéo')}…", end="", flush=True)
    if tty:
        print(f"\r   {sty('✓', 'ok')} Recherche  {pl(k, 'dossier')} {accord(k, 'parcouru')}, "
              f"{pl(len(res), 'vidéo')}    ")
    return sorted(res)


def ligne_analysee(v: Video, raison: str) -> str:
    nom = couper_milieu(v.chemin.name, max(20, shutil.get_terminal_size((120, 30)).columns - 32))
    puce = sty("!", "warn") if raison else sty("✓", "ok")
    return (f"   {puce} {formater_secondes(v.secondes):>8}  {sty(f'{formater_taille(v.taille):>8}', 'dim')}  "
            f"{sty(nom, 'warn' if raison else 'dim')}")


def afficher_temps(lues: List[Video], duree: float):
    if not lues:
        return
    poids = sum(v.taille for v in lues)
    print(sty(f"   · {pl(len(lues), 'vidéo')} {accord(len(lues), 'lue')}, {formater_taille(poids)} "
              f"en {formater_duree(duree)} : "
              f"{formater_secondes(duree / len(lues))} par vidéo en moyenne", "info"))
    if len(lues) > 3:
        print(sty("     Les plus longues :", "dim"))
        for v in sorted(lues, key=lambda v: -v.secondes)[:3]:
            print(sty(f"     {formater_secondes(v.secondes):>8}  {formater_taille(v.taille):>8}  "
                      f"{propre(v.chemin.name)}", "dim"))


def analyser(dossier: Path, exclure: Optional[List[Path]] = None) -> Tuple[List[Video], List[Tuple[Path, str]], int]:
    """Retourne (vidéos, illisibles [(chemin, raison)], nb d'empreintes reprises du cache)."""
    videos: List[Video] = []
    illisibles: List[Tuple[Path, str]] = []
    a_lire: List[Video] = []
    fichiers = lister(dossier, illisibles, exclure)
    cache = Cache()
    try:
        for p in fichiers:
            try:
                st = p.stat()
            except OSError as e:
                illisibles.append((p, f"accès impossible ({e.strerror})"))
                continue
            v = Video(p, st.st_size, st.st_mtime_ns)
            (videos if cache.lire(v) else a_lire).append(v)
        nb_cache = len(videos)

        def recevoir(v: Video, raison: str):
            if raison:
                illisibles.append((v.chemin, raison))
                return
            videos.append(v)
            if CHROMAPRINT:
                cache.ecrire(v)
            else:  # empreinte sans le son : ne pas la mémoriser, elle serait incomplète
                v.memo = str(v.chemin)

        debut = time.monotonic()
        en_parallele("Analyse", lire_et_analyser, a_lire, recevoir, ligne_analysee,
                     si_erreur=lambda v, e: f"erreur inattendue ({type(e).__name__} : {e})")
        afficher_temps(a_lire, time.monotonic() - debut)
    finally:
        cache.fermer()
    return sorted(videos, key=lambda v: str(v.chemin)), sorted(illisibles), nb_cache


# ════════════════════════════════════════════════════════════════════
# COMPARAISON
# Dans une paire (a, b), a est toujours la plus courte.
# Décalage d : l'instant t de a se trouve à l'instant t + d de b.
# ════════════════════════════════════════════════════════════════════

def ordre(videos, i: int, j: int) -> Tuple[int, int]:
    return (i, j) if (videos[i].duree, i) <= (videos[j].duree, j) else (j, i)


def _paires_par_panier(cles: np.ndarray, maxi: int = PANIER_MAX) -> Tuple[np.ndarray, np.ndarray]:
    """Toutes les paires (i, j), i avant j, d'entrées de même clé, dans les paniers de 2 à maxi entrées.
    Tri stable : l'ordre d'origine est conservé dans chaque panier. Paniers de même taille traités
    ensemble (np.triu_indices) : aucune boucle Python par entrée."""
    vide = np.zeros(0, np.intp)
    if len(cles) < 2:
        return vide, vide
    ordre = np.argsort(cles, kind="stable")
    triees = cles[ordre]
    debuts = np.flatnonzero(np.r_[True, triees[1:] != triees[:-1]])
    tailles = np.diff(np.r_[debuts, len(triees)])
    gauche, droite = [vide], [vide]
    for s in np.unique(tailles):
        if s < 2 or s > maxi:
            continue
        d = debuts[tailles == s][:, None]
        ti, tj = np.triu_indices(int(s), 1)
        gauche.append(ordre[(d + ti).ravel()])
        droite.append(ordre[(d + tj).ravel()])
    return np.concatenate(gauche), np.concatenate(droite)


def _rangs(videos: List[Video]) -> np.ndarray:
    """rang[n] : place de la vidéo n dans l'ordre (durée, n), comme ordre()."""
    tri = sorted(range(len(videos)), key=lambda n: (videos[n].duree, n))
    rang = np.empty(len(videos), np.int64)
    rang[tri] = np.arange(len(videos))
    return rang


def _orienter(rang: np.ndarray, n1, n2, d) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Paire (a, b) avec a la plus courte ; le décalage est exprimé depuis a."""
    premier = rang[n1] < rang[n2]
    return np.where(premier, n1, n2), np.where(premier, n2, n1), np.where(premier, d, -d)


def _compter(a: np.ndarray, b: np.ndarray, d: np.ndarray) -> Dict[Tuple[int, int], Counter]:
    """Votes {(a, b): Counter({décalage: nombre})}. (a, b, d) codés en un seul entier : np.unique 1D,
    bien plus rapide que np.unique(axis=0) sur des millions de paires."""
    votes: Dict[Tuple[int, int], Counter] = defaultdict(Counter)
    if not len(a):
        return votes
    a, b, d = (np.asarray(x, np.int64) for x in (a, b, d))
    n = int(max(a.max(), b.max())) + 1
    dmin = int(d.min())
    largeur_d = int(d.max()) - dmin + 1
    cles, nb = np.unique((a * n + b) * largeur_d + (d - dmin), return_counts=True)
    paire, dec = np.divmod(cles, largeur_d)
    pa, pb = np.divmod(paire, n)
    for x, y, z, c in zip(pa.tolist(), pb.tolist(), (dec + dmin).tolist(), nb.tolist()):
        votes[x, y][z] = c
    return votes


def votes_son(videos: List[Video]) -> Dict[Tuple[int, int], Counter]:
    """Pour chaque paire partageant des valeurs sonores : {décalage: nombre de valeurs communes}."""
    # très grosse vidéothèque : on n'indexe qu'une partie des valeurs (la même pour toutes les vidéos)
    total, garde = sum(len(v.son) for v in videos), 0
    while total >> garde > 3_000_000:
        garde += 1
    l_val: List[np.ndarray] = []
    l_num: List[np.ndarray] = []
    l_pos: List[np.ndarray] = []
    for n, v in enumerate(videos):
        s = np.asarray(v.son, np.uint32)
        if not len(s):
            continue
        retenir = np.ones(len(s), bool)
        retenir[1:] = s[1:] != s[:-1]          # une valeur répétée n'est indexée qu'une fois
        if garde:
            melange = (s.astype(np.uint64) * np.uint64(2654435761)) & np.uint64(0xFFFFFFFF)
            retenir &= (melange >> np.uint64(32 - garde)) == 0
        pos = np.flatnonzero(retenir)
        l_val.append(s[pos])
        l_num.append(np.full(len(pos), n, np.int64))
        l_pos.append(pos.astype(np.int64))
    if not l_val:
        return defaultdict(Counter)
    valeurs, numeros, positions = np.concatenate(l_val), np.concatenate(l_num), np.concatenate(l_pos)
    i, j = _paires_par_panier(valeurs)
    autre = numeros[i] != numeros[j]
    i, j = i[autre], j[autre]
    return _compter(*_orienter(_rangs(videos), numeros[i], numeros[j], positions[j] - positions[i]))


def votes_image(videos: List[Video]) -> Dict[Tuple[int, int], Counter]:
    """Pour chaque paire ayant des images clés semblables : {décalage en demi-secondes: nombre}.
    Recherche par bandes (LSH) : deux empreintes à ≤ 10 bits d'écart ont au moins une bande de 16 bits
    identique. Correction : l'original sautait une paire déjà « comptée » dans une bande précédente
    même quand le panier de cette bande était trop plein pour être compté : la paire était perdue."""
    l_num: List[np.ndarray] = []
    l_t: List[np.ndarray] = []
    l_h: List[np.ndarray] = []
    for n, v in enumerate(videos):
        h = np.asarray(v.hashs, np.uint64)
        t = np.asarray(v.temps, np.float64)
        m = min(len(h), len(t))
        h, t = h[:m], t[:m]
        utile = h != 0
        l_num.append(np.full(int(utile.sum()), n, np.int64))
        l_t.append(t[utile])
        l_h.append(h[utile])
    if not l_num:
        return defaultdict(Counter)
    numeros, instants, hashs = np.concatenate(l_num), np.concatenate(l_t), np.concatenate(l_h)
    rang = _rangs(videos)
    bandes = [((hashs >> np.uint64(16 * b)) & np.uint64(0xFFFF)).astype(np.int64) for b in range(4)]
    tailles = []  # (valeurs, effectifs) des paniers de chaque bande
    A, B, D = [], [], []
    for bande in range(4):
        valeurs, effectifs = np.unique(bandes[bande], return_counts=True)
        tailles.append((valeurs, effectifs))
        i, j = _paires_par_panier(bandes[bande])
        if not len(i):
            continue
        diff = hashs[i] ^ hashs[j]
        ok = (numeros[i] != numeros[j]) & (np.bitwise_count(diff) <= ECART_HASH_MAX)
        for b in range(bande):
            meme = ((diff >> np.uint64(16 * b)) & np.uint64(0xFFFF)) == 0
            vals, eff = tailles[b]
            comptee = eff[np.searchsorted(vals, bandes[b][i])] <= PANIER_MAX
            ok &= ~(meme & comptee)  # déjà comptée dans la bande b
        i, j = i[ok], j[ok]
        a, b_, d = _orienter(rang, numeros[i], numeros[j], instants[j] - instants[i])
        A.append(a)
        B.append(b_)
        D.append(np.rint(2 * d).astype(np.int64))  # rint = round() de Python (arrondi pair)
    if not A:
        return defaultdict(Counter)
    return _compter(np.concatenate(A), np.concatenate(B), np.concatenate(D))


def meilleurs_decalages(votes: Counter, minimum: int, ecart: int) -> List[int]:
    """Décalages les plus votés (voisins immédiats additionnés), suffisamment distincts.
    Égalité départagée par |d| puis d : résultat indépendant de l'ordre d'insertion des votes."""
    lisses = {d: votes[d] * 1.01 + votes.get(d - 1, 0) + votes.get(d + 1, 0) for d in votes}
    res: List[int] = []
    for d, n in sorted(lisses.items(), key=lambda x: (-x[1], abs(x[0]), x[0])):
        if n < minimum or len(res) == NB_DECALAGES:
            break
        if all(abs(d - r) > ecart for r in res):
            res.append(d)
    return res


def part_son(a: Video, b: Video, decalages: List[int]) -> Optional[float]:
    """Part du son de a retrouvée dans b. None si a n'a pas assez de son (muet, silence).
    Vectorisé : tous les blocs d'environ 4 s comparés d'un coup pour chaque décalage."""
    sa, sb = np.asarray(a.son, np.uint32), np.asarray(b.son, np.uint32)
    debuts = np.arange(0, len(sa) - BLOC_SON // 2 + 1, BLOC_SON)
    if not len(debuts):
        return None
    longueurs = np.minimum(debuts + BLOC_SON, len(sa)) - debuts
    cols = np.arange(BLOC_SON)
    dedans = cols[None, :] < longueurs[:, None]
    # le dernier bloc, plus court, est complété par sa propre dernière valeur (variété inchangée)
    blocs = sa[np.minimum(debuts[:, None] + cols, len(sa) - 1)]
    tries = np.sort(blocs, axis=1)
    utiles = 1 + (tries[:, 1:] != tries[:, :-1]).sum(1) > 3       # sinon : silence
    nb_utiles = int(utiles.sum())
    if not (nb_utiles and nb_utiles * BLOC_SON * PAS_SON >= min(4, a.duree / 2)):
        return None
    seuil = ERREUR_SON_MAX * 32 * longueurs
    trouve = np.zeros(len(debuts), bool)
    for d in sorted({int(d) + e for d in decalages for e in (0, -1, 1)}):
        ok = utiles & ~trouve & (debuts + d >= 0) & (debuts + d + longueurs <= len(sb))
        lignes = np.flatnonzero(ok)
        if not len(lignes):
            continue
        x = blocs[lignes] ^ sb[np.minimum(debuts[lignes, None] + d + cols, len(sb) - 1)]
        erreurs = np.where(dedans[lignes], np.bitwise_count(x), 0).sum(1)
        trouve[lignes[erreurs <= seuil[lignes]]] = True
    return int(trouve.sum()) / nb_utiles


_reperes: Dict[Tuple[Path, float], Optional[np.ndarray]] = {}
_verrous_video: Dict[Path, threading.Lock] = {}


_UNIE = np.zeros(0, np.float64)   # image unie : ne prouve rien


def utile(image: Optional[np.ndarray]) -> bool:
    return image is not None and len(image) > 0


def reperes(v: Video, instants: List[float]) -> List[Optional[np.ndarray]]:
    with _verrou:  # création du verrou de la vidéo sans course entre deux threads
        verrou = _verrous_video.setdefault(v.chemin, threading.Lock())
    with verrou:  # deux comparaisons simultanées n'extraient pas les mêmes images
        return _extraire_reperes(v, instants)


def _extraire_reperes(v: Video, instants: List[float]) -> List[Optional[np.ndarray]]:
    """Images aux instants donnés, réduites en 16 × 16 (vide si unie, None si illisible).
    Un seul ffmpeg pour toutes : c'est son démarrage qui coûte le plus cher."""
    cles = [(v.chemin, round(max(t, 0), 2)) for t in instants]
    manquants = [c for c in dict.fromkeys(cles) if c not in _reperes]
    if manquants:
        with tempfile.TemporaryDirectory(prefix="doublons_", ignore_cleanup_errors=True) as tmp:
            entrees, sorties = [], []
            for k, (_, t) in enumerate(manquants):
                entrees += ["-threads", "1", "-ss", f"{t:.2f}", "-i", str(v.chemin)]
                sorties += ["-map", f"{k}:V:0", "-frames:v", "1", "-vf",
                            f"scale={COTE}:{COTE}:flags=area,format=gray", "-f", "rawvideo",
                            os.path.join(tmp, f"{k}.raw")]
            lancer(["ffmpeg", "-v", "error", "-y"] + entrees + sorties, 120)
            for k, cle in enumerate(manquants):
                try:
                    brut = Path(tmp, f"{k}.raw").read_bytes()
                except OSError:
                    brut = b""
                image = None
                if len(brut) >= TAILLE_IMAGE:
                    g = reduire(brut, v.bords, 16, 16)
                    image = g if float(((g - g.mean()) ** 2).sum()) > 256 * 4 ** 2 else _UNIE
                _reperes[cle] = image
    return [_reperes[c] for c in cles]


def correlation(a, b) -> float:
    a = np.asarray(a, np.float64)
    b = np.asarray(b, np.float64)
    a, b = a - a.mean(), b - b.mean()
    normes = float(np.sqrt(np.dot(a, a) * np.dot(b, b)))
    return float(np.dot(a, b)) / normes if normes else 0.0


def images_semblables(a, b) -> bool:
    a = np.asarray(a, np.float64)
    b = np.asarray(b, np.float64)
    if correlation(a, b) >= RESSEMBLANCE_MIN:
        return True
    ecarts = a - b
    milieu = np.sort(ecarts)[len(ecarts) // 2]
    gardes = np.argsort(np.abs(ecarts - milieu), kind="stable")[:int(len(a) * (1 - PART_AJOUT))]
    return correlation(a[gardes], b[gardes]) >= RESSEMBLANCE_AJOUT


def comparer_images(a: Video, b: Video, decalages: List[float]) -> Tuple[bool, bool]:
    """Compare 12 instants de a avec b. Retourne (même image, image trop fixe pour conclure)."""
    instants = [a.duree * (k + 0.5) / NB_REPERES for k in range(NB_REPERES)]
    # les images unies (noir…) ne prouvent rien : on les laisse de côté
    images = [(t, ga) for t, ga in zip(instants, reperes(a, instants)) if utile(ga)]
    trouves: Dict[float, np.ndarray] = {}
    for d in decalages:
        restants = [(t, ga) for t, ga in images if t not in trouves and 0 <= t + d < b.duree]
        if not restants:
            continue
        for (t, ga), gb in zip(restants, reperes(b, [t + d for t, _ in restants])):
            if utile(gb) and images_semblables(ga, gb):
                trouves[t] = gb
    paires = [(ga, trouves.get(t)) for t, ga in images]
    communes = [(ga, gb) for ga, gb in paires if gb is not None]
    if len(paires) < 4 or len(communes) < PART_IMAGE_MIN * len(paires):
        return False, False
    # plan fixe : si l'image ressemble aussi à celles d'autres instants, elle ne prouve rien
    n = len(communes)
    croisees = sum(images_semblables(communes[i][0], communes[(i + n // 2) % n][1]) for i in range(n))
    fixe = croisees > 0.6 * n
    return True, fixe


@dataclass
class Relation:
    a: int                       # la plus courte
    b: int
    genre: str                   # doublon / extrait / verifier
    note: str = ""


def confirmer(videos, i: int, j: int, son: Counter, image: Counter) -> Optional[Relation]:
    a, b = videos[i], videos[j]
    # copie exacte (même taille, mêmes octets) : doublon certain, même si l'image est trop uniforme
    # pour être comparée (l'original la classait « À vérifier »)
    if a.taille == b.taille and meme_contenu(a, b):
        return Relation(i, j, "doublon", "copie exacte")
    d_son = meilleurs_decalages(son, 3, 3)
    part = part_son(a, b, d_son)
    meme_son = bool(d_son) and part is not None and part >= PART_SON_MIN
    if meme_son:
        decalages = [d * PAS_SON for d in d_son]
    else:
        decalages = [d / 2 for d in meilleurs_decalages(image, 3, 1)]
        if b.duree - a.duree <= max(1.0, 0.01 * b.duree) and 0 not in decalages:
            decalages.append(0.0)
        if not decalages:
            return None
    meme_image, fixe = comparer_images(a, b, decalages)
    genre = "extrait" if a.duree < SEUIL_EXTRAIT * b.duree else "doublon"
    if meme_son:
        return Relation(i, j, genre) if meme_image else \
            Relation(i, j, "verifier", "même son, image différente ou non comparable")
    if not meme_image:
        return None
    if part is not None and b.a_du_son:
        return None if fixe else Relation(i, j, genre)
    if fixe:
        return Relation(i, j, "verifier", "même plan fixe, pas de son à comparer")
    return Relation(i, j, genre)


def note_son(ref: Video, v: Video) -> str:
    """Différence de son entre deux versions de la même vidéo."""
    if ref.a_du_son != v.a_du_son:
        return "sans son" if ref.a_du_son else "avec son"
    a, b = sorted((ref, v), key=lambda x: x.duree)
    decalages = meilleurs_decalages(votes_son([a, b]).get((0, 1), Counter()), 3, 3)
    part = part_son(a, b, decalages)
    return "son différent" if part is not None and part < PART_SON_MIN else ""


class Familles:
    """Vidéos reliées entre elles (union-find)."""

    def __init__(self, n: int):
        self.parent = list(range(n))

    def racine(self, x: int) -> int:
        while self.parent[x] != x:
            x = self.parent[x]
        return x

    def unir(self, a: int, b: int):
        self.parent[self.racine(a)] = self.racine(b)


def candidats_evidents(videos: List[Video]) -> set:
    """Paires à vérifier même sans votes : même durée et première image UTILE semblable, ou même taille
    et mêmes empreintes (copie exacte probable). L'original prenait la toute première image clé, souvent
    noire (hash 0) : toutes les vidéos de même durée commençant par du noir devenaient candidates
    deux à deux (O(n²) extractions ffmpeg inutiles, ex. une série d'épisodes de 22 min)."""
    candidats = set()
    premiers = [next((int(h) for h in v.hashs if h), None) for v in videos]
    tri = sorted(range(len(videos)), key=lambda n: (videos[n].duree, n))
    for k, i in enumerate(tri):
        if premiers[i] is None:
            continue
        for j in tri[k + 1:]:
            if videos[j].duree - videos[i].duree > max(1.0, 0.01 * videos[j].duree):
                break
            hi, hj = premiers[i], premiers[j]
            if hi is not None and hj is not None and (hi ^ hj).bit_count() <= ECART_HASH_MAX:
                candidats.add((i, j))
    par_taille: Dict[int, List[int]] = defaultdict(list)
    for n, v in enumerate(videos):
        par_taille[v.taille].append(n)
    for groupe in par_taille.values():
        for x, i in enumerate(groupe):
            for j in groupe[x + 1:]:
                if np.array_equal(videos[i].hashs, videos[j].hashs) and np.array_equal(videos[i].son, videos[j].son):
                    candidats.add(ordre(videos, i, j))
    return candidats


def comparer(videos: List[Video]) -> List[Relation]:
    if sys.stdout.isatty():
        print(f"   {sty('…', 'info')} Comparaison des empreintes", end="\r", flush=True)
    son, image = votes_son(videos), votes_image(videos)
    candidats = {p for p, c in son.items() if meilleurs_decalages(c, 3, 3)}
    candidats |= {p for p, c in image.items() if meilleurs_decalages(c, 3, 1)}
    candidats |= candidats_evidents(videos)
    relations: List[Relation] = []
    familles = Familles(len(videos))
    vide: Counter = Counter()
    erreurs: List[str] = []

    def verifier(p: Tuple[int, int]) -> Optional[Relation]:
        i, j = p
        ri, rj = familles.racine(i), familles.racine(j)
        if ri == rj:
            return None  # déjà reliées par une autre copie : inutile de revérifier
        if videos[i].duree < SEUIL_EXTRAIT * videos[j].duree and any(
                r.genre == "extrait" and {familles.racine(r.a), familles.racine(r.b)} == {ri, rj}
                for r in list(relations)):
            return None  # déjà connu comme extrait d'une autre copie
        return confirmer(videos, i, j, son.get(p, vide), image.get(p, vide))

    def recevoir(_, r: Optional[Relation]):
        if r:
            relations.append(r)
            if r.genre == "doublon":
                familles.unir(r.a, r.b)

    def si_erreur(p: Tuple[int, int], exc: Exception):
        erreurs.append(f"{videos[p[0]].chemin.name} / {videos[p[1]].chemin.name} : {type(exc).__name__} {exc}")

    def force(p: Tuple[int, int]) -> int:
        return max([*son.get(p, vide).values(), *image.get(p, vide).values()], default=0)

    # les ressemblances les plus fortes d'abord : elles évitent le plus de vérifications
    cache = Cache()
    _reperes.clear()
    _verrous_video.clear()
    cache.lire_reperes(videos)
    connus = set(_reperes)
    try:
        en_parallele("Vérifie", verifier, sorted(candidats, key=lambda p: (-force(p), p)), recevoir,
                     si_erreur=si_erreur)
    finally:
        cache.ecrire_reperes(videos, connus)
        cache.fermer()
    if erreurs:
        print(sty(f"   ! {pl(len(erreurs), 'comparaison')} {accord(len(erreurs), 'impossible')}, "
                  f"{accord(len(erreurs), 'paire ignorée', 'paires ignorées')} :", "warn"))
        for e in erreurs[:3]:
            print(sty(f"     {propre(e)}", "dim"))
    return relations


def grouper(videos: List[Video], relations: List[Relation]) -> List[List[int]]:
    """Groupes de doublons, la version à garder (★) d'abord ; le groupe le plus lourd en premier."""
    familles = Familles(len(videos))
    for r in relations:
        if r.genre == "doublon":
            familles.unir(r.a, r.b)
    groupes = defaultdict(list)
    for n in range(len(videos)):
        groupes[familles.racine(n)].append(n)

    def trier(groupe: List[int]) -> List[int]:
        """★ = la plus légère parmi les versions complètes et avec du son, quelle que soit l'image."""
        complete = (1 - PART_COUPE_MAX) * max(videos[n].duree for n in groupe)
        sonore = any(videos[n].a_du_son for n in groupe)

        def cle(n: int):
            v = videos[n]
            return v.duree < complete, sonore and not v.a_du_son, v.taille, str(v.chemin)

        return sorted(groupe, key=cle)

    res = [trier(g) for g in groupes.values() if len(g) > 1]
    return sorted(res, key=lambda g: -sum(videos[n].taille for n in g[1:]))


_identiques: Dict[tuple, bool] = {}
BLOC_LECTURE = 1024 ** 2


def meme_contenu(a: Video, b: Video) -> bool:
    """Mêmes octets ? Comparaison directe par blocs de 1 Mio, arrêtée à la première différence :
    l'original calculait deux empreintes BLAKE2 complètes (fichiers lus en entier même s'ils diffèrent
    dès le début, et ★ relue pour chaque copie). Résultat mémorisé ; n'exige plus Python 3.11."""
    if a.taille != b.taille:
        return False
    cle = tuple(sorted([(str(a.chemin), a.mtime), (str(b.chemin), b.mtime)]))
    if cle in _identiques:
        return _identiques[cle]
    try:
        with open(a.chemin, "rb") as fa, open(b.chemin, "rb") as fb:
            while True:
                x, y = fa.read(BLOC_LECTURE), fb.read(BLOC_LECTURE)
                if x != y:
                    resultat = False
                    break
                if not x:
                    resultat = True
                    break
    except OSError:
        return False
    _identiques[cle] = resultat
    return resultat


# ════════════════════════════════════════════════════════════════════
# DÉPLACEMENT DES DOUBLONS
# ════════════════════════════════════════════════════════════════════

@dataclass
class Doublon:
    video: Video
    ref: Video                   # la version ★ qui reste en place
    prudence: str = ""           # pourquoi on préfère le garder en place
    diff: str = ""               # différence avec ★, telle qu'affichée
    range_ici: Optional[Path] = None   # nouvel emplacement, une fois déplacé
    extrait: bool = False        # extrait d'une autre vidéo (ref = la vidéo complète qui reste)
    protege: str = ""            # pourquoi un extrait reste quand même en place
    gardiens: List[Video] = field(default_factory=list)   # extrait : vidéos complètes dont il vient


def est_a_ranger(d: Doublon) -> bool:
    """Doublon ordinaire, version « peut-être coupée » ou extrait : à ranger dans « _doublons »."""
    if d.extrait:
        return not d.protege
    return not d.prudence or d.prudence == "peut-être coupée"


def categorie(d: Doublon) -> str:
    if d.extrait:
        return "extrait"
    return "coupée" if d.prudence == "peut-être coupée" else "doublon"


def trouver_extraits(videos: List[Video], relations: List[Relation], doublons: List[Doublon],
                     groupes: List[List[int]]) -> List[Doublon]:
    """Extraits (genre « extrait ») : la vidéo la plus courte de chaque paire, une seule fois même si
    elle est l'extrait de plusieurs vidéos. La vidéo complète (la plus longue) n'est jamais rangée
    pour cette raison : seulement si elle est elle-même un doublon, une version « peut-être coupée »
    ou l'extrait d'une vidéo encore plus longue (chaîne).
    Un extrait déjà présent parmi les doublons est simplement marqué (extrait=True).
    Reste en place un extrait qui est ★ d'un groupe dont une copie reste, un extrait lié
    physiquement à une autre vidéo, ou un extrait dont aucune vidéo complète ne resterait."""
    sources: Dict[Path, List[Video]] = {}
    for r in relations:
        if r.genre != "extrait":
            continue
        a, b = videos[r.a], videos[r.b]
        court, long = (a, b) if a.duree <= b.duree else (b, a)
        liste = sources.setdefault(court.chemin, [])
        if all(v.chemin != long.chemin for v in liste):
            liste.append(long)
    if not sources:
        return []
    par_chemin = {v.chemin: v for v in videos}
    par_video = {d.video.chemin: d for d in doublons}
    copies_gardees = {d.ref.chemin for d in doublons if not est_a_ranger(d)}
    liens = set()
    for g in groupes:  # liens physiques : même fichier sur le disque, déplacer ne libère rien
        for n in g:
            for m in g:
                if n != m:
                    try:
                        if os.path.samefile(videos[n].chemin, videos[m].chemin):
                            liens.update((videos[n].chemin, videos[m].chemin))
                    except OSError:
                        pass
    for d in doublons:
        if d.prudence.startswith("même fichier"):
            liens.update((d.video.chemin, d.ref.chemin))

    def protege_extrait(chemin: Path) -> bool:
        return chemin in copies_gardees or chemin in liens

    def reste_ici(chemin: Path) -> bool:
        """Cette vidéo elle-même restera-t-elle en place ?"""
        if chemin in sources:
            return protege_extrait(chemin)
        d = par_video.get(chemin)
        return d is None or not est_a_ranger(d)

    def representant(chemin: Path, vus: frozenset = frozenset()) -> Optional[Video]:
        """Une vidéo qui restera en place et qui contient celle-ci : elle-même, la ★ de son groupe,
        ou la vidéo complète dont elle est l'extrait (chaîne)."""
        if chemin in vus:
            return None
        vus = vus | {chemin}
        if reste_ici(chemin):
            return par_chemin[chemin]
        if chemin in sources:
            for s in sources[chemin]:
                trouve = representant(s.chemin, vus)
                if trouve:
                    return trouve
        d = par_video.get(chemin)
        if d is not None:
            return representant(d.ref.chemin, vus)
        return None

    resultat = []
    for chemin in sorted(sources, key=lambda c: (par_chemin[c].duree, str(c))):
        v = par_chemin[chemin]
        gardiens = sources[chemin]
        ref = None
        for s in gardiens:  # d'abord une vidéo complète qui reste elle-même en place
            if reste_ici(s.chemin) and s.chemin not in sources:
                ref = s
                break
        if ref is None:
            for s in gardiens:
                ref = representant(s.chemin)
                if ref:
                    break
        protege = ""
        if chemin in copies_gardees:
            protege = "★ d'un groupe dont une copie reste en place"
        elif chemin in liens:
            protege = "même fichier sur le disque (lien physique)"
        elif ref is None:
            protege = "aucune vidéo complète ne resterait en place"
        existant = par_video.get(chemin)
        if existant is not None:
            # déjà dans un groupe de doublons : une seule entrée, marquée comme extrait
            if not protege:
                existant.extrait = True
                existant.gardiens = gardiens
                if ref is not None and not est_a_ranger(existant):
                    existant.ref = ref
            continue
        resultat.append(Doublon(v, ref or gardiens[0], "", "extrait", extrait=True, protege=protege,
                                gardiens=gardiens))
    return resultat


def _copier_puis_effacer(src: Path, dst: Path):
    """Entre deux disques : copie vérifiée, puis effacement de l'original."""
    partiel = dst.with_name(dst.name + ".partiel")
    try:
        shutil.copy2(src, partiel)
        if partiel.stat().st_size != src.stat().st_size:
            raise OSError(errno.EIO, "copie incomplète")
        os.rename(partiel, dst)
    except BaseException:
        partiel.unlink(missing_ok=True)
        raise
    try:
        os.unlink(src)
    except OSError:
        dst.unlink(missing_ok=True)  # original verrouillé : on ne laisse pas deux exemplaires
        raise


def deplacer_fichier(src: Path, dst: Path):
    """Déplace sans jamais écraser ; entre deux disques, l'original n'est effacé qu'après vérification."""
    if dst.exists():
        raise FileExistsError(errno.EEXIST, "la destination existe déjà")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        # sous Linux/macOS, os.rename ÉCRASE sans prévenir un fichier apparu entre-temps ; un lien
        # physique échoue si la destination existe (atomique), puis on retire l'ancien nom
        try:
            os.link(src, dst, follow_symlinks=False)
        except FileExistsError:
            raise
        except OSError as e:
            if e.errno == errno.EXDEV:
                return _copier_puis_effacer(src, dst)
            # système de fichiers sans liens physiques (exFAT, FAT32, partage réseau…) : rename classique
        else:
            try:
                os.unlink(src)
            except OSError:
                dst.unlink(missing_ok=True)
                raise
            return
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV and getattr(e, "winerror", None) != 17:
            raise
    _copier_puis_effacer(src, dst)


def destination_libre(chemin: Path, dossier: Path, destination: Path, prises: set) -> Path:
    """Même arborescence sous la destination ; « nom (2).mp4 » si le nom est déjà pris."""
    base = destination / chemin.relative_to(dossier)
    dst, k = base, 2
    while str(dst).lower() in prises or dst.exists():
        dst = base.with_name(f"{base.stem} ({k}){base.suffix}")
        k += 1
    prises.add(str(dst).lower())
    return dst


def ecrire_recap(doublons: List[Doublon], paires: List[Tuple[str, Video, Video]], dossier: Path,
                 fichier: Path) -> bool:
    """Récapitulatif lisible : chaque original (★) suivi de ses doublons, avec les chemins complets."""
    groupes: Dict[Path, List[Doublon]] = defaultdict(list)
    etoiles_extraites = {d.ref.chemin for d in doublons if not d.extrait}
    for d in doublons:
        # un extrait qui est ★ de son propre groupe y figure déjà en tête : pas de seconde ligne
        if d.extrait and d.video.chemin in etoiles_extraites:
            continue
        groupes[d.ref.chemin].append(d)

    def decrire(v: Video, *suite: str) -> str:
        return " · ".join([formater_duree(v.duree), f"{v.largeur}×{v.hauteur}", formater_taille(v.taille),
                           *filter(None, suite)])

    def absent(chemin: Path) -> str:
        return "" if chemin.exists() else "⚠ N'EXISTE PLUS à cet emplacement"

    lignes = [f"DOUBLONS VIDÉO — {dossier}",
              f"État au {time.strftime('%Y-%m-%d %H:%M')} : {len(groupes)} original(aux), {len(doublons)} doublon(s)",
              "ORIGINAL = la version à garder (★) : la plus légère, sauf si elle est muette ou coupée.",
              "RANGÉ = déplacé dans « _doublons » après confirmation : doublon, version « peut-être coupée »",
              "        ou extrait (la vidéo complète d'un extrait reste en place).", ""]
    deplaces = {d.video.chemin: d for d in doublons if d.range_ici}
    for k, (ref, copies) in enumerate(groupes.items(), 1):
        lignes += ["─" * 100, f"GROUPE {k}", ""]
        if ref in deplaces:  # la ★ de ce groupe était elle-même un extrait : rangée aussi
            e = deplaces[ref]
            lignes += [f"EXTRAIT    {ref}", f"  extrait rangé ici : {e.range_ici}",
                       f"           {decrire(e.video, '★ de ce groupe, extrait d' + chr(39) + 'une autre vidéo')}", ""]
        else:
            lignes += [f"ORIGINAL   {ref}", f"           {decrire(copies[0].ref, absent(ref))}", ""]
        for d in copies:
            ici = d.range_ici or d.video.chemin
            etiquette = {"extrait": "= EXTRAIT ", "coupée": "= COUPÉE  "}.get(categorie(d), "= DOUBLON ")
            lignes.append(f"{etiquette} {d.video.chemin}")
            if d.range_ici:
                quoi = {"extrait": "extrait rangé ici", "coupée": "peut-être coupée, rangée ici"}.get(
                    categorie(d), "rangé ici")
                lignes.append(f"  {quoi} : {ici}")
            if d.extrait:
                garde = f"extrait gardé en place : {d.protege}" if d.protege else (
                    "" if d.range_ici else "extrait à ranger dans « _doublons »")
            elif est_a_ranger(d):
                garde = "" if d.range_ici or d.prudence != "peut-être coupée" else \
                    "peut-être coupée, à ranger dans « _doublons »"
            else:
                garde = f"gardé en place : {d.prudence}"
            lignes += [f"           {decrire(d.video, d.diff, garde, absent(ici))}", ""]
    if paires:
        lignes += ["─" * 100, "EXTRAITS ET RESSEMBLANCES À VÉRIFIER", ""]
        etat = {d.video.chemin: d for d in doublons if d.extrait}
        for texte, a, b in paires:
            if texte.startswith("Extrait"):
                court = a if a.duree <= b.duree else b
                e = etat.get(court.chemin)
                if e is not None and e.range_ici:
                    texte = texte.replace("extrait à ranger dans « _doublons »", "extrait rangé dans « _doublons »")
            lignes += [texte] + [f"    {formater_duree(v.duree)}  {v.chemin}" for v in (a, b)] + [""]
    try:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier.write_text("\n".join(lignes), encoding="utf-8-sig")  # accents corrects dans tous les éditeurs
        return True
    except OSError as e:
        print(sty(f"  ! Récapitulatif non écrit : {e.strerror or e}", "warn"))
        return False


def deplacer(choisis: List[Doublon], dossier: Path, destination: Path) -> Tuple[int, int, List[str], bool]:
    """Retourne (nb déplacés, octets, erreurs, interrompu). Une erreur n'arrête pas les autres fichiers."""
    destination.mkdir(parents=True, exist_ok=True)
    n, octets = 0, 0
    erreurs: List[str] = []
    prises: set = set()
    try:
        for i, d in enumerate(choisis):
            src = d.video.chemin
            progression("Déplace", i, len(choisis), src.name, "ok", effacer_a_la_fin=True)
            try:
                st = src.stat()
                if (st.st_size, st.st_mtime_ns) != (d.video.taille, d.video.mtime):
                    raise OSError(errno.EBUSY, "modifié depuis l'analyse")
                if d.extrait:
                    if not any(g.chemin.is_file() for g in (d.gardiens or [d.ref])):
                        raise OSError(errno.ENOENT, "la vidéo complète a disparu, l'extrait reste en place")
                elif not d.ref.chemin.is_file():
                    raise OSError(errno.ENOENT, "la version ★ a disparu, il reste en place")
                dst = destination_libre(src, dossier, destination, prises)
                deplacer_fichier(src, dst)
                d.range_ici = dst
                n, octets = n + 1, octets + d.video.taille
            except OSError as e:
                erreurs.append(f"{src.name} : {e.strerror or e}".replace("★", "gardée"))
        progression("Déplace", len(choisis), len(choisis), "", "ok", effacer_a_la_fin=True)
    except KeyboardInterrupt:
        effacer_ligne()
        return n, octets, erreurs, True
    return n, octets, erreurs, False


def proposer_deplacement(doublons: List[Doublon], dossier: Path):
    if not doublons:
        return
    destination = dossier / DOSSIER_DOUBLONS
    choisis = [d for d in doublons if est_a_ranger(d)]
    if not choisis:
        print(sty("\n  ✓ Rien à ranger.", "ok"))
        return
    print(sty("\n  Simulation : rien n'est déplacé tant que tu n'as pas confirmé.", "warn"))
    # les extraits les plus courts d'abord, et toute vidéo avant celles qui servent de référence
    references = {d.ref.chemin for d in choisis} | {g.chemin for d in choisis for g in d.gardiens}
    choisis.sort(key=lambda d: (d.video.chemin in references, d.video.duree))
    poids = formater_taille(sum(d.video.taille for d in choisis))
    if not confirmer_oui(f"Déplacer {sty(pl(len(choisis), 'vidéo'), 'gras')} ({poids}) dans "
                         f"{destination.name} ? {sty('[o/N]', 'gras')} : "):
        print(sty("  Aucune vidéo n'a été déplacée.", "dim"))
        return
    print()
    try:
        n, octets, erreurs, interrompu = deplacer(choisis, dossier, destination)
    except OSError as e:
        print(sty(f"  × Dossier de destination inutilisable : {e.strerror or e}", "err"))
        return
    if interrompu:
        effacer_ligne()
        print(sty(f"\n  ! Interrompu : {pl(n, 'vidéo')} {accord(n, 'déplacée')}, "
                  f"'les autres' n'ont pas bougé.", "warn"))
    elif n:
        print(sty(f"\n  ✓ {pl(n, 'vidéo')} {accord(n, 'rangée')} ({formater_taille(octets)})", "ok"))
    else:
        print(sty("\n  ! Aucune vidéo n'a pu être rangée.", "warn"))
    if n:
        print("    " + lien(sty(str(destination), "lien"), destination))
        print(sty("    La place sera libérée quand tu supprimeras ce dossier.", "dim"))
        if not interrompu:
            mode = ("SSD (gros fichiers analysés en parallèle)" if MODE_SSD
                    else "Disque dur (gros fichiers lus un par un)")
            print()
            print(f"    {sty('Mode ', 'dim')}  {mode}")
            print(f"    {sty('Cache', 'dim')}  {etat_cache()}")
    for message in erreurs:
        print(sty(f"    ! {propre(message)}", "err"))


# ════════════════════════════════════════════════════════════════════
# AFFICHAGE
# ════════════════════════════════════════════════════════════════════

def bandeau():
    if sys.stdout.isatty():
        print("\033[2J\033[3J\033[H", end="")  # efface l'écran sans lancer de shell (cls/clear)
    print(sty("╔════════════════════════════════════════════════════════╗", "titre"))
    print(sty("║  DOUBLONS VIDÉO  —  garder la version la plus légère   ║", "titre"))
    print(sty("╚════════════════════════════════════════════════════════╝", "titre"))
    print(sty("   Colle le chemin d'un dossier → vérifie les doublons → confirme\n", "info"))


def formater_duree(secondes: float) -> str:
    s = round(secondes)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def formater_secondes(secondes: float) -> str:
    return f"{secondes:.1f} s".replace(".", ",")


def formater_taille(octets: float) -> str:
    for unite in ("o", "Ko", "Mo"):
        if octets < 1024:
            return f"{octets:.0f} {unite}"
        octets /= 1024
    return f"{octets:.2f} Go".replace(".", ",")


def comparer_a_ref(ref: Video, v: Video) -> Doublon:
    """Ce qui distingue v de ★, et s'il vaut mieux la laisser en place."""
    try:
        if os.path.samefile(v.chemin, ref.chemin):  # lien physique : déplacer ne libère rien
            return Doublon(v, ref, "même fichier sur le disque (lien physique)", "lien physique")
    except OSError:
        pass
    if meme_contenu(v, ref):
        return Doublon(v, ref, "", "copie exacte")
    ecart = v.duree - ref.duree
    diff = "même durée" if abs(ecart) < 1 else f"{'+' if ecart > 0 else '-'}{formater_duree(abs(ecart))}"
    note, prudence = note_son(ref, v), ""
    if note == "son différent":
        prudence = note
    elif note == "avec son":
        prudence = "★ est muette"
    elif ecart > PART_COUPE_MAX * ref.duree:
        prudence = "plus longue"
    elif -ecart > PART_COUPE_MAX * ref.duree:
        prudence = "peut-être coupée"
    return Doublon(v, ref, prudence, diff + (f", {note}" if note else ""))


def gain(copies: List[Doublon]) -> int:
    return sum(d.video.taille for d in copies if est_a_ranger(d))


def resolution(v: Video) -> str:
    """Définition affichée : le plus petit côté, « 720p »."""
    return f"{min(v.largeur, v.hauteur)}p"


def meilleure_qualite_rangee(copies: List[Doublon], ref_rangee: bool = False) -> str:
    """Alerte si une vidéo rangée a une meilleure définition que celle gardée :
    « ! meilleure qualité rangée (720p → 138p) », sinon « »."""
    ref = copies[0].ref
    gardee = min(ref.largeur, ref.hauteur)
    if ref_rangee or gardee <= 0:
        return ""
    meilleures = [min(d.video.largeur, d.video.hauteur) for d in copies if est_a_ranger(d)]
    meilleures = [m for m in meilleures if m > gardee]
    if not meilleures:
        return ""
    return f"! meilleure qualité rangée ({max(meilleures)}p → {gardee}p)"


def _rendre_lignes(lignes: List[dict], avec_action: bool) -> bool:
    """Affiche des lignes {action, style, video, nom_style, remarque, style_remarque, montrer_remarque}.
    Colonnes alignées à droite (définition, durée, taille), nom tronqué au milieu selon la place.
    Retourne True si des noms ont dû être masqués (terminal très étroit)."""
    palier = palier_affichage()
    colonnes = shutil.get_terminal_size((96, 24)).columns
    utile = largeur_affichage()
    montrer_nom = colonnes >= 52
    w_action = max((largeur(l["action"]) for l in lignes), default=0) if avec_action else 0
    w_res = max(largeur(resolution(l["video"])) for l in lignes)
    w_dur = max(len(formater_duree(l["video"].duree)) for l in lignes)
    w_taille = max(largeur(formater_taille(l["video"].taille)) for l in lignes)
    base = 4 + (w_action + 2 if avec_action else 0) + w_res + 2 + w_dur + 2 + w_taille
    noms_masques = False
    for l in lignes:
        v = l["video"]
        remarque = l["remarque"] if l["remarque"] and l["montrer_remarque"] else ""
        nom = ""
        if montrer_nom:
            # le nom passe avant la remarque : si les deux ne tiennent pas, la remarque est
            # raccourcie, puis retirée, plutôt que de faire disparaître le nom
            minimum = min(largeur(v.chemin.name), 14) + 2
            if remarque and utile - base - (2 + largeur(remarque)) < minimum:
                dispo = utile - base - minimum - 2
                remarque = couper_milieu(remarque, dispo) if dispo >= 10 else ""
            place = utile - base - ((2 + largeur(remarque)) if remarque else 0)
            if place >= 8:
                nom = couper_milieu(v.chemin.name, place - 2)
            else:
                noms_masques = True
        else:
            noms_masques = True
            if remarque and utile - base < 2 + largeur(remarque):
                dispo = utile - base - 2
                remarque = couper_milieu(remarque, dispo) if dispo >= 10 else ""
        morceaux = ["    "]
        if avec_action:
            morceaux.append(sty(ajuster(l["action"], w_action), l["style"]) + "  ")
        morceaux.append(f"{resolution(v):>{w_res}}  {formater_duree(v.duree):>{w_dur}}  "
                        f"{sty(f'{formater_taille(v.taille):>{w_taille}}', l.get('style_taille', ''))}")
        if nom:
            morceaux.append("  " + lien(sty(nom, "lien"), v.chemin))
        if remarque:
            morceaux.append("  " + sty(remarque, l["style_remarque"]))
        print("".join(morceaux).rstrip())
    return noms_masques


def afficher_groupe(numero: int, copies: List[Doublon], dossier: Path, extraits_ranges: frozenset = frozenset()):
    """Une fiche par groupe, une ligne par vidéo : sort, définition, durée, taille, nom, remarque.
    Colonnes alignées, sans barres verticales ; s'adapte à la largeur du terminal."""
    ref = copies[0].ref
    ref_rangee = ref.chemin in extraits_ranges
    g = gain(copies)
    titre = f"Groupe {numero} · {'+' + formater_taille(g) if g else 'rien à ranger'}"
    alerte = meilleure_qualite_rangee(copies, ref_rangee)
    palier = palier_affichage()
    utile = largeur_affichage()
    print()
    if alerte and palier != "etroit" and 2 + largeur(titre) + 2 + largeur(alerte) <= utile:
        print(f"  {sty(titre, 'gras')}  {sty(alerte, 'warn')}")
    else:
        print(f"  {sty(titre, 'gras')}")
        if alerte:  # étroit : l'alerte passe sur sa propre ligne, repliée, jamais coupée
            for l in replier(alerte, utile - 4):
                print(f"    {sty(l, 'warn')}")
    lignes = []
    if ref_rangee:
        lignes.append(dict(action="× ranger", style="ranger", video=ref, remarque="extrait d'une autre vidéo",
                           style_remarque="dim"))
    else:
        lignes.append(dict(action="✓ garder", style="ok", video=ref, remarque="", style_remarque="dim"))
    for d in copies:
        if not est_a_ranger(d):
            lignes.append(dict(action="• laisser", style="warn", video=d.video, remarque=d.prudence.replace("★", "la version gardée"),
                               style_remarque="warn"))
        elif d.extrait:
            lignes.append(dict(action="× ranger", style="ranger", video=d.video, remarque="extrait d'une autre vidéo",
                               style_remarque="dim"))
        elif d.prudence == "peut-être coupée":
            lignes.append(dict(action="× ranger", style="warn", video=d.video,
                               remarque="peut-être coupée", style_remarque="warn"))
        elif d.diff == "copie exacte":
            lignes.append(dict(action="× ranger", style="exact", video=d.video,
                               remarque="copie exacte", style_remarque="exact"))
        else:
            lignes.append(dict(action="× ranger", style="ranger", video=d.video,
                               remarque="" if d.diff == "même durée" else d.diff, style_remarque="dim"))
    for l in lignes:
        # alertes (« peut-être coupée », « laisser ») toujours visibles ; autres remarques en palier large
        l["montrer_remarque"] = l["style_remarque"] in ("warn", "exact") or palier == "large"
    if _rendre_lignes(lignes, avec_action=True):
        print(sty("    (noms des fichiers : voir la liste complète)", "dim"))



def simplifier(relations: List[Relation], groupes: List[List[int]]) -> List[Relation]:
    """Une seule ligne par groupe : inutile de répéter un extrait pour chaque copie de la vidéo."""
    chef = {n: g[0] for g in groupes for n in g}
    vues, res = set(), []
    # les paires qui citent directement la version ★ passent en premier
    for r in sorted(relations, key=lambda r: ((chef.get(r.a, r.a) != r.a) + (chef.get(r.b, r.b) != r.b), r.a, r.b)):
        cle = frozenset((chef.get(r.a, r.a), chef.get(r.b, r.b)))
        if len(cle) == 2 and cle not in vues:
            vues.add(cle)
            res.append(r)
    return res


def tableau_leger(entetes, lignes, aligns, styles):
    """Tableau léger : traits horizontaux seulement, sans cadre ni barres verticales."""
    n = len(entetes)
    w = _largeurs_colonnes(entetes, lignes, aligns, _budget_tableau(n, False))
    trait = "  " + sty("─" * min(sum(w) + 2 * max(n - 1, 0), max(largeur_affichage() - 2, 1)), "dim")

    def ligne(cells, style):
        cellules = []
        for i, c in enumerate(cells):
            brut = str(c)
            if largeur_visible(brut) > w[i]:
                brut = couper_milieu(brut, w[i])
            cellules.append(sty(ajuster(brut, w[i], aligns[i]), style))
        return "  " + "  ".join(cellules)

    print(trait)
    print(ligne(entetes, "titre"))
    print(trait)
    for l, style in zip(lignes, styles):
        print(ligne(l, style))
    print(trait)


def afficher_resultats(videos: List[Video], relations: List[Relation], dossier: Path):
    """Retourne (doublons, paires laissées en place [(remarque, vidéo, vidéo)])."""
    groupes = grouper(videos, relations)
    fiches = [[comparer_a_ref(videos[g[0]], videos[n]) for n in g[1:]] for g in groupes]
    fiches.sort(key=gain, reverse=True)
    extraits = simplifier([r for r in relations if r.genre == "extrait"], groupes)
    douteux = simplifier([r for r in relations if r.genre == "verifier"], groupes)
    doublons = [d for copies in fiches for d in copies]
    trouves = trouver_extraits(videos, relations, doublons, groupes)
    par_extrait = {e.video.chemin: e for e in trouves}
    par_extrait.update({d.video.chemin: d for d in doublons if d.extrait})

    def sort_extrait(court: Video) -> str:
        e = par_extrait.get(court.chemin)
        if e is None:
            return "extrait"
        if e.protege:
            return f"extrait gardé en place : {e.protege}"
        return "extrait rangé ici" if e.range_ici else "extrait à ranger dans « _doublons »"

    paires = [(f"Extrait : {videos[r.a].duree / videos[r.b].duree:.0%} de la seconde vidéo — "
               f"{sort_extrait(videos[r.a] if videos[r.a].duree <= videos[r.b].duree else videos[r.b])}",
               videos[r.a], videos[r.b]) for r in extraits] + \
             [(f"À vérifier : {r.note}", videos[r.a], videos[r.b]) for r in douteux]
    doublons = doublons + trouves
    ranges_extraits = frozenset(d.video.chemin for d in doublons if d.extrait and not d.protege)
    for k, copies in enumerate(fiches, 1):
        afficher_groupe(k, copies, dossier, ranges_extraits)
    if not doublons and not paires:
        print(sty("\n  ✓ Aucun doublon trouvé.", "ok"))
        print(sty(f"  {pl(len(videos), 'vidéo')} unique.", "ok"))
        legende_couleurs()
        return [], []
    montres = [d for d in doublons if d.extrait and all(d is not c for copies in fiches for c in copies)
               and all(d.video.chemin != copies[0].ref.chemin for copies in fiches)]
    if montres:
        afficher_extraits(montres, dossier)
    ordinaires = [d for d in doublons if not d.extrait]
    a_ranger = [d for d in doublons if est_a_ranger(d)]
    nb_doublons = sum(categorie(d) == "doublon" for d in a_ranger)
    nb_coupees = sum(categorie(d) == "coupée" for d in a_ranger)
    nb_extraits = sum(categorie(d) == "extrait" for d in a_ranger)
    laisses = [d for d in ordinaires if not est_a_ranger(d)]
    extraits_gardes = [d for d in doublons if d.extrait and d.protege]
    lignes = [("× À ranger au total", len(a_ranger), formater_taille(gain(a_ranger)), "ranger"),
              ("    dont doublons", nb_doublons, formater_taille(gain([d for d in a_ranger if categorie(d) == "doublon"])), "ranger"),
              ("    dont peut-être coupées", nb_coupees, formater_taille(gain([d for d in a_ranger if categorie(d) == "coupée"])), "warn"),
              ("    dont extraits", nb_extraits, formater_taille(gain([d for d in a_ranger if categorie(d) == "extrait"])), "ranger"),
              ("• Laissées : plus longues, autre son, lien…", len(laisses), "", "warn"),
              ("• Laissés : extraits gardés en place", len(extraits_gardes), "", "warn"),
              ("• Laissées : ressemblance à vérifier", len(douteux), "", "warn")]
    lignes = [l for l in lignes if l[1] or l[0].startswith("×")]
    if largeur_affichage() < 64:  # libellés courts pour ne pas déborder d'un terminal étroit
        courts = {"× À ranger au total": "× À ranger",
                  "• Laissées : plus longues, autre son, lien…": "• Laissées en place",
                  "• Laissés : extraits gardés en place": "• Extraits laissés",
                  "• Laissées : ressemblance à vérifier": "• À vérifier"}
        lignes = [(courts.get(l[0], l[0].strip()), *l[1:]) for l in lignes]
    lignes = [(l[0], nombre(l[1]), l[2] or "—", l[3]) for l in lignes]
    print("\n  " + sty("BILAN", "titre") + sty(f" · {pl(len(videos), 'vidéo')} · "
                                            f"{pl(len(fiches), 'groupe')} de doublons", "stats") + "\n")
    tableau_leger(["", "Vidéos", "Place"], [list(l[:3]) for l in lignes], ["<", ">", ">"],
                  [l[3] or "stats" for l in lignes])
    uniques = len(videos) - len({d.video.chemin for d in doublons if est_a_ranger(d)})
    print(sty(f"  {pl(max(uniques, 0), 'vidéo')} unique ou conservée en place.", "ok"))
    legende_couleurs()
    return doublons, paires


def afficher_extraits(extraits: List[Doublon], dossier: Path):
    """Les extraits trouvés, les plus gros d'abord, 10 au plus à l'écran (tous avec --tout).
    Ceux qui restent en place sont marqués « • laisser » avec la raison."""
    extraits = sorted(extraits, key=lambda e: (-e.video.taille, str(e.video.chemin)))
    palier = palier_affichage()
    utile = largeur_affichage()
    total = sum(e.video.taille for e in extraits)
    print(f"\n  {sty('Extraits', 'gras')} · {pl(len(extraits), 'fichier')} · {formater_taille(total)}")
    for l in replier("La vidéo complète reste en place.", utile - 2):
        print("  " + sty(l, "dim"))
    montres = extraits if AFFICHER_TOUT else extraits[:MAX_EXTRAITS_AFFICHE]
    lignes = []
    for e in montres:
        complet = e.ref
        if e.protege:
            l = dict(action="", style="", video=e.video,
                     remarque="• laisser : " + e.protege.replace("★", "version gardée"),
                     style_remarque="warn", montrer_remarque=True, style_taille="")
        else:
            parent = f"← {couper_milieu(complet.chemin.name, 36)}"
            l = dict(action="", style="", video=e.video, remarque=parent, style_remarque="dim",
                     montrer_remarque=palier == "large", style_taille="ranger_doux")
        lignes.append(l)
    if lignes and _rendre_lignes(lignes, avec_action=False):
        print(sty("    (noms des fichiers : voir la liste complète)", "dim"))
    reste = extraits[len(montres):]
    if reste:
        poids = formater_taille(sum(e.video.taille for e in reste))
        texte = (f"… et {pl(len(reste), 'autre extrait', 'autres extraits')} ({poids}) — "
                 "voir la liste complète (--tout pour tout afficher)")
        for k, l in enumerate(replier(texte, utile - 4)):
            print("    " + sty(l, "dim"))


# ════════════════════════════════════════════════════════════════════
# COMPARAISON DE DEUX RÉPERTOIRES
# A = référence (jamais touché). B = dossier comparé.
# Unicité : contenu (empreinte sonore + images clés), jamais le nom.
# Copie exacte : même taille et mêmes octets. Cache : chemin, ou taille + date si renommé.
# ════════════════════════════════════════════════════════════════════

def camp_video(v: Video, dossier_a: Path, dossier_b: Path) -> str:
    """« A » ou « B » selon le dossier d'origine. Si l'un est dans l'autre, le plus profond gagne."""
    a, b = dossier_a.resolve(), dossier_b.resolve()
    if _est_sous(b, a) and b != a:
        return "B" if _est_sous(v.chemin, b) else "A"
    if _est_sous(a, b) and a != b:
        return "A" if _est_sous(v.chemin, a) else "B"
    return "A" if _est_sous(v.chemin, a) else "B"


def _exclure_si_imbrique(dossier: Path, autre: Path) -> Optional[List[Path]]:
    if _est_sous(autre, dossier) and autre.resolve() != dossier.resolve():
        return [autre]
    return None


def _ref_a_dans_famille(videos: List[Video], membres: List[int], camps: List[str]) -> Optional[Video]:
    """Parmi les vidéos de A dans un groupe, celle qu'on garderait (même règle que ★)."""
    indices = [n for n in membres if camps[n] == "A"]
    if not indices:
        return None
    complete = (1 - PART_COUPE_MAX) * max(videos[n].duree for n in indices)
    sonore = any(videos[n].a_du_son for n in indices)

    def cle(n: int):
        v = videos[n]
        return v.duree < complete, sonore and not v.a_du_son, v.taille, str(v.chemin)

    return videos[sorted(indices, key=cle)[0]]


def classer_comparaison(videos: List[Video], relations: List[Relation],
                        dossier_a: Path, dossier_b: Path) -> dict:
    """Classe les vidéos de A et B après comparer() : déjà dans A, uniques, à vérifier."""
    camps = [camp_video(v, dossier_a, dossier_b) for v in videos]
    familles = Familles(len(videos))
    for r in relations:
        if r.genre == "doublon":
            familles.unir(r.a, r.b)
    groupes: Dict[int, List[int]] = defaultdict(list)
    for n in range(len(videos)):
        groupes[familles.racine(n)].append(n)

    extraits_b: Dict[Path, Video] = {}
    verifs_b: Dict[Path, Tuple[Video, str]] = {}
    for r in relations:
        va, vb = videos[r.a], videos[r.b]
        ca, cb = camps[r.a], camps[r.b]
        if ca == cb:
            continue
        if r.genre == "extrait":
            court, long = (va, vb) if va.duree <= vb.duree else (vb, va)
            if camp_video(court, dossier_a, dossier_b) == "B" and camp_video(long, dossier_a, dossier_b) == "A":
                extraits_b.setdefault(court.chemin, long)
        elif r.genre == "verifier":
            b_vid, a_vid = (va, vb) if ca == "B" else (vb, va)
            verifs_b.setdefault(b_vid.chemin, (a_vid, r.note))

    deja, seulement_a, seulement_b, a_verifier = [], [], [], []
    vus_b = set()
    for n, v in enumerate(videos):
        if camps[n] != "B":
            continue
        membres = groupes[familles.racine(n)]
        ref = _ref_a_dans_famille(videos, membres, camps)
        if ref is not None:
            d = comparer_a_ref(ref, v)
            cat = "copie exacte" if d.diff == "copie exacte" else (
                "peut-être coupée" if d.prudence == "peut-être coupée" else (
                    "extrait" if d.extrait else "doublon"))
            if d.prudence and d.prudence != "peut-être coupée":
                cat = d.prudence
            deja.append(d)
            vus_b.add(v.chemin)
            d._categorie_cmp = cat  # type: ignore[attr-defined]
            continue
        if v.chemin in extraits_b:
            ref = extraits_b[v.chemin]
            d = Doublon(v, ref, "", "extrait", extrait=True, gardiens=[ref])
            d._categorie_cmp = "extrait"  # type: ignore[attr-defined]
            deja.append(d)
            vus_b.add(v.chemin)
            continue
        if v.chemin in verifs_b:
            ref, note = verifs_b[v.chemin]
            d = Doublon(v, ref, "à vérifier", note or "à vérifier")
            d._categorie_cmp = "à vérifier"  # type: ignore[attr-defined]
            a_verifier.append(d)
            vus_b.add(v.chemin)
            continue
        seulement_b.append(v)

    lies_a = set()
    for r in relations:
        if camps[r.a] != camps[r.b]:
            if camps[r.a] == "A":
                lies_a.add(videos[r.a].chemin)
            if camps[r.b] == "A":
                lies_a.add(videos[r.b].chemin)
    seulement_a = []
    for n, v in enumerate(videos):
        if camps[n] != "A":
            continue
        membres = groupes[familles.racine(n)]
        if any(camps[m] == "B" for m in membres):
            continue
        if v.chemin in lies_a:
            continue
        seulement_a.append(v)

    videos_a = [v for v, c in zip(videos, camps) if c == "A"]
    videos_b = [v for v, c in zip(videos, camps) if c == "B"]

    def remap(sous: List[Video], camp: str) -> List[Relation]:
        index = {v.chemin: i for i, v in enumerate(sous)}
        out = []
        for r in relations:
            if camps[r.a] != camp or camps[r.b] != camp:
                continue
            ia, ib = index[videos[r.a].chemin], index[videos[r.b].chemin]
            a, b = ordre(sous, ia, ib)
            out.append(Relation(a, b, r.genre, r.note))
        return out

    internes_a, internes_b = remap(videos_a, "A"), remap(videos_b, "B")
    return dict(deja=deja, seulement_a=seulement_a, seulement_b=seulement_b, a_verifier=a_verifier,
                internes_a=internes_a, internes_b=internes_b, videos_a=videos_a, videos_b=videos_b,
                camps=camps, videos=videos)


def afficher_comparaison(bilan: dict, dossier_a: Path, dossier_b: Path, internes: bool):
    """Tableaux de la comparaison A/B : déjà présentes, uniques, internes si demandé."""
    utile = largeur_affichage()
    print()
    print("  " + sty("COMPARAISON DE DEUX DOSSIERS", "titre"))
    print(sty(f"  A (référence, jamais modifié) : {propre(str(dossier_a))}", "info"))
    print(sty(f"  B (comparé)                   : {propre(str(dossier_b))}", "info"))
    print(sty("  Simulation par défaut : aucun fichier n'est déplacé sans confirmation.", "warn"))

    deja = bilan["deja"]
    print()
    print("  " + sty("Déjà présentes dans A", "titre") +
          sty(f" · {pl(len(deja), 'vidéo')} de B", "stats"))
    if deja:
        lignes, styles = [], []
        for d in deja:
            cat = getattr(d, "_categorie_cmp", categorie(d))
            sort = "× ranger" if est_a_ranger(d) else "• laisser"
            nom_b = couper_milieu(d.video.chemin.name, 28)
            nom_a = couper_milieu(d.ref.chemin.name, 28)
            lignes.append([sort, cat, nom_b, nom_a, formater_taille(d.video.taille)])
            styles.append("exact" if cat == "copie exacte" and est_a_ranger(d) else
                          ("warn" if not est_a_ranger(d) or cat == "peut-être coupée" else "ranger"))
        tableau(["Sort", "Catégorie", "Vidéo B", "Référence A", "Taille"],
                lignes, ["<", "<", "<", "<", ">"], styles)
    else:
        print(sty("  Aucune vidéo de B n'est déjà dans A.", "ok"))

    print()
    print("  " + sty("Uniquement dans A", "titre") +
          sty(f" · {pl(len(bilan['seulement_a']), 'vidéo')}", "stats"))
    if bilan["seulement_a"]:
        lignes = [[couper_milieu(v.chemin.name, max(12, utile - 28)),
                   formater_duree(v.duree), formater_taille(v.taille)] for v in bilan["seulement_a"]]
        tableau(["Vidéo", "Durée", "Taille"], lignes, ["<", ">", ">"], ["ok"] * len(lignes))
    else:
        print(sty("  Aucune vidéo propre à A.", "dim"))

    print()
    print("  " + sty("Uniquement dans B", "titre") +
          sty(f" · {pl(len(bilan['seulement_b']), 'vidéo')}", "stats"))
    if bilan["seulement_b"]:
        lignes = [[couper_milieu(v.chemin.name, max(12, utile - 28)),
                   formater_duree(v.duree), formater_taille(v.taille)] for v in bilan["seulement_b"]]
        tableau(["Vidéo", "Durée", "Taille"], lignes, ["<", ">", ">"], ["ok"] * len(lignes))
    else:
        print(sty("  Aucune vidéo propre à B.", "dim"))

    if bilan["a_verifier"]:
        print()
        print("  " + sty("À vérifier", "titre") +
              sty(f" · {pl(len(bilan['a_verifier']), 'paire')}", "warn"))
        lignes = [[couper_milieu(d.video.chemin.name, 24), couper_milieu(d.ref.chemin.name, 24),
                   d.diff] for d in bilan["a_verifier"]]
        tableau(["Vidéo B", "Vidéo A", "Note"], lignes, ["<", "<", "<"],
                ["warn"] * len(lignes))

    if internes:
        print()
        print("  " + sty("Doublons internes", "titre"))
        print(sty("  A n'est jamais modifié : ses doublons internes sont seulement listés.", "warn"))
        for titre, vids, rels, racine in (
                ("Internes à A", bilan["videos_a"], bilan["internes_a"], dossier_a),
                ("Internes à B", bilan["videos_b"], bilan["internes_b"], dossier_b)):
            print()
            print("  " + sty(titre, "info"))
            if not vids:
                print(sty("  Aucune vidéo.", "dim"))
                continue
            if not rels:
                print(sty("  Aucun doublon interne.", "ok"))
                continue
            afficher_resultats(vids, rels, racine)

    a_ranger = [d for d in deja if est_a_ranger(d)]
    print()
    print("  " + sty("BILAN", "titre"))
    tableau_leger(
        ["", "Vidéos", "Place"],
        [["Déjà dans A (B)", nombre(len(deja)), formater_taille(sum(d.video.taille for d in deja))],
         ["  dont à ranger depuis B", nombre(len(a_ranger)), formater_taille(gain(a_ranger))],
         ["Uniquement dans A", nombre(len(bilan["seulement_a"])),
          formater_taille(sum(v.taille for v in bilan["seulement_a"]))],
         ["Uniquement dans B", nombre(len(bilan["seulement_b"])),
          formater_taille(sum(v.taille for v in bilan["seulement_b"]))],
         ["À vérifier", nombre(len(bilan["a_verifier"])), "—"]],
        ["<", ">", ">"],
        ["ranger", "ranger", "ok", "ok", "warn"])
    n_uniques = len(bilan["seulement_a"]) + len(bilan["seulement_b"])
    print(sty(f"  {pl(n_uniques, 'vidéo')} {accord(n_uniques, 'unique')} "
              f"(A ou B seulement).", "ok"))
    print(sty("  L'original de A n'est jamais déplacé. En cas de rangement, seuls les doublons "
              "de B vont dans _doublons.", "info"))
    legende_couleurs()
    return a_ranger


def ecrire_recap_comparaison(bilan: dict, dossier_a: Path, dossier_b: Path, fichier: Path,
                             internes: bool) -> bool:
    """Récapitulatif texte de la comparaison A/B, même dossier que les autres listes."""
    lignes = [f"COMPARAISON DE DOSSIERS — A = {dossier_a}  ·  B = {dossier_b}",
              f"État au {time.strftime('%Y-%m-%d %H:%M')}",
              "A est la référence : aucun fichier de A n'est déplacé.",
              "Unicité : contenu (son + image), pas le nom du fichier.",
              ""]

    def bloc(titre, items):
        lignes.extend(["─" * 100, titre, ""])
        if not items:
            lignes.append("(aucun)")
            lignes.append("")
            return
        for item in items:
            lignes.append(item)
        lignes.append("")

    deja_txt = []
    for d in bilan["deja"]:
        cat = getattr(d, "_categorie_cmp", categorie(d))
        sort = "à ranger depuis B" if est_a_ranger(d) else f"laissé en place ({d.prudence or 'conservé'})"
        if d.range_ici:
            sort = f"rangé ici : {d.range_ici}"
        deja_txt.append(f"{cat:18}  B {d.video.chemin}")
        deja_txt.append(f"{'':18}  A {d.ref.chemin}")
        deja_txt.append(f"{'':18}  {sort}")
        deja_txt.append("")
    bloc("DÉJÀ PRÉSENTES DANS A (vidéos de B)", deja_txt)
    bloc("UNIQUEMENT DANS A", [str(v.chemin) for v in bilan["seulement_a"]])
    bloc("UNIQUEMENT DANS B", [str(v.chemin) for v in bilan["seulement_b"]])
    bloc("À VÉRIFIER", [f"B {d.video.chemin}  ~  A {d.ref.chemin}  ({d.diff})"
                        for d in bilan["a_verifier"]])
    if internes:
        vids = bilan.get("videos") or []
        def _rel(r):
            if r.a < len(vids) and r.b < len(vids):
                return f"{r.genre:10}  {vids[r.a].chemin}  /  {vids[r.b].chemin}"
            return f"{r.genre:10}  ({r.a}, {r.b})"
        bloc("DOUBLONS INTERNES À A (aucun déplacement)", [_rel(r) for r in bilan["internes_a"]])
        bloc("DOUBLONS INTERNES À B", [_rel(r) for r in bilan["internes_b"]])
    try:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier.write_text("\n".join(lignes), encoding="utf-8-sig")
        return True
    except OSError as e:
        print(sty(f"  ! Récapitulatif non écrit : {e.strerror or e}", "warn"))
        return False


def proposer_deplacement_b(doublons: List[Doublon], dossier_b: Path):
    """Comme proposer_deplacement, mais uniquement des fichiers de B vers B/_doublons."""
    choisis = [d for d in doublons if est_a_ranger(d) and _est_sous(d.video.chemin, dossier_b)]
    if not choisis:
        print(sty("\n  ✓ Rien à ranger dans B.", "ok"))
        return
    print(sty("\n  Simulation : rien n'est déplacé tant que tu n'as pas confirmé.", "warn"))
    print(sty("  Les originaux de A restent en place. Destination : B/_doublons, sans écrasement.", "info"))
    destination = dossier_b / DOSSIER_DOUBLONS
    poids = formater_taille(sum(d.video.taille for d in choisis))
    if not confirmer_oui(f"Déplacer {sty(pl(len(choisis), 'vidéo'), 'gras')} de B ({poids}) dans "
                         f"{destination.name} ? {sty('[o/N]', 'gras')} : "):
        print(sty("  Aucune vidéo n'a été déplacée.", "dim"))
        print(sty("  Simulation terminée : les fichiers sont inchangés.", "warn"))
        return
    print()
    try:
        n, octets, erreurs, interrompu = deplacer(choisis, dossier_b, destination)
    except OSError as e:
        print(sty(f"  × Dossier de destination inutilisable : {e.strerror or e}", "err"))
        return
    if interrompu:
        print(sty(f"\n  ! Interrompu : {pl(n, 'vidéo')} {accord(n, 'déplacée')}.", "warn"))
    elif n:
        print(sty(f"\n  ✓ {pl(n, 'vidéo')} de B {accord(n, 'rangée')} ({formater_taille(octets)})", "ok"))
        print("    " + lien(sty(str(destination), "lien"), destination))
    else:
        print(sty("\n  ! Aucune vidéo n'a pu être rangée.", "warn"))
    for message in erreurs:
        print(sty(f"    ! {propre(message)}", "err"))


def traiter_comparaison(dossier_a: Path, dossier_b: Path, internes: bool = False):
    """Compare A (référence) et B. Réutilise empreintes, cache SQLite et catégories existantes."""
    dossier_a, dossier_b = dossier_a.resolve(), dossier_b.resolve()
    if dossier_a == dossier_b:
        print(sty("  × Les deux chemins désignent le même dossier.", "err"))
        return
    print()
    print(sty("  Mode comparaison : A est la référence, B est le dossier à contrôler.", "info"))
    debut = time.monotonic()
    videos_a, ill_a, cache_a = analyser(dossier_a, _exclure_si_imbrique(dossier_a, dossier_b))
    videos_b, ill_b, cache_b = analyser(dossier_b, _exclure_si_imbrique(dossier_b, dossier_a))
    if not videos_a and not videos_b:
        print(sty("\n  × Aucune vidéo dans ces dossiers.", "warn"))
        return
    videos = videos_a + videos_b
    relations = comparer(videos) if len(videos) >= 2 else []
    memo = cache_a + cache_b
    print(sty(f"\n  ✓ {pl(len(videos_a), 'vidéo')} dans A, {pl(len(videos_b), 'vidéo')} dans B, "
              f"comparées en {formater_secondes(time.monotonic() - debut)}"
              f"{f', dont {memo} déjà en mémoire' if memo else ''}", "ok"))
    for dossier, illisibles in ((dossier_a, ill_a), (dossier_b, ill_b)):
        if illisibles:
            print(sty(f"  ! {pl(len(illisibles), 'fichier')} {accord(len(illisibles), 'illisible')} "
                      f"dans {propre(dossier.name)} :", "warn"))
            for p, raison in illisibles[:NB_ILLISIBLES]:
                try:
                    rel = p.relative_to(dossier)
                except ValueError:
                    rel = p
                print(sty(f"     {propre(str(rel))} — {raison}", "dim"))
    bilan = classer_comparaison(videos, relations, dossier_a, dossier_b)
    a_ranger = afficher_comparaison(bilan, dossier_a, dossier_b, internes)
    if internes:
        # doublons internes de B : on peut ranger les copies, jamais celles de A
        if bilan["videos_b"] and bilan["internes_b"]:
            groupes_b = grouper(bilan["videos_b"], bilan["internes_b"])
            fiches_b = [[comparer_a_ref(bilan["videos_b"][g[0]], bilan["videos_b"][n])
                         for n in g[1:]] for g in groupes_b]
            internes_b = [d for copies in fiches_b for d in copies]
            deja_chemins = {d.video.chemin for d in a_ranger}
            for d in internes_b:
                if est_a_ranger(d) and d.video.chemin not in deja_chemins:
                    a_ranger.append(d)
    nom = re.sub(r'[<>:"/\\|?*]', "", f"{dossier_a.name} vs {dossier_b.name}") or "comparaison"
    recap = DOSSIER_RECAP / f"{nom} {time.strftime('%Y-%m-%d %Hh%Mm%S')}.txt"
    if ecrire_recap_comparaison(bilan, dossier_a, dossier_b, recap, internes):
        print("\n  Liste complète : " + lien(sty(recap.name, "lien"), recap))
    proposer_deplacement_b(a_ranger, dossier_b)
    if any(d.range_ici for d in a_ranger):
        ecrire_recap_comparaison(bilan, dossier_a, dossier_b, recap, internes)


# ════════════════════════════════════════════════════════════════════
# PROGRAMME
# ════════════════════════════════════════════════════════════════════

OUI = ("o", "oui", "y", "yes")
INTERROMPU = "\n\n  Interrompu. Les vidéos déjà analysées sont mémorisées : relance pour continuer."


def nettoyer_chemin(brut: str) -> str:
    """Accepte un chemin collé tel quel, entre guillemets, ou glissé-déposé dans PowerShell (& 'C:\\…')."""
    brut = brut.strip()
    if brut.startswith("& "):
        brut = brut[2:].strip()
    return brut.strip('"').strip("'").strip()


def demander_dossier() -> Optional[Path]:
    while True:
        try:
            brut = nettoyer_chemin(input(sty("  Chemin du dossier (q = quitter) : ", "gras")))
        except EOFError:
            return None
        if brut.lower() in ("q", "quit", "exit"):
            return None
        if not brut:
            continue
        p = Path(brut).expanduser()
        if p.is_dir():
            return p.resolve()
        if p.is_file():
            print(sty("  × C'est un fichier : colle le chemin du dossier qui le contient.\n", "err"))
        else:
            print(sty("  × Dossier introuvable, vérifie le chemin.\n", "err"))


def confirmer_oui(question: str) -> bool:
    """Oui seulement si la réponse est o, oui, y ou yes ; Entrée seule, n ou autre = non (choix sûr)."""
    try:
        return input(f"\n  {question}").strip().lower() in OUI
    except EOFError:
        return False


# ════════════════════════════════════════════════════════════════════
# MENU
# ════════════════════════════════════════════════════════════════════

CHOIX_QUITTER = ("q", "0", "quit", "quitter", "exit")


def etat_cache() -> str:
    """Résumé rapide du cache (lecture seule, ne crée rien) : « 120 vidéos mémorisées · 3,2 Mo »."""
    base = DOSSIER_CACHE / "empreintes.db"
    if not base.is_file():
        return "vide"
    poids = formater_taille(_poids_cache())
    try:
        db = sqlite3.connect(base.as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            n = db.execute("SELECT COUNT(*) FROM empreintes").fetchone()[0]
        finally:
            db.close()
        return f"{pl(n, 'vidéo')} {accord(n, 'mémorisée')} · {poids}"
    except sqlite3.Error:
        return poids


def afficher_menu():
    mode = ("SSD — gros fichiers analysés en parallèle" if MODE_SSD
            else "Disque dur — gros fichiers lus un par un")
    print(f"  {sty('Mode', 'dim')}  {mode}")
    print(f"  {sty('Cache', 'dim')} {etat_cache()}")
    print()
    tableau(["", "MENU"],
            [["1", "Analyser un dossier"],
             ["2", f"Mode SSD : {'activé' if MODE_SSD else 'désactivé'}  →  "
                   f"{'passer en disque dur' if MODE_SSD else 'activer'}"],
             ["3", "Nettoyer le cache (vidéos disparues ou modifiées)"],
             ["4", "Vider le cache (tout sera relu)"],
             ["5", "Comparer deux dossiers (A référence, B comparé)"],
             ["q", "Quitter"]],
            ["<", "<"], ["ok", "info", "info", "warn", "ranger", "dim"])
    for l in replier("Astuce : colle ou glisse directement le chemin d'un dossier pour l'analyser.",
                     largeur_affichage() - 2):
        print("  " + sty(l, "dim"))
    legende_couleurs()


def _ressemble_a_un_chemin(texte: str) -> bool:
    return any(c in texte for c in "/\\:") or texte.startswith(("~", "."))


def _dossier_valide(brut: str) -> Optional[Path]:
    """Chemin collé → dossier à analyser, ou None (avec un message clair)."""
    p = Path(brut).expanduser()
    if p.is_dir():
        return p.resolve()
    if p.is_file():
        print(sty("  × C'est un fichier : colle le chemin du dossier qui le contient.", "err"))
    else:
        print(sty(f"  × Dossier introuvable : {propre(brut)}", "err"))
    return None


def _demander_deux_dossiers() -> Optional[Tuple[Path, Path, bool]]:
    """Demande A (référence) puis B. Entrée vide : retour au menu (None)."""
    try:
        brut_a = nettoyer_chemin(input(sty("  Dossier A, référence (Entrée = retour au menu) : ", "gras")))
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if not brut_a or brut_a.lower() in CHOIX_QUITTER:
        return None
    dossier_a = _dossier_valide(brut_a)
    if not dossier_a:
        return None
    try:
        brut_b = nettoyer_chemin(input(sty("  Dossier B, à comparer (Entrée = retour au menu) : ", "gras")))
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if not brut_b or brut_b.lower() in CHOIX_QUITTER:
        return None
    dossier_b = _dossier_valide(brut_b)
    if not dossier_b:
        return None
    internes = confirmer_oui(f"Chercher aussi les doublons internes à chaque dossier ? {sty('[o/N]', 'gras')} : ")
    return dossier_a, dossier_b, internes


def menu():
    """Menu principal. Retourne le dossier à analyser, un triplet (A, B, internes) pour comparer,
    ou None pour quitter. Un chemin collé ou glissé à l'invite est analysé, comme avant."""
    global MODE_SSD
    while True:
        print()
        afficher_menu()
        try:
            brut = nettoyer_chemin(input(sty("\n  Ton choix (ou le chemin d'un dossier) : ", "gras")))
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        choix = brut.lower()
        if not brut:
            continue
        if choix in CHOIX_QUITTER:
            return None
        if choix == "1":
            try:
                brut = nettoyer_chemin(input(sty("  Chemin du dossier (Entrée = retour au menu) : ", "gras")))
            except (EOFError, KeyboardInterrupt):
                print()
                return None
            if brut and brut.lower() not in CHOIX_QUITTER:
                dossier = _dossier_valide(brut)
                if dossier:
                    return dossier
        elif choix == "2":
            MODE_SSD = not MODE_SSD
            print(sty("\n  Mode SSD : activé — les gros fichiers seront analysés en parallèle." if MODE_SSD else
                      "\n  Mode SSD : désactivé — disque dur, les gros fichiers seront lus un par un.", "ok"))
        elif choix == "3":
            print()
            entretenir_cache(vider=False, nettoyer=True)
        elif choix == "4":
            try:
                ok = confirmer_oui(f"Effacer TOUTES les empreintes mémorisées ? Toutes les vidéos seront relues. "
                                   f"{sty('[o/N]', 'gras')} : ")
            except KeyboardInterrupt:
                ok = False
            if ok:
                print()
                entretenir_cache(vider=True, nettoyer=False)
            else:
                print(sty("  Cache conservé.", "dim"))
        elif choix == "5":
            paire = _demander_deux_dossiers()
            if paire:
                return paire
        elif _ressemble_a_un_chemin(brut) or Path(brut).expanduser().exists():
            dossier = _dossier_valide(brut)
            if dossier:
                return dossier
        else:
            print(sty(f"  × Choix inconnu : « {propre(brut)} ». Tape 1, 2, 3, 4, 5 ou q, "
                      "ou colle le chemin d'un dossier.", "err"))


def traiter(dossier: Path):
    print()
    debut = time.monotonic()
    videos, illisibles, nb_cache = analyser(dossier)
    if not videos and not illisibles:
        print(sty("\n  × Aucune vidéo dans ce dossier.", "warn"))
        return
    relations = comparer(videos)
    memo = f", dont {nb_cache} déjà en mémoire" if nb_cache else ""
    print(sty(f"\n  ✓ {pl(len(videos), 'vidéo')} {accord(len(videos), 'comparée')} "
              f"en {formater_secondes(time.monotonic() - debut)}{memo}", "ok"))
    if illisibles:
        print(sty(f"  ! {pl(len(illisibles), 'fichier')} {accord(len(illisibles), 'illisible')}, "
                  f"non {accord(len(illisibles), 'comparé')} :", "warn"))
        for p, raison in illisibles[:NB_ILLISIBLES]:
            print(sty(f"     {propre(str(p.relative_to(dossier)))} — {raison}", "dim"))
        if len(illisibles) > NB_ILLISIBLES:
            print(sty(f"     … et {nombre(len(illisibles) - NB_ILLISIBLES)} "
                      f"{accord(len(illisibles) - NB_ILLISIBLES, 'autre')}", "dim"))
    doublons, paires = afficher_resultats(videos, relations, dossier)
    if not doublons and not paires:
        return
    nom = re.sub(r'[<>:"/\\|?*]', "", dossier.name) or "disque"  # « F:\ » n'a pas de nom
    recap = DOSSIER_RECAP / f"{nom} {time.strftime('%Y-%m-%d %Hh%Mm%S')}.txt"
    if ecrire_recap(doublons, paires, dossier, recap):
        print("\n  Liste complète : " + lien(sty(recap.name, "lien"), recap))
    proposer_deplacement(doublons, dossier)
    if any(d.range_ici for d in doublons):
        ecrire_recap(doublons, paires, dossier, recap)  # avec les nouveaux emplacements


AIDE = """
  DOUBLONS VIDÉO — garder la version la plus légère

  Utilisation :
    python {nom} [options] [dossier ...]

  Sans dossier, un menu s'affiche : analyser un dossier, comparer deux dossiers, mode SSD,
  nettoyer ou vider le cache, quitter. On peut aussi y coller (ou glisser) le chemin d'un dossier.

  Options :
    --ssd              Les vidéos sont sur un SSD : les gros fichiers (> 400 Mo) sont analysés
                       en parallèle. Par défaut, ils sont lus un par un (adapté aux disques durs).
    --tout             Affiche tous les extraits (par défaut, les 10 plus gros seulement).
    --comparer A B     Compare B à la référence A : vidéos de B déjà dans A, uniques à A ou à B.
                       Simulation par défaut. En cas de rangement, seuls les doublons de B
                       vont dans B/_doublons ; A n'est jamais modifié.
    --internes         Avec --comparer : cherche aussi les doublons internes à A et à B.
    --no-color         Désactive les couleurs. La variable NO_COLOR est aussi respectée.
    --nettoyer-cache   Oublie les empreintes des vidéos disparues ou modifiées, puis compacte
                       le cache. Les vidéos d'un disque débranché sont conservées.
    --vider-cache      Efface toutes les empreintes mémorisées (tout sera relu).
    -h, --help         Affiche cette aide.

  Seules, les options de cache s'exécutent puis le script se termine ; avec un dossier,
  le cache est entretenu d'abord, puis le dossier est analysé.

  Unicité : le contenu (empreinte sonore Chromaprint et images clés), jamais le nom.
  Copie exacte : même taille et mêmes octets. Relancer une analyse est idempotent grâce
  au cache SQLite (chemin, ou taille + date si la vidéo a été renommée).

  Exemples :
    python {nom} "D:\\Vidéos"
    python {nom} --ssd "D:\\Vidéos" "E:\\Films"
    python {nom} --comparer "D:\\Archive" "E:\\Nouveau"
    python {nom} --comparer "D:\\Archive" "E:\\Nouveau" --internes
    python {nom} --no-color "D:\\Vidéos"
    python {nom} --nettoyer-cache
    python {nom} --vider-cache --ssd "D:\\Vidéos"

  Cache : {cache}
"""


@dataclass
class Options:
    ssd: bool = False
    nettoyer_cache: bool = False
    vider_cache: bool = False
    aide: bool = False
    tout: bool = False
    comparer: bool = False
    internes: bool = False
    no_color: bool = False
    dossiers: List[Path] = field(default_factory=list)
    erreur: str = ""


def lire_options(args: List[str]) -> Options:
    """Options en français, compatible avec l'ancien usage : chemins sans option (glisser-déposer).
    Tout ce qui ne commence pas par « - » est un dossier ; après « -- », tout est un dossier."""
    o = Options()
    que_des_dossiers = False
    for a in args:
        if not que_des_dossiers and a.startswith("-") and len(a) > 1:
            cle = a.lower()
            if cle == "--":
                que_des_dossiers = True
            elif cle in ("-h", "--help", "--aide", "/?"):
                o.aide = True
            elif cle == "--ssd":
                o.ssd = True
            elif cle in ("--tout", "--all"):
                o.tout = True
            elif cle in ("--nettoyer-cache", "--nettoyer"):
                o.nettoyer_cache = True
            elif cle in ("--vider-cache", "--vider"):
                o.vider_cache = True
            elif cle in ("--comparer", "--compare"):
                o.comparer = True
            elif cle in ("--internes", "--doublons-internes"):
                o.internes = True
            elif cle in ("--no-color", "--sans-couleur"):
                o.no_color = True
            elif not o.erreur:
                o.erreur = f"option inconnue : {a}"
        elif a == "/?":
            o.aide = True
        elif a.strip():
            o.dossiers.append(Path(nettoyer_chemin(a)))
    if o.comparer and not o.erreur:
        if len(o.dossiers) != 2:
            o.erreur = "--comparer attend deux dossiers : A (référence) puis B"
    elif o.internes and not o.comparer and not o.erreur:
        o.erreur = "--internes s'utilise avec --comparer A B"
    return o


def afficher_aide():
    print(AIDE.format(nom=Path(sys.argv[0] if sys.argv and sys.argv[0] else "video_doublons.py").name,
                      cache=DOSSIER_CACHE / "empreintes.db"))


def main(args: Optional[List[str]] = None) -> int:
    global CHROMAPRINT, MODE_SSD, AFFICHER_TOUT
    options = lire_options(sys.argv[1:] if args is None else args)
    init_console(not options.no_color)
    if options.aide:
        afficher_aide()
        return 0
    if options.erreur:
        print(sty(f"  × {options.erreur}", "err"))
        print("     Options : --ssd, --tout, --comparer, --internes, --no-color, "
              "--nettoyer-cache, --vider-cache, --help")
        return 2
    MODE_SSD = options.ssd
    AFFICHER_TOUT = options.tout
    bandeau()
    if options.vider_cache or options.nettoyer_cache:
        if options.vider_cache and options.nettoyer_cache:
            print(sty("  · --vider-cache efface tout : --nettoyer-cache est inutile.", "dim"))
        ok = entretenir_cache(options.vider_cache, options.nettoyer_cache)
        if not options.dossiers and not options.comparer:  # options de cache seules : on s'arrête là
            return 0 if ok else 1
        print()
    if MODE_SSD:
        print(sty("  Mode SSD : les gros fichiers sont analysés en parallèle.\n", "info"))
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print(sty("  × ffmpeg est introuvable. Installe-le, puis rouvre le terminal :", "err"))
        print("     winget install Gyan.FFmpeg")
        input("\n  Entrée pour quitter : ")  # garde la fenêtre ouverte après un double-clic
        return 2
    CHROMAPRINT = chromaprint_disponible()
    if not CHROMAPRINT:
        print(sty("  ! Ce ffmpeg ne calcule pas les empreintes sonores (Chromaprint) : comparaison sur l'image\n"
                  "    seulement, et rien n'est mémorisé. Version complète : winget install Gyan.FFmpeg\n", "warn"))

    if options.comparer:
        dossier_a, dossier_b = options.dossiers[0], options.dossiers[1]
        for d, nom in ((dossier_a, "A"), (dossier_b, "B")):
            if not d.is_dir():
                print(sty(f"  × Dossier {nom} introuvable : {propre(str(d))}\n", "err"))
                return 2
        try:
            traiter_comparaison(dossier_a, dossier_b, options.internes)
        except KeyboardInterrupt:
            print(sty(INTERROMPU, "warn"))
        except Exception:
            print(sty("\n  × Erreur inattendue pendant la comparaison :", "err"))
            print(sty(traceback.format_exc(), "dim"))
            return 1
        print(sty("\n  Au revoir.\n", "dim"))
        return 0

    glisses = list(options.dossiers)  # dossiers passés en argument ou glissés sur le script
    while True:
        choix = glisses.pop(0) if glisses else menu()
        if choix is None:
            break
        if isinstance(choix, tuple):
            dossier_a, dossier_b, internes = choix
            try:
                traiter_comparaison(dossier_a, dossier_b, internes)
            except KeyboardInterrupt:
                print(sty(INTERROMPU, "warn"))
            except Exception:
                print(sty("\n  × Erreur inattendue pendant la comparaison :", "err"))
                print(sty(traceback.format_exc(), "dim"))
            print()
            continue
        dossier = choix
        if not dossier.is_dir():
            print(sty(f"  × Dossier introuvable : {propre(str(dossier))}\n", "err"))
            continue
        dossier = dossier.resolve()
        print(f"  Dossier : {propre(str(dossier))}")
        try:
            traiter(dossier)
        except KeyboardInterrupt:
            print(sty(INTERROMPU, "warn"))
        except Exception:  # un bogue sur un dossier ne ferme plus la fenêtre : on passe au suivant
            print(sty("\n  × Erreur inattendue, ce dossier est abandonné :", "err"))
            print(sty(traceback.format_exc(), "dim"))
        print()  # on enchaîne : le prochain dossier, ou q pour quitter
    print(sty("\n  Au revoir.\n", "dim"))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print(sty(INTERROMPU, "warn"))
        sys.exit(130)
    except Exception:  # double-clic : laisser lire l'erreur avant que la fenêtre se ferme
        traceback.print_exc()
        if sys.stdin and sys.stdin.isatty():
            input("\n  Entrée pour quitter : ")
        sys.exit(1)
