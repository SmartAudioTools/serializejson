# DAT-38 : un $ref vers une valeur rangée sous une clé non str d'un dict écrit
# en enveloppe doit se relire ; DAT-39 : un dict seul argument reste un dict
import pytest

import serializejson


class Positionnel:
    def __init__(self, *args):
        self.recu = args

    def __reduce__(self):
        return Positionnel, self.recu


class Nomme:
    def __init__(self, a):
        self.recu = (a,)

    def __reduce__(self):
        return Nomme, self.recu


def relit(objet, indent=None):
    texte = serializejson.dumps(objet, indent=indent)
    return serializejson.loads(
        texte, authorized_classes=[Positionnel, Nomme])


CLES = [(1, 2), 2, 1.5, None, True, (1, ("x", 2)), "a.b", "a", "[1]", "'x'",
        "__init__", "__class__"]


@pytest.mark.parametrize("indent", [None, "\t"], ids=["plat", "indente"])
@pytest.mark.parametrize("inverse", [False, True], ids=["avant", "apres"])
@pytest.mark.parametrize("reservee", ["__init__", "__class__"])
@pytest.mark.parametrize("cle", CLES, ids=repr)
def test_renvoi_vers_valeur_sous_cle(cle, reservee, inverse, indent):
    partage = [1]
    paires = [(cle, partage), (reservee, "autre")]
    if cle == reservee:
        paires = [(cle, partage), (3, "autre")]
    if inverse:
        paires.reverse()
    relu = relit([dict(paires), partage], indent)
    assert relu == [dict(paires), partage]
    assert relu[0][cle] is relu[1]


def test_renvoi_sous_la_valeur():
    partage = [1]
    relu = relit([{(1, 2): {"z": partage}, "__init__": 0}, partage])
    assert relu[0][(1, 2)]["z"] is relu[1]


DICTS = [{"__class__": 3, "a": 1}, {"__class__": "list"}, {"__init__": 1},
         {"$ref": "root"}, {1: 2}, {(1, 2): 3}, {"a": 1}, {}]


@pytest.mark.parametrize("classe", [Positionnel, Nomme])
@pytest.mark.parametrize("d", DICTS, ids=repr)
def test_dict_seul_argument(classe, d):
    relu = relit(classe(d))
    assert type(relu) is classe
    assert relu.recu == (d,)


@pytest.mark.parametrize("d", DICTS, ids=repr)
def test_dict_seul_argument_voie_python(d):
    # un default() surchargé fait passer par la voie python
    class Espion(serializejson.Encoder):
        def default(self, inst):
            return super().default(inst)

    texte = Espion(return_bytes=True)(Positionnel(d))
    relu = serializejson.loads(texte, authorized_classes=[Positionnel])
    assert relu.recu == (d,)
