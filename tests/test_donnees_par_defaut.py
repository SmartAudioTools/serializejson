"""Données fausses avec les paramètres PAR DÉFAUT (DAT-*)."""

import os

import pytest

import serializejson

numpy = pytest.importorskip("numpy")


# --- [DAT-1] : le fichier porte le tableau tel qu'il était au dump ------------

@pytest.mark.parametrize("dtype", ["int64", "float64"])
def test_tableau_modifie_apres_dump(tmp_path, dtype):
    chemin = os.fspath(tmp_path / "a.json")
    a = numpy.arange(4_000_000).astype(dtype)
    attendu = a.copy()
    serializejson.dump(a, chemin)
    a[:] = 7  # dump vers un chemin est asynchrone : le fil n'a pas fini
    r = serializejson.load(chemin)
    assert numpy.array_equal(r, attendu)


# --- [DAT-2] : bytes différés (b64 >= 64) dans un set / frozenset -------------

@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("fabrique", [
    lambda b: frozenset({b}),
    lambda b: {b},
    lambda b: {(1, b)},
    lambda b: frozenset({b, b"court"}),
    lambda b: [{b}, frozenset({(b"autre" + b, 2)})],
])
@pytest.mark.parametrize("taille", [10, 200, 5000])
def test_set_de_bytes(fabrique, taille, rehydrate):
    obj = fabrique(bytes(range(256)) * (taille // 256) + b"x" * (taille % 256))
    r = serializejson.loads(serializejson.dumps(obj), rehydrate=rehydrate)
    assert r == obj


# --- [DAT-3] : plan de forme partagé par deux dicts à 4 niveaux d'écart -------

@pytest.mark.parametrize("ecart", [4, 8])
def test_plan_de_forme_imbrique(ecart):
    profond = {"q": 1, "r": 2}
    for i in range(ecart - 1):
        profond = {"n%d" % i: profond}
    obj = [{"a": 0, "b": 1}, {"a": profond, "b": 3}, {"a": 5, "b": 6}]
    assert serializejson.loads(serializejson.dumps(obj)) == obj
