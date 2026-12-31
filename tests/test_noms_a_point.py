"""Renvoi à travers un attribut nommé avec « . » ou « [ » [DAT-45]."""
import pytest

import conftest  # noqa: F401
import serializejson

NOMS = ["a.b", "a[0]", "a['k']", "é.", ".a", "[0]", "a..b", "a.b.c[1].d", "a]", "a b"]


class Objet:
    pass


class AEtat:
    def __getstate__(self):
        return dict(self.__dict__)

    def __setstate__(self, etat):
        self.__dict__.update(etat)


class Fentes:
    __slots__ = ("__dict__",)


CLASSES = [Objet, AEtat, Fentes]


def lit(texte, **options):
    return serializejson.loads(texte, authorized_classes=CLASSES, **options)


@pytest.mark.parametrize("rehydrate", [True, False])
@pytest.mark.parametrize("classe", CLASSES)
@pytest.mark.parametrize("nom", NOMS)
def test_partage_relu(nom, classe, rehydrate):
    partage, objet = Objet(), classe()
    setattr(objet, nom, [partage, {"k": partage}])
    interne = classe()
    setattr(interne, nom, partage)
    interne.zz = partage
    relu = lit(
        serializejson.dumps([objet, partage, interne, getattr(objet, nom)]),
        rehydrate=rehydrate,
    )
    assert getattr(relu[0], nom)[0] is relu[1]
    assert getattr(relu[0], nom)[1]["k"] is relu[1]
    assert getattr(relu[2], nom) is relu[2].zz is relu[1]
    assert relu[3] is getattr(relu[0], nom)


@pytest.mark.parametrize("nom", NOMS)
def test_cycle_et_mise_a_jour(nom):
    objet = Objet()
    setattr(objet, nom, [objet])
    objet.zz = getattr(objet, nom)
    texte = serializejson.dumps(objet)
    relu = lit(texte)
    assert getattr(relu, nom)[0] is relu and relu.zz is getattr(relu, nom)
    vivant = Objet()
    lit(texte, obj=vivant)
    assert getattr(vivant, nom)[0] is vivant and vivant.zz is getattr(vivant, nom)


@pytest.mark.parametrize("nom", NOMS)
def test_iteration(nom, tmp_path):
    objets = [Objet(), Objet()]
    for objet in objets:
        setattr(objet, nom, [Objet()])
        objet.zz = getattr(objet, nom)[0]
    chemin = str(tmp_path / "f.json")
    serializejson.dump(objets, chemin)
    for relu in serializejson.load(chemin, iterator=True, authorized_classes=CLASSES):
        assert relu.zz is getattr(relu, nom)[0]


def test_nom_court_prioritaire():
    objet, partage = Objet(), [1]
    objet.a = Objet()
    objet.a.b = partage
    setattr(objet, "c.d", [2])
    relu = lit(serializejson.dumps([objet, partage]))
    assert relu[1] is relu[0].a.b


@pytest.mark.parametrize("chemin", ["root[0].", "root[0]..a", "root[0].x.y", "root[0].x[", "root[0].a.__class__"])
def test_chemin_faux_refuse(chemin):
    texte = '[{"__class__":"%s.Objet","a":1},{"$ref":"%s"}]' % (__name__, chemin)
    with pytest.raises(Exception):
        lit(texte)


def test_long_chemin_faux_sans_cout_quadratique():
    # 400 000 pas : des minutes si chaque pas relisait tout le chemin
    texte = '[{"__class__":"%s.Objet","a":1},{"$ref":"root[0]%s"}]'
    with pytest.raises(Exception):
        lit(texte % (__name__, ".a" * 400000))


def test_noms_a_point_imbriques():
    objet = racine = Objet()
    for _ in range(100):
        fils = Objet()
        setattr(objet, "a.b", fils)
        objet = fils
    objet.zz = partage = [1]
    relu, liste = lit(serializejson.dumps([racine, partage]))
    for _ in range(100):
        relu = getattr(relu, "a.b")
    assert relu.zz is liste
