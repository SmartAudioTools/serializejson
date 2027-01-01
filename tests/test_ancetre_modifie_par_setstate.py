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


# la copie est prise pendant qu'un ENGLOBANT est encore ouvert [DAT-50]
def _dans_objet(liste):
    return Copie([Copie(liste)])


def _dans_englobe(liste):
    return Englobe(Copie(liste))


def _dans_listes(liste):
    return Englobe([Englobe([Copie(liste)])])


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("suite", [0, 1, 3])
@pytest.mark.parametrize("fabrique", [_dans_objet, _dans_englobe, _dans_listes])
def test_copie_pendant_qu_un_englobant_est_ouvert(rehydrate, suite, fabrique):
    liste = [1]
    liste.append(fabrique(liste))
    liste.extend([Englobe(liste), 2, 3][:suite])
    lu = _lit(liste, rehydrate)
    assert not _brut(lu)
    assert len(lu) == len(liste)
    assert [type(x) for x in lu] == [type(x) for x in liste]
    v = lu[1]
    while not isinstance(v, Copie) or isinstance(v.w[0], Copie):
        v = v.w if isinstance(v, Copie) else v.fils
        v = v[0] if isinstance(v, list) else v
    # les éléments déjà lus, sans l'englobant encore ouvert
    assert v.w == [1]


def test_renvoi_a_travers_l_englobant_remis():
    # après le __setstate__, un renvoi traverse l'englobant encore ouvert
    liste = [0]
    partage = [7]
    liste.append(Englobe([partage, Copie(liste), partage]))
    lu = _lit(liste, True)
    assert lu[1].fils[2] is lu[1].fils[0] and lu[1].fils[0] == [7]
    assert not _brut(lu)


def test_erreur_pendant_le_setstate(monkeypatch):
    def leve(self, etat):
        raise KeyError("voulu")

    liste = [0]
    liste.append(Englobe(Copie(liste)))
    texte = serializejson.dumps(liste)
    monkeypatch.setattr(Copie, "__setstate__", leve)
    with pytest.raises(Exception, match="voulu"):
        serializejson.loads(texte, authorized_classes=CLASSES)


def _leve(a, b):
    raise KeyError("voulu")


SUR_DEUX = {
    "vide": lambda a, b: (a.clear(), b.clear()),
    "double": lambda a, b: (a.extend(a), b.extend(b)),
    "remplace": lambda a, b: (a.__setitem__(slice(None), ["neuf"]), b.reverse()),
    "leve": _leve,
    "vide puis leve": lambda a, b: (a.clear(), b.clear(), _leve(a, b)),
}


class SurDeux:
    # tient deux listes ancêtres, dont l'élément en cours est un englobant
    geste = "vide"

    def __init__(self, a, b):
        self.a, self.b = a, b

    def __getstate__(self):
        return {"a": self.a, "b": self.b}

    def __setstate__(self, etat):
        self.__dict__.update(etat)
        SUR_DEUX[SurDeux.geste](self.a, self.b)


def _deux_englobants():
    a, b = [1], [2]
    b.append(Englobe(SurDeux(a, b)))
    a.append(Englobe(b))
    a.append(3)
    return a


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("nom", sorted(SUR_DEUX))
def test_plusieurs_englobants_sortis(monkeypatch, nom, rehydrate):
    texte = serializejson.dumps(_deux_englobants())
    monkeypatch.setattr(SurDeux, "geste", nom)

    def lit():
        return serializejson.loads(texte, rehydrate=rehydrate,
                                   authorized_classes=[Englobe, SurDeux])

    if "leve" in nom:
        with pytest.raises(KeyError, match="voulu"):
            lit()
        # l'échec ne laisse rien derrière lui
        monkeypatch.setattr(SurDeux, "geste", "vide")
    lu = lit()
    assert not _brut(lu)
    debut = {"double": [1, 1], "remplace": ["neuf"]}.get(nom, [])
    assert lu[:-2] == debut and lu[-1] == 3
    b = lu[-2].fils
    assert b[:-1] == {"double": [2, 2], "remplace": [2]}.get(nom, [])
    assert type(b[-1]) is Englobe
    assert b[-1].fils.a is lu and b[-1].fils.b is b
