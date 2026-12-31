"""API-22 : un pathlib.Path (os.PathLike) vaut son chemin, partout."""
import pytest

import serializejson


class Chemin:
    """Un os.PathLike qui n'est pas un pathlib.Path."""

    def __init__(self, chemin):
        self.chemin = chemin

    def __fspath__(self):
        return str(self.chemin)


@pytest.fixture(params=["path", "pathlike"])
def chemin(request, tmp_path):
    p = tmp_path / "a.json"
    return p if request.param == "path" else Chemin(p)


def test_dump_append_load(chemin):
    serializejson.dump([1, 2], chemin)
    serializejson.append(3, chemin)
    assert serializejson.load(chemin) == [1, 2, 3]
    assert serializejson.load(chemin, path="root[1]") == 2
    assert list(serializejson.load(chemin, iterator=True)) == [1, 2, 3]


def test_encoder_decoder(chemin):
    encodeur = serializejson.Encoder(chemin)
    encodeur.append(1)
    encodeur.append([2])
    encodeur.close()
    assert list(serializejson.Decoder(chemin)) == [1, [2]]
    assert serializejson.Decoder(chemin).load() == [1, [2]]
    assert serializejson.Decoder().load(chemin) == [1, [2]]


def test_methodes_de_l_encodeur(chemin):
    encodeur = serializejson.Encoder()
    encodeur.dump({"a": 1}, chemin)
    assert serializejson.load(chemin) == {"a": 1}


def test_chiffre(chemin):
    serializejson.dump([1, "é"], chemin, encryption_key="cle")
    assert serializejson.load(chemin, encryption_key="cle") == [1, "é"]


def test_autre_chose_reste_refuse():
    with pytest.raises(Exception):
        serializejson.load(object())
