"""Tests de l'affichage console de video_doublons_optimise.py (refonte UI).

Lancer :  python -m pytest -q test_ui_video_doublons.py
"""
from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path

import pytest

ICI = Path(__file__).resolve().parent
SCRIPT = ICI / "video_doublons_optimise.py"
if not SCRIPT.exists():
    SCRIPT = ICI / "video_doublons_kit" / "video_doublons_optimise.py"


def charger():
    spec = importlib.util.spec_from_file_location("video_doublons_ui", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    sys.modules["video_doublons_ui"] = m
    spec.loader.exec_module(m)
    m.init_console(False)
    return m


N = charger()
Mo = 1024 ** 2
ANSI = re.compile(r"\x1b\]8;;.*?\x1b\\|\x1b\[[0-9;]*m")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u26FF\u2700-\u2712\u2716-\u27BF\u2B50\u23F0-\u23FF\u2139]")


def largeur_terminal(monkeypatch, colonnes):
    monkeypatch.setattr(N.shutil, "get_terminal_size", lambda fallback=(80, 24): os.terminal_size((colonnes, 24)))


def V(nom, w, h, duree, mo):
    return N.Video(Path("/videos/0o") / nom, int(mo * Mo), 0, duree=duree, largeur=w, hauteur=h)


def echantillon():
    """Groupe 6 (138p gardée, 720p rangée, peut-être coupée) + 20 extraits dont le plus gros fait 197 Mo."""
    ref = V("nom_video_complete.mp4", 246, 138, 208, 8)
    coupee = V("nom_video_coupee.mp4", 1280, 720, 169, 20)
    copies = [N.Doublon(coupee, ref, "peut-être coupée", "-0:00:39")]
    parent = V("compilation_complete.mp4", 1920, 1080, 5400, 900)
    tailles = [12, 53, 42, 197, 38, 35, 33, 31, 29, 27, 25, 24, 22, 21, 20, 19, 18, 17, 16, 15]
    extraits = []
    for i, t in enumerate(tailles, 1):
        w, h = [(1280, 720), (426, 240), (426, 240)][i % 3]
        extraits.append(N.Doublon(V(f"extrait_{i:02d}_{t}Mo.mp4", w, h, 600 + i * 30, t), parent, "", "extrait",
                                  extrait=True))
    return copies, extraits


def rendre(monkeypatch, capsys, colonnes, tout=False):
    largeur_terminal(monkeypatch, colonnes)
    monkeypatch.setattr(N, "AFFICHER_TOUT", tout)
    copies, extraits = echantillon()
    N.afficher_groupe(6, copies, Path("/videos/0o"))
    N.afficher_extraits(extraits, Path("/videos/0o"))
    return ANSI.sub("", capsys.readouterr().out)


# ---------------------------------------------------------------- pluriels

@pytest.mark.parametrize("n,attendu", [(0, "0 vidéo"), (1, "1 vidéo"), (2, "2 vidéos"), (26, "26 vidéos"),
                                      (6895, "6 895 vidéos")])
def test_pl_pluriel_francais(n, attendu):
    assert N.pl(n, "vidéo") == attendu


def test_pl_pluriel_explicite_et_accord():
    assert N.pl(1, "peut-être coupée", "peut-être coupées") == "1 peut-être coupée"
    assert N.pl(3, "peut-être coupée", "peut-être coupées") == "3 peut-être coupées"
    assert N.pl(1, "image repère", "images repères") == "1 image repère"
    assert N.accord(1, "rangée") == "rangée" and N.accord(4, "rangée") == "rangées"
    assert N.nombre(6895) == "6 895"


# ---------------------------------------------------------------- alerte qualité

def test_alerte_meilleure_qualite_rangee():
    copies, _ = echantillon()
    assert N.meilleure_qualite_rangee(copies) == "! meilleure qualité rangée (720p → 138p)"


def test_pas_d_alerte_si_la_gardee_est_meilleure_ou_si_la_copie_reste():
    ref = V("hd.mp4", 1280, 720, 200, 50)
    petite = N.Doublon(V("sd.mp4", 426, 240, 200, 10), ref, "", "même durée")
    assert N.meilleure_qualite_rangee([petite]) == ""
    ref2 = V("petite.mp4", 246, 138, 200, 5)
    gardee = N.Doublon(V("longue_hd.mp4", 1280, 720, 260, 60), ref2, "plus longue", "+0:01:00")
    assert N.meilleure_qualite_rangee([gardee]) == ""   # laissée en place : pas rangée


