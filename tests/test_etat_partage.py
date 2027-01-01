"""Un état rendu par __getstate__ / __reduce__ et tenu aussi ailleurs reste
LE MÊME dict après relecture, par un renvoi « .__state__ » [DAT-46]."""
import io
import sys
import types

import conftest  # noqa: F401
import pytest
import serializejson
from rapidjson import wait_writes


class Etat:
    def __init__(self, d=None):
        self.d = {"z": 3, "l": [1]} if d is None else d

    def __getstate__(self):
        return self.d

    def __setstate__(self, etat):
        self.d = etat


class Neuf(Etat):
    def __getstate__(self):
        return {"z": self.d["z"]}


class Copie(Etat):
    def __setstate__(self, etat):
        self.d = dict(etat)


class Vide(Etat):
    def __setstate__(self, etat):
        self.d = dict(etat)
        etat.clear()


class Fente:
    __slots__ = ("d",)
    __init__, __getstate__, __setstate__ = (
        Etat.__init__, Etat.__getstate__, Etat.__setstate__)


def fabrique(k):
    o = Reduit.__new__(Reduit)
    o.k = k
    return o


class Reduit(Etat):
    k = 0

    def __reduce__(self):
        return fabrique, (self.k,), self.d


CLASSES = [Etat, Neuf, Copie, Vide, Fente, Reduit, fabrique]
_module = types.ModuleType("etat_partage_essai")
for _c in CLASSES:
    _c.__module__ = _module.__name__
    setattr(_module, _c.__name__, _c)
sys.modules[_module.__name__] = _module

rehydrate = pytest.mark.parametrize("rehydrate", [True, False])
partageuses = pytest.mark.parametrize("cls", [Etat, Fente, Reduit])


def relit(texte, **kw):
    return serializejson.loads(texte, authorized_classes=CLASSES, **kw)


@rehydrate
@partageuses
def test_objet_puis_dict(cls, rehydrate):
    o = cls()
    j = serializejson.dumps([o, o.d, o.d["l"]], indent=None)
    assert '{"$ref": "root[0].__state__"}' in j
    a, d, l = relit(j, rehydrate=rehydrate)
    assert type(a) is cls and a.d == {"z": 3, "l": [1]}
    assert a.d is d and d["l"] is l


@rehydrate
@partageuses
def test_dict_puis_objet(cls, rehydrate):
    o = cls()
    d, a = relit(serializejson.dumps([o.d, o]), rehydrate=rehydrate)
    assert type(a) is cls and a.d is d and d == {"z": 3, "l": [1]}


@rehydrate
@partageuses
def test_deux_objets_un_etat(cls, rehydrate):
    o = cls()
    a, b = relit(serializejson.dumps([o, cls(o.d)]), rehydrate=rehydrate)
    assert a is not b and type(b) is cls
    assert a.d is b.d and a.d == {"z": 3, "l": [1]}


@rehydrate
def test_cle_de_dict_et_imbrication(rehydrate):
    dedans = Etat()
    dehors = Etat({"q": dedans, "r": dedans.d})
    r = relit(serializejson.dumps({"a.b": dehors, "c": [dehors.d, dedans.d]}),
              rehydrate=rehydrate)
    a = r["a.b"]
    assert a.d is r["c"][0]
    assert a.d["q"].d is a.d["r"] is r["c"][1]
    assert r["c"][1] == {"z": 3, "l": [1]}


@rehydrate
def test_setstate_qui_copie_ou_vide(rehydrate):
    """Le dict rendu est celui que __setstate__ a reçu, comme pickle."""
    o = Copie()
    a, d = relit(serializejson.dumps([o, o.d]), rehydrate=rehydrate)
    assert a.d is not d and a.d == d == {"z": 3, "l": [1]}
    o = Vide()
    a, d = relit(serializejson.dumps([o, o.d]), rehydrate=rehydrate)
    assert a.d == {"z": 3, "l": [1]} and d == {}


def test_sans_partage_document_inchange():
    assert serializejson.dumps([Etat(), Neuf(), Reduit()], indent=None) == (
        '[{"__class__":"etat_partage_essai.Etat","z":3,"l":[1]},'
        '{"__class__":"etat_partage_essai.Neuf","z":3},'
        '{"__class__":"etat_partage_essai.fabrique","__init__":0,'
        '"z":3,"l":[1]}]')


