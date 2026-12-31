"""Index de position : charger un objet d'un json sans lire le reste.

Deux formes de rangement (`index="sidecar"` / `index="comment"`), la même
grammaire de chemins que les `$ref`, et l'exigence qui commande tout le
reste : le chemin doit rendre EXACTEMENT ce que rend le chargement complet,
références partagées comprises.
"""

import datetime
import decimal
import io
import json
import os
import random
import time

import pytest
import rapidjson
import serializejson
from serializejson import indexation

# l'alphabet de la queue de commentaire, réécrit ici EXPRÈS : le test doit
# constater la forme du fichier, pas la relire de la constante qui l'a produite
B64 = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"

try:
    import numpy

    use_numpy = True
except ModuleNotFoundError:
    use_numpy = False

FORMES = ("sidecar", "comment")


class Client:
    def __init__(self, nom=None, notes=None):
        self.nom = nom
        self.notes = notes


def ecrit(tmp_path, obj, forme="sidecar", seuil=64):
    chemin = str(tmp_path / "base.json")
    serializejson.dump(obj, chemin, index=forme, index_threshold=seuil)
    # dump rend la main avant le disque (disk_write_mode vaut "fast_release"),
    # et l'index se range dans le thread d'écriture avec le reste : les tests
    # qui ouvrent le fichier EUX-MÊMES doivent attendre, comme n'importe quel
    # appelant qui le confie à autre chose. load, paths et index le font seuls
    serializejson.wait_writes()
    return chemin


def corpus():
    # assez gros pour que chaque branche dépasse le seuil des tests
    return {"clients": [Client("c%d" % i, list(range(50))) for i in range(10)],
            "meta": {"n": 10, "titre": "corpus"}}


@pytest.mark.parametrize("forme", FORMES)
def test_chemin_rend_la_meme_chose_que_le_chargement_complet(tmp_path, forme):
    chemin = ecrit(tmp_path, corpus(), forme)
    complet = serializejson.load(chemin, authorized_classes=[Client])
    for chemin_objet, attendu in (
        ("root", complet),
        ("root['meta']", complet["meta"]),
        ("root['clients']", complet["clients"]),
        ("root['clients'][3]", complet["clients"][3]),
        ("root['clients'][3].nom", "c3"),
        ("root['meta']['titre']", "corpus"),
    ):
        obtenu = serializejson.load(chemin, path=chemin_objet,
                                    authorized_classes=[Client])
        if isinstance(attendu, Client):
            assert obtenu.nom == attendu.nom and obtenu.notes == attendu.notes
        else:
            assert serializejson.dumps(obtenu) == serializejson.dumps(attendu)


@pytest.mark.parametrize("forme", FORMES)
def test_le_document_reste_chargeable_en_entier(tmp_path, forme):
    chemin = ecrit(tmp_path, corpus(), forme)
    complet = serializejson.load(chemin, authorized_classes=[Client])
    assert [c.nom for c in complet["clients"]] == ["c%d" % i for i in range(10)]


def test_la_forme_sidecar_laisse_un_json_standard(tmp_path):
    chemin = ecrit(tmp_path, corpus(), "sidecar")
    with open(chemin, "rb") as f:
        json.loads(f.read())   # lisible par n'importe quel parseur json
    assert os.path.exists(indexation.chemin_sidecar(chemin))


def test_la_forme_comment_ajoute_sa_queue_au_fichier(tmp_path):
    chemin = ecrit(tmp_path, corpus(), "comment")
    assert not os.path.exists(indexation.chemin_sidecar(chemin))
    with open(chemin, "rb") as f:
        contenu = f.read()
    fin = rapidjson._index_fin(contenu)
    # la queue est de la base 64 derrière « // » : le fichier reste du TEXTE,
    # donc un vrai commentaire, et le document seul reste du json standard
    queue = contenu[fin:]
    assert queue.startswith(b"//") and queue[2:].strip(B64) == b""
    json.loads(contenu[:fin])
    with pytest.raises(ValueError):
        json.loads(contenu)    # ce n'est plus du json standard


@pytest.mark.parametrize("forme", FORMES)
def test_reference_partagee_dans_la_tranche(tmp_path, forme):
    # PIÈGE : le chemin d'un $ref est ABSOLU. Chargé tel quel, {"$ref":
    # "root['a']['b']"} se résoudrait dans la tranche et tomberait sur son
    # propre ['a']['b'] — un autre objet, sans la moindre erreur
    partage = ["X"] * 30
    obj = {"a": {"a": {"b": ["PIEGE"] * 30}, "b": partage, "c": partage},
           "bourre": list(range(100))}
    chemin = ecrit(tmp_path, obj, forme)
    tranche = serializejson.load(chemin, path="root['a']")
    assert tranche["c"] == ["X"] * 30
    assert tranche["b"] is tranche["c"]


@pytest.mark.parametrize("forme", FORMES)
def test_reference_hors_de_la_tranche(tmp_path, forme):
    partage = {"gros": list(range(100))}
    obj = {"a": {"p": partage, "bourre": list(range(100))},
           "b": {"p": partage, "bourre": list(range(100))}}
    chemin = ecrit(tmp_path, obj, forme)
    tranche = serializejson.load(chemin, path="root['b']")
    assert tranche["p"] == partage


