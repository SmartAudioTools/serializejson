"""Mise à jour d'un objet existant (obj=, rehydrate=False) : partages,
arguments de constructeur et contenu des dérivés [DAT-36] [DAT-37] [DAT-41]."""
import datetime
from collections import Counter, OrderedDict, defaultdict, deque

import pytest

import conftest  # noqa: F401
import serializejson


class A:
    pass


class Simple:
    pass


class K:
    def __init__(self, a):
        self.p = a

    def __reduce__(self):
        return K, (self.p,)


class M:
    def __init__(self, *a):
        self._v = a

    def __reduce__(self):
        return M, self._v


class N:
    def __new__(cls, a):
        self = object.__new__(cls)
        self.a = a
        return self

    def __getnewargs__(self):
        return (self.a,)


class File(deque):
    pass


class Compte(Counter):
    pass


CLASSES = [A, Simple, K, M, N, File, Compte]
CONTENEURS = [list, dict, set, deque, defaultdict, OrderedDict, Counter]


def objet(**attributs):
    o = A()
    o.__dict__.update(attributs)
    return o


def simple(**attributs):
    o = Simple()
    o.__dict__.update(attributs)
    return o


def maj(source, vivant, updatables=CLASSES + CONTENEURS):
    texte = serializejson.dumps(source)
    rendu = serializejson.loads(
        texte, obj=vivant, authorized_classes=CLASSES,
        updatables_classes=updatables, rehydrate=False)
    assert rendu is vivant
    return rendu


@pytest.mark.parametrize("updatables", [[], CLASSES, CLASSES + CONTENEURS])
@pytest.mark.parametrize("avant", [
    lambda: {},
    lambda: {"c": simple(a=8), "d": simple(a=9)},
    lambda: dict.fromkeys("cd", simple(a=7)),
])
def test_objet_partage_reste_un_seul_objet(updatables, avant):
    partage = simple(a=1)
    o = maj(objet(c=partage, d=partage), objet(**avant()), updatables)
    assert o.c is o.d
    assert vars(o.c) == {"a": 1}


def test_objets_distincts_ne_sont_pas_confondus():
    # le vivant partageait, le document non
    o = maj(objet(c=simple(a=1), d=simple(a=2)),
            objet(**dict.fromkeys("cd", simple(a=7))))
    assert o.c is not o.d
    assert (o.c.a, o.d.a) == (1, 2)


@pytest.mark.parametrize("fabrique", [
    lambda: (lambda d: [{"__class__": d}, M(d)])({"x": 6}),
    lambda: (lambda d: [d, M(d)])({"x": 6}),
])
def test_partage_avec_un_argument(fabrique):
    premier, second = maj(objet(v=fabrique()), objet(v=fabrique())).v
    assert second._v == ({"x": 6},)
    assert second._v[0] is premier.get("__class__", premier)


def test_objet_a_arguments_partage():
    m = M(File([4]), 1)
    o = maj(objet(v=[m, m]), objet())
    assert o.v[0] is o.v[1]
    assert type(o.v[0]._v[0]) is File and list(o.v[0]._v[0]) == [4]


def test_cle_encodee_d_un_dict():
    # la clé "__class__" d'un dict est écrite encodée dans le document
    k = K(3)
    o = maj(objet(v={"__class__": k, 2: k}), objet())
    assert o.v[2] is o.v["__class__"]
    assert o.v[2].p == 3


@pytest.mark.parametrize("updatables", [[], CLASSES + CONTENEURS])
def test_cycles(updatables):
    source = objet(c=simple())
    source.c.pere = source
    source.c.moi = source.c
    o = maj(source, objet(c=simple(pere=None)), updatables)
    assert o.c.pere is o
    assert o.c.moi is o.c


def test_new_ne_devient_pas_un_attribut():
    o = maj(objet(v=N(5)), objet(v=N(4)))
    assert vars(o.v) == {"a": 5}


@pytest.mark.parametrize("cle", ["rehydrate", "maj"])
@pytest.mark.parametrize("valeur", [0, "", False, None, 0.0, [], {}, 5])
def test_argument_vide_ou_nul(cle, valeur):
    # 0, "", False et None passaient pour une absence d'argument [DAT-41]
    texte = serializejson.dumps(objet(v=K(valeur)))
    vivant = objet(v=K(3))
    options = {} if cle == "rehydrate" else dict(
        rehydrate=False, updatables_classes=CLASSES)
    o = serializejson.loads(
        texte, obj=vivant, authorized_classes=CLASSES, **options)
    assert o is vivant
    assert o.v.p == valeur and type(o.v.p) is type(valeur)


