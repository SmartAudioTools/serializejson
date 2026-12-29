"""Non-régression des sept bloquants de l'audit du 27/12/2026 (PUB-2, W10 29/12/2026).

Seuls les cas de l'audit (Notes/AUDIT 2026-12-27, § bloquants 1 à 7) qu'aucun
test existant n'exerçait tel quel ; la table bloquant → test est dans
Notes/DONE/2026-12-29 - Chiffrement, greffon Qt, non-regression et fuzz.md.
"""
import collections

import pytest

import serializejson
from test_entrees_forgees import essaie, lance


# --- bloquant 1 : __class__ non chaîne, avec une classe à effet de bord ------

@pytest.mark.parametrize("rehydrate", [True, False])
def test_1_popen_par_enveloppe_type(tmp_path, rehydrate):
    # audit : « Avec subprocess.Popen et [["touch","X"]], le fichier est créé »
    temoin = tmp_path / "X"
    forge = ('{"__class__": {"__class__": "type", "__init__": "subprocess.Popen"},'
             ' "__init__": [["touch", "%s"]]}' % temoin)
    with pytest.raises((ValueError, TypeError)):
        serializejson.loads(forge, rehydrate=rehydrate)
    assert not temoin.exists()


# --- bloquant 2 : $ref vers dunder et builtins --------------------------------

@pytest.mark.parametrize("ref", [
    "root.__class__.__base__.__subclasses__",      # audit, tel quel
    "breakpoint['__call__']", "globals['__call__']", "vars['__call__']",
    "input['__call__']", "help['__call__']",       # premier pas sur les builtins, puis appel
    "globals",
])
def test_2_ref_dunder_et_builtins(ref):
    doc = '{"a": [1, 2], "b": {"$ref": "%s"}}' % ref
    with pytest.raises(Exception) as e:
        serializejson.loads(doc)
    assert not isinstance(e.value, (SystemExit, KeyboardInterrupt))


# --- bloquant 5 : bytes b64 différés hachés avant d'être remplis ---------------

B200 = bytes(range(200))
B2000 = bytes(range(256)) * 7 + bytes(range(208))


@pytest.mark.parametrize("rehydrate", [True, False])
def test_5_cas_de_l_audit_tels_quels(rehydrate):
    assert B200 in serializejson.loads(serializejson.dumps(frozenset({B200})), rehydrate=rehydrate)
    s = serializejson.loads(serializejson.dumps({"s": {(1, B2000)}}), rehydrate=rehydrate)["s"]
    assert (1, B2000) in s


@pytest.mark.parametrize("fabrique", [
    lambda b: collections.Counter({b: 2}),
    lambda b: collections.OrderedDict([(b, 1), (b"x", 2)]),
    lambda b: collections.defaultdict(int, {b: 3}),
])
@pytest.mark.parametrize("rehydrate", [True, False])
def test_5_dicts_a_cles_bytes(fabrique, rehydrate):
    # audit : « Probable aussi : Counter, OrderedDict et defaultdict à clés bytes »
    obj = fabrique(B200)
    r = serializejson.loads(serializejson.dumps(obj), rehydrate=rehydrate,
                            authorized_classes=["collections.Counter", "collections.OrderedDict",
                                                "collections.defaultdict", "int"])
    assert B200 in r and r[B200] == obj[B200]


# --- bloquant 6 : itemsize 6, le seul de 3/5/6/7 non exercé --------------------

def test_6_cumsum_itemsize_6():
    code = """
a = numpy.arange(40000, dtype="int32").reshape(400, 100)
s = serializejson.dumps(a, bytes_compression=("smart", 6))
s = s.replace('"int32"', '"S6"')
"""
    r = lance("import numpy\n" + code + essaie("serializejson.loads(s)"))
    assert r.stdout.split()[0] in ("OK", "EXC")


# --- bloquant 7 : plan de forme, l'entrée de l'audit telle quelle --------------

def test_7_plan_de_forme_cas_de_l_audit():
    o = [{"a": 0, "b": 1, "c": 2},
         {"a": {"x": {"y": {"z": {"p": 1, "q": 2, "r": 3}}}}, "b": 1, "c": 2}]
    assert serializejson.loads(serializejson.dumps(o)) == o
