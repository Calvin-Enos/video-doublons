"""Tests de video_doublons_optimise.py (version optimisée) contre l'original.

Lancer :  /workspace/script-optim/.venv/bin/python -m pytest -q /workspace/test_video_doublons.py
Les tests « integration » utilisent ffmpeg (vidéothèque synthétique générée par make_videos.sh).
Rien n'est jamais déplacé hors de dossiers temporaires ; aucun accès réseau.
"""
from __future__ import annotations

import errno
import importlib.util
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from array import array
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

ICI = Path(__file__).resolve().parent
ORIGINAL = ICI / "script-optim" / "original.py"
OPTIMISE = ICI / "video_doublons_optimise.py"
FABRIQUE = ICI / "script-optim" / "make_videos.sh"

if not ORIGINAL.is_file():
    pytest.skip("script-optim/original.py est absent du dépôt", allow_module_level=True)


def charger(chemin: Path, nom: str):
    spec = importlib.util.spec_from_file_location(nom, chemin)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nom] = m
    spec.loader.exec_module(m)
    return m


O = charger(ORIGINAL, "vd_original")
N = charger(OPTIMISE, "vd_optimise")
COTE = N.COTE
FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


@pytest.fixture(autouse=True)
def caches_isoles(tmp_path, monkeypatch):
    for m in (O, N):
        monkeypatch.setattr(m, "DOSSIER_CACHE", tmp_path / f"cache_{m.__name__}")
        monkeypatch.setattr(m, "DOSSIER_RECAP", tmp_path / f"recap_{m.__name__}")
    N._identiques.clear()
    O._arret.clear(); N._arret.clear()
    yield
    O._arret.clear(); N._arret.clear()


def vignette(rng, bords=None):
    img = rng.integers(0, 256, (COTE, COTE), dtype=np.uint8)
    if bords:
        h, b, g, d = bords
        img[:h] = 0; img[b:] = 0; img[:, :g] = 0; img[:, d:] = 0
    return img


# ════════════════════ images ════════════════════

@pytest.mark.parametrize("graine", range(5))
def test_reduire_identique_a_l_original(graine):
    rng = np.random.default_rng(graine)
    for _ in range(20):
        haut, gauche = int(rng.integers(0, 20)), int(rng.integers(0, 20))
        bords = (haut, int(rng.integers(haut + 26, COTE + 1)), gauche, int(rng.integers(gauche + 26, COTE + 1)))
        img = vignette(rng).tobytes()
        for w, h in ((9, 8), (16, 16)):
            assert np.array_equal(N.reduire(img, bords, w, h), np.array(O.reduire(img, bords, w, h)))


def test_hash_images_identique_a_l_original():
    rng = np.random.default_rng(1)
    imgs = [vignette(rng) for _ in range(60)]
    imgs += [np.full((COTE, COTE), 128, np.uint8), np.zeros((COTE, COTE), np.uint8)]  # unies → 0
    imgs += [np.tile(np.arange(COTE, dtype=np.uint8) * 4, (COTE, 1))]               # dégradé
    bords = (8, 56, 0, COTE)
    attendu = [O.hash_image(i.tobytes(), bords) for i in imgs]
    obtenu = N.hash_images(np.stack(imgs), bords).tolist()
    assert obtenu == attendu
    assert attendu[60] == attendu[61] == 0
    assert N.hash_image(imgs[0].tobytes(), bords) == attendu[0]


@pytest.mark.parametrize("bords", [None, (8, 56, 0, COTE), (0, COTE, 10, 54), (12, 50, 6, 58)])
def test_trouver_bords_identique_a_l_original(bords):
    rng = np.random.default_rng(3)
    imgs = [vignette(rng, bords) for _ in range(250)] + [np.zeros((COTE, COTE), np.uint8)] * 5
    assert N.trouver_bords(np.stack(imgs)) == O.trouver_bords([i.tobytes() for i in imgs])
    assert all(type(x) is int for x in N.trouver_bords(np.stack(imgs)))  # JSON du cache
    assert N.trouver_bords(np.zeros((0, COTE, COTE), np.uint8)) == (0, COTE, 0, COTE)


def test_correlation_et_ressemblance_comme_l_original():
    rng = random.Random(5)
    for _ in range(300):
        a = [rng.uniform(0, 255) for _ in range(256)]
        bruit = rng.choice([0, 5, 20, 60])
        b = [x + rng.gauss(0, bruit) for x in a]
        if rng.random() < 0.3:  # logo : un coin très différent
            for i in range(0, 60):
                b[i] = 255.0
        assert N.correlation(a, b) == pytest.approx(O.correlation(a, b), abs=1e-12)
        assert N.images_semblables(np.array(a), np.array(b)) == O.images_semblables(a, b)
    assert N.correlation([1.0] * 4, [2.0] * 4) == 0.0


# ════════════════════ son ════════════════════

def paire_videos(rng, n_videos=6, longueur=600, communs=True):
    """Vidéos synthétiques (même empreinte son pour O et N) avec des passages partagés et décalés."""
    base = rng.integers(0, 2 ** 32, longueur * 2, dtype=np.uint64).astype(np.uint32)
    vo, vn = [], []
    for k in range(n_videos):
        s = rng.integers(0, 2 ** 32, longueur, dtype=np.uint64).astype(np.uint32)
        if communs and k % 2 == 0:
            dec = int(rng.integers(0, longueur))
            s[100:400] = base[dec:dec + 300]
            bruit = rng.random(300) < 0.1
            s[100:400][bruit] ^= np.uint32(1 << int(rng.integers(0, 32)))
        if k == 1:
            s[200:260] = 0  # silence
        duree = len(s) * N.PAS_SON
        a = O.Video(Path(f"/v{k}.mp4"), 1000 + k, 0, duree=duree, son=array("I", s.tobytes()))
        b = N.Video(Path(f"/v{k}.mp4"), 1000 + k, 0, duree=duree, son=s.copy())
        vo.append(a); vn.append(b)
    return vo, vn


@pytest.mark.parametrize("graine", range(4))
def test_votes_son_identiques(graine):
    vo, vn = paire_videos(np.random.default_rng(graine))
    assert {k: dict(v) for k, v in N.votes_son(vn).items()} == {k: dict(v) for k, v in O.votes_son(vo).items()}


