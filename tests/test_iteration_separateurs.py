# L'itération refuse les séparateurs fautifs que load() refuse, et lit un
# fichier à BOM comme lui [API-24]
import json
import random

import conftest  # noqa: F401
import pytest

import serializejson
from serializejson import rapidjson

ELEMENTS = ["1", "null", '"a,b"', '{"a":[1,2]}', "[3,[4]]", "[]", '"]"', "-2.5"]


def _itere(chemin, texte, chunk_size=65536):
    chemin.write_bytes(texte if isinstance(texte, bytes) else texte.encode())
    lus = []
    decodeur = serializejson.Decoder(str(chemin), chunk_size=chunk_size)
    try:
        for element in decodeur:
            lus.append(element)
    except rapidjson.JSONDecodeError as erreur:
        return lus, str(erreur)
    return lus, None


@pytest.mark.parametrize("chunk_size", [4, 5, 6, 7, 65536])
@pytest.mark.parametrize(
    "texte, avant",
    [
        ("[1 2]", 1),
        ("[,1]", 0),
        ("[,]", 0),
        ("[1,,2]", 1),
        ("[1 , , 2]", 1),
        ("[1,2,]", 2),
        ("[1,2 , ]", 2),
        ("[{} {}]", 1),
        ("[{}{}]", 1),
        ("[{},,{}]", 1),
        ("[{},]", 1),
        ('["a" "b"]', 1),
        ("[[1][2]]", 1),
        ("[,{}]", 0),
        ("[1,\n\n,{}]", 1),
    ],
)
def test_separateur_fautif_refuse(tmp_path, texte, avant, chunk_size):
    with pytest.raises(ValueError):
        json.loads(texte)
    lus, erreur = _itere(tmp_path / "f.json", texte, chunk_size)
    assert len(lus) == avant
    assert erreur is not None and "element %d" % avant in erreur


@pytest.mark.parametrize("chunk_size", [4, 5, 6, 7, 65536])
def test_meme_verdict_que_json(tmp_path, chunk_size):
    hasard = random.Random(chunk_size)
    for _ in range(300):
        morceaux = [hasard.choice(ELEMENTS) for _ in range(hasard.randrange(5))]
        texte = "[" + hasard.choice(["", " ", "\n"])
        for rang, morceau in enumerate(morceaux):
            if rang:
                texte += hasard.choice([",", " , ", ",\n", " ", ",,"][:3 + 2 * (
                    hasard.random() < 0.2)])
            texte += morceau
        texte += hasard.choice(["]", " ]", "\n]\n", ",]"][:3 + (hasard.random() < 0.2)])
        try:
            attendu = json.loads(texte)
        except ValueError:
            attendu = None
        lus, erreur = _itere(tmp_path / "f.json", texte, chunk_size)
        assert (erreur is None) == (attendu is not None), texte
        if attendu is not None:
            assert lus == attendu, texte


@pytest.mark.parametrize("chunk_size", [4, 5, 65536])
@pytest.mark.parametrize("texte", ["[1,{}]", "[]", ' [{"a":1}, 2 ]', "[[1],[2]]"])
def test_bom(tmp_path, texte, chunk_size):
    lus, erreur = _itere(tmp_path / "f.json", b"\xef\xbb\xbf" + texte.encode(),
                         chunk_size)
    assert erreur is None
    assert lus == serializejson.load(str(tmp_path / "f.json")) == json.loads(texte)


@pytest.mark.parametrize("chunk_size", [5, 65536])
def test_elements_pris_par_l_index(tmp_path, chunk_size):
    donnees = ["x" * 5000 if i % 3 else i for i in range(40)]
    donnees = [[v] if i % 2 else v for i, v in enumerate(donnees)]
    chemin = tmp_path / "f.json"
    serializejson.dump(donnees, str(chemin))
    rapidjson.wait_writes()
    assert list(serializejson.Decoder(str(chemin), chunk_size=chunk_size)) == donnees


def test_suite_de_documents_toujours_lue(tmp_path):
    lus, erreur = _itere(tmp_path / "f.json", '{"a":1}\n{"a":2}\n3\n')
    assert erreur is None and lus == [{"a": 1}, {"a": 2}, 3]


# « } » sans « { » et antislash hors d'une chaîne : avalés sans erreur [API-32]
@pytest.mark.parametrize("chunk_size", [4, 5, 6, 7, 65536])
@pytest.mark.parametrize(
    "texte",
    [
        "[ } ]",
        "[}]",
        "[}\n1\n]",
        "[1,{} } ]",
        "[1,{}}]",
        "[1,}]",
        "[1 } , {}]",
        "[[1}]]",
        "[[1}],2]",
        "[{}, \\\\ ]",
        "[1,\\]",
        '[{},"\\\\,"\\\\"]',
        '["\\\\\\"} , [1 , [2]] , "\\\\\\"" , "" , [1 , [2]] , -2500.0]',
        '[{}, -2500.0, {}, ""\\"\\""]',
        '[{}, ""\\\\\\"\\\\\\""]',
    ],
)
def test_caractere_orphelin_refuse(tmp_path, texte, chunk_size):
    with pytest.raises(ValueError):
        json.loads(texte)
    lus, erreur = _itere(tmp_path / "f.json", texte, chunk_size)
    assert erreur is not None, lus


@pytest.mark.parametrize("chunk_size", [4, 5, 7, 65536])
def test_accolades_et_antislash_dans_les_chaines(tmp_path, chunk_size):
    donnees = ["}", "\\", '\\"}', {"}": "{"}, [{"\\": "}{"}], {}, [{}], "]"]
    lus, erreur = _itere(tmp_path / "f.json", json.dumps(donnees), chunk_size)
    assert erreur is None and lus == donnees
