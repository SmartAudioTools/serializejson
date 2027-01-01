r"""
serializejson
=============

Serialization and deserialization of python objects in JSON, designed as a
safe, interoperable and human-readable replacement for `pickle`.

- Requires Python 3.12 or later. The C++ extension embeds a fork of rapidjson
  and compresses big binary data with a bundled fork of c-blosc2 (lossless).
  It also runs under Pyodide (WebAssembly), without background threads.
- Arbitrary objects are written as dictionaries with a ``__class__`` key, using
  the same object methods as pickle.
- ``dumps``, ``dumpb``, ``dump``, ``append``, ``loads``, ``load`` functions, or
  reusable ``Encoder`` and ``Decoder`` classes.
- ``dump`` to a path returns before the file is fully written: ``load`` waits
  for the pending writes, other readers must call ``wait_writes()`` first.
- ``dump`` to a path writes by default a position index in a hidden file beside
  the json (``index="sidecar"``), used by ``load(file, path=...)`` to read a
  single object.
- Objects are rebuilt as the parse goes (``rehydrate=True``, the default); with
  ``obj=``, existing objects are updated in place.
- Optional password encryption in the age v1 format (``encryption_key``).

.. warning::

    Loading rebuilds only the built-in authorized classes, those of the plugins
    and those given in ``authorized_classes``: only authorize classes that are
    safe to build from attacker-chosen arguments and state. The size of the
    input and of the decompressed data is not limited, bound them yourself
    before loading untrusted data.

.. warning::

    A "__class__" key in a dict or in a ``serializejson.dotdict`` is data: it
    is escaped when dumping, and read back as a key. Only the dotdicts that
    ``load`` makes from objects of unauthorized classes
    (``unauthorized_classes_as_dict=True, dotdict=True``) are written back as
    these objects.

- Author: Baptiste de La Gorce <contact@smartaudiotools.com>
- PyPI: https://pypi.org/project/serializejson
- Documentation: https://smartaudiotools.github.io/serializejson
- Sources and issues: https://github.com/SmartAudioTools/serializejson
- License: Prosperity Public License 3.0.0 (noncommercial use and thirty-day
  commercial trial) or Patron License 1.0.0 (commercial use), see LICENSE.rst.
"""

try:
    import importlib.metadata as importlib_metadata  # New in version 3.8
except ModuleNotFoundError:
    import importlib_metadata
try:
    __version__ = importlib_metadata.version("serializejson")
except Exception:  # pas KeyboardInterrupt [API-9]
    # sources importées sans métadonnées d'installation [API-12]
    __version__ = "0+unknown"
import builtins
import os
import sys
from sys import getrefcount as _getrefcount
import queue
import re
import threading
import time
import types
import inspect
import numbers
import warnings
import weakref
import io
try:
    # roue installée : le module compilé vit dans le paquet
    from . import rapidjson
except ImportError:
    # dépôt de développement : module compilé de rapidjson/, exposé sous le
    # même nom pour les imports « from serializejson import rapidjson »
    import rapidjson
    import sys as _sys

    _sys.modules[__name__ + ".rapidjson"] = rapidjson

# Numéro d'interface entre ce paquet et son module compilé (PUB-11) : le même
# dans rapidjson.cpp (SJ_INTERFACE). L'augmenter des DEUX côtés dès qu'un
# changement du C et du Python ne vont pas l'un sans l'autre.
_INTERFACE = 2
if getattr(rapidjson, "_sj_interface", None) != _INTERFACE:
    raise ImportError(
        "serializejson: the compiled module %s does not match this version of "
        "the package (internal interface %s, expected %s). Reinstall "
        "serializejson, or in a source tree rebuild rapidjson/ and replace the "
        "copies serializejson/rapidjson*.so with the new files."
        % (getattr(rapidjson, "__file__", None) or "rapidjson",
           getattr(rapidjson, "_sj_interface", "missing"), _INTERFACE)
    )
import gc
import contextlib
import copyreg
import atexit
import errno
import functools
import itertools
import stat
from copyreg import dispatch_table
from collections import deque, Counter, OrderedDict, defaultdict
from base64 import b64decode, b64encode
from _collections_abc import list_iterator

try:
    import numpy
    from numpy import ndarray

    use_numpy = True
except ModuleNotFoundError:
    use_numpy = False
from . import serialize_parameters
from . import indexation
from . import _encryption
from ._encryption import DecryptionError
from enum import Enum

# WebAssembly (Pyodide) : ni pthreads ni fils python — thread d'écriture,
# lecture d'avance et chiffrement différé y travaillent en ligne
_SANS_FILS = sys.platform == "emscripten"


# def add_authorized_classes(*classes):
#    if len(classes) == 0 and type(classes[0]) in (tuple,list,set):
#        classes = classes[0]
#    for elt in classes:
#        if not type(elt) is str:
#            elt = class_str_from_class(elt)
#        authorized_classes.add(elt)

from .tools import (
    RefEnAttente,
    getstate,
    setstate,
    instance,
    _type_values_cache,
    tuple_from_instance,
    class_str_from_class,
    class_from_class_str,
    from_name,
    RenvoiAmbigu,
    _slots_pour_setstate,
    _CLES_ENVELOPPE,
    etat_pour_setstate,
    _get_getters,
    _get_setters,
    _get_properties,
    encoder_parameters,
    _onlyOneDimSameTypeNumbers,
    _onlyOneDimNumbers,
    blosc_compressions,
    blosc2_compressions,
    bareme_smart,
    bareme_smart_defaut_ram,
    bareme_smart_defaut_fichier,
    bareme_smart_reserves,
    use_blosc2_cpp,
    use_blosc2_fork,
    serializejson_,
    serializejson_builtins,
    class_has_user_getstate,
    setters as _setters_registry,
    getters as _getters_registry,
    properties as _properties_registry,
    slots_properties_getters_setters_from_class,
    setters_names_from_class,
    slots_from_class,
    authorized_classes,
    Reference,
    constructors,
    rehydrate_getters,
    rehydrate_discarders,
)


# seuils de compression par ESPÈCE de charge (voir bytes_size_compression_
# threshold) : les tableaux numpy portent un dtype et une forme, leur contenu
# est assez régulier pour que la compression se paie dès 512 octets ; les
# bytes et bytearray nus sont des blocs opaques, le plus souvent DÉJÀ
# compressés (jpeg, zip, chiffré...) — ils ne sont compressés que sur demande
SEUILS_COMPRESSION_DEFAUT = {"numpy": 512, "bytes": None}
# seuil qu'aucune taille n'atteint : la traduction de « jamais compressé »
JAMAIS = 1 << 62


authorized_classes.update(
    {
        "bytes",
        "bytearray",
        "complex",
        "frozenset",
        "tuple",
        "type",
        "range",
        "set",
        "slice",
        "dict",
        "dict_non_str_keys",
        "collections.Counter",
        "collections.defaultdict",
        "collections.deque",
        "collections.OrderedDict",
    }
)

__all__ = [
    "dumps",
    "dump",
    "loads",
    "load",
    "append",
    "index",
    "paths",
    "wait_writes",
    "etat_sans_defauts",
    "Encoder",
    "Decoder",
    "DecryptionError",
    "getstate",
    "class_from_class_str",
]
# flag allowing to keep None as allowed value for Encoder default_value.
no_default_value = []

# Py_TPFLAGS_HEAPTYPE : distingue les classes définies en Python des types natifs
_TPFLAGS_HEAPTYPE = 1 << 9


# --- FONCTIONS BASED API ----------------------


def _nom_de_fichier(file):
    # pathlib.Path, partout où un chemin est attendu [API-22]
    return os.fsdecode(file) if isinstance(file, os.PathLike) else file


def dump(obj, file, **argsDict):
    """
    Dump an object into json file.

    Args:
        obj: object to dump.
        file (str, pathlib.Path or file-like): path or file.
        **argsDict: parameters passed to the Encoder (see documentation).
    """
    # on ne referme que ce qu'on a ouvert soi-même
    file = _nom_de_fichier(file)
    Encoder(**argsDict).dump(obj, file, close=isinstance(file, str))


# instances PAR DÉFAUT réutilisées par dumps/dumpb/loads (une par thread) :
# la construction d'un Encoder/Decoder à chaque appel coûtait ~11/7 µs — le
# plancher qui écrasait tout dump ou load d'objet modeste. L'état volatil
# (mémo, classes rencontrées, racine) est remis à zéro par l'appel lui-même ;
# le drapeau occupe couvre la RÉENTRANCE (un reduce/hook utilisateur qui
# rappelle dumps pendant un dump) : instance fraîche dans ce cas, comme avant.
# Les trois instances et le drapeau vivent dans UN seul objet (_EtatParDefaut),
# lui-même accroché à UN seul attribut threading.local : un dump/load normal
# ne paie qu'une résolution de fil (le coût réel de threading.local) au lieu
# d'une par instance et par bascule du drapeau — le reste n'est plus que de
# l'accès d'attribut Python ordinaire, sur un objet déjà en main.
class _EtatParDefaut:
    __slots__ = ("encoder_str", "encoder_bytes", "decoder", "occupe",
                 "chiffres")

    def __init__(self):
        self.encoder_str = None
        self.encoder_bytes = None
        self.decoder = None
        self.occupe = False
        # même économie pour un appel dont la SEULE option est
        # encryption_key : genre ("dumps"/"dumpb"/"loads") → dernière
        # instance chiffrante, reprise tant que la clé ne change pas
        self.chiffres = {}


def _par_defaut_chiffre(etat, genre, argsDict):
    if len(argsDict) != 1 or etat.occupe:
        return None
    cle = argsDict.get("encryption_key")
    if cle is None:
        return None
    instance = etat.chiffres.get(genre)
    if instance is None or instance.encryption_key != cle:
        instance = (Decoder(encryption_key=cle) if genre == "loads" else
                    Encoder(encryption_key=cle,
                            return_bytes=genre == "dumpb"))
        etat.chiffres[genre] = instance
    return instance


_instances_par_defaut = threading.local()


def _etat_par_defaut():
    etat = getattr(_instances_par_defaut, "etat", None)
    if etat is None:
        etat = _EtatParDefaut()
        _instances_par_defaut.etat = etat
    return etat


def dumps(obj, **argsDict):
    """
    Dump object into json string.
    If you want to return a bytes for pickle  drop-in pickle remplacement,
    your should ether replace `pickle.dumps` calls by `serializejson.dumpb` calls
    or make an `from serializejson import dumpb as dumps` at the start of your script

    Args:
        obj: object to dump.
        **argsDict: parameters passed to the Encoder (see documentation).
    """
    etat = _etat_par_defaut()
    if not argsDict and not etat.occupe:
        encoder = etat.encoder_str
        if encoder is None:
            encoder = etat.encoder_str = Encoder(return_bytes=False)
        etat.occupe = True
        try:
            return encoder(obj)
        finally:
            etat.occupe = False
    encoder = _par_defaut_chiffre(etat, "dumps", argsDict)
    if encoder is not None:
        etat.occupe = True
        try:
            return encoder.dumps(obj)
        finally:
            etat.occupe = False
    # par la méthode, et non par __call__ : c'est elle qui refuse un index,
    # qui n'a de sens que dans un fichier
    return Encoder(**argsDict).dumps(obj)


def dumpb(obj, **argsDict):
    """
    Dump object into json bytes.

    Args:
        obj: object to dump.
        **argsDict: parameters passed to the Encoder (see documentation).
    """
    etat = _etat_par_defaut()
    if not argsDict and not etat.occupe:
        encoder = etat.encoder_bytes
        if encoder is None:
            encoder = etat.encoder_bytes = Encoder(return_bytes=True)
        etat.occupe = True
        try:
            return encoder(obj)
        finally:
            etat.occupe = False
    encoder = _par_defaut_chiffre(etat, "dumpb", argsDict)
    if encoder is not None:
        etat.occupe = True
        try:
            return encoder.dumpb(obj)
        finally:
            etat.occupe = False
    return Encoder(**argsDict).dumpb(obj)


def append(obj, file=None, *, indent="\t", **argsDict):
    """
    Append an object into json file.

    The file stays a valid json list, byte-for-byte identical to what the
    direct serialization of the complete list would produce (appended
    elements are indented one level). It can be reloaded in one call with
    `load()`, or element by element with `for element in Decoder(file)`.

    Args:
        obj: object to dump.
        file (str, pathlib.Path or file-like):
            path or file. The file must be empty or containing a json list.
        indent: indent passed to Encoder.
        **argsDict: other parameters passed to the Encoder (see documentation).
    """
    # un append isolé n'indexe QUE si on le lui demande : l'encodeur ne
    # survit pas à l'appel, il ne peut donc rien accumuler d'un maillon à
    # l'autre, et l'index posé d'office coûterait un balayage du document
    # entier à chaque élément ajouté
    argsDict.setdefault("index", None)
    Encoder(indent=indent, **argsDict).append(obj, file, close=True)


def loads(json, *, obj=None, iterator=False, **argsDict):
    # on ne peut pas en meme temps updater objet
    """
    Load an object from a json string or bytes.

    Args:
        json:
            the json string or bytes.
        obj (optional):
            If provided, the object `obj` will be updated and no new object will be created.
        iterator:
            if `True` and the json corresponds to a list then the items will be read one by one which reduces RAM consumption.
        **argsDict:
            parameters passed to the Decoder (see documentation).

    Return:
        created object, updated object if `obj` is provided or elements iterator if `iterator` is `True`.
    """
    if iterator:
        _refuse_iteration_chiffree(argsDict)
        _refuse_iteration_obj(obj)
        # l'itération maillon par maillon ne sait lire qu'un fichier : le json
        # passé ici se décode donc en entier, puis ses éléments sont rendus un
        # à un — même forme que l'itération d'un fichier (une racine qui n'est
        # pas une liste est rendue seule) [API-1]
        loaded = loads(json, **argsDict)
        if type(loaded) is list:
            return iter(loaded)
        if argsDict.get("numpy_array_from_list") and type(loaded).__name__ == "ndarray":
            # racine liste convertie en tableau : rendre ses éléments comme
            # l'itération d'un fichier (sous-tableaux, ou scalaires python)
            return iter(loaded.tolist() if loaded.ndim == 1 else list(loaded))
        return iter([loaded])
    etat = _etat_par_defaut()
    if not argsDict and not etat.occupe:
        decoder = etat.decoder
        if decoder is None:
            decoder = etat.decoder = Decoder()
        etat.occupe = True
        try:
            return decoder.loads(json, obj)
        finally:
            etat.occupe = False
    decoder = _par_defaut_chiffre(etat, "loads", argsDict)
    if decoder is not None:
        etat.occupe = True
        try:
            return decoder.loads(json, obj)
        finally:
            etat.occupe = False
    return Decoder(**argsDict).loads(json, obj)


def load(file, *, obj=None, iterator=False, path=None, **argsDict):
    """
    Load an object from a json file.

    Args:
        file (str, pathlib.Path or file-like):
            the json path or file-like object.
        obj (optional):
            if provided, the object `obj` will be updated and no new object will be created.
        iterator:
            if `True` and the json corresponds to a list then the items will be read one by one which reduces RAM consumption.
        path (optional str):
            path of the wanted object inside the json, in the `$ref` grammar
            (`"root['clients'][3].name"`). If the file has an index, only the
            bytes of that object are read and parsed.
        **argsDict:
            parameters passed to the Decoder (see documentation).

    Return:
        created object, updated object if passed obj or elements iterator if iterator is True.
    """

    if iterator:
        _refuse_iteration_chiffree(argsDict)
        _refuse_iteration_obj(obj)
        # le fichier passait à la trappe (Decoder() sans file) : l'itérateur
        # rendu n'avait rien à lire — défaut préexistant, jamais testé
        return Decoder(file, **argsDict)
    else:
        return Decoder(**argsDict).load(file=file, obj=obj, path=path)


def _refuse_iteration_obj(obj):
    if obj is not None:
        raise ValueError("obj: an object is updated from a whole document,"
                         " iterator=True is not supported")


def _refuse_iteration_chiffree(argsDict):
    if argsDict.get("encryption_key") is not None:
        raise ValueError("encryption_key: an encrypted document is read as a"
                         " whole, iterator=True is not supported")


def index(file, form=indexation.FORME_DEFAUT,
          threshold=indexation.SEUIL_DEFAUT):
    """
    Build (or rebuild) the position index of an existing json file.

    Args:
        file (str or pathlib.Path): the json path.
        form:
            `"sidecar"` (default) for a hidden file of the same name preceded
            by a dot, `"comment"` for a comment line added at the end of the
            json (see the `index` parameter of the Encoder).
        threshold:
            containers smaller than that many bytes are not indexed.

    Return:
        the index. It holds only `root` when no container reaches `threshold`,
        and nothing is then written on disk.
    """
    _attend_ecritures()
    return indexation.construit(_nom_de_fichier(file), form, threshold)


def paths(file):
    """
    Return the sorted paths indexed in a json file, `None` if it has no index.

    Those are the paths `load(file, path=...)` reaches without reading the
    rest of the document; any other path stays loadable, through its closest
    indexed ancestor.
    """
    _attend_ecritures()
    index_ = indexation.lit(_nom_de_fichier(file))
    return None if index_ is None else sorted(index_["paths"])


# Absente d'un module compilé plus ancien (le .so 311 n'est plus rebâti) :
# l'appelant garde son repli python par getattr(serializejson, ..., None).
etat_sans_defauts = getattr(rapidjson, "etat_sans_defauts", None)


def wait_writes():
    """
    Wait until the files dumped in `"fast_release"` mode, and the elements
    already given to `Encoder.append`, are on the disk.

    `load`, `index` and `paths` already do it for you: this is only needed
    before handing a file over to something else — another process, `os.stat`,
    a copy — or before an interpreter that would end without `atexit` running.
    Raise the `OSError` of a write that failed after `dump` returned (the one
    of an `append` is raised by the next `append` or by `close`).
    """
    _attend_ecritures()


def jsonpath(obj):
    """return the json path of loaded object"""
    entree = id_to_path.get(id(obj))
    if entree is None:
        return None
    chemin, ref = entree
    if ref is not None and ref() is not obj:
        return None
    return chemin


def _pose_jsonpath(obj, chemin):
    # un dict, une liste ou un scalaire n'ont pas d'attributs : leur chemin
    # reste connu par _retiens_chemin, seul _jsonpath leur est épargné [API-2]
    try:
        obj._jsonpath = chemin
    except (AttributeError, TypeError):
        pass


def _retiens_chemin(obj, chemin):
    # FIL-7 : par référence FAIBLE quand l'objet l'accepte — l'entrée part à
    # sa mort (le dict ne croît plus sans borne) et un objet neuf qui reprend
    # son id n'hérite plus de son chemin ; un objet sans weakref (dict, list)
    # garde l'entrée par id, comme avant
    cle = id(obj)

    def oublie(ref, cle=cle):
        entree = id_to_path.get(cle)
        if entree is not None and entree[1] is ref:
            del id_to_path[cle]

    try:
        ref = weakref.ref(obj, oublie)
    except TypeError:
        ref = None
    id_to_path[cle] = (chemin, ref)


# recette C dédiée des collections (voir class_plan) : classe EXACTE -> genre
# entier lu par le C (2 deque, 3 Counter, 4 OrderedDict, 5 defaultdict)
_collections_natives = {deque: 2, Counter: 3, OrderedDict: 4, defaultdict: 5}

# contenu fixé à la création : jamais mis à jour sur place
_contenu_immuable = (tuple, frozenset, str, bytes, bytearray, int, float, complex)

# __reduce__ qui rendent les éléments à part (écrits sous "__items__")
_reduce_a_elements = (
    object.__reduce__,
    deque.__reduce__,
    OrderedDict.__reduce__,
    defaultdict.__reduce__,
)


# les seuls flux dont write() dépose les octets tels quels dans le descripteur.
# Volontairement une LISTE BLANCHE de classes, et non un test sur la présence
# de fileno() : un GzipFile, un LZMAFile, un SSLSocket en ont un et écrire
# dedans passerait à côté de la compression ou du chiffrement — silencieusement
_FLUX_A_DESCRIPTEUR = (io.BufferedWriter, io.BufferedRandom, io.FileIO)


# Un dump rendu sans attendre le disque ne doit pas être perdu si le programme
# se termine dans la foulée : rien ne survit à la fin de l'interpréteur.
atexit.register(lambda: _attend_ecritures())

# Encodeurs dont un append n'est pas encore fermé (DAT-15) : terminés à la
# sortie. Inscrit APRÈS l'attente ci-dessus, donc exécuté AVANT elle (LIFO).
_appends_ouverts = weakref.WeakSet()


def _ferme_appends_ouverts():
    for enc in list(_appends_ouverts):
        if enc.__dict__.get("_append_a_ranger"):
            enc._termine_append()


atexit.register(_ferme_appends_ouverts)


_forks = 0      # forks traversés : le fichier d'avant est celui du parent


def _appends_apres_fork():
    global _forks
    _forks += 1
    # DAT-19 : la liste reste celle du parent, qui la termine. L'écrivain
    # hérité n'a pas de fil dans l'enfant : le finir bloquerait sa sortie
    for enc in list(_appends_ouverts):
        enc._append_desarme(ecrivain=True)
        enc._append_pour = None
        # un append en cours dans un autre fil ne finira jamais ici : son
        # témoin laisserait l'encodeur occupé pour toujours
        enc.__dict__["_append_maillon"] = None
    _appends_ouverts.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_appends_apres_fork)


def _descripteur(fp):
    """Descripteur d'un flux qui écrit ses octets tels quels, sinon None.

    Écrire dans le descripteur évite de fabriquer un objet bytes par tranche —
    un tiers du temps — et surtout permet le thread d'écriture, puisque les
    octets déposés n'appartiennent alors à aucun objet python : dump n'attend
    plus le disque (voir rapidjson/fdwritestream.h pour les mesures).
    """
    # sans fils, le thread d'écriture ne peut pas démarrer : chemin des
    # tranches bytes
    if not isinstance(fp, _FLUX_A_DESCRIPTEUR) or _SANS_FILS:
        return None
    try:
        fd = fp.fileno()
    except (OSError, ValueError, AttributeError):
        return None
    # ce que l'appelant a déjà écrit dort peut-être dans le tampon python : il
    # doit partir AVANT nos octets, sinon le document sort dans le désordre
    fp.flush()
    return fd


# --- CLASSES BASED API -------------------------------------------------------


def _refs_etat_seul():
    # sys.getrefcount d'une variable locale (il varie selon la version de
    # Python), plus l'attribut de l'objet qui tient l'état
    etat = {}
    return _getrefcount(etat) + 1


_REFS_ETAT_SEUL = _refs_etat_seul()


