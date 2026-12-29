# -*- coding: utf-8 -*-
"""
Json hostile : aucune exécution de code ni import hors authorized_classes
(Notes/TODO/TODO - Securite du decodage.txt, items SEC-*). Chaque test a été
écrit ROUGE sur le code d'avant son correctif.
"""
import os

import pytest

import serializejson
import rapidjson


@pytest.mark.parametrize("rehydrate", [True, False])
def test_class_non_chaine_refuse(rehydrate):
    # [SEC-1] un objet à la place du nom de classe contournait la garde
    forge = ('{"__class__": {"__class__": "type", "__init__": '
             '"fractions.Fraction"}, "__init__": [1, 3]}')
    with pytest.raises((ValueError, TypeError)):
        serializejson.loads(forge, rehydrate=rehydrate)


@pytest.mark.parametrize("rehydrate", [True, False])
def test_class_non_chaine_pas_en_tete(rehydrate):
    # [SEC-1] même forme, __class__ après une autre clé (voie non-enveloppe)
    forge = ('{"a": 1, "__class__": {"__class__": "collections.Counter"}}')
    with pytest.raises((ValueError, TypeError)):
        serializejson.loads(forge, rehydrate=rehydrate)


def test_type_n_importe_plus_tout_nom():
    # [SEC-3] "type" rendait n'importe quel attribut de module importé
    with pytest.raises(TypeError):
        serializejson.loads('{"__class__": "type", "__init__": "os.system"}')


def test_type_valeurs_legitimes():
    # [SEC-3] classes natives et classes autorisées restent lisibles
    assert serializejson.loads('{"__class__": "type", "__init__": "int"}') is int
    assert serializejson.loads(
        '{"__class__": "type", "__init__": "NoneType"}') is type(None)
    import fractions
    assert serializejson.loads(
        '{"__class__": "type", "__init__": "fractions.Fraction"}',
        authorized_classes=["fractions.Fraction"]) is fractions.Fraction
    assert serializejson.loads(serializejson.dumps(dict)) is dict


def test_type_cache_pas_partage_entre_decodeurs():
    # [SEC-3] le cache C des valeurs de type ne doit pas servir à un décodeur
    # ce qu'un autre a autorisé
    import fractions
    doc = '{"__class__": "type", "__init__": "fractions.Fraction"}'
    d = serializejson.Decoder(authorized_classes=["fractions.Fraction"])
    for _ in range(3):
        assert d.loads(doc) is fractions.Fraction
    with pytest.raises(TypeError):
        serializejson.loads(doc)
    with pytest.raises(TypeError):
        serializejson.Decoder().loads(doc)


def test_type_non_autorise_en_dict():
    doc = '{"__class__": "type", "__init__": "os.system"}'
    with pytest.warns(Warning):
        r = serializejson.loads(doc, unauthorized_classes_as_dict=True)
    assert isinstance(r, dict) and r["__init__"] == "os.system"


# --- [SEC-2] / [CRA-6] : un $ref ne désigne qu'un objet du document ---------

@pytest.mark.parametrize("ref", [
    "exit['__call__']",            # builtin, puis appel : SystemExit
    "open",                        # builtin nu
    "root.a.__class__",            # dunder hors enveloppe
    "root.a.__class__.__init__.__globals__",
])
def test_ref_hors_document_refuse(ref):
    doc = '{"a": [1, 2], "b": {"$ref": "%s"}}' % ref
    with pytest.raises(Exception) as e:
        serializejson.loads(doc)
    assert not isinstance(e.value, SystemExit)


@pytest.mark.parametrize("ref", ["root['a']['clear']", "root.a.__init__['clear']",
                                 "root['a'].__init__['pop']"])
def test_ref_n_appelle_pas_de_methode(ref):
    # root['a']['clear'] appelait list.clear() : la liste du document vidée ;
    # le pas __init__ (accesseur Qt) faisait de même (relecture, 29/12)
    doc = '{"a": [1, 2], "b": {"$ref": "%s"}}' % ref
    try:
        r = serializejson.loads(doc)
    except rapidjson.JSONDecodeError:
        raise   # document mal formé : le test ne prouverait rien
    except Exception:
        return
    assert r["a"] == [1, 2] and not callable(r["b"])


@pytest.mark.parametrize("ref", ["root.", "root[", "root..a",
                                 "root.a[18446744073709551615]",
                                 "root.a[99999999999999999999999999]"])
def test_ref_chemin_tronque_ou_index_deborde(ref):
    doc = '{"a": [1, 2], "b": {"$ref": "%s"}}' % ref
    # avant : "root." rendait la racine, l'index débordé le dernier élément
    try:
        r = serializejson.loads(doc)
    except Exception:
        return
    pytest.fail(repr(r))


def test_ref_legitimes_intacts():
    import collections
    a = [1, 2]
    d = collections.defaultdict(list, {"x": a})
    obj = {"a": a, "b": a, "d": d, "e": d}
    r = serializejson.loads(serializejson.dumps(obj))
    assert r["a"] is r["b"] and r["d"] is r["e"]


