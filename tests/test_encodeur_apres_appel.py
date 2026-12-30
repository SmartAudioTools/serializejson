# -*- coding: utf-8 -*-
"""Ce que l'encodeur garde d'un appel à l'autre (FIL-4b, API-13), et la trame
blosc2 aux tailles forgées (CRA-10b)."""
import base64
import gc
import re
import weakref

import pytest

import serializejson


class Objet:
    def __init__(self):
        self.a = 1


class Casse:
    def __getstate__(self):
        raise ValueError("refus volontaire")


def test_objet_ecrit_liberable():
    # FIL-4b : `_root` gardait en vie le dernier objet écrit
    e = serializejson.Encoder()
    o = Objet()
    faible = weakref.ref(o)
    e.dumps(o)
    del o
    gc.collect()
    assert faible() is None
    assert e.dumps([1]) == serializejson.dumps([1])


def test_objet_liberable_apres_un_echec():
    e = serializejson.Encoder()
    o = Objet()
    faible = weakref.ref(o)
    try:
        e.dumps([o, Casse()])
    except ValueError:
        pass
    else:
        pytest.fail("l'erreur devait sortir")
    del o
    gc.collect()
    assert faible() is None
    assert e.dumps([1]) == serializejson.dumps([1])


class Reduit:
    def __reduce__(self):
        return complex, (1, 2)


@pytest.mark.parametrize("echec", [True, False])
def test_dump_imbrique(echec):
    # un __getstate__ qui se sert du même encodeur : l'appel englobant garde
    # son mémo, que l'appel imbriqué réussisse ou non
    e = serializejson.Encoder()

    class Imbrique:
        def __getstate__(self):
            try:
                e.dumps([Casse()] if echec else [Reduit()])
            except ValueError:
                assert echec
            return {"a": 1}

    partage = Reduit()
    attendu = serializejson.dumps([{"a": 1}, partage, partage])
    obtenu = e.dumps([Imbrique(), partage, partage])
    assert obtenu.count("$ref") == attendu.count("$ref") == 1
    assert "_already_serialized" not in e.__dict__
    assert e._root is None


def test_retour_a_la_voie_native():
    # API-13 (1) : le None posé par une recette remplacée sur l'instance était
    # relu comme méthode, l'encodeur restait sur la voie python
    e = serializejson.Encoder()
    objet = {2: "b", (1, 2): "c"}
    e.default = e.default
    e.dumps(objet)
    assert e.__dict__["_cle_json"] is None
    del e.default
    e.chunk_size = e.chunk_size      # tout réglage rebâtit les paramètres
    assert e.dumps(objet) == serializejson.dumps(objet)
    assert e.__dict__["_cle_json"] is not None


def test_reference_hors_document_dans_une_cle():
    # API-13 (2) : TypeError (None + str) sur la voie des clés
    with pytest.raises(ValueError, match="not in the document"):
        serializejson.dumps({(1, serializejson.Reference(Objet())): 1})


@pytest.mark.skipif(not serializejson.use_blosc2_cpp, reason="libblosc2 absente")
@pytest.mark.parametrize("nbytes", [0xFFFFFFFF, 0x80000000])
def test_trame_blosc2_taille_forgee(nbytes):
    # CRA-10b : 2**32-1 relu en int32 vaut -1, le code d'échec. libblosc2
    # refuse ces entêtes avant toute décompression : témoin de ce refus
    s = serializejson.dumps(b"\0\1\2\3" * 25000,
                            bytes_compression=("blosc2_zstd", 1),
                            bytes_size_compression_threshold=512)
    charge = re.search(r'"(?:\d+:)?([A-Za-z0-9+/=]{40,})"', s).group(1)
    trame = bytearray(base64.b64decode(charge))
    trame[4:8] = nbytes.to_bytes(4, "little")
    forge = s.replace(charge, base64.b64encode(trame).decode())
    with pytest.raises(ValueError):
        serializejson.loads(forge)