class Encoder(rapidjson.Encoder):
    """
    class for serialization of python objects into json.

    Args:
        file (str, pathlib.Path or file-like):
            The json path or file-like object.
            When specified, the encoded result will be written there
            if you don't pricise file to`dump()` method later.

        attributes_filter (bool or set/list/tuple):
            Controls whether remove "private" attributs starting with "_" from the saved state
            for objects without plugin, __getstate__,__serializejson__ or reimplemented
            __reduce_ex__ or __reduce__ methodes.

            - `False` : filter private attributes to none classes (if not filtered in __reduce__ or __gestate__ methodes)
            - `True` : filter private attributes for all classes
            - `set/list/tuple` : filter private attributes for this classes

            Use it temporarily.

            - In order to stay compatible with pickle,you sould better code one of the __getstate__, __reduce_ex__,__reduce__ or a pickle plugin, filtering attributes starting with "_".
            - Otherwise, in order to be independent of this parameter, code a _serializejson__ method or serializejson plugin.
            - In this method or plugin you can call the helping function : state = serialize.__gestate__(self,attributes_filter = True)

        properties (bool, None, set/list/tuple, dict ):
            Controls whether add properties to the saved state
            for objects without plugin, __getstate__,__serializejson__ or reimplemented
            __reduce_ex__ or __reduce__ methodes.

            - `False` : add properties to none classes (as pickle)
            - `True` : add properties for all classes
            - `None` : (default) add properties defined in serializejson.properties dict (added by plugins or manualy before encoder call) (see documentation section: ref:`"Add plugins to serializejson"<add-plugins-label>`. )
            - `set/list/tuple` :  add all properties for classes in this set/list/tuple, in addition to properties defined in serializejson.properties dict [class1, class2,..] (not secure if unstruted json, use it only for debuging)
            - `dict` :  add properties defined in dict, in addition to properties defined in serializejson.properties dict {class1 : ["propertie1","propertie1"], class2: True}

            Use it temporarily.

            - In order to stay compatible with pickle, you sould better code one of the __getstate__, __reduce_ex__, __reduce__ or a pickle plugin, retrieving values for properties and returning them in the same dictionnary than __slots__, as the second element of a state tuple.
            - Otherwise, in order to be independent of this parameter, code a _serializejson__ method or serializejson plugin retrieving values for properties and return them in the state dictionnary.
            - In this method or plugin you can call the helping function : state = serialize.__gestate__(self, properties = True or list of properties names)

        getters (bool or set/list/tuple):
            Controls whether add values retrieve with getters to the saved state
            for objects without plugin, __getstate__,__serializejson__ or reimplemented
            __reduce_ex__ or __reduce__ methodes.

            - `False` : save no other getters than thus called in __getstate__ methodes, like pickle.
            - `True` : save getters for all objects
            - `None` : (default) save getters defined in serializejson.getter dict (added by plugins or manualy before encoder call) (see documentation section: ref:`"Add plugins to serializejson"<add-plugins-label>`. )
            - `set/list/tuple` : save getters for classes in set/list/tuple, in addition to getters defined in serializejson.setters dict [class1, class2,..] (not secure if unstruted json, use it only for debuging)
            - `dict` : save getters defined in dict, in addition to getters defined in serializejson.getters dict {class1 : {"attribut_name":"getter_name",...}, class2: True}

            Use it temporarily.

            - In order to stay compatible with pickle, you sould better code one of the __getstate__, __reduce_ex__, __reduce__ or a pickle plugin, retrieving values for getters and returning them in the state. And code a __setstate__ methode calling setters for this values .
            - Otherwise, in order to be independent of this parameter, code a _serializejson__ method or serializejson plugin retrieving values for getters and returning them in the state. And code a __setstate__ methode calling setters for this values or leave the Decpder's setters parameter as True.
            - In this method or plugin you can call the helping function : state = serialize.__gestate__(self,getters = True or {"a":"getA","b":"getB"}).  With getters as True, the getters will be automaticaly guessed. Wit getters as a dict allow the finest control and is faster because getters are not guessed from introspection. With tuple as key in this dict, you can retrieve several attributes values from one getter.

        remove_default_values (bool or set/list/tuple):
            Controls whether remove values same as their default value from the state in
            order to save memory space, for objects without plugin, __getstate__,
            __serializejson__ or reimplemented __reduce_ex__ or __reduce__ methodes.

            - `False` : remove defaul values to none classes
            - `True` : remove defaul values for all classes
            - `set/list/tuple` : remove defaul values for this classes.

            Use it temporarily.

            - Since the default values will not be stored and may change between different versions of your code, never use it for long term storage. Be aware that in order to know the default value, serializejson will create an insistence of the object's class without any __init__ argument.
            - In order to stay compatible with pickle, you sould better code one of the __getstate__, __reduce_ex__, __reduce__ or a pickle plugin, removing values same as their default value.
            - Otherwise, in order to be independent of this parameter, code a _serializejson__ method or serializejson plugin removing values same as their default value.
            - In this method or plugin you can call the helping function : state = serialize.__gestate__(self,remove_default_values = True or dict {name : default_value,...})

        chunk_size:
            Write the file in chunks of this size at a time.

        disk_write_mode ("fast_release" or "blocking"):
            When the file has a file descriptor, chunks are written by a
            dedicated thread.

            - "fast_release" (default) : `dump` returns as soon as the object is
              serialized, without waiting for the disk. Reading the file back
              with serializejson waits for you; anything else (another process,
              `os.stat`) must call `serializejson.wait_writes()` first.
            - "blocking" : `dump` returns only once everything is on the disk,
              as it did before.

        durable (bool):
            A dump of the whole document to a path is written next to the
            target (`.<name>.<pid>.<n>.sj-tmp`, same folder) and renamed onto
            it once complete : the original stays intact if serialization,
            encryption or writing fails, or if the process dies (a killed
            process may then leave its `.sj-tmp` behind). With `durable=False`
            (default) nothing more is promised : after a power loss the target
            may be empty. With `durable=True` the data is flushed to the disk
            (fdatasync) before the rename, so the target is the old or the new
            document even after a power loss ; it costs a disk flush per dump.
            Whatever `durable`, a dump to a path whose previous dump is still
            in flight waits for that one to be renamed first (with
            `durable=True`, for its flush too).
            Appends, FIFOs and devices are written in place. A folder where
            the neighbour cannot be created (read-only folder, writable
            target) falls back to writing in place, without this guarantee.

        ensure_ascii:
            Whether non-ascii str are dumped with escaped unicode or utf-8.

        indent (None, int or '\\\\t'):
            Indentation width to produce pretty printed JSON.

            - `None` : Json in one line (quicker than with indent).
            - `int` : new lines and `indent` spaces for indent.
            - '\\\\t' : new lines and tabulations for indent (take less space than int > 1).

        single_line_init:
            whether `__init__` args must be serialized in one line.

        single_line_new:
            whether `__new__` args must be serialized in one line.

        single_line_list_numbers:
            whether list of numbers of same type must be serialize in one line.

        sort_keys:
            whether dictionary keys should be sorted alphabetically.
            Since python 3.7 dictionary order is guaranteed to be insertion order.
            Some codes may now rely on this particular order, like the key order of the state returned by __gestate__.

        bytes_compression(None, str or tuple):
            Compression for bytes, bytesarray and numpy arrays:

            - `"smart"` (the DEFAULT) : the LEVEL alone is chosen, and it
              picks the fastest configuration reaching that size — codec AND
              preprocessing chain. See the ladder below.
            - `None` : no compression, use only base 64.
            - `str` : compression name, with the default compression level (1):
              "blosc2_zstd", "blosc2", "blosc2_lz4", "blosc2_lz4hc" or "blosc2_zlib"
              (compression done in C without any Python round trip, needs a
              loadable libblosc2 — the bundled deterministic fork or the
              python-blosc2 wheel).
            - `tuple` : (compression name, compression level) with compression level from 0 (no compression) to 9 (maximum compression)

            The "smart" ladder, measured on 06/08/2026 over a corpus of
            images and sounds, end to end (whole dumps/loads, JSON envelope
            and base64 included) — every figure is a RATIO to pickle, pickle
            being measured BESIDE each configuration (reference = median of
            17 measurements, each one the median of 9 cold trials) :

            ===== ===================== ======= ====== ======
            level chain                 size    dump   load
            ===== ===================== ======= ====== ======
            0     base64 only           x1.333  x0.43  x1.89
            1     zigzag chain, lz4 1   x0.955  x0.87  x2.12
            2     zigzag chain, lz4 9   x0.928  x0.92  x2.10
            3     smart chain, lz4 1    x0.866  x0.97  x2.71
            4     smart chain, lz4 9    x0.837  x1.05  x2.84
            5     zigzag chain, zstd 1  x0.769  x1.27  x2.28
            6     smart chain, zstd 1   x0.722  x1.49  x2.96
            ===== ===================== ======= ====== ======

            Each level is the FASTEST configuration reaching its size, and
            two rules kept the ladder honest: no level may cost more to DUMP
            than a smaller one, and two configurations within 1 % of size are
            a single level. That is what makes the ladder start at x0.955:
            compressing "a little" (no filter, or plain byte shuffle, with
            blosclz or lz4) turns out to cost MORE to dump than the zigzag
            chain, which is also smaller. The price of the high levels is
            paid when DUMPING (x0.43 to x1.49); loading varies much less
            (x1.89 to x2.96). `"smart"` without a level picks the level from
            the TARGET: level 1 for in-memory dumps (`dumps`/`dumpb`), the
            first one that compresses and the last whose dumping stays under
            pickle's — and level 6, the smallest, for file dumps
            (`dump`/`append`), whose compression happens in the writer
            thread AFTER dump has returned, so its cost no longer blocks the
            caller. Level 6 gives the bytes of the historical default
            ("blosc2_zstd" 1).
            Levels 7, 8 and 9 are deliberately FREE, reserved for future
            methods going below x0.7: past level 6, zstd 2 then 3 ask for
            1.8x then 2.8x the dump time to gain 1.9 % and 2.4 % of size —
            what has to change there is the format, not the setting.
            Writing the legacy python-blosc v1 formats ("blosc_zstd",
            "blosclz"...) was removed on 05/08/2026; every v1 file remains
            READABLE (the bundled libblosc2 fork reads v1 frames, python-blosc
            is no longer a dependency).

        bytes_compression_diff_dtypes ("smart", "zigzag", "delta", "raw", tuple of dtype, or None)
            Delta stage added before the entropy coder, reducing a lot the
            compressed size of smooth data (signals, gradients, sorted
            values, timestamps...).
            The default is `"smart"`: integer arrays go through the "smart"
            chain — blocked axis-0 arithmetic derivative (computed by a
            blosc2 PREFILTER while the library builds each 512 KB block),
            then a registered zigzag filter (folding negatives between
            positives so that ±ε share their bits), then blosc2's native
            bitshuffle, then the chosen codec at the chosen level ; at load
            the cumulative sum is fused in a blosc2
            POSTFILTER, per block, multithreaded. Non-integer dtypes
            (floats included, whose arithmetic differences would not
            round-trip exactly) go through the registered byte-delta filter
            (byte delta after shuffle), bit-exact for all dtypes. No
            sampling, no probing: the chain is applied directly, and the
            compression level pilots the codec level.
            Two lighter chains exist beside it. `"zigzag"` is the smart chain
            WITHOUT its derivative (zigzag then bitshuffle, for every dtype)
            — it loads about twice as fast as a byte shuffle, blosc2's
            bitshuffle being vectorized, and it reaches sizes neither of the
            two others reach: the ladder uses it for its lighter levels, the
            DEFAULT one included. Two more are only reachable by hand, no
            level of the ladder using them: `"delta"` is shuffle then the
            registered byte-delta filter, for every dtype, without the
            blocked derivative, the zigzag and the bitshuffle ; `"raw"`
            disables every filter, leaving the codec alone — the cheapest
            chain to LOAD.
            A tuple of dtypes keeps the historical opt-in behavior (delta
            only for those dtypes, via the byte-delta filter). `None` or an
            empty tuple disables the delta stage entirely (plain shuffle).
            Left at its default `"smart"`, the value is chosen by the
            `bytes_compression="smart"` ladder; any other value wins over it.
            Every frame ever written ("_diff", "_diffb", v1 python-blosc)
            remains readable.


        bytes_compression_threads (int,str):
            Number of threads used for the compression.
            With the bundled deterministic libblosc2 fork, the compressed
            bytes are IDENTICAL whatever the number of threads (the legacy
            chunked parallel write format "b64_blosc2p" is no longer
            written, but remains readable).

            - `int` : number of threads user for the compression
            - `"cpus"`: use as many thread than cpu
            - `"determinist"` (default): multithreaded ONLY through a
              deterministic path — the bundled libblosc2 fork (internal
              multithread with stable bytes) — otherwise one thread. The
              compressed bytes are identical whatever the thread count.

        bytes_size_compression_threshold (int or dict):
            bytes size threshold beyond compression is tried to reduce size of
            bytes, bytesarray and numpy array if `bytes_compression` is not None.

            - `int` : same threshold for numpy arrays and for plain bytes and
              bytearray.
            - `dict` (default) : one threshold per kind, `None` meaning never
              compressed. The default is `{"numpy": 512, "bytes": None}` :
              numpy arrays carry a dtype and a shape, and their content is
              regular enough for the compression to pay for itself from 512
              bytes on, whereas plain bytes and bytearray are opaque blobs,
              most often already compressed (jpeg, zip, encrypted...) — they
              are only compressed if you ask for it, with for instance
              `bytes_size_compression_threshold={"numpy": 512, "bytes": 512}`
              or simply `bytes_size_compression_threshold=512`.

        array_readable_max_size (int,None or dict):
            Defines the maximum array.array size for serialization in readable numbers.
            By default array_readable_max_size is set to 0, all non empty arrays are encoded in base 64.

            - `int` : all arrays smaller than or egal to this size are serialized in readable numbers.
            - `None` : there is no maximum size and all arrays are serialized in readable numbers.
            - `dict` : for each typecode key, the value define the maximum size of this typecode arrays for serialization in readable numbers. If value is `None` there is no maximum and array of this typecode are all serialized in readable numbers. If you want only signed int arrays to be readable, then you should pass `array_readable_max_size = {"i":None}`

            .. note::
                serialization of int arrays can take much less space in readable,
                but is much slower than in base 64 for big arrays. If you have lot or large int arrays and
                performance matters, then you should stay with default value 0.


        numpy_array_readable_max_size (int,None or dict):
            Defines the maximum numpy array size  (product of the array’s dimensions) for serialization in readable numbers.
            By default numpy_array_readable_max_size is set to 0, all non empty numpy arrays are encoded in base 64.

            - `int` : all numpy arrays smaller than or egal to size are serialized in readable numbers.
            - `None` : there is no maximum size and all numpy arrays are serialized in readable numbers.
            - `dict` : for each dtype key, the value define the maximum size  of this dtype arrays for serialization in readable numbers. If value is `None` there is no maximum and numpy array of this dtype are all serialized in readable numbers. If you want only numpy arrays int32 to be readable, then you should pass `numpy_array_readable_max_size = {"int32":None}`

            .. note::

                serialization in readable can take much less space in int32 if the values ar smaller or equal to 9999,
                but is much slower than in base 64 for big arrays. If you have lot or large numpy int32 arrays and
                performance matters, then you should stay with default value 0.

        numpy_array_use_numpyB64 (bool):
            True (default): numpy arrays not written as readable lists are saved
            as `{"__class__": "numpyB64", ...}` (base64, compressed if
            `bytes_compression`). False: saved as `numpy.ndarray` with
            shape, dtype and a bytearray, never compressed.

        numpy_array_to_list:
            whether numpy array should be serialized as list.

            .. warning::

                This should be used only for interoperability with other json libraries.
                If you want readable  values in your json, we recommend to use instead
                `numpy_array_readable_max_size` which is not destructive.

                With `numpy_array_to_list` set to `True`:

                - numpy arrays will be indistinctable from list in json.
                - `Decoder(numpy_array_from_list=True)` will recreate numpy array from lists of bool, int or float, if not an `__init__` args list, with the the risque of unwanted convertion of lists to numpy arrays.
                - dtype of the numpy array will be loosed if not bool, int32 or float64 and converted to the bool, int32 or float64 when loading
                - Empty numpy array will be converted to [] without any way to guess the dtype and will stay an empty list when loading event with `numpy_array_from_list = True`

        numpy_types_to_python_types:
             whether numpy integers and floats outside of a array must be convert to python types.
             It save space and generally don't affect

        index ("sidecar", "comment" or None):
            Where `dump` writes the position index that lets
            `load(file, path=...)` read one object without parsing the rest.

            - "sidecar" (default) : a hidden file of the same name preceded by
              a dot. The json itself stays standard, readable by any parser.
            - "comment" : a zstd compressed comment line added at the end of
              the json. One single file to move, but the file is no longer
              standard json — `json.load`, `JSON.parse` and `jq` all stop on
              that line.
            - `None` : no index at all.

            The index is only written where the bytes of the json land as they
            are, in a named file: asked for elsewhere (a string, an anonymous
            stream, a compressed file) it raises, left to its default it keeps
            quiet. Nothing is written when no container reaches
            `index_threshold`, and an index left there by a previous `dump` is
            then removed.

        index_threshold:
            Containers smaller than that many bytes are not indexed. Their
            path stays loadable, through the closest indexed ancestor.

        encryption_key (str or None):
            A password: the document is written encrypted, as a standard age
            v1 file (scrypt, ChaCha20-Poly1305), that `load` reads back with
            the same `encryption_key`.

        encryption_in_base64 (None, True or False):
            The form of the encrypted document.

            - None (default) : base64 (age ASCII armor) where the output is
              text (`dumps`, a file opened in text mode), binary elsewhere
              (`dumpb`, a path, a binary file).
            - True : always base64, bytes and paths included — an encrypted
              document to store or send as text.
            - False : always binary, a third shorter ; raises where the
              output is text.

            `load` recognizes both forms by itself.

        strict_pickle (False by default)
            If True serialize with exactly the same behaviour than pickle:

            - disabling serializejson plugins for custom serialization.(no numpyB64)
            - disabling attributes_filter
            - disabling keys sorting
            - disabling numpy_array_to_list
            - disabling numpy_types_to_python_types
            - keeping __dict__ and __slots__ separated in a tuple if both, instead of merge them in a dictionnary (you should prepare __setstat__ methods to receive both a tuple or a dictionnary)
            - making same checks than pickle
            - raising the sames Errors than pickle

        **plugins_parameters:
            extra keys arguments are stocked in "serialize_parameters"
            global module and accessible in plugins module in order to allow
            the choice between serialization options in plugins.

    """

    def __new__(
        cls,
        file=None,
        *,
        strict_pickle=False,
        return_bytes=True,
        attributes_filter=True,
        properties=False,
        getters=False,
        remove_default_values=False,
        chunk_size=65536,
        disk_write_mode="fast_release",
        durable=False,
        ensure_ascii=False,
        indent="\t",
        single_line_init=True,
        single_line_new=True,
        single_line_list_numbers=True,
        sort_keys=False,
        bytes_compression="smart",
        bytes_compression_diff_dtypes="smart",
        bytes_size_compression_threshold=SEUILS_COMPRESSION_DEFAUT,
        bytes_compression_threads="determinist",
        array_use_arrayB64=True,  # le laisser ?
        array_readable_max_size=0,  # 'int32':-1
        numpy_array_use_numpyB64=True,  # le laisser ?
        numpy_array_readable_max_size=0,  # 'int32':-1
        numpy_array_to_list=False,
        numpy_types_to_python_types=True,
        index=indexation.NON_PRECISE,
        index_threshold=indexation.SEUIL_DEFAUT,
        protocol=4,  # protocol pour pickle
        encryption_key=None,
        encryption_in_base64=None,
        **plugins_parameters,
    ):

        # if not bytes_to_string:
        #   bytes_mode = rapidjson.BM_NONE
        # else:
        #    bytes_mode = rapidjson.BM_UTF8

        if encryption_key is not None:
            _encryption.check_key(encryption_key)
            # le chiffrement vit dans une sous-classe (_EncodeurChiffre) :
            # l'encodeur sans clé garde ses méthodes et son __call__ C
            # intouchés, pas même un test d'attribut sur son chemin chaud
            if index is not indexation.NON_PRECISE and index is not None:
                raise ValueError(
                    "encryption_key: an index would reveal the structure of"
                    " the encrypted document, index must stay None")
            index = None
            cls = _classe_chiffrante(cls, _EncodeurChiffre)
        if strict_pickle:
            attributes_filter = False
            sort_keys = False
            numpy_array_to_list = False
            numpy_types_to_python_types = False

        self = super().__new__(
            cls,
            ensure_ascii=ensure_ascii,
            indent=indent,
            sort_keys=sort_keys,
            bytes_mode=rapidjson.BM_NONE,
            number_mode=rapidjson.NM_NAN,
            iterable_mode=rapidjson.IM_ONLY_LISTS,
            mapping_mode=rapidjson.MM_ONLY_DICTS,
            return_bytes=return_bytes,
            # mémo C++ des dicts/listes déjà écrits : doublons et références
            # circulaires émis en {"$ref": ...} sans repasser par Python
            memo_refs=True,
            # listes homogènes de nombres sur une seule ligne, décidé en C++,
            # partout (attributs, valeurs de dicts purs, sous-listes)
            single_line_numbers=bool(single_line_list_numbers) and indent is not None,
            # transmis au C++ pour les chemins rapides (tuple, date...) : le
            # __new__/__init__ compact doit suivre ces drapeaux
            single_line_init=bool(single_line_init),
            single_line_new=bool(single_line_new),
            strict_pickle=bool(strict_pickle)
            # **argsDict
        )
        self.use_tuple_for_numpy_shape = False
        self.protocol = protocol
        self.attributes_filter = bool_or_set(attributes_filter)
        self.properties = _get_properties(properties)
        self.getters = _get_getters(getters)
        self.remove_default_values = bool_or_set(remove_default_values)
        self.file = _nom_de_fichier(file)
        if indent is None:
            self.single_line_list_numbers = False
            self.single_line_init = False
            self.single_line_new = False
        else:
            self.single_line_list_numbers = single_line_list_numbers
            self.single_line_init = single_line_init
            self.single_line_new = single_line_new
        # rapid json enregistre self.indent_char et self.indent_count , mais ne permet pas de savoir si indent = None ...
        self.indent = indent
        self._dump_one_line = indent is None
        self.dumped_classes = set()
        self.chunk_size = chunk_size
        if disk_write_mode not in ("fast_release", "blocking"):
            raise ValueError('disk_write_mode must be "fast_release" or "blocking"')
        self.disk_write_mode = disk_write_mode
        self.durable = bool(durable)
        bytes_compression_level = None  # niveau non précisé : voir plus bas
        profils_cible = None
        if bytes_compression is not None:
            if isinstance(bytes_compression, (list, tuple)):
                bytes_compression, bytes_compression_level = bytes_compression
            if bytes_compression == "smart":
                # barème : le NIVEAU choisit la configuration la plus RAPIDE
                # qui atteint son poids — codec ET chaîne de prétraitement.
                # Une chaîne demandée explicitement (bytes_compression_diff_-
                # dtypes autre que le défaut « smart ») reste prioritaire
                if bytes_compression_level is None:
                    # niveau non précisé : le barreau dépend de la CIBLE
                    # (choix de Baptiste, 10/08/2026) — la RAM (dumps/dumpb)
                    # prend le moins cher à écrire, le fichier (dump/append)
                    # le plus petit, la compression partie au fil d'écriture
                    # ne bloquant plus l'appelant. L'instance est configurée
                    # RAM ; _applique_profil bascule à l'entrée des méthodes
                    # d'écriture
                    profils_cible = tuple(
                        (comp, niveau,
                         chaine if bytes_compression_diff_dtypes == "smart"
                         else bytes_compression_diff_dtypes)
                        for comp, niveau, chaine in
                        (bareme_smart[bareme_smart_defaut_ram],
                         bareme_smart[bareme_smart_defaut_fichier]))
                    bytes_compression_level = bareme_smart_defaut_ram
                if bytes_compression_level not in bareme_smart:
                    reserve = (" (reserved for future methods going below"
                               " x0.7)"
                               if bytes_compression_level
                               in bareme_smart_reserves else "")
                    raise Exception(
                        f"smart compression level {bytes_compression_level}"
                        f"{reserve} unknown: smart levels go from 0 (no"
                        " compression, base64 only) to"
                        f" {max(bareme_smart)} (smallest)"
                    )
                (bytes_compression, bytes_compression_level,
                 chaine) = bareme_smart[bytes_compression_level]
                if bytes_compression_diff_dtypes == "smart":
                    bytes_compression_diff_dtypes = chaine
            if bytes_compression_level is None:
                # niveau par défaut d'une compression NOMMÉE, défini ici et
                # nulle part ailleurs (un tuple explicite le remplace)
                bytes_compression_level = 1
            if bytes_compression in blosc_compressions:
                # noms v1 python-blosc : l'écriture a été retirée (05/08/2026),
                # la lecture des fichiers v1 demeure
                raise Exception(
                    f"{bytes_compression}: v1 python-blosc write support was"
                    " removed, use a blosc2_* compression (v1 files remain"
                    " readable)"
                )
            if bytes_compression not in blosc2_compressions:
                raise Exception(
                    f"{bytes_compression} compression unknown. Available values for bytes_compression are "
                    f"{', '.join(blosc2_compressions)}"
                )
            if bytes_compression_level == 0:
                # niveau 0 = AUCUNE compression : ni en-tête blosc2, ni copie
                # dans un tampon de compression — la charge part en base64
                # comme avec bytes_compression=None, aux mêmes performances
                bytes_compression = None
        self.bytes_compression = bytes_compression
        self.bytes_compression_threads = bytes_compression_threads
        self.bytes_compression_diff_dtypes = bytes_compression_diff_dtypes
        # (compression, niveau, chaîne) par cible — [0] RAM, [1] fichier —
        # quand le barreau « smart » est resté au choix de la cible, None si
        # l'utilisateur a fixé le niveau (ou une compression nommée)
        self._profils_cible = profils_cible
        # sans compression le niveau est inerte : 0, le niveau qui la désigne
        self.bytes_compression_level = (
            0 if bytes_compression is None else bytes_compression_level)
        self.bytes_size_compression_threshold = bytes_size_compression_threshold
        # un seuil PAR ESPÈCE, résolu ici une fois pour toutes : les greffons
        # lisent les deux entiers, jamais le paramètre brut. `None` (jamais
        # compressé) devient un seuil qu'aucune taille n'atteint
        if isinstance(bytes_size_compression_threshold, dict):
            inconnues = set(bytes_size_compression_threshold) - {"numpy",
                                                                 "bytes"}
            if inconnues:
                raise Exception(
                    f"unknown bytes_size_compression_threshold keys"
                    f" {sorted(inconnues)}: available keys are 'numpy' and"
                    " 'bytes'"
                )
            seuils = {**SEUILS_COMPRESSION_DEFAUT,
                      **bytes_size_compression_threshold}
        else:
            seuils = {"numpy": bytes_size_compression_threshold,
                      "bytes": bytes_size_compression_threshold}
        self._seuil_numpy = (JAMAIS if seuils["numpy"] is None
                             else seuils["numpy"])
        self._seuil_bytes = (JAMAIS if seuils["bytes"] is None
                             else seuils["bytes"])
        self.array_use_arrayB64 = array_use_arrayB64
        self.array_readable_max_size = array_readable_max_size
        self.numpy_array_to_list = numpy_array_to_list
        self.numpy_array_use_numpyB64 = numpy_array_use_numpyB64
        self.numpy_array_readable_max_size = numpy_array_readable_max_size
        self.numpy_types_to_python_types = numpy_types_to_python_types
        # forme refusée ici plutôt qu'au dump : l'erreur arriverait sinon
        # après l'écriture, sur un fichier déjà en place
        self._index_demande = index is not indexation.NON_PRECISE
        if not self._index_demande:
            index = indexation.FORME_DEFAUT
        elif index is not None and index not in indexation.FORMES:
            raise Exception(
                "index unknown: available values are None (no index), "
                + " and ".join(repr(f) for f in indexation.FORMES))
        self.index = index
        self.index_threshold = index_threshold
        self.strict_pickle = strict_pickle
        self.encryption_key = encryption_key
        self.encryption_in_base64 = encryption_in_base64

        unexpected_keywords_arguments = set(plugins_parameters) - set(
            encoder_parameters
        )
        if unexpected_keywords_arguments:
            raise TypeError(
                "serializejson.Encoder got unexpected keywords arguments '"
                + ", ".join(unexpected_keywords_arguments)
                + "'"
            )
        self.plugins_parameters = encoder_parameters.copy()
        self.plugins_parameters.update(plugins_parameters)
        self._append_reset()
        self._append_rompus = None
        return self

    def _applique_profil(self, fichier):
        # le barreau « smart » laissé au choix de la cible (niveau non
        # précisé) : bascule les trois attributs de compression vers le
        # profil RAM ou fichier, seulement quand il change — l'écriture d'un
        # attribut invalide la poussée amortie, la garder stable garde la
        # poussée
        profils = self._profils_cible
        if profils is not None:
            compression, niveau, chaine = profils[fichier]
            if (compression != self.bytes_compression
                    or niveau != self.bytes_compression_level):
                self.bytes_compression = compression
                self.bytes_compression_level = niveau
                self.bytes_compression_diff_dtypes = chaine

    def dump(self, obj, file=None, close=True):
        """
        Dump object into json file.

        Args:
            obj: object to dump.
            file (optional str, pathlib.Path or file-like):
                the json path or file-like object.
                When specified, json is written into this file.
                Otherwise json is written into the file passed to `Encoder()` constructor.
            close (optional bool):
               weither dump must close the file after dumping  (True by default).
        """
        self._applique_profil(True)
        file = self.file if file is None else _nom_de_fichier(file)
        self._append_reset()
        if not isinstance(file, str):
            self.fp = file
            self._dump_dans(obj, file, None, close)
            return
        # DAT-11 : écrit dans un voisin, renommé sur la cible le document
        # entier sur le disque — une erreur de sérialisation laisse
        # l'original intact. Le verrou du chemin tient jusqu'à ce que
        # l'écrivain ait pris le voisin : un second dump vers ce chemin le
        # trouve alors sur le disque et attend son renommage
        with _verrou_chemin(file):
            self.fp, voisin = _ouvre_chiffre(file)  # même garde que chiffré
            # ouvert par nous : clear() le fermera (son nom est le voisin)
            self._fp_a_nous = self.fp
            # ni FIFO ni périphérique n'ont d'index (DAT-11 f)
            self._dump_dans(obj, file, voisin or None, close,
                            hors_index=voisin is False)

    def _dump_dans(self, obj, file, voisin, close, hors_index=False):
        fd = _descripteur(self.fp)
        # où ira l'index, calculé AVANT d'écrire : donnée à l'écrivain, cette
        # destination lui suffit à le ranger lui-même son dernier octet posé,
        # et dump rend la main sans avoir composé, dégonflé ni écrit le bloc
        ou = (self._ou_ranger_index(file, voisin and voisin[1])
              if fd is not None and not hors_index else None)
        forks = _forks
        try:
            self.__call__(obj, fp=self.fp, chunk_size=self.chunk_size,
                          fd=fd,
                          blocking_write=self.disk_write_mode == "blocking",
                          index_threshold=(self.index_threshold if self.index
                                           else 0),
                          index_range=ou,
                          replace=(voisin + (self.durable,)
                                   if voisin and fd is not None else None))
            if voisin is not None and fd is None:
                # sans fil d'écriture (flux python) : le renommage se fait ici
                _pose_voisin(self.fp, voisin, self.durable)
        except BaseException:
            if voisin is not None and forks == _forks:
                # disque plein : close() revide le tampon et relève la même
                # erreur — le voisin doit être jeté quand même
                try:
                    self.fp.close()
                except OSError:
                    pass
                del self.fp
                # nom unique : le jeter ici ne touche que ce dump (l'écrivain,
                # s'il l'a pris, le trouve absent et n'en fait rien)
                _jette_voisin(voisin)
            raise
        if close:
            self.fp.close()
            del self.fp
        if ou is None and not hors_index:
            self._index_apres_ecriture(file)

    def _ou_ranger_index(self, file, reel=None):
        # l'écrivain ne range seul que là où tout est réuni : un index demandé,
        # d'une forme connue, et un fichier NOMMÉ dont les octets du json sont
        # ceux du fichier. Partout ailleurs c'est _index_apres_ecriture qui
        # décide — et qui crie, quand un index demandé n'a pas de place
        # un seuil nul n'est pas relevé à l'écriture (le C n'indexe qu'au-delà
        # de zéro) : c'est le balayage qui rend alors l'index, comme avant
        if self.index not in indexation.FORMES or self.index_threshold <= 0:
            return None
        chemin = self._chemin_index(file)
        if chemin is None:
            return None
        # le document par son chemin RÉEL : la clé de _index_en_vol (DAT-18)
        return (reel or os.path.realpath(chemin),
                indexation.chemin_sidecar(chemin), self.index == "sidecar")

    @staticmethod
    def _chemin_index(file):
        # un index ne se range que là où les octets du json tombent TELS QUELS,
        # dans un fichier nommé : un GzipFile a bien un nom, mais ce que son
        # fichier contient n'est pas le document, et l'y indexer ne donnerait
        # que des positions fausses — silencieusement
        chemin = (file if isinstance(file, str)
                  else getattr(file, "name", None)
                  if isinstance(file, _FLUX_A_DESCRIPTEUR) else None)
        if not isinstance(chemin, str):
            return None
        # complété tout de suite : l'index se range plus tard, dans le fil ou à
        # la fermeture, et le dossier courant peut avoir changé d'ici là. Sans
        # résoudre les liens : le sidecar est à côté du nom donné
        return chemin if os.path.isabs(chemin) else os.path.join(os.getcwd(), chemin)

    def _index_apres_ecriture(self, file):
        # ce qui reste à faire quand l'écrivain n'a pas pu s'en charger : le
        # json n'est pas parti droit dans un descripteur (flux python, fichier
        # compressé), et l'index se construit par BALAYAGE du document écrit,
        # exactement comme pour un fichier déjà là (serializejson.index)
        if self.index is None:
            return
        chemin = self._chemin_index(file)
        if chemin is None:
            # posé d'office, l'index se tait là où il n'a pas de place ;
            # demandé, il crie plutôt que de se perdre
            if self._index_demande:
                raise Exception("index needs a file path, not %r" % (file,))
            return
        # le json est relu depuis le disque : ce qui reste dans le tampon d'un
        # fichier encore ouvert n'y serait pas
        ouvert = getattr(self, "fp", file)
        if hasattr(ouvert, "flush"):
            ouvert.flush()
        _attend_ecritures()
        indexation.construit(chemin, self.index, self.index_threshold)

    def dumps(self, obj):
        """
        Dump object into json string.
        """
        if self.index is not None and self._index_demande:
            raise Exception("index needs a file: use dump, not dumps")
        self._applique_profil(False)
        return self.__call__(obj, return_bytes=False)

    def dumpb(self, obj):
        """
        Dump object into json bytes.
        """
        if self.index is not None and self._index_demande:
            raise Exception("index needs a file: use dump, not dumpb")
        self._applique_profil(False)
        return self.__call__(obj, return_bytes=True)

    def close(self):
        """
        Finish the appends: write the closing bracket of the json list, close
        the file if the encoder opened it and lay its index down.
        """
        # le crochet fermant de la liste dort dans le tampon C depuis le
        # dernier maillon : le fichier ne devient un json complet qu'ici, et
        # c'est donc ici, et seulement ici, que son index a un sens
        if self._append_maillon is not None:
            self._append_occupe()
        _appends_ouverts.discard(self)
        try:
            self._append_ferme()
        except BaseException:
            # l'écrivain est déjà détruit : un second passage (__del__, atexit)
            # « réussirait » à vide puis rangerait l'index dans un document
            # tronqué — désarmer avant de relever
            self._append_rompt()
            raise
        self._append_fd = None
        if self._append_a_ranger:
            self._index_apres_append()
        if hasattr(self, "fp"):
            self.fp.close()
            del self.fp
        # else :
        #    raise Exception("json file already closed")

    def __del__(self):
        # un append jamais fermé laisserait « [\n\t » : la destruction
        # termine le document (crochet, index) ; close() reste le geste sûr
        if self.__dict__.get("_append_a_ranger"):
            self._termine_append()

    def _termine_append(self, leve=False):
        # termine le json d'un append resté ouvert sans close(). Ne ferme fp
        # que si l'encodeur l'a ouvert lui-même (append vers un chemin) : un
        # fichier fourni par l'appelant reste le sien. Rien ne sort d'ici,
        # sauf, avec leve=True (append vers une autre cible), une liste qui
        # n'a pas pu s'écrire ; un index impossible reste un avertissement.
        ecrit = False
        pour = self._append_pour   # oublié si l'écriture échoue
        try:
            _appends_ouverts.discard(self)
            fp = self.__dict__.get("fp")
            if (not isinstance(self._append_pour, (str, bytes, os.PathLike))
                    and getattr(fp, "closed", False)):
                # fp fourni par l'appelant et déjà fermé par lui : son
                # descripteur a pu être repris par un autre fichier, où
                # l'écrivain écrirait la fin de la liste. Abandonner.
                self._append_desarme(ecrivain=True)
                warnings.warn("serializejson: append vers %r abandonné, fp "
                              "fermé par l'appelant avant close()"
                              % (self._append_pour,), ResourceWarning)
                return
            try:
                self._append_ferme()
            except BaseException:
                self._append_rompt()
                raise
            ecrit = True
            self._append_fd = None
            if self._append_a_ranger:
                self._index_apres_append()
            if isinstance(self._append_pour, (str, bytes, os.PathLike)):
                fp = self.__dict__.pop("fp", None)
                if fp is not None:
                    fp.close()
        except Exception as e:
            if leve and not ecrit:
                raise
            try:
                warnings.warn("serializejson: append vers %r non terminé "
                              "(%s) ; appeler close()" % (pour, e),
                              ResourceWarning)
            except Exception:
                pass

    def _append_desarme(self, ecrivain=False):
        # plus rien à terminer : ni crochet, ni index. Avec ecrivain=True, le
        # tampon C est jeté sans écrire (sj_append_reset : le descripteur
        # n'est plus le nôtre)
        if ecrivain:
            self._append_jette()
        self._append_a_ranger = False
        self._append_fd = None
        self._index_append_oublie()

    # racine des chemins composés par _get_path : « root[3] » le temps d'écrire
    # le maillon 3, None si son rang est inconnu
    _append_maillon = None  # rang du maillon en cours d'écriture, -1 inconnu
    _append_ref_relatif = False

    def _chemin_ref(self, path_id):
        # chemin d'un objet déjà écrit, connu du C ; rang du maillon inconnu :
        # il faudra recomposer, comme pour les $ref que le C écrit lui-même
        if self._append_maillon == -1:
            self.__dict__["_append_ref_relatif"] = True
        return self.json_path_from_id(path_id)

    def _append_occupe(self):
        # rappelé par le __reduce__ (ou __getstate__…) de l'objet que cet
        # encodeur est en train d'ajouter : son écrivain serait détruit sous
        # lui (plantage), ou les deux maillons mêlés dans le fichier
        raise RuntimeError("this encoder is still writing an element with"
                           " append: use another encoder")

    def _append_ecrit(self, obj, rang, **args):
        # un maillon : __call__, son rang connu des chemins composés en python
        d = self.__dict__
        d["_append_maillon"] = rang
        try:
            self.__call__(obj, **args)
        finally:
            d["_append_maillon"] = None

    # fichiers qu'un append raté a laissés illisibles : chemin réel -> chemin,
    # ou id du flux -> flux (tenu vivant, il peut ne pas être hachable)
    _append_rompus = None

    @classmethod
    def _append_clef(cls, file):
        # un même fichier sous deux noms (« ./a », lien) est le même
        chemin = cls._chemin_index(file)
        return id(file) if chemin is None else os.path.realpath(chemin)

    def _append_rompt(self):
        # la liste en cours n'a pas pu s'écrire jusqu'au bout : plus rien à y
        # terminer, et plus rien à y ajouter tant qu'elle n'est pas réécrite
        self._append_desarme()
        cible = self._append_chemin or self.__dict__.get("fp")
        if self._append_rompus is None:
            self._append_rompus = {}
        self._append_rompus[self._append_clef(cible)] = cible
        if isinstance(self._append_pour, (str, bytes, os.PathLike)):
            # ouvert par nous : gardé, il écrirait encore dans ce fichier
            # après que son nom en désigne un autre
            fp = self.__dict__.pop("fp", None)
            try:
                fp.close()
            except Exception:
                pass
        self._append_pour = None

    def _append_refuse(self, file):
        # refusé tant que son contenu n'est ni vide ni une liste : peu importe
        # qui l'a réécrit, et un dump raté ou écrit derrière les débris ne
        # suffit pas. Ce n'est relu en entier qu'après un échec
        clef = self._append_clef(file)
        if clef not in self._append_rompus:
            return
        _attend_ecritures()
        try:
            if isinstance(clef, str):
                try:
                    with open(clef, "rb") as f:
                        contenu = f.read()
                except FileNotFoundError:
                    contenu = b""
            else:
                file.seek(0)
                contenu = file.read()
            sain = not contenu or type(rapidjson.loads(
                contenu.removeprefix(b"\xef\xbb\xbf"),
                parse_mode=rapidjson.PM_COMMENTS)) is list
        except Exception:
            sain = False
        if not sain:
            raise ValueError(
                "a previous append to %r failed and left it incomplete: "
                "empty it or write it again before the next append" % (file,))
        del self._append_rompus[clef]

    def _append_repare(self, coupe, garde):
        # une exception est sortie au milieu d'un maillon : le début en est
        # déjà dans le tampon, peut-être sur le disque. On le retire et on
        # referme la liste sur les maillons d'avant. `coupe` est la fin du
        # dernier (0 : aucun), None si on ne la connaît pas : un balayage la
        # retrouve, derrière `garde` maillons (-1 : tous ceux qui sont
        # entiers). Impossible : le fichier est refusé aux appends suivants.
        d = self.__dict__
        fp = d.get("fp")
        d["_append_index_tenu"] = False
        try:
            try:
                self._append_ferme()
            finally:
                d["_append_fd"] = None
                self._index_append_oublie()
            if coupe is None:
                coupe = self._append_fin(fp, garde)
            fp.seek(coupe)
            fp.truncate()
            fp.write(b"]" if coupe and self.indent is None
                     else b"\n]" if coupe else b"[]")
            fp.flush()
        except BaseException:
            self._append_rompt()

    def _append_fin(self, fp, garde):
        # fin du dernier maillon à garder
        with _relecture(fp, self._append_chemin) as lecteur:
            combien, _dernier, fin = _bornes_maillons(lecteur, garde)
        if not combien or combien < garde:
            raise ValueError("elements lost")
        return fin

    def _append_reset(self):
        # la liste en cours d'append est abandonnée : ni tampon, ni rang, ni
        # entrées d'index en attente. Appelé à la construction, et partout où
        # l'encodeur repart de zéro (dump, clear)
        if self._append_maillon is not None:
            self._append_occupe()
        try:
            self._append_ferme()
        except BaseException:
            self._append_rompt()
            raise
        self._index_append_oublie()
        self._append_a_ranger = False
        self._append_pour = None
        self._append_rang = None
        self._append_index_tenu = False
        self._append_chemin = None
        self._append_fd = None

    def _index_apres_append(self):
        self._append_a_ranger = False
        if self.index is None:
            self._index_append_oublie()
            return
        chemin = self._append_chemin
        if chemin is None:
            self._index_append_oublie()
            # posé d'office, l'index se tait là où il n'a pas de place ;
            # demandé, il crie plutôt que de se perdre — append le passait
            # jusqu'ici sous silence
            if self._index_demande:
                raise Exception("index needs a file path, not %r"
                                % (self._append_pour,))
            return
        _attend_ecritures()
        if self._append_index_tenu:
            self._index_append_range(
                (os.path.realpath(chemin), indexation.chemin_sidecar(chemin),
                 self.index == "sidecar"),
                self.index_threshold,
                self.disk_write_mode == "blocking")
        else:
            # rien n'a été relevé en écrivant : la liste avait déjà des
            # maillons dont on ignore le nombre, ou le seuil est nul. L'index
            # se refait alors par BALAYAGE du document, et seulement s'il a
            # été demandé — un balayage à chaque append coûterait le document
            # entier par maillon ajouté
            self._index_append_oublie()
            if self._index_demande:
                indexation.construit(chemin, self.index, self.index_threshold)

    def _index_incremental(self):
        # un index tenu maillon par maillon suppose une forme connue, un seuil
        # et un fichier nommé dont les octets du json sont ceux du fichier
        return (self.index in indexation.FORMES
                and self.index_threshold > 0
                and self._append_chemin is not None)

    def clear(self, close=False):
        """
        Empty the json file (truncate to zero length) and reset the encoder.

        Useful to restart from scratch a file filled with `append()`.

        Args:
            close (optional bool):
                whether the file must be closed after clearing (False by
                default : the file stays open, ready for `append()`).
        """
        self._reset()
        self._update_serialize_parameters()
        self._append_reset()

        # un dump ou un append encore en vol écrirait après la troncature
        _attend_ecritures()
        file = self.file
        ancien = getattr(self, "fp", None)
        if isinstance(file, str):
            # le fp ouvert sur ce chemin par un append précédent est le nôtre :
            # le fermer, sinon il fuit jusqu'au ramasse-miettes [API-4]
            if ancien is not None and (
                    ancien is getattr(self, "_fp_a_nous", None)
                    or getattr(ancien, "name", None) == file):
                ancien.close()
            self.fp = self._fp_a_nous = open(file, "wb+")
        else:
            fp = file if file is not None else ancien
            if fp is None:
                raise ValueError(
                    "clear() needs a file: pass it to Encoder(file)")
            fp.seek(0)
            fp.truncate(0)
            self.fp = fp
        if close:
            self.fp.close()
            del self.fp

    # @profile
    def append(self, obj, file=None, close=False):
        """
        Append object into json file.

        The closing bracket is written with each element, over the previous
        one: between two appends the file is a complete json list, even
        if the program is killed. While an element is being written, it is
        not. For a path, writing goes on in the background after the return of
        append(): `serializejson.wait_writes()` waits for it. For a file
        object, append() returns once the element is written. Exception: into a
        file opened in append mode ("ab"), the bracket is only written by
        `close()`.

        The file can be reloaded in one call with `load()`, or element by
        element with `for element in Decoder(file)`.

        Args:
            obj: object to dump.
            file (optional str, pathlib.Path or file-like): path or file. If provided, the object will be
                dumped into this file instead of being dumped into the file passed at the Encoder
                constructor. The file must be empty or contain a json list.
            close :
                - `True` the file will be closed afterappend and reopen at the next append
                - `False` (by default) the file will be kepped open for the next append.
                Call `encoder.close()` when done: it waits for the writing,
                raises its errors and writes the index. If it is forgotten, the
                destruction of the encoder (or the end of the interpreter) does
                it on a best-effort basis, warning with ResourceWarning on
                failure.


        """
        if self._append_maillon is not None:
            self._append_occupe()
        self._applique_profil(True)
        if file is None:
            file = self.file
        elif type(file) is not str:
            file = _nom_de_fichier(file)
        # la liste se poursuit tant qu'on ajoute au MÊME fichier : c'est ce
        # qui permet de tenir le rang des maillons, donc leur index, sans
        # relire le document — changer de cible repart de zéro
        # (un chemin égal ne compte que liste ouverte : une fois refermée, le
        # fichier a pu être remplacé, son rang se redemande)
        suite = self._append_pour is file or (
            type(file) is str and self._append_a_ranger
            and file == self._append_pour
            and self._chemin_index(file) == self._append_chemin)
        if not suite and self._append_a_ranger:
            # la liste précédente se termine avant que l'écrivain ne change
            # de fichier : son crochet et ses derniers maillons y dorment
            self._termine_append(leve=True)
        reprise = self._append_fd is not None and suite
        if reprise:
            # l'écrivain C tient la liste ouverte : le maillon qui vient écrase
            # le crochet fermant. Rien à rouvrir, rien à relire, rien à
            # tronquer — c'est tout ce qui sépare cette voie du détour python
            # qu'elle remplace
            fp, fd = self.fp, self._append_fd
            coupe = None
        else:
            if self._append_rompus:
                self._append_refuse(file)
            ouvert = suite and hasattr(self, "fp")
            # l'append précédent peut encore être en vol : le fichier ne se
            # rouvre, ne se mesure et ne se tronque qu'une fois posé
            _attend_ecritures()
            fp, vide = _open_for_append(self.fp if ouvert else file,
                                        self.indent, queue=not ouvert)
            self.fp = fp
            if not ouvert and isinstance(file, (str, bytes, os.PathLike)):
                self._fp_a_nous = fp
            if not suite or vide:
                self._append_pour = file
                self._append_chemin = self._chemin_index(file) or \
                    self._chemin_index(fp)
                # le rang d'un maillon ne se devine pas dans une liste qu'on
                # n'a pas remplie soi-même : son index passera par le balayage,
                # et ses $ref n'ont pas de chemin absolu composable
                self._append_rang = 0 if vide else None
                self._append_index_tenu = vide
                self._index_append_oublie()
            fd = _descripteur(fp)
            # fin du dernier maillon, avant la virgule qu'on vient d'écrire :
            # c'est là qu'un maillon raté se retire (_append_repare)
            coupe = 0 if vide else fp.tell() - (
                1 if self.indent is None
                else 2 + len(_append_indent_unit(self.indent).encode()))
        # La comptabilité d'append s'écrit DANS le __dict__, jamais par
        # `self.x = ...` : le `__setattr__` de la classe invalide la poussée
        # amortie des paramètres globaux, qui se rejouait donc à chaque
        # maillon — os.cpu_count() compris. 7,6 µs par append au lieu de
        # 2,9 (20 000 maillons de 57 octets). Aucun de ces attributs n'est
        # lu par les greffons ni par le C : rien à pousser.
        d = self.__dict__
        d["_append_a_ranger"] = True
        _appends_ouverts.add(self)
        # chaque append est un dump indépendant : le protocole du tp_call C
        # (poussée amortie, mémo des doublons) se rejoue à chaque appel
        # le rang sert D'ABORD aux $ref : c'est lui qui donne « root[3] », la
        # racine des chemins du maillon. Il vaut donc dès qu'on connaît la
        # place, index tenu ou non — l'index, lui, a son propre témoin
        rang = -1 if self._append_rang is None else self._append_rang
        if fd is None:
            # flux dont les octets ne sont pas ceux du fichier (utf-16, gzip) :
            # l'ancienne voie, décalage d'indentation compris. Les positions
            # relevées ne seraient pas celles du fichier : pas d'index tenu
            d["_append_index_tenu"] = False
            if rang < 0:
                # pas de réécriture ici quand un $ref manque de son rang
                try:
                    rang = d["_append_rang"] = _bornes_maillons(fp)[0]
                except Exception:
                    pass   # flux qui ne se relit pas : rang inconnu
                fp.seek(0, 2)
            try:
                self._append_ecrit(obj, rang,
                                   fp=_wrap_append_indent(fp, self.indent),
                                   append=(rang, b"", b"", 0))
                _close_for_append(fp, self.indent)
            except BaseException:
                self._append_repare(coupe, rang)
                raise
        else:
            # le maillon est indenté d'un cran de plus que le document, et
            # suivi du crochet qui referme la liste — le fichier reste un json
            # valide entre deux appends
            # une fois faux, il le reste : un index à trous vaudrait moins que
            # pas d'index du tout
            d["_append_index_tenu"] = (self._append_index_tenu
                                       and self._index_incremental())
            plat = self.indent is None
            # la virgule qui sépare deux maillons : quand le fichier vient
            # d'être rouvert, `_open_for_append` l'a déjà écrite
            debut = b"" if not reprise else b"," if plat else \
                b",\n" + _append_indent_unit(self.indent).encode()
            fin = (b"]", 0) if plat else (b"\n]", 1)
            # le fichier de l'appelant se referme quand il veut, et son
            # descripteur repart à un autre fichier : tout y est posé au
            # retour, crochet compris (API-23)
            bloque = (self.disk_write_mode == "blocking"
                      or fp is not getattr(self, "_fp_a_nous", None))
            if rang < 0:
                d["_append_ref_relatif"] = False
            forks = _forks
            # _append_ecrit déplié : réemballer les arguments se paierait à
            # chaque maillon
            d["_append_maillon"] = rang
            try:
                self.__call__(
                    obj, fp=fp, chunk_size=self.chunk_size, fd=fd,
                    blocking_write=bloque,
                    index_threshold=(self.index_threshold
                                     if self._append_index_tenu else 0),
                    append=(rang, debut) + fin)
            except BaseException:
                if forks == _forks:     # l'enfant n'y touche pas [DAT-27]
                    self._append_repare(coupe, rang)
                raise
            finally:
                d["_append_maillon"] = None
            d["_append_fd"] = fd
            if rang < 0 and (self._append_ref_relatif
                             or self._ref_impossible()):
                # ce maillon porte un doublon ou un cycle, et ses « $ref » ont
                # été composés sans savoir où il tombe dans la liste : ils
                # désignent le maillon, quand la relecture les cherche depuis
                # la racine du document. On le retire, on compte enfin les
                # maillons déjà là — un balayage du fichier, qui ne se paie que
                # dans ce cas et une seule fois — et on le réécrit à son rang.
                garde = -1
                try:
                    self._append_ferme()
                    self._append_fd = None
                    # le maillon fautif est compté lui aussi : son rang est le
                    # nombre de maillons moins un
                    combien, depart, _fin = _bornes_maillons(fp)
                    garde = d["_append_rang"] = combien - 1
                    fp.truncate(depart)
                    fp.seek(depart)
                    self._append_ecrit(
                        obj, garde, fp=fp, chunk_size=self.chunk_size, fd=fd,
                        blocking_write=bloque,
                        index_threshold=0, append=(garde, b"") + fin)
                except BaseException:
                    self._append_repare(coupe, garde)
                    raise
                d["_append_fd"] = fd
        if self._append_rang is not None:
            d["_append_rang"] = self._append_rang + 1
        if close:
            self.close()

    def get_dumped_classes(self):
        """
        Return the all dumped classes.
        In order to reuse them as `authorize_classes` argument when loading with a ``serializejson.Decoder``.
        """
        return self.dumped_classes

    # @profile
    @staticmethod
    def _echappe_chemin_ref(path):
        # échappement JSON d'un chemin $ref composé en RawString : une clé de
        # dict peut contenir guillemets, antislashs ou contrôles — insérée
        # brute, elle rendait le document invalide (même règle que le C)
        if '"' not in path and "\\" not in path and path.isprintable():
            return path
        morceaux = []
        for ch in path:
            if ch == '"':
                morceaux.append('\\"')
            elif ch == "\\":
                morceaux.append("\\\\")
            elif ch == "\t":
                morceaux.append("\\t")
            elif ch == "\n":
                morceaux.append("\\n")
            elif ch == "\r":
                morceaux.append("\\r")
            elif ch < " ":
                morceaux.append("\\u%04x" % ord(ch))
            else:
                morceaux.append(ch)
        return "".join(morceaux)

    def default(self, inst):
        # Equivalent au calback "default" qu'on peut passer à dump ou dumps
        id_ = id(inst)
        if id_ in self._already_serialized:
            if not isinstance(inst, Enum):
                # identifiant de chemin enregistré à la première écriture, la
                # chaîne n'est construite que maintenant, pour les vrais $ref ;
                # _get_path (remontée gc.get_referrers) reste en secours pour
                # les encodages qui ne passent pas par le traqueur C++
                path_id = self._already_serialized[id_]
                if path_id is None:
                    path = self._get_path(
                        inst, already_explored=set([id(locals())])
                    )
                else:
                    path = self._chemin_ref(path_id)
                if path is not None:
                    return rapidjson.RawString(
                        f'{{"$ref": "{self._echappe_chemin_ref(path)}"}}')
        else:
            self._already_serialized[id_] = self.json_path_id()
            self._already_serialized_keep_alive.append(inst)
        type_inst = type(inst)
        if self.numpy_types_to_python_types and type_inst in _numpy_types:
            return _numpy_dtypes_to_python_types[type_inst](inst)
        if use_numpy and type_inst is ndarray and self.numpy_array_to_list:
            if self._dump_one_line or not self.single_line_list_numbers:
                return (
                    inst.tolist()
                )  # A REVOIR : pas génial... va tester si nombres tous du meme type et ne pas pas utiliser rapidjson.NM_NATIVE?
            if inst.ndim in (1, 2) and inst.dtype.char in _array_rows_dtype_chars:
                # écrit directement depuis le buffer, entièrement côté C++ :
                # ni tolist(), ni aucun aller-retour Python par élément
                return rapidjson.ArrayRows(numpy.ascontiguousarray(inst))
            if inst.dtype in _numpy_float_dtypes:
                number_mode = self.number_mode
            else:
                number_mode = rapidjson.NM_NATIVE  # permet décceler pas mal
            # repli (float16, ndim > 2...) : sous-arbres compacts via SingleLine
            if inst.ndim == 1:
                return rapidjson.SingleLine(inst.tolist(), number_mode)
            return [rapidjson.SingleLine(elt.tolist(), number_mode) for elt in inst]
        if type_inst is tuple:
            # isinstance(inst,tuple) attrape les struct_time # je l'ai mis là plutot que dans tuple_from_instance car très spécifique à json et les tuples n'ont pas de réduce contrairement à set , qui lui est pour l'instant traité dans dict_from_instance -> tuple_from_instance
            self.dumped_classes.add(tuple)
            dic = {"__class__": "tuple", "__new__": list(inst)}
        elif type_inst is Reference:
            # cible objet : mémo Python ; cible dict/liste : mémo C++ ;
            # remontée gc en dernier secours
            path_id = self._already_serialized.get(id(inst.obj))
            if path_id is None:
                path_id = self.json_path_id_of(inst.obj)
            if path_id is None:
                path = self._get_path(
                    inst.obj, already_explored=set([id(inst.__dict__)])
                )
            else:
                path = self._chemin_ref(path_id)
            if path is None:
                raise _reference_hors_document(inst)
            return rapidjson.RawString(
                '{"$ref": "%s%s"}'
                % (self._echappe_chemin_ref(path), inst.sup_str))
        else:
            dic = self._dict_from_instance(
                inst
            )  # 8.6 % (correspond au temps pour conversion en b64) du temps sur obj = bytes(numpy.arange(2**20,dtype=numpy.float64).data)

        # plus d'emballage SingleLine ici (retiré le 06/08/2026) : la mise en
        # ligne des listes __init__/__new__ d'une enveloppe est une règle du
        # WRITER (single_line_init/new appliqués par la branche dict du C aux
        # dicts d'état, mêmes octets) — SingleLine ne sert plus qu'aux
        # sous-arbres qui portent un number_mode propre (repli numpy).
        # Les listes homogènes de nombres sont quant à elles mises sur une
        # ligne par le C++ lui-même (single_line_numbers), où qu'elles soient
        # self._already_serialized_id_dic_to_obj_dic[id(dic)] = (
        # inst,
        #    dic,
        # )  # important de metre dic avec sinon il va être detruit et son identifiant va être réutilisé.
        # if self.add_id:
        #    dic["_id"] = id_
        return dic
        # raise TypeError('%r is not JSON serializable' % inst)

    # Les doublons et cycles de dicts/listes sont gérés par le mémo C++ du
    # rapidjson du dépôt (memo_refs=True) : plus aucun aller-retour Python par
    # conteneur. Les hooks default_dict/default_list de l'Encoder C++ restent
    # disponibles pour d'autres usages.

    def class_plan(self, class_):
        # Chemin rapide par classe, consulté par le C++ UNE fois par classe et
        # par dump : None -> chemin Python complet (default/reduce) ; sinon
        # (nom_de_classe, filtrer_underscores) -> les objets de cette classe
        # sont écrits entièrement en C++ ({"__class__": nom, attributs du
        # __dict__ triés}, mémo des doublons et rigueur du __dict__ partagé
        # compris). Les conditions reproduisent exactement le chemin Python
        # par défaut : au moindre doute, None.
        try:
            if self.strict_pickle or self.remove_default_values:
                return None
            if not isinstance(class_, type):
                return None
            # recette __serializejson__ : la méthode est appelée par objet
            # (seul Python restant), l'emballage s'écrit en C. Mêmes
            # exclusions que tuple_from_instance : le registre plugins
            # (serializejson_) prime sur la méthode — classes du registre en
            # voie Python pour l'instant ; Enum a son traitement dans
            # default() ; les noms remove_add_braces ont un déballage à part
            registry_fn = serializejson_.get(class_)
            if registry_fn is not None:
                # le registre plugins PRIME sur la méthode (ordre de
                # tuple_from_instance). Seul array.array est mis en recette :
                # les autres entrées (datetime.datetime, ndarray, scalaires
                # et dtype numpy) ont une branche C dédiée ou un traitement
                # default() en amont que la recette court-circuiterait
                if class_.__module__ == "array" and class_.__name__ == "array":
                    # tuple[0] des plugins est la CLASSE : le nom émis est
                    # précalculé ici, le C l'utilise quand tuple[0] n'est
                    # pas une chaîne
                    return (None, registry_fn,
                            bool(self.numpy_array_to_list), "array.array")
                return None
            # recette builtins à forme chaîne : type / function / module —
            # leur fonction du tableau builtins rend déjà (nom_str, args,
            # état), exactement la forme que la branche recette C émet.
            # bytes et bytearray aussi depuis le 05/08 au soir : leurs formes
            # (chaîne ascii seule, ou [charge, étiquette]) sont écrites par
            # la recette C à l'identique du chemin Python — seul Python
            # restant : l'appel du plugin par objet
            builtin_fn = serializejson_builtins.get(class_)
            if builtin_fn is not None:
                if class_ is type:
                    # marqueur "type" : le C mémoïse classe -> nom au premier
                    # passage recette, puis écrit l'enveloppe sans python
                    return (None, builtin_fn,
                            bool(self.numpy_array_to_list), "type")
                if class_ in (types.FunctionType, bytes, bytearray):
                    return (None, builtin_fn, bool(self.numpy_array_to_list))
                return None
            # set / frozenset : recette privée « éléments à plat » — la
            # branche recette C écrit alors {"__class__": "set",
            # "__init__": [éléments]}, la même forme que le chemin Python
            # (reduce puis déballage remove_add_braces)
            if class_ is set:
                # 4e élément "set"/"frozenset" : le C compose lui-même le
                # tuple recette (nom, list(obj), None) sans appel python
                return (None, _recette_set, bool(self.numpy_array_to_list),
                        "set")
            if class_ is frozenset:
                return (None, _recette_frozenset,
                        bool(self.numpy_array_to_list), "frozenset")
            method = getattr(class_, "__serializejson__", None)
            if method is not None:
                if (
                    issubclass(class_, Enum)
                    or class_str_from_class(class_) in remove_add_braces
                ):
                    return None
                return (None, method, bool(self.numpy_array_to_list))
            # recette __getstate__ : pour une classe au __getstate__
            # UTILISATEUR et au reduce hérité d'object, l'état vient de la
            # méthode (appelée par objet) et l'enveloppe s'écrit en C —
            # ni getters/properties ni tri/filtre ne s'appliquent (le chemin
            # Python les réserve aux classes SANS __getstate__). Le plan à
            # 5 éléments porte le nom émis et la présence d'un __setstate__
            # (état tuple et clés non-str en dépendent)
            if (
                class_has_user_getstate(class_)
                and class_.__reduce_ex__ is object.__reduce_ex__
                and class_.__reduce__ is object.__reduce__
                and class_ not in dispatch_table
                and not hasattr(class_, "__getnewargs__")
                and not hasattr(class_, "__getnewargs_ex__")
                and not issubclass(class_, (list, tuple, dict, set, frozenset))
                and not issubclass(class_, Enum)
                and self.protocol >= 2
            ):
                return (
                    None,
                    class_.__getstate__,
                    bool(self.numpy_array_to_list),
                    class_str_from_class(class_),
                    hasattr(class_, "__setstate__"),
                )
            # collections deque/Counter/OrderedDict/defaultdict (classes
            # EXACTES) : recette C dédiée — l'enveloppe {__class__,
            # __init__[, __items__]} est composée entièrement en C, miroir
            # du reduce à listitems/dictitems que la recette générale ne
            # porte pas (plan (nom_de_classe, entier) — un bool n'est jamais
            # un entier exact, pas de collision avec le plan attributs).
            # deque à maxlen : repli voie python décidé par objet, côté C
            if class_ in _collections_natives and class_ not in dispatch_table:
                return (class_str_from_class(class_),
                        _collections_natives[class_])
            # recette __reduce__ réimplémenté : un adaptateur minuscule
            # appelle obj.__reduce_ex__(protocole) et reforme le tuple pour
            # la branche recette C (classe, args, état). Formes hors recette
            # (callable autre que la classe, listitems/dictitems) : None,
            # que le C traduit en repli voie Python. Enum est exclu (son
            # traitement des doublons dans default() est particulier)
            if (
                (
                    class_.__reduce_ex__ is not object.__reduce_ex__
                    or class_.__reduce__ is not object.__reduce__
                )
                and class_ not in dispatch_table
                and class_ not in serializejson_builtins
                and not issubclass(class_, Enum)
                and class_str_from_class(class_) not in remove_add_braces
                and self.protocol >= 2
            ):

                def _reduce_recipe(obj, _protocol=self.protocol):
                    reduced = obj.__reduce_ex__(_protocol)
                    if (
                        not isinstance(reduced, tuple)
                        or len(reduced) < 2
                        or reduced[0] is not obj.__class__
                        or (len(reduced) > 3 and reduced[3] is not None)
                        or (len(reduced) > 4 and reduced[4] is not None)
                    ):
                        return None
                    return (
                        obj.__class__,
                        reduced[1],
                        reduced[2] if len(reduced) > 2 else None,
                    )

                return (
                    None,
                    _reduce_recipe,
                    bool(self.numpy_array_to_list),
                    class_str_from_class(class_),
                )
            # recette __getnewargs__/__getnewargs_ex__ (reduce hérité
            # d'object) : l'adaptateur rend le 6-uplet de tuple_from_instance
            # tel quel — la décomposition (forme __newobj__, état trié/filtré,
            # getters/properties) reste celle de la voie Python, seule
            # l'ÉMISSION passe en C (mêmes règles que _default_one_line)
            if (
                (
                    hasattr(class_, "__getnewargs__")
                    or hasattr(class_, "__getnewargs_ex__")
                )
                and class_.__reduce_ex__ is object.__reduce_ex__
                and class_.__reduce__ is object.__reduce__
                and class_ not in dispatch_table
                and not issubclass(class_, Enum)
                and class_str_from_class(class_) not in remove_add_braces
                and self.protocol >= 2
            ):

                def _getnewargs_recipe(obj, _protocol=self.protocol):
                    return tuple_from_instance(obj, _protocol)

                return (
                    None,
                    _getnewargs_recipe,
                    bool(self.numpy_array_to_list),
                    class_str_from_class(class_),
                )
            if not (class_.__flags__ & _TPFLAGS_HEAPTYPE):
                # types natifs (tuple, dict, bytes...) : chemins dédiés
                return None
            if (
                class_ in serializejson_builtins
                or class_ in serializejson_
                or class_ in dispatch_table
                or class_ is Reference
                or class_ is dotdict
                or class_ is _ObjetEnDotdict
                or hasattr(class_, "__serializejson__")
                or class_.__reduce_ex__ is not object.__reduce_ex__
                or class_.__reduce__ is not object.__reduce__
                or class_has_user_getstate(class_)
                or hasattr(class_, "__getnewargs__")
                or hasattr(class_, "__getnewargs_ex__")
                # dérivée de dict ou de list : ses éléments ("__items__") ne
                # sont pas des attributs, que ce plan écrit seuls [DAT-31]
                or issubclass(class_, (dict, list))
            ):
                return None
            slots_names = None
            if hasattr(class_, "__slots__"):
                if class_.__dictoffset__ != 0:
                    # __slots__ ET __dict__ (parent sans slots, ou "__dict__"
                    # dans les slots) : fusion d'états, voie Python
                    return None
                # mêmes noms que le __getstate__ par défaut (héritage et name
                # mangling compris), triés une fois pour toutes : le C écrit
                # dans cet ordre. Un slot au nom porteur de l'enveloppe
                # (improbable mais légal pour __init__ etc.) : voie Python
                slots_names = tuple(sorted(copyreg._slotnames(class_)))
                if any(name in _reserved_state_keys for name in slots_names):
                    return None
            # getters/properties : gating PAR CLASSE, mêmes résolutions que la
            # voie Python (tools.reduce) — le plan ne tombe que si CETTE classe
            # a réellement des getters/properties effectifs, au lieu de couper
            # le chemin C pour toutes les classes dès que le drapeau global est
            # posé
            _getters = self.getters
            if _getters is True:
                _getters = _getters_registry.get(class_, True)
            elif type(_getters) is dict:
                _getters = _getters.get(class_, False)
            _properties = self.properties
            if _properties is True:
                _properties = _properties_registry.get(class_, True)
            elif type(_properties) is dict:
                _properties = _properties.get(class_, False)
            if _getters is True or _properties is True:
                (
                    _,
                    class_properties,
                    class_getters,
                    _,
                ) = slots_properties_getters_setters_from_class(class_)
                if _getters is True:
                    _getters = class_getters
                if _properties is True:
                    _properties = class_properties
            if _getters or _properties:
                return None
            attributes_filter = self.attributes_filter
            if type(attributes_filter) is set:
                attributes_filter = class_ in attributes_filter
            class_str = class_str_from_class(class_)
            self.dumped_classes.add(class_str)
            return (class_str, bool(attributes_filter), slots_names)
        except Exception:
            return None

    # @profile
    def _default_one_line(self, inst):
        type_inst = type(inst)
        if self.numpy_types_to_python_types and type_inst in _numpy_types:
            return _numpy_dtypes_to_python_types[type_inst](inst)
        if type_inst is tuple:
            # isinstance(inst,tuple) attrape les struct_time # je l'ai mis là plutot que dans tuple_from_instance car très spécifique à json et les tuples n'ont pas de réduce contrairement à set , qui lui est pour l'instant traité dans dict_from_instance -> tuple_from_instance
            self.dumped_classes.add(tuple)
            return {"__class__": "tuple", "__new__": list(inst)}
        if type_inst is Reference:
            path = self._get_path(
                inst.obj, already_explored=set([id(inst.__dict__)]))
            if path is None:
                raise _reference_hors_document(inst)
            return {"$ref": path + inst.sup_str}
        if use_numpy and type_inst is ndarray and self.numpy_array_to_list:
            return inst.tolist()
        return self._dict_from_instance(inst)

    def _dict_from_instance(self, inst):

        if type(inst) is dict:  # dictionnary with non string key
            # nom court depuis le 04/08/2026 (décision de format) ; les
            # fichiers portant l'ancien nom "dict_non_str_keys" restent lus
            d = {"__class__": "dict"}
            init_dict = d
            for key, value in inst.items():
                # if type(key) is tuple :
                #    key = list(key)
                new_key = None
                type_key = type(key)
                if type_key is int:
                    # pas mis les float pour garder -inf et inf (nan ca déconne dans les dictionnaires)
                    new_key = str(key)
                elif type_key is str:
                    if key in ("__class__", "$ref"):
                        # clés réservées du format : toujours échappées —
                        # nue, la clé utilisateur écraserait l'étiquette de
                        # l'enveloppe ou serait relue comme objet/référence
                        init_dict[f"'{key}'"] = value
                        continue
                    # une clé str s'échappe si elle serait RELUE comme autre
                    # chose (json valide, ou forme quotée) — décidé par un
                    # préfiltre exact sur le premier caractère, la sonde
                    # rapidjson.loads (1,2 µs) ne restant que pour les rares
                    # clés commençant par [, { ou " (mesuré : la sonde par
                    # clé pesait un tiers du temps d'écriture de ces dicts)
                    premier = key[0] if key else ""
                    if premier == "'":
                        requote = key.endswith("'")
                    elif premier == "b":
                        requote = key.endswith("'") and (
                            key.startswith("b'") or key.startswith("b64'"))
                    elif premier in "-0123456789":
                        requote = (_cle_nombre_json.match(key) is not None
                                   or key == "-Infinity")
                    elif premier in "tfnNI":
                        requote = key in ("true", "false", "null", "NaN",
                                          "Infinity")
                    elif premier in '[{"':
                        try:
                            rapidjson.loads(key)
                        except Exception:
                            requote = False
                        else:
                            requote = True
                    else:
                        requote = False
                    new_key = f"'{key}'" if requote else key
                elif type_key is bytes:
                    try:
                        new_key = f"b'{key.decode('ascii_printables')}'"
                    except Exception:  # pas KeyboardInterrupt [API-9]
                        new_key = f"b64'{b64encode(key).decode('ascii')}'"
                if new_key is None:
                    # par la classe : l'instance porte _cle_json = None quand
                    # l'écriture native est désactivée (sort_keys...)
                    new_key = Encoder._cle_json(self, key)
                init_dict[new_key] = value
            return d
        # if type(inst) is OrderedDict :
        #    if not self.sort_keys :  # on a besoin d'avoir accès à self.sort_keys et specifique à serializejson
        #        return {
        #                "__class__" : "collections.OrderedDict",
        #                "__items__" : dict(inst)
        #                }
        #    else :
        #        return {
        #                "__class__" : "collections.OrderedDict",
        #                "__items__" : list(inst.items())
        #                }
        if type(inst) is dotdict:
            inst = dict(inst)
            if "__class__" in inst or "$ref" in inst:
                # clés réservées : échappées comme dans un dict (DAT-16)
                return Encoder._dict_from_instance(self, inst)
            return inst
        if type(inst) is _ObjetEnDotdict:
            # la clé __class__ y est l'étiquette de l'objet, pas une donnée
            return dict(inst)
        class_, initArgs, state, listitems, dictitems, newArgs = tuple_from_instance(
            inst, self.protocol
        )
        if type(class_) is not str:
            class_ = class_str_from_class(class_)
        self.dumped_classes.add(class_)
        dictionnaire = {"__class__": class_}
        for args, method in ((newArgs, "__new__"), (initArgs, "__init__")):
            if args is not None:
                if type(args) is dict:
                    dictionnaire[method] = args
                else:
                    if class_ in remove_add_braces:
                        if args:
                            dictionnaire[method] = args[0]
                        else:
                            dictionnaire[method] = []
                    elif len(args) == 1:
                        type_first = type(args[0])
                        if (
                            type_first not in (tuple, list)
                            and not (
                                self.numpy_array_to_list and type_first is numpy.ndarray
                            )
                            # déballé, un dict passerait pour des arguments
                            # nommés [DAT-39]
                            and type_first is not dict
                        ):
                            dictionnaire[method] = args[0]
                        else:
                            dictionnaire[method] = list(args)  # args is a tuple
                    else:
                        dictionnaire[method] = list(args)  # args is a tuple
        if listitems:
            dictionnaire["__items__"] = listitems
        elif dictitems:
            dictionnaire["__items__"] = dictitems
        if state:
            if (
                (type(state) is not dict)
                or (
                    hasattr(type(inst), "__setstate__")
                    and not all_keys_are_str(state)
                )
                or _state_has_reserved_key(state)
            ):
                dictionnaire["__state__"] = state
            else:
                if state is getattr(inst, "__dict__", None):
                    # rigueur des doublons : ce state est le VRAI __dict__ de
                    # l'objet. S'il a déjà été écrit ailleurs (directement, ou
                    # aplati dans un objet qui le partage), on le référence au
                    # lieu de l'aplatir une seconde fois — et au chargement
                    # l'assignation restaure le partage physique (ce que même
                    # pickle ne préserve pas). Sinon on l'enregistre sous
                    # "<chemin de l'objet>.__dict__" pour la suite du dump.
                    path_id = self.json_path_id_of(state)
                    if path_id is not None:
                        dictionnaire["__dict__"] = rapidjson.RawString(
                            '{"$ref": "%s"}' % self._echappe_chemin_ref(
                                self.json_path_from_id(path_id))
                        )
                        return dictionnaire
                    self.memo_state_dict(state)
                elif (_getrefcount(state) > _REFS_ETAT_SEUL
                        and hasattr(type(inst), "__setstate__")):
                    # [DAT-46] tenu ailleurs et déjà écrit : renvoi
                    path_id = self._memo_etat(state)
                    if path_id is not None:
                        dictionnaire["__state__"] = rapidjson.RawString(
                            '{"$ref": "%s"}' % self._echappe_chemin_ref(
                                self.json_path_from_id(path_id))
                        )
                        return dictionnaire
                dictionnaire.update(state)
        return dictionnaire

    # (pas de __call__ Python : le tp_call C de rapidjson.Encoder exécute
    # tout le protocole — poussée amortie via _update_serialize_parameters
    # sur défaut de garde, équivalents C de _reset/_clean, return_bytes par
    # appel, chunk_size implicite pour les flux)

    # attributs volatils re-posés à chaque dump : ils ne participent pas aux
    # paramètres globaux, leur écriture ne doit pas invalider la poussée
    _volatile_attrs = frozenset(("dumped_classes", "_already_serialized",
                                 "_already_serialized_keep_alive", "_root"))

    def __setattr__(self, name, value):
        # invalide la poussée amortie des paramètres : le prochain appel les
        # rebâtira (voir _update_serialize_parameters)
        super().__setattr__(name, value)
        if name not in Encoder._volatile_attrs:
            self.__dict__.pop("_params_pousses", None)

    # ni paramètres ni état à publier aux greffons
    _non_pousses = _volatile_attrs | frozenset(("_cle_json",
                                                "_params_pousses"))

    def _update_serialize_parameters(self):
        # FIL-4 : bâtit `_params_pousses`, le dict des paramètres que lisent
        # les greffons et tools.py par serialize_parameters. Le C le pose
        # pour le fil appelant le temps de l'appel (et le nombre de threads
        # blosc qu'il porte), puis restaure ceux de l'appel englobant : deux
        # fils, ou un dump imbriqué dans un __reduce__, ne lisent plus les
        # paramètres l'un de l'autre. Bâti une fois par instance, effacé par
        # __setattr__ : passer d'un encodeur à l'autre ne coûte plus rien
        # (mesuré, avant : 2,2 µs sur les 3,3 µs d'un dump minuscule, à
        # chaque changement d'encodeur)
        if "_params_pousses" in self.__dict__:
            return
        # résolution des valeurs symboliques :
        #   "cpus"       -> autant de threads que de coeurs, sans garantie
        #                    d'octets stables hors fork ;
        #   "determinist" (défaut) -> multithread UNIQUEMENT quand une voie
        #                    déterministe existe : le fork libblosc2 livré
        #                    (multithread interne à octets stables), sinon 1.
        #                    blosc v1 reste à 1 (son multithread ne garantit
        #                    pas les octets).
        threads = self.bytes_compression_threads
        if threads == "cpus":
            resolved = os.cpu_count() or 1
        elif threads == "determinist":
            resolved = min(8, os.cpu_count() or 1) if use_blosc2_fork else 1
        else:
            resolved = threads
        if use_blosc2_cpp:
            rapidjson.blosc_set_nthreads(resolved)
        # écriture native C des petits bytes/bytearray : le C écrit lui-même
        # l'enveloppe (mêmes octets que la recette) STRICTEMENT sous ce
        # seuil ; 0 dès que l'utilisateur a remplacé un greffon bytes — le C
        # ne court-circuite jamais un greffon. Sans compression, le greffon
        # n'écrirait que de l'ascii ou du b64 : toute taille passe en natif
        recette_bytes = serializejson_builtins.get(bytes)
        recette_bytearray = serializejson_builtins.get(bytearray)
        if (getattr(recette_bytes, "__name__", "") == "serializejson_bytes"
                and getattr(recette_bytearray, "__name__", "")
                == "serializejson_bytearray"):
            self.__dict__["_bytes_natif_seuil"] = (
                self._seuil_bytes if self.bytes_compression else JAMAIS)
        else:
            self.__dict__["_bytes_natif_seuil"] = 0
        # écriture native C des dicts à clés non-str : le C compose lui-même
        # l'enveloppe {"__class__": "dict", ...} et ne rappelle python que
        # pour les clés exotiques (tuple, frozenset, float non fini...), via
        # _cle_json. Désactivé si sort_keys (l'enveloppe python passe alors
        # par le tri du writer) ou si une sous-classe a redéfini une des
        # recettes que le C court-circuiterait
        cls = type(self)
        if (not self.sort_keys
                and cls.default is Encoder.default
                and cls._dict_from_instance is Encoder._dict_from_instance
                and cls._default_one_line is Encoder._default_one_line
                and "default" not in self.__dict__
                and "_dict_from_instance" not in self.__dict__
                and "_default_one_line" not in self.__dict__):
            # par la classe : l'instance peut porter le None ci-dessous
            self.__dict__["_cle_json"] = cls._cle_json.__get__(self)
        else:
            self.__dict__["_cle_json"] = None
        # la méthode liée _cle_json ferait un cycle (seul le C la lit, sur
        # l'encodeur lui-même) ; les attributs volatils (dont l'objet en
        # cours, _root) ne sont pas des paramètres
        non_pousses = Encoder._non_pousses
        # copie en UNE opération C : itérer self.__dict__ en Python pendant
        # qu'un autre fil partageant l'encodeur y ajoute une clé lèverait
        # « dictionary changed size during iteration »
        params = self.__dict__.copy()
        for nom in non_pousses:
            params.pop(nom, None)
        params.update(self.plugins_parameters)
        # les plugins lisent les valeurs RÉSOLUES (ni le "determinist"
        # symbolique, ni le seuil par espèce, ne doivent leur parvenir) ; le
        # C relit bytes_compression_threads pour le fil à chaque appel
        # int EXACT : le C ne relit qu'un int (numpy.int64, IntEnum, True
        # n'étaient honorés qu'au premier appel) ; toute autre valeur (None,
        # chaîne inconnue sans libblosc2) reste tolérée, ignorée par le C
        params["bytes_compression_threads"] = (
            int(resolved) if isinstance(resolved, numbers.Integral)
            else resolved)
        params["bytes_size_compression_threshold"] = self._seuil_bytes
        params["numpy_size_compression_threshold"] = self._seuil_numpy
        self.__dict__["_params_pousses"] = params

    def _cle_json(self, key):
        # encodage d'une clé de dict non portée par le C (tuple, frozenset,
        # float non fini, objet...), partagé avec le repli python de
        # _dict_from_instance : tuple aplati en liste, puis dumps une-ligne
        if type(key) is tuple:
            key = list(key)
        return rapidjson.dumps(
            key,
            default=self._default_one_line,
            ensure_ascii=self.ensure_ascii,
            sort_keys=self.sort_keys,
            bytes_mode=self.bytes_mode,
            number_mode=rapidjson.NM_NATIVE,
            iterable_mode=rapidjson.IM_ONLY_LISTS,
        )

    def _reset(self):
        self.dumped_classes = set()
        # mémo des objets déjà écrits : id -> chemin json enregistré à la
        # première écriture (json_path() du traqueur C++), ou None si inconnu
        self._already_serialized = dict()
        # référence forte sur ce qui est mémorisé, le temps du dump : sinon un
        # objet temporaire détruit peut laisser son id être réutilisé et faire
        # croire à un doublon (même rôle que le memo de pickle)
        self._already_serialized_keep_alive = []
        # self._already_serialized_id_dic_to_obj_dic = dict()

    # @profile
    # ,list_deep = 10):
    def _searchSerializedParent(self, obj, already_explored=set(), attribut=None):
        root = self._root
        if obj is root:
            rang = self._append_maillon
            racine = "root" if rang is None else \
                None if rang < 0 else "root[%d]" % rang
            if racine is None:
                # maillon de rang inconnu : même repli que les $ref du C
                self.__dict__["_append_ref_relatif"] = True
                racine = "root"
            return [([racine], False)]
        id_obj = id(obj)
        if id_obj in already_explored:
            return []
        already_explored = already_explored.copy()
        already_explored.add(id_obj)
        already_explored.add(id(locals()))
        pathElements = list()
        refs = gc.get_referrers(obj)
        already_explored.add(id(refs))
        # potential_parents = [parent_test for parent_test in gc.get_referrers(obj)if ((id(parent_test) not in already_explored) and isinstance(parent_test,(dict,list)))  ]
        # print(len(potential_parents))
        for parent_test in refs:
            id_parent_test = id(parent_test)
            if id_parent_test not in already_explored:
                type_parent_test = type(parent_test)
                if type_parent_test is dict:
                    if self.sort_keys:
                        parent_test_keys = sorted(parent_test)
                    else:
                        parent_test_keys = parent_test.keys()
                    for key in parent_test_keys:  # sorted(parent_test):
                        value = parent_test[key]
                        if value is obj:

                            for elt, is_attribut in self._searchSerializedParent(
                                parent_test, already_explored, attribut=obj
                            ):
                                if is_attribut:
                                    pathElements.append((elt, False))
                                else:
                                    pathElements.append((elt + [f"['{_chemin_cle(key)}']"], False))

                            break
                elif (
                    type_parent_test is list
                    and not type(parent_test[-1]) is list_iterator
                ):
                    for key, value in enumerate(parent_test):
                        if value is obj:
                            for elt, _ in self._searchSerializedParent(
                                parent_test, already_explored
                            ):
                                pathElements.append((elt + ["[%d]" % key], False))
                            break
                elif id_parent_test in self._already_serialized:

                    if hasattr(parent_test, "__dict__"):
                        dic = self._dict_from_instance(parent_test)
                        for i, (key, value) in enumerate(dic.items()):
                            if value is attribut:
                                for elt, _ in self._searchSerializedParent(
                                    parent_test, already_explored
                                ):
                                    pathElements.append((elt + [".", (i), key], True))
                                    break
                    if hasattr(parent_test, "__slots__"):
                        dic = self._dict_from_instance(parent_test)
                        for i, (key, value) in enumerate(dic.items()):
                            if value is obj:
                                for elt, _ in self._searchSerializedParent(
                                    parent_test, already_explored
                                ):
                                    pathElements.append((elt + [".", (i), key], True))
                                    break

        return pathElements

    def _get_path(self, obj, already_explored=set()):
        already_explored.add(id(locals()))
        pathElements = self._searchSerializedParent(
            obj, already_explored=already_explored
        )
        if not pathElements:
            return None
            # return f'impossible to find a path from root object for {obj}'
            # raise Exception("impossible to find a path from root object for %s" % obj)
            # print("!",pathElements)
            # return pathElements[0][0]

        return "".join([e for e in sorted(pathElements)[0][0] if isinstance(e, str)])