def test_references_circulaires_repassent_par_le_document_entier(tmp_path):
    x = Client("x", list(range(100)))
    y = Client("y", list(range(100)))
    x.notes, y.notes = y, x
    chemin = ecrit(tmp_path, {"x": x, "y": y})
    charge = serializejson.load(chemin, path="root['x']",
                                authorized_classes=[Client])
    assert charge.notes.nom == "y"
    assert charge.notes.notes is charge


@pytest.mark.parametrize("forme", FORMES)
def test_index_reduit_a_root_n_est_pas_ecrit(tmp_path, forme):
    # rien n'atteint le seuil : l'index se réduirait à `root`, qui ne dit rien
    # que la taille du fichier ne dise déjà. L'écrire alourdissait un petit
    # json de plus que son propre poids ; le chemin reste chargeable, par
    # l'analyse complète, exactement comme sans index
    chemin = ecrit(tmp_path, corpus(), forme, seuil=1 << 20)
    assert serializejson.paths(chemin) is None
    assert not os.path.exists(indexation.chemin_sidecar(chemin))
    with open(chemin, "rb") as f:
        json.loads(f.read())            # rien n'a été collé derrière
    charge = serializejson.load(chemin, path="root['clients'][2].nom",
                                authorized_classes=[Client])
    assert charge == "c2"


def test_dump_indexe_d_office(tmp_path):
    # `dump` vers un fichier NOMMÉ pose l'index de lui-même : c'est ce qui fait
    # qu'un chemin se charge sans que personne ait eu à demander l'index à
    # l'écriture. La forme par défaut est le fichier VOISIN, qui laisse le
    # document lisible par n'importe quel lecteur json
    chemin = str(tmp_path / "defaut.json")
    serializejson.dump(corpus(), chemin, index_threshold=64)
    serializejson.wait_writes()
    assert os.path.exists(indexation.chemin_sidecar(chemin))
    with open(chemin, "rb") as f:
        json.loads(f.read())           # rien n'a été collé derrière
    assert "root['clients']" in serializejson.paths(chemin)
    charge = serializejson.load(chemin, path="root['clients'][2].nom",
                                authorized_classes=[Client])
    assert charge == "c2"


def test_index_none_laisse_le_json_nu(tmp_path):
    # `index=None` refuse l'index que `dump` pose d'office : le fichier reste
    # du json standard, et le chemin se charge quand même — par l'analyse
    # complète du document, exactement comme avant que l'index existe
    chemin = str(tmp_path / "sans_index.json")
    serializejson.dump(corpus(), chemin, index=None, index_threshold=64)
    assert not os.path.exists(indexation.chemin_sidecar(chemin))
    # sans index, personne n'a attendu l'écriture pour nous (disk_write_mode
    # vaut "fast_release") : lire le fichier soi-même l'exige
    serializejson.wait_writes()
    with open(chemin, "rb") as f:
        json.loads(f.read())           # rien n'a été collé derrière
    assert serializejson.paths(chemin) is None
    charge = serializejson.load(chemin, path="root['clients'][2].nom",
                                authorized_classes=[Client])
    assert charge == "c2"


def test_la_date_departage_les_deux_index(tmp_path):
    # les deux formes cohabitent, et toutes deux bornent bien CE document :
    # rien dans leur contenu ne dit laquelle suivre, c'est la DATE qui tranche
    # — celle que la queue transporte à côté de sa longueur, celle que le
    # sidecar tire de son mtime. Les dates se posent ici à la main : la
    # comparaison se fait à la milliseconde, et deux écritures d'affilée y
    # tombent ensemble
    chemin = ecrit(tmp_path, {"a": list(range(200)), "b": list(range(200))},
                   "comment", seuil=16)
    date = rapidjson._index_queue(chemin)[1]
    index = json.loads(rapidjson._index_lit(chemin, None)[1])
    index["paths"]["root['temoin']"] = index["paths"]["root['a']"]
    sidecar = indexation.chemin_sidecar(chemin)
    with open(sidecar, "wb") as f:
        # en CLAIR : un bloc qui commence par « { » se relit tel quel
        f.write(json.dumps(index).encode("utf-8"))
    os.utime(sidecar, ns=(0, (date + 1000) * 1000000))
    assert "root['temoin']" in serializejson.paths(chemin)
    os.utime(sidecar, ns=(0, (date - 1000) * 1000000))
    assert "root['temoin']" not in serializejson.paths(chemin)


@pytest.mark.parametrize("forme", FORMES)
def test_index_perime_ignore(tmp_path, forme):
    chemin = ecrit(tmp_path, corpus(), forme)
    # réécrit petit : l'index d'office ne trouve plus rien à dire de ce
    # document, et celui d'avant ne le borne plus
    serializejson.dump({"autre": 1}, chemin)
    assert serializejson.paths(chemin) is None
    assert serializejson.load(chemin) == {"autre": 1}


@pytest.mark.parametrize("forme", FORMES)
def test_index_remplace_pas_celui_memorise(tmp_path, forme):
    # l'index lu est gardé en mémoire d'un appel à l'autre : un fichier
    # réécrit ne doit pas continuer d'être lu avec les positions de l'ancien
    # même TAILLE de part et d'autre, mais des positions DIFFÉRENTES : suivre
    # l'index gardé en mémoire découperait le nouveau document au mauvais
    # endroit, et la taille seule ne le verrait pas
    chemin = ecrit(tmp_path, {"a": ["X"] * 100, "b": ["Z"] * 50}, forme)
    assert serializejson.load(chemin, path="root['a']") == ["X"] * 100
    ecrit(tmp_path, {"a": ["X"] * 50, "b": ["Z"] * 100}, forme)
    assert serializejson.load(chemin, path="root['a']") == ["X"] * 50


