"""Renvoi "$ref" placé directement dans un tuple : le tuple est refait, le
marqueur {"$ref": ...} n'y reste jamais [DAT-26]"""
import collections

import pytest

import conftest  # noqa: F401
import serializejson

Paire = collections.namedtuple("Paire", "a b")


class Objet:
    pass


def forme(objet):
    """Texte qui dit aussi quels objets sont les mêmes."""
    vus = {}
    morceaux = []

    def suit(o):
        if o is None or isinstance(o, (int, str)):
            morceaux.append(repr(o))
            return
        if id(o) in vus:
            morceaux.append("#%d" % vus[id(o)])
            return
        vus[id(o)] = len(vus)
        morceaux.append(type(o).__name__ + "(")
        if isinstance(o, Objet):
            o = vars(o)
        for element in o.items() if isinstance(o, dict) else o:
            if isinstance(o, dict):
                morceaux.append("%r:" % (element[0],))
                element = element[1]
            suit(element)
        morceaux.append(")")

    suit(objet)
    return "".join(morceaux)


def _liste():
    x = []
    x.append((x,))
    return (x,)


def _racine_tuple():
    x = []
    t = (x, 5)
    x.append(t)
    return t


def _imbriques():
    d = {}
    t = (((d, 1), 2), 3)
    d["k"] = t[0]
    d["m"] = (t, d)
    return t


def _cle_entiere():
    d = {2: None}
    d[2] = (d,)
    return d


def _attribut():
    o = Objet()
    o.a = ((o,), [((o,), 1)])
    return o


def _paire():
    d = {}
    t = Paire((d,), d)
    d["k"] = t
    return t


def _partage():
    x = [1]
    t = (x,)
    return [x, (t, x), (t, t)]


@pytest.mark.parametrize("options", [
    {}, {"rehydrate": False}, {"updatables_classes": [Objet]}])
@pytest.mark.parametrize("enveloppe", [
    lambda o: o, lambda o: [o], lambda o: {"z": o}, lambda o: ((0, o), o)])
@pytest.mark.parametrize("cas", [
    _liste, _racine_tuple, _imbriques, _cle_entiere, _attribut, _paire, _partage])
def test_aucun_marqueur_dans_un_tuple(cas, enveloppe, options):
    objet = enveloppe(cas())
    relu = serializejson.loads(serializejson.dumps(objet),
                               authorized_classes=[Objet, Paire], **options)
    assert forme(relu) == forme(objet)


@pytest.mark.parametrize("cas", [
    _liste, _racine_tuple, _imbriques, _cle_entiere, _attribut, _paire, _partage])
def test_iteration(cas, tmp_path):
    chemin = str(tmp_path / "d.json")
    serializejson.dump([1, cas(), cas()], chemin)
    lus = list(serializejson.Decoder(chemin, authorized_classes=[Objet, Paire]))
    assert [forme(o) for o in lus] == ["1", forme(cas()), forme(cas())]


def test_tuples_tres_imbriques():
    # sans récursion python
    x = []
    t = (x,)
    for _ in range(150):
        t = (t,)
    x.append(t)
    assert forme(serializejson.loads(serializejson.dumps([t]))) == forme([t])


def test_tuple_qui_se_contient_refuse():
    # aucun objet python ne peut avoir cette forme
    for texte in ('[{"__class__": "tuple", "__new__": [{"$ref": "root[0]"}, 1]}]',
                  '{"__class__": "tuple", "__new__": [{"$ref": "root"}, 1]}',
                  '[{"__class__": "tuple", "__new__": [{"__class__": "tuple",'
                  ' "__new__": [{"$ref": "root[0]"}, 2]}, 1]}]'):
        with pytest.raises(ValueError, match="contain itself"):
            serializejson.loads(texte)


class TupleLibre(tuple):
    pass


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("enveloppe", [lambda t: t, lambda t: [t]])
def test_tuple_derive_qui_se_contient_avec_obj(rehydrate, enveloppe):
    derive = TupleLibre([1])
    derive.z = enveloppe(derive)
    relu = serializejson.loads(
        serializejson.dumps([derive]), obj=[TupleLibre([5])],
        authorized_classes=[TupleLibre], updatables_classes=[TupleLibre],
        rehydrate=rehydrate)[0]
    assert type(relu) is TupleLibre and tuple(relu) == (1,)
    assert (relu.z[0] if type(relu.z) is list else relu.z) is relu
