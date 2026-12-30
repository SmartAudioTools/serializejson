"""FIL-4 : les paramètres poussés par un encodeur (serialize_parameters) ne
doivent pas fuir vers un autre encodeur, imbriqué dans le même fil ou dans un
autre fil."""
import sys
import threading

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


def _distincts(n):
    # un tableau DISTINCT par place : le même objet répété s'écrit en
    # « $ref » sans rappeler le greffon, et ne prouve rien (le vert de ce
    # test sur HEAD avant FIL-4 venait de là)
    return [DONNEE.copy() for _ in range(n)]


def test_dump_imbrique_garde_ses_parametres():
    a = _a()
    attendu = a.dumps(_distincts(2))
    d1, d2 = _distincts(2)
    obtenu = a.dumps([d1, Imbrique(_b()), d2])
    # A écrit ses tableaux en liste lisible, même après le dump imbriqué de B
    assert "numpyB64" not in attendu
    assert "numpyB64" not in obtenu


def test_deux_fils():
    a, b = _a(), _b()
    ra, rb = a.dumps(_distincts(4)), b.dumps(_distincts(4))
    ecarts = []
    ancien = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        def boucle(enc, ref):
            for _ in range(300):
                if enc.dumps(_distincts(4)) != ref:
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


def test_parametres_hors_appel_et_nthreads_restaures():
    # hors appel, le module rend ses propres valeurs (défauts) ; le nombre
    # de threads blosc posé par un encodeur ne survit pas à son appel
    from serializejson import serialize_parameters, rapidjson
    assert serialize_parameters.strict_pickle is False
    precedents = rapidjson._params_pose({"strict_pickle": 7})
    try:
        assert serialize_parameters.strict_pickle == 7
    finally:
        rapidjson._params_pose(precedents)
    assert serialize_parameters.strict_pickle is False
    e = _a()
    e.dumps([1])
    # le réglage de l'encodeur ne reste pas : le défaut revient (FIL-4c)
    assert e.numpy_array_readable_max_size != 0
    assert serialize_parameters.numpy_array_readable_max_size == 0


def test_ecriture_tierce_dans_le_module():
    # écriture directe de serialize_parameters par un tiers : hors appel elle
    # va au module (défaut commun) ; pendant un appel (dict posé pour ce
    # fil), au dict du fil, que ce fil relit, sans toucher le module ni les
    # autres fils
    from serializejson import serialize_parameters, rapidjson
    serialize_parameters.sonde_ecriture = 1
    try:
        assert serialize_parameters.sonde_ecriture == 1
        pose = {}
        precedents = rapidjson._params_pose(pose)
        try:
            serialize_parameters.sonde_ecriture = 2
            assert serialize_parameters.sonde_ecriture == 2
            assert pose["sonde_ecriture"] == 2
            vu_ailleurs = []
            t = threading.Thread(target=lambda: vu_ailleurs.append(
                serialize_parameters.sonde_ecriture))
            t.start()
            t.join()
            assert vu_ailleurs == [1]
            del serialize_parameters.sonde_ecriture   # retiré du dict du fil
            assert serialize_parameters.sonde_ecriture == 1
        finally:
            rapidjson._params_pose(precedents)
        assert serialize_parameters.sonde_ecriture == 1
    finally:
        del serialize_parameters.sonde_ecriture
    assert not hasattr(serialize_parameters, "sonde_ecriture")


def test_le_dict_pose_ne_retient_rien_apres_l_appel():
    # le dict posé pour le fil ne contient que des paramètres (jamais
    # l'objet écrit) et il est rendu à la sortie de l'appel : un gros
    # tableau écrit meurt avec sa dernière référence
    import weakref
    from serializejson import rapidjson
    e = _b()
    gros = numpy.zeros(1 << 20)
    temoin = weakref.ref(gros)
    e.dumps([gros])
    # l'encodeur garde son DERNIER objet écrit dans `_root` (préexistant,
    # TODO Fils [FIL-4b]) : un dump minuscule le remplace
    e.dumps([1])
    del gros
    assert temoin() is None
    assert rapidjson._params_pose(None) is None   # rien de posé hors appel


class SondeStrict:
    # lit le paramètre pendant le décodage qui la construit
    def __init__(self):
        from serializejson import serialize_parameters
        self.vu = serialize_parameters.strict_pickle

    def __reduce__(self):
        return (SondeStrict, ())


def test_deux_decodeurs_deux_fils():
    texte = serializejson.dumps([SondeStrict() for _ in range(4)])
    decodeurs = {
        v: serializejson.Decoder(strict_pickle=v,
                                 authorized_classes=[SondeStrict])
        for v in (False, True)}
    for v, dec in decodeurs.items():
        assert [o.vu for o in dec.loads(texte)] == [v] * 4
    ecarts = []
    ancien = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        def boucle(v, dec):
            for _ in range(300):
                vus = [o.vu for o in dec.loads(texte)]
                if vus != [v] * 4:
                    ecarts.append((v, vus))
        fils = [threading.Thread(target=boucle, args=c)
                for c in decodeurs.items()]
        for f in fils:
            f.start()
        for f in fils:
            f.join()
    finally:
        sys.setswitchinterval(ancien)
    assert ecarts == []


def test_un_encodeur_partage_par_quatre_fils():
    # relecture W12 : la poussée itérait self.__dict__ pendant qu'un autre
    # fil y ajoutait une clé (« dictionary changed size during iteration »)
    erreurs = []
    ancien = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for _ in range(20):
            e = serializejson.Encoder()

            def boucle():
                try:
                    for _ in range(20):
                        e.dumps([1])
                        e.indent = None   # invalide la poussée
                except Exception as exc:
                    erreurs.append(repr(exc))
            fils = [threading.Thread(target=boucle) for _ in range(4)]
            for f in fils:
                f.start()
            for f in fils:
                f.join()
    finally:
        sys.setswitchinterval(ancien)
    assert erreurs == []


def test_threads_entier_non_int_pousse_un_int():
    e = serializejson.Encoder(bytes_compression_threads=numpy.int64(3))
    e.dumps([1])
    e.dumps([1])
    assert type(e._params_pousses["bytes_compression_threads"]) is int