@pytest.mark.parametrize("forme", FORMES)
def test_index_d_un_fichier_deja_ecrit(tmp_path, forme):
    chemin = str(tmp_path / "base.json")
    serializejson.dump(corpus(), chemin)
    serializejson.index(chemin, forme, threshold=64)
    chemins = serializejson.paths(chemin)
    assert "root['clients'][3]" in chemins
    # `dump` a posé le sien dans la forme par défaut : réindexer dans l'autre
    # forme retire celui-là, sans quoi deux index restent en place et c'est
    # leur date, à la milliseconde, qui dirait au hasard lequel suivre
    assert os.path.exists(indexation.chemin_sidecar(chemin)) \
        == (forme == "sidecar")
    # ré-indexer un fichier déjà indexé ne l'empile pas sur lui-même
    serializejson.index(chemin, forme, threshold=64)
    assert serializejson.paths(chemin) == chemins


@pytest.mark.parametrize("forme", FORMES)
def test_index_sur_un_fichier_ouvert_par_l_appelant(tmp_path, forme):
    chemin = str(tmp_path / "ouvert.json")
    with open(chemin, "wb") as f:
        serializejson.dump(corpus(), f, index=forme, index_threshold=64)
    assert "root['clients'][3]" in serializejson.paths(chemin)
    charge = serializejson.load(chemin, path="root['clients'][3].nom",
                                authorized_classes=[Client])
    assert charge == "c3"


def test_index_sans_chemin_de_fichier_refuse():
    with pytest.raises(Exception):
        serializejson.dumps(corpus(), index="sidecar")


def test_forme_inconnue_refusee():
    with pytest.raises(Exception):
        serializejson.Encoder(index="peut-etre")


def test_chemin_absent_leve(tmp_path):
    chemin = ecrit(tmp_path, corpus())
    with pytest.raises(KeyError):
        serializejson.load(chemin, path="root['clients'][999]",
                           authorized_classes=[Client])


def test_cles_non_str_et_collections(tmp_path):
    obj = {"dico": {2: list(range(50)), (1, 2): "tuple en cle"},
           "ensemble": set(range(50)),
           "tuple": tuple(range(50))}
    chemin = ecrit(tmp_path, obj)
    complet = serializejson.load(chemin)
    for cle in ("dico", "ensemble", "tuple"):
        obtenu = serializejson.load(chemin, path="root['%s']" % cle)
        assert obtenu == complet[cle]


@pytest.mark.skipif(not use_numpy, reason="numpy absent")
def test_charge_un_seul_tableau_numpy(tmp_path):
    obj = {"a": numpy.arange(1000, dtype="int32"),
           "b": numpy.arange(1000, dtype="float64")}
    chemin = ecrit(tmp_path, obj, seuil=256)
    charge = serializejson.load(chemin, path="root['b']")
    assert charge.dtype == numpy.float64 and charge[-1] == 999


def test_balayage_C_identique_au_python():
    # le balayage est porté en C (indexscan.h) ; la version python reste la
    # RÉFÉRENCE, et ce test est ce qui rend le portage vérifiable — clés
    # échappées, accents, enveloppes d'objets, conteneurs vides, document
    # réduit à un scalaire, seuils extrêmes, document borné avant sa fin
    cas = [
        corpus(),
        {"m": [[i * 1.5 + j for j in range(60)] for i in range(60)]},
        {'a"b': list(range(200)), "c\\d": list(range(200)), "éé": [1, 2, 3],
         "ligne\nsuite": list(range(200)), "tab\tici": list(range(200)),
         "é中": list(range(200))},
        {"a": {"b": {"c": {"d": list(range(200))}}}},
        {"a": [], "b": {}, "c": [[], [{}]], "d": list(range(200))},
        list(range(5000)),
        # une chaîne de DONNÉES pleine de ponctuation de structure : elle est
        # sautée d'un bloc, sinon elle ouvrirait des conteneurs fantômes
        {"a": "{[,:}]" * 400, "b": list(range(200))},
        "x" * 2000,
        42,
    ]
    # un json ÉCRIT PAR UN AUTRE OUTIL s'indexe aussi : ses clés portent
    # alors des \uXXXX, paires de substitution comprises, que serializejson
    # n'écrit jamais lui-même (il pose l'utf-8 tel quel)
    ailleurs = [json.dumps({"é中": list(range(60)), "\U0001F600": list(range(60)),
                            "a\tb": list(range(60))},
                           ensure_ascii=True).encode()]
    documents = list(ailleurs)
    for indent in (None, 2):
        encodeur = serializejson.Encoder(indent=indent)
        documents += [encodeur.dumpb(obj) for obj in cas]
    for donnees in documents:
        for seuil in (1, 16, 256, 10 ** 9):
            assert (indexation.balaye(donnees, seuil)
                    == indexation._balaye_python(donnees, seuil))
        # forme "comment" : le document s'arrête avant l'index
        suivi = donnees + b"//eyJ0Ijox" + b"K" + b"B"
        assert (indexation.balaye(suivi, 16, len(donnees))
                == indexation._balaye_python(suivi, 16, len(donnees)))


