# -*- coding: utf-8 -*-
"""Corruptions silencieuses de données (TODO - Corruption de donnees.txt, rang 6).

Chaque test est ROUGE sur le binaire d'avant son correctif (dit dans le DONE
« 2026-12-29 - Donnees fausses, fils et API »).
"""
import pytest

import serializejson

numpy = pytest.importorskip("numpy")


# DAT-4 : ArrayRows lisait les octets d'un tableau non natif dans l'ordre natif
@pytest.mark.parametrize(
    "dtype", [">i2", ">i4", ">i8", ">u2", ">u4", ">u8", ">f4", ">f8", "<i8", "=i4", "u1", "?"]
)
@pytest.mark.parametrize("forme", [(3,), (2, 3)])
def test_numpy_ordre_octets_lignes(dtype, forme):
    a = (numpy.arange(numpy.prod(forme)) + 1).reshape(forme).astype(dtype)
    s = serializejson.dumps(a, numpy_array_to_list=True)
    assert numpy.array(serializejson.loads(s)).tolist() == a.tolist()


# DAT-5 : une clé contenant « '] » (ou un antislash) cassait le chemin des $ref
@pytest.mark.parametrize(
    "cle", ["a']b", "a\\b", "fin'", "x\\", "\\']", "']", "a\\'", "b'k'"]
)
def test_ref_cle_avec_apostrophe_crochet(cle):
    partage = [1, 2]
    obj = {cle: {"v": partage}, "autre": partage}
    relu = serializejson.loads(serializejson.dumps(obj))
    assert relu == obj
    assert relu["autre"] is relu[cle]["v"]


# DAT-6 : les arguments d'un slice n'avaient pas de segment de chemin propre
def test_ref_vers_argument_de_slice():
    debut, fin = [1], [2]
    obj = [slice(debut, fin), debut, fin]
    relu = serializejson.loads(serializejson.dumps(obj))
    assert relu[0].start == [1] and relu[0].stop == [2]
    assert relu[1] is relu[0].start and relu[2] is relu[0].stop


def test_ref_vers_slice_et_complex_partages():
    s, c, r = slice(1, 2), complex(1, 2), range(3)
    obj = [s, c, r, {"a": s, "b": c, "c": r}]
    relu = serializejson.loads(serializejson.dumps(obj))
    assert relu == obj


class Point:
    def __init__(self, x=0, y=0):
        self.x = x
        self.y = y

    def __eq__(self, autre):
        return type(autre) is Point and (self.x, self.y) == (autre.x, autre.y)

    def __hash__(self):
        return hash((self.x, self.y))


# DAT-7 : le plan d'attributs écrivait un $ref DANS le texte d'une clé tuple
def test_pas_de_ref_dans_une_cle_tuple():
    p = Point(1, 2)
    obj = {"avant": p, (p, 3): "valeur"}
    s = serializejson.dumps(obj)
    relu = serializejson.loads(s, authorized_classes=[Point])
    assert relu["avant"] == p
    (cle,) = [k for k in relu if k != "avant"]
    assert cle == (p, 3), s


# DAT-12 : un $ref visait l'intérieur d'un set, qui ne s'indexe pas
B = b"0123456789"


@pytest.mark.parametrize(
    "obj",
    [
        [{B}, frozenset({(B, 2)})],
        [{B}, [B]],
        [{B}, {B}],
        [{(B, 1)}, (B, 1)],
        [{1.5 + 2j}, [1.5 + 2j]],
        [frozenset({Point(1, 2)}), Point(1, 2)],
    ],
)
def test_pas_de_ref_vers_element_de_set(obj):
    relu = serializejson.loads(serializejson.dumps(obj), authorized_classes=[Point])
    assert relu == obj


def test_ref_sortant_d_un_set_garde():
    p = Point(1, 2)
    obj = [p, {p}]
    relu = serializejson.loads(serializejson.dumps(obj), authorized_classes=[Point])
    assert relu == obj
    assert next(iter(relu[1])) is relu[0]


# DAT-9 : un __reduce__ qui vide le conteneur en cours d'écriture libérait
# sous l'écrivain les éléments qu'il tenait par emprunt (segfault sur liste)
class _VideLeConteneur:
    conteneur = None

    def __reduce__(self):
        type(self).conteneur.clear()
        import gc
        gc.collect()
        return (_VideLeConteneur, ())


def test_liste_videe_pendant_l_ecriture():
    liste = [_VideLeConteneur(), ["y" * 30, {"q": [1, 2]}], ("t" * 20, ["u" * 20])]
    _VideLeConteneur.conteneur = liste
    texte = serializejson.dumps(liste)
    assert "_VideLeConteneur" in texte and "yyy" not in texte


def test_dict_qui_change_de_taille_pendant_l_ecriture():
    d = {"a": _VideLeConteneur(), "b": ["y" * 30], "c": {"q": [1, 2]}}
    _VideLeConteneur.conteneur = d
    with pytest.raises(RuntimeError, match="changed size"):
        serializejson.dumps(d)