@rehydrate
def test_cycle_par_l_etat(rehydrate):
    o = Etat()
    o.d["moi"] = o
    a = relit(serializejson.dumps(o), rehydrate=rehydrate)
    assert a.d["moi"] is a and a.d["z"] == 3


@pytest.mark.parametrize("dotdict", [False, True])
def test_classe_non_autorisee_en_dict(dotdict):
    o = Etat()
    a, d = serializejson.loads(serializejson.dumps([o, o.d]),
                               unauthorized_classes_as_dict=True,
                               dotdict=dotdict)
    assert a["__class__"] == "etat_partage_essai.Etat" and a["z"] == 3
    assert d == {"z": 3, "l": [1]}


@rehydrate
def test_classe_qui_a_perdu_setstate(rehydrate, monkeypatch):
    o = Etat()
    j = serializejson.dumps([o, o.d])
    monkeypatch.delattr(Etat, "__setstate__")
    a, d = relit(j, rehydrate=rehydrate)
    assert a.__dict__ is d and d == {"z": 3, "l": [1]}


@partageuses
def test_fichier_tampon_et_chargement_partiel(cls, tmp_path):
    o = cls()
    chemin = str(tmp_path / "a.json")
    serializejson.dump([o, o.d, cls(o.d)], chemin)
    wait_writes()
    with open(chemin, "rb") as f:
        octets = f.read()
    for source in (chemin, io.BytesIO(octets)):
        a, d, b = serializejson.load(source, authorized_classes=CLASSES)
        assert a.d is d is b.d and d == {"z": 3, "l": [1]}
    partiel = serializejson.load(chemin, authorized_classes=CLASSES,
                                 path="root[2]")
    assert type(partiel) is cls and partiel.d == {"z": 3, "l": [1]}


def test_append_maillons_independants(tmp_path):
    o = Etat()
    chemin = str(tmp_path / "b.json")
    for maillon in ([o, o.d], [o.d], [o]):
        serializejson.append(maillon, chemin)
    wait_writes()
    lu = serializejson.load(chemin, authorized_classes=CLASSES)
    assert lu[0][0].d is lu[0][1]
    assert lu[1][0] == lu[2][0].d == {"z": 3, "l": [1]}


class Lecteur(Reduit):
    """Son __setstate__ lève, ou relit avec le décodeur qui le lit."""
    decodeur = interieur = None

    def __reduce__(self):
        return fabrique_lecteur, (self.k,), self.d

    def __setstate__(self, etat):
        if "leve" in etat:
            raise ValueError("leve")
        self.d = etat
        if "relit" in etat:
            self.lu = self.decodeur.loads(self.interieur)


def fabrique_lecteur(k):
    o = Lecteur.__new__(Lecteur)
    o.k = k
    return o


class EtatListe:
    def __init__(self, v=None):
        self.v = v

    def __reduce__(self):
        return EtatListe, (0,), [self.v]

    def __setstate__(self, etat):
        self.v = etat[0]


for _c in (Lecteur, fabrique_lecteur, EtatListe):
    _c.__module__ = _module.__name__
    setattr(_module, _c.__name__, _c)
    CLASSES.append(_c)


@rehydrate
def test_decodeur_reutilise_apres_une_erreur(rehydrate):
    o = Lecteur({"leve": 1})
    decodeur = serializejson.Decoder(authorized_classes=CLASSES,
                                     rehydrate=rehydrate)
    with pytest.raises(ValueError, match="leve"):
        decodeur.loads(serializejson.dumps([o, o.d]))
    assert decodeur.loads(serializejson.dumps(EtatListe(5))).v == 5


@rehydrate
def test_setstate_qui_relit_avec_le_meme_decodeur(rehydrate, monkeypatch):
    decodeur = serializejson.Decoder(authorized_classes=CLASSES,
                                     rehydrate=rehydrate)
    monkeypatch.setattr(Lecteur, "decodeur", decodeur)
    o, dedans = Lecteur({"relit": 1}), Lecteur({"z": 2})
    for interieur in (EtatListe(5), [dedans, dedans.d]):
        monkeypatch.setattr(Lecteur, "interieur",
                            serializejson.dumps(interieur))
        a, d = decodeur.loads(serializejson.dumps([o, o.d]))
        assert a.d is d and d == {"relit": 1}
        if isinstance(interieur, list):
            assert a.lu[0].d is a.lu[1] and a.lu[1] == {"z": 2}
        else:
            assert a.lu.v == 5