def test_votes_son_echantillonnage_grosse_videotheque(tmp_path):
    """Au-delà de 3 M de valeurs, seule une partie est indexée : même règle que l'original."""
    rng = np.random.default_rng(9)
    vo, vn = paire_videos(rng, n_videos=4, longueur=2000)
    total = sum(len(v.son) for v in vn)
    # on rejoue la règle « garde » sur un petit volume en réduisant le seuil dans le code source
    src_o = ORIGINAL.read_text(encoding="utf-8").replace("3_000_000", "1_000")
    src_n = OPTIMISE.read_text(encoding="utf-8").replace("3_000_000", "1_000")
    (tmp_path / "o_petit.py").write_text(src_o, encoding="utf-8")
    (tmp_path / "n_petit.py").write_text(src_n, encoding="utf-8")
    mo = charger(tmp_path / "o_petit.py", "vd_o_petit")
    mn = charger(tmp_path / "n_petit.py", "vd_n_petit")
    assert total >> 2 > 1000  # l'échantillonnage est bien actif
    ro = mo.votes_son(vo)
    rn = mn.votes_son(vn)
    assert {k: dict(v) for k, v in rn.items()} == {k: dict(v) for k, v in ro.items()}


@pytest.mark.parametrize("graine", range(6))
def test_part_son_identique(graine):
    rng = np.random.default_rng(graine)
    vo, vn = paire_videos(rng, n_videos=4, longueur=int(rng.integers(40, 900)))
    for i in range(4):
        for j in range(4):
            if i == j:
                continue
            for decs in ([], [0], [int(rng.integers(-300, 300)) for _ in range(3)], [10 ** 6]):
                assert N.part_son(vn[i], vn[j], decs) == O.part_son(vo[i], vo[j], decs)
    # vidéo très courte / muette
    vide_o = O.Video(Path("/x"), 1, 0, duree=1.0)
    vide_n = N.Video(Path("/x"), 1, 0, duree=1.0)
    assert N.part_son(vide_n, vn[0], [0]) is None and O.part_son(vide_o, vo[0], [0]) is None


def test_part_son_detecte_un_doublon_decale():
    rng = np.random.default_rng(42)
    s = rng.integers(0, 2 ** 32, 3000, dtype=np.uint64).astype(np.uint32)
    a = N.Video(Path("/a"), 1, 0, duree=len(s) * N.PAS_SON, son=s)
    b = N.Video(Path("/b"), 2, 0, duree=(len(s) + 50) * N.PAS_SON,
                son=np.concatenate([rng.integers(0, 2 ** 32, 50, dtype=np.uint64).astype(np.uint32), s]))
    d = N.meilleurs_decalages(N.votes_son([a, b])[(0, 1)], 3, 3)
    assert d[0] == 50
    assert N.part_son(a, b, d) == 1.0


def test_a_du_son_memorise_et_recalcule(monkeypatch):
    v = N.Video(Path("/a"), 1, 0, son=np.arange(100, dtype=np.uint32))
    appels = []
    vrai = N._variete_son
    monkeypatch.setattr(N, "_variete_son", lambda s: appels.append(1) or vrai(s))
    assert v.a_du_son and v.a_du_son and v.a_du_son
    assert len(appels) == 1
    v.son = np.zeros(50, np.uint32)          # nouveau son : recalcul
    assert not v.a_du_son
    assert len(appels) == 2


def test_meilleurs_decalages_deterministe():
    a = Counter({5: 10, -5: 10, 0: 2})
    b = Counter({-5: 10, 5: 10, 0: 2})
    assert N.meilleurs_decalages(a, 3, 3) == N.meilleurs_decalages(b, 3, 3) == [-5, 5]
    assert O.meilleurs_decalages(a, 3, 3) != O.meilleurs_decalages(b, 3, 3)  # dépendait de l'ordre


# ════════════════════ votes image ════════════════════

def videos_images(rng, n=8, k=40):
    vo, vn = [], []
    base = rng.integers(1, 2 ** 63, k, dtype=np.uint64)
    for i in range(n):
        h = rng.integers(1, 2 ** 63, k, dtype=np.uint64)
        if i % 3 == 0:  # copie bruitée et décalée
            h[5:30] = base[0:25] ^ np.uint64(1 << int(rng.integers(0, 64)))
        h[::7] = 0
        t = np.arange(k, dtype=np.float64) + float(rng.integers(0, 5)) + 0.25
        vo.append(O.Video(Path(f"/i{i}"), i, 0, duree=float(k + 5 + i), temps=array("d", t), hashs=array("Q", h.tolist())))
        vn.append(N.Video(Path(f"/i{i}"), i, 0, duree=float(k + 5 + i), temps=t.copy(), hashs=h.copy()))
    return vo, vn


@pytest.mark.parametrize("graine", range(4))
def test_votes_image_identiques_sans_panier_plein(graine):
    vo, vn = videos_images(np.random.default_rng(graine))
    assert {k: dict(v) for k, v in N.votes_image(vn).items()} == {k: dict(v) for k, v in O.votes_image(vo).items()}


def test_votes_image_ne_perd_plus_de_paire_quand_un_panier_deborde():
    """Bande 0 identique chez 70 images (panier > 64, ignoré) ; deux vidéos partagent aussi les
    bandes 1 à 3. L'original sautait la paire (« déjà comptée en bande 0 ») : elle était perdue."""
    commun = 0xABCD
    hs, vo, vn = [], [], []
    for i in range(70):
        hs.append(((i + 1) * 0x1F3D5B7 << 16 | commun) & (2 ** 64 - 1))
    hs[1] = hs[0] ^ (1 << 40)  # vidéo 1 ≈ vidéo 0 (1 bit d'écart)
    for i, h in enumerate(hs):
        vo.append(O.Video(Path(f"/p{i}"), i, 0, duree=10.0 + i, temps=array("d", [1.0]), hashs=array("Q", [h])))
        vn.append(N.Video(Path(f"/p{i}"), i, 0, duree=10.0 + i, temps=np.array([1.0]), hashs=np.array([h], np.uint64)))
    assert (0, 1) not in O.votes_image(vo)
    assert N.votes_image(vn)[(0, 1)] == Counter({0: 1})  # comptée une fois (bande 1)


def test_candidats_evidents_ignore_les_premieres_images_noires():
    vids = []
    for i in range(30):  # 30 épisodes de même durée qui commencent tous par du noir
        h = np.random.default_rng(i).integers(1, 2 ** 63, 20, dtype=np.uint64)
        h[0] = 0
        vids.append(N.Video(Path(f"/e{i}"), 10_000 + i, 0, duree=1320.0, hashs=h, temps=np.arange(20.0)))
    assert N.candidats_evidents(vids) == set()
    # dans l'original, la même boucle relie toutes les paires (hash 0 ^ 0 = 0) : 435 vérifications ffmpeg
    tri = sorted(range(30), key=lambda n: (vids[n].duree, n))
    orig = {(i, j) for k, i in enumerate(tri) for j in tri[k + 1:]
            if (int(vids[i].hashs[0]) ^ int(vids[j].hashs[0])).bit_count() <= O.ECART_HASH_MAX}
    assert len(orig) == 435


