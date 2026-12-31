"""Renvois à travers un état que __setstate__ modifie sur place [DAT-47], et
propriété du même nom que l'état, qui rend une copie [DAT-48]. pickle fait foi."""

import pickle
import time
from collections import OrderedDict, defaultdict, deque

import pytest

import conftest  # noqa: F401
import serializejson


class Noeud:
    def __init__(self, i=0):
        self.i = i


class ParNom:
    def __init__(self, geste="", w=None):
        self.geste, self.w = geste, w

    def __getstate__(self):
        return {"geste": self.geste, "w": self.w}

    def __setstate__(self, etat):
        self.geste, self.w = etat["geste"], etat["w"]
        GESTES[self.geste](self, self.w)


class ParListe(ParNom):
    def __getstate__(self):
        return [self.geste, self.w]

    def __setstate__(self, etat):
        ParNom.__setstate__(self, {"geste": etat[0], "w": etat[1]})


class Ordonne(OrderedDict):
    pass


class Derive(dict):
    pass


def _permute(o, w):
    w["k"], w["l"] = w["l"], w["k"]


def _range_copie(o, w):
    w.reverse()
    o.w = list(w)


def _deux_niveaux(o, w):
    w[0].reverse()
    w.reverse()


GESTES = {
    "renverse": lambda o, w: w.reverse(),
    "retire": lambda o, w: w.pop(),
    "retire_premier": lambda o, w: w.remove(w[0]),
    "vide": lambda o, w: w.clear(),
    "retire_cle": lambda o, w: w.pop("k"),
    "permute": _permute,
    "renverse_dedans": lambda o, w: w[0].reverse(),
    "deux_niveaux": _deux_niveaux,
    "range_copie": _range_copie,
}


def _forme(o, vus):
    """structure et partages"""
    if isinstance(o, (str, int, type(None))):
        return o
    if id(o) in vus:
        return "#%d" % vus[id(o)]
    vus[id(o)] = len(vus)
    if isinstance(o, dict):
        return type(o).__name__, [(k, _forme(o[k], vus)) for k in sorted(o)]
    if isinstance(o, (list, tuple, deque)):
        return type(o).__name__, [_forme(v, vus) for v in o]
    return _forme(vars(o), vus)


CONTENANTS = {
    "liste": (lambda a, b: [a, b], "renverse retire retire_premier vide range_copie"),
    "longue": (lambda a, b: [a, b] + [Noeud(i) for i in range(100)], "renverse retire_premier vide"),
    "dict": (lambda a, b: {"k": a, "l": b}, "retire_cle permute vide"),
    "dict_long": (
        lambda a, b: dict({"z%d" % i: Noeud(i) for i in range(100)}, k=a, l=b),
        "retire_cle permute vide",
    ),
    "liste_de_listes": (lambda a, b: [[a, b], [1]], "renverse_dedans deux_niveaux vide"),
    "tuple_de_liste": (lambda a, b: ([a, b], 1), "renverse_dedans"),
    "deque": (lambda a, b: deque([a, b]), "renverse retire vide"),
    "OrderedDict": (lambda a, b: OrderedDict(k=a, l=b), "retire_cle permute vide"),
    "derive_OrderedDict": (lambda a, b: Ordonne(k=a, l=b), "retire_cle permute vide"),
    "derive_dict": (lambda a, b: Derive(k=a, l=b), "retire_cle permute vide"),
    "defaultdict": (lambda a, b: defaultdict(list, k=a, l=b), "retire_cle permute vide"),
}


@pytest.mark.parametrize("classe", [ParNom, ParListe])
@pytest.mark.parametrize(
    "contenant, geste", [(c, g) for c, (_, gs) in CONTENANTS.items() for g in gs.split()]
)
@pytest.mark.parametrize("rehydrate", [True, False])
def test_conteneur_modifie_par_setstate(classe, contenant, geste, rehydrate):
    a, b = Noeud(1), Noeud(2)
    document = [classe(geste, CONTENANTS[contenant][0](a, b)), a, b]
    attendu = _forme(pickle.loads(pickle.dumps(document)), {})
    relu = serializejson.loads(
        serializejson.dumps(document),
        authorized_classes=[ParNom, ParListe, Noeud, Ordonne, Derive],
        rehydrate=rehydrate,
    )
    assert _forme(relu, {}) == attendu


class Propriete:
    """écrit self._w sous « w », et w en rend une copie"""

    def __init__(self, w=None):
        self._w = w

    @property
    def w(self):
        return list(self._w)

    def __getstate__(self):
        return {"w": self._w}

    def __setstate__(self, etat):
        self._w = etat["w"]


class ProprieteSlots(Propriete):
    __slots__ = ("_range",)

    def __setstate__(self, etat):
        self._range = etat["w"]

    w = property(lambda self: list(self._range))

    def __getstate__(self):
        return {"w": getattr(self, "_range", None) or self._w}


class DeuxNoms(Propriete):
    """garde l'écrit sous _w et sa copie, stable, sous w"""

    w = None

    def __setstate__(self, etat):
        self._w, self.w = etat["w"], list(etat["w"])


@pytest.mark.parametrize("classe, nom", [(Propriete, "_w"), (ProprieteSlots, "_range"), (DeuxNoms, "_w")])
def test_propriete_qui_rend_une_copie(classe, nom):
    a = Noeud(1)
    w = [a, Noeud(2)]
    document = [classe(w), w, a]
    for relu in (
        pickle.loads(pickle.dumps(document)),
        serializejson.loads(serializejson.dumps(document), authorized_classes=[classe, Noeud]),
    ):
        assert getattr(relu[0], nom) is relu[1]
        assert relu[1][0] is relu[2]


