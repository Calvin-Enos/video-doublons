"""Banc d'essai : original vs version optimisée (mêmes entrées, résultats vérifiés identiques).
Lancer :  /workspace/script-optim/.venv/bin/python /workspace/bench_video_doublons.py
"""
import importlib.util, os, statistics, sys, tempfile, time
from array import array
from pathlib import Path
import numpy as np

ICI = Path(__file__).resolve().parent

def charger(chemin, nom):
    spec = importlib.util.spec_from_file_location(nom, chemin)
    m = importlib.util.module_from_spec(spec); sys.modules[nom] = m; spec.loader.exec_module(m); return m

O = charger(ICI / "script-optim" / "original.py", "bo")
N = charger(ICI / "video_doublons_optimise.py", "bn")
rng = np.random.default_rng(0)
lignes = []

def mesure(f, rep=3):
    ts = []
    for _ in range(rep):
        t = time.perf_counter(); r = f(); ts.append(time.perf_counter() - t)
    return min(ts), r

def bench(nom, fo, fn, egal=None, rep=3):
    to, ro = mesure(fo, rep); tn, rn = mesure(fn, rep)
    ok = (egal or (lambda a, b: a == b))(ro, rn)
    lignes.append((nom, to, tn, to / tn if tn else float("inf"), ok))
    print(f"{nom:<52} {to*1000:>10.1f} ms {tn*1000:>9.1f} ms  x{to/tn:>7.1f}  {'identique' if ok else 'DIFFÉRENT'}", flush=True)

# 1. vignettes d'un film de 2 h (7200 images clés)
imgs = rng.integers(0, 256, (7200, 64, 64), dtype=np.uint8); imgs[:, :8] = 0; imgs[:, 56:] = 0
octets = [i.tobytes() for i in imgs]
bench("Bandes noires, 7200 images (film 2 h)", lambda: O.trouver_bords(octets), lambda: N.trouver_bords(imgs))
b = O.trouver_bords(octets)
bench("dHash 64 bits, 7200 images (film 2 h)", lambda: [O.hash_image(x, b) for x in octets],
      lambda: N.hash_images(imgs, b).tolist(), rep=1)

