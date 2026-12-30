"""FIL-4 : les paramètres poussés par un encodeur (serialize_parameters) ne
doivent pas fuir vers un autre encodeur, imbriqué dans le même fil ou dans un
autre fil."""
import sys
import threading

import pytest
import serializejson

import numpy

DONNEE = numpy.arange(64, dtype=numpy.int16)   # lue par le greffon numpy


def _a():
    return serializejson.Encoder(numpy_array_readable_max_size=10 ** 9)


def _b():
    return serializejson.Encoder(numpy_array_readable_max_size=0)


class Imbrique:
    # son __reduce__ appelle un AUTRE encodeur, aux paramètres différents
    def __init__(self, enc):
        self.enc = enc

    def __reduce__(self):
        self.enc.dumps([DONNEE])
        return (dict, ())


def test_dump_imbrique_garde_ses_parametres():
    a = _a()
    attendu = a.dumps([DONNEE, DONNEE])
    obtenu = a.dumps([DONNEE, Imbrique(_b()), DONNEE])
    # A écrit ses tableaux en liste lisible, même après le dump imbriqué de B
    assert "numpyB64" not in attendu
    assert "numpyB64" not in obtenu


@pytest.mark.xfail(strict=True, reason="FIL-4 : serialize_parameters global, "
                   "rouge 3/3 sur 2522d34")
def test_deux_fils():
    a, b = _a(), _b()
    ra, rb = a.dumps([DONNEE] * 4), b.dumps([DONNEE] * 4)
    ecarts = []
    ancien = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        def boucle(enc, ref):
            for _ in range(300):
                if enc.dumps([DONNEE] * 4) != ref:
                    ecarts.append(enc)
        fils = [threading.Thread(target=boucle, args=c)
                for c in ((a, ra), (b, rb))]
        for f in fils:
            f.start()
        for f in fils:
            f.join()
    finally:
        sys.setswitchinterval(ancien)
    assert ecarts == []
