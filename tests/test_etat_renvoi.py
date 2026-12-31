"""[DAT-35] état d'objet écrit comme un renvoi : dict qui est son propre __dict__"""
import conftest  # noqa: F401
import pytest

import serializejson


class Attr(dict):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.__dict__ = self


class Etat:
    """Rend un état fourni par un autre objet"""

    def __init__(self, etat=None):
        self.etat = etat

    def __reduce__(self):
        return Etat, (), self.etat

    def __setstate__(self, etat):
        self.etat = etat


CLASSES = [Attr, Etat]
voies = pytest.mark.parametrize("rehydrate", [True, False])


def tour(objet, rehydrate):
    return serializejson.loads(serializejson.dumps(objet),
                               authorized_classes=CLASSES, rehydrate=rehydrate)


def verifie(lu, attendu):
    assert type(lu) is Attr and dict(lu) == attendu and lu.__dict__ is lu
    lu.neuf = 1
    assert lu["neuf"] == 1
    del lu["neuf"]


@voies
def test_seul(rehydrate):
    verifie(tour(Attr(a=1), rehydrate), {"a": 1})


@voies
def test_en_liste_et_partage(rehydrate):
    o = Attr(a=1)
    lu = tour([o, {"b": o}, Attr(a=2)], rehydrate)
    verifie(lu[0], {"a": 1})
    verifie(lu[2], {"a": 2})
    assert lu[1]["b"] is lu[0]


@voies
def test_imbrique_et_cycle(rehydrate):
    o = Attr(l=[1])
    o.m = o.l
    o.fils = Attr(pere=o)
    lu = tour(o, rehydrate)
    assert lu.m is lu.l and lu.fils.pere is lu
    assert lu.__dict__ is lu and lu.fils.__dict__ is lu.fils


@voies
def test_setstate_recoit_l_etat_vise(rehydrate):
    # renvoi vers un état écrit ailleurs : __setstate__ reçoit la cible
    texte = '[{"x": 1}, {"__class__": "%s.Etat", "__state__": {"$ref": "root[0]"}}]'
    lu = serializejson.loads(texte % __name__, authorized_classes=CLASSES,
                             rehydrate=rehydrate)
    assert lu[1].etat is lu[0] and lu[0] == {"x": 1}


def test_iteration(tmp_path):
    fichier = tmp_path / "a.json"
    encodeur = serializejson.Encoder(str(fichier))
    for i in range(3):
        encodeur.append(Attr(a=i))
    encodeur.close()
    for i, lu in enumerate(serializejson.Decoder(
            str(fichier), authorized_classes=CLASSES)):
        verifie(lu, {"a": i})
    verifie(serializejson.load(str(fichier), path="root[1]",
                               authorized_classes=CLASSES), {"a": 1})


def test_apres_une_lecture_en_echec():
    decodeur = serializejson.Decoder(authorized_classes=CLASSES)
    texte = serializejson.dumps([Attr(a=1)], indent=None)
    with pytest.raises(Exception):
        decodeur.loads(texte[:-1] + ",")
    verifie(decodeur.loads(texte)[0], {"a": 1})


def test_classe_non_autorisee_en_dict():
    o = Attr(a=1)
    lu = serializejson.loads(serializejson.dumps([o]),
                             unauthorized_classes_as_dict=True)
    assert lu[0]["__items__"] == {"a": 1} and lu[0]["__state__"] is lu[0]
