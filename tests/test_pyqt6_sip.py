"""Valeurs PyQt6, dont __reduce__ rend une fonction sans module [API-31]."""
import pytest

import conftest  # noqa: F401
import serializejson

QtCore = pytest.importorskip("PyQt6.QtCore")
QtGui = pytest.importorskip("PyQt6.QtGui")

VALEURS = [
    QtCore.QPoint(1, 2),
    QtCore.QPointF(1.5, 2),
    QtCore.QSize(3, 4),
    QtCore.QRect(1, 2, 3, 4),
    QtCore.QDate(2020, 1, 2),
    QtCore.QTime(1, 2, 3, 4),
    QtCore.QDateTime(2020, 1, 2, 3, 4, 5),
    QtCore.QByteArray(b"a\0\xff"),
    QtGui.QColor(1, 2, 3, 4),
]


@pytest.mark.parametrize("valeur", VALEURS, ids=lambda v: type(v).__name__)
def test_aller_retour(valeur):
    classe = type(valeur)
    for document in ([valeur, {"a": valeur}], valeur):
        texte = serializejson.dumps(document)
        assert f'"{classe.__module__}.{classe.__qualname__}"' in texte
        assert "_unpickle_type" not in texte
        relu = serializejson.loads(texte, authorized_classes=[classe])
        assert relu == document


def test_seule_la_classe_autorisee():
    texte = serializejson.dumps(QtCore.QPoint(1, 2))
    with pytest.raises(TypeError, match="QPoint"):
        serializejson.loads(texte, authorized_classes=[QtCore.QSize])