def cas_ecriture():
    # ce que l'écrivain sait écrire SANS repasser par python, donc sans que le
    # suivi de chemin pousse un segment : enveloppes de bytes (charge en
    # [base64,"b64"]), collections, dates, objets
    return [
        corpus(),
        {"petit": b"\x00\x01\x02" * 40, "gros": bytes(range(256)) * 40,
         "tableau": bytearray(range(256)) * 40, "bourre": list(range(200))},
        {"texte": b"lisible " * 200, "bourre": list(range(200))},
        {"ens": set(range(200)), "tup": tuple(range(200)),
         "dico": {2: list(range(200)), (1, 2): "tuple en cle"}},
        {"a": {"b": {"c": {"d": list(range(200))}}}, "vide": [], "rien": {}},
        [Client("c%d" % i, b"\x80\x81" * 100) for i in range(20)],
        # toutes les enveloppes que l'écrivain compose d'un bloc : leur charge
        # n'a pas de segment de chemin, c'est la clé de la tête qui la nomme
        {"dt": datetime.datetime(2026, 8, 7, 1, 2, 3, 4),
         "d": datetime.date(2026, 8, 7), "t": datetime.time(1, 2, 3),
         "td": datetime.timedelta(days=1, seconds=2),
         "st": time.struct_time((2026, 8, 7, 1, 2, 3, 4, 219, 0)),
         "dec": decimal.Decimal("1.25"), "cx": complex(1, 2),
         "rg": range(0, 10, 2), "sl": slice(1, 9, 3),
         "cl": Client, "fs": frozenset(range(200)),
         "bourre": list(range(200))},
    ]


@pytest.mark.parametrize("indent", (None, 2))
def test_index_ecrit_identique_au_balayage(tmp_path, indent):
    # l'index construit PENDANT l'écriture doit rendre EXACTEMENT le même
    # index que le balayage du fichier écrit : c'est cette égalité stricte,
    # et elle seule, qui interdit à un décalage de position de passer inaperçu
    chemin = str(tmp_path / "ecrit.json")
    for objet in cas_ecriture():
        for seuil in (1, 16, 256):
            encodeur = serializejson.Encoder(index="sidecar", indent=indent,
                                             index_threshold=seuil)
            encodeur.dump(objet, chemin)
            serializejson.wait_writes()
            with open(chemin, "rb") as f:
                donnees = f.read()
            assert (indexation.lit(chemin)["paths"]
                    == indexation.balaye(donnees, seuil))


@pytest.mark.parametrize("forme", FORMES)
@pytest.mark.parametrize("indent", (None, 2))
def test_index_et_grands_str_echappes_par_le_thread(tmp_path, forme, indent):
    # PIÈGE : un grand str part ENTIER au thread d'écriture, échappement
    # compris (FdWriteStream::RawPyStrPropre) — les positions relevées le
    # comptent BRUT, et c'est le rangement qui les corrige des expansions
    # réelles (WriterThread::expansions). L'égalité stricte avec le balayage,
    # qui lit le fichier, est ce qui interdit à un décalage de passer
    # inaperçu ; le chargement sélectif derrière les str referme la preuve.
    dense = 'ligne "avec guillemets"\n\tfin\\' * 3000     # ~90 Ko d'escapes
    propre = "x" * 80000                                  # aucun échappement
    disperse = ("y" * 3000 + "\n") * 30                   # rares et espacés
    accents = "héhé à gogo\n" * 8000                      # non-ascii + escapes
    objet = {"avant": list(range(50)), "dense": dense,
             "milieu": {"propre": propre, "n": list(range(50))},
             "disperse": disperse, "accents": accents,
             "apres": [list(range(30)) for _ in range(20)]}
    chemin = str(tmp_path / "echappe.json")
    for seuil in (16, 256):
        serializejson.dump(objet, chemin, index=forme, index_threshold=seuil,
                           indent=indent)
        serializejson.wait_writes()
        with open(chemin, "rb") as f:
            donnees = f.read()
        fin = rapidjson._index_fin(donnees)
        assert (indexation.lit(chemin)["paths"]
                == indexation.balaye(donnees, seuil, fin))
        assert serializejson.load(chemin, path="root['milieu']") \
            == objet["milieu"]
        assert serializejson.load(chemin, path="root['apres']") \
            == objet["apres"]


def test_index_decale_crie(tmp_path):
    # un index faux d'UN octet rend un objet plausible et faux : la tranche
    # doit ouvrir et refermer un conteneur, faute de quoi le chargement crie
    chemin = str(tmp_path / "decale.json")
    objet = {"a": list(range(200)), "b": list(range(200))}
    serializejson.dump(objet, chemin, index="sidecar", index_threshold=16)
    serializejson.wait_writes()
    sidecar = indexation.chemin_sidecar(chemin)
    index = json.loads(rapidjson._index_lit(chemin, sidecar)[1])
    assert serializejson.load(chemin, path="root['a']") == objet["a"]
    index["paths"]["root['a']"][0] += 1
    # réécrit en CLAIR : un bloc qui commence par « { » se relit tel quel,
    # c'est ce premier octet qui dit s'il a été dégonflé
    with open(sidecar, "wb") as f:
        f.write(json.dumps(index).encode("utf-8"))
    with pytest.raises(indexation.IndexDecale):
        serializejson.load(chemin, path="root['a']")