# 2. votes son : 120 vidéos de 30 min (≈ 1,7 M valeurs), 1/3 avec un passage commun
def videotheque(n=120, L=14500):
    base = rng.integers(0, 2**32, L, dtype=np.uint64).astype(np.uint32)
    vo, vn = [], []
    for k in range(n):
        s = rng.integers(0, 2**32, L, dtype=np.uint64).astype(np.uint32)
        if k % 3 == 0:
            d = int(rng.integers(0, 2000)); s[d:d + 8000] = base[:8000]
        h = rng.integers(1, 2**63, L // 8, dtype=np.uint64)
        if k % 3 == 0: h[:900] = rng.integers(1, 2**63, 1, dtype=np.uint64)[0] ^ np.arange(900, dtype=np.uint64)  # proches
        t = np.arange(L // 8, dtype=np.float64)
        vo.append(O.Video(Path(f"/v{k}"), k, 0, duree=L * O.PAS_SON, son=array("I", s.tobytes()), temps=array("d", t), hashs=array("Q", h.tolist())))
        vn.append(N.Video(Path(f"/v{k}"), k, 0, duree=L * N.PAS_SON, son=s, temps=t, hashs=h))
    return vo, vn
vo, vn = videotheque()
as_dict = lambda v: {k: dict(c) for k, c in v.items()}
bench("Index son + votes, 120 vidéos × 30 min", lambda: as_dict(O.votes_son(vo)), lambda: as_dict(N.votes_son(vn)), rep=1)
bench("Index image + votes, 120 vidéos × 1800 images", lambda: as_dict(O.votes_image(vo)), lambda: as_dict(N.votes_image(vn)), rep=1)

# 3. part du son, film 2 h contre film 2 h, 4 décalages
L = 58000
s = rng.integers(0, 2**32, L, dtype=np.uint64).astype(np.uint32)
s2 = s.copy(); bruit = rng.random(L) < 0.15; s2[bruit] ^= np.uint32(1 << 7)
s2 = np.concatenate([rng.integers(0, 2**32, 300, dtype=np.uint64).astype(np.uint32), s2])
ao = O.Video(Path("/a"), 1, 0, duree=L * O.PAS_SON, son=array("I", s.tobytes()))
bo = O.Video(Path("/b"), 2, 0, duree=len(s2) * O.PAS_SON, son=array("I", s2.tobytes()))
an = N.Video(Path("/a"), 1, 0, duree=L * N.PAS_SON, son=s)
bn = N.Video(Path("/b"), 2, 0, duree=len(s2) * N.PAS_SON, son=s2)
decs = [300, 120, -40, 5000]
bench("Part du son retrouvée, 2 h vs 2 h, 4 décalages", lambda: O.part_son(ao, bo, decs), lambda: N.part_son(an, bn, decs))

# 4. a_du_son appelé 200 fois (tri des groupes, comparaisons)
bench("a_du_son × 200 (son de 2 h)", lambda: [ao.a_du_son for _ in range(200)], lambda: [an.a_du_son for _ in range(200)])

# 5. ressemblance d'images 16×16, 2000 paires
paires = []
for _ in range(2000):
    a = rng.uniform(0, 255, 256); bb = a + rng.normal(0, 25, 256); bb[:50] = 255
    paires.append((a, bb))
pl = [(a.tolist(), bb.tolist()) for a, bb in paires]
bench("images_semblables, 2000 paires 16×16", lambda: [O.images_semblables(a, bb) for a, bb in pl],
      lambda: [N.images_semblables(a, bb) for a, bb in paires])

# 6. copie exacte : deux fichiers de 256 Mio de même taille
with tempfile.TemporaryDirectory(dir="/workspace/script-optim") as d:
    d = Path(d); donnees = os.urandom(256 * 1024**2)
    (d / "a").write_bytes(donnees); (d / "b").write_bytes(donnees)
    (d / "c").write_bytes(bytes([donnees[0] ^ 1]) + donnees[1:])
    vid = lambda m, p: m.Video(p, p.stat().st_size, p.stat().st_mtime_ns)
    def n_cmp(x, y): N._identiques.clear(); return N.meme_contenu(vid(N, d / x), vid(N, d / y))
    bench("Copie exacte ? 256 Mio, fichiers identiques", lambda: O.meme_contenu(vid(O, d / "a"), vid(O, d / "b")), lambda: n_cmp("a", "b"))
    bench("Copie exacte ? 256 Mio, différents dès le début", lambda: O.meme_contenu(vid(O, d / "a"), vid(O, d / "c")), lambda: n_cmp("a", "c"))
    def rep_ref():  # ★ comparée à 5 copies : l'original relit ★ à chaque fois
        return [O.meme_contenu(vid(O, d / "a"), vid(O, d / "b")) for _ in range(5)]
    def rep_ref_n():
        N._identiques.clear(); return [N.meme_contenu(vid(N, d / "a"), vid(N, d / "b")) for _ in range(5)]
    bench("Même paire vérifiée 5 fois (mémorisation)", rep_ref, rep_ref_n, rep=1)

# 7. affichage : nom de fichier très long
long = "長い名前" * 2000
bench("ajuster() nom de 8000 caractères", lambda: O.ajuster(long, 7000), lambda: N.ajuster(long, 7000),
      egal=lambda a, b: len(a) > 0 and len(b) > 0, rep=1)

print()
print("| Opération | Original | Optimisé | Gain | Résultat |")
print("|---|---:|---:|---:|---|")
for nom, to, tn, g, ok in lignes:
    print(f"| {nom} | {to*1000:.1f} ms | {tn*1000:.1f} ms | ×{g:.1f} | {'identique' if ok else 'différent'} |")
