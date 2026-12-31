"""Une classe dérivée de dict ou de list garde ses éléments [DAT-31]."""
import pickle
from collections import OrderedDict, defaultdict, deque

import pytest

import conftest  # noqa: F401  (épingle le module compilé des sources)
import serializejson


class Dico(dict):
    pass


class Liste(list):
    pass


class DicoASlots(dict):
    __slots__ = ("note",)


class DicoAEtat(dict):
    def __getstate__(self):
        return {"vu": True}

    def __setstate__(self, state):
        self.etat = state


class Ordonne(OrderedDict):
    pass


class File(deque):
    pass


class ParCle(dict):
    """recette courante : attribut absent = clé, KeyError si elle manque"""
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


class ParCleOuRien(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class ParCleASlots(ParCle):
    __slots__ = ()


class Boite:
    pass


class ListeAUpdate(list):
    def update(self, valeur):
        self.vu = valeur


class DicoParArgument(dict):
    def __reduce__(self):
        return DicoParArgument, (dict(self),)


class Table:
    # ni dict ni list, mais ses éléments sortent par __reduce__
    def __init__(self):
        self.d = {}

    def __setitem__(self, cle, valeur):
        self.d[cle] = valeur

    def update(self, valeurs):
        self.d.update(valeurs)

    def __reduce__(self):
        return Table, (), None, None, iter(self.d.items())


CLASSES = [ParCle, ParCleOuRien, ParCleASlots, ListeAUpdate, DicoParArgument, Table, Dico, Liste, DicoASlots, DicoAEtat, Ordonne, File, Boite]


def avec(objet, **attributs):
    for nom, valeur in attributs.items():
        setattr(objet, nom, valeur)
    return objet


def contenu(objet):
    return (type(objet), list(objet.items()) if isinstance(objet, dict) else list(objet),
            getattr(objet, "__dict__", None), getattr(objet, "note", None))


CAS = {
    "dict": lambda: Dico(a=1, b=[2]),
    "dict vide": lambda: Dico(),
    "dict clés non-str": lambda: Dico({1: 2, "1": 3, (4, 5): 6}),
    "dict clés réservées": lambda: Dico({"__class__": 1, "$ref": 2, "__items__": 3}),
    "dict et attributs": lambda: avec(Dico(a=1), x=2),
    "attribut de même nom": lambda: avec(Dico(x=1), x=2),
    "list": lambda: Liste([1, [2], "a"]),
    "list vide": lambda: Liste(),
    "list et attributs": lambda: avec(Liste([1]), x=2),
    "list à méthode update": lambda: ListeAUpdate([1]),
    "slots": lambda: avec(DicoASlots(a=1), note=2),
    "getstate": lambda: DicoAEtat(a=1),
    "OrderedDict et attributs": lambda: avec(Ordonne(a=1), x=2),
    "imbriqués": lambda: Dico(a=Dico(b=Liste([Dico(c=1)]))),
}


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("dans", ["racine", "liste", "attribut"])
@pytest.mark.parametrize("nom", CAS)
def test_aller_retour(nom, dans, rehydrate):
    objet = CAS[nom]()
    document = {"racine": objet, "liste": [objet], "attribut": avec(Boite(), c=objet)}[dans]
    texte = serializejson.dumps(document)
    relu = serializejson.loads(texte, authorized_classes=CLASSES, rehydrate=rehydrate)
    relu = {"racine": lambda: relu, "liste": lambda: relu[0], "attribut": lambda: relu.c}[dans]()
    assert contenu(relu) == contenu(pickle.loads(pickle.dumps(objet)))
    assert contenu(relu)[:2] == contenu(objet)[:2]


@pytest.mark.parametrize("sort_keys", [True, False])
def test_forme_ecrite(sort_keys):
    # la même que celle d'OrderedDict et de deque : "__items__"
    nom = Dico.__module__ + ".Dico"
    assert serializejson.dumps(Dico(a=1), indent=None, sort_keys=sort_keys) == (
        '{"__class__":"%s","__items__":{"a":1}}' % nom)


@pytest.mark.parametrize("rehydrate", [True, False])
def test_partages_et_cycles(rehydrate):
    x = [1]
    d = Dico(a=x)
    d.soi = d
    d["moi"] = d
    liste = Liste([x, d])
    liste.append(liste)
    relu = serializejson.loads(serializejson.dumps([liste, x, d]),
                               authorized_classes=CLASSES, rehydrate=rehydrate)
    rliste, rx, rd = relu
    assert rliste[0] is rx and rliste[1] is rd and rliste[2] is rliste
    assert rd["a"] is rx and rd["moi"] is rd and rd.soi is rd


@pytest.mark.parametrize("fabrique, vivant", [
    (lambda: Dico(a=[1]), lambda: Dico(b=2)),
    (lambda: avec(Dico(a=[1]), x=1), lambda: avec(Dico(b=2), x=0)),
    (lambda: Liste([1]), lambda: Liste([2, 3])),
    (lambda: Ordonne(a=1), lambda: Ordonne(b=2)),
    (lambda: File([1]), lambda: File([2, 3])),
    (lambda: Dico(), lambda: Dico(b=2)),
    (lambda: Liste(), lambda: Liste([2])),
    (lambda: Ordonne(), lambda: Ordonne(b=2)),
    (lambda: Dico(a=Boite()), lambda: Dico(b=2)),
])
@pytest.mark.parametrize("dans", ["racine", "attribut"])
def test_mise_a_jour_d_un_objet_vivant(fabrique, vivant, dans):
    # mode update (rehydrate=False) : contenu remplacé, même objet, et pas
    # d'attribut « __items__ » de trop
    objet, cible = fabrique(), vivant()
    source, racine = objet, cible
    if dans == "attribut":
        source, racine = avec(Boite(), c=objet), avec(Boite(), c=cible)
    serializejson.loads(serializejson.dumps(source), obj=racine, rehydrate=False,
                        authorized_classes=CLASSES, updatables_classes=CLASSES)
    assert "__items__" not in cible.__dict__
    attendu, obtenu = contenu(objet), contenu(cible)
    if any(type(v) is Boite for v in getattr(objet, "values", list)()):
        assert type(cible["a"]) is Boite and len(cible) == 1
    else:
        assert obtenu == attendu


def test_fichier_et_iteration(tmp_path):
    chemin = str(tmp_path / "d.json")
    objets = [Dico(a=1), Liste([1, 2]), avec(Dico(b=2), x=3)]
    serializejson.dump(objets, chemin)
    attendu = [contenu(o) for o in objets]
    relus = serializejson.load(chemin, authorized_classes=CLASSES)
    assert [contenu(o) for o in relus] == attendu
    assert [contenu(o) for o in serializejson.load(
        chemin, authorized_classes=CLASSES, iterator=True)] == attendu


def test_ancien_document_sans_elements():
    nom = Dico.__module__ + ".Dico"
    relu = serializejson.loads('{"__class__":"%s"}' % nom, authorized_classes=CLASSES)
    assert type(relu) is Dico and relu == {}


@pytest.mark.parametrize("fabrique, vivant", [
    (lambda: deque([1, 2]), lambda: deque([3])),
    (lambda: deque([1, 2], 5), lambda: deque([3], 5)),
    (lambda: defaultdict(list, a=1), lambda: defaultdict(list, b=2)),
    (lambda: OrderedDict(a=1), lambda: OrderedDict(b=2)),
])
@pytest.mark.parametrize("dans", [lambda o: [o], lambda o: {"c": o}, lambda o: avec(Boite(), c=o)])
def test_mise_a_jour_des_types_exacts(fabrique, vivant, dans):
    racine = dans(vivant())
    relu = serializejson.loads(
        serializejson.dumps(dans(fabrique())), obj=racine, rehydrate=False, authorized_classes=CLASSES,
        updatables_classes=CLASSES + [list, dict, deque, defaultdict, OrderedDict])
    c = relu.c if type(relu) is Boite else relu[0] if type(relu) is list else relu["c"]
    assert type(c) is type(fabrique()) and c == fabrique()


def test_mise_a_jour_contenu_transmis_autrement():
    # pas de "__items__" : le contenu est dans les arguments du constructeur [DAT-37]
    vivant = DicoParArgument(b=2)
    serializejson.loads(serializejson.dumps(DicoParArgument(a=1)), obj=vivant, rehydrate=False,
                        authorized_classes=CLASSES, updatables_classes=CLASSES)
    assert vivant == {"a": 1}
    table, autre = Table(), Table()
    table["a"], autre["b"] = 1, 2
    serializejson.loads(serializejson.dumps(table), obj=autre, rehydrate=False,
                        authorized_classes=CLASSES, updatables_classes=CLASSES)


@pytest.mark.parametrize("classe", [ParCle, ParCleOuRien, ParCleASlots])
@pytest.mark.parametrize("dans", [lambda o: o, lambda o: [o, o], lambda o: {"c": o}, lambda o: avec(Boite(), c=o)])
def test_attribut_absent_rendu_par_une_cle(classe, dans):
    # les méthodes spéciales se cherchent sur la classe, pas par __getattr__
    def seul(racine):
        return racine.c if type(racine) is Boite else racine[0] if type(racine) is list \
            else racine["c"] if type(racine) is dict else racine
    source = classe(a=[1], b=2)
    texte = serializejson.dumps(dans(source))
    vivant = classe(z=3)
    relus = [serializejson.loads(texte, authorized_classes=CLASSES, rehydrate=rehydrate)
             for rehydrate in (True, False)]
    relus += [serializejson.loads(texte, obj=dans(vivant), authorized_classes=CLASSES, rehydrate=rehydrate,
                                  updatables_classes=CLASSES + [list, dict])
              for rehydrate in (True, False)]
    for relu in relus:
        assert type(seul(relu)) is classe and seul(relu) == {"a": [1], "b": 2}


@pytest.mark.parametrize("classe", [ParCle, ParCleOuRien])
def test_attribut_absent_rendu_par_une_cle_avec_etat(classe):
    source = classe(a=1)
    source.__dict__["x"] = 5
    texte = serializejson.dumps([source])
    vivant = classe(z=3)
    for relu in (serializejson.loads(texte, authorized_classes=CLASSES),
                 serializejson.loads(texte, authorized_classes=CLASSES, rehydrate=False),
                 serializejson.loads(texte, obj=[vivant], authorized_classes=CLASSES, rehydrate=False,
                                     updatables_classes=CLASSES + [list])):
        assert relu[0].__dict__.get("x", relu[0].get("x")) == 5 and relu[0]["a"] == 1
