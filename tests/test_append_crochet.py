# API-23 : Encoder.append écrit le « ] » derrière chaque élément
import io
import json
import os
import resource
import signal
import subprocess
import sys
import threading

import pytest

import serializejson
from serializejson import Decoder, Encoder

ICI = os.path.dirname(os.path.abspath(__file__))


def gros(i, n):
    return {"i": i, "l": list(range(i, i + n))}


ELEMENTS = {
    "petit": lambda i: {"i": i},
    "simple": lambda i: i,
    "20 Ko": lambda i: gros(i, 4000),
    "1 Mo": lambda i: gros(i, 150000),
    "str": lambda i: "é\n%d" % i * 40000,
    "bytes": lambda i: bytes([i, 1, 2]) * 60000,
}


@pytest.mark.parametrize("args", [
    {}, {"indent": None}, {"chunk_size": 4}, {"index": None},
    {"bytes_compression": "blosc2_zstd"}, {"disk_write_mode": "blocking"},
], ids=str)
@pytest.mark.parametrize("element", ELEMENTS)
def test_complet_entre_deux_appends(tmp_path, element, args):
    if args.get("chunk_size") == 4 and element not in ("petit", "simple"):
        pytest.skip("un write tous les quatre octets")
    p, q = str(tmp_path / "a.json"), str(tmp_path / "b.json")
    encodeur = Encoder(p, **args)
    objets = []
    for i in range(4):
        objets.append(ELEMENTS[element](i))
        encodeur.append(objets[-1])
        serializejson.wait_writes()
        with open(p, "rb") as f:
            json.loads(f.read())
        assert serializejson.load(p) == objets
        assert list(Decoder(p)) == objets
    encodeur.close()
    serializejson.dump(objets, q, **args)
    serializejson.wait_writes()
    with open(p, "rb") as f, open(q, "rb") as g:
        if element in ("petit", "20 Ko", "1 Mo"):
            assert f.read() == g.read()
    for i in range(4):
        assert serializejson.load(p, path="root[%d]" % i) == objets[i]


class Rate:
    def __reduce__(self):
        raise ZeroDivisionError


@pytest.mark.parametrize("element", ELEMENTS)
def test_append_rate_laisse_la_liste_fermee(tmp_path, element):
    p = str(tmp_path / "a.json")
    encodeur = Encoder(p)
    objets = [ELEMENTS[element](i) for i in range(3)]
    for objet in objets[:2]:
        encodeur.append(objet)
    with pytest.raises(ZeroDivisionError):
        encodeur.append([ELEMENTS[element](7), Rate()])
    serializejson.wait_writes()
    assert serializejson.load(p) == objets[:2]
    encodeur.append(objets[2])
    serializejson.wait_writes()
    assert serializejson.load(p) == objets
    encodeur.close()
    assert serializejson.load(p) == objets
    assert serializejson.load(p, path="root[2]") == objets[2]


TUE = """
import os, signal, sys
sys.path.insert(0, %r)
import conftest, serializejson
e = serializejson.Encoder(sys.argv[1])
for i in range(%d, %d):
    e.append({"i": i, "l": list(range(i, i + 4000))})
serializejson.wait_writes()
os.kill(os.getpid(), signal.SIGKILL)
"""


@pytest.mark.parametrize("deja", [0, 3])
def test_programme_tue(tmp_path, deja):
    # `deja` : la liste avait été refermée, avec un index, qui ne vaut plus
    p = str(tmp_path / "a.json")
    objets = [gros(i, 4000) for i in range(deja + 5)]
    if deja:
        serializejson.dump(objets[:deja], p)
        serializejson.wait_writes()
    fini = subprocess.run([sys.executable, "-c", TUE % (ICI, deja, deja + 5),
                           p], cwd=str(tmp_path))
    assert fini.returncode == -signal.SIGKILL
    assert serializejson.load(p) == objets
    assert list(Decoder(p)) == objets
    for i in range(deja + 5):
        assert serializejson.load(p, path="root[%d]" % i) == objets[i]
    serializejson.append(gros(9, 10), p)
    serializejson.wait_writes()
    assert serializejson.load(p) == objets + [gros(9, 10)]


def test_tube():
    # append se replace dans le fichier : un tube est refusé, sans rien écrire
    lecture, ecriture = os.pipe()
    with open(lecture, "rb") as lu:
        with open(ecriture, "wb") as f:
            with pytest.raises((OSError, ValueError), match="seekable"):
                Encoder(f).append({"i": 1})
        assert lu.read() == b""


def test_bytesio():
    # voie python : le crochet y est écrit à chaque ajout
    f = io.BytesIO()
    encodeur = Encoder(f)
    for i in range(3):
        encodeur.append({"i": i})
        assert json.loads(f.getvalue()) == [{"i": k} for k in range(i + 1)]