def test_groupe_affiche_alerte_en_jaune(monkeypatch, capsys):
    largeur_terminal(monkeypatch, 88)
    copies, _ = echantillon()
    N._couleurs_actives = True
    try:
        N.afficher_groupe(6, copies, Path("/videos/0o"))
    finally:
        N._couleurs_actives = False
    sortie = capsys.readouterr().out
    assert "\033[33m! meilleure qualité rangée (720p → 138p)\033[0m" in sortie
    assert "\033[33mpeut-être coupée\033[0m" in sortie
    assert "│" not in sortie


# ---------------------------------------------------------------- extraits

def test_extraits_tries_par_taille_decroissante_et_limites_a_10(monkeypatch, capsys):
    sortie = rendre(monkeypatch, capsys, 88)
    assert "Extraits · 20 fichiers · 694 Mo" in sortie
    assert "La vidéo complète reste en place." in sortie
    lignes = [l for l in sortie.splitlines() if re.search(r"extrait_\d\d_", l)]
    assert len(lignes) == 10
    assert "197 Mo" in lignes[0] and "extrait_04_197Mo" in lignes[0]
    tailles = [int(re.search(r"(\d+) Mo", l).group(1)) for l in lignes]
    assert tailles == sorted(tailles, reverse=True)
    assert "× ranger" not in sortie.split("Extraits")[1]
    assert "… et 10 autres extraits (184 Mo) — voir la liste complète (--tout pour tout afficher)" in " ".join(sortie.split())


def test_tout_affiche_tous_les_extraits(monkeypatch, capsys):
    sortie = rendre(monkeypatch, capsys, 88, tout=True)
    lignes = [l for l in sortie.splitlines() if re.search(r"extrait_\d\d_", l)]
    assert len(lignes) == 20
    assert "autres extraits" not in sortie


def test_option_tout():
    assert N.lire_options(["--tout", "D:/Vidéos"]).tout is True
    assert N.lire_options(["D:/Vidéos"]).tout is False
    assert N.lire_options(["--tout"]).erreur == ""


def test_extrait_protege_marque_laisser(monkeypatch, capsys):
    largeur_terminal(monkeypatch, 120)
    _, extraits = echantillon()
    monkeypatch.setattr(N, "AFFICHER_TOUT", True)
    extraits[0].protege = "même fichier sur le disque (lien physique)"
    N.afficher_extraits(extraits, Path("/videos/0o"))
    sortie = ANSI.sub("", capsys.readouterr().out)

    ligne = next((l for l in sortie.splitlines() if "• laisser" in l), None)
    assert ligne is not None, repr(sortie)
    assert "lien physique" in ligne
    assert "• laisser" in ligne and "lien physique" in ligne


# ---------------------------------------------------------------- largeur

@pytest.mark.parametrize("colonnes", [60, 88, 120])
def test_largeur_responsive_sans_troncature(monkeypatch, capsys, colonnes):
    sortie = rendre(monkeypatch, capsys, colonnes)
    lignes = sortie.splitlines()
    assert all(len(l) <= colonnes for l in lignes), [l for l in lignes if len(l) > colonnes]
    assert "La vidéo complète reste en place." in sortie
    if colonnes < 70:
        i = next(k for k, l in enumerate(lignes) if l.strip().startswith("Groupe 6"))
        assert "meilleure qualité" not in lignes[i]
        assert lignes[i + 1].strip() == "! meilleure qualité rangée (720p → 138p)"
    else:
        assert any("Groupe 6 · +20 Mo" in l and "! meilleure qualité rangée (720p → 138p)" in l for l in lignes)
    assert ("← compilation_complete.mp4" in sortie) == (colonnes > 100)
    assert "nom_video_complete.mp4" in sortie