@pytest.mark.parametrize("ref", ["root.", "root[0][18446744073709551615]"])
def test_resolveur_c_chemin_tronque_ou_index_deborde(ref):
    # [CRA-6] au résolveur C lui-même : "root." rendait la racine, l'index
    # débordé (UB) rendait le dernier élément ; None = repli python, qui refuse
    import rapidjson
    assert rapidjson._resolve_ref_path(ref, [[1, 2], 3]) is None
    assert rapidjson._resolve_ref_path("root[0][1]", [[1, 2], 3]) == 2


# --- [SEC-5] : _descend n'appelle qu'un accesseur, n'importe rien -----------

class Serveur:
    def __init__(self):
        self.arrete = False

    def shutdown(self):
        self.arrete = True


class Enfant:
    def __init__(self):
        self.v = 1


def test_descend_n_appelle_pas_une_methode_nommee_par_le_json():
    o = Serveur()
    enfant = serializejson.dumps(Enfant())
    nom = serializejson.dumps(Serveur()).split('"__class__": "')[1].split('"')[0]
    doc = '{"__class__": "%s", "shutdown": %s}' % (nom, enfant)
    serializejson.loads(doc, obj=o, authorized_classes=[Serveur, Enfant])
    assert o.arrete is False


def test_descend_n_importe_pas_de_module():
    import sys
    from serializejson import _descend
    assert "antigravity" not in sys.modules
    assert _descend(object(), ("x", "antigravity.Truc")) is None
    assert "antigravity" not in sys.modules


# --- [SEC-6] : _reconcile n'appelle qu'un accesseur --------------------------

class Racine:
    def __init__(self):
        self.enfant = Porte(True)


class Porte:
    def __init__(self, ouverte=True):
        self.ouverte = ouverte
        self.fermee_par_appel = False

    def close(self):
        self.fermee_par_appel = True


def test_reconcile_n_appelle_pas_une_methode_nommee_par_le_json():
    o = Racine()
    vivant = o.enfant
    s = serializejson.dumps(Racine())
    nom = s.split('"__class__": "')[1].split('"')[0]
    nom_p = nom.rsplit(".", 1)[0] + ".Porte"
    doc = ('{"__class__": "%s", "enfant": {"__class__": "%s", '
           '"__init__": {"close": 1}, "ouverte": true}}' % (nom, nom_p))
    try:
        serializejson.loads(doc, obj=o, authorized_classes=[Racine, Porte])
    except Exception:
        pass
    assert vivant.fermee_par_appel is False


# --- [SEC-8] : clés exotiques sous les authorized_classes du document --------

class Cle:
    def __init__(self, v):
        self.v = v

    def __hash__(self):
        return hash(self.v)

    def __eq__(self, autre):
        return type(autre) is Cle and autre.v == self.v


@pytest.mark.parametrize("rehydrate", [True, False])
def test_cle_exotique_garde_authorized_classes(rehydrate):
    d = {(Cle(2), 1): "x", Cle(3): "y"}
    s = serializejson.dumps(d)
    r = serializejson.loads(s, authorized_classes=[Cle], rehydrate=rehydrate)
    assert r == d          # avant : les deux clés relues en chaînes
    with pytest.raises(TypeError):
        serializejson.loads(s, rehydrate=rehydrate)


# --- [SEC-7] : Connection ne branche qu'un signal Qt sur un slot de QObject --

def test_connection_refuse_un_non_signal():
    pytest.importorskip("PySide6")
    from serializejson.plugins import serializejson_PyQt5_PySide2 as g
    if getattr(g, "API", None) is None or not hasattr(g, "Connection"):
        pytest.skip("greffon Qt inactif")

    class FauxSignal:
        branche = None

        def connect(self, slot, *a):
            FauxSignal.branche = slot

    c = g.Connection.__new__(g.Connection)
    with pytest.raises(TypeError):
        c.__setstate__({"signal": FauxSignal(), "slot": os.getcwd})
    assert FauxSignal.branche is None


class _K:
    def __init__(self, v=0):
        self.v = v

    def __eq__(self, o):
        return type(o) is _K and o.v == self.v

    def __hash__(self):
        return hash(self.v)


def test_cle_exotique_unauthorized_classes_as_dict():
    # relecture 29/12 : l'option n'atteignait pas le sous-décodeur des clés,
    # la classe non autorisée en clé levait au lieu de rester un dict
    s = serializejson.dumps({(_K(2), 1): "x"})
    r = serializejson.loads(s, unauthorized_classes_as_dict=True)
    assert list(r.values()) == ["x"]


def test_from_name_apres_init_sur_dict_et_sequence():
    # relecture 29/12 : après __init__, la clé encodée d'un Counter n'était plus
    # décodée (rendait 0) et l'index d'une deque levait TypeError
    import collections
    from serializejson.tools import from_name
    assert from_name("root['c'].__init__['2']", True, root={"c": collections.Counter({2: 5})}) == 5
    assert from_name("root['c'].__init__['2']", True, root={"c": collections.OrderedDict({2: [7]})}) == [7]
    assert from_name("root['c'].__init__[0]", True, root={"c": collections.deque([[1]])}) == [1]
