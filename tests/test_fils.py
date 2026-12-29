"""Fils d'exécution : attentes partagées entre fils (FIL-*)."""
import threading
import time
from concurrent.futures import Future

import conftest  # noqa: F401  (charge le module compilé du dépôt)
import serializejson


def test_attend_chiffres_deux_fils_attendent_tous_deux():
    # FIL-6 : le fil qui arrive second ne doit pas repartir pendant qu'une
    # écriture chiffrée retirée par le premier est encore en vol
    futur = Future()
    serializejson._chiffres_en_vol.append(("x.json", futur))
    fins = []

    def attend():
        serializejson._attend_chiffres()
        fins.append(futur.done())

    a = threading.Thread(target=attend)
    a.start()
    time.sleep(0.1)
    b = threading.Thread(target=attend)
    b.start()
    b.join(0.3)
    second_reparti = not b.is_alive()
    futur.set_result(None)
    a.join(5)
    b.join(5)
    assert not second_reparti
    assert fins == [True, True]
    assert not serializejson._chiffres_en_vol


def test_attend_chiffres_erreur_rendue_une_fois():
    futur = Future()
    futur.set_exception(OSError("disque"))
    serializejson._chiffres_en_vol.append(("x.json", futur))
    try:
        serializejson._attend_chiffres()
    except OSError as e:
        assert str(e) == "disque"
    else:
        raise AssertionError("erreur perdue")
    serializejson._attend_chiffres()


def _fork_pendant_ecriture(tmp_path, chiffre):
    # FIL-1 : l'enfant né pendant une écriture en vol du parent ne doit pas
    # attendre, à wait_writes ni à la sortie, des fils qu'il n'a pas
    import os
    import signal
    import numpy
    if not hasattr(os, "fork"):
        import pytest
        pytest.skip("pas de fork")
    gros = [numpy.arange(200_000, dtype=float) + i for i in range(40)]
    cle = {"encryption_key": "mot de passe"} if chiffre else {}
    serializejson.dump(gros, str(tmp_path / "gros.json"), **cle)
    pid = os.fork()
    if pid == 0:  # enfant
        code = 1   # une erreur dans l'enfant échoue aussi, pas seul un blocage
        try:
            serializejson._attend_ecritures()
            code = 0
        finally:
            os._exit(code)
    fin = time.monotonic() + 20
    while time.monotonic() < fin:
        p, statut = os.waitpid(pid, os.WNOHANG)
        if p:
            break
        time.sleep(0.05)
    else:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        serializejson._attend_ecritures()
        raise AssertionError("l'enfant attend des écritures du parent")
    serializejson._attend_ecritures()
    assert os.waitstatus_to_exitcode(statut) == 0


def test_fork_pendant_ecriture(tmp_path):
    _fork_pendant_ecriture(tmp_path, False)


def test_fork_pendant_ecriture_chiffree(tmp_path):
    _fork_pendant_ecriture(tmp_path, True)


_SOUS_MEMOIRE_BORNEE = r'''
import resource, sys
sys.path.insert(0, sys.argv[1])
import conftest, serializejson
data = b"\x01" * (300 * 2**20)
with open("/proc/self/status") as f:
    vm = [int(l.split()[1]) * 1024 for l in f if l.startswith("VmSize")][0]
resource.setrlimit(resource.RLIMIT_AS, (vm + 150 * 2**20, resource.RLIM_INFINITY))
try:
    serializejson.dump(data, sys.argv[2])
    serializejson._attend_ecritures()
    print("rendu")
except MemoryError:
    print("MemoryError")
'''


def test_memoire_insuffisante_leve_memoryerror(tmp_path):
    # FIL-2 : un bad_alloc C++ franchissait la frontière et abattait le
    # processus (std::terminate, core dump) au lieu d'une MemoryError
    import os
    import subprocess
    import sys
    if not os.path.exists("/proc/self/status"):
        import pytest
        pytest.skip("pas de /proc")
    r = subprocess.run(
        [sys.executable, "-c", _SOUS_MEMOIRE_BORNEE,
         os.path.dirname(__file__), str(tmp_path / "gros.json")],
        capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-500:]
    assert r.stdout.strip() in ("MemoryError", "rendu")