def test_candidats_evidents_copies_de_meme_taille():
    h = np.array([0, 5, 9], np.uint64)
    a = N.Video(Path("/a"), 500, 0, duree=10.0, hashs=h.copy(), son=np.arange(8, dtype=np.uint32))
    b = N.Video(Path("/b"), 500, 1, duree=10.0, hashs=h.copy(), son=np.arange(8, dtype=np.uint32))
    c = N.Video(Path("/c"), 500, 1, duree=50.0, hashs=h + np.uint64(1), son=np.arange(8, dtype=np.uint32))
    assert (0, 1) in N.candidats_evidents([a, b, c])
    assert (0, 2) not in N.candidats_evidents([a, b, c])


# ════════════════════ console ════════════════════

def test_largeur_et_coupes():
    assert N.largeur("ビデオ") == 6
    assert N.largeur("e\u0301te\u0301") == 3          # « été » en NFD (noms macOS) : 3 colonnes
    assert O.largeur("e\u0301te\u0301") == 5          # l'original comptait les accents : tableau décalé
    for texte in ["Une vidéo très longue partie 2.mp4", "長い日本語のファイル名です.mkv", "a" * 500]:
        for w in (8, 15, 30):
            r = N.couper_milieu(texte, w)
            assert N.largeur(r) <= w
            assert N.largeur(N.ajuster(texte, w)) == w
            assert N.ajuster(texte, w, ">").endswith(N.ajuster(texte, w).rstrip()[-1:])
    assert N.couper_milieu("Une vidéo très longue partie 2.mp4", 20) == O.couper_milieu("Une vidéo très longue partie 2.mp4", 20)
    assert N.ajuster("abcdefghij", 5) == O.ajuster("abcdefghij", 5) == "abcd…"


def test_noms_de_fichiers_pieges_neutralises():
    piege = "film\x1b]8;;https://exemple.invalid\x1b\\clic\x1b]8;;\x1b\\\u202e4pm.exe"
    assert "\x1b" in O.couper_milieu(piege, 200)       # l'original renvoie la séquence au terminal
    sur = N.couper_milieu(piege, 200)
    assert "\x1b" not in sur and "\u202e" not in sur
    assert "\x1b" not in N.ajuster(piege, 30)


def test_ajuster_lineaire():
    long = "x" * 20000
    t = time.perf_counter(); N.ajuster(long, 15000); dn = time.perf_counter() - t
    assert dn < 0.5


# ════════════════════ fichiers ════════════════════

def video_fichier(m, chemin: Path, mtime=0):
    st = chemin.stat()
    return m.Video(chemin, st.st_size, st.st_mtime_ns)


def test_meme_contenu(tmp_path):
    a, b, c, d = (tmp_path / x for x in "abcd")
    donnees = os.urandom(3 * 1024 ** 2 + 17)
    a.write_bytes(donnees); b.write_bytes(donnees)
    c.write_bytes(donnees[:-1] + bytes([donnees[-1] ^ 1]))   # diffère au dernier octet
    d.write_bytes(donnees[:-5])
    va, vb, vc, vd = (video_fichier(N, p) for p in (a, b, c, d))
    assert N.meme_contenu(va, vb) and not N.meme_contenu(va, vc) and not N.meme_contenu(va, vd)
    assert O.meme_contenu(video_fichier(O, a), video_fichier(O, b))
    b.unlink()
    assert N.meme_contenu(va, vb)          # mémorisé
    N._identiques.clear()
    assert not N.meme_contenu(va, vb)      # fichier disparu : faux, sans exception


def test_meme_contenu_s_arrete_a_la_premiere_difference(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"\x00" * (8 * 1024 ** 2)); b.write_bytes(b"\x01" * (8 * 1024 ** 2))
    lus = []
    vrai_open = open

    class Espion:
        def __init__(self, f): self.f = f
        def read(self, n): lus.append(n); return self.f.read(n)
        def __enter__(self): return self
        def __exit__(self, *a): self.f.close()

    monkeypatch.setattr("builtins.open", lambda p, mode="r", *a, **k: Espion(vrai_open(p, mode, *a, **k)))
    assert not N.meme_contenu(video_fichier(N, a), video_fichier(N, b))
    assert sum(lus) == 2 * N.BLOC_LECTURE  # un bloc de chaque, pas 16 Mio


def test_deplacer_fichier_meme_disque_sans_ecraser(tmp_path):
    src = tmp_path / "a.mp4"; src.write_bytes(b"video")
    dst = tmp_path / "_doublons" / "x" / "a.mp4"
    N.deplacer_fichier(src, dst)
    assert not src.exists() and dst.read_bytes() == b"video"
    src.write_bytes(b"autre")
    with pytest.raises(FileExistsError):
        N.deplacer_fichier(src, dst)
    assert src.read_bytes() == b"autre" and dst.read_bytes() == b"video"


@pytest.mark.skipif(os.name == "nt", reason="POSIX")
def test_deplacer_fichier_course_ne_detruit_rien(tmp_path, monkeypatch):
    """Une destination apparue entre la vérification et le déplacement : l'original l'écrasait
    (os.rename sous POSIX) ; la version optimisée refuse et ne touche à rien."""
    for m in (O, N):
        src = tmp_path / f"{m.__name__}.mp4"; src.write_bytes(b"source")
        dst = tmp_path / "dst" / f"{m.__name__}.mp4"
        reel = Path.exists
        def exists_puis_creation(p, _dst=dst, _reel=reel):
            r = _reel(p)
            if p == _dst and not r:
                _dst.parent.mkdir(parents=True, exist_ok=True)
                _dst.write_bytes(b"precieux")
            return r
        monkeypatch.setattr(Path, "exists", exists_puis_creation)
        try:
            m.deplacer_fichier(src, dst)
        except FileExistsError:
            pass
        monkeypatch.setattr(Path, "exists", reel)
        if m is O:
            assert dst.read_bytes() == b"source"      # « precieux » écrasé : bug reproduit
        else:
            assert dst.read_bytes() == b"precieux" and src.read_bytes() == b"source"


def test_deplacer_fichier_entre_disques(tmp_path, monkeypatch):
    src = tmp_path / "a.mp4"; src.write_bytes(b"x" * 1000)
    dst = tmp_path / "d" / "a.mp4"
    def exdev(*a, **k): raise OSError(errno.EXDEV, "cross-device")
    monkeypatch.setattr(N.os, "link", exdev)
    monkeypatch.setattr(N.os, "rename", lambda a, b, _r=os.rename: _r(a, b) if str(a).endswith(".partiel") else exdev())
    N.deplacer_fichier(src, dst)
    assert dst.read_bytes() == b"x" * 1000 and not src.exists()
    assert not list(tmp_path.rglob("*.partiel"))


def test_lien_physique_jamais_range(tmp_path):
    a = tmp_path / "a.mp4"; a.write_bytes(b"1234")
    b = tmp_path / "b.mp4"; os.link(a, b)
    d = N.comparer_a_ref(video_fichier(N, a), video_fichier(N, b))
    assert d.prudence and d.diff == "lien physique"


