"""Renvois $ref vers des arguments de constructeur, et dérivés de dict ou de
list relus dans un vivant [DAT-28, DAT-30, DAT-32, DAT-33, DAT-34]."""
import re
from collections import Counter, OrderedDict, defaultdict, deque

import pytest

import conftest  # noqa: F401  (épingle le module compilé des sources)
import serializejson


class Paire:
    def __init__(self, a=None, b=None):
        self.a = a
        self.b = b
        # le constructeur ne reçoit jamais le renvoi lui-même
        assert not (isinstance(b, dict) and "$ref" in b)

    def __reduce__(self):
        return Paire, (self.a, self.b)


class Muet:
    """ses arguments ne se retrouvent dans aucun attribut"""

    def __init__(self, a, b):
        self._vu = (a, b)

    def __reduce__(self):
        return Muet, self._vu


class Dico(dict):
    pass


class Liste(list):
    pass


class Ordonne(OrderedDict):
    pass


class Compte(Counter):
    pass


class File(deque):
    pass


class DicoNumerote(dict):
    def __init__(self, n):
        super().__init__()
        self.n = n

    def __reduce__(self):
        return DicoNumerote, (self.n,), None, None, iter(self.items())


class Suite:
    """des éléments, sans être un dict ni une list"""

    def __init__(self):
        self.elements = []

    def append(self, x):
        self.elements.append(x)

    def extend(self, x):
        self.elements.extend(x)

    def __reduce__(self):
        return Suite, (), None, iter(self.elements)


class Boite:
    pass


CLASSES = [Paire, Muet, Dico, Liste, Ordonne, Compte, File, DicoNumerote,
           Suite, Boite]
MODES = {
    "defaut": {},
    "sans_rehydrate": {"rehydrate": False},
    "dotdict": {"dotdict": True},
}


def _paire_simple(a):
    return Paire(a, a)


def _paire_dedans(a):
    return Paire(a, [a, {"k": a}])


def _paire_profonde(a):
    return Paire(Paire(a, a), a)


def _voisins(a):
    return [Paire(a, 1), a, Paire(1, a)]


def _defaultdict(a):
    return defaultdict(list, {"k": a, "t": defaultdict(list, {"m": a})})


def _cle_tuple(a):
    return {(1, 2): [(a,), a]}


def _cle_tuple_dict(a):
    return {(1, (2, "x")): {"m": a}, "n": a}


def _cle_classe(a):
    d = {"__class__": [3], "a": a}
    return {"x": d, "y": d}


def _cle_classe_liste(a):
    d = {"__class__": [3], "a": a}
    return [d, d]


FORMES = [_paire_simple, _paire_dedans, _paire_profonde, _voisins,
          _defaultdict, _cle_tuple, _cle_tuple_dict, _cle_classe,
          _cle_classe_liste]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("racine", ["nue", "liste", "dict"])
@pytest.mark.parametrize("forme", FORMES, ids=lambda f: f.__name__[1:])
def test_document_relu_a_l_identique(forme, racine, mode):
    # le second dumps redonne le texte : mêmes valeurs ET mêmes partages
    doc = forme([2])
    doc = {"nue": doc, "liste": [0, doc], "dict": {"d": doc}}[racine]
    texte = serializejson.dumps(doc, indent=None)
    assert "$ref" in texte
    relu = serializejson.loads(texte, authorized_classes=CLASSES, **MODES[mode])
    rendu = serializejson.dumps(relu, indent=None)
    if mode == "dotdict":   # un dotdict s'écrit root.x, un dict root['x']
        rendu = re.sub(
            r'"\$ref": "(?:[^"\\]|\\.)*"',
            lambda m: re.sub(r"\.([a-z]\w*)", r"['\1']", m.group()), rendu)
    assert rendu == texte


@pytest.mark.parametrize("mode", MODES)
def test_argument_partage_est_le_meme_objet(mode):
    a = [1]
    relu = serializejson.loads(serializejson.dumps([Muet(a, a), a]),
                               authorized_classes=CLASSES, **MODES[mode])
    assert relu[0]._vu[0] is relu[0]._vu[1] is relu[1] == [1]


