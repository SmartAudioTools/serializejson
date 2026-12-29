"""Non-régression du greffon json Qt (W10, 29/12/2026).

API-10 : un QBrush s'écrivait sans son état ({"__init__": []}, relu en NoBrush
noir) et un QPen à brush non plein écrivait ce brush vide. API-12 (partie Qt) :
QBitmap, QIcon.__eq__, image_conversion.

Chaque cas tourne dans un SOUS-PROCESSUS en QT_QPA_PLATFORM=offscreen (motif de
test_pyside6_application.py) : un QApplication créé dans le processus pytest
avorte celui-ci sans affichage.
"""

import os
import subprocess
import sys

import pytest

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAS = ["qbrush", "qpen_brush", "qpen_plein", "qbitmap", "qicon", "image_conversion"]


@pytest.mark.skipif(
    subprocess.run([sys.executable, "-c", "import PySide6, qtpy6"],
                   capture_output=True).returncode != 0,
    reason="PySide6 ou qtpy6 absent",
)
@pytest.mark.parametrize("cas", CAS)
def test_greffon_qt(cas):
    env = dict(os.environ, QT_API="pyside6", QT_QPA_PLATFORM="offscreen")
    env["XDG_CONFIG_HOME"] = os.path.join(env.get("TMPDIR", "/tmp"), "qtcfg")
    r = subprocess.run([sys.executable, os.path.abspath(__file__), cas],
                       cwd=RACINE, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip().endswith("OK"), r.stdout + r.stderr


# --- cas, exécutés dans le sous-processus -------------------------------------

def _charge():
    global serializejson, greffon, QtCore, QtGui, AUTORISEES
    sys.path.insert(0, os.path.join(RACINE, "tests"))
    import conftest  # noqa: F401  (module compilé chargé par chemin)
    import serializejson
    from serializejson.plugins import serializejson_PyQt5_PySide2 as greffon
    QtCore, QtGui = greffon.QtCore, greffon.QtGui
    AUTORISEES = ["QtGui.QBrush", "QtGui.QPen", "QtGui.QColor"]


def _aller_retour(objet):
    return serializejson.loads(serializejson.dumps(objet), authorized_classes=AUTORISEES)


def cas_qbrush():
    for style in ["SolidPattern", "Dense3Pattern", "CrossPattern", "NoBrush"]:
        _qbrush(style)


def _qbrush(style):
    brosse = QtGui.QBrush(QtGui.QColor(4, 5, 6), getattr(QtCore.Qt, style))
    relu = _aller_retour(brosse)
    assert relu.style() == brosse.style()
    assert relu.color() == brosse.color()
    assert relu == brosse


def cas_qpen_brush():
    # setColor remplace le brush par un brush plein : la couleur ne doit pas
    # s'appliquer après le brush à la relecture
    stylo = QtGui.QPen(QtGui.QBrush(QtGui.QColor(1, 2, 3), QtCore.Qt.CrossPattern), 3)
    relu = _aller_retour(stylo)
    assert relu.brush().style() == QtCore.Qt.CrossPattern
    assert relu.color() == QtGui.QColor(1, 2, 3)
    assert relu == stylo


def cas_qpen_plein():
    # format inchangé pour le cas courant : couleur seule, pas de brush écrit
    stylo = QtGui.QPen(QtGui.QColor(7, 8, 9), 2)
    texte = serializejson.dumps(stylo)
    assert '"brush"' not in texte and '"color"' in texte
    assert _aller_retour(stylo) == stylo


# --- API-12, partie greffon Qt ----------------------------------------------


def _application():
    QtWidgets = greffon.QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def cas_qbitmap():
    application = _application()  # noqa: F841
    # écrivait "QtGui.QBitmap.fromData" (non autorisé, et fromData n'accepte
    # pas un PBM) : illisible
    bitmap = QtGui.QBitmap(5, 3)
    bitmap.clear()
    relu = serializejson.loads(serializejson.dumps(bitmap))
    assert isinstance(relu, QtGui.QBitmap)
    assert relu.size() == bitmap.size()
    assert relu.toImage() == bitmap.toImage()


def _icone(couleur):
    icone = QtGui.QIcon()
    for cote in (16, 32):
        pixmap = QtGui.QPixmap(cote, cote)
        pixmap.fill(QtGui.QColor(*couleur))
        icone.addPixmap(pixmap)
    return icone


def cas_qicon():
    application = _application()  # noqa: F841
    # __eq__ rendait False dès qu'une taille était disponible, même pour
    # l'icône elle-même
    icone = _icone((1, 2, 3))
    assert icone == icone
    assert icone == QtGui.QIcon(icone)
    assert icone == _icone((1, 2, 3))
    assert icone != _icone((9, 2, 3))
    assert QtGui.QIcon() == QtGui.QIcon()


def cas_image_conversion():
    # image_conversion importait « from QtGui import … », des noms que seul le
    # greffon pose dans sys.modules
    import importlib

    for nom in ("QtCore", "QtGui", "QtWidgets",
                "serializejson._smartframework.image.image_conversion"):
        sys.modules.pop(nom, None)
    module = importlib.import_module("serializejson._smartframework.image.image_conversion")
    assert module.QImage is QtGui.QImage


if __name__ == "__main__":
    _charge()
    globals()["cas_" + sys.argv[1]]()
    print("OK")
