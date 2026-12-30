# API-20 : lire élément par élément un fichier coupé finit par une erreur
import io
import types

import pytest

import serializejson
from serializejson import Decoder

FIN = object()
NOMBRE = {"petit": 1, "20 Ko": 4000, "1 Mo": 150000}


def lit(p, **args):
    vus = []
    iterateur = iter(Decoder(str(p), **args))
    try:
        for element in iterateur:
            vus.append(element)
    except serializejson.rapidjson.JSONDecodeError as erreur:
        # ensuite, l'itération est finie
        assert next(iterateur, FIN) is FIN
        return vus, str(erreur)
    assert next(iterateur, FIN) is FIN
    return vus, None


@pytest.fixture(params=[False, True], ids=["directe", "avance"])
def avance(request, monkeypatch):
    if request.param:
        if serializejson._SANS_FILS:
            pytest.skip("pas de fils")
        monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", 0)


@pytest.mark.parametrize("index", [None, "sidecar"])
@pytest.mark.parametrize("coupe", ["entre", "virgule", "milieu"])
@pytest.mark.parametrize("taille", NOMBRE)
def test_fichier_coupe(tmp_path, avance, taille, coupe, index):
    p = tmp_path / "a.json"
    objets = [{"i": i, "l": list(range(i, i + NOMBRE[taille]))}
              for i in range(5)]
    serializejson.dump(objets, str(p), index=index)
    serializejson.wait_writes()
    entier = p.read_bytes()
    assert lit(p) == (objets, None)
    if coupe == "entre":
        reste, complets = entier.rstrip()[:-1].rstrip(), 5
    else:
        ou = entier.index(b'"i": 3' if b'"i": 3' in entier else b'"i":3')
        ou = entier.rindex(b"{", 0, ou)
        reste, complets = (entier[:ou] if coupe == "virgule"
                           else entier[:ou + 12]), 3
    p.write_bytes(reste)
    vus, erreur = lit(p)
    assert vus == objets[:complets]
    assert "not closed" in erreur and "first %d elem" % complets in erreur
    with pytest.raises(ValueError):
        serializejson.load(str(p))


@pytest.mark.parametrize("taille", [4, 5, 7, 11, 64, 65536])
@pytest.mark.parametrize("texte, attendu", [
    ("[12,345", [12]), ("[1,-2.5e1", [1]), ("[1,true", [1]),
    ("[1,tru", [1]), ("[1,null", [1]), ("[1,false", [1]), ("[7", []),
    ("[1,", [1]), ("[ ", []), ("[1 ", [1]), ("[[1],[2]", [[1], [2]]),
    ('["a","b"', ["a", "b"]), ('["a","b', ["a"]), ('["a","b\\', ["a"]),
    ('[{"a":1},{"a":', [{"a": 1}]), ("[[1],[2,3", [[1]]),
])
def test_valeur_coupee(tmp_path, avance, texte, attendu, taille):
    # « 345 » est peut-être le début de « 3456 » : ce n'est pas un élément
    p = tmp_path / "a.json"
    p.write_text(texte)
    vus, erreur = lit(p, chunk_size=taille)
    assert vus == attendu
    assert "not closed" in erreur


@pytest.mark.parametrize("taille", [4, 5, 7, 11, 64, 65536])
@pytest.mark.parametrize("texte, attendu", [
    ("[12,345]", [12, 345]), ("[12,345 ]\n", [12, 345]), ("[]", []),
    ("[ ]", []), ("[true,null,-2.5e1]", [True, None, -25.0]),
    ("[[1],[2]]\n\n", [[1], [2]]), ('["]","a]"]', ["]", "a]"]),
    ('[{"a":[1]}]', [{"a": [1]}]), ("12 345", [12, 345]), ("12", [12]),
])
def test_document_entier(tmp_path, avance, texte, attendu, taille):
    p = tmp_path / "a.json"
    p.write_text(texte)
    assert lit(p, chunk_size=taille) == (attendu, None)


@pytest.mark.parametrize("taille", [4, 5, 7, 11, 64, 65536])
@pytest.mark.parametrize("texte, attendu", [
    ("[1]]", [1]), ("[1]\n[2]", [1]), ("[1] x", [1]), ("[[1]]3", [[1]]),
    ('[1,{"a":2]', [1]), ('{"a":1}]', [{"a": 1}]), ("[1,2}", [1]),
])
def test_document_mal_forme(tmp_path, avance, texte, attendu, taille):
    p = tmp_path / "a.json"
    p.write_text(texte)
    vus, erreur = lit(p, chunk_size=taille)
    assert vus == attendu
    assert erreur


def test_index_en_commentaire(tmp_path, avance):
    p = tmp_path / "a.json"
    for objets in ([list(range(900)), {"b": list(range(800))}],
                   [list(range(900)), 3]):
        serializejson.dump(objets, str(p), index="comment")
        serializejson.wait_writes()
        assert b"//" in p.read_bytes()
        assert lit(p) == (objets, None)


@pytest.mark.parametrize("taille", [1, 2, 3])
@pytest.mark.parametrize("texte, attendu, defaut", [
    ("[12,345]", [12, 345], None), ("[[1,2],[2,3]]\n", [[1, 2], [2, 3]], None),
    ('[{"a":[1,2]},{"b":"]"}]', [{"a": [1, 2]}, {"b": "]"}], None),
    ("[ ]", [], None), ('["a",true]', ["a", True], None),
    ("[12,345", [12], "not closed"), ("[[1,2],[2", [[1, 2]], "not closed"),
    ("[[1,2]]]", [[1, 2]], "after the end"),
])
def test_lectures_courtes(tmp_path, monkeypatch, texte, attendu, defaut,
                          taille):
    # un fichier qui grandit se lit par morceaux de taille quelconque
    vrai = io.FileIO

    class Court:
        FileIO = types.SimpleNamespace(
            read=lambda f, n=-1: vrai.read(f, min(n, taille) if n > 0 else n),
            seek=vrai.seek, tell=vrai.tell, close=vrai.close,
            __init__=vrai.__init__)

        def __getattr__(self, nom):
            return getattr(io, nom)
    monkeypatch.setattr(serializejson, "io", Court())
    p = tmp_path / "a.json"
    p.write_text(texte)
    vus, erreur = lit(p)
    assert vus == attendu
    assert (defaut in erreur) if defaut else erreur is None


@pytest.mark.parametrize("texte, attendu", [
    ("[1,2,\0\0\0", [1, 2]), ('[{"a":1},\0\0', [{"a": 1}]),
    ('[{"a":1}\0\0', [{"a": 1}]), ("[1\n\0\0", [1]), ("[12\0\0", []),
    ("[1,2\0\0\0\0", [1]), ("[true\0", []), ("[1,2]\0\0", [1, 2]),
])
def test_queue_d_octets_nuls(tmp_path, texte, attendu):
    # ce que laisse parfois une coupure de courant
    p = tmp_path / "a.json"
    p.write_text(texte)
    vus, erreur = lit(p)
    assert vus == attendu and erreur is not None