def test_defaultdict_imbrique_garde_sa_fabrique():
    y = [1]
    doc = [defaultdict(list, {"k": y, "t": defaultdict(list, {"m": y})})]
    relu = serializejson.loads(serializejson.dumps(doc))
    dedans = relu[0]["t"]
    assert dedans.default_factory is list and dict(dedans) == {"m": [1]}
    assert dedans["m"] is relu[0]["k"]


@pytest.mark.parametrize("mode", ["defaut", "sans_rehydrate"])
def test_cle_et_attribut_de_meme_nom(mode):
    cle, attribut = [1], [2]
    d = Dico(x=cle)
    d.x = attribut
    relu = serializejson.loads(serializejson.dumps([d, cle, attribut]),
                               authorized_classes=CLASSES, **MODES[mode])
    assert relu[1:] == [[1], [2]]
    assert relu[0]["x"] is relu[1] and relu[0].x is relu[2]


def test_argument_partage_dans_un_flux(tmp_path):
    f = str(tmp_path / "f.json")
    a, b = [2], [2]
    serializejson.dump([Paire(a, a), Paire(b, [b])], f)
    serializejson.rapidjson.wait_writes()
    un, deux = serializejson.load(f, iterator=True, authorized_classes=CLASSES)
    assert un.a is un.b and deux.b[0] is deux.a == [2]


def test_mise_a_jour_avec_renvoi_dans_un_tuple():
    # un renvoi résolu en C laissait un ancêtre de trop dans la pile
    a = [1]
    b = Boite()
    b.x = (Dico(a=a, b=a),)
    vivant = Boite()
    vivant.x = None
    relu = serializejson.loads(serializejson.dumps(b), obj=vivant,
                               authorized_classes=CLASSES, rehydrate=False,
                               updatables_classes=[Boite])
    assert type(relu.x[0]) is Dico and dict(relu.x[0]) == {"a": [1], "b": [1]}


# ---------------------------------------------------------------- vivants

def _remplit(objet, valeurs):
    if isinstance(objet, dict):
        objet.update({v: 1 for v in valeurs})
    else:
        objet.extend(valeurs)
    return objet


def _contenu(objet):
    if isinstance(objet, Suite):
        return objet.elements
    return dict(objet) if isinstance(objet, dict) else list(objet)


FABRIQUES = {"Dico": Dico, "Liste": Liste, "Ordonne": Ordonne, "File": File,
             "DicoNumerote": lambda: DicoNumerote(3)}


@pytest.mark.parametrize("updatables", [None, CLASSES])
@pytest.mark.parametrize("place", ["racine", "attribut"])
@pytest.mark.parametrize("neufs", [[], ["b", "c"]], ids=["vide", "plein"])
@pytest.mark.parametrize("nom", FABRIQUES)
def test_conteneur_vivant_plein_remplace(nom, neufs, place, updatables):
    ecrit = _remplit(FABRIQUES[nom](), neufs)
    vivant = _remplit(FABRIQUES[nom](), ["a", "b"])
    if place == "racine":
        doc, obj = ecrit, vivant
    else:
        doc, obj = Boite(), Boite()
        doc.x, obj.x = ecrit, vivant
    relu = serializejson.loads(serializejson.dumps(doc), obj=obj,
                               authorized_classes=CLASSES,
                               updatables_classes=updatables)
    relu = relu if place == "racine" else relu.x
    assert type(relu) is type(ecrit) and _contenu(relu) == _contenu(ecrit)
    # le vivant n'est pas vidé : une lecture en échec ne perd rien
    assert relu is not vivant and len(vivant) == 2


@pytest.mark.parametrize("nom", FABRIQUES)
def test_lecture_en_echec_garde_le_conteneur_vivant(nom):
    doc, obj = Boite(), Boite()
    doc.x = _remplit(FABRIQUES[nom](), ["c"])
    doc.y = 1
    vivant = obj.x = _remplit(FABRIQUES[nom](), ["a", "b"])
    texte = serializejson.dumps(doc, indent=None)
    with pytest.raises(ValueError):
        serializejson.loads(texte[:texte.index('"y"')], obj=obj,
                            authorized_classes=CLASSES)
    assert obj.x is vivant and len(vivant) == 2


