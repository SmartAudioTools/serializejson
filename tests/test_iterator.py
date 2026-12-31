import gc
import json
import os
import time
import weakref

import pytest

import rapidjson
import serializejson


def _ecrit_liste(path, elements):
    encoder = serializejson.Encoder(str(path), indent=None)
    for element in elements:
        encoder.append(element)
    encoder.close()


def test_iterator(tmp_path):
    path = str(tmp_path / "my_list.json")
    encoder = serializejson.Encoder(path, indent=None)
    elements = [False, True, 1, 2, "coucou", [1, 2]]
    for element in elements:
        encoder.append(element)
    # le fichier n'est un json complet qu'ici : le tampon de l'encodeur garde
    # le dernier maillon et le crochet fermant jusqu'à la fermeture. Avant, la
    # relecture anticipée voyait un document TRONQUÉ et zip() sautait
    # silencieusement le dernier élément — les six sont maintenant comparés
    encoder.close()
    print(open(path).read())
    for element, loaded_element in zip(elements, serializejson.Decoder(path)):
        assert element == loaded_element
        print(loaded_element)


def test_iterator_via_load(tmp_path):
    # load(path, iterator=True) doit rendre un itérateur qui lit CE fichier
    # (le paramètre file passait à la trappe : défaut préexistant)
    path = tmp_path / "liste.json"
    _ecrit_liste(path, [1, 2, 3])
    assert list(serializejson.load(str(path), iterator=True)) == [1, 2, 3]


def test_iterator_petits_maillons_sans_fil(tmp_path):
    # sous le seuil, l'itération reste sur la voie directe : aucun fil
    # n'est créé (le va-et-vient de fils coûterait plus que le décodage)
    path = tmp_path / "liste.json"
    _ecrit_liste(path, list(range(50)))
    decodeur = serializejson.Decoder(str(path))
    assert list(iter(decodeur)) == list(range(50))
    assert decodeur._avance is None


def test_iterator_avance_anticipe(tmp_path, monkeypatch):
    # la lecture d'avance doit décoder le maillon SUIVANT sans qu'on le
    # demande : après avoir pris le premier, le deuxième apparaît de
    # lui-même dans la file des résultats (seuil à zéro : fil engagé dès
    # le premier maillon)
    monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", 0.0)
    path = tmp_path / "liste.json"
    _ecrit_liste(path, [1, 2, 3])
    decodeur = serializejson.Decoder(str(path))
    iterateur = iter(decodeur)
    assert next(iterateur) == 1  # chauffe des caches, pas encore de fil
    assert decodeur._avance is None
    assert next(iterateur) == 2  # la moyenne passe le seuil : fil engagé
    avance = decodeur._avance
    limite = time.monotonic() + 5.0
    while avance.resultats.qsize() == 0 and time.monotonic() < limite:
        time.sleep(0.001)
    assert avance.resultats.qsize() == 1  # le 3, décodé d'avance
    assert next(iterateur) == 3
    with pytest.raises(StopIteration):
        next(iterateur)
    # le protocole tient au-delà de la fin, et tout est refermé
    with pytest.raises(StopIteration):
        next(iterateur)
    avance.fil.join(5.0)
    assert not avance.fil.is_alive()
    assert avance.file_iter.closed


def test_iterator_abandon_ne_fuit_pas(tmp_path, monkeypatch):
    # itération abandonnée en cours de route : le décodeur meurt, son
    # finaliseur réveille le fil qui se termine et ferme le fichier
    monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", 0.0)
    path = tmp_path / "liste.json"
    _ecrit_liste(path, list(range(6)))
    decodeur = serializejson.Decoder(str(path))
    iterateur = iter(decodeur)
    assert next(iterateur) == 0  # chauffe
    assert next(iterateur) == 1  # fil engagé
    avance = decodeur._avance
    fichier = avance.file_iter
    del iterateur, decodeur     # sans gc.collect() : plus de cycle (API-21)
    avance.fil.join(5.0)
    assert not avance.fil.is_alive()
    assert fichier.closed


def test_iterator_erreur_maillon(tmp_path, monkeypatch):
    # un maillon en erreur (classe non autorisée) lève chez l'appelant à SA
    # place dans la séquence, et l'itération reprend au suivant (API-19)
    monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", 0.0)
    path = tmp_path / "liste.json"
    path.write_bytes(
        b'[1,\n2,\n{"__class__": "collections.Counter", "__init__": [[1, 2]]},'
        b'\n3]'
    )
    decodeur = serializejson.Decoder(str(path))
    iterateur = iter(decodeur)
    assert next(iterateur) == 1  # chauffe
    assert next(iterateur) == 2  # fil engagé : l'erreur arrive par le fil
    with pytest.raises(TypeError):
        next(iterateur)
    assert next(iterateur) == 3
    with pytest.raises(StopIteration):
        next(iterateur)
    avance = decodeur._avance
    assert avance is None or not avance.fil.is_alive()


