"""Tests du mode comparaison de deux répertoires et du rendu associé.

Lancer :  python -m pytest -q test_comparer_repertoires.py
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ICI = Path(__file__).resolve().parent
SCRIPT = ICI / "video_doublons_optimise.py"
FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def charger():
    spec = importlib.util.spec_from_file_location("video_doublons_cmp", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    sys.modules["video_doublons_cmp"] = m
    spec.loader.exec_module(m)
    m.init_console(False)
    return m


N = charger()
F = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]


@pytest.fixture(autouse=True)
def isoler(tmp_path, monkeypatch):
    monkeypatch.setattr(N, "DOSSIER_CACHE", tmp_path / "cache")
    monkeypatch.setattr(N, "DOSSIER_RECAP", tmp_path / "recap")
    monkeypatch.setattr(N, "MODE_SSD", False)
    N._identiques.clear()
    N._arret.clear()


def video(chemin: Path, taille: int, duree: float = 10.0) -> N.Video:
    mtime = chemin.stat().st_mtime_ns if chemin.exists() else 0
    return N.Video(chemin, taille, mtime, duree=duree, largeur=640, hauteur=360)


def test_lire_options_comparer_et_no_color():
    o = N.lire_options(["--comparer", "D:/Archive", "E:/Nouveau", "--internes", "--no-color"])
    assert o.comparer and o.internes and o.no_color and o.erreur == ""
    assert o.dossiers == [Path("D:/Archive"), Path("E:/Nouveau")]
    assert N.lire_options(["--comparer", "/a"]).erreur.startswith("--comparer attend")
    assert N.lire_options(["--internes"]).erreur.startswith("--internes")
    assert N.lire_options(["--sans-couleur"]).no_color is True


def test_classer_copie_exacte_et_uniques(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir(); b.mkdir()
    fa, fb, seul_a, seul_b = a / "film.mp4", b / "copie.mp4", a / "seulA.mp4", b / "seulB.mp4"
    fa.write_bytes(b"xxxx"); fb.write_bytes(b"xxxx")
    seul_a.write_bytes(b"aaa"); seul_b.write_bytes(b"bbb")
    va, vb = video(fa, 4), video(fb, 4)
    vsa, vsb = video(seul_a, 3, 8), video(seul_b, 3, 9)
    bilan = N.classer_comparaison([va, vsa, vb, vsb], [N.Relation(0, 2, "doublon", "copie exacte")], a, b)
    assert len(bilan["deja"]) == 1
    assert bilan["deja"][0].diff == "copie exacte"
    assert bilan["deja"][0].video.chemin == fb
    assert bilan["deja"][0].ref.chemin == fa
    assert {v.chemin.name for v in bilan["seulement_a"]} == {"seulA.mp4"}
    assert {v.chemin.name for v in bilan["seulement_b"]} == {"seulB.mp4"}


def test_classer_extrait_de_a_vers_b(tmp_path):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir(); b.mkdir()
    fa, fb = a / "complet.mp4", b / "extrait.mp4"
    fa.write_bytes(b"long"); fb.write_bytes(b"court")
    va, vb = video(fa, 4, 40), video(fb, 5, 10)
    bilan = N.classer_comparaison([va, vb], [N.Relation(1, 0, "extrait")], a, b)
    assert len(bilan["deja"]) == 1
    assert bilan["deja"][0].extrait
    assert bilan["deja"][0].video.chemin == fb
    assert not bilan["seulement_b"]


def test_rangement_ne_touche_jamais_a(tmp_path, monkeypatch):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir(); b.mkdir()
    fa, fb = a / "film.mp4", b / "copie.mp4"
    fa.write_bytes(b"xxxx"); fb.write_bytes(b"xxxx")
    va, vb = video(fa, 4), video(fb, 4)
    d = N.comparer_a_ref(va, vb)
    monkeypatch.setattr("builtins.input", lambda *a: "o")
    N.proposer_deplacement_b([d], b)
    assert fa.exists() and fa.read_bytes() == b"xxxx"
    assert not fb.exists()
    ranges = list((b / "_doublons").rglob("*"))
    assert any(p.is_file() and p.read_bytes() == b"xxxx" for p in ranges)


def test_simulation_refusee_ne_deplace_rien(tmp_path, monkeypatch, capsys):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir(); b.mkdir()
    fa, fb = a / "film.mp4", b / "copie.mp4"
    fa.write_bytes(b"xxxx"); fb.write_bytes(b"xxxx")
    d = N.comparer_a_ref(video(fa, 4), video(fb, 4))
    monkeypatch.setattr("builtins.input", lambda *a: "n")
    N.proposer_deplacement_b([d], b)
    assert fa.exists() and fb.exists()
    assert not (b / "_doublons").exists()
    sortie = capsys.readouterr().out
    assert "Simulation" in sortie


def test_destination_sans_ecrasement(tmp_path, monkeypatch):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir(); b.mkdir()
    (b / "_doublons").mkdir()
    fa, fb = a / "film.mp4", b / "copie.mp4"
    fa.write_bytes(b"xxxx"); fb.write_bytes(b"xxxx")
    (b / "_doublons" / "copie.mp4").write_bytes(b"deja")
    d = N.comparer_a_ref(video(fa, 4), video(fb, 4))
    monkeypatch.setattr("builtins.input", lambda *a: "o")
    N.proposer_deplacement_b([d], b)
    assert (b / "_doublons" / "copie.mp4").read_bytes() == b"deja"
    assert (b / "_doublons" / "copie (2).mp4").read_bytes() == b"xxxx"
    assert fa.exists()


def test_menu_comparer_deux_dossiers(tmp_path, monkeypatch):
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir(); b.mkdir()
    reponses = ["5", str(a), str(b), "n"]

    def fake(*_a):
        if not reponses:
            raise EOFError
        return reponses.pop(0)

    monkeypatch.setattr("builtins.input", fake)
    assert N.menu() == (a.resolve(), b.resolve(), False)


def test_aide_mentionne_comparer(capsys):
    N.afficher_aide()
    sortie = capsys.readouterr().out
    assert "--comparer" in sortie and "--internes" in sortie and "--no-color" in sortie
    assert "Unicité" in sortie


def ff(*args):
    subprocess.run(F + [str(a) for a in args], check=True, capture_output=True)


@pytest.fixture(scope="session")
def sources(tmp_path_factory):
    if not FFMPEG:
        pytest.skip("ffmpeg absent")
    d = tmp_path_factory.mktemp("sources_cmp")
    ff("-f", "lavfi", "-i", "life=s=640x360:seed=11:mold=10:r=25:ratio=0.3,format=yuv420p",
       "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink:seed=1,volume='0.3+0.7*abs(sin(t*1.7))':eval=frame",
       "-t", "12", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", "-b:a", "96k",
       d / "A.mp4")
    ff("-f", "lavfi", "-i", "cellauto=s=640x360:rule=110:r=25,format=yuv420p",
       "-f", "lavfi", "-i", "anoisesrc=d=10:c=brown:seed=7,volume='0.2+0.8*abs(sin(t*0.9))':eval=frame",
       "-t", "10", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", "-b:a", "96k",
       d / "B.mp4")
    ff("-i", d / "A.mp4", "-t", "6", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac",
       d / "A6.mp4")
    return d


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg absent")
def test_pipeline_comparer_copie_extrait_uniques(tmp_path, sources, monkeypatch, capsys):
    dossier_a, dossier_b = tmp_path / "ref", tmp_path / "lot"
    dossier_a.mkdir(); dossier_b.mkdir()
    shutil.copy2(sources / "A.mp4", dossier_a / "original.mp4")
    shutil.copy2(sources / "B.mp4", dossier_a / "seulementA.mp4")
    shutil.copy2(sources / "A.mp4", dossier_b / "copie.mp4")
    shutil.copy2(sources / "A6.mp4", dossier_b / "extrait.mp4")
    shutil.copy2(sources / "B.mp4", dossier_b / "autre.mp4")  # même contenu que seulementA
    # une vidéo vraiment unique à B : autre motif
    ff("-f", "lavfi", "-i", "life=s=320x240:seed=99:mold=10:r=25:ratio=0.2,format=yuv420p",
       "-f", "lavfi", "-i", "anoisesrc=d=8:c=white:seed=3,volume='0.4+0.6*abs(sin(t*2.1))':eval=frame",
       "-t", "8", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac",
       dossier_b / "uniqueB.mp4")
    monkeypatch.setattr("builtins.input", lambda *a: "n")
    N.traiter_comparaison(dossier_a.resolve(), dossier_b.resolve(), internes=False)
    sortie = capsys.readouterr().out
    assert "COMPARAISON DE DEUX DOSSIERS" in sortie
    assert "Déjà présentes dans A" in sortie
    assert "copie.mp4" in sortie
    assert (dossier_a / "original.mp4").exists()
    assert (dossier_b / "copie.mp4").exists()  # simulation : rien déplacé
    recaps = list(N.DOSSIER_RECAP.glob("*.txt"))
    assert recaps
    texte = recaps[-1].read_text(encoding="utf-8-sig")
    assert "DÉJÀ PRÉSENTES DANS A" in texte
    assert "UNIQUEMENT DANS A" in texte or "UNIQUEMENT DANS B" in texte


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg absent")
def test_pipeline_deplace_seulement_b(tmp_path, sources, monkeypatch):
    dossier_a, dossier_b = tmp_path / "ref", tmp_path / "lot"
    dossier_a.mkdir(); dossier_b.mkdir()
    shutil.copy2(sources / "A.mp4", dossier_a / "original.mp4")
    shutil.copy2(sources / "A.mp4", dossier_b / "copie.mp4")
    monkeypatch.setattr("builtins.input", lambda *a: "o")
    N.traiter_comparaison(dossier_a.resolve(), dossier_b.resolve(), internes=False)
    assert (dossier_a / "original.mp4").exists()
    assert not (dossier_b / "copie.mp4").exists()
    assert any((dossier_b / "_doublons").rglob("copie.mp4"))
    assert not (dossier_a / "_doublons").exists()


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg absent")
def test_internes_listes_si_demande(tmp_path, sources, monkeypatch, capsys):
    dossier_a, dossier_b = tmp_path / "ref", tmp_path / "lot"
    dossier_a.mkdir(); dossier_b.mkdir()
    shutil.copy2(sources / "A.mp4", dossier_a / "original.mp4")
    shutil.copy2(sources / "A.mp4", dossier_a / "copieA.mp4")
    shutil.copy2(sources / "B.mp4", dossier_b / "seulB.mp4")
    monkeypatch.setattr("builtins.input", lambda *a: "n")
    N.traiter_comparaison(dossier_a.resolve(), dossier_b.resolve(), internes=True)
    sortie = capsys.readouterr().out
    assert "Doublons internes" in sortie
    assert "Internes à A" in sortie
    assert (dossier_a / "original.mp4").exists() and (dossier_a / "copieA.mp4").exists()
