# -*- coding: utf-8 -*-
"""DAT-16 : les clés réservées d'un dotdict sont des données, comme dans un
dict ; l'objet de classe inconnue lu en dotdict se réécrit à l'identique."""
import pytest

import serializejson
from serializejson import dotdict


@pytest.mark.parametrize("sort_keys", [False, True])
@pytest.mark.parametrize("contenu", [
    {"__class__": "set"},
    {"__class__": "set", "__init__": [1, 2]},
    {"$ref": "root"},
    {"a": 1, "__class__": 5, 2: 3, "'b'": 4},
])
def test_cle_reservee_echappee(contenu, sort_keys):
    s = serializejson.dumps(dotdict(contenu), sort_keys=sort_keys)
    assert s == serializejson.dumps(dict(contenu), sort_keys=sort_keys)
    relu = serializejson.loads(s)
    assert type(relu) is dict and relu == contenu
    dans_liste = serializejson.loads(
        serializejson.dumps([dotdict(contenu)], sort_keys=sort_keys))
    assert dans_liste == [contenu]


def test_dotdict_ordinaire_inchange():
    assert serializejson.dumps(dotdict(a=1, b=[2]), indent=None) == '{"a":1,"b":[2]}'


def test_objet_inconnu_reecrit_a_l_identique():
    s = ('{"a":{"__class__":"inconnu.Truc","__init__":[1],"x":'
         '{"__class__":"inconnu.Autre","y":2}}}')
    with pytest.warns(Warning):
        relu = serializejson.loads(s, unauthorized_classes_as_dict=True,
                                   dotdict=True)
    assert isinstance(relu.a, dotdict) and relu.a.x.y == 2
    relu.a.x.y = 3
    assert serializejson.dumps(relu, indent=None) == s.replace("2", "3")
