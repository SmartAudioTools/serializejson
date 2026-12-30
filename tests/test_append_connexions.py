# -*- coding: utf-8 -*-
"""API-16 : les $ref composés par la voie python (cibles des connexions Qt,
Reference en argument de construction) portent le rang du maillon écrit par append, comme ceux du C."""
import os
import subprocess
import sys

import pytest

ICI = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.parametrize("api, paquet", [("pyside6", "PySide6"), ("pyqt6", "PyQt6")])
def test_append_objets_connectes(api, paquet):
    env = dict(os.environ, QT_API=api, QT_QPA_PLATFORM="offscreen")
    if subprocess.run([sys.executable, "-c", "import qtpy6, %s.QtWidgets" % paquet],
                      capture_output=True, env=env).returncode:
        pytest.skip(paquet + " ou qtpy6 absent")
    r = subprocess.run([sys.executable, os.path.abspath(__file__)],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip().endswith("fini")


class Cible:
    pass


class Lien:
    # argument de construction Reference : écrit sur une ligne, donc par la
    # voie python, comme le signal et le slot d'une Connection
    def __init__(self, cible):
        self.cible = cible

    def __reduce__(self):
        import serializejson
        return Lien, (serializejson.Reference(self.cible),)


def _porteur():
    c = Cible()
    c.x = 1
    return {"cible": c, "lien": Lien(c)}


def _verifie(p):
    assert p["cible"].x == 1
    assert p["lien"].cible is p["cible"]


@pytest.mark.parametrize("existant", ["", "[]", "[\n\t0\n]"])
@pytest.mark.parametrize("indent", ["\t", None])
def test_append_reference(tmp_path, existant, indent):
    import serializejson
    chemin = str(tmp_path / "a.json")
    if existant:
        with open(chemin, "w") as f:
            f.write(existant)
    for _ in range(3):
        serializejson.append(_porteur(), chemin, indent=indent)
    serializejson.wait_writes()
    lus = serializejson.load(chemin, authorized_classes=[Cible, Lien])
    lus = [p for p in lus if p != 0]
    assert len(lus) == 3
    for p in lus:
        _verifie(p)


def test_dump_apres_append(tmp_path):
    # la racine du maillon ne déborde pas sur le dump suivant du même encodeur
    import serializejson
    e = serializejson.Encoder()
    for _ in range(2):
        e.append(_porteur(), str(tmp_path / "a.json"))
    _verifie(serializejson.loads(e.dumps(_porteur()),
                                 authorized_classes=[Cible, Lien]))


@pytest.mark.parametrize("ouvre", [False, True])
def test_append_change_de_fichier(tmp_path, ouvre):
    # la première liste est terminée quand l'encodeur passe à une autre, au
    # lieu de rester « [\n\t » ; un chemin égal est le même fichier
    import serializejson
    chemins = [str(tmp_path / nom) for nom in ("a.json", "b.json")]
    cibles = [open(c, "w+b") for c in chemins] if ouvre else chemins
    e = serializejson.Encoder()
    for i in range(6):
        cible = cibles[i // 2 % 2]
        e.append(_porteur(), cible if ouvre else "".join(list(cible)))
    if ouvre:
        assert not cibles[1].closed
    e.close()
    serializejson.wait_writes()
    for chemin, combien in zip(chemins, (4, 2)):
        lus = serializejson.load(chemin, authorized_classes=[Cible, Lien])
        assert len(lus) == combien
        for p in lus:
            _verifie(p)


@pytest.mark.parametrize("meme", [False, True])
def test_append_fichier_remplace(tmp_path, meme):
    # liste refermée puis fichier déplacé : le rang repart de zéro
    import serializejson
    p = str(tmp_path / "a.json")
    e = serializejson.Encoder()
    for i in range(3):
        e.append(i, p if meme else "".join(list(p)), close=True)
    serializejson.wait_writes()
    os.rename(p, p + ".1")
    d = {}
    e.append([d, d], p if meme else "".join(list(p)), close=True)
    serializejson.wait_writes()
    lu = serializejson.load(p)
    assert lu == [[{}, {}]] and lu[0][0] is lu[0][1]


@pytest.mark.filterwarnings("ignore::ResourceWarning")
def test_append_quitte_un_flux_sans_index(tmp_path):
    import io
    import serializejson
    p, flux = str(tmp_path / "a.json"), io.BytesIO()
    e = serializejson.Encoder(index="sidecar")
    e.append(1, flux)
    e.append(2, p)
    e.close()
    serializejson.wait_writes()
    assert serializejson.load(p) == [2]
    assert serializejson.loads(flux.getvalue()) == [1]


def test_append_chemin_relatif(tmp_path, monkeypatch):
    import serializejson
    e = serializejson.Encoder()
    for i, nom in enumerate(("a", "b")):
        (tmp_path / nom).mkdir()
        monkeypatch.chdir(tmp_path / nom)
        e.append(i, "".join(["x", ".json"]))
    e.close()
    serializejson.wait_writes()
    assert serializejson.load(str(tmp_path / "a/x.json")) == [0]
    assert serializejson.load(str(tmp_path / "b/x.json")) == [1]


if __name__ == "__main__":
    sys.path.insert(0, ICI)
    import tempfile

    import conftest  # noqa: F401
    import serializejson
    from serializejson.plugins import serializejson_PyQt5_PySide2 as greffon

    QtCore = greffon.QtCore
    app = QtCore.QCoreApplication([])
    Signal = getattr(QtCore, "Signal", None) or QtCore.pyqtSignal

    class Objet(QtCore.QObject):
        change = Signal(int)

        def __init__(self):
            super().__init__()
            self.vus = []

        def un(self, x):
            self.vus.append(x)

    def neuf():
        o = Objet()
        # PyQt n'énumère pas ses connexions : portée par un attribut
        o.lien = greffon.Connection(o, "change", "", o, "un")
        return o

    with tempfile.TemporaryDirectory() as dossier:
        for debut in ([], [neuf()], [0, neuf()]):
            chemin = os.path.join(dossier, "%d.json" % len(debut))
            if debut:
                serializejson.dump(debut, chemin)
                serializejson.wait_writes()
            for _ in range(2):
                serializejson.append(neuf(), chemin)
            serializejson.wait_writes()
            lus = serializejson.load(chemin, authorized_classes=[Objet, "Connection"])
            lus = [o for o in lus if o != 0]
            assert len(lus) == 2 + bool(debut)
            for o in lus:
                o.change.emit(3)
                assert o.vus == [3], o.vus
                assert o.lien.slot.__self__ is o
    print("fini")
