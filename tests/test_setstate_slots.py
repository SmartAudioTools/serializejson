"""Classe à __slots__ avec __setstate__ sans __getstate__ : __setstate__ reçoit
le tuple (__dict__ ou None, slots), comme avec pickle [DAT-43]"""
import pickle

import pytest

import conftest  # noqa: F401
import serializejson


class _Etat:
    __slots__ = ()

    def __setstate__(self, etat):
        # comme avec pickle : un simple dict quand aucun slot n'est rempli
        attributs, slots = etat if type(etat) is tuple else (etat, {})
        for partie in (attributs or {}, slots):
            for nom, valeur in partie.items():
                setattr(self, nom, valeur)
        type(self).recus.append(
            (None if attributs is None else sorted(attributs), sorted(slots)))


class Slots(_Etat):
    __slots__ = ("b", "a")
    recus = []


class Mixte(_Etat):
    __slots__ = ("a", "__dict__")
    recus = []


class SlotsHerites(Slots):
    # sans __slots__ : un __dict__ s'ajoute
    recus = []


class AvecNew(_Etat):
    __slots__ = ("a", "b")
    recus = []

    def __new__(cls, n=0):
        return super().__new__(cls)

    def __getnewargs__(self):
        return (3,)


class AvecPropriete(_Etat):
    __slots__ = ("_a", "__dict__")
    recus = []

    @property
    def a(self):
        return self._a

    @a.setter
    def a(self, valeur):
        self._a = valeur


CLASSES = [Slots, Mixte, SlotsHerites, AvecNew]


def _objet(classe, a=1, b=(2, [3])):
    objet = classe()
    objet.a = a
    objet.b = b
    return objet


@pytest.mark.parametrize("strict_pickle", [False, True])
@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", CLASSES)
def test_setstate_recoit_ce_que_pickle_donne(classe, rehydrate, strict_pickle):
    objet = _objet(classe)
    classe.recus.clear()
    pickle.loads(pickle.dumps(objet))
    for source in (objet, [objet], {"x": objet}):
        texte = serializejson.dumps(source, strict_pickle=strict_pickle)
        relu = serializejson.loads(
            texte, authorized_classes=CLASSES, rehydrate=rehydrate)
        if source is not objet:
            relu = relu[0] if type(relu) is list else relu["x"]
        assert type(relu) is classe and (relu.a, relu.b) == (1, (2, [3]))
    assert classe.recus == classe.recus[:1] * 4


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", CLASSES)
def test_mise_a_jour_du_vivant(classe, rehydrate):
    vivant = _objet(classe, 8, 9)
    relu = serializejson.loads(
        serializejson.dumps(_objet(classe)), obj=vivant,
        authorized_classes=CLASSES, updatables_classes=CLASSES,
        rehydrate=rehydrate)
    assert relu is vivant and (relu.a, relu.b) == (1, (2, [3]))


@pytest.mark.parametrize("classe", CLASSES)
def test_objet_partage(classe):
    commun = [1]
    objet = _objet(classe, commun, (commun,))
    relu = serializejson.loads(
        serializejson.dumps([commun, objet, objet]), authorized_classes=CLASSES)
    assert relu[1] is relu[2]
    assert relu[1].a is relu[0] and relu[1].b[0] is relu[0]


def test_proprietes_et_filtre():
    objet = AvecPropriete()
    objet.a = 1
    objet.b = 2
    objet._cache = 3
    AvecPropriete.recus.clear()
    for options in (
            {"attributes_filter": False}, {},
            {"attributes_filter": False, "properties": True}):
        serializejson.loads(serializejson.dumps(objet, **options),
                            authorized_classes=[AvecPropriete])
    assert AvecPropriete.recus == [
        (["_cache", "b"], ["_a"]), (["b"], []), (["_cache", "a", "b"], [])]


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", CLASSES)
def test_objet_partage_rencontre_dans_l_etat(classe, rehydrate):
    commun = [1]
    objet = _objet(classe, commun, 2)
    autre = _objet(classe, objet, commun)
    objet.b = autre     # cycle
    texte = serializejson.dumps([objet, commun, autre])
    relu = serializejson.loads(
        texte, authorized_classes=CLASSES, rehydrate=rehydrate)
    assert relu[0].a is relu[1] and relu[0].b is relu[2]
    assert relu[2].a is relu[0] and relu[2].b is relu[1]


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", CLASSES)
def test_enfant_mis_a_jour_sur_place(classe, rehydrate):
    vivant = _objet(classe, _objet(classe, 8, 9), 7)
    enfant = vivant.a
    relu = serializejson.loads(
        serializejson.dumps(_objet(classe, _objet(classe), 3)), obj=vivant,
        authorized_classes=CLASSES, updatables_classes=CLASSES,
        rehydrate=rehydrate)
    # rehydrate=False : __setstate__ reçoit des enfants neufs, slots ou non
    assert relu is vivant and (relu.a is enfant) is rehydrate
    assert (relu.b, relu.a.a, relu.a.b) == (3, 1, (2, [3]))


@pytest.mark.parametrize("rehydrate", [True, False])
def test_format_inchange(rehydrate):
    # l'état reste écrit à plat : les documents déjà écrits se lisent aussi
    texte = serializejson.dumps(_objet(Mixte, 1, 2), indent=None)
    assert texte == '{"__class__":"%s.Mixte","a":1,"b":2}' % __name__
    Mixte.recus.clear()
    serializejson.loads(texte, authorized_classes=[Mixte], rehydrate=rehydrate)
    assert Mixte.recus == [(["b"], ["a"])]


class AvecReduce:
    __slots__ = ("a",)

    def __reduce__(self):
        return AvecReduce, (), {"a": self.a}

    def __setstate__(self, etat):
        self.a = etat["a"]


class AvecGetstate:
    __slots__ = ("a",)

    def __getstate__(self):
        return {"a": self.a}

    __setstate__ = AvecReduce.__setstate__


class SansSlots:
    def __setstate__(self, etat):
        self.a = etat["a"]


class SlotVide(SansSlots):
    __slots__ = ("cache",)


class DictSlotVide(dict):
    __slots__ = ("cache", "__dict__")
    __setstate__ = SlotVide.__setstate__


class Erreur(Exception):
    __slots__ = ("cache",)

    def __setstate__(self, etat):
        self.a = etat["a"]


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", [AvecReduce, AvecGetstate, SansSlots,
                                    SlotVide, DictSlotVide, Erreur])
def test_etat_dict_reste_un_dict(classe, rehydrate):
    objet = classe()
    objet.a = 1
    assert pickle.loads(pickle.dumps(objet)).a == 1
    relu = serializejson.loads(serializejson.dumps(objet),
                               authorized_classes=[classe], rehydrate=rehydrate)
    assert type(relu) is classe and relu.a == 1
    vivant = classe()
    vivant.a = 5
    assert serializejson.loads(
        serializejson.dumps(objet), obj=vivant, authorized_classes=[classe],
        rehydrate=rehydrate).a == 1