FAUTIF = b'{"__class__": "collections.Counter", "__init__": [[1, 2]]}'


def _deroule(iterateur):
    recu = []
    while True:
        try:
            recu.append(next(iterateur))
        except StopIteration:
            return recu
        except TypeError:
            recu.append("erreur")


@pytest.mark.parametrize("seuil", [0.0, float("inf")], ids=["fil", "direct"])
@pytest.mark.parametrize("chunk", [7, 65536])
def test_iterator_reprend_apres_erreurs(tmp_path, monkeypatch, seuil, chunk):
    # API-19 : plusieurs éléments refusés, dont le premier, deux à la suite et
    # le dernier ; ce qui suit l'erreur dans l'élément fautif est sauté
    monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", seuil)
    path = tmp_path / "liste.json"
    long = b"[" + FAUTIF + b', "],[}", [1, {"a": [2]}], "' + b"x" * 300 + b'"]'
    path.write_bytes(b"[" + b",\n".join(
        [FAUTIF, b"1", long, FAUTIF, b'"b"', b"[3]", FAUTIF]) + b"]")
    decodeur = serializejson.Decoder(str(path), chunk_size=chunk)
    assert _deroule(iter(decodeur)) == [
        "erreur", 1, "erreur", "erreur", "b", [3], "erreur"]


@pytest.mark.parametrize("seuil", [0.0, float("inf")], ids=["fil", "direct"])
def test_iterator_ref_apres_erreur(tmp_path, monkeypatch, seuil):
    # le rang des éléments reste juste après une erreur : « root[2] » est bien
    # le troisième élément du document
    monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", seuil)
    path = tmp_path / "liste.json"
    path.write_bytes(b"[1," + FAUTIF + b',[7, 8],[{"$ref": "root[3][1]"}, [9]]]')
    recu = _deroule(iter(serializejson.Decoder(str(path))))
    assert recu == [1, "erreur", [7, 8], [[9], [9]]]
    assert recu[3][0] is recu[3][1]


class LitDuJson:
    def __init__(self, texte):
        self.lu = serializejson.loads(texte)


@pytest.mark.parametrize("seuil", [0.0, float("inf")], ids=["fil", "direct"])
@pytest.mark.parametrize("chunk", [7, 65536])
@pytest.mark.parametrize("texte", ["{", "", "[1,", "x"])
def test_iterator_constructeur_qui_lit_du_json(tmp_path, monkeypatch, seuil,
                                               chunk, texte):
    # API-28 : son erreur de lecture est celle de l'élément, pas du fichier
    monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", seuil)
    path = tmp_path / "liste.json"
    nom = LitDuJson.__module__ + ".LitDuJson"
    refus = json.dumps({"__class__": nom, "__init__": [texte]})
    bon = json.dumps({"__class__": nom, "__init__": ["[4]"]})
    path.write_text("[%s, 1, %s, [2, %s], %s, 3]" % (refus, refus, refus, bon))
    iterateur = iter(serializejson.Decoder(
        str(path), chunk_size=chunk, authorized_classes=[LitDuJson]))
    recu = []
    while True:
        try:
            recu.append(next(iterateur))
        except StopIteration:
            break
        except rapidjson.JSONDecodeError as erreur:
            assert "element" not in str(erreur)
            recu.append("erreur")
    assert recu[:4] == ["erreur", 1, "erreur", "erreur"]
    assert recu[4].lu == [4] and recu[5:] == [3]


def test_iterator_defaut_du_fichier_apres_constructeur(tmp_path):
    # le défaut du fichier, lui, garde son message
    path = tmp_path / "liste.json"
    path.write_text('[{"__class__": "%s.LitDuJson", "__init__": ["{"]}, 1, {"a": '
                    % LitDuJson.__module__)
    iterateur = iter(serializejson.Decoder(
        str(path), authorized_classes=[LitDuJson]))
    with pytest.raises(rapidjson.JSONDecodeError):
        next(iterateur)
    assert next(iterateur) == 1
    with pytest.raises(rapidjson.JSONDecodeError, match="not closed"):
        next(iterateur)


