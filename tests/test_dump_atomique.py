# -*- coding: utf-8 -*-
"""Dump vers un chemin : l'original n'est remplacé qu'une fois le document
entier écrit (DAT-11, TODO - Corruption de donnees.txt).

Le document part dans un voisin « .<nom>.<pid>.<n>.sj-tmp » du même dossier,
que le fil d'écriture renomme sur la cible (après fdatasync si durable=True).
Un fichier qui n'est pas ordinaire (FIFO, périphérique, /dev/...) s'écrit
directement, comme avant.
"""
import os
import stat
import threading

import pytest

import serializejson
from serializejson import _encryption


class Casse:
    """Objet dont la sérialisation lève une erreur."""

    def __getstate__(self):
        raise ValueError("refus volontaire")


def _ecrit(chemin, texte):
    with open(chemin, "w") as f:
        f.write(texte)


def _lit(chemin):
    with open(chemin) as f:
        return f.read()


def _voisins(dossier):
    return [n for n in os.listdir(dossier) if n.endswith(".sj-tmp")]


ORIGINAL = '{"garde": [1, 2, 3]}'


@pytest.mark.parametrize("mode", ["fast_release", "blocking"])
def test_erreur_de_serialisation_garde_l_original(tmp_path, mode):
    p = str(tmp_path / "doc.json")
    _ecrit(p, ORIGINAL)
    with pytest.raises(ValueError, match="refus volontaire"):
        serializejson.dump([1, "deux", Casse()], p, disk_write_mode=mode)
    serializejson.wait_writes()
    assert _lit(p) == ORIGINAL
    assert _voisins(tmp_path) == []


def test_erreur_de_serialisation_grand_document(tmp_path):
    # assez de blocs pour que le fil d'écriture ait déjà écrit avant l'erreur
    p = str(tmp_path / "doc.json")
    _ecrit(p, ORIGINAL)
    grand = ["x" * 1000 for _ in range(5000)] + [Casse()]
    with pytest.raises(ValueError):
        serializejson.dump(grand, p)
    serializejson.wait_writes()
    assert _lit(p) == ORIGINAL
    assert _voisins(tmp_path) == []


@pytest.mark.parametrize("mode", ["fast_release", "blocking"])
def test_erreur_de_chiffrement_garde_l_original(tmp_path, monkeypatch, mode):
    p = str(tmp_path / "doc.age")
    _ecrit(p, ORIGINAL)

    def refuse(*a, **k):
        raise RuntimeError("chiffrement refusé")

    monkeypatch.setattr(_encryption, "encrypt", refuse)
    enc = serializejson.Encoder(encryption_key="cle", disk_write_mode=mode)
    with pytest.raises(RuntimeError, match="chiffrement refusé"):
        # bloquant : levée par dump ; différé : par l'attente
        enc.dump([1, 2], p)
        serializejson.wait_writes()
    assert _lit(p) == ORIGINAL
    assert _voisins(tmp_path) == []


def test_dump_chiffre_remplace(tmp_path):
    p = str(tmp_path / "doc.age")
    _ecrit(p, ORIGINAL)
    serializejson.dump({"a": 1}, p, encryption_key="cle")
    assert serializejson.load(p, encryption_key="cle") == {"a": 1}
    assert _voisins(tmp_path) == []


@pytest.mark.parametrize("tour", range(5))
def test_deux_dumps_en_vol_vers_le_meme_chemin(tmp_path, tour):
    # le dernier dump l'emporte, index sidecar compris
    p = str(tmp_path / "doc.json")
    gros = {"k%d" % i: list(range(50)) for i in range(400)}
    enc = serializejson.Encoder(index="sidecar", index_threshold=10)
    enc.dump(gros, p)
    dernier = {"dernier": True, "l": list(range(200))}
    enc.dump(dernier, p)
    assert serializejson.load(p) == dernier
    assert _voisins(tmp_path) == []
    # l'index du dernier dump, sous le nom FINAL, et c'est bien le sien
    # l'index : ni sa présence ni le dump qu'il décrit ne sont garantis quand
    # deux dumps vers ce chemin sont en vol (rangements non ordonnés : DAT-18)


