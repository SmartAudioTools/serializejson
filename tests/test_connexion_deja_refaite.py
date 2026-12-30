# -*- coding: utf-8 -*-
"""API-14 : une connexion écrite dans le document et déjà refaite par le
__init__ de l'objet rechargé n'arrête pas le chargement et n'est pas doublée ;
une connexion impossible lève toujours. Un sous-processus par API Qt : le
greffon se lie à une seule au premier import."""
import os
import subprocess
import sys

import pytest

ICI = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.parametrize("api", ["PySide6", "PyQt6"])
def test_connexion_deja_refaite(api):
    env = dict(os.environ, QT_API=api.lower(), QT_QPA_PLATFORM="offscreen")
    if subprocess.run([sys.executable, "-c", "import qtpy6, %s.QtWidgets" % api],
                      capture_output=True, env=env).returncode:
        pytest.skip(api + " ou qtpy6 absent")
    r = subprocess.run([sys.executable, os.path.abspath(__file__), api],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip().endswith("fini")


if __name__ == "__main__":
    sys.path.insert(0, ICI)
    import conftest  # noqa: F401
    import serializejson
    from serializejson.plugins import serializejson_PyQt5_PySide2 as greffon

    QtCore = greffon.QtCore
    assert greffon.API == sys.argv[1], greffon.API
    Signal = getattr(QtCore, "pyqtSignal", None) or QtCore.Signal
    Slot = getattr(QtCore, "pyqtSlot", None) or QtCore.Slot
    app = QtCore.QCoreApplication([])

    class Emetteur(QtCore.QObject):
        change = Signal(int)
        relais = Signal(int)
        vide = Signal()
        refaire = True

        def __init__(self):
            super().__init__()
            self.vus = []
            if self.refaire:
                self.change.connect(self.simple)
                self.change.connect(self.decore)
                self.change.connect(self.relais)
            self.relais.connect(self.relaye)

        def simple(self, x):
            self.vus.append("simple")

        @Slot(int)
        def decore(self, x):
            self.vus.append("decore")

        def relaye(self, x):
            self.vus.append("relaye")

    def recharge(signal, *slots):
        e = Emetteur()
        doc = serializejson.dumps(
            {"e": e, "f": [greffon.Connection(e, signal, "", e, s) for s in slots]})
        # PySide6 y ajoute celles qu'il retrouve seul, donc d'autres doublons
        assert doc.count('"Connection"') >= len(slots), doc
        return serializejson.loads(doc, authorized_classes=[Emetteur])["e"]

    for refaire in (True, False):
        Emetteur.refaire = refaire
        e = recharge("change", "simple", "decore", "relais")
        e.vus = []
        e.change.emit(1)
        # une fois chacun, dans l'ordre de connexion
        assert e.vus == ["simple", "decore", "relaye"], (refaire, e.vus)

    try:
        recharge("vide", "relais")  # signal sans argument vers signal(int)
    except Exception as erreur:
        assert "connect" in str(erreur), erreur
    else:
        raise AssertionError("connexion impossible passée sous silence")
    print("fini")
