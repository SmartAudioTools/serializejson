"""[DAT-53] un objet contenu dans ses propres arguments : relu entier, ou une erreur qui le nomme, jamais amputé."""
import conftest  # noqa: F401
import pytest
import serializejson


class Un:
    def __init__(self, x):
        self.x = x


class Deux:
    def __init__(self, x, y=None):
        self.x = x
        self.y = y


class Strict:
    def __init__(self, x, y):
        if y is None:
            raise ValueError("y")
        self.x = x
        self.y = y


class Exigeant:
    def __init__(self, x):
        raise ValueError("refus")


CLASSES = [Un, Deux, Strict, Exigeant]
MODES = [{"rehydrate": True}, {"rehydrate": False}]


def nom(classe):
    return "%s.%s" % (classe.__module__, classe.__qualname__)


def enveloppe(classe, arguments):
    return '{"__class__":"%s","__init__":%s}' % (nom(classe), arguments)


def lit(texte, **options):
    return serializejson.loads(texte, authorized_classes=CLASSES, **options)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("classe", [Deux, Strict])
@pytest.mark.parametrize("place, chemin", [("%s", "root"), ('{"a":%s}', "root['a']")])
def test_argument_suivant_pas_encore_lu(place, chemin, classe, mode):
    interne = enveloppe(Un, '{"$ref":"%s"}' % chemin)
    texte = place % enveloppe(classe, "[[%s],7]" % interne)
    with pytest.raises(TypeError, match=nom(classe) + ".*its own constructor arguments"):
        lit(texte, **mode)


@pytest.mark.parametrize("mode", MODES)
def test_argument_nomme_suivant(mode):
    interne = enveloppe(Un, '{"$ref":"root"}')
    with pytest.raises(TypeError, match=nom(Deux) + ".*its own constructor arguments"):
        lit(enveloppe(Deux, '{"x":[%s],"y":7}' % interne), **mode)


@pytest.mark.parametrize("mode", MODES)
def test_argument_encore_enveloppe(mode):
    # l'argument en cours de lecture était passé à l'état de dict
    interne = enveloppe(Un, '[{"$ref":"root"}]')
    with pytest.raises(TypeError, match=nom(Un) + ".*its own constructor arguments"):
        lit(enveloppe(Un, "[%s]" % interne), **mode)


@pytest.mark.parametrize("mode", MODES)
def test_erreur_du_constructeur_gardee_en_cause(mode):
    interne = enveloppe(Un, '{"$ref":"root"}')
    with pytest.raises(TypeError, match=nom(Exigeant)) as erreur:
        lit(enveloppe(Exigeant, "[[%s]]" % interne), **mode)
    assert isinstance(erreur.value.__cause__, ValueError)


@pytest.mark.parametrize("mode", MODES + [{"rehydrate": False, "obj": []}])
def test_renvoi_seul_argument_dans_une_liste(mode):
    interne = enveloppe(Un, '{"$ref":"root[0]"}')
    texte = "[%s]" % enveloppe(Deux, "[[%s],7]" % interne)
    with pytest.raises(TypeError, match=nom(Un) + ".*its own constructor arguments|circular"):
        lit(texte, **mode)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("arguments", ["[7,[%s]]", '{"x":7,"y":[%s]}'])
def test_dernier_argument_relu(arguments, mode):
    objet = lit(enveloppe(Deux, arguments % enveloppe(Un, '{"$ref":"root"}')), **mode)
    assert objet.x == 7 and objet.y[0].x is objet


@pytest.mark.parametrize("mode", MODES)
def test_argument_partage_deja_cree(mode):
    # un vrai argument partagé déjà créé n'est pas concerné
    un = Un(3)
    a, b = lit(serializejson.dumps([un, Un(un)]), **mode)
    assert b.x is a


@pytest.mark.parametrize("mode", MODES)
def test_decodeur_reutilisable_apres_erreur(mode):
    decodeur = serializejson.Decoder(authorized_classes=CLASSES, **mode)
    interne = enveloppe(Un, '{"$ref":"root"}')
    for _ in range(3):
        with pytest.raises(TypeError, match="constructor arguments"):
            decodeur.loads(enveloppe(Deux, "[[%s],7]" % interne))
        assert decodeur.loads(enveloppe(Deux, "[[%s]]" % interne)).y is None


@pytest.mark.parametrize("mode", MODES)
def test_dict_en_argument_avec_dotdict(mode):
    interne = enveloppe(Un, '[[{"$ref":"root"}]]')
    objet = lit(enveloppe(Un, '[{"a":[%s]}]' % interne), dotdict=True, **mode)
    assert objet.x["a"][0].x[0] is objet


class Relit:
    decodeur = None

    def __init__(self, x):
        self.x = x
        self.y = self.decodeur.loads("5")


def test_constructeur_qui_relit_avec_le_meme_decodeur():
    Relit.decodeur = serializejson.Decoder(
        authorized_classes=CLASSES + [Relit], rehydrate=False)
    interne = enveloppe(Un, '[[{"$ref":"root[\'o\']"}]]')
    objet = Relit.decodeur.loads('{"o":%s}' % enveloppe(Relit, "[[%s]]" % interne))["o"]
    assert objet.y == 5 and objet.x[0].x[0] is objet


@pytest.mark.parametrize("mode", MODES)
def test_classe_non_autorisee_reste_nommee_comme_telle(mode):
    interne = enveloppe(Un, '{"$ref":"root"}')
    with pytest.raises(TypeError, match="is not in authorized_classes"):
        serializejson.loads(enveloppe(Deux, "[[%s]]" % interne),
                            authorized_classes=[Un], **mode)
