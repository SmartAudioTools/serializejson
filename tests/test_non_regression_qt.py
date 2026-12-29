"""Non-régression du greffon json Qt (W10, 29/12/2026).

API-10 : un QBrush s'écrivait sans son état ({"__init__": []}, relu en NoBrush
noir) et un QPen à brush non plein écrivait ce brush vide.
"""

import pytest

pytest.importorskip("PySide6")

import serializejson  # noqa: E402
from serializejson.plugins import serializejson_PyQt5_PySide2 as greffon  # noqa: E402

pytestmark = pytest.mark.skipif(greffon.API is None, reason="aucune API Qt")

QtCore = greffon.QtCore
QtGui = greffon.QtGui
AUTORISEES = ["QtGui.QBrush", "QtGui.QPen", "QtGui.QColor"]


def _aller_retour(objet):
    return serializejson.loads(serializejson.dumps(objet), authorized_classes=AUTORISEES)


@pytest.mark.parametrize("style", ["SolidPattern", "Dense3Pattern", "CrossPattern", "NoBrush"])
def test_qbrush_garde_couleur_et_style(style):
    brosse = QtGui.QBrush(QtGui.QColor(4, 5, 6), getattr(QtCore.Qt, style))
    relu = _aller_retour(brosse)
    assert relu.style() == brosse.style()
    assert relu.color() == brosse.color()
    assert relu == brosse


def test_qpen_garde_le_style_de_son_brush():
    # setColor remplace le brush par un brush plein : la couleur ne doit pas
    # s'appliquer après le brush à la relecture
    stylo = QtGui.QPen(QtGui.QBrush(QtGui.QColor(1, 2, 3), QtCore.Qt.CrossPattern), 3)
    relu = _aller_retour(stylo)
    assert relu.brush().style() == QtCore.Qt.CrossPattern
    assert relu.color() == QtGui.QColor(1, 2, 3)
    assert relu == stylo


def test_qpen_plein_garde_sa_forme_sans_brush():
    # format inchangé pour le cas courant : couleur seule, pas de brush écrit
    stylo = QtGui.QPen(QtGui.QColor(7, 8, 9), 2)
    texte = serializejson.dumps(stylo)
    assert '"brush"' not in texte and '"color"' in texte
    assert _aller_retour(stylo) == stylo


# --- API-12, partie greffon Qt ----------------------------------------------


@pytest.fixture
def application():
    QtWidgets = greffon.QtWidgets
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_qbitmap_aller_retour_sans_autorisation_en_plus(application):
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


def test_qicon_egalite_a_tailles_multiples(application):
    # __eq__ rendait False dès qu'une taille était disponible, même pour
    # l'icône elle-même
    icone = _icone((1, 2, 3))
    assert icone == icone
    assert icone == QtGui.QIcon(icone)
    assert icone == _icone((1, 2, 3))
    assert icone != _icone((9, 2, 3))
    assert QtGui.QIcon() == QtGui.QIcon()


def test_image_conversion_sans_les_noms_publies(monkeypatch):
    # image_conversion importait « from QtGui import … », des noms que seul le
    # greffon pose dans sys.modules
    import importlib
    import sys

    for nom in ("QtCore", "QtGui", "QtWidgets",
                "serializejson._smartframework.image.image_conversion"):
        monkeypatch.delitem(sys.modules, nom, raising=False)
    module = importlib.import_module("serializejson._smartframework.image.image_conversion")
    assert module.QImage is QtGui.QImage