def test_argument_none_sans_rehydrate():
    texte = serializejson.dumps(K(None))
    k = serializejson.loads(texte, authorized_classes=[K], rehydrate=False)
    assert k.p is None


def test_vivant_garde_quand_ses_arguments_sont_ceux_du_document():
    k = N(5)
    o = maj(objet(v=N(5)), objet(v=k))
    assert o.v is k


@pytest.mark.parametrize("avant, apres", [
    ({1, 2}, {3}), (Compte("aab"), Compte("bcc")), (File([1, 2]), File([3])),
])
def test_contenu_remplace_dans_le_meme_objet(avant, apres):
    o = maj(objet(v=apres), objet(v=avant))
    assert o.v is avant
    assert o.v == apres


def test_racine_sans_updatables():
    # l'objet passé était rendu intact, le document ignoré en silence
    o = maj(objet(a=1), objet(a=0, b=2), updatables=[])
    assert vars(o) == {"a": 1}


def test_liste_modifiable_remplacee():
    vivante = [0, 1]
    o = maj(objet(v=[1, simple(a=2)]), objet(v=vivante))
    assert o.v is vivante
    assert o.v[0] == 1 and o.v[1].a == 2 and len(o.v) == 2


# Adoption du vivant au fil de la lecture (rehydrate, défaut) [DAT-40]


def relu(source, vivant, **options):
    return serializejson.loads(serializejson.dumps(source), obj=vivant,
                               authorized_classes=CLASSES, **options)


@pytest.mark.parametrize("options", [{}, {"updatables_classes": CLASSES}])
def test_argument_de_la_meme_classe(options):
    # l'objet intérieur prenait la place de l'extérieur : K(K(K(0)))
    def fabrique():
        k = K(K(0))
        k.p.e = 3
        k.e = 1
        return objet(v=k)

    o = relu(fabrique(), fabrique(), **options)
    assert type(o.v.p) is K and o.v.p.p == 0


@pytest.mark.parametrize("options", [{}, {"updatables_classes": CLASSES}])
@pytest.mark.parametrize("fabrique", [
    lambda: simple(a=1), lambda: K(1), lambda: N(1)])
def test_vivant_partage_lu_en_deux_objets(fabrique, options):
    o = relu(objet(c=fabrique(), d=fabrique()),
             objet(**dict.fromkeys("cd", fabrique())), **options)
    assert o.c is not o.d
    assert vars(o.c) == vars(o.d) == vars(fabrique())


@pytest.mark.parametrize("options", [{}, {"updatables_classes": CLASSES}])
def test_argument_partage_garde_son_partage(options):
    def fabrique():
        d = {"x": 6}
        return objet(c=d, v=M(d, 1))

    o = relu(fabrique(), fabrique(), **options)
    assert o.v._v[0] is o.c


def test_dict_a_cle_tuple_dans_un_vivant():
    # la clé (6, 4) passait pour un pas (slot, classe) de la recherche
    def fabrique():
        return objet(v={2: K(3), (6, 4): simple(a=(7, K(3)))})

    o = relu(fabrique(), fabrique())
    assert o.v[6, 4].a[1].p == 3


def test_registre_des_adoptes_efface():
    decodeur = serializejson.Decoder(authorized_classes=CLASSES)
    texte = serializejson.dumps(objet(v=simple(a=1)))
    vivant = objet(v=simple(a=2))
    garde = vivant.v
    for _ in range(2):
        assert decodeur.loads(texte, obj=vivant).v is garde
        assert decodeur._adoptes is None


@pytest.mark.parametrize("cle", [(6, 4), 1.5, None, b"x"])
def test_cle_de_dict_non_str_sur_un_vivant_sans_dict(cle):
    # le vivant n'a pas de dict à cet endroit : la clé était lue en attribut
    def fabrique():
        return {cle: simple(a=K(3))}

    o = relu(objet(v=fabrique()), objet(v=simple(a=1)),
             updatables_classes=CLASSES)
    assert o.v[cle].a.p == 3