class ListeArgument(list):
    # son contenu est un argument : la vider après adoption le perdrait
    def __init__(self, valeurs=()):
        super().__init__(valeurs)
        self.valeurs = list(valeurs)

    def __reduce__(self):
        return ListeArgument, (self.valeurs,)


@pytest.mark.parametrize("place", ["racine", "attribut"])
def test_contenu_en_argument_garde(place):
    doc, obj = ListeArgument([1, 2]), ListeArgument([1, 2])
    if place == "attribut":
        d, o = Boite(), Boite()
        d.x, o.x = doc, obj
        doc, obj = d, o
    relu = serializejson.loads(serializejson.dumps(doc), obj=obj,
                               authorized_classes=CLASSES + [ListeArgument])
    assert list(relu if place == "racine" else relu.x) == [1, 2]


def test_meme_vivant_a_deux_places():
    doc, obj = Boite(), Boite()
    doc.x, doc.y = Liste([1]), Liste([2])
    obj.x = obj.y = Liste([0])
    relu = serializejson.loads(serializejson.dumps(doc), obj=obj,
                               authorized_classes=CLASSES)
    assert (list(relu.x), list(relu.y)) == ([1], [2])


@pytest.mark.parametrize("updatables", [None, CLASSES])
@pytest.mark.parametrize("fabrique", [Compte, Suite])
def test_conteneur_non_adoptable_reconstruit(fabrique, updatables):
    # Counter : son contenu est un argument ; Suite : on ne sait pas la vider
    doc, obj = Boite(), Boite()
    doc.x, obj.x = _remplit(fabrique(), ["b"]), _remplit(fabrique(), ["a"])
    relu = serializejson.loads(serializejson.dumps(doc), obj=obj,
                               authorized_classes=CLASSES,
                               updatables_classes=updatables)
    assert type(relu.x) is fabrique and _contenu(relu.x) == _contenu(doc.x)


class DicoSansTaille(dict):
    def __len__(self):
        return 0


@pytest.mark.parametrize("updatables", [None, [DicoSansTaille]])
def test_taille_reelle_du_vivant(updatables):
    doc, vivant = DicoSansTaille(), DicoSansTaille({"a": 1})
    doc.z = 1
    relu = serializejson.loads(serializejson.dumps(doc), obj=vivant,
                               authorized_classes=[DicoSansTaille],
                               updatables_classes=updatables)
    assert list(relu) == [] and relu.z == 1


class Neuf:
    def __new__(cls, a, b):
        obj = object.__new__(cls)
        obj.ab = (a, b)
        return obj

    def __getnewargs__(self):
        return self.ab


class Plus:
    """garde tous ses arguments, sous un nom que l'écrivain ne retrouve pas"""

    def __init__(self, *args):
        self._v = args

    def __reduce__(self):
        return Plus, self._v


def _lit_bloc(texte, rehydrate, chemin):
    return serializejson.loads(texte, authorized_classes=[Plus, Neuf],
                               rehydrate=rehydrate)


def _lit_flux(texte, rehydrate, chemin):
    chemin.write_text(texte)
    with open(chemin, "rb") as flux:
        return serializejson.load(flux, authorized_classes=[Plus, Neuf],
                                  rehydrate=rehydrate)


def _lit_iter(texte, rehydrate, chemin):
    chemin.write_text(texte)
    return list(serializejson.load(str(chemin), iterator=True,
                                   authorized_classes=[Plus, Neuf],
                                   rehydrate=rehydrate))


CHAMPS = ["__class__", "__init__", "__new__", "__items__", "__state__"]


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("lit", [_lit_bloc, _lit_flux, _lit_iter])
@pytest.mark.parametrize("fabrique", [Plus, Neuf])
@pytest.mark.parametrize("voisin", [False, True])
@pytest.mark.parametrize("cle", CHAMPS)
def test_cle_qui_porte_le_nom_d_un_champ(cle, voisin, fabrique, lit, rehydrate,
                                         tmp_path):
    a = [1]
    d = {cle: fabrique(a, a)}
    if voisin:                      # le dict s'écrit alors en enveloppe
        d.setdefault("__class__", 3)
        d[2] = 0
    relu = lit(serializejson.dumps([7, d]), rehydrate, tmp_path / "x.json")
    x, y = (relu[1][cle]._v if fabrique is Plus else relu[1][cle].ab)
    assert x == [1] and x is y
    assert set(relu[1]) == set(d)


