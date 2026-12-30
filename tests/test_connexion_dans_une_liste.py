# -*- coding: utf-8 -*-
"""API-15 : un objet Qt placé dans une liste se recharge avec les connexions
qu'il porte. « root[0] » n'est rangé qu'une fois lu : les $ref de ses propres
connexions attendent la fin du document. PySide6 : seule API dont les
connexions s'écrivent d'elles-mêmes."""
import os
import subprocess
import sys

import pytest

ICI = os.path.dirname(os.path.abspath(__file__))


class Simple:
    pass


@pytest.mark.parametrize("dotdict", [False, True])
def test_ref_en_avant(tmp_path, dotdict):
    # les marqueurs restent des dicts ordinaires, remplacés partout
    import serializejson
    nom = "%s.Simple" % __name__
    options = {"authorized_classes": [Simple], "dotdict": dotdict}
    a, b = serializejson.loads(
        '[{"__class__": "%s", "__dict__": {"$ref": "root[1]"}}, {"y": 5}]' % nom,
        **options)
    assert a.__dict__ == {"y": 5}
    a, b = serializejson.loads('[{"c": {"$ref": "root[1]"}}, {"y": 5}]', **options)
    assert a["c"] is b

    a, b = Simple(), Simple()
    a.x = 1
    b.__dict__ = a.__dict__
    chemin = str(tmp_path / "a.json")
    serializejson.dump([{"e": a}, {"c": b, "p": ["x" * 50]}], chemin,
                       index="sidecar", index_threshold=1)
    serializejson.wait_writes()
    lu = serializejson.load(chemin, path="root[1]", **options)["c"]
    assert lu.__dict__ == {"x": 1}


def test_connexion_dans_une_liste():
    env = dict(os.environ, QT_API="pyside6", QT_QPA_PLATFORM="offscreen")
    if subprocess.run([sys.executable, "-c", "import qtpy6, PySide6.QtWidgets"],
                      capture_output=True, env=env).returncode:
        pytest.skip("PySide6 ou qtpy6 absent")
    r = subprocess.run([sys.executable, os.path.abspath(__file__)],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip().endswith("fini")


if __name__ == "__main__":
    sys.path.insert(0, ICI)
    import tempfile

    import conftest  # noqa: F401
    import serializejson
    from serializejson.plugins import serializejson_PyQt5_PySide2 as greffon

    QtCore = greffon.QtCore
    app = QtCore.QCoreApplication([])

    class Objet(QtCore.QObject):
        change = QtCore.Signal(int)

        def __init__(self):
            super().__init__()
            self.vus = []

        def un(self, x):
            self.vus.append(("un", x))

        def deux(self, x):
            self.vus.append(("deux", x))

    def neuf():
        o = Objet()
        o.change.connect(o.deux)
        o.change.connect(o.un)
        return o

    def verifie(o):
        o.change.emit(7)
        assert o.vus == [("deux", 7), ("un", 7)], o.vus

    options = {"authorized_classes": [Objet]}
    verifie(serializejson.loads(serializejson.dumps([neuf()]), dotdict=True,
                                **options)[0])
    for rehydrate in (True, False):
        a, b = serializejson.loads(serializejson.dumps([neuf(), neuf()]),
                                   rehydrate=rehydrate, **options)
        verifie(a)
        verifie(b)
        o = serializejson.loads(serializejson.dumps([0, {"b": [neuf()]}]),
                                rehydrate=rehydrate, **options)[1]["b"][0]
        verifie(o)

    with tempfile.TemporaryDirectory() as dossier:
        chemin = os.path.join(dossier, "liste.json")
        serializejson.dump([neuf(), neuf()], chemin)
        serializejson.wait_writes()
        lus = list(serializejson.load(chemin, iterator=True, **options))
        assert len(lus) == 2
        for o in lus:
            verifie(o)

        # lecture par l'index d'une tranche dont les cibles sont ailleurs
        a = Objet()
        externe = greffon.Connection(a, "change", "", a, "un")
        serializejson.dump([{"e": a}, {"c": externe, "p": ["x" * 50]}], chemin,
                           index="sidecar", index_threshold=1)
        serializejson.wait_writes()
        c = serializejson.load(chemin, path="root[1]",
                               authorized_classes=[Objet, "Connection"])["c"]
        c.signal.emit(3)
        assert c.slot.__self__.vus == [("un", 3)], c.slot.__self__.vus

    # le contrôle des types [SEC-7] vaut aussi pour une connexion différée
    faux = ('[{"__class__": "Connection", "signal": {"$ref": "root[1]"},'
            ' "slot": {"$ref": "root[1]"}}, [1]]')
    try:
        serializejson.loads(faux, **options)
    except TypeError as erreur:
        assert "signal must be a Qt signal" in str(erreur), erreur
    else:
        raise AssertionError("faux signal accepté")
    # un dict de l'utilisateur qui ressemble à un $ref n'en est pas un
    for faux in (
            '{"a": {"__class__": "Connection", "slot": 1,'
            ' "signal": {"__class__": "dict", "$ref": "x"}}}',
            '[{"__class__": "Connection", "signal": {"$ref": "root[1]"},'
            ' "slot": {"$ref": "root[1]"}}, {"__class__": "dict", "$ref": "x"}]'):
        try:
            serializejson.loads(faux, **options)
        except TypeError as erreur:
            assert "signal must be a Qt signal" in str(erreur), erreur
        else:
            raise AssertionError("dict pris pour un $ref : " + faux)
    print("fini")
