# DAT-24, DAT-25 : suites de documents sans liste, renvois sous un héritier
import collections

import pytest

import serializejson


@pytest.mark.parametrize("taille", [4, 7, 64, 65536])
@pytest.mark.parametrize("texte, attendu", [
    ('{"b": [3], "c": 1}', [{"b": [3], "c": 1}]),
    ('{"a": 1}\n{"b": [3]}\n', [{"a": 1}, {"b": [3]}]),
    ('{"a": [1, [2]]}\n[1, []]\n"x[" 5\n{"b": [3]}',
     [{"a": [1, [2]]}, [1, []], "x[", 5, {"b": [3]}]),
    ('"a[b"', ["a[b"]),
    ('{"b": [3], "c": {"$ref": "root[\'b\']"}}', [{"b": [3], "c": [3]}]),
    ("", []),
])
def test_documents_sans_liste_autour(tmp_path, texte, attendu, taille):
    # DAT-24 : le premier « [ » venu, dans un document, passait pour
    # l'ouverture de la liste : éléments perdus en silence
    p = tmp_path / "a.json"
    p.write_text(texte)
    assert list(serializejson.load(str(p), iterator=True,
                                   chunk_size=taille)) == attendu


class Liste(list):
    def __reduce__(self):
        return Liste, (), None, iter(self)


@pytest.mark.parametrize("fabrique", [
    lambda d: collections.OrderedDict(z=d),
    lambda d: collections.defaultdict(list, z=d),
    lambda d: Liste([d]),
    lambda d: collections.deque([d]),
])
def test_renvoi_dans_un_heritier_de_dict_ou_list(tmp_path, fabrique):
    # DAT-25 : un renvoi résolu après coup restait un {"$ref": …} brut, en
    # silence, sous un OrderedDict ou tout héritier de dict ou de list
    d = {2: None}
    d[2] = [d]
    p = str(tmp_path / "a.json")
    serializejson.dump([0, fabrique(d)], p)
    serializejson.wait_writes()
    lu = list(serializejson.load(p, iterator=True,
                                 authorized_classes=[Liste]))[1]
    lu = lu["z"] if isinstance(lu, dict) else lu[0]
    assert lu[2][0] is lu


def test_renvoi_a_l_element_dans_une_deque(tmp_path):
    p = str(tmp_path / "a.json")
    d = []
    d.append(collections.deque([d]))
    serializejson.dump([d], p)
    serializejson.wait_writes()
    lu, = serializejson.load(p, iterator=True)
    assert lu[0][0] is lu