def test_dumps_concurrents_depuis_plusieurs_fils(tmp_path):
    p = str(tmp_path / "doc.json")
    erreurs = []

    def ecrit(n):
        try:
            for i in range(20):
                serializejson.dump({"fil": n, "i": i, "l": list(range(200))}, p)
        except BaseException as e:  # pragma: no cover - relevé
            erreurs.append(e)

    fils = [threading.Thread(target=ecrit, args=(n,)) for n in range(4)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert erreurs == []
    relu = serializejson.load(p)
    assert relu["i"] == 19 and relu["l"] == list(range(200))
    assert _voisins(tmp_path) == []


def test_fifo_reste_une_fifo(tmp_path):
    p = str(tmp_path / "tube")
    os.mkfifo(p)
    lu = []
    lecteur = threading.Thread(target=lambda: lu.append(_lit(p)))
    lecteur.start()
    serializejson.dump([1, 2, 3], p, disk_write_mode="blocking")
    lecteur.join(10)
    assert serializejson.loads(lu[0]) == [1, 2, 3]
    assert stat.S_ISFIFO(os.stat(p).st_mode)
    assert _voisins(tmp_path) == []


def test_dev_null():
    avant = os.stat(os.devnull)
    serializejson.dump([1, 2, 3], os.devnull)
    serializejson.wait_writes()
    apres = os.stat(os.devnull)
    assert stat.S_ISCHR(apres.st_mode) and apres.st_rdev == avant.st_rdev


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                    reason="root écrit partout")
def test_dossier_en_lecture_seule(tmp_path):
    d = tmp_path / "ro"
    d.mkdir()
    p = str(d / "doc.json")
    _ecrit(p, ORIGINAL)
    os.chmod(d, 0o555)
    try:
        # pas de voisin possible : la cible inscriptible s'écrit en place
        serializejson.dump([1], p)
        assert serializejson.load(p) == [1]
        assert _voisins(d) == []
    finally:
        os.chmod(d, 0o755)


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                    reason="root écrit partout")
def test_fichier_en_lecture_seule(tmp_path):
    p = str(tmp_path / "doc.json")
    _ecrit(p, ORIGINAL)
    os.chmod(p, 0o444)
    with pytest.raises(PermissionError):
        serializejson.dump([1], p)
    serializejson.wait_writes()
    assert _lit(p) == ORIGINAL
    assert _voisins(tmp_path) == []


def test_nom_de_250_caracteres(tmp_path):
    p = str(tmp_path / ("n" * 245 + ".json"))
    _ecrit(p, ORIGINAL)
    serializejson.dump([1, 2], p)
    assert serializejson.load(p) == [1, 2]
    assert _voisins(tmp_path) == []


def test_cible_dossier(tmp_path):
    d = tmp_path / "dossier"
    d.mkdir()
    with pytest.raises(IsADirectoryError):
        serializejson.dump([1], str(d))
    serializejson.wait_writes()
    assert d.is_dir()
    assert _voisins(tmp_path) == []


def test_mode_et_lien_symbolique_gardes(tmp_path):
    cible = tmp_path / "vrai.json"
    _ecrit(cible, ORIGINAL)
    os.chmod(cible, 0o640)
    lien = tmp_path / "lien.json"
    os.symlink(cible, lien)
    serializejson.dump({"neuf": 1}, str(lien))
    serializejson.wait_writes()
    assert os.path.islink(lien)
    assert serializejson.load(str(cible)) == {"neuf": 1}
    assert stat.S_IMODE(os.stat(cible).st_mode) == 0o640
    assert _voisins(tmp_path) == []


def test_dump_garde_le_fichier_ouvert_close_false(tmp_path):
    p = str(tmp_path / "doc.json")
    enc = serializejson.Encoder(p)
    enc.dump([1, 2], close=False)
    enc.close()
    assert serializejson.load(p) == [1, 2]
    assert _voisins(tmp_path) == []


@pytest.mark.parametrize("durable", [False, True])
@pytest.mark.parametrize("mode", ["fast_release", "blocking"])
def test_durable(tmp_path, durable, mode):
    # durable=True : fdatasync du voisin avant le renommage ; le document
    # final est le même dans les deux cas, sans voisin restant
    d = str(tmp_path)
    p = os.path.join(d, "doc.json")
    _ecrit(p, ORIGINAL)
    serializejson.dump({"a": [1, 2]}, p, durable=durable, disk_write_mode=mode)
    assert serializejson.load(p) == {"a": [1, 2]}
    assert _voisins(d) == []


