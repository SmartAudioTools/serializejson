"""[DAT-51] un constructeur copie une liste ancêtre encore ouverte : la copie ne garde aucune enveloppe brute."""
import conftest  # noqa: F401
import pytest
import serializejson

geste = None


class Englobe:
    def __init__(self, f=None):
        self.f = f


class ParInit:
    def __init__(self, liste):
        self.copie = list(liste)
        if geste is not None:
            geste(liste)

    def __reduce__(self):
        return (ParInit, (self.source,))


class ParInitPuisEtat:
    def __init__(self, liste):
        self.copie = list(liste)

    def __reduce__(self):
        return (ParInitPuisEtat, (self.source,), {"avec": self.source})


class ParNew:
    def __new__(cls, liste=()):
        self = object.__new__(cls)
        self.copie = list(liste)
        return self

    def __getnewargs__(self):
        return (self.source,)

    def __getstate__(self):
        return None


class ParListe:
    """reçoit la liste dans un argument, et non comme argument"""

    def __init__(self, couple):
        self.copie = list(couple[1])

    def __reduce__(self):
        return (ParListe, ([0, self.source],))


CLASSES = [Englobe, ParInit, ParInitPuisEtat, ParNew, ParListe]
FORMES = {
    "direct": lambda o: o,
    "englobe": lambda o: Englobe(o),
    "deux listes": lambda o: Englobe([7, Englobe([o])]),
}


@pytest.fixture(autouse=True)
def sans_geste():
    global geste
    geste = None
    yield
    geste = None


def document(classe, forme):
    objet = object.__new__(classe)
    racine = [1]
    objet.source = racine
    racine += [FORMES[forme](objet), 2]
    racine.append(racine[1])
    return serializejson.dumps(racine)


def interieur(x):
    while isinstance(x, (Englobe, list)):
        x = x[-1] if isinstance(x, list) else x.f
    return x


def lit(texte, **options):
    return serializejson.loads(texte, authorized_classes=CLASSES, **options)


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("forme", FORMES)
@pytest.mark.parametrize("classe", CLASSES[1:])
def test_copie_sans_enveloppe(classe, forme, rehydrate):
    lu = lit(document(classe, forme), rehydrate=rehydrate)
    objet = interieur(lu[1])
    assert type(objet) is classe
    assert objet.copie == [1]
    assert lu[0] == 1 and lu[2] == 2 and lu[3] is lu[1] and len(lu) == 4
    if classe is ParInitPuisEtat:
        assert objet.avec is lu


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("nom", ["vide", "ajoute", "insere", "double"])
def test_constructeur_qui_change_la_liste(nom, rehydrate):
    global geste
    geste, debut = {
        "vide": (lambda w: w.clear(), []),
        "ajoute": (lambda w: w.append(9), [1, 9]),
        "insere": (lambda w: w.insert(0, 9), [9, 1]),
        "double": (lambda w: w.extend(w), [1, 1]),
    }[nom]
    objet = object.__new__(ParInit)
    racine = [1]
    objet.source = racine
    racine += [Englobe(objet), 2]
    lu = lit(serializejson.dumps(racine), rehydrate=rehydrate)
    assert lu[: len(debut)] == debut and lu[-1] == 2 and len(lu) == len(debut) + 2
    assert type(lu[-2]) is Englobe and lu[-2].f.copie == [1]


@pytest.mark.parametrize("rehydrate", [True, False])
def test_constructeur_qui_leve(rehydrate):
    global geste

    def geste(w):
        raise ValueError("refus")

    texte = document(ParInit, "deux listes")
    with pytest.raises(ValueError, match="refus"):
        lit(texte, rehydrate=rehydrate)
    geste = None
    assert interieur(lit(texte, rehydrate=rehydrate)[1]).copie == [1]


def test_mise_a_jour_d_un_objet_vivant():
    texte = document(ParInit, "englobe")
    vivant = lit(texte)
    lu = lit(texte, obj=vivant)
    assert type(lu[1]) is Englobe and type(lu[1].f) is ParInit
    assert not any(isinstance(v, dict) for v in lu[1].f.copie)


@pytest.mark.parametrize("vivant", ["vide", "meme"])
@pytest.mark.parametrize("forme", FORMES)
@pytest.mark.parametrize("classe", CLASSES[1:])
def test_mise_a_jour(classe, forme, vivant):
    """[DAT-52] avec obj=, rehydrate=False"""
    texte = document(classe, forme)
    obj = [] if vivant == "vide" else lit(texte)
    lu = lit(texte, obj=obj, rehydrate=False)
    assert lu is obj
    assert not any(type(x) is dict for x in interieur(lu[1]).copie)
    assert lu[3] is lu[1] and lu[2] == 2