def test_index_refait_sans_toucher_au_document(tmp_path):
    # PIÈGE : réindexer plus finement ne touche QUE le sidecar. Si le mémo de
    # fraîcheur ne regardait que le document, le second chargement suivrait
    # l'index grossier et ne trouverait pas le chemin que le nouveau apporte
    chemin = str(tmp_path / "refait.json")
    objet = {"a": {"b": list(range(200))}}
    serializejson.dump(objet, chemin, index="sidecar", index_threshold=10 ** 6)
    assert serializejson.load(chemin, path="root['a']") == objet["a"]  # mémorise
    serializejson.index(chemin, threshold=16)
    assert "root['a']['b']" in indexation.lit(chemin)["paths"]


@pytest.mark.skipif(not use_numpy, reason="numpy absent")
@pytest.mark.parametrize("bloquant", ("blocking", "fast_release"))
def test_index_et_base64_encode_par_le_thread(tmp_path, bloquant):
    # PIÈGE : une grosse trame compressée est REMISE TELLE QUELLE au thread
    # d'écriture, qui en fait le base64 plus tard — les octets ne sont donc pas
    # encore écrits quand l'écrivain relève ses positions. Elles restent justes
    # parce que le compte des octets déposés compte la taille ENCODÉE (voir
    # WriterThread::depose) ; sans quoi tout ce qui suit serait décalé.
    # Données incompressibles : la trame doit dépasser la tranche du flux.
    alea = numpy.random.RandomState(0).bytes(400000)
    obj = {"gros": numpy.frombuffer(alea, dtype="uint8"),
           "apres": [{"x": i, "notes": list(range(20))} for i in range(200)]}
    chemin = str(tmp_path / "b64.json")
    encodeur = serializejson.Encoder(index="sidecar", index_threshold=64,
                                     disk_write_mode=bloquant)
    encodeur.dump(obj, chemin)
    serializejson.wait_writes()
    with open(chemin, "rb") as f:
        donnees = f.read()
    index = indexation.lit(chemin)["paths"]
    assert index == indexation.balaye(donnees, 64)
    assert "root['apres'][199]" in index


def test_index_et_compression_differee_aux_bornes_du_seuil(tmp_path):
    # PIÈGE : un bytes compressé AU FIL D'ÉCRITURE est déposé à taille
    # inconnue — ses positions brutes sous-comptent toute la charge (zéro
    # octet poussé au dépôt). L'écrivain retient donc conservativement toute
    # entrée qui a traversé un bloc à taille variable, et l'élagage final
    # retranche au VRAI seuil, sur les positions corrigées. Les deux sens se
    # testent aux bornes : brut < seuil ≤ réel doit RESTER (sans la rétention,
    # l'entrée manque), réel < seuil doit TOMBER (sans l'élagage, elle reste).
    # L'oracle est le balayage, qui lit le fichier : indépendant des positions
    # relevées, il crie dans les deux sens.
    objet = {"grand": random.Random(7).randbytes(70_000),  # -> étiquette b64
             "petit_reel": bytes(range(256)) * 300,        # -> trame courte
             "fin": list(range(30))}
    chemin = str(tmp_path / "borne.json")
    config = dict(bytes_compression="blosc2_zstd",
                  bytes_size_compression_threshold=512)

    def indexe(seuil):
        serializejson.dump(objet, chemin, index="sidecar",
                           index_threshold=seuil, **config)
        serializejson.wait_writes()
        with open(chemin, "rb") as f:
            donnees = f.read()
        lu = indexation.lit(chemin)
        attendu = indexation.balaye(donnees, seuil,
                                    rapidjson._index_fin(donnees))
        if lu is None:                   # réduit à `root` : pas écrit
            assert set(attendu) <= {"root"}
            return {}
        assert lu["paths"] == attendu
        return lu["paths"]

    reference = indexe(16)
    tailles = {cle: bornes[1] - bornes[0] for cle, bornes in reference.items()}
    petit, grand = tailles["root['petit_reel']"], tailles["root['grand']"]
    assert 16 < petit < grand      # sinon les bornes testées se confondent
    assert "root['grand']" in indexe(grand)          # brut « seuil ≤ réel
    assert "root['grand']" not in indexe(grand + 1)  # réel < seuil
    dernier = indexe(petit)
    assert "root['petit_reel']" in dernier and "root['grand']" in dernier


