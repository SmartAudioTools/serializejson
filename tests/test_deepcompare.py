"""deepCompare, dont dépend test_serialize_vs_pickle [API-29, API-30]."""
import array
import collections
import datetime
import functools
import math
import pathlib

import numpy
import pytest

import conftest  # noqa: F401
from serializejson._smartframework.tools.objects import deepCompare

nan = float("nan")


class Objet:
    def __init__(self, **k):
        self.__dict__.update(k)


class Slots:
    __slots__ = ("a", "__b")

    def __init__(self, a, b):
        self.a = a
        self.__b = b


class Jour(datetime.date):
    pass


class Entier(int):
    def __eq__(self, autre):
        return int(self) == int(autre)

    __hash__ = int.__hash__


class Flottant(float):
    pass


class Tableau(numpy.ndarray):
    pass


class SansEtat:
    __slots__ = ()


def attribut(objet, valeur):
    objet.attribut = valeur
    return objet


def chemin():
    resultat = pathlib.PurePosixPath("a")
    hash(resultat)
    return resultat


def cycle(n):
    liste = [n]
    liste.append(liste)
    return liste


@pytest.mark.parametrize("a, b", [
    ([1], [1, 2]), ((1,), (1, 2)), ([], [1]), ([[1]], [[1, 2]]),
    (numpy.array([nan]), numpy.array([1.0])),
    (numpy.array([1.0]), numpy.array([nan])),
    (numpy.array(["a"]), numpy.array(["b"])),
    (numpy.array([[1], None], dtype=object), numpy.array([[2], None], dtype=object)),
    (collections.Counter("a"), collections.Counter("b")),
    (collections.defaultdict(int, a=1), collections.defaultdict(int, a=2)),
    (Objet(a=1), Objet(a=2)), (Slots(1, 2), Slots(1, 3)), (Slots(1, 2), Slots(2, 2)),
    (Jour(2020, 1, 1), Jour(2021, 1, 1)), (1, True), (1.0, nan), (cycle(1), cycle(2)),
    ({1}, {2}), ({1}, {True}), ({1: 0}, {True: 0}), ({nan, -math.nan}, {nan}),
    (Entier(1), Entier(2)), (ValueError(1), ValueError(2)),
    (functools.partial(int, "1"), functools.partial(int, "2")),
    (collections.defaultdict(int), collections.defaultdict(list)),
    (collections.deque([1], 2), collections.deque([1], 3)),
    (collections.deque([1]), collections.deque([2])),
    (numpy.ma.array([1, 2], mask=[0, 1]), numpy.ma.array([1, 2], mask=[0, 0])),
    (attribut(numpy.zeros(1).view(Tableau), 1), attribut(numpy.zeros(1).view(Tableau), 2)),
    (attribut(Flottant(nan), 1), attribut(Flottant(nan), 2)),
    (pathlib.PurePosixPath("a"), pathlib.PurePosixPath("b")),
    ({"a": 1}, {"a": 1, "b": 2}),
    ({"a": 1, "b": 2}, {"b": 2, "a": 1}), (Objet, Slots),
])
def test_differents(a, b):
    assert not deepCompare(a, b)
    egal, x, y = deepCompare(a, b, return_reason=True)
    assert egal is False


@pytest.mark.parametrize("a, b", [
    ([1, [nan]], [1, [float("nan")]]), ({nan}, {-math.nan}),
    (numpy.array([nan, 1]), numpy.array([nan, 1])),
    (numpy.array(["a"]), numpy.array(["a"])),
    (collections.Counter("a"), collections.Counter("a")),
    (Objet(a=Objet(b=[1])), Objet(a=Objet(b=[1]))), (Objet(a=1, b=2), Objet(b=2, a=1)),
    (Slots(Objet(a=1), 2), Slots(Objet(a=1), 2)),
    (SansEtat(), SansEtat()), (object(), object()), (ValueError(1), ValueError(1)),
    (numpy.array([(nan,)], dtype=[("x", "f8")]), numpy.array([(-nan,)], dtype=[("x", "f8")])),
    (numpy.float32("nan"), numpy.float32("nan")), (complex(nan, 0), complex(-nan, 0)),
    (numpy.datetime64("NaT"), numpy.datetime64("NaT")),
    (array.array("d", [nan]), array.array("d", [nan])), (slice(nan, 1), slice(float("nan"), 1)),
    ({(nan, 1)}, {(float("nan"), 1)}), ({nan: 1}, {float("nan"): 1}),
    (chemin(), pathlib.PurePosixPath("a")),
    (numpy.ma.array([1, 2], mask=[0, 1]), numpy.ma.array([1, 2], mask=[0, 1])),
    (collections.deque([1], 2), collections.deque([1], 2)), (Entier(1), Entier(1)),
    (Jour(2020, 1, 1), Jour(2020, 1, 1)), (cycle(1), cycle(1)),
])
def test_egaux(a, b):
    assert deepCompare(a, b)
    assert deepCompare(a, b, return_reason=True) == (True, None, None)


def test_widgets(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a, b = QtWidgets.QPushButton(), QtWidgets.QPushButton()
    a.clicked, b.clicked  # PySide6 les met en cache dans __dict__
    assert deepCompare(a, b)
    a.reglage = 1
    assert not deepCompare(a, b)
    b.reglage = 2
    assert not deepCompare(a, b)
    b.reglage = 1
    assert deepCompare(a, b)
    del app


def test_types_c_non_serialisables():
    import ctypes

    assert deepCompare(ctypes.c_char_p(b"a"), ctypes.c_char_p(b"a"))


def test_attributs_c_d_une_exception():
    assert deepCompare(AttributeError("x", name="a"), AttributeError("x", name="a"))
    assert not deepCompare(AttributeError("x", name="a"), AttributeError("x", name="b"))