class Decoder(rapidjson.Decoder):
    """
    Decoder for loading objects serialized in json files or strings.

    Args:
        file (str, pathlib.Path or file-like):
            the json path or file-like object.
            When specified, the decoder will read json from this file
            if you don't pricise file to`load()` method later.

        authorized_classes (set/list/tuple):
            Define the classes that serializejson is authorized to recreate from
            the `__class__` keywords in json, in addition to default authorized classes
            and classes autorized by plugins.

            default authorize classes are :
            array.array,bytearray,bytes,range,set,slice,time.struct_time,tuple,
            type,frozenset,collections.Counter,collections.OrderedDict,
            collections.defaultdict,collections.deque,complex,datetime.date,
            datetime.datetime,datetime.time,datetime.timedelta,decimal.Decimal,
            numpy.array,numpy.bool_,numpy.dtype,numpy.float16,numpy.float32,
            numpy.float64,numpy.frombuffer,numpy.int16,numpy.int32,numpy.int64,
            numpy.int8,numpy.ndarray,numpy.uint16,numpy.uint32,numpy.uint64,
            numpy.uint8,numpyB64.

            authorized_classes must be a set/list/tuple of classes or strings
            corresponding to the qualified names of classes (`module.class_name`).
            If the loading json contain an unauthorized  `__class__`,
            serializejson will raise a TypeError exception.

            .. warning::

                Do not load serializejson files from untrusted / unauthenticated
                sources without carefully set the `authorized_classes` parameter.
                Never authorize "eval", "exec", "apply" or other functions or
                classes which could allow execution of malicious code
                with for example :
                ``{"__class__":"eval","__init__":"do_bad_things()"}``

        unauthorized_classes_as_dict (False by default)
            Controls whether unauthorized classes should be decoded as dict
            without raising a TypeError (or as dotdict if dotdict parameter is True,
            see the "dotdict" parameter for further explanation).

        recognized_classes (set/list/tuple):
            Classes (string with qualified names or classes) that
            serializejson will try to recognize from keys names.
            A classe will be recognized if keys names of a json dictionnary is
            a superset of the classe's default attributs names.
            Classe's default attributs name are slots and attributs names in __dict__ not starting with "_"
            after initialisation (serializejson will create an instance of each class passed in recognized_classes in order to determine
            this attributs)
            The instance will be instancied with new (with no argement), and __init__ will not be called .
            If you want execute some initialization code, you must add  a
            __setstate__() methode to your object or setter/properties with setters/properties Encoder's parameters
            activated.


        updatables_classes (set/list/tuple):
            Classes (string with qualified names or classes) that
            serializejson will try to update if already in the provided object `obj` when calling `load` or `loads`.
            Objects will be recreated for other classes.


        properties (bool, None, set/list/tuple, dict ):
            Controls whether `load` will call properties's setters instead of
            put them in self.__dict__ when the object as no `__setstate__` method
            and properties are merged with attributes in the state dictionnary
            when dumping (merged if strict_pickle is False) .
            - False: call properties setters for none classes (as pickle)
            - True : (default) call properties setters for all classes
            - None : call only properties setters defined in serializejson.properties dict (added by plugins or manualy before decoder call)
            (see documentation section: ref:`"Add plugins to serializejson"<add-plugins-label>`. )
            - set/list/tuple : call all properties setters for classes in this set/list/tuple, in addition to properties defined in serializejson.properties dict
            [class1, class2,..] (not secure if unstruted json, use it only for debuging)
            - dict : call properties setters defined in dict, in addition to properties defined in serializejson.properties dict
            {class1 : ["propertie1","propertie1"], class2: True}


            .. warning::
                **The properties's setters are called in the json order !**
                - in alphabetic order  if `sort_keys = True` or if the object has not __getstate__ method.
                - in the order returned by the __getstate__ method  if `sort_keys = False`
                - Be carefull if you rename an attribute because properties setters calls order can change.
                - If `properties = True` (or is a list) then serializejson load will differ from pickle that don't call attribute's setters.

                **It is best to add the __setate__() method to your object:**
                - If you want to stay compatible with pickle with the same behavior.
                - If you want to call properties setters in a different order than alphabetic order and don't want to code a __getstate__ method given the order.
                - If you want to call properties setters in a order robust to an attribute name change.
                - If you want to be robust to this `properties` parameter change.
                - If you want to avoid transitional states during setting of attribute one by one.
                In this method you can call the helping function :
                serialize.__setstate__(self,properties = True)


        setters  (bool,None,set/list/tuple,dict):
            Controls whether `load` will try to call `setxxx`,`set_xxx` or `setXxx` methods
            or `xxx` property setter for each attributes of the serialized objects
            when the object as no `__setstate__` method.
            - False: call no other setters than thus called in __setstate__ methodes, like pickle.
            - True : (default) explore and call all setters for all objects (not secure if unstruted json, use it only for debuging)
            - None : call only setters defined in serializejson.setters dict (added by plugins or manualy before decoder call)
            (see documentation section: ref:`"Add plugins to serializejson"<add-plugins-label>`. )
            - set/list/tuple : explore and call setters classes in set/list/tuple, in addition to setters defined in serializejson.setters dict
            [class1, class2,..] (not secure if unstruted json, use it only for debuging)
            - dict : call setters defined in dict, in addition to setters defined in serializejson.setters dict
            {class1 : {"attribut_name":"setter_name",...}, class2: True}

            .. warning::
                **The attribute's setters are called in the json order !**
                - in alphabetic order  if `sort_keys = True` or if the object has not __getstate__ method.
                - in the order returned by the __getstate__ method  if `sort_keys = False`
                - Be carefull if you rename an attribute because setters calls order can change.
                - If `set_attribute = True` (or is a list) then serializejson load will differ from pickle that don't call attribute's setters.

                **It is best to add the __setate__() method to your object:**
                - If you want to stay compatible with pickle with the same behavior.
                - If you want to call setters in a different order than alphabetic order and don't want to code a __getstate__ method given the order.
                - If you want to call setters in a order robust to an attribute name change.
                - If you want to be robust to this `setters` parameter change.
                - If you want to avoid transitional states during setting of attribute one by one.
                In this method you can call the helping function :
                serialize.__setstate__(self,setters = True or dict {name : setter_name,...})

        strict_pickle (False by default)
            If True serialize with exactly the same behaviour than pickle:
            - disabling properties setters
            - disabling setters
            - disabling numpy_array_from_list

        accept_comments (bool):
            Controls whether serializejson accepts to parse json with comments.

        numpy_array_from_list (bool):
            Controls whether list of bool, int or floats with same types elements should be loaded into numpy arrays.

        numpy_array_from_heterogenous_list (bool):
            Controls whether list of bool, int or floats with same or heterogenous types elements should be loaded into numpy arrays.

        default_value:
            The value returned if the path passed to `load` doesn't exist.
            It allows to have a default object at the first run of the script or
            when the json has been deleted, without raising of FileNotFoundError.

        chunk_size (int):
            Chunk size used when reading the json file.

        dotdict (bool):
            load dicts as serializejson.dotdict, a dict subclasse with acces to key names with a dot as object attributes enabled.
            A dotdict will be serialized as dict again when dumping.
            dotdict allows you to more easily access the elements of a deserialized dictionary, with the same '.' acces syntax as for an object, allowing you if you wish, to later transform the dictionaries in your jsons into real objects with the addition of the "__class__" field, without having to modify your code.

        add_jsonpath
            If True, the source json path will be added to the loaded object as `_jsonpath` attribut.
            If False (by default), nothing will be added to the loaded object, but you can still retrieve the source json path with the "serializejson.jsonpath" function which will find the path from the object identifier

        rehydrate (bool):
            If True (by default), each object is constructed (or adopted) as soon as its
            `__class__`/`__init__` are read, BEFORE its attributes and children:
            the json is never held as a tree of dicts. If False, objects are built
            when their dict closes (children created by an `__init__` are then duplicated). With `obj` passed to
            `load`/`loads`, the living objects found at the same place in `obj`
            (attribute, key, index) and of the same class are updated in place
            instead of recreated ; the others are created. Children created by
            an `__init__` are adopted, not duplicated. `updatables_classes`
            restricts the adoption to the given classes.

        encryption_key (str or None):
            The password of an encrypted document (age v1 format, binary or
            ASCII armor, recognized automatically). With a key, `load` and
            `loads` only accept encrypted documents and raise
            `serializejson.DecryptionError` if the data is not encrypted, is
            malformed or modified, or if the password is wrong. The document
            is decrypted as a whole: iteration and `load(path=...)` raise
            ValueError. Without key (default), loading an encrypted document
            raises ValueError.
    """

    """
        Inherited from rapidjson.Decoder:

        number_mode (int): Enable particular behaviors in handling numbers
        datetime_mode (int): How should datetime, time and date instances be handled
        uuid_mode (int): How should UUID instances be handled
        parse_mode (int): Whether the parser should allow non-standard JSON extensions (nan, -inf, inf )
    """

    def __new__(
        cls,
        file=None,
        *,
        authorized_classes=None,
        unauthorized_classes_as_dict=False,
        recognized_classes=None,
        updatables_classes=None,
        setters=True,
        properties=True,
        default_value=no_default_value,
        accept_comments=False,
        numpy_array_from_list=False,
        numpy_array_from_heterogenous_list=False,
        chunk_size=65536,
        strict_pickle=False,
        dotdict=False,
        add_jsonpath=False,
        rehydrate=True,
        encryption_key=None,
    ):
        # PREMIÈRE instruction : locals() ne contient alors que les paramètres,
        # plus la cellule __class__ que pose l'appel à super(). Ils servent à
        # refabriquer un décodeur identique pour les tranches d'un chargement
        # par chemin (voir _fabrique_decodeur) — les recopier un à un se serait
        # périmé au premier paramètre ajouté. Pris tel quel, sans le filtrer
        # ici : le tri coûtait 1,5 µs à CHAQUE construction, pour un service
        # rendu à un appel sur mille
        parametres = locals()

        if encryption_key is not None:
            _encryption.check_key(encryption_key)
            cls = _classe_chiffrante(cls, _DecodeurChiffre)
        if accept_comments:
            parse_mode = rapidjson.PM_COMMENTS
        else:
            parse_mode = rapidjson.PM_NONE
        self = super().__new__(
            cls,
            parse_mode=parse_mode,
            # parse natif des nombres : ints/floats créés directement en C++
            # (pleine précision, identique à float()) ; seuls les entiers qui
            # débordent 64 bits repassent par une chaîne (exactitude garantie
            # par le fork rapidjson, kParseBigIntsAsStringsFlag)
            number_mode=rapidjson.NM_NATIVE | rapidjson.NM_NAN,
        )  # , **argsDict)
        self._parametres = parametres
        self.encryption_key = encryption_key
        self.strict_pickle = strict_pickle
        if strict_pickle:
            setters = False
            properties = False
            numpy_array_from_list = False
            numpy_array_from_heterogenous_list = False
            add_jsonpath = False
        self.file = _nom_de_fichier(file)
        self.setters = _get_setters(setters)
        self.properties = _get_properties(properties)
        self._authorized_classes_strs = _get_authorized_classes_strings(
            authorized_classes
        )
        # cache des valeurs de type PROPRE à ce décodeur : le C en sert les
        # hits sans revérifier, il ne doit donc porter que des classes que CE
        # décodeur autorise [SEC-3]
        self._type_values_cache = {}
        self.unauthorized_classes_as_dict = unauthorized_classes_as_dict
        self._class_from_attributes_names = _get_recognized_classes_dict(
            recognized_classes
        )
        self.set_updatables_classes(updatables_classes)
        # self.accept_comments = accept_comments
        # self.numpy_array_from_list=numpy_array_from_list
        self.default_value = default_value
        self.chunk_size = chunk_size
        self.dotdict = dotdict
        self.add_jsonpath = add_jsonpath
        self.file_iter = None
        self._avance = None
        self._iter_fini = True  # __iter__ (re)met l'itération en route
        self._iter_ema = None
        self._updating = False
        self._rehydrate = rehydrate
        if rehydrate:
            # nom de la méthode que le C (PyHandler) prend à chaque lecture :
            # la méthode liée, gardée ici, faisait un cycle, et un décodeur
            # abandonné attendait le ramasse-miettes [API-21]
            self.construct = "_construct"

        self.numpy_array_from_list = numpy_array_from_list
        self.numpy_array_from_heterogenous_list = numpy_array_from_heterogenous_list
        if numpy_array_from_heterogenous_list:
            self.numpy_array_from_list = True
            self.end_array = functools.partial(
                type(self)._end_array_if_numpy_array_from_heterogenous_list,
                weakref.proxy(self))    # sans cycle [API-21]
        elif numpy_array_from_list:
            self.end_array = functools.partial(
                type(self)._end_array_if_numpy_array_from_list,
                weakref.proxy(self))
        return self

    def load(self, file=None, obj=None, path=None):
        """
        Load object from json file.

        Args:
            file (optional str, pathlib.Path or file-like):
                the json path or file-like object.
                When specified, json is read  from this file.
                Otherwise json is read from the file passed to `Decoder()` constructor.

            obj (optional):
                If provided, the object `obj` will be updated and no new object will be created.

            path (optional str):
                path of the wanted object inside the json, in the `$ref`
                grammar. Without index, or without any indexed ancestor, the
                whole document is read and the path walked in the result.

        Return:
            created object or updated object if passed obj.
        """

        # un dump rend la main avant que le disque ait tout reçu : relire sans
        # attendre donnerait un document tronqué
        _attend_ecritures()
        file = self.file if file is None else _nom_de_fichier(file)
        if path is not None:
            return self._load_path(file, path)
        chemin_source = None
        if isinstance(file, str):
            chemin_source = file
            # print("load",file)
            if not os.path.exists(file):
                if self.default_value is no_default_value:
                    raise FileNotFoundError(
                        errno.ENOENT, os.strerror(errno.ENOENT), file
                    )
                return self.default_value
            with _open_with_good_encoding(file) as fichier:
                # tout le document d'un coup : le parseur va ~4 fois plus vite
                # sur des octets que sur un flux (mesuré). Qui veut économiser
                # la mémoire sur un très gros json a `iterator=True`.
                file = fichier.read()
                if "b" in getattr(fichier, "mode", ""):
                    # un index en fin de fichier (index="comment") ne fait pas
                    # partie du document : le parseur buterait dessus
                    fin = rapidjson._index_fin(file)
                    if fin != len(file):
                        file = file[:fin]
        elif file is None:  # a priori pointeur vers fichier
            raise ValueError('Encoder.load need a "file" path/file argument')

        loaded = self._appel(file, obj)
        if chemin_source:
            if self.add_jsonpath:
                _pose_jsonpath(loaded, chemin_source)
            _retiens_chemin(loaded, chemin_source)
        return loaded

    def _fabrique_decodeur(self):
        # un décodeur neuf par tranche : les tranches se chargent en cascade
        # quand elles se référencent, un décodeur en cours de parse ne peut
        # donc pas se prêter
        args = dict(self._parametres)
        for nom in ("cls", "file", "__class__"):
            args.pop(nom, None)
        return Decoder(**args)

    def _load_path(self, file, path):
        # chargement d'un seul objet : par l'index s'il y en a un, sinon par
        # le document entier — même résultat, seul le temps change. Un cycle
        # de références entre tranches ramène aussi au document entier
        if isinstance(file, str):
            try:
                loaded = indexation.charge(
                    file, path, self._fabrique_decodeur)
            except indexation.Circulaire:
                loaded = NotImplemented
            if loaded is not NotImplemented:
                return loaded
        loaded = rapidjson._resolve_ref_path(path, self.load(file))
        if loaded is None:
            raise KeyError("%s not found in %s" % (path, file))
        return loaded

    def loads(self, json, obj=None):
        """
        Load object from json string or bytes.

        Args:
            json:
                the json string or bytes.
            obj (optional):
                If provided, the object `obj` will be updated and no new object will be created.

        Return:
            created object or updated object if passed obj.
        """
        return self._appel(json, obj)

    def _appel(self, json, obj):
        try:
            return self._appel_clair(json, obj)
        except Exception as e:
            # testé seulement après l'échec : le chemin nominal ne paie rien ;
            # avec une clé, l'échec vient du document déchiffré, il passe tel quel
            if (self.encryption_key is None
                    and not isinstance(e, DecryptionError)
                    and _encryption.is_encrypted(json)):
                raise ValueError(
                    "this document is encrypted: pass its password as"
                    " encryption_key") from e
            raise

    def _appel_clair(self, json, obj):
        if not self._rehydrate:
            return self.__call__(json=json, obj=obj)
        # obj est l'homologue vivant de la racine, adopté par le crochet
        # construct au fil du parse ; passé au C il basculerait sur la voie
        # update (document entier en dicts, puis _maj)
        # un constructeur peut relire avec ce même décodeur [DAT-56]
        englobante = self._live_root, self._discarded
        self._live_root = obj
        self._discarded = []
        try:
            result = self.__call__(json=json, obj=None)
        finally:
            discarded = self._discarded
            self._live_root, self._discarded = englobante
        # homologues remplacés, défaussés APRÈS le parse : les détacher en
        # cours de route décalerait les rangs des enfants Qt (~children)
        for live in discarded:
            for base, defausse in rehydrate_discarders.items():
                if isinstance(live, base):
                    defausse(live)
                    break
        return result

    def set_default_value(self, value=no_default_value):
        """
        Set the value returned if the path passed to load doesn't exist.
        It allows to have a default object at the first run of the script or
        when the json has been deleted, without raising of FileNotFoundError.
        encoder.set_default_value() without any argument will remove the default_value
        and reactivate the raise of FileNotFoundError.
        """
        self.default_value = value

    def set_authorized_classes(self, classes):
        """
        Define the classes that serializejson is authorized to recreate from
        the `__class__` keywords in json, in addition to the usuals classes.
        Usual classes are : complex ,bytes, bytearray, Decimal, type, set,
        frozenset, range, slice, deque,  datetime, timedelta, date, time
        numpy.array, numpy.dtype.
        authorized_classes must be a liste of classes or strings
        corresponding to the qualified names of classes (`module.class_name`).
        If the loading json contain an unauthorized  `__class__`,
        serializejson will raise a TypeError exception.

        .. warning::

            Do not load serializejson files from untrusted / unauthenticated
            sources without carefully set the `authorized_classes` parameter.
            Never authorize "eval", "exec", "apply" or other functions or
            classes which could allow execution of malicious code
            with for example :
            ``{"__class__":"eval","__init__":"do_bad_things()"}``
        """
        self._authorized_classes_strs = _get_authorized_classes_strings(classes)
        self._type_values_cache = {}
        self._decodeur_cles = None

    def set_recognized_classes(self, classes):
        """
        Set the classes (string with qualified name or classes) that
        serializejson will try to recognize from key names.
        """
        self._class_from_attributes_names = _get_recognized_classes_dict(classes)

    def set_updatables_classes(self, updatables):
        """
        Set the classes (string with qualified name or classes) that
        serializejson will try to update if already in the provided object `obj` when loading with `load` or `loads`.
        Otherwise the objects are recreated.
        """
        self.updatableClassStrs = _UpdatableClasses(updatables)

    # court-circuit du start_object Python par le C++ (racine posée par lui) ;
    # False par défaut : les chemins itérateur et update le laissent inactif
    _fast_start_object = False
    _fast_plain_end_object = False
    # mode rehydrate : crochet lu par le C, homologue vivant de la racine
    construct = None
    _live_root = None
    _discarded = None
    # {id: noeud ouvert, ou son remplaçant}, remis à None à chaque lecture
    _finis = None
    # état à plat de l'enveloppe remise à end_object, posé par le C [DAT-46]
    _etat_plat = None
    # {id: vivant déjà adopté}, un seul rôle par lecture : créé et effacé par
    # le C (SjAdoptes) avant tout _construct qui a des `keys`
    _adoptes = None

    def _construct(self, class_str, args, slot, ancestor, keys):
        # Appelé par le C (mode rehydrate) quand une enveloppe n'a pas de plan
        # C (classe sans plan, constructeur enregistré, clé '~') : rend
        # l'objet de cette enveloppe, ou None pour laisser le C continuer
        # comme sans le mode (classe non autorisée : end_object tranchera).
        # `keys` : chaîne des clés depuis `ancestor` (instance déjà
        # construite, None = racine vivante) jusqu'à l'objet ; None = pas
        # d'homologue vivant possible. Un pas (slot, classe) traverse les
        # ARGUMENTS du constructeur d'un parent pas encore construit (un
        # enfant Qt anonyme est écrit en plein dans le __init__ de son
        # premier enfant nommé) : le vivant y est lu par l'accesseur du
        # parent, qui doit être de cette classe exacte. L'homologue de même
        # classe est adopté si ses arguments se réconcilient (_reconcile)
        # args None : sans argument si slot vaut 0, sinon l'argument est None
        if class_str not in self._authorized_classes_strs:
            return None
        sans_argument = args is None and slot == 0
        try:
            cls = constructors[class_str]
        except KeyError:
            cls = constructors[class_str] = class_from_class_str(
                class_str
            )
        if keys is not None:
            if ancestor is None and not keys:
                live = self._live_root
                # cls est une fonction si elle vient de `constructors`
                classe_connue = isinstance(cls, type)
                if (live is not None and classe_connue
                        and cls not in type(live).__mro__):
                    # __reduce__ a pu nommer une fabrique : seul l'objet
                    # construit dit alors sa classe
                    if cls.__new__ is not object.__new__:
                        neuf = self._construct(class_str, args, slot, None,
                                               None)
                        if type(neuf) in type(live).__mro__:
                            return neuf
                    raise TypeError(
                        "obj is an instance of %r, but the json document holds"
                        " an instance of %r"
                        % (class_str_from_class(type(live)), class_str))
                if live is not None and (
                    not classe_connue
                    or not _conteneur_plein(live)
                    and (sans_argument or self._reconcile(live, args, slot))
                ):
                    self._adoptes[id(live)] = live
                    return live
            else:
                live = self._live_root if ancestor is None else ancestor
                for key in keys:
                    if live is None:
                        break
                    live = _descend(live, key)
                if type(live) is cls and id(live) not in self._adoptes and (
                    not _conteneur_plein(live)
                ) and (
                    not self.updatableClassStrs
                    or class_str in self.updatableClassStrs
                ) and (sans_argument or self._reconcile(live, args, slot)):
                    self._adoptes[id(live)] = live
                    return live
        # construction sans état, par la voie classique (mêmes formes
        # d'arguments : liste, dict, scalaire déballé)
        _refuse_args_en_attente(class_str, args)
        if args is not None and class_str in remove_add_braces:
            args = (args,)
        if slot == 1:
            return instance(class_str, __new__=args)
        return instance(class_str, __init__=args)

    def _reconcile(self, live, args, slot):
        # Adoption d'un homologue vivant de même classe (appelé par le C et
        # par _construct) : vrai si ses arguments de constructeur égalent
        # ceux du json, ou si chaque argument qui diffère s'applique par son
        # NOM (setter Qt setNom, ou attribut inscriptible) — les différences
        # sont alors appliquées ici, avant l'état. Faux sinon : l'appelant
        # construit un neuf, le vivant sera défaussé en fin de parse.
        # Jamais d'application à l'aveugle : un setter n'est pas neutre
        # (QWidget.setParent cache le widget, même parent identique)
        if isinstance(args, (list, tuple, dict)) and not args:
            return True    # sans argument ; 0, "" ou False en est un
        # un argument modifiable égal mais distinct compte pour différent :
        # garder l'ancien romprait le partage écrit dans le document [DAT-40]
        cls = type(live)
        ecrits = args
        # argument unique écrit déballé (forme de l'écrivain), ou séquence
        # qui EST l'argument (remove_add_braces)
        if not isinstance(args, (list, tuple, dict)) or (
            class_str_from_class(cls) in remove_add_braces
        ):
            args = (args,)
        if isinstance(args, dict):
            nommes = args
        elif slot != 1:
            noms = _noms_arguments(cls)
            nommes = None if noms is None or len(args) > len(noms) else dict(zip(noms, args))
        else:
            nommes = None
        diffs = []
        if nommes is None:
            # arguments sans nom (constructeur compilé, __new__) :
            # comparés en bloc à ceux du réducteur du vivant, rien d'applicable
            ok = _memes_arguments(live, args, slot)
        else:
            ok = True
            for nom, valeur in nommes.items():
                # noms venus du json : jamais un dunder ; une méthode n'est
                # appelée que si c'est un ACCESSEUR (setter setNom présent),
                # même règle que _descend [SEC-6]
                if type(nom) is not str or nom[:2] == "__":
                    ok = False
                    break
                vivant = getattr(live, nom, _ABSENT)
                accesseur = isinstance(vivant, (types.MethodType, types.BuiltinMethodType))
                if accesseur and not callable(
                        getattr(live, "set" + nom[:1].upper() + nom[1:], None)):
                    ok = False
                    break
                if accesseur:
                    try:
                        vivant = vivant()
                    except TypeError:
                        vivant = _ABSENT
                if vivant is _ABSENT:
                    ok = False
                    break
                if _egaux(vivant, valeur):
                    continue
                if accesseur:
                    setter = getattr(live, "set" + nom[:1].upper() + nom[1:], None)
                    if not callable(setter):
                        ok = False
                        break
                    diffs.append((setter, None, valeur))
                elif _inscriptible(live, nom):
                    diffs.append((None, nom, valeur))
                else:
                    ok = False
                    break
        if not ok:
            if live is self._live_root and self._regreffe(live, {
                    "__class__": class_str_from_class(cls),
                    "__new__" if slot == 1 else "__init__": ecrits}):
                return True
            if self._discarded is not None:
                self._discarded.append(live)
            return False
        for setter, nom, valeur in diffs:
            if setter is None:
                setattr(live, nom, valeur)
            else:
                setter(valeur)
        return True

    # classes dont la charge __init__/__new__[0] est du base64 : le parseur
    # C++ la décode directement depuis son tampon de parse, sans matérialiser
    # la chaîne Python intermédiaire (0 -> bytes, 1 -> bytearray)
    _b64_payload_classes = {"bytes": 0, "bytearray": 1, "numpyB64": 1}

    # repli PAR CLÉ du décodage C des dicts à clés non-str : le C décode
    # lui-même les formes courantes (str, 'quotée', b'...', b64'...',
    # booléens, nombres) et ne rappelle ceci que pour les exotiques
    # (tuples, frozensets, imbrications) — posé en attribut de classe pour
    # que le C le résolve une fois par chargement
    _decode_cle_exotique = None  # rempli après la définition de _decode_cle

    # cache PARTAGÉ des valeurs de type (tools._type_values_cache) : le C
    # résout {"__class__": "type", "__init__": "x.y"} par simple lecture du
    # dict — il ne sert que les HITS ; le premier passage d'un nom reste en
    # python (instance()), qui remplit le cache et porte la machinerie
    # d'import
    _type_values_cache = _type_values_cache

    def decode_class_plan(self, class_str):
        # Chemin rapide de décodage, consulté par le C++ UNE fois par classe et
        # par chargement : None -> end_object Python complet ; la CLASSE -> les
        # objets {"__class__": nom, attributs...} sans clé spéciale sont
        # instanciés directement en C++ (cls.__new__ puis assignation du dict
        # d'attributs). Les conditions calquent _inst_from_dict/instance()/
        # setstate : au moindre doute, None.
        try:
            if self._updating or class_str not in self._authorized_classes_strs:
                return None
            # un nom inscrit dans `constructors` rendait None sans regarder ce
            # qu'il désigne. Or ce registre sert AUSSI de cache de résolution
            # (class_from_class_str_dict), et une application qui raccourcit
            # les noms de ses classes y inscrit la CLASSE elle-même sous son
            # propre nom (SmartTeacher : constructors[cls.__name__] = cls) :
            # instance() résout alors exactement cette classe, le plan peut
            # donc la prendre. Une SUBSTITUTION (le registre désigne une AUTRE
            # classe que le nom, "bytes" -> bytesB64) ou une fabrique qui n'est
            # pas une classe gardent None.
            cible = constructors.get(class_str)
            if cible is not None and not (
                isinstance(cible, type)
                and class_str.rsplit(".", 1)[-1] == cible.__name__
            ):
                return None
            if class_str in remove_add_braces:
                return None
            if class_str == "type":
                # branche SPÉCIALE de instance() (type à un argument rendrait
                # la classe de l'argument !) — servie par le cache des valeurs
                # de type côté C, jamais par un plan constructeur
                return None
            class_ = cible if cible is not None else class_from_class_str(class_str)
            if not isinstance(class_, type):
                return None
            if not (class_.__flags__ & _TPFLAGS_HEAPTYPE):
                # classes C (Decimal, datetime, deque...) : plan
                # « constructeur seul » (classe, 2) — le C n'y recourt que
                # pour l'enveloppe stricte {__class__, __init__} et appelle
                # classe(*args), la forme exacte de instance() ; toute autre
                # enveloppe (attributs, __state__, kwargs) reste python
                return (class_, 2)
            if hasattr(class_, "__setstate__"):
                if _slots_pour_setstate(class_) is not None:
                    return (class_, 2)   # état recoupé en python [DAT-43]
                # (classe, 3) : construite en C, état remis en UN appel de
                # __setstate__ (instance() fait de même, setters/properties
                # n'y jouent pas) ; l'enveloppe stricte reste « constructeur
                # seul » comme (classe, 2)
                return (class_, 3)
            by_setattr = False
            if hasattr(class_, "__slots__"):
                if class_.__dictoffset__ != 0:
                    return None
                # classe à __slots__ purs : restauration par setattr (le
                # setstate Python fait de même via set(slots))
                by_setattr = True
            _setters = self.setters
            if _setters is True:
                _setters = _setters_registry.get(class_, True)
            elif type(_setters) is dict:
                _setters = _setters.get(class_, False)
            if _setters is True:
                _setters = setters_names_from_class(class_)
            if _setters:
                return (class_, 2)
            _properties = self.properties
            if _properties is True:
                _properties = _properties_registry.get(class_, True)
            elif type(_properties) is dict:
                _properties = _properties.get(class_, False)
            if _properties is True:
                _properties = slots_properties_getters_setters_from_class(class_)[1]
            if _properties:
                return (class_, 2)
            if by_setattr:
                return (class_, True)
            return class_
        except Exception:
            return None

    def start_object(self):
        dict_ = dict()
        if (
            self.root is None and self.json_startswith_curly
        ):  # en vrai c'est pas forcement le root ,si par exeple le root est une liste ...
            self.root = dict_
        return dict_

    def end_object(self, inst):
        # self._counter += 1
        # self._deserializeds.add()
        class_str = inst.get("__class__", None)
        if self._updating:
            # document gardé en dicts : _maj le parcourt une fois entier
            if class_str is None:
                if len(inst) == 1 and "$ref" in inst:
                    inst["$ref"] = RefEnAttente(inst["$ref"])
                    self.duplicates_to_replace.append(inst)
                elif self._class_from_attributes_names:
                    self._reconnait(inst)
            return inst
        if class_str is not None:
            return self._inst_from_dict(inst)
        # pour reconnaissant d'objet juste à partir des attributes
        elif "$ref" in inst and len(inst) == 1:
            # les cibles HORS d'une tranche chargée par chemin ne se résolvent
            # pas ici : leur marqueur est laissé intact jusqu'à la post-passe,
            # qui seule sait aller les chercher dans le fichier
            if self.root and not inst["$ref"].startswith(indexation.HORS):
                try:
                    inst_potential = from_name(
                        inst["$ref"], accept_dict_as_object=True,
                        root=self.root, materialize=self._materialize,
                    )  # essaye de remplacer tout de suite si possible
                    if inst is inst_potential:
                        raise Exception('{"$ref": "%s"} pointing to himself' % inst["$ref"])
                    if type(inst_potential) is dict and "__class__" in inst_potential:
                        # objet pas encore recréé : créé par anticipation
                        inst_potential = self._materialize(inst_potential)
                except RenvoiAmbigu:
                    pass   # suivi à la fin du document
                else:
                    return inst_potential
            inst["$ref"] = RefEnAttente(inst["$ref"])
            self.duplicates_to_replace.append(inst)
            # jamais en dotdict : une copie ne serait pas remplacée
            return inst
        elif self._class_from_attributes_names:
            if self._reconnait(inst):
                # pas de verification les objets recognized sont considérés comme authorized  #self._inst_from_dict(inst)
                return instance(**inst)
        if self.dotdict:
            return dotdict(inst)
        return inst

    def _reconnait(self, inst):
        # classe reconnue aux noms des attributs : posée sous "__class__"
        class_from_attributes_names = self._class_from_attributes_names
        attributes_tuple = tuple(sorted(inst))
        if attributes_tuple in class_from_attributes_names:
            inst["__class__"] = class_from_attributes_names[attributes_tuple]
            return True
        attributes_set = set(attributes_tuple)
        for attribute_names in class_from_attributes_names.keys():
            if attributes_set.issuperset(attribute_names):
                inst["__class__"] = class_from_attributes_names[attribute_names]
                return True
        return False

    # (pas de __call__ Python : le tp_call C de rapidjson.Decoder exécute le
    # protocole — garde amortie, attributs volatils, json_startswith_curly,
    # drapeaux du chemin rapide, queue des doublons. Il ne rappelle le Python
    # que sur les trois chemins rares ci-dessous.)

    def _params_decodage(self):
        # les seuls paramètres que la lecture publie aux greffons et à
        # tools.py (les autres noms retombent sur le module)
        return {"strict_pickle": self.strict_pickle,
                "setters": self.setters,
                "properties": self.properties}

    def _push_decode_parameters(self):
        # sur défaut de la garde amortie — appelée par le C, qui pose ce dict
        # pour le fil le temps de l'appel (voir
        # Encoder._update_serialize_parameters)
        self.__dict__["_params_pousses"] = self._params_decodage()

    def _call_update(self, json, obj):
        # mise à jour d'un objet existant — appelée par le C, qui a déjà posé
        # les attributs volatils et json_startswith_curly
        self._updating = True
        self._noeuds_faits = {}    # {id(noeud): [noeud, résultat]}
        self._vivants_pris = {}    # {id: objet vivant déjà mis à jour}
        self._renvois_connus = {}  # {id(marqueur): noeud visé}
        self._avec_renvois = False     # mis aussi par le C
        try:
            document = rapidjson.Decoder._decode(
                self, json, chunk_size=self.chunk_size
            )
            if self.duplicates_to_replace:
                self._avec_renvois = True
                document = self._suit_renvois(document)
            loaded = self._maj(obj, document, racine=True)
            if self.duplicates_to_replace:
                loaded = self._resolve_duplicates(loaded, {
                    id_: self._noeuds_faits[id(noeud)][1]
                    for id_, noeud in self._renvois_connus.items()})
        finally:
            del self.duplicates_to_replace
            del self._noeuds_faits
            del self._vivants_pris
            del self._renvois_connus
            del self._avec_renvois
            self._updating = False
        return loaded

    def _materialize(self, dict_):
        # instance d'un objet dont le dict d'enveloppe est encore en
        # construction (cible d'un $ref, ou traversé par lui) : créée depuis
        # __class__/__init__/__new__ et rangée sous "__class__", où sa
        # fermeture la retrouve pour lui appliquer son état
        inst = dict_["__class__"]
        if isinstance(inst, str) and (
                inst == "tuple" or inst in self._authorized_classes_strs):
            classe = class_from_class_str(inst)
            if isinstance(classe, type) and issubclass(classe, tuple):
                # éléments pas tous lus : suivi à la fin [DAT-26]
                raise RenvoiAmbigu(inst)
        if isinstance(inst, str):
            derniere = next(reversed(dict_))
            args = dict_[derniere]
            # le renvoi peut venir des arguments mêmes de l'objet : seuls ceux
            # déjà lus lui sont passés, les suivants se perdaient [DAT-53]
            ouverts = (not self._updating and type(args) in (list, dict)
                       and derniere in ("__init__", "__new__"))
            if ouverts:
                lus = list(args.values() if type(args) is dict else args)
                # enveloppe, puis noeuds encore ouverts jusqu'au renvoi : le
                # constructeur a pu les copier, la fin les y remplace [DAT-55]
                ouverts_la = {id(dict_): dict_}
                noeud = args
                while (type(noeud) in (list, dict) and noeud
                       and id(noeud) not in ouverts_la):
                    ouverts_la[id(noeud)] = noeud
                    noeud = (noeud[-1] if type(noeud) is list
                             else noeud[next(reversed(noeud))])
                renvois = self.duplicates_to_replace
            try:
                objet = self._inst_from_dict({
                    key: dict_[key]
                    for key in ("__class__", "__init__", "__new__")
                    if key in dict_
                })
            except Exception as erreur:
                # classe non autorisée : son message dit quoi faire
                if ouverts and inst in self._authorized_classes_strs:
                    raise TypeError(_ARGS_INCOMPLETS % inst) from erreur
                raise
            if ouverts:
                # marqueur sans place dans le document : il fait appeler
                # _resolve_duplicates, où les arguments sont tous lus. La
                # liste est reposée : le constructeur a pu lire avec ce
                # même décodeur, ce qui la retire
                renvois.append({"$ref": RefEnAttente("root"),
                                _ARGS_LUS: (inst, args, lus, ouverts_la)})
                self.duplicates_to_replace = renvois
                # le C y pose la version finie de chacun quand il le ferme
                if self._finis is None:
                    self._finis = {}
                self._finis.update(ouverts_la)
            inst = dict_["__class__"] = objet
        return inst

    def _resolve_duplicates(self, loaded, externes={}):
        # on restaure les doublons qu'on n'a pas pu restaurer pendant la
        # deserialisation (references en avant, ou json commencant par une
        # liste pour lequel root n'est pas connu pendant le parse) — appelée
        # par le C quand duplicates_to_replace n'est pas vide
        # cible de chaque marqueur {"$ref": ...}, en suivant les eventuelles
        # chaines de $ref pointant sur d'autres marqueurs. `externes` : cibles
        # déjà chargées par l'index, hors de la tranche lue
        placeholders = dict(externes)
        # arguments écrits des objets construits, laissés par le C [DAT-30]
        arguments = self.__dict__.pop("_args_ecrits", None)
        args_lus = [marqueur for marqueur in self.duplicates_to_replace
                    if _ARGS_LUS in marqueur]
        remplaces = {}
        finis, self._finis = self._finis, None
        if args_lus:
            for marqueur in args_lus:
                class_str, args, lus, ouverts_la = marqueur[_ARGS_LUS]
                if type(args) is dict:
                    args = list(args.values())
                if len(args) != len(lus) or any(
                        arg is not lu
                        # dict fermé depuis, copié en dotdict
                        and not (type(arg) is dotdict and type(lu) is dict)
                        for arg, lu in zip(args, lus)):
                    raise TypeError(_ARGS_INCOMPLETS % class_str)
                for id_ in ouverts_la:
                    if finis[id_] is not ouverts_la[id_]:
                        remplaces[id_] = finis[id_]
            self.duplicates_to_replace = [
                marqueur for marqueur in self.duplicates_to_replace
                if _ARGS_LUS not in marqueur]
            if not (placeholders or self.duplicates_to_replace or remplaces):
                return loaded
        for placeholder in self.duplicates_to_replace:
            if id(placeholder) in externes:
                continue
            # résolveur C d'abord (grammaire de l'encodeur) ; from_name en
            # repli — une cible ne peut pas être None, l'ambiguïté est nulle
            referenced = rapidjson._resolve_ref_path(placeholder["$ref"],
                                                     loaded, arguments, self)
            if referenced is None:
                referenced = from_name(
                    placeholder["$ref"], accept_dict_as_object=True,
                    root=loaded
                )
            if referenced is placeholder:
                raise Exception(
                    '{"$ref": "%s"} pointing to himself' % placeholder["$ref"]
                )
            placeholders[id(placeholder)] = referenced
        placeholders.update(remplaces)
        for id_, referenced in placeholders.items():
            followed = {id_}
            while id(referenced) in placeholders:
                if id(referenced) in followed:
                    raise Exception('{"$ref": ...} circular chain of references')
                followed.add(id(referenced))
                referenced = placeholders[id(referenced)]
            placeholders[id_] = referenced
        # puis remplacement de toutes leurs occurrences par UN parcours de
        # l'arbre charge — deterministe, au lieu de gc.collect() suivi d'un
        # gc.get_referrers() par marqueur (couteux : tout le tas a chaque fois)
        loaded = _replace_ref_placeholders(
            loaded, placeholders, remplaces.values())
        for inst, etat in self.__dict__.pop("_etats_en_attente", ()):
            if id(etat) in placeholders:   # sinon reste d'un appel échoué
                instance(inst, __state__=placeholders[id(etat)])
        # états qu'un __setstate__ n'a pas pu appliquer sans leurs cibles
        # (attend_ref), dans l'ordre du document
        for placeholder in self.duplicates_to_replace:
            attente = placeholder["$ref"].attente
            if attente is not None:
                inst, state = attente
                parties = [
                    partie and {key: placeholders.get(id(value), value)
                                for key, value in partie.items()}
                    for partie in (
                        state if type(state) is tuple else (state,))]
                inst.__setstate__(
                    tuple(parties) if type(state) is tuple else parties[0])
        return loaded

    def __iter__(self):
        # sans quoi un fichier qu'on écrit encore passerait pour coupé
        _attend_ecritures()
        # une itération précédente encore en vol rendrait son fil orphelin
        # sur l'ancien fichier : l'arrêter avant de rouvrir
        self._avance_arrete()
        self._updating = False
        file = self.file
        if isinstance(file, str):
            if not os.path.exists(file):
                # iter() exige un ITÉRATEUR : la liste nue d'origine levait
                # TypeError (défaut préexistant, jamais testé)
                return iter([self.default_value])
            with open(file, "rb") as tete:
                debut = tete.read(64)
                while debut.isspace():
                    debut = tete.read(64)
                if _encryption.is_encrypted(debut):
                    raise ValueError(
                        "this document is encrypted: iteration is not"
                        " supported, load it whole with its encryption_key")
            self.file_iter = _json_object_file_iterator(file, mode="rb")
        else:
            raise Exception("not yet able to load_iter on %s" % str(type(file)))
        # rang du maillon rendu : il donne la racine de ses « $ref », écrits
        # depuis celle du FICHIER quand on ne rend ici que le maillon. Une
        # suite de documents n'a pas de liste autour (-1) : chacun y est déjà
        # sa propre racine
        self._ref_rang = (
            0 if debut.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"[" else -1)
        if self._ref_rang < 0:
            # pas de « [ » d'ouverture à attendre : sans quoi le premier venu,
            # à l'intérieur d'un document, passait pour elle
            self.file_iter.in_squares = 1
            self.file_iter.liste = False
        # lecture d'avance ADAPTATIVE : la voie directe mesure ses décodages,
        # et le fil (_LectureAvance) ne s'engage que si leur moyenne dépasse
        # le seuil — les listes de petits maillons ne paient ni fil ni
        # va-et-vient (mesuré : ~13 µs par maillon, ×6,7 sur des scalaires)
        self._iter_fini = False
        self._iter_ema = None  # None : premier maillon = chauffe des caches
        return self

    def _avance_arrete(self):
        # arrêt du fil de lecture d'avance, en attendant sa fin réelle :
        # file_iter ne doit pas être remplacé sous un décodage en vol
        avance = self._avance
        if avance is not None:
            self._avance = None
            avance.finalize.detach()
            avance.arrete()
            avance.fil.join()

    def _detache_etat(self, inst):
        # cible d'un renvoi « .__state__ » : le dict même que __setstate__
        # reçoit, gardé par le C ; instance(**inst) en ferait une copie
        # [DAT-46]. Pris avant instance() : __setstate__ peut relire avec ce
        # même décodeur
        garde = self._etat_plat
        self.__dict__["_etat_plat"] = None
        inst = dict(inst)
        garde[...] = inst["__state__"] = {
            cle: inst.pop(cle) for cle in list(inst)
            if cle not in _CLES_ENVELOPPE}
        return inst

    def _inst_from_dict(self, inst):
        etat = inst.get("__state__")
        if (type(etat) is dict and len(etat) == 1
                and type(etat.get("$ref")) is RefEnAttente):
            # l'état est un renvoi qui ne se suit qu'à la fin du document :
            # posé là-bas, le marqueur devenait un attribut "$ref" [DAT-35]
            del inst["__state__"]
            resultat = self._inst_from_dict(inst)
            if type(resultat) is dict:     # classe non autorisée, en dict
                resultat["__state__"] = etat
            else:
                self.__dict__.setdefault("_etats_en_attente", []).append(
                    (resultat, etat))
            return resultat
        class_str = inst["__class__"]
        if not isinstance(class_str, str):
            # instance déjà construite (mode rehydrate, ou $ref matérialisé) :
            # instance() l'adopte et lui applique l'état
            return instance(**(inst if self._etat_plat is None
                               else self._detache_etat(inst)))
        autorisee = class_str in self._authorized_classes_strs
        valeur_type = None
        if autorisee and class_str == "type":
            # la valeur d'un type est elle-même une classe à autoriser : sans
            # ça, "type" importait tout nom ({"__init__": "os.system"}) [SEC-3]
            valeur_type = inst.get("__init__")
            if isinstance(valeur_type, str) and valeur_type:
                if not _type_value_autorisee(
                    valeur_type, self._authorized_classes_strs
                ):
                    autorisee = False
                    class_str = valeur_type
            else:
                valeur_type = None
        if autorisee:
            for key in ("__init__", "__new__", "__items__"):
                if key in inst:
                    if key != "__items__":
                        _refuse_args_en_attente(class_str, inst[key])
                    if (
                        self.numpy_array_from_list
                        and isinstance(inst[key], numpy.ndarray)
                        and id(inst[key]) in self.converted_numpy_array_from_lists
                    ):
                        inst[key] = inst[key].tolist()
                    if key != "__items__" and class_str in remove_add_braces:
                        inst[key] = (inst[key],)

            if (
                class_str in ("dict", "dict_non_str_keys")
            ):  # je l'ai mis ici car trop specifique à json pour etre dans tools (qui est partagé avec serializePython et serializeRepr)
                return dict_non_str_keys(inst)
            if class_str != "type":
                for key in ("__init__", "__new__"):
                    if key in inst and inst[key] is None:
                        # l'argument None, écrit déballé ; instance() y
                        # lirait « pas d'argument »
                        inst[key] = (None,)
            resultat = instance(**(inst if self._etat_plat is None
                                   else self._detache_etat(inst)))
            if valeur_type is not None and valeur_type != "NoneType":
                self._type_values_cache[valeur_type] = resultat
            return resultat
        if self.unauthorized_classes_as_dict:
            self.not_authorized_classes.add(class_str)
            if self.dotdict:
                warnings.warn(
                    f"{class_str} not in authorized_classes leaved as dotdict",
                    Warning,
                )
                return _ObjetEnDotdict(inst)
            warnings.warn(
                f"{class_str} not in authorized_classes leaved as dict", Warning
            )
            return inst
        raise TypeError(f"{class_str} is not in authorized_classes")

    # @profile
    def _suit_renvois(self, document):
        # mise à jour : chaque marqueur {"$ref": ...} du document en dicts est
        # remplacé par le NOEUD qu'il vise ; visité une seule fois, un noeud
        # partagé rend partout le même objet [DAT-36]
        cibles = {}
        restent = []
        for marqueur in self.duplicates_to_replace:
            try:
                cibles[id(marqueur)] = from_name(
                    marqueur["$ref"], accept_dict_as_object=True, brut=True,
                    root=document)
            except Exception:
                # clé de dict en enveloppe, ou cible née de la reconstruction :
                # suivi sur les objets, par _resolve_duplicates
                restent.append(marqueur)
        for id_, cible in cibles.items():
            suivis = {id_}
            while id(cible) in cibles:
                if id(cible) in suivis:
                    raise Exception('{"$ref": ...} circular chain of references')
                suivis.add(id(cible))
                cible = cibles[id(cible)]
            cibles[id_] = cible
        marqueurs = self.duplicates_to_replace   # vivants : ids non réemployés
        self.duplicates_to_replace = restent
        document = _replace_ref_placeholders(document, cibles)
        del marqueurs
        return document

    def _maj(self, vivant, noeud, racine=False):
        # objet que donne un noeud du document : `vivant` mis à jour sur place
        # si sa classe le permet (la racine, passée exprès, toujours), sinon
        # un objet neuf
        type_noeud = type(noeud)
        if type_noeud is not dict and type_noeud is not list:
            return noeud
        faits = self._noeuds_faits
        fait = faits.get(id(noeud))
        if fait is not None:
            return fait[1] if len(fait) == 2 else self._noeud_en_cours(fait)
        if vivant is not _ABSENT and id(vivant) in self._vivants_pris:
            vivant = _ABSENT      # partagé avant, distinct dans le document
        updatables = self.updatableClassStrs
        if type_noeud is list:
            if type(vivant) is list and (racine or "list" in updatables):
                self._prend(noeud, vivant)
                liste, anciens = vivant, vivant[:]
            else:
                faits[id(noeud)] = [noeud, noeud]
                liste, anciens = noeud, ()
            if self._avec_renvois:
                # un renvoi peut donner cette liste à un constructeur qui la
                # copie : il n'y trouve aucun noeud encore en dict [DAT-52]
                valeurs = noeud[:]
                liste.clear()
                for i, valeur in enumerate(valeurs):
                    liste.append(self._maj(
                        anciens[i] if i < len(anciens) else _ABSENT, valeur))
                return liste
            if liste is noeud:
                for i, valeur in enumerate(noeud):
                    noeud[i] = self._maj(_ABSENT, valeur)
                return noeud
            vivant[:] = noeud
            for i, valeur in enumerate(noeud):
                vivant[i] = self._maj(
                    anciens[i] if i < len(anciens) else _ABSENT, valeur)
            return vivant
        class_str = noeud.get("__class__")
        if class_str is None:
            if type(noeud.get("$ref")) is RefEnAttente:
                return noeud
            if type(vivant) in (dict, dotdict) and (racine or "dict" in updatables):
                self._prend(noeud, vivant)
                if self._avec_renvois:    # comme pour une liste [DAT-54]
                    anciens = dict(vivant)
                    vivant.clear()
                    for cle, valeur in noeud.items():
                        vivant[cle] = self._maj(
                            anciens.get(cle, _ABSENT), valeur)
                    return vivant
                for cle in [cle for cle in vivant if cle not in noeud]:
                    del vivant[cle]
                for cle, valeur in noeud.items():
                    vivant[cle] = self._maj(vivant.get(cle, _ABSENT), valeur)
                return vivant
            neuf = dotdict() if self.dotdict else noeud
            faits[id(noeud)] = [noeud, neuf]
            valeurs = noeud
            if self._avec_renvois and neuf is noeud:
                valeurs = dict(noeud)    # comme pour une liste [DAT-52]
                noeud.clear()
            for cle, valeur in valeurs.items():
                neuf[cle] = self._maj(_ABSENT, valeur)
            return neuf
        if (
            isinstance(class_str, str)
            and class_str == class_str_from_class(type(vivant))
            and (class_str in updatables or racine
                 # non autorisée : _recree refuse, ou la laisse en dict
                 and class_str in self._authorized_classes_strs)
            and not isinstance(vivant, _contenu_immuable)
            and (hasattr(vivant, "__dict__") or hasattr(type(vivant), "__slots__")
                 or class_str == "set")
        ):
            if isinstance(vivant, (dict, list, deque, set)) or not (
                    "__init__" in noeud or "__new__" in noeud):
                self._maj_objet(vivant, noeud)
                return vivant
            # construit avec des arguments : ils doivent être ceux du vivant,
            # ou s'y appliquer, sinon l'objet est recréé
            self._convertit(noeud, ("__init__", "__new__"))
            if type(noeud["__class__"]) is str:   # sinon créé par un cycle
                slot = 1 if "__new__" in noeud else 0
                if self._reconcile(
                        vivant, noeud["__new__" if slot else "__init__"], slot
                ) or (racine and self._regreffe(vivant, noeud)):
                    self._maj_objet(vivant, noeud)
                    return vivant
        return self._recree(noeud)

    def _prend(self, noeud, vivant):
        self._noeuds_faits[id(noeud)] = [noeud, vivant]
        self._vivants_pris[id(vivant)] = vivant

    def _recree(self, noeud):
        # objet neuf ; le troisième élément de l'entrée dit « en cours » et
        # retient les clés déjà converties
        self._convertit(noeud, noeud)
        fait = self._noeuds_faits[id(noeud)]
        fait[1:] = [self._inst_from_dict(noeud)]
        return fait[1]

    def _convertit(self, noeud, cles):
        converties = self._noeuds_faits.setdefault(
            id(noeud), [noeud, None, set()])[2]
        for cle in cles:
            if cle in noeud and cle not in converties:
                noeud[cle] = self._maj(_ABSENT, noeud[cle])
                converties.add(cle)
        return converties

    def _regreffe(self, vivant, noeud):
        # racine dont les arguments diffèrent : elle doit rester le même
        # objet, et les reçoit en gardant ses autres attributs, qui peuvent
        # être absents du document. Faux : impossible, c'est un neuf qui sera
        # rendu
        if isinstance(vivant, tuple(rehydrate_discarders)):
            return True     # Qt : une fenêtre racine n'est jamais remplacée
        cls = type(vivant)
        class_str = noeud["__class__"]
        arguments = {}
        for cle in ("__init__", "__new__"):
            if cle in noeud:
                args = noeud[cle]
                if class_str in remove_add_braces or not isinstance(
                        args, (list, tuple, dict)):
                    args = (args,)
                arguments[cle] = args
        if all(_memes_arguments(vivant, args, cle == "__new__")
               for cle, args in arguments.items()):
            return True     # différents par le nom seul (argument l, attribut _l)
        slots = [d for c in cls.__mro__ if "__slots__" in vars(c)
                 for d in vars(c).values()
                 if type(d) is types.MemberDescriptorType]
        if cls.__itemsize__ or cls.__basicsize__ != object.__basicsize__ + (
            tuple.__itemsize__ * (len(slots) + (cls.__dictoffset__ > 0)
                                  + (cls.__weakrefoffset__ > 0))):
            return False    # contenu tenu par un type compilé (date, Exception)
        if (cls.__new__ is object.__new__ and "__init__" in noeud
                # _live_root : classe du document autorisée, ou l'une de ses
                # dérivées
                and (vivant is self._live_root
                     or class_str in self._authorized_classes_strs)
                and constructors.get(class_str, cls) is cls):
            # construit sur place : ce que __init__ relie à self reste juste
            args = arguments["__init__"]
            avant = _etat_brut(vivant, slots)
            try:
                if isinstance(args, dict):
                    vivant.__init__(**args)
                else:
                    vivant.__init__(*args)
            except BaseException:
                _pose_etat_brut(vivant, slots, avant, efface=True)
                raise
            return True
        neuf = self._inst_from_dict({
            cle: noeud[cle] for cle in ("__class__", "__init__", "__new__")
            if cle in noeud})
        if type(neuf) is not cls:      # classe non autorisée, laissée en dict
            return False
        if neuf is not vivant:         # instance unique, rendue par __new__
            _pose_etat_brut(vivant, slots, _etat_brut(neuf, slots))
        return True

    def _noeud_en_cours(self, fait):
        # cycle : le noeud contient ce renvoi vers lui-même. Il est créé par
        # anticipation si ses arguments sont prêts, sinon le renvoi attend la
        # fin de la mise à jour
        noeud, _, converties = fait
        class_str = noeud["__class__"]
        if not isinstance(class_str, str) or (
            class_str not in ("dict", "dict_non_str_keys")
            and not (self.unauthorized_classes_as_dict
                     and class_str not in self._authorized_classes_strs)
            and all(cle in converties for cle in ("__init__", "__new__")
                    if cle in noeud)
        ):
            try:
                return self._materialize(noeud)
            except RenvoiAmbigu:    # tuple pas entièrement lu [DAT-26]
                pass
        marqueur = {"$ref": RefEnAttente("root")}
        self.duplicates_to_replace.append(marqueur)
        self._renvois_connus[id(marqueur)] = noeud
        return marqueur

    def _maj_objet(self, vivant, noeud):
        self._prend(noeud, vivant)
        classe = type(vivant)
        valeurs = {cle: valeur for cle, valeur in noeud.items()
                   if cle not in ("__class__", "__init__", "__new__", "__items__")}
        if isinstance(vivant, (dict, list, deque, set)):
            # contenu remplacé d'un bloc : il n'est pas fait d'attributs
            if "__items__" in noeud:
                contenu = self._maj(_ABSENT, noeud["__items__"])
            elif "__init__" in noeud or "__new__" in noeud:
                # contenu passé au constructeur (set, Counter) [DAT-37]
                contenu = self._inst_from_dict({
                    cle: self._maj(_ABSENT, noeud[cle])
                    for cle in ("__class__", "__init__", "__new__")
                    if cle in noeud})
            else:
                # rien d'écrit = vide, sauf si la classe le transmet autrement
                contenu = () if (
                    classe.__reduce__ in _reduce_a_elements
                    and classe.__reduce_ex__ is object.__reduce_ex__
                ) else None
            if contenu is not None:
                vivant.clear()
                if isinstance(vivant, (dict, set)):
                    vivant.update(contenu)
                else:
                    vivant.extend(contenu)
        if hasattr(classe, "__setstate__") or "__state__" in valeurs:
            etat = (valeurs["__state__"] if "__state__" in valeurs else valeurs)
            etat = self._maj(_ABSENT, etat)
            if etat is valeurs:    # en appel direct, même pour un état vide
                vivant.__setstate__(etat_pour_setstate(classe, etat))
            else:
                self._inst_from_dict({"__class__": vivant, "__state__": etat})
            return
        if "__dict__" in valeurs:
            self._inst_from_dict({
                "__class__": vivant,
                "__dict__": self._maj(_ABSENT, valeurs["__dict__"])})
            return
        noms = set(getattr(vivant, "__dict__", ()))
        if hasattr(classe, "__slots__"):
            noms.update(slot for slot in slots_from_class(classe)
                        if hasattr(vivant, slot))
        setters = serialize_parameters.setters
        if type(setters) is dict:
            setters = setters.get(classe, False)
        if setters is True:
            setters = setters_names_from_class(classe)
        if "__init__" not in noeud and "__new__" not in noeud:
            for nom in noms:
                if nom not in valeurs and not nom.startswith("_"):
                    delattr(vivant, nom)
        # sinon ces attributs peuvent venir des arguments du constructeur
        for nom, valeur in valeurs.items():
            valeur = self._maj(
                getattr(vivant, nom) if nom in noms else _ABSENT, valeur)
            if setters and nom in setters:
                getattr(vivant, setters[nom])(valeur)
            else:
                setattr(vivant, nom, valeur)

    # ---------------------------------

    def _end_array_if_numpy_array_from_list(self, sequence):
        if _onlyOneDimSameTypeNumbers(sequence):
            array = numpy.array(sequence, dtype=type(sequence[0]))
            self.converted_numpy_array_from_lists.add(id(array))
            return array
        if len(sequence) and isinstance(sequence[0], ndarray):
            first_elt = sequence[0]
            first_elt_shape = first_elt.shape
            first_elt_dtype = first_elt.dtype
            if all(
                (
                    isinstance(elt, ndarray)
                    and elt.dtype is first_elt_dtype
                    and elt.shape == first_elt_shape
                )
                for elt in sequence
            ):
                array = numpy.array(sequence, dtype=first_elt_dtype)
                self.converted_numpy_array_from_lists.add(id(array))
                return array
        return sequence

    def _end_array_if_numpy_array_from_heterogenous_list(self, sequence):
        if _onlyOneDimNumbers(sequence):
            array = numpy.array(sequence)
            self.converted_numpy_array_from_lists.add(id(array))
            return array
        if len(sequence) and isinstance(sequence[0], ndarray):
            first_elt = sequence[0]
            first_elt_shape = first_elt.shape
            if all(
                (isinstance(elt, ndarray) and elt.shape == first_elt_shape)
                for elt in sequence
            ):
                array = numpy.array(sequence)
                self.converted_numpy_array_from_lists.add(id(array))
                return array
        return sequence

    def __next__(self):
        avance = self._avance
        if avance is None:
            if self._iter_fini:
                # fin déjà livrée : le protocole exige de continuer à
                # lever StopIteration
                raise StopIteration
            # voie directe, chronométrée : le fil de lecture d'avance ne
            # vaut que si le décodage d'un maillon est assez long pour que
            # son recouvrement paie le va-et-vient de fils
            debut = time.perf_counter()
            try:
                maillon = self._decode_maillon()
            except StopIteration:
                self._iter_fini = True
                raise
            ema = self._iter_ema
            if ema is None:
                # le PREMIER décodage remplit les caches (mesuré : il peut
                # dépasser le seuil à lui seul sur des maillons minuscules)
                # — il chauffe, il ne compte pas
                self._iter_ema = 0.0
            else:
                self._iter_ema = ema = (
                    ema + (time.perf_counter() - debut)) * 0.5
                if ema >= _SEUIL_LECTURE_AVANCE:
                    # le fil attaque le maillon SUIVANT dès maintenant,
                    # pendant que l'appelant travaille sur celui-ci
                    self._avance = _LectureAvance(self)
            return maillon
        categorie, charge = avance.resultats.get()
        if categorie == "ok":
            # maillon livré : le jeton rendu lance le décodage du SUIVANT
            # pendant que l'appelant travaille sur celui-ci
            avance.jeton.release()
            return charge
        if categorie == "fin":
            self._avance = None
            self._iter_fini = True
            avance.finalize.detach()
            raise charge  # le StopIteration levé par le fil
        # erreur d'un maillon : relancée chez l'appelant, itération
        # poursuivable s'il la ravale (comme la voie directe d'avant)
        avance.jeton.release()
        raise charge

    def _decode_maillon(self):
        # décode UN maillon depuis file_iter — appelé par le fil de lecture
        # d'avance (_LectureAvance) ou par __next__ (voie directe).
        # état volatil par décodage : ce chemin appelle _decode BRUT, sans le
        # tp_call C qui pose ces attributs — l'itération n'avait aucun test,
        # elle a cassé silencieusement pendant la migration ($ref/root), et
        # est réparée ici (04/08/2026)
        self.converted_numpy_array_from_lists = set()
        self.not_authorized_classes = set()
        self._updating = False
        self.root = None
        self.duplicates_to_replace = []
        self._finis = None
        # False : la racine n'est pas supposée connue pendant le parse — les
        # $ref éventuels passent par les marqueurs, résolus après coup (le
        # chemin général, correct que l'objet appendé soit dict, liste ou
        # scalaire)
        self.json_startswith_curly = False
        # FIL-4 : la voie brute ne traverse pas le tp_call C, qui pose les
        # paramètres de lecture pour le fil : les poser ici, le temps du
        # maillon (fil de lecture d'avance ou appelant), puis rendre ceux de
        # l'appel englobant. Avant : l'itération lisait ceux du DERNIER
        # encodeur/décodeur appelé, dans n'importe quel fil
        precedents = rapidjson._params_pose(self._params_decodage())
        try:
            loaded = rapidjson.Decoder._decode(
                self, self.file_iter, chunk_size=self.chunk_size,
                ref_rang=self._ref_rang
            )
        except BaseException as error:
            if (isinstance(error, rapidjson.JSONDecodeError)
                    and error.__traceback__.tb_next is None):
                # levée par l'analyseur, en C : c'est le fichier. Une trame
                # python dessous : un constructeur qui lit lui-même du json,
                # donc une erreur de l'élément, comme les autres [API-28]
                defaut = self.file_iter.termine()
                if defaut:
                    raise rapidjson.JSONDecodeError(
                        defaut % self._ref_rang if self._ref_rang >= 0
                        else defaut) from None
                if error.args[0].endswith("The document is empty."):
                    raise StopIteration
                raise
            # classe non autorisée, constructeur en erreur... : finir de lire
            # ce maillon, l'appelant qui ravale l'erreur reprend au suivant.
            # Avant, l'itération s'arrêtait là, sans un mot [API-19]
            self.file_iter.passe_maillon()
            if self._ref_rang >= 0:
                self._ref_rang += 1
            if isinstance(error, StopIteration):
                # levé par un constructeur : passerait pour la fin de la liste
                raise RuntimeError("StopIteration raised while loading an"
                                   " element") from error
            raise
        finally:
            rapidjson._params_pose(precedents)
        rang = self._ref_rang
        if self.file_iter.in_simple and rang >= 0:
            # API-20 : ni virgule ni crochet derrière cette valeur simple, le
            # fichier s'arrête là. « 23 » est peut-être le début de « 234 »
            raise rapidjson.JSONDecodeError(
                self.file_iter.termine() % rang)
        if rang >= 0:
            # avant toute erreur de résolution : l'itération peut continuer
            self._ref_rang += 1
        if self.duplicates_to_replace:
            # le maillon a été écrit à sa PLACE dans le document : ses chemins
            # « $ref » partent de la racine du fichier (« root[3]['x'] »), et
            # c'est bien ce qu'il faut pour le relire en entier. Rendu seul, il
            # est sa propre racine : les ramener sur lui, comme le fait
            # `rebase_refs` pour une tranche chargée par l'index
            prefixe = "root[%d]" % rang
            for marqueur in self.duplicates_to_replace:
                interne = indexation._sous_chemin(marqueur["$ref"], prefixe)
                if interne is not None:
                    ref = RefEnAttente("root" + interne)
                    ref.attente = marqueur["$ref"].attente
                    marqueur["$ref"] = ref
                elif rang >= 0 and re.match(r"root(\[\d|$)",
                                            marqueur["$ref"]):
                    raise ValueError(
                        '{"$ref": "%s"} in element %d points to another'
                        " element of the list: iteration only has one element"
                        " at a time, load the whole list, or this element"
                        ' with load(file, path="%s")'
                        % (marqueur["$ref"], rang, prefixe))
            loaded = self._resolve_duplicates(loaded)
        return loaded