def test_destination_libre(tmp_path):
    (tmp_path / "_d" / "s").mkdir(parents=True)
    (tmp_path / "_d" / "s" / "v.mp4").write_bytes(b"")
    prises = set()
    p1 = N.destination_libre(tmp_path / "s" / "v.mp4", tmp_path, tmp_path / "_d", prises)
    p2 = N.destination_libre(tmp_path / "s" / "v.mp4", tmp_path, tmp_path / "_d", prises)
    assert p1.name == "v (2).mp4" and p2.name == "v (3).mp4"


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="droits POSIX non root")
def test_lister_signale_les_dossiers_illisibles(tmp_path):
    (tmp_path / "ok").mkdir(); (tmp_path / "ok" / "a.mp4").write_bytes(b"")
    ferme = tmp_path / "ferme"; ferme.mkdir(); (ferme / "b.mp4").write_bytes(b""); ferme.chmod(0)
    try:
        erreurs = []
        assert [p.name for p in N.lister(tmp_path, erreurs)] == ["a.mp4"]
        assert erreurs and "illisible" in erreurs[0][1]
    finally:
        ferme.chmod(0o755)


def test_lister_ignore_le_dossier_doublons(tmp_path):
    for p in ("a.MP4", "_doublons/b.mp4", "s/c.mkv", "s/d.txt"):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True); (tmp_path / p).write_bytes(b"")
    assert [p.name for p in N.lister(tmp_path)] == ["a.MP4", "c.mkv"]


# ════════════════════ robustesse ════════════════════

def test_en_parallele_isole_une_erreur():
    recus = {}
    def f(x):
        if x == 3:
            raise ValueError("bogue")
        return x * 2
    N.en_parallele("t", f, list(range(6)), recus.__setitem__, si_erreur=lambda e, exc: f"err:{exc}")
    assert recus == {0: 0, 1: 2, 2: 4, 3: "err:bogue", 4: 8, 5: 10}
    with pytest.raises(ValueError):  # l'original (et sans si_erreur) : tout s'arrête
        O.en_parallele("t", f, list(range(6)), lambda *a: None)


def test_lancer_delai_et_programme_absent():
    code, _, _ = N.lancer([sys.executable, "-c", "import time; time.sleep(5)"], 0.3)
    assert code == -1
    code, _, err = N.lancer(["/nexiste/pas/ffmpeg"])
    assert code == -2 and err
    with pytest.raises(FileNotFoundError):
        O.lancer(["/nexiste/pas/ffmpeg"])


def test_empreinte_passe_un_delai_a_ffmpeg(monkeypatch, tmp_path):
    vus = []
    def faux(cmd, delai=None):
        vus.append((cmd[0], delai))
        if cmd[0] == "ffprobe":
            return 0, b'{"streams":[{"codec_type":"video","width":64,"height":64}],"format":{"duration":"10"}}', b""
        return 0, b"", b""
    monkeypatch.setattr(N, "lancer", faux)
    monkeypatch.setattr(O, "lancer", faux)
    v = N.Video(tmp_path / "x.mp4", 10 * 1024 ** 3, 0)
    N.empreinte(v)
    assert vus[-1][0] == "ffmpeg" and vus[-1][1] >= 10 * 1024 ** 3 / N.FFMPEG_DEBIT_MIN
    O.empreinte(O.Video(tmp_path / "x.mp4", 1, 0))
    assert vus[-1] == ("ffmpeg", None)  # original : aucun délai, un ffmpeg bloqué bloque tout


def _faux_ffmpeg_tronque(images: int, code: int):
    rng = np.random.default_rng(0)
    out = b"".join(vignette(rng).tobytes() for _ in range(images))
    err = b"".join(b"[Parsed_showinfo_3 @ 0x1] n:%d pts:%d pts_time:%d.0 \n" % (k, k, k) for k in range(images))
    def faux(cmd, delai=None):
        if cmd[0] == "ffprobe":
            return 0, b'{"streams":[{"codec_type":"video","width":640,"height":360}],"format":{"duration":"600"}}', b""
        return code, out, err
    return faux


def test_empreinte_tronquee_n_est_plus_acceptee(monkeypatch, tmp_path):
    """ffmpeg s'arrête à 60 s sur 600 s (erreur de lecture) : l'original renvoie "" et la mémorise."""
    monkeypatch.setattr(O, "lancer", _faux_ffmpeg_tronque(60, 1))
    monkeypatch.setattr(N, "lancer", _faux_ffmpeg_tronque(60, 1))
    assert O.empreinte(O.Video(tmp_path / "x.mp4", 1, 0)) == ""
    assert "lecture interrompue" in N.empreinte(N.Video(tmp_path / "x.mp4", 1, 0))
    # vidéo complète (code 0) : acceptée, empreintes identiques à l'original
    monkeypatch.setattr(O, "lancer", _faux_ffmpeg_tronque(600, 0))
    monkeypatch.setattr(N, "lancer", _faux_ffmpeg_tronque(600, 0))
    vo, vn = O.Video(tmp_path / "x.mp4", 1, 0), N.Video(tmp_path / "x.mp4", 1, 0)
    assert O.empreinte(vo) == N.empreinte(vn) == ""
    assert vn.hashs.tolist() == list(vo.hashs) and vn.bords == vo.bords and vn.temps.tolist() == list(vo.temps)


def test_cache_compatible_dans_les_deux_sens(tmp_path, monkeypatch):
    monkeypatch.setattr(N, "DOSSIER_CACHE", tmp_path / "commun")
    monkeypatch.setattr(O, "DOSSIER_CACHE", tmp_path / "commun")
    rng = np.random.default_rng(1)
    s = rng.integers(0, 2 ** 32, 100, dtype=np.uint64).astype(np.uint32)
    h = rng.integers(0, 2 ** 63, 10, dtype=np.uint64)
    vo = O.Video(Path("/a.mp4"), 123, 456, 10.5, 640, 360, "h264", (0, 64, 4, 60),
                 array("I", s.tobytes()), array("d", range(10)), array("Q", h.tolist()))
    c = O.Cache(); c.ecrire(vo); c.fermer()
    vn = N.Video(Path("/ailleurs/a.mp4"), 123, 456)       # renommée : retrouvée par taille + date
    c = N.Cache(); assert c.lire(vn); c.fermer()
    assert vn.son.tolist() == s.tolist() and vn.hashs.tolist() == h.tolist() and vn.bords == (0, 64, 4, 60)
    vn2 = N.Video(Path("/b.mp4"), 9, 9, 3.0, 1, 1, "x", (0, 64, 0, 64), s[:5].copy(), np.arange(2.0), h[:2].copy())
    c = N.Cache(); c.ecrire(vn2); c.fermer()
    vo2 = O.Video(Path("/b.mp4"), 9, 9)
    c = O.Cache(); assert c.lire(vo2); c.fermer()
    assert list(vo2.son) == s[:5].tolist() and list(vo2.hashs) == h[:2].tolist()
    db = sqlite3.connect(tmp_path / "commun" / "empreintes.db")
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_cache_ligne_abimee_ignoree(tmp_path):
    c = N.Cache()
    c.db.execute("INSERT INTO empreintes VALUES (?,?,?,?,?,?,?,?)",
                 ("/z", 5, 5, N.VERSION_EMPREINTE, "[1,1,1,\"x\",[0,64,0,64]]", b"\x00" * 3, b"", b""))
    assert not c.lire(N.Video(Path("/z"), 5, 5))
    c.fermer()