@pytest.mark.parametrize("rehydrate", [True, False])
def test_fabriques_sous_la_cle_class(rehydrate):
    doc = [{"__class__": [defaultdict(list, x=1), defaultdict(list, x=2)]}]
    relu = serializejson.loads(serializejson.dumps(doc), rehydrate=rehydrate)
    assert relu == doc
    assert [d.default_factory for d in relu[0]["__class__"]] == [list, list]


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("cle", ["__init__", "__new__", "__items__"])
def test_renvoi_vers_la_cle_d_un_dict_ferme(cle, rehydrate):
    # « root[0].__init__ » : la clé du dict, pas les arguments d'un objet
    partage = {"a": 1}
    doc = [{"__class__": 3, cle: partage}, partage, [partage]]
    relu = serializejson.loads(serializejson.dumps(doc), rehydrate=rehydrate)
    assert relu == doc and relu[0][cle] is relu[1] is relu[2][0]


def test_flux_ne_garde_pas_la_charge_des_tableaux(tmp_path):
    # un flux ne se relit pas : les arguments y sont gardés, sauf ceux
    # qu'aucun renvoi ne peut viser
    np = pytest.importorskip("numpy")
    import tracemalloc
    chemin = tmp_path / "x.json"
    n, taille = 12, 1 << 20
    chemin.write_text(serializejson.dumps(
        [np.random.default_rng(i).bytes(taille) for i in range(n)]
        + [np.random.default_rng(i).random(taille // 8) for i in range(n)]))
    tracemalloc.start()
    try:
        with open(chemin, "rb") as flux:
            relu = serializejson.load(flux)
        pic = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert len(relu) == 2 * n
    assert pic < 1.4 * 2 * n * taille


class Boite:
    pass


def _boite(**attributs):
    boite = Boite()
    boite.__dict__.update(attributs)
    return boite


@pytest.mark.parametrize("fabrique", [
    lambda: {"r": {b"a": 1, "__class__": Paire(1)}, "b": Paire(0, 0)},
    lambda: {"r": {b"a": {b"a": 2, "__class__": Paire(1)}, "c": Paire(0)}},
    lambda: [{b"a": Paire(0), "__class__": Paire([1])}],
    lambda: [{"__class__": "dict", "k": 1}] * 2,
    lambda: dict.fromkeys("ab", {"__class__": "str", "k": 1}),
], ids=["valeur", "imbrique", "liste", "partage", "partage_dict"])
def test_mise_a_jour_d_un_dict_a_cle_class(fabrique):
    # un vrai dict ayant une clé "__class__", déjà recréé, était repris pour
    # une enveloppe
    texte = serializejson.dumps(_boite(v=fabrique()))
    vivant = _boite(v=None)
    relu = serializejson.loads(texte, obj=vivant, rehydrate=False,
                               authorized_classes=[Boite, Paire],
                               updatables_classes=[Boite])
    assert relu is vivant and serializejson.dumps(relu) == texte


@pytest.mark.parametrize("fabrique", [
    lambda: [Dico(x=_boite(x=1, y=2))],
    lambda: [{"1": {"2": _boite(x=5)}}],
    lambda: [Paire([_boite(x=6)], {"a": [_boite(x=7)]})],
], ids=["derive", "dicts", "arguments"])
def test_mise_a_jour_recree_a_toute_profondeur(fabrique):
    # un objet modifiable sous un dict intermédiaire restait un dict
    texte = serializejson.dumps(_boite(v=fabrique()))
    vivant = _boite(v=None)
    relu = serializejson.loads(texte, obj=vivant, rehydrate=False,
                               authorized_classes=[Boite, Paire, Dico],
                               updatables_classes=[Boite])
    assert relu is vivant and serializejson.dumps(relu) == texte
