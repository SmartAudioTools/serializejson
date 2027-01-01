"""append() met en page les éléments comme dump() d'une liste (API-25)."""
import conftest  # noqa: F401
import pytest
import serializejson

BRUT = b"abc\x00" * 9


class Objet:
    pass


def _objet():
    o = Objet()
    o.a = 1
    o.b = BRUT
    return o


@pytest.mark.parametrize("indent", ["\t", 2, None])
@pytest.mark.parametrize(
    "element",
    [BRUT, b"abc", b"", bytearray(BRUT), ["a", BRUT], {"k": {"l": BRUT}},
     _objet(), 1, "é", [1, 2], {"a": 1}],
    ids=["bytes", "ascii", "vide", "bytearray", "liste", "dict", "objet",
         "entier", "str", "liste_simple", "dict_simple"])
def test_append_comme_dump(tmp_path, element, indent):
    valeurs = ["x", element, "y"]
    un, deux = tmp_path / "dump.json", tmp_path / "append.json"
    serializejson.dump(valeurs, str(un), indent=indent)
    encodeur = serializejson.Encoder(str(deux), indent=indent)
    for valeur in valeurs:
        encodeur.append(valeur)
    encodeur.close()
    serializejson.rapidjson.wait_writes()
    assert deux.read_bytes() == un.read_bytes()
