"""Constructeur ou __setstate__ qui copie un conteneur ancêtre du document :
dict ancêtre [DAT-54], conteneur qui tient l'objet lui-même [DAT-55] ;
constructeur qui relit avec le décodeur en train de lire [DAT-56]."""

import time
import conftest  # noqa: F401
import pytest

import serializejson


class Init:
    def __init__(self, source, autre=None):
        self.copie = source.copy()
        self.autre = autre


class New:
    def __new__(cls, source, autre=None):
        objet = object.__new__(cls)
        objet.copie = source.copy()
        objet.autre = autre
        return objet


class Etat:
    def __setstate__(self, etat):
        self.copie = etat["source"].copy()


class Boite:
    pass


class Paire:
    def __init__(self, x, y=None):
        self.x = x
        self.y = y


class Relit:
    decodeur = None

    def __init__(self, texte):
        self.lu = Relit.decodeur.loads(texte)


CLASSES = [Init, New, Etat, Boite, Paire, Relit]
MODES = pytest.mark.parametrize("rehydrate", [True, False])


def nom(classe):
    return f'"__class__": "{classe.__module__}.{classe.__qualname__}"'


def objet(classe, source):
    cle = {Init: "__init__", New: "__new__"}.get(classe)
    args = f'"{cle}": [{source}]' if cle else f'"source": {source}'
    return "{%s, %s}" % (nom(classe), args)


def lit(texte, rehydrate, **options):
    return serializejson.loads(
        texte, authorized_classes=CLASSES, rehydrate=rehydrate, **options)


@MODES
@pytest.mark.parametrize("vivant", [None, "vide", "meme"])
@pytest.mark.parametrize("classe", [Init, New, Etat])
def test_dict_ancetre(classe, vivant, rehydrate):
    """[DAT-54] l'objet n'entre dans le dict qu'une fois fini"""
    texte = '{"a": 1, "o": %s, "b": 2}' % objet(classe, '{"$ref": "root"}')
    obj = {} if vivant == "vide" else lit(texte, rehydrate) if vivant else None
    lu = lit(texte, rehydrate, obj=obj)
    assert lu["o"].copie == {"a": 1}
    assert list(lu) == ["a", "o", "b"] and lu["b"] == 2


@MODES
@pytest.mark.parametrize("classe", [Init, New, Etat])
def test_dict_ancetre_objet_englobant(classe, rehydrate):
    """[DAT-54] l'enveloppe d'un objet englobant n'y est pas non plus"""
    texte = '{"a": 1, "e": {%s, "x": %s}, "b": 2}' % (
        nom(Boite), objet(classe, '{"$ref": "root"}'))
    lu = lit(texte, rehydrate)
    assert lu["e"].x.copie == {"a": 1}
    assert type(lu["e"]) is Boite and list(lu) == ["a", "e", "b"]


@MODES
@pytest.mark.parametrize("classe", [Init, New])
@pytest.mark.parametrize("chemin", ["root", "root['a']", "root[0]"])
@pytest.mark.parametrize("args", ['[%s, 5]', '{"k": %s}', '[[1, %s]]'])
def test_conteneur_de_soi_meme(args, chemin, classe, rehydrate):
    """[DAT-55] la copie tient l'objet, comme avec pickle"""
    document = objet(classe, args % ('{"$ref": "%s"}' % chemin))
    texte = {"root": "%s", "root['a']": '{"a": %s}', "root[0]": "[%s]"}[
        chemin] % document
    lu = lit(texte, rehydrate)
    lu = {"root": lambda: lu, "root['a']": lambda: lu["a"],
          "root[0]": lambda: lu[0]}[chemin]()
    place = {"[%s, 5]": lambda: lu.copie[0], '{"k": %s}': lambda: lu.copie["k"],
             "[[1, %s]]": lambda: lu.copie[0][1]}[args]
    assert type(lu) is classe and place() is lu