@pytest.mark.parametrize("cle", ["a\\", "a\\\\b", "\\"])
def test_ancien_ref_vers_cle_a_antislash(cle):
    # [DAT-13] avant DAT-5, la clé d'un $ref n'était pas échappée : un ancien
    # document dont la clé finit par « \ » ou contient « \\ » doit se relire
    import json as json_std
    partage = [1, 2]
    ancien = json_std.dumps({cle: {"x": partage},
                             "b": {"$ref": "root['%s']['x']" % cle}})
    obj = serializejson.loads(ancien)
    assert obj["b"] == [1, 2]
    assert obj["b"] is obj[cle]["x"]
    # voie python (from_name) : même chemin ancien
    from serializejson import tools
    assert tools.from_name("root['%s']['x']" % cle, root=obj) is obj[cle]["x"]


def test_json_path_echappe_la_cle():
    # [DAT-13] json_path() rendait la clé brute : chemin illisible par from_name
    vus = []

    class Sonde:
        def __reduce__(self):
            vus.append(encodeur.json_path())
            return (int, (0,))

    cle = "a\\"
    encodeur = serializejson.Encoder()
    encodeur.dumps({cle: {"x": Sonde()}})
    from serializejson import tools
    obj = {cle: {"x": 7}}
    assert vus[0] == "root['a\\\\']['x']"  # vise encoder_json_path
    assert tools.from_name(vus[0], root=obj) == 7


class _VideEtRemplit:
    conteneur = None
    vus = []
    encodeur = None

    def __reduce__(self):
        d = type(self).conteneur
        d.clear()
        d["o"] = 1   # taille inchangée : « changed size » muet
        import gc
        gc.collect()
        type(self).vus.append(type(self).encodeur.json_path())
        return (int, (0,))


def test_cle_non_ascii_tenue_pendant_l_ecriture():
    # [DAT-9] le segment de chemin pointait sur le tampon UTF-8 de la clé
    cle = "é" * 40
    d = {"".join(["é"] * 40): _VideEtRemplit()}   # seul le dict tient sa clé
    _VideEtRemplit.conteneur, _VideEtRemplit.vus = d, []
    _VideEtRemplit.encodeur = serializejson.Encoder()
    _VideEtRemplit.encodeur.dumps(d)
    assert _VideEtRemplit.vus and set(_VideEtRemplit.vus) == {"root['%s']" % cle}


def test_dict_trie_vide_pendant_l_ecriture():
    # [DAT-9] voie sort_keys : clés et valeurs tenues
    d = {"b": ["y" * 30], "a": _VideLeConteneur(), "c": {"q": [1, 2]}}
    _VideLeConteneur.conteneur = d
    texte = serializejson.Encoder(sort_keys=True).dumps(d)
    assert "_VideLeConteneur" in texte and "yyy" in texte


class _Rallonge:
    cible = None

    def __reduce__(self):
        type(self).cible.append(_Rallonge())
        return (_Rallonge, ())


def test_liste_qui_grandit_pendant_l_ecriture_termine():
    # [DAT-9] taille relue + bornée par la taille d'origine : pas de boucle sans fin
    liste = [_Rallonge(), _Rallonge()]
    _Rallonge.cible = liste
    texte = serializejson.dumps(liste)
    assert texte.count("_Rallonge") == 2


class _ArgsVides:
    def __init__(self, *args):
        self.args = args

    def __reduce__(self):
        args = [_VideLeConteneur(), "y" * 30, ["z" * 30]]
        _VideLeConteneur.conteneur = args
        return (_ArgsVides, args)


def test_args_vides_pendant_l_ecriture():
    # [DAT-9] boucle des arguments : taille relue à chaque tour
    texte = serializejson.dumps(_ArgsVides())
    assert "_ArgsVides" in texte and "zzz" not in texte


class _Hachable:
    def __init__(self):
        self.me = None

    def __hash__(self):
        return 1


def test_cycle_dans_un_set_erreur_claire():
    # [DAT-14] rien n'est inscrit au mémo sous un set : un cycle y bouclait
    # jusqu'au RecursionError ; il lève une ValueError qui le nomme
    p = _Hachable()
    p.me = p
    with pytest.raises(ValueError, match="inside a set"):
        serializejson.dumps({p})
    q = _Hachable()
    l = [1]
    q.me = [l]
    l.append(q)
    with pytest.raises(ValueError, match="inside a set"):
        serializejson.dumps([frozenset({q})])
    # partage SANS cycle : toujours écrit deux fois, sans erreur
    r = _Hachable()
    r.me = 3
    assert serializejson.dumps([{r}, r])


def test_dict_de_meme_forme_vide_pendant_l_ecriture():
    import gc

    # [DAT-9] voie « plan de forme » (dict de mêmes clés que le précédent) :
    # valeurs empruntées, segfault si un __reduce__ vidait le dict
    d2 = {}

    class Vide:
        def __reduce__(self):
            d2.clear()
            gc.collect()
            return (int, (0,))

    d1 = {"a": 1, "b": ["x"]}
    d2.update({"a": Vide(), "b": ["y" * 30]})
    with pytest.raises(RuntimeError, match="changed size"):
        serializejson.dumps([d1, d2])


def test_attributs_vides_pendant_l_ecriture():
    import gc

    # [DAT-9] attributs d'objet : clés et valeurs empruntées au __dict__
    class Porteur:
        pass

    o = Porteur()

    class Vide:
        def __reduce__(self):
            o.__dict__.clear()
            gc.collect()
            return (int, (0,))

    o.a = Vide()
    o.b = ["y" * 30]
    o.c = {"q": [1]}
    serializejson.dumps(o)
