"""Un renvoi vers ce qu'un objet a remis à ``__setstate__`` se suit même si
l'objet l'a rangé autrement [DAT-44]."""
import array
import collections
import copy
import io

import numpy
import pytest

import conftest  # noqa: F401
import serializejson


class Feuille:
    def __init__(self, n=0):
        self.n = n


class _Base:
    def __init__(self, v=None):
        self.v = v


class EtatTuple(_Base):
    def __getstate__(self):
        return (self.v,)

    def __setstate__(self, etat):
        self.v = etat[0]


class EtatDict(_Base):
    def __getstate__(self):
        return {"k": [self.v]}

    def __setstate__(self, etat):
        self.v = etat["k"][0]


class EtatVide(EtatDict):
    def __setstate__(self, etat):   # vide l'état reçu
        self.v = etat.pop("k")[0]


class EtatReduce(EtatDict):
    def __reduce__(self):
        return EtatReduce, (), {"k": [self.v]}


class EtatReduceArgs(EtatDict):     # argument ET état
    def __init__(self, a=None, v=None):
        self.a, self.v = a and a[0], v

    def __reduce__(self):
        return EtatReduceArgs, ([self.a],), {"k": [self.v]}


class EtatCles(EtatDict):           # clés non-str : « __state__ »
    def __getstate__(self):
        return {1: self.v, "a.b": 2}

    def __setstate__(self, etat):
        self.v = etat.pop(1)


class EtatMemeNom(EtatDict):        # l'attribut du même nom est autre chose
    def __getstate__(self):
        return {"w": [Feuille(-1), self.v]}

    def __setstate__(self, etat):
        self.v = etat["w"][1]
        self.w = [self.v, etat["w"][0]]


class EtatSlots:
    __slots__ = ("v",)

    def __init__(self, v=None):
        self.v = v

    def __getstate__(self):
        return None, {"v": [self.v]}

    def __setstate__(self, etat):
        self.v = etat[1]["v"][0]


CLASSES = [EtatTuple, EtatDict, EtatVide, EtatReduce, EtatReduceArgs, EtatCles,
           EtatMemeNom, EtatSlots]


def objet(classe, x):
    return classe(None, x) if classe is EtatReduceArgs else classe(x)


def lit(texte, **k):
    return serializejson.loads(texte, authorized_classes=CLASSES + [Feuille], **k)


@pytest.mark.parametrize("rehydrate", (True, False))
@pytest.mark.parametrize("classe", CLASSES)
def test_renvoi_dans_l_etat(classe, rehydrate):
    x = Feuille(3)
    for doc in ([objet(classe, x), x], [objet(classe, x), [x]],
                [objet(classe, x), objet(classe, x)], [x, objet(classe, x)]):
        a, b = lit(serializejson.dumps(doc), rehydrate=rehydrate)
        a, b = (e[0] if type(e) is list else getattr(e, "v", e) for e in (a, b))
        assert a is b and a.n == 3
    r = lit(serializejson.dumps({"p": objet(classe, x), "q": {"r": x}}),
            rehydrate=rehydrate)
    assert r["p"].v is r["q"]["r"]
    r = lit(serializejson.dumps(Feuille([objet(classe, x), x])),
            rehydrate=rehydrate)
    assert r.n[0].v is r.n[1]


@pytest.mark.parametrize("rehydrate", (True, False))
@pytest.mark.parametrize("classe", CLASSES)
def test_renvoi_dans_l_etat_fichier(classe, rehydrate, tmp_path):
    x = Feuille(3)
    chemin = str(tmp_path / "f.json")
    k = dict(authorized_classes=CLASSES + [Feuille], rehydrate=rehydrate)
    serializejson.dump([objet(classe, x), x, 5], chemin)
    a, b, _ = serializejson.load(chemin, **k)
    assert a.v is b
    with open(chemin, "rb") as f:
        a, b, _ = serializejson.load(io.BytesIO(f.read()), **k)
    assert a.v is b
    assert serializejson.load(chemin, path="root[1]", **k).n == 3
    # un maillon dont l'état porte les deux occurrences
    serializejson.dump([[objet(classe, x), x]] * 1 + [[0]], chemin)
    a, b = next(iter(serializejson.load(chemin, iterator=True, **k)))
    assert a.v is b


@pytest.mark.parametrize("rehydrate", (True, False))
@pytest.mark.parametrize("classe", CLASSES)
def test_renvoi_dans_l_etat_mise_a_jour(classe, rehydrate):
    x = Feuille(3)
    texte = serializejson.dumps({"p": objet(classe, x), "q": x})
    vivant = {"p": objet(classe, Feuille(1)), "q": Feuille(2)}
    r = lit(texte, obj=vivant, rehydrate=rehydrate)
    assert r["p"].v.n == r["q"].n == 3


class Recopie(EtatDict):
    def __getstate__(self):
        return {"w": self.v}

    def __setstate__(self, etat):
        self.w = self.v = list(etat["w"])


@pytest.mark.parametrize("rehydrate", (True, False))
def test_l_attribut_du_vivant_reste_partage(rehydrate):
    # la liste recopiée par l'objet, pas l'original que plus rien ne tient
    v = [1, 2]
    a, b = serializejson.loads(serializejson.dumps([Recopie(v), v]),
                               authorized_classes=[Recopie],
                               rehydrate=rehydrate)
    assert a.w is b