def test_verrou_par_video_sans_course():
    N._verrous_video.clear()
    verrous = []
    def prendre():
        with N._verrou:
            verrous.append(N._verrous_video.setdefault(Path("/meme"), threading.Lock()))
    fils = [threading.Thread(target=prendre) for _ in range(20)]
    [f.start() for f in fils]; [f.join() for f in fils]
    assert len({id(v) for v in verrous}) == 1


# ════════════════════ intégration ffmpeg ════════════════════

@pytest.fixture(scope="session")
def videotheque(tmp_path_factory):
    if not FFMPEG:
        pytest.skip("ffmpeg absent")
    d = tmp_path_factory.mktemp("videos")
    subprocess.run(["bash", str(FABRIQUE), str(d)], check=True, capture_output=True)
    # version avec 3 s d'intro noire
    intro = d / "intro.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "color=black:s=640x360:r=25:d=3", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-t", "3", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", str(intro)], check=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(intro), "-i",
                    str(d / "A original.mp4"), "-filter_complex",
                    "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-c:a", "aac",
                    str(d / "autre" / "A avec intro.mp4")], check=True)
    intro.unlink()
    return d


@pytest.mark.integration
def test_empreintes_identiques_a_l_original(videotheque):
    for p in sorted(videotheque.rglob("*.mp4")) + sorted(videotheque.rglob("*.mkv")):
        vo, vn = video_fichier(O, p), video_fichier(N, p)
        ro, rn = O.empreinte(vo), N.empreinte(vn)
        assert (ro == "") == (rn == ""), p
        if ro:
            continue
        assert vn.son.tobytes() == vo.son.tobytes(), p
        assert vn.temps.tobytes() == vo.temps.tobytes(), p
        assert vn.hashs.tobytes() == vo.hashs.tobytes(), p
        assert vn.bords == vo.bords and vn.duree == vo.duree, p
        assert vn.a_du_son == vo.a_du_son, p


@pytest.mark.integration
def test_pipeline_complet(videotheque, capsys):
    dossier = videotheque.resolve()
    videos, illisibles, nb_cache = N.analyser(dossier)
    assert {p.name for p, _ in illisibles} == {"cassé.mp4", "vide.avi"}
    assert len(videos) == 9 and nb_cache == 0
    relations = N.comparer(videos)
    doublons, paires = N.afficher_resultats(videos, relations, dossier)
    rel = {(d.ref.chemin.name, d.video.chemin.name): d for d in doublons}
    # copie exacte détectée même quand l'image est trop uniforme (l'original : « À vérifier »)
    assert rel[("B unique.mp4", "ビデオ B 日本語.mp4")].diff == "copie exacte"
    noms_a = {"A original.mp4", "A 240p.mkv", "A copie exacte.mp4", "A muet.mp4", "A autre son.mp4"}
    assert {v for r, v in rel if r == "A avec intro.mp4"} == noms_a
    assert rel[("A avec intro.mp4", "A autre son.mp4")].prudence == "son différent"
    assert any(t.startswith("Extrait") and "A extrait.mp4" in (a.chemin.name, b.chemin.name) for t, a, b in paires)
    # deuxième passage : tout vient du cache, même résultat
    videos2, _, nb_cache2 = N.analyser(dossier)
    assert nb_cache2 == 9
    rel2 = {(d.ref.chemin.name, d.video.chemin.name) for d in N.afficher_resultats(videos2, N.comparer(videos2), dossier)[0]}
    assert rel2 == set(rel)
    # récapitulatif
    recap = N.DOSSIER_RECAP / "test.txt"
    assert N.ecrire_recap(doublons, paires, dossier, recap)
    assert "ORIGINAL" in recap.read_text(encoding="utf-8-sig")


@pytest.mark.integration
def test_deplacement_reel_et_retour(videotheque, tmp_path, monkeypatch):
    dossier = tmp_path / "copie"
    shutil.copytree(videotheque, dossier)
    dossier = dossier.resolve()
    videos, _, _ = N.analyser(dossier)
    doublons, _ = N.afficher_resultats(videos, N.comparer(videos), dossier)
    avant = {p.relative_to(dossier) for p in dossier.rglob("*") if p.is_file()}
    monkeypatch.setattr("builtins.input", lambda *a: "o")
    N.proposer_deplacement(doublons, dossier)
    ranges = [d for d in doublons if d.range_ici]
    assert ranges and all(not d.video.chemin.exists() and d.range_ici.exists() for d in ranges)
    assert all(d.ref.chemin.exists() for d in doublons)               # ★ jamais déplacée
    apres = {p.relative_to(dossier) for p in dossier.rglob("*") if p.is_file()}
    remis = {Path(*p.parts[1:]) if p.parts[0] == "_doublons" else p for p in apres}
    assert remis == avant                                              # rien perdu, même arborescence


@pytest.mark.integration
def test_ffmpeg_sans_chromaprint(videotheque, monkeypatch):
    """Simule un ffmpeg sans Chromaprint : l'original échoue sur toutes les vidéos avec son."""
    def sans_chromaprint(vrai):
        def f(cmd, delai=None):
            cmd = ["chromaprint_inconnu" if c == "chromaprint" else c for c in cmd]
            return vrai(cmd, delai)
        return f
    p = videotheque / "A original.mp4"
    monkeypatch.setattr(O, "lancer", sans_chromaprint(O.lancer))
    assert O.empreinte(video_fichier(O, p)) == "aucune image lisible"
    monkeypatch.setattr(N, "CHROMAPRINT", False)
    v = video_fichier(N, p)
    assert N.empreinte(v) == "" and len(v.hashs) > 10 and not v.a_du_son


@pytest.mark.integration
def test_detection_chromaprint():
    assert N.chromaprint_disponible() is True


# ════════════════════ v2 : options en ligne de commande ════════════════════

@pytest.fixture(autouse=True)
def mode_disque_dur_par_defaut(monkeypatch):
    monkeypatch.setattr(N, "MODE_SSD", False)
    yield