@MODES
def test_objet_interne_atteint_par_la_seule_copie(rehydrate):
    """[DAT-55] son enveloppe copiée est remplacée, et son contenu aussi"""
    interne = objet(New, '[{"$ref": "root.__new__[0][0]"}, {"$ref": "root"}]')
    lu = lit(objet(New, "[%s]" % interne), rehydrate)
    assert type(lu) is New and type(lu.copie[0]) is New
    # seul élément lu au moment de la copie
    assert lu.copie[0].copie == [lu.copie[0]]


INTERNE = '[{"b": 1}, {"$ref": "root[0]"}]'


def relit_avec(texte, rehydrate, obj=None):
    Relit.decodeur = serializejson.Decoder(
        authorized_classes=CLASSES, rehydrate=rehydrate)
    return Relit.decodeur.loads(texte, obj=obj)


@MODES
@pytest.mark.parametrize("vivant", [False, True])
def test_relit_avec_le_meme_decodeur(vivant, rehydrate):
    """[DAT-56] la lecture englobante garde ses renvois"""
    import json

    un = '{%s, "__init__": [[{"$ref": "root[\'a\']"}]]}' % nom(Paire)
    texte = '{"a": {%s, "__init__": [[%s]]}, "b": {%s, "__init__": [%s]}, "c": {"$ref": "root[\'a\']"}}' % (
        nom(Paire), un, nom(Relit), json.dumps(INTERNE))
    lu = relit_avec(texte, rehydrate, obj={} if vivant else None)
    assert lu["b"].lu[1] is lu["b"].lu[0] == {"b": 1}
    assert lu["a"].x[0].x[0] is lu["a"] is lu["c"]


@MODES
def test_erreur_gardee_apres_une_relecture(rehydrate):
    """[DAT-56] l'objet contenu dans ses propres arguments reste signalé"""
    import json

    un = '{%s, "__init__": [[{"$ref": "root[\'a\']"}]]}' % nom(Paire)
    texte = '{"a": {%s, "__init__": [[%s], 7]}, "b": {%s, "__init__": [%s]}}' % (
        nom(Paire), un, nom(Relit), json.dumps(INTERNE))
    with pytest.raises(TypeError, match="its own constructor arguments"):
        relit_avec(texte, rehydrate)
    # le décodeur ressert après l'échec
    assert Relit.decodeur.loads(INTERNE)[1] == {"b": 1}


@MODES
def test_relit_pendant_une_iteration(tmp_path, rehydrate):
    """[DAT-56] l'itération aussi"""
    import json

    chemin = tmp_path / "objets.json"
    chemin.write_text('[{%s, "__init__": [%s]}, 3]' % (
        nom(Relit), json.dumps(INTERNE)))
    Relit.decodeur = serializejson.Decoder(
        str(chemin), authorized_classes=CLASSES, rehydrate=rehydrate)
    premier, second = list(Relit.decodeur)
    assert premier.lu[1] is premier.lu[0] and second == 3


class Trie:
    def __init__(self, points):
        points.sort(key=lambda p: p["n"])
        self.points = list(points)


class Insere:
    def __init__(self, listes):
        self.x = listes[0][-1]
        listes[0].insert(0, "neuf")


class Ecrase:
    def __init__(self, listes):
        self.x = listes[0][-1]
        listes[0][-1] = 0


class Nomme:
    def __init__(self, source=None, autre=None):
        self.copie = source.copy() if hasattr(source, "copy") else source
        self.autre = autre


def _lit(document, rehydrate):
    return serializejson.loads(
        document.replace("@", __name__ + "."), rehydrate=rehydrate,
        authorized_classes=[Trie, Insere, Ecrase, Nomme])


@pytest.mark.parametrize("rehydrate", [True, False])
def test_constructeur_qui_trie_ses_arguments(rehydrate):
    o = _lit('{"o": {"__class__": "@Trie", "__init__": [[{"n": 2},'
             ' {"n": 1, "p": {"$ref": "root.o"}}]]}}', rehydrate)["o"]
    assert [p["n"] for p in o.points] == [1, 2]
    assert o.points[0]["p"] is o


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", ["Insere", "Ecrase"])
def test_constructeur_qui_change_ses_arguments(classe, rehydrate):
    o = _lit('{"o": {"__class__": "@%s", "__init__": [[[{"k": 1,'
             ' "s": {"$ref": "root.o"}}]]]}}' % classe, rehydrate)["o"]
    assert o.x["k"] == 1
    assert o.x["s"] is o


