# -*- coding: utf-8 -*-
"""Écritures encore en vol au moment d'un second dump, d'un fork ou d'un
abandon (DAT-17 à DAT-20, TODO - Corruption de donnees.txt)."""
import gc
import os
import stat
import subprocess
import sys
import threading
import time

import pytest

import serializejson
from serializejson import _encryption, indexation

POSIX = pytest.mark.skipif(not hasattr(os, "fork"), reason="posix seulement")


def test_index_du_dernier_dump(tmp_path):
    # DAT-18 : second dump lancé quand le premier est renommé mais que son
    # index, long à composer, reste à ranger
    gros = {"g%d" % j: ["x" * 60] * 4 + [j] for j in range(20000)}
    petit = {"k": list(range(300))}
    temoin = str(tmp_path / "temoin.json")
    serializejson.dump(petit, temoin, index_threshold=200)
    serializejson.wait_writes()
    attendu = indexation.lit(temoin)
    assert attendu
    ouverte = 0
    for i in range(10):
        p = str(tmp_path / ("doc%d.json" % i))
        serializejson.dump(gros, p, index_threshold=200)
        while not os.path.exists(p):
            pass
        ouverte += not os.path.exists(indexation.chemin_sidecar(p))
        serializejson.dump(petit, p, index_threshold=200)
        serializejson.wait_writes()
        assert indexation.lit(p) == attendu
    if not ouverte:
        pytest.skip("fenêtre jamais ouverte")


@POSIX
@pytest.mark.parametrize("vers_fp", [False, True])
def test_fork_append_ouvert(tmp_path, vers_fp):
    # DAT-19 : l'enfant sort par sys.exit (atexit, destructions) sans
    # attendre un fil qu'il n'a pas ni toucher à la liste du parent
    p = str(tmp_path / "liste.json")
    code = """
import os, sys
sys.path.insert(0, %r)
import conftest, serializejson
e = serializejson.Encoder(%s)
e.append([1, 2]); e.append("deux")
pid = os.fork()
if pid == 0:
    sys.exit(0)
assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
e.append(3)
e.close()
""" % (os.path.dirname(__file__), "open(%r, 'wb')" % p if vers_fp else repr(p))
    # un groupe à part : l'enfant bloqué part avec son parent
    proc = subprocess.Popen([sys.executable, "-c", code],
                            stderr=subprocess.PIPE, start_new_session=True)
    try:
        erreur = proc.communicate(timeout=20)[1]
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, 9)
        proc.communicate()
        pytest.fail("l'enfant attend le fil d'écriture du parent")
    assert proc.returncode == 0, erreur.decode()
    assert serializejson.load(p) == [[1, 2], "deux", 3]


@POSIX
def test_append_abandonne_ne_vide_pas_sa_file(tmp_path):
    # DAT-20 : fp fermé par l'appelant, descripteur repris par un autre
    # fichier alors que l'écrivain est retenu dans un write() : le reste de sa
    # file ne doit pas partir dans cet autre fichier
    fp = open(str(tmp_path / "liste.json"), "wb")
    e = serializejson.Encoder(fp, index=None)
    e.append(0)
    # la suite va dans un tube que personne ne lit encore : write() y bloque
    lit, bout = os.pipe()
    ecrit = fp.fileno()
    os.dup2(bout, ecrit)
    os.close(bout)
    e.append(["x" * 1000 + str(i) for i in range(5000)])
    time.sleep(0.2)              # l'écrivain est retenu : le tube est plein
    fp.close()
    q = str(tmp_path / "autre.txt")
    autre = open(q, "wb")
    if autre.fileno() != ecrit:
        autre.close()
        os.close(lit)
        pytest.skip("descripteur non repris")
    # un processus, pas un fil : l'abandon joint l'écrivain GIL tenu
    lecteur = subprocess.Popen(["sh", "-c", "sleep 1; cat > /dev/null"],
                               stdin=lit)
    os.close(lit)
    with pytest.warns(ResourceWarning):
        del e
        gc.collect()
    autre.close()
    assert lecteur.wait(20) == 0
    assert os.path.getsize(q) == 0