@pytest.mark.parametrize("durable", [False, True])
def test_durable_chiffre_fsync(tmp_path, monkeypatch, durable):
    # voie chiffrée (renommage par python) : fdatasync (sinon os.fsync) seulement si durable
    appels = []
    nom = "fdatasync" if hasattr(os, "fdatasync") else "fsync"
    vrai = getattr(os, nom)
    monkeypatch.setattr(os, nom, lambda fd: (appels.append(fd), vrai(fd)))
    p = os.path.join(str(tmp_path), "doc.json")
    serializejson.dump({"a": 1}, p, encryption_key="cle", durable=durable,
                       disk_write_mode="blocking")
    assert serializejson.load(p, encryption_key="cle") == {"a": 1}
    assert bool(appels) is durable


def test_voisin_d_un_autre_processus_intouche(tmp_path):
    # le voisin d'un autre processus (vivant) n'est ni effacé ni renommé
    p = str(tmp_path / "doc.json")
    _ecrit(p, ORIGINAL)
    autre = str(tmp_path / ".doc.json.999999.0.sj-tmp")
    _ecrit(autre, "incomplet")
    serializejson.dump([1], p)
    assert serializejson.load(p) == [1]
    assert _lit(autre) == "incomplet"
    assert _voisins(tmp_path) == [os.path.basename(autre)]


@pytest.mark.parametrize("mode", ["fast_release", "blocking"])
def test_dumps_chiffres_concurrents(tmp_path, monkeypatch, mode):
    # deux fils chiffrent vers le même chemin, le premier retardé : aucun
    # n'efface le voisin de l'autre, la cible est entière, rien ne reste
    import time
    vrai = _encryption.encrypt
    lents = []

    def lent(*a, **k):
        if not lents:
            lents.append(1)
            time.sleep(0.3)
        return vrai(*a, **k)

    monkeypatch.setattr(_encryption, "encrypt", lent)
    p = str(tmp_path / "doc.age")
    erreurs = []

    def un(v):
        try:
            serializejson.dump([v], p, encryption_key="cle",
                               disk_write_mode=mode)
        except BaseException as e:
            erreurs.append(e)

    fils = [threading.Thread(target=un, args=(v,)) for v in (1, 2)]
    fils[0].start()
    time.sleep(0.05)
    fils[1].start()
    for f in fils:
        f.join()
    serializejson.wait_writes()
    assert erreurs == []
    assert serializejson.load(p, encryption_key="cle") == [2]
    assert _voisins(tmp_path) == []


def test_dev_fd_d_un_tube():
    # /dev/fd/N d'un tube : realpath rend /proc/PID/fd/pipe:[N], où aucun
    # voisin ne se crée — écrit en place, comme avant DAT-11
    r, w = os.pipe()
    lu = []
    lecteur = threading.Thread(
        target=lambda: lu.append(os.fdopen(r, "rb").read()))
    lecteur.start()
    try:
        serializejson.dump([1, 2], "/dev/fd/%d" % w,
                           disk_write_mode="blocking")
    finally:
        os.close(w)
        lecteur.join(10)
    assert serializejson.loads(lu[0]) == [1, 2]


def test_chemin_finissant_par_le_separateur(tmp_path):
    # realpath avalerait le « / » et écrirait doc.json : l'erreur d'avant
    p = str(tmp_path / "doc.json")
    with pytest.raises(OSError):
        serializejson.dump([1], p + os.sep, disk_write_mode="blocking")
    assert not os.path.exists(p)


def test_disque_plein_jette_le_voisin(tmp_path):
    # close() revide le tampon et relève ENOSPC : le voisin part quand même
    import errno
    cible = str(tmp_path / "doc.json")
    voisin = str(tmp_path / ".doc.json.1.1.sj-tmp")
    open(voisin, "wb").close()

    class Plein:
        def write(self, b):
            raise OSError(errno.ENOSPC, "plein")

        def close(self):
            raise OSError(errno.ENOSPC, "plein")

    with pytest.raises(OSError) as e:
        serializejson._ecrit_chiffre(b"[1]", "k", False, Plein(),
                                     (voisin, cible))
    assert e.value.errno == errno.ENOSPC
    assert not os.path.exists(voisin)


def test_clear_ferme_le_fp_d_un_dump_close_false(tmp_path):
    # le fp d'un dump(close=False) porte le nom du voisin : clear() le ferme
    p = str(tmp_path / "doc.json")
    enc = serializejson.Encoder(p)
    enc.dump([1], close=False)
    ancien = enc.fp
    serializejson._attend_ecritures()
    enc.clear(close=True)
    assert ancien.closed
