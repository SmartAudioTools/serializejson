# API-18, DAT-22 : les « $ref » d'un élément rendu seul par l'itération
from collections import OrderedDict, defaultdict, deque

import pytest

import serializejson


class Lien:
    def __init__(self, cible, autre=None):
        self.cible = cible
        self.autre = autre

    def __reduce__(self):
        return Lien, (self.cible, self.autre)


AUTORISE = dict(authorized_classes=[Lien])


def _ecrit(p, doc, append):
    if append:
        e = serializejson.Encoder(p)
        for x in doc:
            e.append(x)
        e.close()
    else:
        serializejson.dump(doc, p)
    serializejson.wait_writes()


def _forme(x):
    # structure avec les objets partagés numérotés
    vus = {}

    def f(x):
        if isinstance(x, (int, str, type(None))):
            return x
        if id(x) in vus:
            return "deja", vus[id(x)]
        vus[id(x)] = len(vus)
        if isinstance(x, Lien):
            return "Lien", f(x.cible), f(x.autre)
        if isinstance(x, dict):
            return {k: f(v) for k, v in x.items()}
        return [f(v) for v in x]
    return f(x)


def _docs():
    a, b, c, d, e = [7], {"k": 1}, [5], {"z": 2}, [3]
    boucle = [1]
    boucle.append(boucle)
    return {
        # le même chemin, pris depuis l'élément, mène à un AUTRE objet
        "liste": [[0], [a, [[8]], a]],
        "premier": [[b, [[8]], b]],
        "dict": [[0], {"x": c, "y": c}],
        "dict de listes": [[0], [d, {"p": d}, [[4], 6]]],
        "constructeur": [{"cible": e, "lien": Lien(e)},
                         {"cible": a, "lien": Lien(a, [a])}],
        "constructeur dans une liste": [[0], [a, [[8]], Lien(a, a)]],
        "boucle": [[0], boucle],
        "rang a deux chiffres": [[i] for i in range(11)] + [[a, a]],
    }


@pytest.mark.parametrize("append", [False, True])
@pytest.mark.parametrize("nom", list(_docs()))
def test_references_d_un_element(tmp_path, nom, append):
    p = str(tmp_path / "a.json")
    doc = _docs()[nom]
    _ecrit(p, doc, append)
    entier = serializejson.load(p, **AUTORISE)
    un_a_un = list(serializejson.load(p, iterator=True, **AUTORISE))
    assert [_forme(x) for x in un_a_un] == [_forme(x) for x in doc]
    assert [_forme(x) for x in entier] == [_forme(x) for x in doc]


@pytest.mark.parametrize("doc", [
    lambda x: [[x], [[[8]], x]],
    lambda x: [[x], [x]],
    lambda x: [{"a": x}, {"a": x}],
    lambda x: [x, x],
])
def test_reference_vers_un_autre_element(tmp_path, doc):
    # rendait un autre objet en silence, ou KeyError(0)
    p = str(tmp_path / "a.json")
    doc = doc([7]) + [[9]]
    serializejson.dump(doc, p)
    serializejson.wait_writes()
    it = iter(serializejson.load(p, iterator=True))
    assert next(it) == doc[0]
    with pytest.raises(ValueError, match=r"element 1 .*path=\"root\[1\]\""):
        next(it)
    assert next(it) == [9]   # rang tenu malgré l'erreur
    assert serializejson.load(p, path="root[1]") == doc[1]


def test_suite_de_documents(tmp_path):
    # pas de liste autour : chaque document est sa propre racine
    p = tmp_path / "a.json"
    p.write_text('{"a": 1}\n{"b": {"x": 2}, "c": {"$ref": "root[\'b\']"}}\n')
    un, deux = serializejson.load(str(p), iterator=True)
    assert un == {"a": 1} and deux["c"] is deux["b"] == {"x": 2}


