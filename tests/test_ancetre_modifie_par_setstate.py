# un __setstate__ change la liste ANCÊTRE qui contient son objet, encore en
# cours de lecture : l'enveloppe brute ne doit jamais y rester [DAT-49]
import pickle

import conftest  # noqa: F401
import pytest

import serializejson
from serializejson import rapidjson

GESTES = {
    "reverse": lambda w: w.reverse(),
    "clear": lambda w: w.clear(),
    "pop": lambda w: w and w.pop(),
    "insert": lambda w: w.insert(0, "neuf"),
    "append": lambda w: w.append("neuf"),
    "rien": lambda w: None,
}


class Objet:
    geste = "reverse"

    def __init__(self, w):
        self.w = w

    def __getstate__(self):
        return {"w": self.w}

    def __setstate__(self, etat):
        self.w = etat["w"]
        GESTES[Objet.geste](self.w)


class Copie(Objet):
    def __setstate__(self, etat):
        self.w = list(etat["w"])


class Englobe:
    def __init__(self, fils):
        self.fils = fils


CLASSES = [Objet, Copie, Englobe]


def _lit(obj, rehydrate):
    return serializejson.loads(serializejson.dumps(obj), rehydrate=rehydrate,
                               authorized_classes=CLASSES)


def _brut(v, vus=None):
    # une enveloppe brute (un dict) est-elle atteignable ?
    vus = set() if vus is None else vus
    if id(v) in vus:
        return False
    vus.add(id(v))
    if isinstance(v, dict):
        return True
    if isinstance(v, list):
        return any(_brut(x, vus) for x in v)
    return hasattr(v, "__dict__") and any(_brut(x, vus) for x in vars(v).values())


@pytest.fixture(params=sorted(GESTES))
def geste(request, monkeypatch):
    monkeypatch.setattr(Objet, "geste", request.param)
    return request.param


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("suite", [0, 1, 3])
def test_pas_d_enveloppe_brute(geste, rehydrate, suite):
    liste = []
    liste += [liste, Objet(liste)] + list(range(suite))
    lu = _lit([liste], rehydrate)[0]
    assert not _brut(lu)
    objets = [v for v in lu if isinstance(v, Objet)]
    assert len(objets) == 1 and objets[0].w is lu


@pytest.mark.parametrize("rehydrate", [True, False])
def test_comme_pickle(rehydrate, monkeypatch):
    monkeypatch.setattr(Objet, "geste", "reverse")
    liste = []
    liste += [liste, Objet(liste)]
    lu = _lit([liste, liste[1], liste[1]], rehydrate)
    attendu = pickle.loads(pickle.dumps([liste, liste[1], liste[1]]))
    assert [type(v) for v in lu[0]] == [type(v) for v in attendu[0]]
    assert lu[1] is lu[2] is lu[0][1]


@pytest.mark.parametrize("rehydrate", [True, False])
def test_englobant_deplace(geste, rehydrate):
    # la liste change pendant que l'englobant, son dernier élément, est ouvert
    liste = []
    liste += [liste, Englobe(Objet(liste)), 7]
    lu = _lit([liste], rehydrate)[0]
    assert not _brut(lu)
    assert sum(isinstance(v, Englobe) for v in lu) == 1
    assert lu[-1] == 7


@pytest.mark.parametrize("rehydrate", [True, False])
def test_copie_sans_sa_propre_enveloppe(rehydrate):
    liste = []
    liste += [liste, 5, Copie(liste)]
    assert not _brut(_lit([liste], rehydrate)[0])


@pytest.mark.parametrize("devant", [0, 5000])
def test_dict_a_class_garde_sans_serializejson(devant):
    # liste déjà versée (plus de 4096 éléments), module rapidjson seul : rien
    # ne reconstruit l'enveloppe, le dict reste à sa place
    class FinDeListe(rapidjson.Decoder):
        def end_array(self, liste):
            return liste

    texte = "[" + "1," * devant + '{"__class__":"X"},[7],2]'
    fin = [{"__class__": "X"}, [7], 2]
    for lit in (rapidjson.loads, rapidjson.Decoder(), FinDeListe()):
        assert lit(texte) == [1] * devant + fin
    assert rapidjson.loads(texte, object_hook=lambda d: d) == [1] * devant + fin
