"""Entrées forgées qui plantaient le processus (CRA-*).

Chaque cas tourne dans un SOUS-PROCESSUS : un plantage C tue l'interpréteur.
Attendu : le processus finit normalement (exception python permise, signal
interdit)."""

import os
import subprocess
import sys
import textwrap

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))

ENTETE = """
import sys
sys.path.insert(0, %r)
import conftest, serializejson
""" % TESTS


def lance(code, attendu_ok=None):
    """Lance `code` ; rend (code retour, dernière ligne de sortie)."""
    r = subprocess.run(
        [sys.executable, "-c", ENTETE + textwrap.dedent(code)],
        capture_output=True, text=True, timeout=120,
        cwd=os.path.dirname(TESTS),
    )
    assert r.returncode >= 0, "processus tué par le signal %d\n%s" % (
        -r.returncode, r.stderr[-2000:])
    return r


def essaie(expr):
    """Code qui évalue expr et imprime OK ou le type d'exception python."""
    return """
try:
    %s
    print("OK")
except Exception as e:
    print("EXC", type(e).__name__)
""" % expr


# --- [CRA-3] : PyUnicode_AsUTF8AndSize contre NULL (str non encodable) ------

@pytest.mark.parametrize("expr", [
    'serializejson.dumps([1], indent="\\ud800")',
    'serializejson.dumps("\\ud800")',
    'serializejson.dumps(["a", "\\ud800"])',
    'serializejson.dumps({"\\ud800": 1})',
    'serializejson.dumps({"k": "\\ud800"})',
    'serializejson.dumps(S("\\ud800"))',
    'serializejson.dumps([S("\\ud800")])',
    'serializejson.dumps({S("\\ud800"): 1})',
    'serializejson.dumps({1: 2, "\\ud800": 3})',
    'serializejson.dumps([{"a": 1, "b": 2}, {"a": 3, "b": "\\ud800"}])',
])
def test_str_non_encodable(expr):
    r = lance("class S(str): pass\n" + essaie(expr))
    assert r.stdout.split()[0] in ("OK", "EXC")


# --- [CRA-1] : dimensions forgées d'un tableau à dérivée ---------------------

@pytest.mark.parametrize("forme", [
    "[1, 2305843009213693952]",
    "[2305843009213693952, 8]",
    "[4611686018427387904, 4611686018427387904]",
    "[0, 8]",
    "[8, 0]",
])
@pytest.mark.parametrize("etiquette", ["blosc2_diffb1", "blosc2_diffb400",
                                       "blosc2_diff"])
def test_dimensions_forgees(forme, etiquette):
    code = """
import numpy, re
a = numpy.arange(40000, dtype="int32").reshape(400, 100)
s = serializejson.dumps(a, bytes_compression=("smart", 6))
s = re.sub(r"\\[400,\\s*100\\]", %r, s)
s = re.sub(r'"blosc2_diffb400"', '"%s"', s)
""" % (forme, etiquette)
    r = lance(code + essaie("serializejson.loads(s)"))
    assert r.stdout.split()[0] in ("OK", "EXC")


# --- [CRA-2] : clé "[" * 1e6 (récursion du parseur de clé) -------------------

@pytest.mark.parametrize("expr", [
    'serializejson.loads(\'{"__class__": "dict", "1": 2, "\' + "[" * 1000000 + \'": 3}\')',
    'serializejson.dumps({1: 2, "[" * 1000000: 3})',
    'serializejson.loads("[" * 1000000 + "]" * 1000000)',
])
def test_cle_profonde(expr):
    r = lance(essaie(expr))
    assert r.stdout.split()[0] in ("OK", "EXC")


# --- [CRA-4] : largeur d'élément hors 1/2/4/8 pour la somme cumulée ----------

@pytest.mark.parametrize("dtype", ["S3", "S5", "S16", "V7"])
def test_cumsum_largeur_forgee(dtype):
    code = """
import numpy, re
a = numpy.arange(40000, dtype="int32").reshape(400, 100)
s = serializejson.dumps(a, bytes_compression=("smart", 6))
s = s.replace('"int32"', '"%s"')
""" % dtype
    r = lance(code + essaie("serializejson.loads(s)"))
    assert r.stdout.split()[0] in ("OK", "EXC")


# --- [CRA-5] : UTF-8 mal formé accepté sous forme non canonique ---------------

@pytest.mark.parametrize("octets", [
    b'"\xc1\x81"',          # surlongue de "A"
    b'"\xc0\x80"',          # surlongue de NUL
    b'"\x80\x80"',          # continuation en tête
    b'"ab\xc1\x81cd"',
    b'["x", "\xc1\xbf"]',
    b'{"\xc1\x81": 1}',
])
def test_utf8_surlong_refuse(octets):
    import serializejson
    with pytest.raises((UnicodeDecodeError, ValueError)):
        serializejson.loads(octets)
    with pytest.raises((UnicodeDecodeError, ValueError)):
        octets.decode("utf-8")   # même verdict que CPython


FABRIQUES_PROFONDES = ["[x]", '{"k": x}', "(x, 1)", "frozenset({(x,)})",
                       "collections.deque([x])",
                       "collections.OrderedDict(k=x)"]


@pytest.mark.parametrize("fabrique", FABRIQUES_PROFONDES)
def test_profondeur_maximale_ecrite_relue(fabrique):
    """[CRA-2] Toute profondeur que l'écrivain accepte se relit, et au-delà
    il lève RecursionError au lieu d'épuiser la pile C (un tuple, un set,
    une deque imbriqués ~6 000 fois faisaient un segfault à l'écriture ;
    vrai aussi dans un thread)."""
    r = lance("""
import collections, threading
def imbrique(n):
    o = 0
    for _ in range(n):
        x = o
        o = %s
    return o
def maxi(res):
    bas, haut = 1, 60000          # bas s'écrit, haut non
    while haut - bas > 1:
        m = (bas + haut) // 2
        try:
            serializejson.dumps(imbrique(m), indent=None)
            bas = m
        except RecursionError:
            haut = m
    o = imbrique(bas)
    res.append(bas > 1000
               and serializejson.loads(serializejson.dumps(o, indent=None)) == o)
res = []
maxi(res)
t = threading.Thread(target=maxi, args=(res,)); t.start(); t.join()
print(res)
""" % fabrique)
    assert r.stdout.strip().splitlines()[-1] == "[True, True]", r.stderr[-2000:]
