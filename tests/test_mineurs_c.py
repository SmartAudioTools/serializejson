"""Mineurs C de CRA-10 : entrées et états limites qui plantaient, mentaient ou
fuyaient. À placer dans tests/ (conftest charge le module compilé)."""

import collections
import os
import sys

import pytest

import serializejson
from serializejson import rapidjson


@pytest.mark.parametrize(
    "document", ["{}\0poubelle", b"{}\0poubelle", "{}\0", b"1\0"]
)
def test_validator_refuse_ce_qui_suit_un_nul(document):
    valide = rapidjson.Validator("{}")
    with pytest.raises(ValueError):
        valide(document)
    with pytest.raises(ValueError):
        rapidjson.Validator(document)


def test_validator_accepte_un_document_sain():
    # témoin : vert aussi avant CRA-10 (garde contre un refus trop large)
    rapidjson.Validator('{"type": "string"}')('"a\\u0000b"')


class EtatCleEntiere:
    def __serializejson__(self):
        return __name__ + ".EtatCleEntiere", (), {1: 2}


def test_recette_a_cle_non_str_sans_systemerror():
    # plusieurs passages : le premier remplit les caches de classe
    for _ in range(3):
        assert '"1": 2' in serializejson.dumps(EtatCleEntiere())


@pytest.mark.parametrize("nombre", [32768, 65537, -32769])
def test_blosc_set_nthreads_hors_int16(nombre):
    with pytest.raises(ValueError):
        rapidjson.blosc_set_nthreads(nombre)


class Feuille:
    pass


class Porte:
    @property
    def enfant(self):
        raise KeyboardInterrupt

    @enfant.setter
    def enfant(self, valeur):
        pass


def test_interruption_pendant_la_recherche_de_l_homologue():
    json = '{"__class__": "%s.Porte", "enfant": {"__class__": "%s.Feuille"}}' % (
        __name__,
        __name__,
    )
    with pytest.raises(KeyboardInterrupt):
        serializejson.loads(json, obj=Porte(), authorized_classes=[Porte, Feuille])


# le cas ', "__init__": []}' est un témoin : vert aussi avant CRA-10
@pytest.mark.parametrize(
    "suite", ["}", ', "x": 1}', ', "__new__": []}', ', "__init__": []}']
)
def test_classe_non_instanciable(suite):
    # tp_new nul : on sautait à l'adresse 0
    with pytest.raises(TypeError):
        serializejson.loads(
            '{"__class__": "types.GeneratorType"' + suite,
            authorized_classes=["types.GeneratorType"],
        )


def fabrique():
    return 0


def test_fabrique_defaultdict_relachee_sur_ref():
    # une fonction, pas `list` : les types natifs sont immortels
    partage = collections.defaultdict(fabrique)
    serializejson.dumps([partage, partage])
    avant = sys.getrefcount(fabrique)
    for _ in range(100):
        serializejson.dumps([partage, partage])
    assert sys.getrefcount(fabrique) - avant < 50


@pytest.mark.skipif(
    not os.environ.get("SERIALIZEJSON_TESTS_GROS"),
    reason="alloue plus de 8 Gio : SERIALIZEJSON_TESTS_GROS=1",
)
def test_str_de_plus_de_4_gio_refuse():
    with pytest.raises(ValueError):
        rapidjson.dumps("a" * (2**32 + 1))