# le C prend en charge le protocole des __call__ (poussée amortie, attributs
# volatils, drapeaux du chemin rapide) : il lui faut les types et le module
# des paramètres globaux
rapidjson.register_serializejson(Encoder, Decoder, serialize_parameters)

# ----------------------------------------------------------------------------------------------------------------------------
# --- INTERNES -----------------------------------------------------------------------------------------------------
# ----------------------------------------------------------------------------------------------------------------------------


# moyenne mobile de décodage par maillon au-delà de laquelle l'itération
# engage le fil de lecture d'avance : en deçà, le va-et-vient de fils
# (~13 µs mesurés par maillon) mange le recouvrement possible ; au-delà,
# il en coûte au pire ~8 % quand rien ne recouvre (appelant sans travail),
# contre un décodage entièrement masqué quand l'appelant rend le GIL
# (entrées-sorties, numpy, décompression ≥ 1 Mio du pool). Sans fils,
# jamais engagé
_SEUIL_LECTURE_AVANCE = float("inf") if _SANS_FILS else 500e-6


class _LectureAvance:
    """Fil de lecture d'avance d'une itération (pendant, côté lecture, du fil
    d'écriture d'append) : décode le maillon SUIVANT pendant que l'appelant
    travaille sur le courant. Un seul maillon d'avance : __next__ rend le
    jeton au moment où il livre un maillon, ce qui autorise le décodage du
    suivant. Le fil ne tient le décodeur que par référence FAIBLE hors
    décodage : une itération abandonnée (break, itérateur jeté) laisse le
    décodeur mourir, son finaliseur réveille le fil qui se termine et ferme
    le fichier — pas de fuite de fil ni de descripteur."""

    def __init__(self, decodeur):
        self.resultats = queue.SimpleQueue()  # ("ok"|"exc"|"fin", charge)
        self.jeton = threading.Semaphore(1)   # 1 décodage d'avance autorisé
        self.stop = False
        self.file_iter = decodeur.file_iter   # pour fermer sans le décodeur
        self.fil = threading.Thread(
            target=self._boucle,
            args=(weakref.ref(decodeur),),
            daemon=True,
            name="serializejson-lecture-avance",
        )
        self.finalize = weakref.finalize(decodeur, self.arrete)
        self.fil.start()

    def arrete(self):
        self.stop = True
        self.jeton.release()

    def _boucle(self, ref):
        while True:
            self.jeton.acquire()
            if self.stop:
                break
            decodeur = ref()
            if decodeur is None:
                break
            try:
                # paramètres posés pour ce fil par _decode_maillon (FIL-4)
                maillon = decodeur._decode_maillon()
            except StopIteration as fin:
                self.resultats.put(("fin", fin))
                break
            except BaseException as erreur:
                self.resultats.put(("exc", erreur))
                del decodeur
                continue
            self.resultats.put(("ok", maillon))
            # aucune référence forte gardée entre deux décodages : c'est ce
            # qui permet au finaliseur du décodeur de nous réveiller
            del decodeur, maillon
        self.file_iter.close()  # idempotent (déjà fermé sur fin normale)