class DeuxChamps:
    def __init__(self, w=None, z=None):
        self.w, self.z = w, z

    def __getstate__(self):
        return {"w": self.w, "z": self.z}

    def __setstate__(self, etat):
        self.w, self.z = etat["w"], etat["z"]


def _parent_liste():
    parent, q = [Noeud()], [Noeud()]
    objet = DeuxChamps(parent, q)
    parent += [objet, q, objet]
    return parent


def _parent_dict():
    parent, q = {"n": Noeud()}, [Noeud()]
    parent["t"] = DeuxChamps(parent, q)
    parent["q"], parent["u"] = q, parent["t"]
    return parent


def _parent_dans_tuple():
    parent, q = [Noeud()], [Noeud()]
    objet = DeuxChamps((parent, 1), q)
    parent += [objet, q, objet]
    return parent


def _parent_puis_autre():
    parent, q = [Noeud()], [Noeud()]
    objet, autre = DeuxChamps(parent), DeuxChamps(q)
    parent += [objet, objet, autre, q, autre]
    return parent


@pytest.mark.parametrize(
    "construit", [_parent_liste, _parent_dict, _parent_dans_tuple, _parent_puis_autre]
)
@pytest.mark.parametrize("rehydrate", [True, False])
def test_etat_qui_tient_son_contenant(construit, rehydrate):
    document = construit()
    relu = serializejson.loads(
        serializejson.dumps(document),
        authorized_classes=[DeuxChamps, Noeud],
        rehydrate=rehydrate,
    )
    assert _forme(relu, {}) == _forme(document, {})


def test_conteneur_partage_modifie_apres_sa_place():
    a, b = Noeud(1), Noeud(2)
    w = [a, b]
    document = [w, ParNom("renverse", w), a, b]
    relu = serializejson.loads(
        serializejson.dumps(document), authorized_classes=[ParNom, Noeud]
    )
    assert _forme(relu, {}) == _forme(pickle.loads(pickle.dumps(document)), {})


def _temps(document):
    texte = serializejson.dumps(document)
    debut = time.process_time()
    serializejson.loads(texte, authorized_classes=[DeuxChamps, Noeud])
    return time.process_time() - debut


@pytest.mark.parametrize("contenu", [lambda: 1, Noeud])
def test_conteneur_tenu_par_n_etats_est_lineaire(contenu):
    commun = [contenu() for _ in range(40000)]
    # recopiée ou rebalayée par chaque état : plusieurs secondes
    assert _temps([commun] + [DeuxChamps(commun) for _ in range(8000)]) < 2


def test_tuples_partages_ne_sont_pas_reparcourus():
    t = (1, [])
    for _ in range(40):  # 2 ** 40 chemins
        t = (t, t)
    assert _temps(DeuxChamps([t])) < 2


class RangeCopieRenversee(DeuxChamps):
    def __setstate__(self, etat):
        self.w, self.z = list(etat["w"])[::-1], etat["z"]


class RenverseSurPlace(DeuxChamps):
    def __setstate__(self, etat):
        DeuxChamps.__setstate__(self, etat)
        self.w.reverse()


class Deque(deque):
    pass


@pytest.mark.parametrize("classe", [RangeCopieRenversee, RenverseSurPlace])
@pytest.mark.parametrize(
    "collection", [lambda *v: Deque(v), lambda *v: Ordonne(k=v[0], l=v[1])]
)
@pytest.mark.parametrize("rehydrate", [True, False])
def test_collection_ouverte_dont_un_attribut_la_designe(classe, collection, rehydrate):
    a, b = Noeud(1), Noeud(2)
    p = collection(classe([a, b]), Noeud(5))
    p.att = DeuxChamps(p)
    document = {"a": p, "b": p.att, "c": a, "d": b}
    relu = serializejson.loads(
        serializejson.dumps(document),
        authorized_classes=[DeuxChamps, classe, Deque, Ordonne, Noeud],
        rehydrate=rehydrate,
    )
    assert (relu["c"].i, relu["d"].i) == (1, 2)
    assert relu["a"].att.w is relu["a"] and relu["b"] is relu["a"].att


def _interdit(self, *_):
    raise RuntimeError("code de l'utilisateur appelé")


class DictStrict(dict):
    __iter__ = keys = items = values = copy = _interdit


class OrdonneStrict(OrderedDict):
    __iter__ = keys = items = values = copy = _interdit


class DequeStricte(deque):
    __iter__ = copy = _interdit


@pytest.mark.parametrize("classe", [DictStrict, OrdonneStrict, DequeStricte])
def test_la_copie_n_appelle_pas_le_code_du_conteneur(classe):
    nom = classe.__module__ + "." + classe.__qualname__
    if classe is DequeStricte:
        corps, pas = '"__init__":[[{"__class__":"%s"}]]', "__init__[0][0]"
    else:
        corps, pas = '"__items__":{"k":{"__class__":"%s"}}', "__items__['k']"
    noeud = Noeud.__module__ + "." + Noeud.__qualname__
    porteur = DeuxChamps.__module__ + "." + DeuxChamps.__qualname__
    texte = (
        '[{"__class__":"%s","w":{"__class__":"%s",%s},"z":null},{"$ref":"root[0].w.%s"}]'
        % (porteur, nom, corps % noeud, pas)
    )
    lu = serializejson.loads(texte, authorized_classes=[classe, Noeud, DeuxChamps])
    assert type(lu[0].w) is classe and type(lu[1]) is Noeud