@pytest.mark.parametrize("entier", [0, "boucle"])
def test_cles_non_str_du_maillon(tmp_path, entier):
    # clés 2 et "2" ensemble : l'enveloppe les écrit "2" et "'2'". Suivi
    # avant la fin du maillon, le renvoi vers "2" tombait sur l'entier
    p = str(tmp_path / "a.json")
    doc, fils = {}, {}
    doc[2] = doc if entier == "boucle" else entier
    doc["2"] = fils
    fils["2"] = fils
    fils[None] = 1
    serializejson.dump([[0], doc], p)
    serializejson.wait_writes()
    _, lu = serializejson.load(p, iterator=True)
    assert lu["2"]["2"] is lu["2"]
    assert lu[2] is lu if entier == "boucle" else lu[2] == 0


@pytest.mark.parametrize("blancs", [10, 64, 200])
def test_blancs_en_tete(tmp_path, blancs):
    p = tmp_path / "a.json"
    p.write_text(" " * blancs + '[[0],[[7],[[8]],{"$ref":"root[1][0]"}]]')
    _, lu = serializejson.load(str(p), iterator=True)
    assert lu[2] is lu[0] == [7]


# une enveloppe {"__class__": "dict", …} encore ouverte porte les graphies
# écrites de ses clés : "2" pour l'entier 2, "'2'" pour la chaîne
@pytest.mark.parametrize("doc, attendu", [
    ('''{"a":{"__class__":"dict","'2'":[7],"2":[{"$ref":"root['a'][''2'']"}]}}''',
     {"a": {"2": [7], 2: [[7]]}}),
    ('''{"a":{"__class__":"dict","2":[8],"'2'":[7],"z":{"$ref":"root['a'][''2'']"}}}''',
     {"a": {2: [8], "2": [7], "z": [7]}}),
    ('''{"a":{"__class__":"dict","2":[8],"'2'":[{"$ref":"root['a']['2']"}]}}''',
     {"a": {2: [8], "2": [[8]]}}),
    ('''{"a":[{"__class__":"dict","'2'":{"__class__":"dict","2":1},"2":{"2":{"$ref":"root['a'][0][''2'']"}}}]}''',
     {"a": [{"2": {2: 1}, 2: {"2": {2: 1}}}]}),
])
@pytest.mark.parametrize("voie", ["loads", "dotdict", "liste", "iteration"])
def test_enveloppe_ouverte_imbriquee(tmp_path, doc, attendu, voie):
    if voie == "loads":
        lu = serializejson.loads(doc)
    elif voie == "dotdict":
        lu = serializejson.loads(doc, dotdict=True)
    else:
        p = str(tmp_path / "l.json")
        with open(p, "w") as f:
            f.write("[0,%s]" % doc.replace("root", "root[1]"))
        lu = list(serializejson.load(p, iterator=voie == "iteration"))[1]
    assert lu == attendu


# les éléments d'une collection s'écrivent sous « __items__ », absent de
# l'objet reconstruit
@pytest.mark.parametrize("nom", ["OrderedDict", "defaultdict", "deque", "imbrique"])
def test_reference_dans_une_collection(tmp_path, nom):
    a = [1]
    objet = {"OrderedDict": lambda: OrderedDict(x=a, y=a),
             "defaultdict": lambda: defaultdict(list, x=a, y=a),
             "deque": lambda: deque([a, a]),
             "imbrique": lambda: [deque([a, a])]}[nom]()
    p = str(tmp_path / "l.json")
    _ecrit(p, [0, objet], False)
    lu = list(serializejson.load(p, iterator=True))[1]
    assert lu == objet
    if nom == "imbrique":
        lu = lu[0]
    un, deux = lu.values() if isinstance(lu, dict) else lu
    assert un is deux


def test_reference_vers_une_collection_d_un_autre_element(tmp_path):
    a = [1]
    p = str(tmp_path / "l.json")
    _ecrit(p, [OrderedDict(x=a, y=a), deque([a, a])], False)
    it = iter(serializejson.load(p, iterator=True))
    assert next(it) == {"x": [1], "y": [1]}
    with pytest.raises(ValueError, match="another element"):
        next(it)