# types dans lesquels un marqueur {"$ref": ...} ne peut pas se trouver :
# inutile de les explorer
_leaf_types = (str, int, float, bool, type(None), bytes, bytearray, complex)


# --- CHIFFREMENT (encryption_key) ----------------------------------------------
#
# Un Encoder/Decoder construit avec une clé est une instance d'une SOUS-CLASSE
# de la classe demandée (même nom, isinstance préservé, sous-classes
# utilisateur comprises) qui ajoute le chiffrement : les instances sans clé
# gardent leurs méthodes d'origine, sans le moindre test de plus. Toutes les
# entrées publiques sont couvertes, l'appel direct encoder(obj) compris : un
# encodeur à clé ne rend JAMAIS de clair.
# Le document est chiffré ENTIER, en mémoire (format age, voir _encryption) :
# pas d'append, d'itération ni de chargement par chemin, et pas d'index, qui
# décrirait la structure du document.

_classes_chiffrantes = {}


def _classe_chiffrante(cls, mixin):
    if issubclass(cls, mixin):
        return cls
    sous_classe = _classes_chiffrantes.get(cls)
    if sous_classe is None:
        sous_classe = type(cls.__name__, (mixin, cls), {
            "__module__": cls.__module__, "__qualname__": cls.__qualname__})
        _classes_chiffrantes[cls] = sous_classe
    return sous_classe


