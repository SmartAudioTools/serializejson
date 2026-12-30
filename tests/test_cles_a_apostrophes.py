"""Un $ref vers une clé "'a'" quand le dict porte aussi la clé "a" [DAT-29]."""
import collections

import conftest  # noqa: F401
import pytest

import serializejson
from serializejson.tools import from_name

JEUX = [
    ("a", "'a'"), ("'a'", "a"), ("2", "'2'"), ("'2'", "2", 2), (2, "2", "'2'"),
    ("''a''", "'a'", "a"), ("a", "'a'", "__class__"), ("a", "'a'", "$ref"),
    ("true", "'true'", True), ("", "''"), ("a'] b", "'a'] b'"),
]
CAS = [(jeu, cible) for jeu in JEUX for cible in jeu]


def _document(jeu, cible, fabrique=dict):
    dic = fabrique((cle, [i]) for i, cle in enumerate(jeu))
    dic["z"] = dic[cible]
    return [dic, dic[cible]]


@pytest.mark.parametrize("fabrique", [dict, collections.OrderedDict])
@pytest.mark.parametrize("mode", ["loads", "dotdict", "iteration"])
@pytest.mark.parametrize("jeu, cible", CAS, ids=repr)
def test_le_renvoi_rend_la_bonne_cle(jeu, cible, mode, fabrique, tmp_path):
    document = _document(jeu, cible, fabrique)
    texte = serializejson.dumps(document)
    if mode == "iteration":
        fichier = str(tmp_path / "a.json")
        serializejson.dump([document[0]], fichier)
        serializejson.rapidjson.wait_writes()
        relu = list(serializejson.load(fichier, iterator=True))[0]
    else:
        relu = serializejson.loads(texte, dotdict=mode == "dotdict")
        assert relu[1] is relu[0][cible]
        relu = relu[0]
    assert relu["z"] is relu[cible]
    assert {k: v for k, v in relu.items()} == dict(document[0])


@pytest.mark.parametrize("dic, attendu", [
    ({"a": 1, "'a'": 2}, 2),                    # clés écrites telles quelles
    ({"a": 1, "'a'": 2, 3: 0}, 1),              # enveloppe : clés encodées
    ({"a": 1, "'a'": 2, "$ref": 0}, 1),
    ({"a": 1}, 1),
    ({"'a'": 2}, 2),
])
def test_from_name_suit_la_regle_d_ecriture(dic, attendu):
    assert from_name("root[''a'']", root=dic) == attendu
    assert serializejson.rapidjson._resolve_ref_path("root[''a'']", dic) == attendu


def test_un_document_deja_ecrit_garde_son_sens():
    relu = serializejson.loads('[{"a":[0],"\'a\'":[1],"z":{"$ref": "root[0][\'\'a\'\']"}}]')
    assert relu[0]["z"] is relu[0]["'a'"]


@pytest.mark.parametrize("dotdict", [False, True])
def test_enveloppe_encore_ouverte_sa_cle_non_str_pas_encore_lue(dotdict):
    # le renvoi est lu AVANT la clé 3, seule preuve que les clés sont encodées
    y = [0]
    dic = {"''a''": [8], "'a'": y, "a": [7], "b": {"z": y}, 3: y}
    relu = serializejson.loads(serializejson.dumps([dic]), dotdict=dotdict)[0]
    assert relu["b"]["z"] is relu["'a'"] is relu[3]
    assert relu == dic
