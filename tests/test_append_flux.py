"""Append dans un flux donné par l'appelant (API-27), et ce que le code python
d'un élément en cours d'écriture peut faire au fichier (DAT-27)."""
import io
import os
import subprocess
import sys

import pytest

import conftest  # noqa: F401
import serializejson


class Rate:
    def __reduce__(self):
        raise RuntimeError("x")


class Appelle:
    """Écrit comme un dict vide, après avoir appelé `f` (une seule fois :
    une classe encore inconnue voit son __reduce__ appelé deux fois)."""

    def __init__(self, f):
        self.f = f

    def __reduce__(self):
        f, self.f = self.f, None
        if f is not None:
            f()
        return (dict, ())


@pytest.mark.parametrize("mode", ["ab", "a+b", "wb", "w+b", "r+b"])
@pytest.mark.parametrize("avant", [None, b"[]", b"[1,2]", b"[\n\t1\n]"])
@pytest.mark.parametrize("rang_erreur", [None, 0, 1, 2])
def test_append_par_mode(tmp_path, mode, avant, rang_erreur):
    # un flux en écriture seule ne se relit pas : réparer après un élément en
    # erreur, ou ouvrir la liste existante, relit le fichier par son chemin
    path = tmp_path / "a.json"
    if avant is not None or mode == "r+b":
        path.write_bytes(avant or b"[]")
    attendu = serializejson.loads(avant) if avant and mode[0] != "w" else []
    with open(path, mode) as flux:
        encodeur = serializejson.Encoder(flux)
        for i in range(3):
            if i == rang_erreur:
                with pytest.raises(RuntimeError, match="^x$"):
                    encodeur.append([Rate()])
            encodeur.append({"a": i})
            attendu.append({"a": i})
        encodeur.close()
    assert serializejson.load(str(path)) == attendu


@pytest.mark.parametrize("autre", [False, True], ids=["meme", "autre"])
def test_ecrire_dans_le_flux_de_l_append(tmp_path, autre):
    path = str(tmp_path / "a.json")
    encodeur = serializejson.Encoder(path)
    encodeur.append([1])
    second = serializejson.Encoder() if autre else encodeur
    intrus = Appelle(lambda: second([7], fp=encodeur.fp))
    with pytest.raises(RuntimeError, match="still"):
        encodeur.append(["x" * 100000, intrus, 2])
    encodeur.append(3)      # l'élément refusé est retiré, la liste continue
    encodeur.close()
    assert serializejson.load(path) == [[1], 3]


def test_ecrire_ailleurs_pendant_l_append(tmp_path):
    path = str(tmp_path / "a.json")
    encodeur = serializejson.Encoder(path)
    ailleurs = io.BytesIO()
    textes = []

    def ecrit():
        encodeur([7], fp=ailleurs)
        textes.append(encodeur.dumps([8]))

    encodeur.append(["x" * 100000, Appelle(ecrit), 2])
    encodeur.append(3)
    encodeur.close()
    assert serializejson.load(path) == [["x" * 100000, {}, 2], 3]
    assert serializejson.loads(ailleurs.getvalue()) == [7]
    assert serializejson.loads(textes[0]) == [8]


ENFANT = r"""
import os, sys
sys.path[:0] = sys.argv[1:3]
import conftest, serializejson as sj

path, voie, taille = sys.argv[3], sys.argv[4], int(sys.argv[5])
parent, statuts = os.getpid(), []

class Fourche:
    def __reduce__(self):
        if statuts or os.getpid() != parent:
            return (dict, ())
        pid = os.fork()
        if pid:
            statuts.append(os.waitpid(pid, 0)[1])
        return (dict, ())

valeur = ["x" * taille, Fourche(), 2, b"z" * taille, "y" * taille]
code = 0
try:
    if voie == "append":
        e = sj.Encoder(path)
        e.append([1])
        e.append(valeur)
    else:
        sj.dump(["avant"], path)
        sj.dump(valeur, path)
except RuntimeError as err:
    code = 7 if "fork" in str(err) else 8
if os.getpid() != parent:
    sys.stdout.flush()
    os._exit(code)
if voie == "append":
    e.append(3)
    e.close()
    attendu = [[1], ["x" * taille, {}, 2, b"z" * taille, "y" * taille], 3]
else:
    attendu = ["x" * taille, {}, 2, b"z" * taille, "y" * taille]
assert sj.load(path) == attendu
assert code == 0
assert [os.waitstatus_to_exitcode(s) for s in statuts] == [7], statuts
assert not [n for n in os.listdir(os.path.dirname(path)) if "sj-tmp" in n]
"""


@pytest.mark.skipif(not hasattr(os, "fork"), reason="os.fork absent")
@pytest.mark.parametrize("voie", ["append", "dump"])
@pytest.mark.parametrize("taille", [10, 100000, 3000000])
def test_fork_pendant_l_ecriture(tmp_path, voie, taille):
    # l'enfant sort par une erreur, sans toucher au fichier du parent
    ici = os.path.dirname(os.path.abspath(__file__))
    fini = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", ENFANT, ici,
         os.path.dirname(ici), str(tmp_path / "a.json"), voie, str(taille)],
        capture_output=True, text=True, timeout=60)
    assert fini.returncode == 0, fini.stderr[-2000:]


def test_verrous_de_chemin_rendus(tmp_path):
    for n in range(3):
        serializejson.dump([n], str(tmp_path / ("%d.json" % n)))
    serializejson.rapidjson.wait_writes()
    assert not serializejson._verrous_chemins


@pytest.mark.parametrize("indent", [None, "\t"])
def test_ecrire_dans_le_bytesio_de_l_append(indent):
    flux = io.BytesIO(b"[1]")
    intrus = Appelle(lambda: serializejson.dump(5, flux))
    encodeur = serializejson.Encoder(flux, indent=indent)
    with pytest.raises(RuntimeError, match="still"):
        encodeur.append(["x" * 100000, intrus])
    encodeur.append(2)
    assert serializejson.loads(flux.getvalue()) == [1, 2]


def test_flux_ouvert_par_descripteur(tmp_path):
    # sans chemin pour relire : l'erreur ne ferme pas le fichier de l'appelant
    path = tmp_path / "a.json"
    path.write_bytes(b"[1]")
    with os.fdopen(os.open(path, os.O_WRONLY), "wb") as fp:
        with pytest.raises(io.UnsupportedOperation):
            serializejson.append(2, fp, indent=None)
        os.fstat(fp.fileno())
    assert path.read_bytes() == b"[1]"