@pytest.mark.skipif(not use_numpy, reason="numpy absent")
def test_index_et_numpy_differe_aux_bornes_du_seuil(tmp_path):
    # PIÈGE : un tableau numpy compressé AU FIL traverse DEUX blocs à taille
    # variable — la charge (zéro octet compté au dépôt) puis son ÉTIQUETTE,
    # écrite d'après la décision du fil ("blosc2*" si la trame gagne, "b64"
    # sinon). Rétention conservative et élagage final doivent tenir avec les
    # deux, dans les deux sens des bornes — mêmes bornes que pour bytes,
    # oracle par balayage. Le cas « brut » (incompressible) exerce le repli
    # du fil : étiquette "b64", charge = octets d'origine du tableau.
    objet = {"grand": (numpy.arange(70_000, dtype=numpy.uint8) % 251),
             "brut": numpy.frombuffer(random.Random(7).randbytes(3000),
                                      dtype=numpy.uint8),
             "fin": list(range(30))}
    chemin = str(tmp_path / "borne_np.json")
    config = dict(bytes_compression="blosc2_zstd",
                  bytes_size_compression_threshold=512)

    def indexe(seuil):
        serializejson.dump(objet, chemin, index="sidecar",
                           index_threshold=seuil, **config)
        serializejson.wait_writes()
        with open(chemin, "rb") as f:
            donnees = f.read()
        lu = indexation.lit(chemin)
        attendu = indexation.balaye(donnees, seuil,
                                    rapidjson._index_fin(donnees))
        if lu is None:                   # réduit à `root` : pas écrit
            assert set(attendu) <= {"root"}
            return {}
        assert lu["paths"] == attendu
        return lu["paths"]

    reference = indexe(16)
    tailles = {cle: bornes[1] - bornes[0] for cle, bornes in reference.items()}
    brut, grand = tailles["root['brut']"], tailles["root['grand']"]
    assert 16 < grand < brut       # sinon les bornes testées se confondent
    assert "root['brut']" in indexe(brut)          # brut « seuil ≤ réel
    assert "root['brut']" not in indexe(brut + 1)  # réel < seuil
    dernier = indexe(grand)
    assert "root['grand']" in dernier and "root['brut']" in dernier


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0,
                    reason="un dossier en lecture seule n'arrête pas root")
@pytest.mark.parametrize("mode", ("blocking", "fast_release"))
def test_index_impossible_a_ranger_crie(tmp_path, mode):
    # PIÈGE : l'index se range dans le THREAD d'écriture, où plus personne
    # n'attend — un sidecar impossible à écrire n'y a plus d'appelant à qui le
    # dire. L'erreur doit sortir quand même : de dump en écriture bloquante,
    # de la prochaine attente en libération rapide. Sans quoi un index
    # silencieusement absent ferait relire tout le document, sans un mot.
    dossier = tmp_path / "ferme"
    dossier.mkdir()
    chemin = str(dossier / "x.json")
    encodeur = serializejson.Encoder(index="sidecar", index_threshold=16,
                                     disk_write_mode=mode)
    fichier = open(chemin, "wb")     # ouvert AVANT : le json, lui, s'écrit
    os.chmod(str(dossier), 0o500)    # plus rien de neuf dans le dossier
    try:
        with pytest.raises(OSError):
            encodeur.dump({"a": list(range(200))}, fichier)
            serializejson.wait_writes()
    finally:
        os.chmod(str(dossier), 0o700)
    assert not os.path.exists(indexation.chemin_sidecar(chemin))
    # l'erreur est CONSOMMÉE : elle ne doit pas revenir hanter le dump suivant
    serializejson.wait_writes()


# ---------------------------------------------------------------- appends
#
# Une liste remplie maillon par maillon s'indexe SANS relire le document : le
# rang du maillon est connu quand c'est l'encodeur qui a rempli la liste depuis
# le début, et ses bornes sont relevées à l'écriture comme celles d'un dump.
# Ce que ces tests gardent : les octets du fichier, qui ne doivent pas bouger
# d'un iota, et l'index, qui doit valoir celui du balayage.


MAILLONS = [{"nom": "c%d" % i, "notes": list(range(30))} for i in range(6)]


def appende(chemin, forme, indent, seuil=64, close=False):
    encodeur = serializejson.Encoder(chemin, indent=indent, index=forme,
                                     index_threshold=seuil)
    for maillon in MAILLONS:
        encodeur.append(maillon, close=close)
    encodeur.close()
    serializejson.wait_writes()


@pytest.mark.parametrize("indent", (None, "\t", "  "))
def test_append_ecrit_les_memes_octets_qu_un_dump_direct(tmp_path, indent):
    # le maillon est écrit par le même écrivain que le document, décalé d'un
    # cran d'indentation et précédé de sa virgule : à l'octet près, on ne doit
    # pas pouvoir dire si la liste a été dumpée d'un coup ou remplie maillon
    # par maillon
    par_appends = str(tmp_path / "appends.json")
    appende(par_appends, None, indent)
    d_un_coup = str(tmp_path / "coup.json")
    serializejson.dump(MAILLONS, d_un_coup, indent=indent)
    serializejson.wait_writes()
    with open(par_appends, "rb") as f:
        with open(d_un_coup, "rb") as g:
            assert f.read() == g.read()


@pytest.mark.parametrize("forme", FORMES)
@pytest.mark.parametrize("indent", (None, "\t"))
def test_append_indexe_au_fil_de_l_eau(tmp_path, forme, indent):
    chemin = str(tmp_path / "appends.json")
    appende(chemin, forme, indent)
    with open(chemin, "rb") as f:
        donnees = f.read()
    index = indexation.lit(chemin)["paths"]
    # l'index tenu pendant les appends vaut CELUI DU BALAYAGE, entrée par
    # entrée : ni maillon manquant, ni borne décalée par la virgule ou par
    # l'indentation ajoutée devant lui
    assert index == indexation.balaye(donnees, 64,
                                      fin=index["root"][1])
    assert "root[3]" in index
    assert serializejson.load(chemin, path="root[3]") == MAILLONS[3]