@pytest.mark.parametrize("args, ssd, nettoyer, vider, aide, dossiers, erreur", [
    ([], False, False, False, False, [], ""),
    (["D:/Vidéos"], False, False, False, False, ["D:/Vidéos"], ""),
    (["& 'C:/Mes vidéos'"], False, False, False, False, ["C:/Mes vidéos"], ""),        # PowerShell
    (['"/a b/c"', "/d"], False, False, False, False, ["/a b/c", "/d"], ""),             # plusieurs glissés
    (["--ssd", "/v"], True, False, False, False, ["/v"], ""),
    (["/v", "--SSD"], True, False, False, False, ["/v"], ""),                           # ordre libre, casse libre
    (["--nettoyer-cache"], False, True, False, False, [], ""),
    (["--vider-cache", "--ssd", "/v"], True, False, True, False, ["/v"], ""),
    (["--nettoyer-cache", "--vider-cache"], False, True, True, False, [], ""),
    (["-h"], False, False, False, True, [], ""),
    (["--help"], False, False, False, True, [], ""),
    (["/?"], False, False, False, True, [], ""),
    (["--", "-dossier-bizarre"], False, False, False, False, ["-dossier-bizarre"], ""),
    (["--bidule", "/v"], False, False, False, False, ["/v"], "option inconnue : --bidule"),
    (["--no-color", "/v"], False, False, False, False, ["/v"], ""),
    (["", "  "], False, False, False, False, [], ""),
])
def test_lire_options(args, ssd, nettoyer, vider, aide, dossiers, erreur):
    o = N.lire_options(args)
    assert (o.ssd, o.nettoyer_cache, o.vider_cache, o.aide, o.erreur) == (ssd, nettoyer, vider, aide, erreur)
    assert o.dossiers == [Path(d) for d in dossiers]


@pytest.fixture
def main_sans_interaction(monkeypatch):
    """main() sans clavier : enregistre les dossiers traités et le mode SSD actif à ce moment."""
    traites, demandes = [], []
    monkeypatch.setattr(N, "traiter", lambda d: traites.append((d, N.MODE_SSD)))
    monkeypatch.setattr(N, "menu", lambda: demandes.append(1))
    monkeypatch.setattr(N, "chromaprint_disponible", lambda: True)
    monkeypatch.setattr(N.shutil, "which", lambda nom: "/usr/bin/" + nom)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("aucune question ne doit être posée"))
    return traites, demandes


def test_main_sans_argument_ouvre_le_menu(main_sans_interaction):
    traites, demandes = main_sans_interaction
    assert N.main([]) == 0
    assert demandes == [1] and traites == []


def test_main_dossier_positionnel_compatible(main_sans_interaction, tmp_path):
    traites, demandes = main_sans_interaction
    assert N.main([str(tmp_path)]) == 0
    assert traites == [(tmp_path.resolve(), False)]   # disque dur par défaut
    assert demandes == [1]                              # puis on propose un autre dossier, comme avant


def test_main_ssd_et_dossier(main_sans_interaction, tmp_path, capsys):
    traites, _ = main_sans_interaction
    assert N.main(["--ssd", str(tmp_path)]) == 0
    assert traites == [(tmp_path.resolve(), True)]
    assert "Mode SSD" in capsys.readouterr().out


def test_main_options_de_cache_seules_puis_sortie(main_sans_interaction, capsys):
    traites, demandes = main_sans_interaction
    assert N.main(["--nettoyer-cache"]) == 0
    assert traites == [] and demandes == []             # rien d'autre, pas de question
    assert "Aucun cache à nettoyer" in capsys.readouterr().out
    assert N.main(["--vider-cache"]) == 0
    assert "Aucun cache à vider" in capsys.readouterr().out


def test_main_cache_avant_analyse(main_sans_interaction, tmp_path, monkeypatch, capsys):
    traites, _ = main_sans_interaction
    ordre = []
    monkeypatch.setattr(N, "entretenir_cache", lambda vider, nettoyer: ordre.append(("cache", vider, nettoyer)) or True)
    monkeypatch.setattr(N, "traiter", lambda d: ordre.append(("traiter", d)))
    assert N.main(["--nettoyer-cache", str(tmp_path)]) == 0
    assert ordre == [("cache", False, True), ("traiter", tmp_path.resolve())]


def test_main_aide_et_option_inconnue(main_sans_interaction, capsys):
    traites, demandes = main_sans_interaction
    assert N.main(["--help"]) == 0
    sortie = capsys.readouterr().out
    for mot in ("Utilisation", "--ssd", "--nettoyer-cache", "--vider-cache", "--comparer",
                "--no-color", "Exemples", "Cache :"):
        assert mot in sortie
    assert N.main(["--inconnue"]) == 2
    assert "option inconnue" in capsys.readouterr().out
    assert traites == [] and demandes == []


def test_aide_en_ligne_de_commande(tmp_path):
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path))
    r = subprocess.run([sys.executable, str(OPTIMISE), "--help"], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=60)
    assert r.returncode == 0 and "Options :" in r.stdout and "--ssd" in r.stdout and not r.stderr


# ════════════════════ v2 : mode SSD ════════════════════

def concurrence_analyse(monkeypatch, taille):
    """Analyse 6 « vidéos » factices ; renvoie le nombre maximal d'analyses simultanées."""
    en_cours, maxi, verrou = [0], [0], threading.Lock()

    def fausse_empreinte(v):
        with verrou:
            en_cours[0] += 1
            maxi[0] = max(maxi[0], en_cours[0])
        time.sleep(0.15)
        with verrou:
            en_cours[0] -= 1
        return ""

    monkeypatch.setattr(N, "empreinte", fausse_empreinte)
    monkeypatch.setattr(N, "NB_PARALLELE", 6)
    videos = [N.Video(Path(f"/nexiste/pas/{k}.mp4"), taille, 0) for k in range(6)]
    t = time.perf_counter()
    N.en_parallele("Analyse", N.lire_et_analyser, videos, lambda *a: None)
    return maxi[0], time.perf_counter() - t


def test_gros_fichiers_serialises_par_defaut(monkeypatch):
    maxi, duree = concurrence_analyse(monkeypatch, N.LECTURE_ANTICIPEE_MAX + 1)
    assert maxi == 1 and duree >= 6 * 0.15 * 0.95


def test_gros_fichiers_en_parallele_en_mode_ssd(monkeypatch):
    monkeypatch.setattr(N, "MODE_SSD", True)
    maxi, duree = concurrence_analyse(monkeypatch, N.LECTURE_ANTICIPEE_MAX + 1)
    assert maxi >= 4 and duree < 6 * 0.15 * 0.6