class Copieur:
    """``__setstate__`` recopie tout en profondeur."""

    def __init__(self, **etat):
        self.__dict__.update(etat)

    def __getstate__(self):
        return dict(self.__dict__)

    def __setstate__(self, etat):
        self.__dict__.update(copy.deepcopy(etat))


class Echangeur(Copieur):
    """range ses éléments, ou ses attributs, dans un autre ordre."""

    def __setstate__(self, etat):
        if "w" in etat:
            self.w = etat["w"][::-1]
        else:
            self.a, self.b = etat["b"], etat["a"]


class ChangeType(Copieur):
    """copie ce qu'elle reçoit dans une suite d'un autre type"""

    type_ = tuple

    def __setstate__(self, etat):
        self.w = self.type_(copy.deepcopy(etat["w"]))


class EnDeque(ChangeType):
    type_ = collections.deque


class EnDict(ChangeType):
    type_ = collections.OrderedDict


class Croise(Copieur):
    """range autrement ce que tient un objet, ou une deque, de son état"""

    def __setstate__(self, etat):
        w = etat["w"]
        if isinstance(w, collections.deque):
            self.w = collections.deque(reversed(w))
        else:
            self.w = Paire(w.b, w.a)


class Paire:
    def __init__(self, a=None, b=None):
        self.a = a
        self.b = b


class RecopieListe(Copieur):
    def __setstate__(self, etat):
        self.w = list(etat["w"])


def _relit(objet, rehydrate):
    return serializejson.loads(
        serializejson.dumps(objet), rehydrate=rehydrate,
        authorized_classes=[Copieur, Echangeur, RecopieListe, Feuille,
                            ChangeType, EnDeque, EnDict, Croise, Paire,
                            collections.OrderedDict,
                            collections.Counter, collections.deque])


CIBLES = {
    "list": [1], "dict": {"a": 1}, "objet": Feuille(), "listes": [[1], [2]],
    "liste d'objets": [Feuille(1)], "objet d'objet": Feuille(Feuille(1)),
    "deque": collections.deque("a"), "Counter": collections.Counter("a"),
    "array": array.array("i", [1, 2]), "numpy": numpy.arange(3),
}


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("cible", CIBLES.values(), ids=CIBLES)
def test_conteneur_imbrique_recopie_reste_partage(cible, rehydrate):
    a, b = _relit([Copieur(w=[cible], v=0), cible], rehydrate)
    assert a.w[0] is b


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("u, v", [
    ([1], [2]), ([1], [True]), ({"x": 1, "y": 2}, {"y": 2, "x": 1}),
    (Feuille(1), Feuille(1)),
    (collections.Counter("a"), collections.Counter("b")),
], ids=["list", "egales", "ordre", "objet", "Counter"])
def test_conteneur_range_autrement(u, v, rehydrate):
    # même nom, même type, autre place : l'élément écrit, pas son voisin
    a, b, c = _relit([Echangeur(w=[u, v]), u, v], rehydrate)
    assert a.w[1] is b and a.w[0] is c
    a, b, c = _relit([Echangeur(a=u, b=v), u, v], rehydrate)
    assert a.b is b and a.a is c
    a, b, c = _relit([Echangeur(w=[[u], [v]]), u, v], rehydrate)
    assert a.w[1][0] is b and a.w[0][0] is c


@pytest.mark.parametrize("rehydrate", [True, False])
def test_copieurs_imbriques(rehydrate):
    # la liste recopiée retombe sur l'objet écrit, qui a recopié la sienne
    x = [1]
    a, b = _relit([RecopieListe(w=[Copieur(v=[x])]), x], rehydrate)
    assert a.w[0].v[0] is b


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe, w, cle", [
    (ChangeType, lambda x: [x], 0), (EnDeque, lambda x: [x], 0),
    (EnDict, lambda x: {"k": x}, "k"),
])
def test_copie_dans_un_autre_type(classe, w, cle, rehydrate):
    x = [1]
    a, b = _relit([classe(w=w(x)), x], rehydrate)
    assert a.w[cle] is b


@pytest.mark.parametrize("rehydrate", [True, False])
def test_objet_ou_deque_range_autrement(rehydrate):
    u, v = [1], [2]
    a, b, c = _relit([Croise(w=Paire(u, v)), u, v], rehydrate)
    assert a.w.b is b and a.w.a is c and (b, c) == ([1], [2])
    a, b, c = _relit([Croise(w=collections.deque([u, v])), u, v], rehydrate)
    assert a.w[1] is b and a.w[0] is c and (b, c) == ([1], [2])


def test_grand_dict_sans_cout_quadratique():
    elements = {"k%d" % i: [i] for i in range(200)}
    a, b = _relit([Copieur(w=elements), list(elements.values())], True)
    assert all(x is y for x, y in zip(a.w.values(), b))


def test_grande_liste():
    # au-delà de 64 éléments, l'appartenance passe par un ensemble
    elements = [[i] for i in range(200)]
    a, b = _relit([Echangeur(w=elements), list(elements)], True)
    assert [e[0] for e in b] == list(range(200))
    assert all(x is y for x, y in zip(a.w[::-1], b))
    a, b = _relit([Copieur(w=elements), list(elements)], True)
    assert all(x is y for x, y in zip(a.w, b))


def test_cycle_par_l_etat():
    x = Feuille()
    g = EtatDict(x)
    x.n = g
    g2, x2 = lit(serializejson.dumps([g, x]))
    assert g2.v is x2 and x2.n is g2