@pytest.mark.parametrize("forme", FORMES)
def test_append_ferme_a_chaque_tour_garde_tout_l_index(tmp_path, forme):
    # PIÈGE : `close=True` range l'index et rouvre le fichier au tour suivant.
    # Les entrées déjà relevées doivent RESTER chez l'encodeur — les lui
    # prendre ne laissait dans le dernier index que les maillons écrits depuis
    # la fermeture précédente, c'est-à-dire un seul
    chemin = str(tmp_path / "appends.json")
    appende(chemin, forme, None, close=True)
    index = indexation.lit(chemin)["paths"]
    for rang in range(len(MAILLONS)):
        assert "root[%d]" % rang in index
    assert serializejson.load(chemin, path="root[4]") == MAILLONS[4]


@pytest.mark.parametrize("forme", FORMES)
def test_append_sur_liste_deja_remplie(tmp_path, forme):
    # le rang du prochain maillon est inconnu : l'index repasse par le
    # balayage du document, à la fermeture, et doit être complet quand même
    chemin = str(tmp_path / "appends.json")
    serializejson.dump(MAILLONS[:2], chemin)
    serializejson.wait_writes()
    encodeur = serializejson.Encoder(chemin, index=forme, index_threshold=64)
    for maillon in MAILLONS[2:]:
        encodeur.append(maillon)
    encodeur.close()
    serializejson.wait_writes()
    assert serializejson.load(chemin) == MAILLONS
    index = indexation.lit(chemin)["paths"]
    assert "root[5]" in index
    assert serializejson.load(chemin, path="root[5]") == MAILLONS[5]


def test_append_sur_un_fichier_indexe_en_comment(tmp_path):
    # la queue de commentaire suit le crochet fermant : sans la retirer, le
    # document ne finirait plus par « ] » et l'append écrirait à sa suite
    chemin = str(tmp_path / "appends.json")
    serializejson.dump(MAILLONS[:2], chemin, index="comment",
                       index_threshold=64)
    serializejson.wait_writes()
    encodeur = serializejson.Encoder(chemin, index="comment",
                                     index_threshold=64)
    encodeur.append(MAILLONS[2])
    encodeur.close()
    serializejson.wait_writes()
    assert serializejson.load(chemin) == MAILLONS[:3]
    assert "root[2]" in indexation.lit(chemin)["paths"]


GROS_MAILLONS = [
    {"texte": "x" * 80_000},                # propre : bloc Echappe, expansion 0
    {"texte": "ab\n" * 30_000},             # dense : chaque \n grossit l'écrit
    {"texte": ("w" * 5000 + "\n") * 16},    # dispersé
    {"petit": "rien"},                      # sous la tranche : voie normale
]


@pytest.mark.parametrize("close", (False, True))
@pytest.mark.parametrize("forme", FORMES)
def test_append_de_grands_str_garde_l_index_juste(tmp_path, forme, close):
    # les grands str d'un maillon partent au fil d'écriture SANS être lus
    # (Bloc::Echappe) : les positions relevées sont en compte brut, et se
    # corrigent à la fermeture de chaque écrivain (sj_append_ferme).
    # close=True ferme et rouvre entre chaque maillon : chaque écrivain ne
    # corrige que les entrées relevées de son vivant, jamais celles, déjà
    # réelles, des écrivains précédents
    chemin = str(tmp_path / "appends.json")
    encodeur = serializejson.Encoder(chemin, index=forme, index_threshold=64)
    for maillon in GROS_MAILLONS:
        encodeur.append(maillon, close=close)
    encodeur.close()
    serializejson.wait_writes()
    with open(chemin, "rb") as f:
        donnees = f.read()
    index = indexation.lit(chemin)["paths"]
    assert index == indexation.balaye(donnees, 64, fin=index["root"][1])
    rang = len(GROS_MAILLONS) - 2
    assert serializejson.load(chemin, path="root[%d]" % rang) \
        == GROS_MAILLONS[rang]


def test_append_index_sans_destination_crie():
    # un flux mémoire n'a pas de chemin où ranger un index : le taire ferait
    # relire tout le document plus tard, sans un mot
    encodeur = serializejson.Encoder(index="sidecar", index_threshold=64)
    with pytest.raises(Exception):
        encodeur.append(MAILLONS[0], io.BytesIO(), close=True)


def test_balaye_donne_des_tranches_json_valides(tmp_path):
    chemin = ecrit(tmp_path, corpus())
    with open(chemin, "rb") as f:
        donnees = f.read()
    for debut, fin in indexation.lit(chemin)["paths"].values():
        json.loads(donnees[debut:fin])


def test_index_perime_a_taille_egale_crie(tmp_path):
    # DAT-8 : document réécrit SANS son index, à taille égale (deux clés
    # échangées) : root['b'] tombait encore sur un conteneur, celui de 'a',
    # rendu sans erreur. La clé relue devant la tranche le dénonce
    chemin = str(tmp_path / "perime.json")
    objet = {"aaaa": list(range(200)), "bbbb": list(range(200, 400))}
    serializejson.dump(objet, chemin, index="sidecar", index_threshold=10)
    serializejson.wait_writes()
    assert serializejson.load(chemin, path="root['bbbb']") == objet["bbbb"]
    with open(chemin, "rb") as f:
        texte = f.read()
    neuf = (texte.replace(b'"aaaa"', b'"XXXX"').replace(b'"bbbb"', b'"aaaa"')
            .replace(b'"XXXX"', b'"bbbb"'))
    assert len(neuf) == len(texte)
    with open(chemin, "wb") as f:
        f.write(neuf)
    with pytest.raises(indexation.IndexDecale):
        serializejson.load(chemin, path="root['bbbb']")


