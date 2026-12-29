# -*- coding: utf-8 -*-
"""Corruptions silencieuses de données (TODO - Corruption de donnees.txt, rang 6).

Chaque test est ROUGE sur le binaire d'avant son correctif (dit dans le DONE
« 2026-12-29 - Donnees fausses, fils et API »).
"""
import pytest

import serializejson

numpy = pytest.importorskip("numpy")


# DAT-4 : ArrayRows lisait les octets d'un tableau non natif dans l'ordre natif
@pytest.mark.parametrize(
    "dtype", [">i2", ">i4", ">i8", ">u2", ">u4", ">u8", ">f4", ">f8", "<i8", "=i4", "u1", "?"]
)
@pytest.mark.parametrize("forme", [(3,), (2, 3)])
def test_numpy_ordre_octets_lignes(dtype, forme):
    a = (numpy.arange(numpy.prod(forme)) + 1).reshape(forme).astype(dtype)
    s = serializejson.dumps(a, numpy_array_to_list=True)
    assert numpy.array(serializejson.loads(s)).tolist() == a.tolist()


# DAT-5 : une clé contenant « '] » (ou un antislash) cassait le chemin des $ref
@pytest.mark.parametrize(
    "cle", ["a']b", "a\\b", "fin'", "x\\", "\\']", "']", "a\\'", "b'k'"]
)
def test_ref_cle_avec_apostrophe_crochet(cle):
    partage = [1, 2]
    obj = {cle: {"v": partage}, "autre": partage}
    relu = serializejson.loads(serializejson.dumps(obj))
    assert relu == obj
    assert relu["autre"] is relu[cle]["v"]


# DAT-6 : les arguments d'un slice n'avaient pas de segment de chemin propre
def test_ref_vers_argument_de_slice():
    debut, fin = [1], [2]
    obj = [slice(debut, fin), debut, fin]
    relu = serializejson.loads(serializejson.dumps(obj))
    assert relu[0].start == [1] and relu[0].stop == [2]
    assert relu[1] is relu[0].start and relu[2] is relu[0].stop


def test_ref_vers_slice_et_complex_partages():
    s, c, r = slice(1, 2), complex(1, 2), range(3)
    obj = [s, c, r, {"a": s, "b": c, "c": r}]
    relu = serializejson.loads(serializejson.dumps(obj))
    assert relu == obj


class Point:
    def __init__(self, x=0, y=0):
        self.x = x
        self.y = y

    def __eq__(self, autre):
        return type(autre) is Point and (self.x, self.y) == (autre.x, autre.y)

    def __hash__(self):
        return hash((self.x, self.y))


# DAT-7 : le plan d'attributs écrivait un $ref DANS le texte d'une clé tuple
def test_pas_de_ref_dans_une_cle_tuple():
    p = Point(1, 2)
    obj = {"avant": p, (p, 3): "valeur"}
    s = serializejson.dumps(obj)
    relu = serializejson.loads(s, authorized_classes=[Point])
    assert relu["avant"] == p
    (cle,) = [k for k in relu if k != "avant"]
    assert cle == (p, 3), s


# DAT-12 : un $ref visait l'intérieur d'un set, qui ne s'indexe pas
B = b"0123456789"


@pytest.mark.parametrize(
    "obj",
    [
        [{B}, frozenset({(B, 2)})],
        [{B}, [B]],
        [{B}, {B}],
        [{(B, 1)}, (B, 1)],
        [{1.5 + 2j}, [1.5 + 2j]],
        [frozenset({Point(1, 2)}), Point(1, 2)],
    ],
)
def test_pas_de_ref_vers_element_de_set(obj):
    relu = serializejson.loads(serializejson.dumps(obj), authorized_classes=[Point])
    assert relu == obj


def test_ref_sortant_d_un_set_garde():
    p = Point(1, 2)
    obj = [p, {p}]
    relu = serializejson.loads(serializejson.dumps(obj), authorized_classes=[Point])
    assert relu == obj
    assert next(iter(relu[1])) is relu[0]