@pytest.mark.parametrize("usage", ["neuf", "iter", "next", "loads"])
def test_decodeur_meurt_sans_ramasse_miettes(tmp_path, usage):
    # API-21 : aucun cycle ne retient le décodeur (ni donc son fichier)
    path = tmp_path / "liste.json"
    _ecrit_liste(path, list(range(6)))
    gc.collect()
    gc.disable()
    try:
        decodeur = serializejson.Decoder(str(path))
        if usage == "iter":
            iter(decodeur)
        elif usage == "next":
            next(iter(decodeur))
        elif usage == "loads":
            decodeur.loads('{"a": [1]}')
        temoin = weakref.ref(decodeur)
        del decodeur
        assert temoin() is None
    finally:
        gc.enable()


def test_numpy_array_from_list_sans_cycle():
    numpy = pytest.importorskip("numpy")
    decodeur = serializejson.Decoder(numpy_array_from_list=True)
    lu = decodeur.loads('{"a": [1, 2, 3], "b": ["x", 1]}')
    assert isinstance(lu["a"], numpy.ndarray) and lu["a"].tolist() == [1, 2, 3]
    temoin = weakref.ref(decodeur)
    gc.disable()
    try:
        del decodeur
        assert temoin() is None
    finally:
        gc.enable()


def test_iterator_reiteration(tmp_path, monkeypatch):
    # re-itérer le même décodeur relance une lecture propre : l'ancien fil
    # est arrêté, la séquence repart du début
    monkeypatch.setattr(serializejson, "_SEUIL_LECTURE_AVANCE", 0.0)
    path = tmp_path / "liste.json"
    _ecrit_liste(path, ["a", "b", "c"])
    decodeur = serializejson.Decoder(str(path))
    premier = iter(decodeur)
    assert next(premier) == "a"  # chauffe
    assert next(premier) == "b"  # fil engagé
    ancien = decodeur._avance
    assert list(iter(decodeur)) == ["a", "b", "c"]
    ancien.fil.join(5.0)
    assert not ancien.fil.is_alive()


def test_iterator_index_arme(tmp_path):
    # un dump vers un chemin pose un index par défaut : l'itération doit s'en
    # servir — chaque maillon indexé part au parseur en UNE lecture contiguë,
    # sans scan. Preuve de voie : les plages sont armées et toutes consommées
    objets = [{"img": os.urandom(9000)}, 5, {"img": os.urandom(9000)},
              "petit", None, {"queue": list(range(2000))}]
    for indent in ("\t", None):
        path = tmp_path / f"indexe_{indent is None}.json"
        serializejson.dump(objets, str(path), indent=indent)
        serializejson.wait_writes()
        decodeur = serializejson.Decoder(str(path))
        assert list(decodeur) == objets
        assert decodeur.file_iter.ranges is not None
        assert len(decodeur.file_iter.ranges) == 0


def test_iterator_index_refuse_apres_append_nu(tmp_path):
    # un append sans index périme l'index du dump initial (sa racine ne
    # couvre plus le document) : lit() le refuse, l'itération retombe sur le
    # scan intégral et rend quand même tout
    objets = [{"img": os.urandom(9000)}, 5, {"img": os.urandom(8000)}, None]
    path = tmp_path / "mixte.json"
    serializejson.dump(objets[:2], str(path))
    serializejson.wait_writes()
    encoder = serializejson.Encoder(file=str(path))
    for objet in objets[2:]:
        encoder.append(objet)
    encoder.close()
    decodeur = serializejson.Decoder(str(path))
    assert list(decodeur) == objets
    assert decodeur.file_iter.ranges is None


def test_iterator_chunk_minuscule(tmp_path):
    # un chunk plus petit que les séparateurs entre maillons produisait des
    # tranches vides que le parseur prenait pour la fin du fichier : un dump
    # indenté relu au chunk 7 rendait 1 maillon sur 6, en silence. La relecture
    # sur tranche vide corrige — SAUF quand le vide est le terminateur d'une
    # valeur simple continuée (« null » coupé pile avant sa virgule), qui doit
    # rester une fin de maillon. Les deux cas sont dans ce corpus
    objets = [5, "petit", None, True, {"a": 1}, [1, 2], "fin"]
    for indent in ("\t", None):
        path = tmp_path / f"minuscule_{indent is None}.json"
        serializejson.dump(objets, str(path), indent=indent, index=None)
        serializejson.wait_writes()
        assert list(serializejson.Decoder(str(path), chunk_size=7)) == objets


def test_iterator_chunk_minuscule_echappements(tmp_path):
    # variante du même défaut avec guillemets échappés denses (perdait des
    # maillons sur le binaire d'avant le correctif)
    objets = [('q"' * 30000) + "\\", 5, ('a"' * 100) + "\\", None]
    path = tmp_path / "echappements.json"
    _ecrit_liste(path, objets)
    assert list(serializejson.Decoder(str(path), chunk_size=7)) == objets


if __name__ == "__main__":
    test_iterator()