@pytest.mark.parametrize("cle", ["a\\", "a\\\\b", "x']y", "é\u2603", 'gu"il', "a,\"b"])
def test_index_cles_echappees_restent_fraiches(tmp_path, cle):
    # la vérification de DAT-8 relit la clé écrite : aucune graphie de clé
    # ne doit faire déclarer périmé un index frais
    chemin = str(tmp_path / "cles.json")
    objet = {cle: {"in": list(range(100))}, "z": [list(range(50)), list(range(60))]}
    serializejson.dump(objet, chemin, index="sidecar", index_threshold=10)
    serializejson.wait_writes()
    chemin_obj = "root['%s']" % indexation.chemin_cle(cle)
    assert serializejson.load(chemin, path=chemin_obj) == objet[cle]
    assert serializejson.load(chemin, path=chemin_obj + "['in']") == objet[cle]["in"]
    assert serializejson.load(chemin, path="root['z'][1]") == objet["z"][1]


def test_index_attribut_a_point_reste_frais(tmp_path):
    # [DAT-8] root.a.b désigne l'attribut « a.b » : pas de faux rejet
    import types
    n = types.SimpleNamespace()
    setattr(n, "a.b", list(range(100)))
    f = str(tmp_path / "pt.json")
    serializejson.dump(n, f, index="sidecar", index_threshold=10)
    serializejson._attend_ecritures()
    assert serializejson.load(f, path="root.a.b") == list(range(100))


def test_index_profond_indente_reste_frais(tmp_path):
    # [DAT-8] indentation plus large que la fenêtre de relecture : pas de faux rejet
    obj = list(range(50))
    for _ in range(80):
        obj = {"k": obj}
    f = str(tmp_path / "profond.json")
    serializejson.dump(obj, f, indent="    ", index="sidecar", index_threshold=10)
    serializejson._attend_ecritures()
    assert serializejson.load(f, path="root" + "['k']" * 80) == list(range(50))


@pytest.mark.parametrize("texte", [
    '{"a": /* c */ [1,2,3,4,5,6,7,8,9]}',
    '{"a": [1,2,3,4,5,6,7,8,9] // c\n}',
])
def test_index_document_commente_reste_frais(tmp_path, texte):
    # [DAT-8] un commentaire json autour de la valeur : pas de faux rejet
    f = str(tmp_path / "c.json")
    with open(f, "w") as fichier:
        fichier.write(texte)
    indexation.construit(f, "sidecar", 10)
    assert serializejson.load(f, path="root['a']") == list(range(1, 10))


def test_index_attribut_a_crochet_reste_frais(tmp_path):
    # [DAT-8] root.a[0] peut désigner l'attribut « a[0] »
    import types
    o = types.SimpleNamespace()
    setattr(o, "a[0]", list(range(50)))
    f = str(tmp_path / "cr.json")
    serializejson.dump(o, f, index="sidecar", index_threshold=10)
    serializejson._attend_ecritures()
    assert serializejson.load(f, path="root.a[0]") == list(range(50))


def test_index_cle_a_saut_de_ligne(tmp_path):
    # [DAT-8] _SEGMENT coupait une clé à saut de ligne : rendait un AUTRE objet
    f = str(tmp_path / "nl.json")
    serializejson.dump({"a\nb": {"in": list(range(1, 8))}, "in": [9] * 8}, f,
                       index="sidecar", index_threshold=10)
    serializejson._attend_ecritures()
    assert serializejson.load(f, path="root['a\nb']['in']") == list(range(1, 8))


def test_index_cles_a_barre_echangees_crie(tmp_path):
    # [DAT-8] un « / » devant la tranche ne vaut pas commentaire
    chemin = str(tmp_path / "barre.json")
    objet = {"a/aa": list(range(200)), "b/bb": list(range(200, 400)), "v": "x/y"}
    serializejson.dump(objet, chemin, index="sidecar", index_threshold=10)
    serializejson.wait_writes()
    with open(chemin, "rb") as f:
        texte = f.read()
    neuf = (texte.replace(b'"a/aa"', b'"XXXX"').replace(b'"b/bb"', b'"a/aa"')
            .replace(b'"XXXX"', b'"b/bb"'))
    assert len(neuf) == len(texte) and neuf != texte
    with open(chemin, "wb") as f:
        f.write(neuf)
    with pytest.raises(indexation.IndexDecale):
        serializejson.load(chemin, path="root['b/bb']")


def test_tranche_chargee_une_seule_fois(tmp_path):
    # deux renvois vers une même tranche rendaient deux copies de l'objet
    commun = {"n": [1] * 40}
    premier = {"p": [commun], "q": [commun, 2]}
    chemin = str(tmp_path / "a.json")
    serializejson.dump(
        [premier, {"x": premier["p"], "y": premier["q"], "z": [0] * 90}],
        chemin, index="sidecar", index_threshold=130)
    serializejson.wait_writes()
    lu = serializejson.load(chemin, path="root[1]")
    assert lu["x"][0] == commun and lu["y"][0] is lu["x"][0]