class _EncodeurChiffre:
    __slots__ = ()

    def _chiffre(self, obj, fichier, return_bytes):
        self._applique_profil(fichier)
        clair = rapidjson.Encoder.__call__(self, obj, return_bytes=True)
        return _en_forme(clair, self.encryption_key,
                         self.encryption_in_base64, return_bytes)

    def __call__(self, obj, return_bytes=None, **kwargs):
        if kwargs:
            raise ValueError("encryption_key: use dump() to write an"
                             " encrypted document into a file")
        if return_bytes is None:
            return_bytes = self.return_bytes
        return self._chiffre(obj, False, return_bytes)

    def dumps(self, obj):
        return self._chiffre(obj, False, False)

    def dumpb(self, obj):
        return self._chiffre(obj, False, True)

    def dump(self, obj, file=None, close=True):
        file = self.file if file is None else _nom_de_fichier(file)
        self._append_reset()
        if isinstance(file, str):
            self._applique_profil(True)
            clair = rapidjson.Encoder.__call__(self, obj, return_bytes=True)
            # un dump en clair vers ce chemin peut être encore en vol dans
            # le fil d'écriture, index compris : il finirait APRÈS nous
            rapidjson.wait_writes()
            # absolu sans normaliser : « lien/../doc.json » n'est pas « doc.json »
            sidecar = os.path.join(os.getcwd(), indexation.chemin_sidecar(file))
            with _verrou_chemin(file):
                _verifie_retrait(sidecar)
                fp, voisin = _ouvre_chiffre(file)
                args = (clair, self.encryption_key, self.encryption_in_base64, fp,
                        voisin or None, self.durable, sidecar)
                if self.disk_write_mode == "blocking":
                    _ecrit_chiffre(*args)
                else:
                    # comme en clair, dump rend la main sans attendre le disque :
                    # chiffrement ET écriture partent au fil des dumps chiffrés
                    _differe_chiffre(args, file)
            return
        texte = isinstance(file, io.TextIOBase)
        file.write(self._chiffre(obj, True, not texte))
        if close:
            file.close()

    def append(self, obj, file=None, close=False):
        raise ValueError("encryption_key: an encrypted document is written"
                         " as a whole, append is not supported")