@pytest.mark.parametrize("mode", ["fast_release", "blocking"])
def test_chiffrement_en_echec_garde_l_index(tmp_path, monkeypatch, mode):
    # DAT-17 (1) : document en clair intact, son index aussi
    p = str(tmp_path / "doc.json")
    serializejson.dump({"k": list(range(300))}, p, index_threshold=200)
    serializejson.wait_writes()
    avant = indexation.lit(p)
    assert avant

    def refuse(*a, **k):
        raise ValueError("refus volontaire")

    with monkeypatch.context() as m:
        m.setattr(_encryption, "encrypt", refuse)
        with pytest.raises(ValueError, match="refus volontaire"):
            serializejson.dump([1], p, encryption_key="cle",
                               disk_write_mode=mode)
            serializejson._attend_chiffres()
    assert indexation.lit(p) == avant
    # réussi, le chiffrement retire l'index : il décrirait le clair
    serializejson.dump([1], p, encryption_key="cle", disk_write_mode=mode)
    serializejson._attend_chiffres()
    assert not os.path.exists(indexation.chemin_sidecar(p))


@POSIX
@pytest.mark.parametrize("cle", [None, "cle"])
def test_dossier_sticky_d_un_autre(tmp_path, monkeypatch, cle):
    # DAT-17 (2) : le noyau y refuse de renommer sur le fichier d'autrui,
    # l'écriture en place, elle, est permise. Autre utilisateur simulé.
    d = tmp_path / "commun"
    d.mkdir()
    os.chmod(d, 0o1777)
    p = str(d / "doc.json")
    with open(p, "w") as f:
        f.write('["un ancien document, plus long que le nouveau"]')
    os.chmod(p, 0o666)
    inode = os.stat(p).st_ino
    options = {} if cle is None else {"encryption_key": cle}
    with monkeypatch.context() as m:
        m.setattr(os, "geteuid", lambda: os.stat(p).st_uid + 1)
        serializejson.dump([1, 2], p, **options)
        serializejson._attend_ecritures()
    assert os.stat(p).st_ino == inode
    assert serializejson.load(p, **options) == [1, 2]
    # sans sticky, le renommage reste la règle
    os.chmod(d, 0o777)
    serializejson.dump([3], p, **options)
    serializejson._attend_ecritures()
    assert os.stat(p).st_ino != inode


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0,
                    reason="root écrit partout")
def test_chiffre_en_vol_sous_un_autre_nom(tmp_path, monkeypatch):
    # DAT-17 (3) : même fichier par un lien ; le dossier refuse le voisin,
    # les deux dumps écrivent donc en place, l'un après l'autre
    d = tmp_path / "fige"
    d.mkdir()
    p, lien = str(d / "doc.json"), str(tmp_path / "lien.json")
    with open(p, "w") as f:
        f.write("[]")
    os.symlink(p, lien)
    os.chmod(d, stat.S_IRUSR | stat.S_IXUSR)
    feu, attendus = threading.Event(), []
    en_forme, attend = serializejson._en_forme, serializejson._attend_chiffres

    def retenu(*a):
        feu.wait(20)
        return en_forme(*a)

    def note():
        attendus.append(1)
        feu.set()
        attend()

    try:
        with monkeypatch.context() as m:
            m.setattr(serializejson, "_en_forme", retenu)
            m.setattr(serializejson, "_attend_chiffres", note)
            serializejson.dump([1] * 1000, p, encryption_key="cle")
            serializejson.dump([2], lien, encryption_key="cle")
            assert attendus
    finally:
        feu.set()
        attend()
        os.chmod(d, stat.S_IRWXU)
    assert serializejson.load(p, encryption_key="cle") == [2]


@POSIX
@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0,
                    reason="root écrit partout")