class ASlot:
    __slots__ = ("_v",)

    def __init__(self, v):
        self._v = v

    def __reduce__(self):
        return type(self), (self._v,)


class ASlotEtDict(ASlot):
    pass


class Figee(ASlot):
    __slots__ = ()

    def __init__(self, v):
        object.__setattr__(self, "_v", v)

    def __setattr__(self, nom, valeur):
        raise AttributeError(nom)


class Jour(datetime.date):
    pass


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", [ASlot, ASlotEtDict, Figee])
def test_racine_a_slots_recoit_les_arguments(classe, rehydrate):
    vivant = classe(2)
    o = serializejson.loads(serializejson.dumps(classe(1)), obj=vivant,
                            rehydrate=rehydrate, authorized_classes=[classe])
    assert o is vivant and o._v == 1


@pytest.mark.parametrize("rehydrate", [True, False])
def test_racine_d_un_type_compile_est_rendue_neuve(rehydrate):
    vivant = Jour(2020, 1, 1)
    o = serializejson.loads(serializejson.dumps(Jour(2021, 2, 3)), obj=vivant,
                            rehydrate=rehydrate, authorized_classes=[Jour])
    assert o == Jour(2021, 2, 3) and type(o) is Jour
    assert vivant == Jour(2020, 1, 1)


@pytest.mark.parametrize("neuf, ancien", [(simple(x=1), simple(x=2)), (K(1), K(2))])
def test_racine_non_autorisee_intacte(neuf, ancien):
    avant = dict(vars(ancien))
    texte = serializejson.dumps(neuf)
    with pytest.raises(TypeError, match="not in authorized_classes"):
        serializejson.loads(texte, obj=ancien, rehydrate=False)
    with pytest.warns(Warning, match="leaved as dict"):
        o = serializejson.loads(texte, obj=ancien, rehydrate=False,
                                unauthorized_classes_as_dict=True)
    assert type(o) is dict and vars(ancien) == avant


@pytest.mark.parametrize("argument", [0, None, "", 5, [1]])
@pytest.mark.parametrize("rehydrate", [True, False])
def test_racine_recoit_son_argument(argument, rehydrate):
    # le nom de l'argument (a) n'est pas celui de l'attribut (p)
    vivant = K(3)
    vivant.reste = 1
    o = serializejson.loads(serializejson.dumps(K(argument)), obj=vivant,
                            rehydrate=rehydrate, authorized_classes=[K])
    assert o is vivant and o.p == argument


def test_sans_argument_garde_avec_updatables():
    # l'absence d'argument passait pour l'argument None
    vivant = objet(v=simple(a=1))
    garde = vivant.v
    o = relu(objet(v=simple(a=2)), vivant, updatables_classes=CLASSES)
    assert o.v is garde and garde.a == 2


class Relie:
    def __init__(self, v):
        if v == "refus":
            raise ValueError(v)
        self._v = v
        self.moi = self

    def __reduce__(self):
        return Relie, (self._v,)


class Unique:
    seul = None

    def __new__(cls, v):
        if cls.seul is None:
            cls.seul = object.__new__(cls)
        cls.seul._v = v
        return cls.seul

    def __reduce__(self):
        return Unique, (self._v,)


@pytest.mark.parametrize("rehydrate", [True, False])
def test_racine_reste_celle_que_init_a_reliee(rehydrate):
    options = dict(rehydrate=rehydrate, authorized_classes=[Relie])
    vivant = Relie(2)
    o = serializejson.loads(serializejson.dumps(Relie(1)), obj=vivant, **options)
    assert o is vivant and o.moi is o and o._v == 1
    # constructeur qui refuse : la racine n'a pas bougé
    refus = Relie(3)
    refus._v = "refus"
    with pytest.raises(ValueError):
        serializejson.loads(serializejson.dumps(refus), obj=vivant, **options)
    assert vivant._v == 1 and vivant.moi is vivant


@pytest.mark.parametrize("rehydrate", [True, False])
def test_racine_instance_unique_gardee(rehydrate):
    texte = serializejson.dumps(Unique(1))
    vivant = Unique(2)
    vivant.autre = 3
    o = serializejson.loads(texte, obj=vivant, rehydrate=rehydrate,
                            authorized_classes=[Unique])
    assert o is vivant and vars(o) == {"_v": 1, "autre": 3}