def test_meme_encoder_deux_fils_listes_de_nombres():
    # FIL-5 : le brouillon des grandes listes de nombres (texte fait sur
    # plusieurs fils, GIL rendu) était partagé par tous les appels d'un même
    # Encoder : deux fils s'écrivaient l'un dans l'autre
    import random
    encodeur = serializejson.Encoder()
    listes = [[random.random() * k for _ in range(200_000)] for k in range(1, 5)]
    attendus = [encodeur(l) for l in listes]
    faux = []

    def boucle(i):
        for _ in range(15):
            if encodeur(listes[i]) != attendus[i]:
                faux.append(i)

    fils = [threading.Thread(target=boucle, args=(i,)) for i in range(4)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert not faux


class _Chargeable:
    def __init__(self, a=1):
        self.a = a


def test_jsonpath_oublie_les_objets_morts(tmp_path):
    # FIL-7 : id_to_path gardait l'entrée d'un objet mort, et un objet neuf
    # au même id héritait de son chemin
    import gc
    chemin = str(tmp_path / "o.json")
    serializejson.dump(_Chargeable(), chemin)
    o = serializejson.load(chemin, authorized_classes=[_Chargeable])
    assert serializejson.jsonpath(o) == chemin
    cle = id(o)
    del o
    gc.collect()
    assert cle not in serializejson.id_to_path


def test_blosc_trame_a_taille_hors_int32_refusee():
    # CRA-7 : nbytes de l'en-tête > INT32_MAX était casté en int32 négatif
    import struct
    import pytest
    import rapidjson
    trame = bytearray(32)
    trame[0] = 2      # version
    trame[1] = 1      # versionlz
    trame[2] = 0x01   # flags (shuffle)
    trame[3] = 1      # typesize
    struct.pack_into("<III", trame, 4, 0xFFFFFFF0, 16, 32)
    # sans la borne : SystemError, ou une allocation de ~4 Gio suivie d'un
    # autre échec ; avec : refus immédiat comme trame corrompue
    with pytest.raises(ValueError, match="corrupted blosc chunked payload"):
        rapidjson.blosc_decompress_chunks(bytes(trame), 0)


def test_bytearray_redimensionne_pendant_le_parse():
    # CRA-8 : Decoder()(bytearray) parsait le tampon sans l'exporter ; un
    # rappel qui redimensionne le bytearray libérait le tampon sous le
    # parseur. Avec l'export, le redimensionnement lève BufferError
    import rapidjson
    texte = bytearray(b'[' + b','.join(b'{"a": %d}' % i for i in range(2000)) + b']')
    refus = []

    class Decodeur(rapidjson.Decoder):
        def end_object(self, d):
            try:
                texte[:] = b"x" * 10
            except BufferError:
                refus.append(1)
            return d

    r = Decodeur()(texte)
    assert len(r) == 2000 and r[-1] == {"a": 1999}
    assert len(refus) == 2000


def test_index_aux_bornes_hors_fichier_refuse(tmp_path):
    # SEC-9 : des bornes inversées (fin < début) faisaient f.read(négatif),
    # qui lit TOUT le fichier : le document entier rendu pour root.a
    import pytest
    from serializejson import indexation
    chemin = tmp_path / "d.json"
    chemin.write_bytes(b'{"a": {"b": 1}, "c": {"d": 2}}')

    def fabrique():
        return serializejson.Decoder()

    for bornes in ([0, -1], [5, 3], [-4, 8], [0, 10**9], [0.5, 10]):
        index = {"paths": {"root.a": bornes, "root": [0, 30]}}
        with pytest.raises(indexation.IndexDecale):
            indexation.charge(str(chemin), "root.a", fabrique, index=index)