def test_mode_ssd_ne_prend_pas_le_verrou_disque(monkeypatch):
    monkeypatch.setattr(N, "MODE_SSD", True)
    monkeypatch.setattr(N, "empreinte", lambda v: "")
    N._disque.acquire()            # verrou tenu ailleurs : en SSD, l'analyse ne l'attend pas
    try:
        fil = threading.Thread(target=N.lire_et_analyser, args=(N.Video(Path("/x"), 10 ** 10, 0),))
        fil.start(); fil.join(1.0)
        assert not fil.is_alive()
    finally:
        N._disque.release()


def test_petits_fichiers_lus_d_avance_sous_verrou_par_defaut(monkeypatch, tmp_path):
    p = tmp_path / "petit.mp4"; p.write_bytes(b"x" * 1000)
    vu = []
    monkeypatch.setattr(N, "empreinte", lambda v: vu.append(N._disque.locked()) or "")
    assert N.lire_et_analyser(N.Video(p, 1000, 0)) == ""
    assert vu == [False]           # lecture anticipée sous verrou, analyse ffmpeg hors verrou (inchangé)


# ════════════════════ v2 : entretien du cache ════════════════════

def remplir_cache(tmp_path):
    """Cache avec : 1 vidéo valide, 1 disparue (grosse), 1 modifiée, + repères et repères orphelins."""
    valide = tmp_path / "valide.mp4"; valide.write_bytes(b"v" * 100)
    modifiee = tmp_path / "modifiee.mp4"; modifiee.write_bytes(b"m" * 100)
    disparue = tmp_path / "disparue.mp4"
    c = N.Cache()
    gros_son = np.arange(500_000, dtype=np.uint32)       # 2 Mo : la place libérée doit se voir
    for p, taille, mtime in ((valide, 100, valide.stat().st_mtime_ns),
                             (modifiee, 100, modifiee.stat().st_mtime_ns),
                             (disparue, 100, 1)):
        v = N.Video(p, taille, mtime, 10.0, 64, 64, "h264", (0, 64, 0, 64),
                    gros_son.copy(), np.arange(3.0), np.arange(1, 4, dtype=np.uint64))
        c.ecrire(v)
    with c.db:
        c.db.executemany("INSERT INTO reperes VALUES (?,?,?)",
                         [(str(valide), 1.0, b"\0" * 2048), (str(disparue), 1.0, b"\0" * 2048),
                          ("/orphelin.mp4", 2.0, b"\0" * 2048)])
    c.fermer()
    modifiee.write_bytes(b"m" * 150)                     # taille changée depuis l'analyse
    return valide, modifiee, disparue


def contenu_cache():
    db = sqlite3.connect(N.DOSSIER_CACHE / "empreintes.db")
    try:
        return ({r[0] for r in db.execute("SELECT chemin FROM empreintes")},
                {r[0] for r in db.execute("SELECT chemin FROM reperes")})
    finally:
        db.close()


def test_nettoyer_cache(tmp_path):
    valide, modifiee, disparue = remplir_cache(tmp_path)
    r = N.nettoyer_cache()
    assert (r["verifiees"], r["supprimees"], r["disque_absent"]) == (3, 2, 0)
    assert r["reperes"] == 2                              # repères de la disparue + orphelin
    assert r["apres"] < r["avant"] - 3_000_000            # VACUUM : ~4 Mo rendus au disque
    empreintes, reperes = contenu_cache()
    assert empreintes == {str(valide)} and reperes == {str(valide)}
    v = N.Video(valide, 100, valide.stat().st_mtime_ns)
    c = N.Cache(); assert c.lire(v); c.fermer()          # l'entrée valide est toujours utilisable
    assert len(v.son) == 500_000
    r2 = N.nettoyer_cache()                               # idempotent
    assert (r2["verifiees"], r2["supprimees"], r2["reperes"]) == (1, 0, 0)


def test_nettoyer_cache_garde_les_disques_debranches(tmp_path, monkeypatch):
    valide, modifiee, disparue = remplir_cache(tmp_path)
    monkeypatch.setattr(N, "_disque_present", lambda p: p != disparue)
    r = N.nettoyer_cache()
    assert (r["supprimees"], r["disque_absent"]) == (1, 1)
    assert contenu_cache()[0] == {str(valide), str(disparue)}


def test_nettoyer_cache_date_modifiee(tmp_path):
    p = tmp_path / "a.mp4"; p.write_bytes(b"a" * 10)
    c = N.Cache(); c.ecrire(N.Video(p, 10, p.stat().st_mtime_ns, 1.0, son=np.zeros(4, np.uint32),
                                    temps=np.zeros(1), hashs=np.ones(1, np.uint64))); c.fermer()
    os.utime(p, ns=(1, 1))                                # même taille, autre date : réanalyse nécessaire
    assert N.nettoyer_cache()["supprimees"] == 1


def test_vider_cache(tmp_path, capsys):
    remplir_cache(tmp_path)
    r = N.vider_cache()
    assert (r["empreintes"], r["reperes"]) == (3, 3)
    assert r["apres"] < r["avant"] - 5_000_000
    assert contenu_cache() == (set(), set())
    c = N.Cache(); assert c.db is not None; c.fermer()   # base toujours utilisable ensuite
    assert N.entretenir_cache(vider=True, nettoyer=False)
    assert "Cache vidé : 0 empreinte" in capsys.readouterr().out


def test_entretien_cache_affichage_en_francais(tmp_path, capsys):
    remplir_cache(tmp_path)
    assert N.entretenir_cache(vider=False, nettoyer=True)
    sortie = capsys.readouterr().out
    assert "Cache nettoyé : 3 empreintes vérifiées, 2 supprimées" in sortie
    assert "libéré" in sortie and "Mo" in sortie


def test_entretien_cache_sans_cache_existant(capsys):
    assert N.nettoyer_cache()["verifiees"] == 0 and N.vider_cache()["empreintes"] == 0
    assert not (N.DOSSIER_CACHE / "empreintes.db").exists()   # rien créé pour rien


def test_entretien_cache_erreur_propre(tmp_path, capsys, monkeypatch):
    remplir_cache(tmp_path)
    monkeypatch.setattr(N, "nettoyer_cache", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("verrouillée")))
    assert N.entretenir_cache(vider=False, nettoyer=True) is False
    assert "Entretien du cache impossible" in capsys.readouterr().out


@pytest.mark.integration
def test_ssd_pipeline_reel_identique(videotheque, monkeypatch):
    """Vraies vidéos : mêmes empreintes en mode SSD (tout considéré « gros fichier ») qu'en mode disque dur."""
    monkeypatch.setattr(N, "LECTURE_ANTICIPEE_MAX", 0)
    dossier = videotheque.resolve()
    hdd, _, _ = N.analyser(dossier)
    N.vider_cache()
    monkeypatch.setattr(N, "MODE_SSD", True)
    ssd, _, nb = N.analyser(dossier)
    assert nb == 0 and len(ssd) == len(hdd) == 9
    for a, b in zip(hdd, ssd):
        assert a.chemin == b.chemin and a.hashs.tobytes() == b.hashs.tobytes() and a.son.tobytes() == b.son.tobytes()