class Enfant:
    pass


class ParInit:
    def __init__(self, v):
        self._v = v

    def __reduce__(self):
        return type(self), (self._v,), dict(enfant=self.enfant)


class ParInitQuiCree(ParInit):
    def __init__(self, v):
        self._v = v
        self.enfant = Enfant()


class ParNew:
    def __new__(cls, v):
        self = object.__new__(cls)
        self._v = v
        return self

    def __getnewargs__(self):
        return (self._v,)

    def __getstate__(self):
        return dict(enfant=self.enfant)


class ParNewASlots:
    __slots__ = ("_v", "enfant", "cache")

    def __new__(cls, v):
        self = object.__new__(cls)
        self._v = v
        return self

    def __reduce__(self):
        return ParNewASlots, (self._v,), (None, dict(enfant=self.enfant))


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("neuve", [1, 2, [1]])
@pytest.mark.parametrize("classe", [ParInit, ParInitQuiCree, ParNew, ParNewASlots])
def test_racine_garde_ses_autres_attributs(classe, neuve, rehydrate):
    def objet(v, n):
        o = classe(v)
        o.enfant = Enfant()
        o.enfant.n = n
        return o

    vivant = objet([1] if neuve == [1] else 1, 1)
    vivant.cache = "vif"
    enfant = vivant.enfant
    classes = [classe, Enfant]
    o = serializejson.loads(
        serializejson.dumps(objet(neuve, 2)), obj=vivant, rehydrate=rehydrate,
        authorized_classes=classes,
        updatables_classes=None if rehydrate else classes)
    assert o is vivant and o._v == neuve and o.enfant.n == 2
    # ParNewASlots : état (None, slots), toujours posé d'un bloc
    if classe in (ParInit, ParNew) or classe is ParInitQuiCree and neuve == 1:
        assert o.enfant is enfant
    if rehydrate:
        assert o.cache == "vif"


class Simple:
    pass


class SimpleDerivee(Simple):
    pass


class ParInitDerivee(ParInit):
    pass


@pytest.mark.parametrize("updatables", [None, [ParInit, Simple]])
def test_obj_d_une_autre_classe_refuse(updatables):
    # [DAT-42] obj était rendu, inchangé ou mêlé des attributs du document
    a_argument = ParInit(1)
    a_argument.enfant = None
    options = dict(authorized_classes=[ParInit, Simple], updatables_classes=updatables)
    for objet, nom in ((a_argument, "ParInit"), (Simple(), "Simple")):
        objet.e = 5
        for vivant in ([0], {}, 3, Enfant(), ParNew(1)):
            avant = dict(getattr(vivant, "__dict__", ()))
            with pytest.raises(TypeError) as erreur:
                serializejson.loads(serializejson.dumps(objet), obj=vivant, **options)
            assert "." + nom + "'" in str(erreur.value)
            assert type(vivant).__name__ + "'" in str(erreur.value)
            assert dict(getattr(vivant, "__dict__", ())) == avant


def test_obj_d_une_classe_derivee_mis_a_jour():
    simple = Simple()
    simple.a = 1
    vivant = SimpleDerivee()
    vivant.b = 2
    o = serializejson.loads(serializejson.dumps(simple), obj=vivant,
                            authorized_classes=[Simple])
    assert o is vivant and vars(o) == {"a": 1, "b": 2}
    source = ParInit(1)
    source.enfant = 4
    texte = serializejson.dumps(source)
    vivant = ParInitDerivee(3)
    o = serializejson.loads(texte, obj=vivant, authorized_classes=[ParInit])
    assert o is vivant and vars(o) == {"_v": 1, "enfant": 4}


class Fabrique:
    def __new__(cls):
        return object.__new__(Produit)


class Produit:
    def __reduce__(self):
        return Fabrique, (), {"x": self.x}


@pytest.mark.parametrize("rehydrate", [True, False])
def test_obj_dont_reduce_nomme_une_fabrique(rehydrate):
    source, vivant = Produit(), Produit()
    source.x, vivant.x = 1, 2
    relu = serializejson.loads(
        serializejson.dumps(source), obj=vivant,
        authorized_classes=[Fabrique, Produit], rehydrate=rehydrate)
    assert type(relu) is Produit and relu.x == 1