# Dumps chiffrés vers un chemin, en "fast_release" : le fichier est ouvert
# (donc créé, tronqué, ses erreurs levées) PAR dump, comme en clair ; le
# chiffrement et l'écriture partent à UN fil, dans l'ordre des dumps. Le
# chiffrement (libsodium, en C) rend le GIL : l'appelant continue pendant ce temps.
# _attend_ecritures remplace rapidjson.wait_writes partout où l'on attend.
_chiffres_en_vol = deque()  # (chemin réel, futur)
_executeur_chiffre = None


def _en_forme(clair, cle, base64, return_bytes):
    # encryption_in_base64 : None suit la sortie (armure pour un str, binaire
    # pour des octets) ; True donne l'armure partout, en octets ASCII au
    # besoin ; False le binaire, qu'un str ne peut pas porter
    if base64 is None:
        base64 = not return_bytes
    elif not base64 and not return_bytes:
        raise ValueError("encryption_in_base64=False: a binary encrypted"
                         " document can't be text, use dumpb() or a binary"
                         " file")
    sortie = _encryption.encrypt(clair, cle, armor=base64)
    return sortie.encode("ascii") if base64 and return_bytes else sortie


def _ecrit_chiffre(clair, cle, base64, fp, voisin=None, durable=False,
                   sidecar=None):
    try:
        fp.write(_en_forme(clair, cle, base64, True))
        if voisin is not None:
            _pose_voisin(fp, voisin, durable)
    except BaseException:
        try:
            fp.close()  # disque plein : relève la même erreur
        except OSError:
            pass
        if voisin is not None:
            _jette_voisin(voisin)
        raise
    fp.close()
    # l'index d'un document en clair précédent décrirait sa structure ; retiré
    # APRÈS le renommage : un échec laisse l'original avec son index (DAT-17)
    if sidecar is not None:
        try:
            os.remove(sidecar)
        except OSError:
            # absent, ou nom trop long pour avoir jamais existé
            if os.path.lexists(sidecar):
                raise


# DAT-11 : un verrou par chemin réel, tenu de l'ouverture du voisin jusqu'à
# ce que son écrivain l'ait pris (rendu dès que plus personne ne l'attend)
_verrous_chemins = {}
_verrou_verrous = threading.Lock()


class _verrou_chemin:
    __slots__ = ("cle", "verrou")

    def __init__(self, file):
        self.cle = os.path.realpath(file)

    def __enter__(self):
        with _verrou_verrous:
            entree = _verrous_chemins.get(self.cle)
            if entree is None:
                entree = _verrous_chemins[self.cle] = [threading.RLock(), 0]
            entree[1] += 1
        self.verrou = entree[0]
        self.verrou.acquire()

    def __exit__(self, *exc):
        self.verrou.release()
        with _verrou_verrous:
            entree = _verrous_chemins.get(self.cle)
            if entree is None or entree[0] is not self.verrou:
                # DAT-27 : l'enfant d'un fork a reçu une table neuve
                return
            entree[1] -= 1
            if entree[1] == 0:
                del _verrous_chemins[self.cle]


_numeros_voisins = itertools.count()
# dernier voisin ouvert par ce processus pour chaque cible (chemin réel)
_derniers_voisins = {}


def _nom_voisin(nom):
    # « .<nom>.<pid>.<n>.sj-tmp » : UNIQUE, jamais celui d'un autre dump ou
    # d'un autre processus (un nom fixe laissait un dump effacer le voisin
    # d'un autre encore en vol, puis renommer un fichier incomplet). Au-delà
    # de NAME_MAX (255 octets), un nom court tiré du nom de la cible
    suffixe = ".%d.%d.sj-tmp" % (os.getpid(), next(_numeros_voisins))
    voisin = "." + nom + suffixe
    if len(os.fsencode(voisin)) > 255:
        import hashlib
        voisin = (".sj-" + hashlib.sha1(os.fsencode(nom)).hexdigest()[:20]
                  + suffixe)
    return voisin


def _apres_fork_enfant():
    # 3 : un verrou tenu par un fil du parent ne serait jamais rendu ici
    global _verrou_verrous
    _verrou_verrous = threading.Lock()
    _verrous_chemins.clear()
    _derniers_voisins.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_apres_fork_enfant)


def _rename_interdit(dossier, st):
    # dossier « sticky » (/tmp) : seuls root et les propriétaires du fichier
    # ou du dossier y remplacent un fichier, même inscriptible par tous
    if not hasattr(os, "geteuid"):
        return False
    moi = os.geteuid()
    if moi == 0 or st.st_uid == moi:
        return False
    parent = os.stat(dossier or os.curdir)
    return bool(parent.st_mode & stat.S_ISVTX) and parent.st_uid != moi


def _verifie_retrait(sidecar):
    # un index en clair que l'on ne pourra pas retirer resterait à côté du
    # document chiffré : le dire AVANT d'écrire, l'original intact
    try:
        st = os.lstat(sidecar)
    except OSError:
        return
    dossier = os.path.dirname(sidecar)
    if not os.access(dossier, os.W_OK) or _rename_interdit(dossier, st):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), sidecar)


def _ouvre_chiffre(file):
    """Ouvre de quoi écrire le document entier destiné au chemin `file`.

    Rend (fp, voisin) : voisin vaut (chemin du voisin, cible) quand fp écrit
    un voisin à renommer sur la cible (DAT-11), None quand fp écrit la cible
    elle-même (fichier ordinaire dans un dossier où l'on ne peut pas créer),
    False quand la cible n'est pas un fichier ordinaire (FIFO, périphérique :
    écrite directement, sans index). L'appelant tient _verrou_chemin(file).
    """
    # un dump chiffré vers ce même chemin encore en vol écrit dans le fichier
    # que l'on va remplacer : il se pose d'abord
    cible = os.path.realpath(file)
    if _chiffres_en_vol and any(c == cible for c, _ in list(_chiffres_en_vol)):
        _attend_chiffres()
    if (file.startswith("/dev/") or file.endswith(os.sep)
            or (os.altsep and file.endswith(os.altsep))):
        # /dev/stdout, /dev/fd/N : le chemin réel d'un tube est
        # /proc/PID/fd/pipe:[N], où rien ne se crée, et renommer sur un
        # stdout redirigé remplacerait son inode ; « a.json/ » : realpath
        # avale le séparateur. Écrits en place, sans index, comme avant
        return open(file, "wb"), False
    try:
        st = os.stat(cible)
    except FileNotFoundError:
        st = None
    if st is not None:
        if stat.S_ISDIR(st.st_mode):
            raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR),
                                    file)
        if not stat.S_ISREG(st.st_mode):
            return open(file, "wb"), False
        # le renommage passerait outre un fichier en lecture seule
        if not os.access(cible, os.W_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES),
                                  file)
    dossier, nom = os.path.split(cible)
    en_place = st is not None and _rename_interdit(dossier, st)
    voisin = os.path.join(dossier, _nom_voisin(nom))
    precedent = _derniers_voisins.get(cible)
    if (precedent is not None and os.path.lexists(precedent)
            or rapidjson._index_en_vol(cible)):
        # un dump de ce processus vers ce chemin est encore en vol : il se
        # pose d'abord, pour que le dernier dump soit le dernier renommé —
        # et son index avec lui, rangé APRÈS le renommage (DAT-18)
        _attend_ecritures()
    if en_place:
        # rien ne signale un dump en place encore en vol : les attendre tous,
        # « wb » tronquerait le fichier sous l'écrivain précédent
        _attend_ecritures()
        # sans O_CREAT : fs.protected_regular le refuse dans un tel dossier
        return open(file, "wb", opener=lambda chemin, drapeaux: os.open(
            chemin, drapeaux & ~os.O_CREAT)), None
    try:
        fp = open(voisin, "xb")
    except FileExistsError:
        raise
    except OSError as e:
        if st is not None and not isinstance(e, PermissionError):
            raise
        # dossier où l'on ne peut pas créer (cible inscriptible), ou cible
        # absente là où le voisin échoue : écrite en place, comme avant (sans
        # la garde DAT-11) ; l'erreur naturelle remonte s'il y en a une
        _attend_ecritures()
        return open(file, "wb"), None
    if len(_derniers_voisins) >= 256:
        # une entrée par chemin distinct : ne garder que les voisins en vol
        for c, v in list(_derniers_voisins.items()):
            if not os.path.lexists(v):
                del _derniers_voisins[c]
    _derniers_voisins[cible] = voisin
    if st is not None:
        try:
            os.chmod(voisin, stat.S_IMODE(st.st_mode))
        except OSError:
            pass
        if hasattr(os, "geteuid") and st.st_uid != os.geteuid():
            # root réécrivant le fichier d'un autre : il le lui laisse
            try:
                os.chown(voisin, st.st_uid, st.st_gid)
            except OSError:
                pass
    return fp, (voisin, cible)


def _pose_voisin(fp, voisin, synchronise):
    # renommage fait par python (voie chiffrée, flux sans descripteur)
    fp.flush()
    if synchronise:
        # durable : un échec du vidage remonte, l'original reste en place
        try:
            getattr(os, "fdatasync", os.fsync)(fp.fileno())
        except OSError as e:
            if e.errno not in (errno.EINVAL, errno.ENOTSUP):
                raise
    os.replace(*voisin)


def _jette_voisin(voisin):
    try:
        os.unlink(voisin[0])
    except OSError:
        pass


def _differe_chiffre(args, file):
    global _executeur_chiffre
    if _SANS_FILS:
        return _ecrit_chiffre(*args)
    if _executeur_chiffre is None:
        from concurrent.futures import ThreadPoolExecutor
        _executeur_chiffre = ThreadPoolExecutor(1, "serializejson-chiffre")
    _chiffres_en_vol.append(
        (os.path.realpath(file),
         _executeur_chiffre.submit(_ecrit_chiffre, *args)))


def _attend_chiffres():
    # attendre PUIS retirer (FIL-6) : un fil qui retirait d'abord laissait un
    # second fil repartir sans attendre l'écriture encore en vol ; l'erreur
    # revient au seul fil qui retire l'élément
    erreur = None
    for element in list(_chiffres_en_vol):
        e = element[1].exception()
        try:
            _chiffres_en_vol.remove(element)
        except ValueError:
            continue
        if e is not None and erreur is None:
            erreur = e
    if erreur is not None:
        raise erreur


def _chiffres_apres_fork():
    # FIL-1 : l'enfant n'hérite pas du fil de chiffrement ; il n'attend pas
    # les écritures chiffrées en vol du parent, qui les pose lui-même
    global _executeur_chiffre
    _executeur_chiffre = None
    _chiffres_en_vol.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_chiffres_apres_fork)


def _attend_ecritures():
    rapidjson.wait_writes()
    if _chiffres_en_vol:
        _attend_chiffres()


class _DecodeurChiffre:
    __slots__ = ()

    def __call__(self, json, *args, **kwargs):
        return super().__call__(
            _encryption.decrypt(json, self.encryption_key), *args, **kwargs)

    def load(self, file=None, obj=None, path=None):
        if path is not None:
            raise ValueError("encryption_key: an encrypted document is read"
                             " as a whole, path is not supported")
        _attend_ecritures()
        file = self.file if file is None else _nom_de_fichier(file)
        if not isinstance(file, str):
            if file is None:
                raise ValueError('Decoder.load need a "file" path/file'
                                 ' argument')
            return self._appel(file.read(), obj)
        if not os.path.exists(file):
            if self.default_value is no_default_value:
                raise FileNotFoundError(
                    errno.ENOENT, os.strerror(errno.ENOENT), file)
            return self.default_value
        # les octets BRUTS : ni détection d'encodage ni queue d'index ôtée,
        # tout octet ajouté au fichier doit faire échouer l'authentification
        with open(file, "rb") as fp:
            loaded = self._appel(fp.read(), obj)
        if self.add_jsonpath:
            _pose_jsonpath(loaded, file)
        _retiens_chemin(loaded, file)
        return loaded

    def __iter__(self):
        raise ValueError("encryption_key: an encrypted document is read as a"
                         " whole, iteration is not supported")


def _replace_ref_placeholders(root, placeholders, autres=()):
    # Remplace en place, dans les dicts, listes, attributs et slots de l'arbre
    # chargé, les marqueurs {"$ref": ...} (clé : id du marqueur) par leur cible.
    # Parcours itératif (pas de limite de récursion) protégé des cycles.
    # Un tuple qui contient un marqueur est refait, puis remplacé à son tour :
    # rend la racine, qui peut être ce tuple [DAT-26]. `autres` : départs que la
    # racine n'atteint qu'après remplacement [DAT-55]
    tuples = []
    _parcourt_ref_placeholders([root, *autres], placeholders, tuples)
    if any(id(value) in placeholders for node in tuples for value in node):
        refaits = _refait_tuples(tuples, placeholders)
        for id_, cible in placeholders.items():
            placeholders[id_] = refaits.get(id(cible), cible)
        placeholders.update(refaits)
        _parcourt_ref_placeholders(
            [placeholders.get(id(root), root), *refaits.values()],
            placeholders, [])
        root = placeholders.get(id(root), root)
    return root


def _refait_tuples(tuples, placeholders):
    # {id(tuple): tuple neuf} pour ceux qui mènent à un marqueur sans passer
    # par un conteneur modifiable, les plus profonds d'abord
    refaits = {}
    finis = set()
    en_cours = set()
    for depart in tuples:
        pile = [depart]
        while pile:
            node = pile[-1]
            if id(node) in finis:
                pile.pop()
                continue
            valeurs = [placeholders.get(id(v), v) for v in node]
            reste = [v for v in valeurs
                     if isinstance(v, tuple) and id(v) not in finis]
            if reste and id(node) not in en_cours:
                en_cours.add(id(node))
                pile += reste
                continue
            if reste:
                raise ValueError(
                    '{"$ref": ...} : a tuple can\'t contain itself directly')
            valeurs = [refaits.get(id(v), v) for v in valeurs]
            if any(a is not b for a, b in zip(valeurs, node)):
                neuf = tuple.__new__(type(node), valeurs)
                if getattr(node, "__dict__", None):
                    neuf.__dict__.update(node.__dict__)
                refaits[id(node)] = neuf
            finis.add(id(node))
            pile.pop()
    return refaits


def _parcourt_ref_placeholders(stack, placeholders, tuples):
    from types import ModuleType, FunctionType, BuiltinFunctionType

    visited = set()
    while stack:
        node = stack.pop()
        id_node = id(node)
        if id_node in visited:
            continue
        visited.add(id_node)
        type_node = type(node)
        if type_node is dict or type_node is dotdict:
            for key, value in node.items():
                replacement = placeholders.get(id(value))
                if replacement is not None:
                    node[key] = replacement
                elif type(value) not in _leaf_types:
                    stack.append(value)
        elif type_node is list:
            for index, value in enumerate(node):
                replacement = placeholders.get(id(value))
                if replacement is not None:
                    node[index] = replacement
                elif type(value) not in _leaf_types:
                    stack.append(value)
        elif type_node is tuple:
            # immuable : refait par l'appelant s'il contient un marqueur
            tuples.append(node)
            for value in node:
                if type(value) not in _leaf_types and id(value) not in placeholders:
                    stack.append(value)
        elif isinstance(node, (type, ModuleType, FunctionType, BuiltinFunctionType)):
            # ne pas se promener dans les classes, modules et fonctions :
            # aucun marqueur ne peut s'y trouver
            continue
        else:
            # deque, héritiers de dict et de list (OrderedDict, defaultdict…) :
            # leur contenu ne se voit ni dans __dict__ ni dans les slots
            if isinstance(node, dict):
                contenu = list(dict.items(node))
            elif isinstance(node, (list, deque)):
                contenu = list(enumerate(node))
            else:
                contenu = ()
                if isinstance(node, tuple):     # namedtuple
                    tuples.append(node)
                    stack.extend(value for value in node
                                 if type(value) not in _leaf_types
                                 and id(value) not in placeholders)
            for key, value in contenu:
                replacement = placeholders.get(id(value))
                if replacement is not None:
                    node[key] = replacement
                elif type(value) not in _leaf_types:
                    stack.append(value)
            node_dict = getattr(node, "__dict__", None)
            if type(node_dict) is dict:
                # le __dict__ entier peut être un marqueur {"$ref": ...}
                # différé (clé "__dict__" assignée par instance())
                replacement = placeholders.get(id(node_dict))
                # node : ce dict est l'enveloppe de node, devenue la sienne
                if replacement is not None and replacement is not node:
                    node.__dict__ = replacement
                    node_dict = replacement
                stack.append(node_dict)
            if hasattr(type(node), "__slots__"):
                for slot in slots_from_class(type_node):
                    if hasattr(node, slot):
                        value = getattr(node, slot)
                        replacement = placeholders.get(id(value))
                        if replacement is not None:
                            setattr(node, slot, replacement)
                        elif type(value) not in _leaf_types:
                            stack.append(value)


def _reference_hors_document(inst):
    return ValueError(
        "serializejson : Reference to an object that is not in "
        f"the document (type {type(inst.obj).__name__}) — it must "
        "be serialized before being referenced")


class dotdict(dict):
    """dot notation access to dictionary attributes"""

    def __getattr__(self, attr):
        try:
            return self[attr]
        except KeyError:
            raise AttributeError()

    __setattr__ = dict.__setitem__
    __delattr__ = dict.__delitem__


class _ObjetEnDotdict(dotdict):
    # objet de classe non autorisée lu avec dotdict=True : se réécrit tel
    # qu'il a été lu, sa clé __class__ n'est pas échappée (DAT-16)
    pass


def bool_or_set(value):
    if value is None:
        return set()
    if isinstance(value, (bool, set)):
        return value
    if isinstance(value, (list, tuple)):
        return set(value)
    else:
        raise TypeError


def bool_or_dict(value):
    if value is None:
        return dict()
    if isinstance(value, (bool, dict)):
        return value
    if isinstance(value, (set, list, tuple)):
        return {key: True for key in value}
    else:
        raise TypeError


# décodage des clés non-str : un Décodeur PAR THREAD, réutilisé (en
# construire un par clé — l'ancien loads(key) — coûtait 6 à 9 µs par clé,
# l'essentiel du x66 mesuré sur les dicts à clés spéciales), et chemins
# directs pour les clés scalaires, qui évitent le parseur complet
_decodeur_de_cles = threading.local()


_chemin_cle = indexation.chemin_cle


def _decode_cle(key, decodeur=None):
    premier = key[0] if key else ""
    if premier == "'":
        if key.endswith("'"):
            return key[1:-1]
    elif premier == "b":
        if key.endswith("'"):
            if key.startswith("b'"):
                return key[2:-1].encode("ascii_printables")
            if key.startswith("b64'"):
                return b64decode(key[4:])
    elif key == "true":
        return True
    elif key == "false":
        return False
    elif premier.isdigit() or premier in "-NI":
        # nombres (int, float, NaN, Infinity) : mêmes résultats que le
        # parseur — l'encodeur a produit ces clés par dumps, formes
        # canoniques garanties
        try:
            return int(key)
        except ValueError:
            try:
                return float(key)
            except ValueError:
                pass
    if decodeur is None:
        decodeur = getattr(_decodeur_de_cles, "instance", None)
        if decodeur is None:
            decodeur = _decodeur_de_cles.instance = Decoder()
    try:
        key = decodeur(key)
    except rapidjson.JSONDecodeError:
        # pas du json : une clé str ordinaire
        return key
    # toute autre erreur (classe non autorisée...) remonte : avant, la clé
    # restait silencieusement une chaîne [SEC-8]
    if type(key) is list:
        return tuple(key)
    return key


def dict_non_str_keys(dict_):
    d = dict()
    del dict_["__class__"]
    for key, value in dict_.items():
        d[_decode_cle(key)] = value
    return d


# branchement du repli par clé pour le décodage C (voir Decoder)
def _decode_cle_exotique(self, key):
    # clé exotique d'un dict à clés non-str, décodée sous les MÊMES
    # authorized_classes que le document [SEC-8]
    sous = self.__dict__.get("_decodeur_cles")
    if sous is None or sous.unauthorized_classes_as_dict != self.unauthorized_classes_as_dict:
        sous = self._decodeur_cles = Decoder(
            authorized_classes=list(self._authorized_classes_strs),
            unauthorized_classes_as_dict=self.unauthorized_classes_as_dict)
    decodee = _decode_cle(key, sous)
    try:
        hash(decodee)
    except TypeError:
        # unauthorized_classes_as_dict : la classe non autorisée devient un
        # dict, inutilisable en clé — la clé reste son texte, comme avant
        return key
    return decodee


Decoder._decode_cle_exotique = _decode_cle_exotique


# nombre JSON exact (la sonde d'échappement des clés s'y réfère : underscores
# et formes python non-json comme .5 ou +5 NE matchent PAS, fidèle à loads)
_cle_nombre_json = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")


# recettes privées des sets pour la branche recette C de l'encodeur : les
# éléments à PLAT en position __init__ (le C écrit les éléments de la
# séquence, ce qui rend exactement la forme déballée — remove_add_braces —
# du chemin Python)
def _recette_set(inst):
    return "set", list(inst), None


def _recette_frozenset(inst):
    return "frozenset", list(inst), None


# noms PORTEURS d'une enveloppe d'objet : un attribut ainsi nommé ne peut
# pas être aplati à côté de l'étiquette (il l'écraserait au rechargement) —
# l'état part alors sous "__state__".
_reserved_state_keys = frozenset(
    ("__class__", "__init__", "__new__", "__state__", "__items__",
     "__dict__", "$ref")
)


def _state_has_reserved_key(state):
    return not _reserved_state_keys.isdisjoint(state)


def all_keys_are_str(dict_):
    for key in dict_:
        if type(key) != str:
            return False
    return True


if use_numpy:
    _numpy_float_dtypes = set(
        (numpy.dtype("float16"), numpy.dtype("float32"), numpy.dtype("float64"))
    )
    # dtypes que rapidjson.ArrayRows sait écrire directement depuis le buffer
    _array_rows_dtype_chars = frozenset("bhilqBHILQfd?")

    _numpy_types = set(
        (
            numpy.bool_,
            numpy.int8,
            numpy.int16,
            numpy.int32,
            numpy.int64,
            numpy.uint8,
            numpy.uint16,
            numpy.uint32,
            numpy.uint64,
            numpy.float16,
            numpy.float32,
            numpy.float64,
        )
    )
    _numpy_float_types = set(
        (
            numpy.float16,
            numpy.float32,
            numpy.float64,
        )
    )
    _numpy_int_types = set(
        (
            numpy.int8,
            numpy.int16,
            numpy.int32,
            numpy.int64,
            numpy.uint8,
            numpy.uint16,
            numpy.uint32,
            numpy.uint64,
        )
    )

    _numpy_dtypes_to_python_types = {numpy.bool_: bool}
    for numpy_type in _numpy_int_types:
        _numpy_dtypes_to_python_types[numpy_type] = int
    for numpy_type in _numpy_float_types:
        _numpy_dtypes_to_python_types[numpy_type] = float
else:
    _numpy_types = set()


NoneType = type(None)
remove_add_braces = {
    "set",
    "frozenset",
    "tuple",
    "collections.OrderedDict",
    "collections.Counter",
}


def _close_for_append(fp, indent):
    if indent is None:
        try:
            fp.write(b"]")
        except TypeError:
            fp.write("]")
    else:
        try:
            fp.write(b"\n]")
        except TypeError:
            fp.write("\n]")


