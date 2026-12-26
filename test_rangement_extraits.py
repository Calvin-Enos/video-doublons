"""Tests du rangement dans « _doublons » : doublons, versions « peut-être coupée », extraits.

Lancer :  python -m pytest -v test_video_doublons.py
Les vidéos sont synthétiques (ffmpeg). Tout se passe dans des dossiers temporaires.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ICI = Path(__file__).resolve().parent
FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")
pytestmark = pytest.mark.skipif(not FFMPEG, reason="ffmpeg absent")


def charger():
    spec = importlib.util.spec_from_file_location("video_doublons_kit", ICI / "video_doublons_optimise.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["video_doublons_kit"] = m
    spec.loader.exec_module(m)
    m.init_console(False)
    return m


N = charger()
F = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]


@pytest.fixture(autouse=True)
def isoler(tmp_path, monkeypatch):
    monkeypatch.setattr(N, "DOSSIER_CACHE", tmp_path / "cache")
    monkeypatch.setattr(N, "DOSSIER_RECAP", tmp_path / "recap")
    monkeypatch.setattr("builtins.input", lambda *a: "o")
    N._identiques.clear()


def ff(*args):
    subprocess.run(F + [str(a) for a in args], check=True, capture_output=True)


@pytest.fixture(scope="session")
def sources(tmp_path_factory):
    d = tmp_path_factory.mktemp("sources")
    ff("-f", "lavfi", "-i", "life=s=640x360:seed=11:mold=10:r=25:ratio=0.3,format=yuv420p",
       "-f", "lavfi", "-i", "anoisesrc=d=40:c=pink:seed=1,volume='0.3+0.7*abs(sin(t*1.7))':eval=frame,aecho=0.8:0.7:60:0.4",
       "-t", "40", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", "-b:a", "96k", d / "A.mp4")
    ff("-f", "lavfi", "-i", "cellauto=s=640x360:rule=110:r=25,format=yuv420p",
       "-f", "lavfi", "-i", "anoisesrc=d=35:c=brown:seed=7,volume='0.2+0.8*abs(sin(t*0.9))':eval=frame",
       "-t", "35", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", "-b:a", "96k", d / "B.mp4")
    ff("-i", d / "A.mp4", "-vf", "scale=426:240", "-c:v", "libx264", "-preset", "veryfast", "-crf", "32",
       "-g", "25", "-c:a", "aac", "-b:a", "64k", d / "A240.mkv")
    ff("-i", d / "A.mp4", "-t", "36", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", d / "A36.mp4")
    ff("-i", d / "A.mp4", "-t", "20", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", d / "A20.mp4")
    ff("-i", d / "A.mp4", "-t", "10", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", d / "A10.mp4")
    ff("-i", d / "A.mp4", "-f", "lavfi", "-i",
       "anoisesrc=d=40:c=white:seed=99,volume='0.2+0.8*abs(sin(t*2.3))':eval=frame",
       "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", d / "Ason.mp4")
    return d


def preparer(tmp_path, sources, fichiers):
    """fichiers : {nom dans le dossier : nom de la source}."""
    d = tmp_path / "videos"
    d.mkdir()
    for nom, src in fichiers.items():
        cible = d / nom
        cible.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sources / src, cible)
    return d.resolve()


def lancer(d):
    N.traiter(d)
    presents = {str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()}
    ranges = {str(p.relative_to(d / "_doublons")) for p in (d / "_doublons").rglob("*") if p.is_file()} \
        if (d / "_doublons").exists() else set()
    return presents, ranges


def recap():
    fichiers = sorted(N.DOSSIER_RECAP.glob("*.txt"))
    return fichiers[-1].read_text(encoding="utf-8-sig") if fichiers else ""


def test_doublon_ordinaire_range_etoile_gardee(tmp_path, sources):
    d = preparer(tmp_path, sources, {"A original.mp4": "A.mp4", "sous/A 240p.mkv": "A240.mkv"})
    presents, ranges = lancer(d)
    assert ranges == {"A original.mp4"}
    assert "sous/A 240p.mkv" in presents


def test_peut_etre_coupee_rangee_etoile_gardee(tmp_path, sources, capsys):
    d = preparer(tmp_path, sources, {"A original.mp4": "A.mp4", "sous/A 240p.mkv": "A240.mkv",
                                     "A coupee.mp4": "A36.mp4"})
    presents, ranges = lancer(d)
    assert "A coupee.mp4" in ranges
    assert "A original.mp4" in ranges
    assert "sous/A 240p.mkv" in presents and "A coupee.mp4" not in presents
    sortie = capsys.readouterr().out
    assert "peut-être coupée" in sortie and "dont peut-être coupées" in sortie
    assert "= COUPÉE" in recap() and "peut-être coupée, rangée ici" in recap()


def test_extrait_range_video_complete_gardee_sans_doublon(tmp_path, sources, capsys):
    d = preparer(tmp_path, sources, {"A original.mp4": "A.mp4", "A extrait.mp4": "A20.mp4",
                                     "B unique.mp4": "B.mp4"})
    presents, ranges = lancer(d)
    assert ranges == {"A extrait.mp4"}
    assert {"A original.mp4", "B unique.mp4"} <= presents
    sortie = capsys.readouterr().out
    assert "dont extraits" in sortie
    assert "= EXTRAIT" in recap() and "extrait rangé ici" in recap()
    assert "extrait rangé dans « _doublons »" in recap()


def test_autre_son_non_range(tmp_path, sources):
    d = preparer(tmp_path, sources, {"A original.mp4": "A.mp4", "sous/A 240p.mkv": "A240.mkv",
                                     "A autre son.mp4": "Ason.mp4"})
    presents, ranges = lancer(d)
    assert "A autre son.mp4" not in ranges
    assert "A autre son.mp4" in presents
    assert "sous/A 240p.mkv" in presents


def test_a_verifier_non_range(tmp_path):
    d = tmp_path / "videos"
    d.mkdir()
    son = "anoisesrc=d=30:c=pink:seed=3,volume='0.3+0.7*abs(sin(t*1.7))':eval=frame"
    ff("-f", "lavfi", "-i", "color=c=gray:s=640x360:r=25", "-f", "lavfi", "-i", son,
       "-t", "30", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac", d / "fixe1.mp4")
    ff("-f", "lavfi", "-i", "color=c=gray:s=640x360:r=25", "-f", "lavfi", "-i", son,
       "-t", "30", "-vf", "hue=h=40", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
       "-g", "25", "-c:a", "aac", d / "fixe2.mp4")
    d = d.resolve()
    videos, _, _ = N.analyser(d)
    relations = N.comparer(videos)
    assert any(r.genre == "verifier" for r in relations)
    presents, ranges = lancer(d)
    assert not ranges
    assert {"fixe1.mp4", "fixe2.mp4"} <= presents


def test_extrait_commun_a_plusieurs_videos_range_une_fois(tmp_path, sources):
    d = preparer(tmp_path, sources, {"A original.mp4": "A.mp4", "copie/A copie.mp4": "A.mp4",
                                     "A extrait.mp4": "A20.mp4"})
    presents, ranges = lancer(d)
    assert "A extrait.mp4" in ranges
    assert sum(1 for r in ranges if r.endswith("A extrait.mp4")) == 1
    assert len([p for p in presents if p in ("A original.mp4", "copie/A copie.mp4")]) == 1


def test_chaine_extraits_la_plus_longue_reste(tmp_path, sources):
    d = preparer(tmp_path, sources, {"A original.mp4": "A.mp4", "A extrait 20.mp4": "A20.mp4",
                                     "A extrait 10.mp4": "A10.mp4"})
    presents, ranges = lancer(d)
    assert ranges == {"A extrait 20.mp4", "A extrait 10.mp4"}
    assert "A original.mp4" in presents


def test_refus_ne_deplace_rien(tmp_path, sources, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *a: "n")
    d = preparer(tmp_path, sources, {"A original.mp4": "A.mp4", "A extrait.mp4": "A20.mp4"})
    presents, ranges = lancer(d)
    assert not ranges
    assert {"A original.mp4", "A extrait.mp4"} <= presents