def test_terminal_tres_etroit_masque_les_noms_avec_rappel(monkeypatch, capsys):
    sortie = rendre(monkeypatch, capsys, 48)
    assert "nom_video_complete.mp4" not in sortie
    assert "noms des fichiers : voir la liste complète" in sortie
    assert "La vidéo complète reste en place." in sortie
    assert all(len(l) <= 48 for l in sortie.splitlines() if "─" not in l)


# ---------------------------------------------------------------- sobriété

def test_pas_de_s_ni_d_emoji(monkeypatch, capsys):
    sortie = rendre(monkeypatch, capsys, 88)
    assert "(s)" not in sortie and "(aux)" not in sortie
    assert not EMOJI.search(sortie), EMOJI.findall(sortie)
    assert "★" not in sortie and "✗" not in sortie
    assert "✓ garder" in sortie and "× ranger" in sortie


def test_palette_semantique():
    assert "32" in N.COULEURS["ok"]
    assert "33" in N.COULEURS["warn"]
    assert "31" in N.COULEURS["err"]
    assert "34" in N.COULEURS["titre"] and "34" in N.COULEURS["info"]
    assert "94" in N.COULEURS["lien"]
    N._niveau_couleur = 3
    N._appliquer_palette()
    assert "38;2;255;140;0" in N.COULEURS["ranger"]
    N._niveau_couleur = 2
    N._appliquer_palette()
    assert "38;5;208" in N.COULEURS["ranger"]
    N._niveau_couleur = 1
    N._appliquer_palette()
    assert N.COULEURS["ranger"] == "\033[33m"


def test_no_color_et_variable_no_color(monkeypatch):
    monkeypatch.setattr(N.sys.stdout, "isatty", lambda: True)
    monkeypatch.delenv("NO_COLOR", raising=False)
    N.init_console(True)
    assert N._couleurs_actives
    assert "\033[" in N.sty("ok", "ok")
    N.init_console(False)
    assert not N._couleurs_actives
    assert N.sty("ok", "ok") == "ok"
    monkeypatch.setenv("NO_COLOR", "1")
    N.init_console(True)
    assert not N._couleurs_actives
    assert N.sty("titre", "titre") == "titre"
    N.init_console(False)


@pytest.mark.parametrize("colonnes", [60, 80, 120])
def test_tableaux_sans_debordement(monkeypatch, capsys, colonnes):
    largeur_terminal(monkeypatch, colonnes)
    N.tableau(["Sort", "Catégorie", "Vidéo B très longue", "Référence A", "Taille"],
              [["× ranger", "copie exacte", "nom_tres_long_de_fichier_video.mp4",
                "original_archive_avec_un_nom_long.mp4", "120 Mo"],
               ["✓ garder", "unique", "court.mp4", "—", "8 Mo"]],
              ["<", "<", "<", "<", ">"], ["exact", "ok"])
    N.tableau_leger(["", "Vidéos", "Place"],
                    [["Déjà dans A (B)", "12", "845 Mo"],
                     ["Uniquement dans A", "3", "40 Mo"]],
                    ["<", ">", ">"], ["ranger", "ok"])
    sortie = ANSI.sub("", capsys.readouterr().out)
    assert all(N.largeur_visible(l) <= colonnes for l in sortie.splitlines()), [
        l for l in sortie.splitlines() if N.largeur_visible(l) > colonnes]
    assert "┌" in sortie and "│" in sortie
    assert "…" in sortie or colonnes >= 120


def test_confirmation_courte_et_defaut_non(monkeypatch, capsys):
    questions = []

    def faux_input(q=""):
        questions.append(q)
        return reponse[0]

    monkeypatch.setattr("builtins.input", faux_input)
    for reponse, attendu in [(["o"], True), (["OUI"], True), (["y"], True), (["n"], False), ([""], False),
                             (["non"], False)]:
        assert N.confirmer_oui("Déplacer 26 vidéos (845 Mo) dans _doublons ? [o/N] : ") is attendu
    assert all("[O/N]" not in q for q in questions)


def test_barre_de_deplacement_passagere(monkeypatch, capsys):
    monkeypatch.setattr(N.sys.stdout, "isatty", lambda: True)
    N.progression("Déplace", 3, 3, "", "ok", effacer_a_la_fin=True)
    sortie = capsys.readouterr().out
    assert sortie == "\r\033[2K"