@pytest.mark.parametrize("rehydrate", [True, False])
def test_cle_repetee_dans_les_arguments_rend_la_main(rehydrate):
    with pytest.raises(TypeError, match="its own constructor arguments"):
        _lit('{"o": {"__class__": "@Nomme", "__init__": {"source": 1, "autre":'
             ' {"$ref": "root"}, "source": {"$ref": "root.o"}}}}', rehydrate)


class Double:
    def __init__(self, liste):
        liste.extend(liste)
        self.copie = list(liste)


@pytest.mark.parametrize("rehydrate", [True, False])
def test_constructeur_qui_double_sa_liste(rehydrate):
    o = serializejson.loads(
        '{"o": {"__class__": "%s.Double", "__init__": [[1, {"$ref": "root.o"}]]}}'
        % __name__, rehydrate=rehydrate, authorized_classes=[Double])["o"]
    assert not [v for v in o.copie if type(v) is dict]
    assert o in o.copie


class Garde:
    def __init__(self, a):
        self.a = a


def test_lectures_en_echec_sans_accumulation():
    decodeur = serializejson.Decoder(authorized_classes=[Garde])
    mauvais = ('{"o": {"__class__": "%s.Garde", "__init__": '
               '[{"a": {"$ref": "root.o"}}, 1, ]}}' % __name__)
    tailles = []
    for _ in range(4):
        with pytest.raises(ValueError):
            decodeur.loads(mauvais)
        tailles.append(len(decodeur.__dict__["_finis"]))
    assert len(set(tailles)) == 1


@pytest.mark.parametrize("rehydrate", [True, False])
def test_longue_liste_partagee_lue_une_fois(rehydrate):
    commun = [1] * 400000
    objets = [Garde.__new__(Garde) for _ in range(8000)]
    for o in objets:
        o.a = commun
    texte = serializejson.dumps([commun] + objets)
    debut = time.process_time()
    relu = serializejson.loads(
        texte, rehydrate=rehydrate, authorized_classes=[Garde])
    assert time.process_time() - debut < 2   # rebalayée par objet : 5 s
    assert relu[-1].a is relu[0]


@pytest.mark.parametrize("rehydrate", [True, False])
def test_lecture_apres_un_echec(rehydrate):
    def objet(classe, arguments):
        return '{"__class__": "%s.%s", "__init__": %s}' % (
            __name__, classe, arguments)

    x = objet("Init", '[{"k": %s}]' % objet(
        "Garde", '[[{"$ref": "root[\'x\']"}, 7]]'))
    mauvais = '{"x": %s, "t": %s}' % (x, objet("Garde", "[1, 2, 3]"))
    # premier renvoi du document : vers un objet ouvert, avant x
    bon = '{"s": %s, "o": {"$ref": "root[\'s\']"}}, "x": %s}' % (
        objet("Garde", "[1]")[:-1], x)
    decodeur = serializejson.Decoder(
        rehydrate=rehydrate, authorized_classes=[Init, Garde])
    with pytest.raises(TypeError):
        decodeur.loads(mauvais)
    for _ in range(2):
        x_lu = decodeur.loads(bon)["x"]
        k = x_lu.copie["k"]
        assert type(k) is Garde and k.a == [x_lu, 7]


@pytest.mark.parametrize("rehydrate", [True, False])
def test_iteration_d_objets_dans_la_liste_copiee(rehydrate, tmp_path):
    chemin = str(tmp_path / "liste.json")
    objet = ('{"o": {"__class__": "%s.Init", "__init__": '
             '[[{"$ref": "root[%%d].o"}]]}}' % __name__)
    with open(chemin, "w") as fichier:
        fichier.write("[%s]" % ", ".join(objet % i for i in range(3)))
    relus = list(serializejson.Decoder(
        chemin, rehydrate=rehydrate, authorized_classes=[Init]))
    assert len(relus) == 3
    assert all(r["o"].copie == [r["o"]] for r in relus)