@pytest.mark.parametrize("sticky", [True, False])
def test_deux_dumps_en_place(tmp_path, monkeypatch, sticky):
    # sans voisin ni index, rien ne disait qu'un dump en place était en vol :
    # le suivant tronquait le fichier sous lui
    d = tmp_path / "commun"
    d.mkdir()
    p = str(d / "doc.json")
    with open(p, "w") as f:
        f.write("[]")
    if sticky:
        os.chmod(d, 0o1777)
        monkeypatch.setattr(os, "geteuid", lambda: os.stat(p).st_uid + 1)
    else:
        os.chmod(d, 0o555)
    gros = ["x" * 1000 + str(i) for i in range(20000)]
    try:
        for _ in range(8):
            serializejson.dump(gros, p, index=None)
            serializejson.dump([2], p, index=None)
            serializejson._attend_ecritures()
            assert os.path.getsize(p) < 100
            assert serializejson.load(p) == [2]
    finally:
        os.chmod(d, 0o755)


def test_chiffre_nom_long(tmp_path):
    # le sidecar d'un nom de 255 octets n'est pas un nom valide
    p = str(tmp_path / ("a" * 250 + ".json"))
    serializejson.dump([1], p, encryption_key="cle")
    serializejson._attend_ecritures()
    assert serializejson.load(p, encryption_key="cle") == [1]


@POSIX
def test_chiffre_sidecar_par_un_lien(tmp_path):
    (tmp_path / "autre" / "sous").mkdir(parents=True)
    (tmp_path / "ici").mkdir()
    os.symlink(tmp_path / "autre" / "sous", tmp_path / "ici" / "lien")
    voisin = str(tmp_path / "ici" / "doc.json")
    cible = str(tmp_path / "ici" / "lien") + "/../doc.json"
    for p in (voisin, cible):
        serializejson.dump([[i] * 50 for i in range(200)], p, index_threshold=16)
    serializejson._attend_ecritures()
    assert os.path.exists(tmp_path / "autre" / ".doc.json")
    serializejson.dump([1], cible, encryption_key="cle")
    serializejson._attend_ecritures()
    assert os.path.exists(tmp_path / "ici" / ".doc.json")
    assert not os.path.exists(tmp_path / "autre" / ".doc.json")


@POSIX
def test_chiffre_index_irretirable(tmp_path, monkeypatch):
    d = tmp_path / "commun"
    d.mkdir()
    p = str(d / "doc.json")
    serializejson.dump([[i] * 50 for i in range(200)], p, index_threshold=16)
    serializejson._attend_ecritures()
    assert os.path.exists(indexation.chemin_sidecar(p))
    os.chmod(d, 0o1777)
    with open(p, "rb") as f:
        avant = f.read()
    with monkeypatch.context() as m:
        m.setattr(os, "geteuid", lambda: os.stat(p).st_uid + 1)
        with pytest.raises(PermissionError):
            serializejson.dump([1], p, encryption_key="cle")
    with open(p, "rb") as f:
        assert f.read() == avant


@pytest.mark.parametrize("index", ["comment", "sidecar"])
@pytest.mark.parametrize("voie", ["dump", "append"])
def test_dossier_courant_change_avant_le_rangement(tmp_path, monkeypatch, voie, index):
    # l'index d'un chemin relatif se range à côté de son document, jamais dans
    # le dossier devenu courant entre-temps, où un autre fichier porte son nom
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    autre = b / ".doc.json"
    autre.write_text("autre fichier")
    monkeypatch.chdir(a)
    e = serializejson.Encoder("doc.json", index=index, index_threshold=1)
    if voie == "dump":
        e.dump([["x" * 60] * 4 + [j] for j in range(100000)])
        monkeypatch.chdir(b)
    else:
        for j in range(50):
            e.append([j] * 5)
        monkeypatch.chdir(b)
        e.close()
    serializejson.wait_writes()
    assert autre.read_text() == "autre fichier"
    assert sorted(os.listdir(b)) == [".doc.json"]
    assert indexation.lit(str(a / "doc.json"))
    assert (a / ".doc.json").exists() == (index == "sidecar")