def _append_indent_unit(indent):
    return " " * indent if isinstance(indent, int) else indent


class _AppendIndenter:
    # décale d'un niveau chaque ligne de l'élément appendé (depuis le
    # 04/08/2026) : les octets du fichier restent IDENTIQUES à la
    # sérialisation directe de la liste complète. Sûr : dans du JSON, un
    # saut de ligne réel n'existe que dans la mise en forme (jamais dans le
    # contenu des chaînes, où il est échappé en \\n)
    def __init__(self, fp, unit):
        self._fp = fp
        self._unit = unit
        self._unit_bytes = unit.encode()

    def write(self, data):
        if isinstance(data, bytes):
            return self._fp.write(
                data.replace(b"\n", b"\n" + self._unit_bytes)
            )
        return self._fp.write(data.replace("\n", "\n" + self._unit))

    def __getattr__(self, name):
        return getattr(self._fp, name)


def _wrap_append_indent(fp, indent):
    if indent is None:
        return fp
    return _AppendIndenter(fp, _append_indent_unit(indent))


@contextlib.contextmanager
def _relecture(fp, chemin=None):
    # un flux ouvert en écriture seule ("ab", "wb") se relit par son chemin,
    # s'il mène toujours au même fichier [API-27]
    if not isinstance(fp, _FLUX_A_DESCRIPTEUR) or fp.readable():
        yield fp
        return
    chemin = chemin or fp.name
    if isinstance(chemin, int):     # os.fdopen : pas de chemin, open() fermerait
        yield fp                    # le descripteur de l'appelant
        return
    fp.flush()
    with open(chemin, "rb") as lecteur:
        if not os.path.samestat(os.fstat(lecteur.fileno()),
                                os.fstat(fp.fileno())):
            raise OSError("file replaced")
        yield lecteur


def _open_for_append(fp, indent, queue=True):
    """Ouvre le fichier et le place là où le prochain maillon s'écrit.

    Rend `(fp, vide)` : `vide` dit que la liste n'avait aucun maillon, seul
    cas où l'appelant connaisse le RANG de ce qu'il ajoute — donc où il puisse
    en tenir l'index sans relire le document.

    `queue` fait chercher une queue d'index de la forme "comment" : elle est
    retirée avant d'ajouter, sans quoi le document ne finirait plus par « ] »
    et l'append échouerait. Inutile aux appends suivants, la queue ne pouvant
    revenir tant que la liste n'est pas refermée.
    """
    length = 0
    remove_last_square_close = True
    if isinstance(fp, str):
        path = fp
        if os.path.exists(path):
            fp = open(path, "rb+")
            # detect encoding
            bytes_ = fp.read(3)
            len_bytes = len(bytes_)
            if len_bytes:
                if bytes_[0] == 0:
                    if bytes_[1] == 0:
                        fp = open(path, "r+", encoding="utf_32_be")
                    else:
                        fp = open(path, "r+", encoding="utf_16_be")
                elif len_bytes > 1 and bytes_[1] == 0:
                    if len_bytes > 2 and bytes_[2] == 0:
                        fp = open(path, "r+", encoding="utf_32_le")
                    else:
                        fp = open(path, "r+", encoding="utf_16_le")
            # remove last ]
            remove_last_square_close = True

        else:
            fp = open(path, "wb+")  # pour test_iterator.py
            remove_last_square_close = False
    elif fp is None:
        raise Exception("Incorrect file (file, str ou unicode)")
    if remove_last_square_close:
        if queue:
            _tronque_queue_index(fp)
        fp.seek(0, 2)
        length = fp.tell()
        if length == 1:
            fp.close()
            raise Exception("serializejson can append only to serialized lists")
        if length >= 2:
            with _relecture(fp) as lecteur:
                lecteur.seek(-1, 2)  # va sur le dernier caractère
                lastcChar = lecteur.read(1)
                lecteur.seek(-2, 2)
                beforlastcChar = lecteur.read(1)
            if lastcChar in (b"]", "]"):
                if beforlastcChar in (b"\n", "\n"):
                    fp.seek(-2, 2)
                else:
                    fp.seek(-1, 2)  # va sur le dernier caractère
                fp.truncate()
            else:
                fp.close()
                raise Exception("serializejson can append only to serialized lists")

    # ce qui reste du document une fois le crochet fermant retiré : « [ » seul
    # veut dire une liste sans aucun maillon, donc un prochain maillon de rang 0
    vide = length == 0 or fp.tell() <= 1
    if length == 0:
        if indent is None:
            fp.write(b"[")
        else:
            fp.write(b"[\n" + _append_indent_unit(indent).encode())
    elif length == 2 and indent is not None:
        # « [] » : même mise en forme que la liste écrite d'un coup
        fp.write(b"\n" + _append_indent_unit(indent).encode())
    elif length > 2:
        if indent is None:
            try:
                fp.write(b",")
            except TypeError:
                fp.write(",")
        else:
            unit = _append_indent_unit(indent)
            try:
                fp.write(b",\n" + unit.encode())
            except TypeError:
                fp.write(",\n" + unit)
    return fp, vide


def _bornes_maillons(fp, garde=-1):
    """(nombre de maillons, début du dernier, sa fin) d'une liste json écrite.

    `garde` arrête le compte à ce nombre de maillons. Un maillon inachevé en
    fin de fichier n'est pas compté.

    Sans rien désérialiser : la machine à états du découpage incrémental —
    `_scan_appended`, celle qui sert déjà au Decoder à rendre les éléments un
    par un — donne les bornes de chaque élément de premier niveau. Elle rend
    `ret_start == -1` au crochet qui referme la liste, et lève `shedule_break`
    à chaque fin d'élément ; un élément à cheval sur deux tampons est rendu en
    plusieurs morceaux, d'où le `courant` qui n'en retient que le premier.

    Ne sert qu'à rattraper un maillon écrit sans connaître son rang, ou
    interrompu par une exception (voir `Encoder.append`) : c'est un balayage complet du fichier.
    """
    fp.flush()
    fp.seek(0)
    etat = (False, 0, 0, False, False, False)
    combien = 0
    dernier = fin = -1
    courant = -1
    base = 0
    while True:
        tampon = fp.read(1 << 16)
        if not tampon:
            return combien, dernier, fin
        depuis = 0
        while True:
            (debut, bout, *etat, depuis, coupe) = rapidjson._scan_appended(
                tampon, depuis, *etat)
            if debut < 0:
                return combien, dernier, fin
            if courant < 0:
                courant = base + debut
            if coupe:
                combien += 1
                dernier = courant
                fin = base + bout
                courant = -1
                if combien == garde:
                    return combien, dernier, fin
            if depuis == 0:
                break
        base += len(tampon)


def _tronque_queue_index(fp):
    # un index rangé en "comment" ajoute une ligne DERRIÈRE le document : le
    # fichier ne finit plus par « ] » et l'append le refusait. La queue est
    # retirée, l'index qu'elle porte devenant faux dès le maillon suivant
    chemin = getattr(fp, "name", None)
    if not isinstance(chemin, str):
        return
    fp.flush()
    queue = rapidjson._index_queue(chemin)
    if queue is not None:
        fp.seek(queue[0])
        fp.truncate()


def _open_with_good_encoding(path):
    # https://stackoverflow.com/questions/4990095/json-specification-and-usage-of-bom-charset-encoding/38036753
    fp = open(path, "rb")
    bytes_ = fp.read(3)
    fp.seek(0)
    len_bytes = len(bytes_)
    if len_bytes:
        if (
            bytes_ == b"\xef\xbb\xbf"
        ):  # normalement ne devrait pas arriver les json ne devraient jamais commencer par un BOM , mais parfoit si le fichier à été créer à la main dans un editeur de text, il peut y'en avoir un (exemple : personnel.json ).
            fp = open(path, "r", encoding="utf_8_sig")
        elif bytes_[0] == 0:
            if bytes_[1] == 0:
                fp = open(path, "r", encoding="utf_32_be")
            else:
                fp = open(path, "r", encoding="utf_16_be")
        elif len_bytes > 1 and bytes_[1] == 0:
            if len_bytes > 2 and bytes_[2] == 0:
                fp = open(path, "r", encoding="utf_32_le")
            else:
                fp = open(path, "r", encoding="utf_16_le")
    return fp


class _UpdatableClasses(set):
    # noms qualifiés des classes à mettre à jour en place, ET les classes
    # elles-mêmes : le nom écrit dans un json peut différer de celui que bâtit
    # class_str_from_class (un greffon Qt écrit "QtWidgets.QSpinBox" là où la
    # classe se nomme "PySide6.QtWidgets.QSpinBox") — un nom absent est
    # résolu en classe avant de conclure
    def __init__(self, updatables):
        super().__init__()
        self.classes = set()
        for updatable in updatables or ():
            if isinstance(updatable, str):
                self.add(updatable)
                try:
                    self.classes.add(class_from_class_str(updatable))
                except Exception:
                    pass
            else:
                self.add(class_str_from_class(updatable))
                self.classes.add(updatable)

    def __contains__(self, class_str):
        if set.__contains__(self, class_str):
            return True
        if not self.classes or not isinstance(class_str, str):
            return False
        try:
            cls = constructors[class_str]
        except KeyError:
            try:
                cls = class_from_class_str(class_str)
            except Exception:
                return False
        return cls in self.classes


_ABSENT = object()

_ARGS_LUS = object()     # clé d'un marqueur de Decoder._materialize
_ARGS_INCOMPLETS = (
    "cannot create '%s': it is contained in its own constructor arguments,"
    " and was needed before they were all read")


def _refuse_args_en_attente(class_str, args):
    # un renvoi pas encore suivi, seul argument du constructeur, serait pris
    # pour des arguments nommés ; même message que SJ_ARGS_EN_ATTENTE (C) [DAT-53]
    if type(args) is dict and len(args) == 1:
        ref = args.get("$ref")
        if type(ref) is RefEnAttente:
            raise TypeError(
                "cannot create '%s': its constructor needs the object at"
                ' "%s", which is not created yet (an object contained in its'
                " own constructor arguments cannot be loaded)"
                % (class_str, ref))
_noms_arguments_cache = {}


def _etat_brut(objet, slots):
    # (attributs, valeurs des __slots__ remplis), lus par les descripteurs
    pleins = {}
    for slot in slots:
        try:
            pleins[slot] = slot.__get__(objet)
        except AttributeError:
            pass
    return dict(getattr(objet, "__dict__", ())), pleins


def _pose_etat_brut(objet, slots, etat, efface=False):
    # même sur un objet figé (dataclass frozen) ; efface : ce que `etat` n'a
    # pas est retiré
    attributs, pleins = etat
    if hasattr(objet, "__dict__"):
        if efface:
            objet.__dict__.clear()
        objet.__dict__.update(attributs)
    for slot in slots:
        if slot in pleins:
            slot.__set__(objet, pleins[slot])
        elif efface:
            try:
                slot.__delete__(objet)
            except AttributeError:
                pass


def _conteneur_plein(live):
    # dérivé de dict, de list ou de deque qui a des éléments : jamais adopté
    # (règle et raison : SjConteneurPlein, rapidjson.cpp) [DAT-34]
    # taille réelle, comme le C, même si la classe redéfinit __len__
    if isinstance(live, dict):
        return dict.__len__(live) > 0
    if isinstance(live, list):
        return list.__len__(live) > 0
    return isinstance(live, deque) and len(live) > 0


def _noms_arguments(cls):
    # noms des paramètres positionnels du constructeur (self exclu, arrêt au
    # premier *args ou mot-clé seul), None si la signature est illisible
    try:
        return _noms_arguments_cache[cls]
    except KeyError:
        pass
    try:
        parametres = list(inspect.signature(cls).parameters.values())
    except Exception:
        noms = None
    else:
        noms = []
        for p in parametres:
            if p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
                break
            noms.append(p.name)
        noms = tuple(noms)
    _noms_arguments_cache[cls] = noms
    return noms


def _egaux(a, b):
    # identité pour les objets, == pour les valeurs figées ; une comparaison
    # qui ne rend pas un booléen net compte pour différente
    if a is b:
        return True
    if type(a) is not type(b) or _modifiable(b):
        return False
    try:
        return bool(a == b)
    except Exception:
        return False


def _memes_arguments(vivant, args, slot):
    # `args` égalent-ils ceux que le réducteur du vivant rend lui-même ?
    try:
        # arguments de __new__ : sixième élément
        vivants = tuple_from_instance(vivant)[5 if slot == 1 else 1]
    except Exception:
        return False
    if isinstance(args, dict):
        return (isinstance(vivants, dict) and vivants.keys() == args.keys()
                and all(_egaux(vivants[nom], args[nom]) for nom in args))
    return (isinstance(vivants, (list, tuple)) and len(vivants) == len(args)
            and all(map(_egaux, vivants, args)))


def _modifiable(valeur):
    if isinstance(valeur, (tuple, frozenset)):
        return any(map(_modifiable, valeur))
    return (isinstance(valeur, (list, dict, set, deque, bytearray, ndarray))
            or hasattr(valeur, "__dict__") and not callable(valeur))


def _inscriptible(live, nom):
    # l'attribut `nom` peut-il être affecté sans lever ? property sans
    # setter : non ; autre descripteur de données : oui ; sinon il faut un
    # __dict__ d'instance
    descripteur = inspect.getattr_static(type(live), nom, None)
    if isinstance(descripteur, property):
        return descripteur.fset is not None
    if hasattr(type(descripteur), "__set__"):
        return True
    return hasattr(live, "__dict__")


def _descend(live, key):
    # un pas de la chaîne des clés sur les objets vivants (mode rehydrate) ;
    # une clé '~…' est un lecteur virtuel posé par un greffon ; une liste
    # [slot, classe] (un tuple serait une clé de dict) reste sur place si
    # l'objet est de cette classe exacte (parent adopté : ses arguments de
    # constructeur sont les vivants)
    if isinstance(key, int):
        if isinstance(live, (list, tuple)) and -len(live) <= key < len(live):
            return live[key]
        return None
    if type(key) is list:
        # sans inscrire la classe dans `constructors` (ce qui priverait ses
        # enveloppes du plan C aux chargements suivants)
        # Sans import non plus : le module d'une classe dont un objet vivant
        # existe est déjà chargé ; un nom du json n'importe rien [SEC-5]
        cls = constructors.get(key[1])
        if cls is None:
            cls = _classe_chargee(key[1])
        return live if cls is not None and type(live) is cls else None
    if not isinstance(key, str):   # tuple, float, None... : clé de dict
        return live.get(key) if isinstance(live, dict) else None
    if key[:1] == "~":
        getter = rehydrate_getters.get(key)
        return None if getter is None else getter(live)
    if isinstance(live, dict):
        return live.get(key)
    if key[:2] == "__":
        return None
    value = getattr(live, key, None)
    if isinstance(value, (types.MethodType, types.BuiltinMethodType)):
        # clé d'état servie par un accesseur (Qt : centralWidget, geometry) :
        # une clé d'état est un attribut de données, jamais une méthode.
        # Seul un ACCESSEUR est appelé, reconnu à son setter (x / setX) :
        # une clé "shutdown" n'appelle plus live.shutdown() [SEC-5]
        if not callable(getattr(live, "set" + key[:1].upper() + key[1:], None)):
            return None
        try:
            return value()
        except TypeError:
            return None
    return value


def _classe_chargee(nom):
    # class_from_class_str sans import : seulement dans les modules déjà
    # chargés (classe imbriquée comprise : "module.Classe.Interne")
    morceaux = nom.split(".")
    for i in range(len(morceaux) - 1, 0, -1):
        objet = sys.modules.get(".".join(morceaux[:i]))
        if objet is not None:
            for nom_attr in morceaux[i:]:
                objet = getattr(objet, nom_attr, None)
            return objet if isinstance(objet, type) else None
    return None


def _type_value_autorisee(nom, autorisees):
    # valeur d'un {"__class__": "type"} : une classe autorisée, ou une classe
    # native nommée sans module (int, str, NoneType...) [SEC-3]
    if nom in autorisees or nom == "NoneType":
        return True
    return "." not in nom and isinstance(getattr(builtins, nom, None), type)


def _get_authorized_classes_strings(classes):
    if not type(classes) in (set, list, tuple):
        if classes is None:
            classes = set()
        else:
            classes = [classes]
    _authorized_classes_strs = authorized_classes.copy()
    for elt in classes:
        if not type(elt) is str:
            elt = class_str_from_class(elt)
        _authorized_classes_strs.add(elt)
    return _authorized_classes_strs


def _get_recognized_classes_dict(classes):
    if classes is None:
        return dict()
    if not isinstance(classes, (list, tuple)):
        classes = [classes]
    else:
        classes = classes
    _class_from_attributes_names = dict()
    for class_ in classes:
        if isinstance(class_, str):
            classToRecStr = class_
            classToRecClass = class_from_class_str(class_)
        else:
            classToRecStr = class_str_from_class(class_)
            classToRecClass = class_
        serializedattributes = []
        instanceVide = classToRecClass()
        # classe donnée par son nom, ou à __slots__ seuls (sans __dict__) [API-3]
        for attribute in (list(getattr(instanceVide, "__dict__", ()))
                          + slots_from_class(classToRecClass)):
            if not attribute.startswith("_"):
                serializedattributes.append(attribute)
        serializedattributes = tuple(sorted(serializedattributes))
        _class_from_attributes_names[serializedattributes] = classToRecStr
    return _class_from_attributes_names


class _json_object_file_iterator(io.FileIO):
    def __init__(self, fp, mode, **kwargs):
        io.FileIO.__init__(self, fp, mode=mode, **kwargs)
        self.in_quotes = False
        self.in_curlys = 0
        self.in_squares = 0
        self.in_simple = False
        self.in_object = False
        self.backslash_escape = False
        self.shedule_break = False
        self.in_chunk_start = 0
        self.s = None
        self.ranges = None
        self.liste = True       # False : suite de documents, sans crochets
        self.fini = False       # crochet fermant vu : plus rien à rendre
        self.epuise = False     # fin du fichier atteinte
        self.defaut = None
        self.virgules = 1       # depuis le dernier élément ; 1 : comme si
        # le premier en suivait une. Il en faut une par élément [API-24]
        self.premier = True
        # s = io.FileIO.read(self, 1)
        # if s not in (b"[", "["):
        #    raise Exception('the json data must start with "["')
        if "b" in mode:
            self.interesting = set(b'\\"{}[]')
            self.separators = set(b", \t\n\r")
            self.chars = list(b'\\"{}[]')
            if io.FileIO.read(self, 3) != b"\xef\xbb\xbf":   # BOM : passé
                io.FileIO.seek(self, 0)
                if isinstance(fp, str):
                    self._arme_index(fp)
        else:
            self.interesting = set('\\"{}[]')
            self.separators = set(", \t\n\r")
            self.chars = list('\\"{}[]')

    _FERMANT_EN_TROP = "unexpected ']' or '}' after a document"
    _MAL_FORME = "malformed json list (element %d)"
    _SUITE = "unexpected data after the end of the json list (%d elements)"
    _COUPE = ("the json list is not closed: the file is truncated, or still"
              " being written (the first %d elements are complete)")

    def _referme(self, s, ou, entier=True):
        # API-20 : crochet fermant en s[ou], derrière un élément entier ou
        # non. Rien ne doit le suivre, comme pour load()
        self.fini = True
        if not self.liste:
            self.defaut = self._FERMANT_EN_TROP
            return
        if not entier:
            self.defaut = self._MAL_FORME
            return
        place = io.FileIO.tell(self) - len(s) + ou
        suite = s[ou + 1:].lstrip(b" \t\n\r")
        while not suite:
            s = io.FileIO.read(self, 65536)
            if not s:
                return
            suite = s.lstrip(b" \t\n\r")
        if suite[:1] == b"/":
            return      # l'index de la forme "comment"
        io.FileIO.seek(self, place)
        if io.FileIO.read(self, 1) == b"]":
            self.defaut = self._SUITE
        # sinon un append a écrasé ce crochet pendant la lecture : la liste
        # était complète quand on l'a lue

    def termine(self):
        # fin de l'itération : ce qui n'allait pas dans le fichier, une fois.
        # Ni fin de fichier ni crochet : le parseur s'est arrêté sur un octet
        # nul (fichier à queue de zéros après une coupure de courant)
        defaut = self.defaut
        if defaut is None and self.liste and not self.fini:
            defaut = self._COUPE if self.epuise else self._MAL_FORME
        self.defaut = None
        self.fini = True
        self.in_simple = False
        self.close()
        return defaut

    def passe_maillon(self):
        # finit de lire le maillon sur lequel le parseur s'est arrêté
        try:
            while not self.shedule_break and self.read(65536):
                pass
        except (OSError, ValueError):
            self.termine()      # fichier illisible ou fermé
        self.shedule_break = False

    _MOTIF_MAILLON = re.compile(r"root\[\d+\]$")

    def _arme_index(self, chemin):
        # les frontières « root[i] » de l'index évitent le scan des maillons
        # indexés : chacun part au parseur en UNE lecture contiguë (le wrapper
        # C prend le bytes rendu tel quel, quelle que soit sa longueur). On
        # fait à l'index la même confiance que load(file, chemin_objet) :
        # lit() rend None si l'index ne couvre plus le document (fichier
        # réécrit ou appendé sans index) — scan intégral dans ce cas
        try:
            index_ = indexation.lit(chemin)
        except Exception:
            return
        if not index_:
            return
        bornes = sorted(tuple(v) for k, v in index_["paths"].items()
                        if self._MOTIF_MAILLON.match(k))
        if not bornes:
            return      # rien d'assez gros pour être indexé : scan intégral
        # lit() garantit root == [0, fin] : le document commence à 0. Ne
        # reste qu'à vérifier que sa racine est bien une liste (un dict
        # racine ne s'itère pas — le scan rendra ce qu'il rendait avant)
        if io.FileIO.read(self, 1) != b"[":
            io.FileIO.seek(self, 0)
            return
        self.in_squares = 1
        self.ranges = deque(bornes)

    def read(self, size=-1):
        if self.shedule_break:
            self.shedule_break = False
            # print("read(1): empty")
            return ""
        if self.fini:
            return b""
        # tampon bytes : machine à états portée en C (~200x plus rapide que
        # la boucle Python ci-dessous, conservée pour le mode texte)
        if self.in_chunk_start == 0:
            ranges = self.ranges
            if ranges is not None and not (
                    self.in_quotes or self.in_curlys or self.in_simple
                    or self.in_object):
                # entre deux maillons : caler les lectures sur le prochain
                # maillon indexé, et le rendre d'un bloc quand on est dessus
                pos = io.FileIO.tell(self)
                while ranges and ranges[0][1] <= pos:
                    ranges.popleft()    # déjà passé (rattrapé par le scan)
                if ranges:
                    debut, fin = ranges[0]
                    if pos == debut:
                        if self.virgules != 1:
                            self.defaut = self._MAL_FORME
                            self.fini = True
                            return b""
                        self.virgules = 0
                        self.premier = False
                        ranges.popleft()
                        self.shedule_break = True
                        return io.FileIO.read(self, fin - debut)
                    if pos < debut and (size < 0 or size > debut - pos):
                        size = debut - pos  # ne pas mordre sur le maillon
            s = self.s = io.FileIO.read(self, size)
        else:
            s = self.s
        if not s:
            self.epuise = True
            return s
        etait_simple = self.in_simple
        if isinstance(s, bytes):
            res = self._scan_c(s)
        else:
            res = self._read_python(s)
        if res is None:
            return ""       # fin de la liste json
        if res:
            return res
        if etait_simple and not self.in_simple:
            # vide parce que le tampon COMMENÇAIT par le terminateur d'une
            # valeur simple continuée (« null » coupé pile avant sa
            # virgule) : ce vide EST la fin du maillon pour le parseur —
            # le scan ne pose pas shedule_break dans ce cas, exprès
            return res
        # tranche vide alors que le tampon ne l'était pas : il ne restait
        # que des séparateurs (cas systématique devant un maillon indexé,
        # dont la lecture est calée juste avant son début ; possible aussi,
        # rarissime, quand un chunk ordinaire finit pile entre deux
        # maillons — le parseur prenait alors ce vide pour la fin du
        # fichier). Relire : chaque tour consomme un tampon non vide
        return self.read(size)

    def _scan_c(self, s):
        depuis = self.in_chunk_start
        dedans = self.in_object
        entame = dedans or self.in_simple
        (
            ret_start,
            ret_end,
            self.in_quotes,
            self.in_curlys,
            self.in_squares,
            self.in_simple,
            self.in_object,
            self.backslash_escape,
            self.in_chunk_start,
            shedule_break,
        ) = rapidjson._scan_appended(
            s,
            self.in_chunk_start,
            self.in_quotes,
            self.in_curlys,
            self.in_squares,
            self.in_simple,
            self.in_object,
            self.backslash_escape,
        )
        if shedule_break:
            self.shedule_break = True
        if ret_start == -1:
            # fin de la liste json : rien d'autre que des séparateurs (et le
            # crochet ouvrant) depuis l'élément précédent, sinon « {"a":2] »
            ou = s.find(b"]", depuis)
            self._referme(s, ou, not dedans
                          and self.virgules == self.premier
                          and s[depuis:ou].strip(b" \t\n\r") in (b"", b"["))
            return None
        if not entame:
            if depuis < ret_start:
                self.virgules += s.count(b",", depuis, ret_start)
            if ret_start < ret_end:
                if self.virgules != 1 and self.liste:
                    self.defaut = self._MAL_FORME
                    self.fini = True
                    self.in_simple = False
                    return None
                self.virgules = 0
                self.premier = False
        if ret_end < len(s) and self.in_chunk_start == (ret_end + 1) % len(s):
            # une valeur simple finit sur son terminateur, consommé avec elle
            if s[ret_end] == 44:        # ,
                self.virgules = 1
            elif s[ret_end] == 93:      # ]
                self._referme(s, ret_end)
        return s[ret_start:ret_end]

    def _read_python(self, s):
        (
            backslash,
            doublecote,
            curly_open,
            curly_close,
            square_open,
            square_close,
        ) = self.chars
        interesting = self.interesting
        separators = self.separators
        in_quotes = self.in_quotes
        in_curlys = self.in_curlys
        in_squares = self.in_squares
        in_simple = self.in_simple
        in_object = self.in_object
        backslash_escape = self.backslash_escape  # true if we just saw a backslash
        in_chunk_start = self.in_chunk_start
        for i in range(in_chunk_start, len(s)):
            ch = s[i]
            # dans une chaîne, le caractère qui suit un antislash est
            # consommé QUEL QU'IL SOIT (l'ancien scanner ne consommait le
            # drapeau que sur les caractères « intéressants » : une chaîne
            # finissant par \\n avalait son guillemet fermant)
            if in_quotes and backslash_escape:
                backslash_escape = False
                continue
            if in_simple:
                if ch in separators or ch in ("]", 93):
                    if in_chunk_start < i:
                        # on prevoit d'arreter au read suivant sinon , va de tout facon arreter et on ne pourra pas remeter self.shedule_break à False
                        self.shedule_break = True
                    # self.seek(chunk_start + i + 1)
                    self.in_chunk_start = (i + 1) % len(s)
                    self.in_quotes = False
                    self.in_curlys = 0
                    self.in_squares = in_squares
                    self.in_simple = False
                    self.in_object = False
                    self.backslash_escape = False
                    # print("read(2): ",s[in_chunk_start:i])
                    return s[in_chunk_start:i]
            elif ch in interesting:
                check = False
                if in_quotes:
                    if ch == backslash:
                        # we are in a quote and we see a backslash; escape next char:
                        backslash_escape = True
                    elif ch == doublecote:
                        in_quotes = False
                        # signale qu'on sort d'un truc et qu'il faudra checker
                        check = True
                elif ch == doublecote:  # "
                    in_quotes = True
                    in_object = True
                elif ch == curly_open:  # {
                    in_curlys += 1
                    in_object = True
                elif ch == curly_close:  # }
                    in_curlys -= 1
                    check = True
                elif ch == square_open:  # [
                    in_squares += 1
                    if in_squares > 1:
                        in_object = True
                    else:
                        in_chunk_start = i + 1
                elif ch == square_close:  # ]
                    in_squares -= 1
                    check = True
                    if not in_squares:  # on a ateint la fin de la liste json
                        return None
                if check and not in_quotes and not in_curlys and in_squares < 2:
                    if in_chunk_start < (i + 1):
                        # on prevoit d'arreter au read suivant sinon , va de tout facon arreter et on ne pourra pas remeter self.shedule_break à False
                        self.shedule_break = True
                    # self.seek(chunk_start + i + 1)
                    self.in_chunk_start = (i + 1) % len(s)
                    self.in_quotes = False
                    self.in_curlys = False
                    self.in_squares = in_squares
                    self.in_simple = False
                    self.in_object = False
                    self.backslash_escape = False
                    # print("read(3): ",s[in_chunk_start: i + 1])
                    return s[in_chunk_start : i + 1]
            elif not in_object:
                if ch in separators:
                    in_chunk_start = i + 1
                else:
                    in_simple = True
        self.in_quotes = in_quotes
        self.in_curlys = in_curlys
        self.in_squares = in_squares
        self.in_simple = in_simple
        self.in_object = in_object
        self.backslash_escape = backslash_escape
        self.in_chunk_start = 0
        if in_chunk_start:
            # print("read(4): ",s[in_chunk_start:])
            return s[in_chunk_start:]
        return s


id_to_path = dict()