def test_fichier_en_mode_ajout(tmp_path):
    # O_APPEND écrit en fin de fichier où qu'on se place
    p = str(tmp_path / "a.json")
    with open(p, "ab+") as f:
        encodeur = Encoder(f)
        for i in range(3):
            encodeur.append({"i": i})
        encodeur.close()
    serializejson.wait_writes()
    assert serializejson.load(p) == [{"i": i} for i in range(3)]


def test_fichier_en_mode_ajout_elements_ecrits(tmp_path):
    # [API-26] seul le crochet attend close()
    p = str(tmp_path / "a.json")
    with open(p, "ab") as f:
        encodeur = Encoder(f, indent=None)
        for i in range(3):
            encodeur.append({"i": i})
            serializejson.wait_writes()
            with open(p) as lu:
                assert json.loads(lu.read() + "]") == [
                    {"i": k} for k in range(i + 1)]
        encodeur.close()
    serializejson.wait_writes()
    with open(p) as lu:
        assert json.load(lu) == [{"i": i} for i in range(3)]


def test_disque_plein(tmp_path):
    p = str(tmp_path / "a.json")
    encodeur = Encoder(p, index=None)
    for i in range(2):
        encodeur.append(gros(i, 4000))
    serializejson.wait_writes()
    avant = resource.getrlimit(resource.RLIMIT_FSIZE)
    ancien = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE,
                       (os.path.getsize(p) + 5000, avant[1]))
    try:
        with pytest.raises(OSError):
            encodeur.append(gros(2, 40000))
            serializejson.wait_writes()
            encodeur.append(gros(3, 4000))
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, avant)
        signal.signal(signal.SIGXFSZ, ancien)
    # l'élément coupé par le disque plein n'est pas pris pour un élément
    vus = []
    with pytest.raises(ValueError):
        for element in Decoder(p):
            vus.append(element)
    assert vus == [gros(0, 4000), gros(1, 4000)]


def test_lecture_pendant_les_ajouts(tmp_path, monkeypatch):
    # chaque lecture rend un début de la liste, jamais autre chose ; comme un
    # autre programme, elle n'attend pas les écritures de celui-ci
    monkeypatch.setattr(serializejson, "_attend_ecritures", lambda: None)
    p = str(tmp_path / "a.json")
    encodeur = Encoder(p)
    encodeur.append(gros(0, 3000))
    serializejson.rapidjson.wait_writes()
    lues, fini = [], threading.Event()

    def lit():
        while not fini.is_set():
            vus = []
            try:
                for element in Decoder(p):
                    vus.append(element)
            except ValueError as erreur:
                vus.append(str(erreur))
            lues.append(vus)
    fil = threading.Thread(target=lit)
    fil.start()
    try:
        for i in range(1, 60):
            encodeur.append(gros(i, 3000))
            fini.wait(0.002)
    finally:
        fini.set()
        fil.join()
    encodeur.close()
    assert lues
    for vus in lues:
        if isinstance(vus[-1], str):
            assert "not closed" in vus.pop()
        assert vus == [gros(i, 3000) for i in range(len(vus))]


ATTEND = """
import faulthandler, gc, sys
sys.path[:0] = {chemins!r}
import conftest, serializejson
from serializejson import Decoder, Encoder
faulthandler.dump_traceback_later(60, exit=True)
serializejson.dump([1], "autre.json")


class A:
    def __reduce__(self):
        {geste}
        return dict, ()


gc.disable()
o = Encoder("vieux.json"); o.append(1); o = [o]; o.append(o); del o
e = Encoder("a.json"); e.append(1); e.append(A()); e.close()
assert serializejson.load("a.json") == [1, {{}}]
"""


@pytest.mark.parametrize("geste", [
    "serializejson.wait_writes()", "serializejson.load('autre.json')",
    "Encoder('journal.json').append(1)", "iter(Decoder('autre.json'))",
    "gc.collect()"])
def test_attendre_pendant_un_append(tmp_path, geste):
    # l'élément en cours ne compte pas parmi les écritures à attendre
    code = ATTEND.format(chemins=[ICI, os.path.dirname(ICI)], geste=geste)
    r = subprocess.run([sys.executable, "-c", code], cwd=str(tmp_path),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]



@pytest.mark.parametrize("n", [10, 2000, 100000])
def test_fichier_referme_par_l_appelant(tmp_path, n):
    # le descripteur rendu repart à un autre fichier : rien ne doit y tomber
    for _ in range(30):
        encodeur = Encoder(index=None)
        f = open(tmp_path / "a.json", "wb+")
        encodeur.append([0] * n, f)
        encodeur.append([1] * n, f)
        f.close()
        with open(tmp_path / "autre", "wb") as g:
            g.write(b"X" * 10)
            g.flush()
            serializejson.wait_writes()
            assert (tmp_path / "autre").read_bytes() == b"X" * 10
        assert json.loads((tmp_path / "a.json").read_bytes()) == [
            [0] * n, [1] * n]
        encodeur.close()