# ════════════════════ v3 : menu interactif ════════════════════

@pytest.fixture
def clavier(monkeypatch):
    """Simule les réponses tapées au clavier ; EOFError quand il n'y en a plus (comme stdin fermé)."""
    reponses = []

    def entree(*a):
        if not reponses:
            raise EOFError
        r = reponses.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r

    monkeypatch.setattr("builtins.input", entree)
    return reponses


def test_menu_affiche_etat_et_choix(clavier, capsys):
    clavier += ["q"]
    assert N.menu() is None
    sortie = capsys.readouterr().out
    for texte in ("MENU", "Analyser un dossier", "Mode SSD : désactivé", "Nettoyer le cache",
                  "Vider le cache", "Comparer deux dossiers", "Quitter", "Disque dur", "Cache",
                  "vide", "Légende"):
        assert texte in sortie


@pytest.mark.parametrize("sortie", ["q", "Q", "0", "quitter", EOFError(), KeyboardInterrupt()])
def test_menu_quitter(clavier, sortie):
    clavier += [sortie]
    assert N.menu() is None


def test_menu_stdin_ferme_quitte_sans_boucler(clavier):
    assert N.menu() is None          # aucune réponse : EOFError immédiat


def test_menu_basculer_ssd(clavier, capsys):
    assert N.MODE_SSD is False
    clavier += ["2", "q"]
    N.menu()
    assert N.MODE_SSD is True
    sortie = capsys.readouterr().out
    assert "Mode SSD : activé" in sortie
    clavier += ["2", "q"]
    N.menu()
    assert N.MODE_SSD is False
    assert "Mode SSD : désactivé" in capsys.readouterr().out


def test_menu_reflete_ssd_de_la_ligne_de_commande(main_sans_interaction, monkeypatch, clavier, capsys):
    monkeypatch.undo()  # on veut le vrai menu, mais sans ffmpeg réel
    monkeypatch.setattr(N, "MODE_SSD", False)
    monkeypatch.setattr(N, "chromaprint_disponible", lambda: True)
    monkeypatch.setattr(N.shutil, "which", lambda nom: "/usr/bin/" + nom)
    monkeypatch.setattr(N, "DOSSIER_CACHE", Path("/nexiste/pas/cache"))
    rep = []
    monkeypatch.setattr("builtins.input", lambda *a: rep.append(1) or "q")
    assert N.main(["--ssd"]) == 0
    sortie = capsys.readouterr().out
    assert "Mode SSD : activé" in sortie and "SSD — gros fichiers analysés en parallèle" in sortie


def test_menu_nettoyer_cache(clavier, tmp_path, capsys):
    valide, modifiee, disparue = remplir_cache(tmp_path)
    clavier += ["3", "q"]
    N.menu()
    assert contenu_cache()[0] == {str(valide)}
    sortie = capsys.readouterr().out
    assert "Cache nettoyé : 3 empreintes vérifiées, 2 supprimées" in sortie
    assert "3 vidéos mémorisées" in sortie and "1 vidéo mémorisée" in sortie  # état avant / après


def test_menu_vider_cache_confirme(clavier, tmp_path, capsys):
    remplir_cache(tmp_path)
    clavier += ["4", "o", "q"]
    N.menu()
    assert contenu_cache() == (set(), set())
    assert "Cache vidé : 3 empreintes" in capsys.readouterr().out


@pytest.mark.parametrize("reponse", ["n", "", "non", EOFError(), KeyboardInterrupt()])
def test_menu_vider_cache_annule(clavier, tmp_path, capsys, reponse):
    valide, modifiee, disparue = remplir_cache(tmp_path)
    clavier += ["4", reponse, "q"]
    N.menu()
    assert len(contenu_cache()[0]) == 3                   # rien effacé
    assert "Cache conservé" in capsys.readouterr().out


def test_menu_choix_1_puis_chemin(clavier, tmp_path):
    clavier += ["1", str(tmp_path)]
    assert N.menu() == tmp_path.resolve()


def test_menu_choix_1_entree_revient_au_menu(clavier):
    clavier += ["1", "", "q"]
    assert N.menu() is None


def test_menu_choix_1_dossier_introuvable_puis_bon(clavier, tmp_path, capsys):
    clavier += ["1", str(tmp_path / "absent"), "1", f'"{tmp_path}"']
    assert N.menu() == tmp_path.resolve()
    assert "Dossier introuvable" in capsys.readouterr().out


@pytest.mark.parametrize("forme", ["{p}", '"{p}"', "'{p}'", "& '{p}'"])
def test_menu_chemin_colle_directement(clavier, tmp_path, forme):
    d = tmp_path / "Mes vidéos"; d.mkdir()
    clavier += [forme.format(p=d)]
    assert N.menu() == d.resolve()


def test_menu_chemin_relatif_sans_separateur(clavier, tmp_path, monkeypatch):
    (tmp_path / "Films").mkdir()
    monkeypatch.chdir(tmp_path)
    clavier += ["Films"]
    assert N.menu() == (tmp_path / "Films").resolve()


def test_menu_fichier_au_lieu_d_un_dossier(clavier, tmp_path, capsys):
    f = tmp_path / "video.mp4"; f.write_bytes(b"")
    clavier += [str(f), "q"]
    assert N.menu() is None
    assert "C'est un fichier" in capsys.readouterr().out


@pytest.mark.parametrize("choix", ["7", "abc", "analyser"])
def test_menu_choix_invalide(clavier, capsys, choix):
    clavier += [choix, "", "q"]
    assert N.menu() is None
    sortie = capsys.readouterr().out
    assert "Choix inconnu" in sortie and sortie.count("MENU") == 3   # réaffiché après chaque saisie


def test_main_menu_analyse_puis_revient_au_menu(monkeypatch, tmp_path, clavier):
    traites = []
    monkeypatch.setattr(N, "traiter", lambda d: traites.append((d, N.MODE_SSD)))
    monkeypatch.setattr(N, "chromaprint_disponible", lambda: True)
    monkeypatch.setattr(N.shutil, "which", lambda nom: "/usr/bin/" + nom)
    clavier += ["2", str(tmp_path), "1", str(tmp_path), "q"]
    assert N.main([]) == 0
    assert traites == [(tmp_path.resolve(), True), (tmp_path.resolve(), True)]


def test_menu_en_ligne_de_commande_stdin(tmp_path):
    """Vrai processus : stdin simulé (bascule SSD, chemin collé inexistant, quitter)."""
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path))
    r = subprocess.run([sys.executable, str(OPTIMISE)], input="2\n/nexiste/pas\nq\n", capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "Mode SSD : activé" in r.stdout and "Dossier introuvable" in r.stdout and "Au revoir" in r.stdout
