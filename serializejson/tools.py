from . import serialize_parameters
from serializejson._smartframework.string.encodings import ascii_printables
from serializejson._smartframework.tools.dictionaries import sorted_dict, sorted_filtered  # ,filtered
from serializejson._smartframework.tools.objects import (
    notInstanceTypes,
    class_has_method,
    ismethod_methoddescriptor_or_function,
)  # ,hasMethod
from serializejson._smartframework.tools.functions import cached_one_arg_func
from inspect import signature
import types
from base64 import b64decode
from apply import apply
from pickle import PicklingError
from copyreg import __newobj__, __newobj_ex__, _slotnames, dispatch_table
from collections.abc import MutableSequence, Mapping
import sys
from importlib import import_module

try:
    import numpy

    use_numpy = True
except Exception:  # pas KeyboardInterrupt [API-9]
    use_numpy = False
ascii_printables_ = ascii_printables  # sert juste à éviter warning
not_memorized_types = (int, float)

_object_getstate = getattr(object, "__getstate__", None)  # existe depuis Python 3.11


def class_has_user_getstate(class_):
    # __getstate__ réimplémenté par la classe, sans compter le __getstate__ par défaut
    # ajouté à object en Python 3.11 (sinon depuis 3.11 toutes les classes semblent
    # avoir un __getstate__, ce qui court-circuitait l'aplatissement des __slots__,
    # le tri et le filtrage des attributs)
    method = getattr(class_, "__getstate__", None)
    return callable(method) and method is not _object_getstate


def _slots_pour_setstate(class_):
    # noms des slots ; None : __setstate__ reçoit l'état tel qu'il est écrit
    if (class_has_user_getstate(class_) or class_ in dispatch_table
            or class_ in serializejson_
            or issubclass(class_, BaseException)    # son __reduce__ ignore les slots
            or not callable(getattr(class_, "__setstate__", None))
            # un __reduce__ écrit en python a pu rendre un simple dict
            or type(class_.__reduce__) is not types.MethodDescriptorType
            or type(class_.__reduce_ex__) is not types.MethodDescriptorType):
        return None
    return frozenset(_slotnames(class_)) or None


_slots_pour_setstate = cached_one_arg_func(_slots_pour_setstate)


def etat_pour_setstate(class_, state):
    """[DAT-43] pickle remet à __setstate__ le tuple (__dict__ ou None, slots)
    d'une classe à __slots__ ; le json, lui, les écrit fusionnés en un dict,
    recoupé ici."""
    if type(state) is not dict:
        return state
    slots = _slots_pour_setstate(class_)
    if slots is None or slots.isdisjoint(state):
        return state    # aucun slot rempli : pickle aussi rend le seul dict
    return ({cle: v for cle, v in state.items() if cle not in slots} or None,
            {cle: v for cle, v in state.items() if cle in slots})


# --- PLUGINS API -------------------------------

# encoding -------------
# pickle plugins (used by serializejson if not serializejson plugin or methode)
dispatch_table
serializejson_ = {}  # serializejson plugins
# serializejson plugins actives even if strict_pickle is True
serializejson_builtins = {}
# encoder extra parameters for plugins, with their default value
encoder_parameters = {}

getters = (
    {}
)  # getters for dumped classes. keys are string corresponding to the qualified name, values are True (for automatic getters detection) or dictionnary of {"attribut" : "getAttribut" }
property_types = {property}  # property types
# noms v1 (python-blosc) : reconnus pour produire un message clair à
# l'ÉCRITURE (retirée le 05/08/2026) — la LECTURE des trames v1 demeure,
# assurée par le fork libblosc2 (vérifié sur les 5 codecs x 3 shuffles)
_blosc_cnames = ("blosclz", "lz4", "lz4hc", "snappy", "zlib", "zstd")
blosc_compressions = {
    (name if name == "blosclz" else "blosc_" + name): name
    for name in _blosc_cnames
}
# compressions blosc2, réalisées en C par le rapidjson du dépôt (BloscToBase64),
# sans repasser par Python — la seule voie d'écriture
blosc2_compressions = {
    ("blosc2" if name == "blosclz" else "blosc2_" + name): name
    for name in _blosc_cnames
    if name != "snappy"  # absent de c-blosc2
}
# barème « smart » : le NIVEAU choisit la configuration la plus RAPIDE qui
# atteint son poids, codec ET chaîne de prétraitement comprises — niveau →
# (compression blosc2, niveau du codec, chaîne de prétraitement).
# Poids et temps mesurés le 06/08/2026 sur le corpus d'images et de sons, DE
# BOUT EN BOUT (enveloppe JSON et base64 comprises), pickle protocole 4 étant
# mesuré à côté de CHAQUE configuration (référence = médiane de 17 mesures).
# Deux règles ont taillé le barème, et elles ont éliminé plus de configurations
# qu'elles n'en ont gardé :
#  - AUCUN barreau ne coûte plus cher à écrire qu'un barreau plus petit. Tout
#    ce qui pèse plus de x0,955 est ainsi tombé : compresser « un peu » (raw
#    ou shuffle d'octets, blosclz ou lz4) coûte 122 à 180 ms là où la chaîne
#    zigzag+lz4 écrit en 112 ms ET pèse moins. Sont tombés de même les paliers
#    lz4hc et zlib, qui triplent l'écriture pour quelques points de poids.
#  - aucun doublon : deux configurations à moins de 1 % de poids l'une de
#    l'autre ne font qu'un barreau, le moins cher.
# Il reste sept barreaux, dont le prix se paie à l'ÉCRITURE bien plus qu'à la
# lecture (colonnes ci-dessous). Deux chaînes se partagent l'échelle :
# « zigzag » (zigzag → bitshuffle), qui se lit vite, et « smart » (dérivée par
# blocs en plus), qui gagne le poids que les codecs seuls ne savent pas gagner.
# Au niveau 0 le codec ne compte pas : la règle générale du niveau 0 annule
# la compression (base64 seul).
# Les niveaux 7, 8 et 9 sont LIBRES, réservés aux méthodes qui passeront sous
# x0,7 : en dessous de x0,722, zstd 2 puis 3 demandent 344 puis 539 ms
# d'écriture pour 1,9 % et 2,4 % de poids — le format doit changer, pas le
# réglage.
bareme_smart = {
    #      compression       codec  chaîne     poids   ecriture  lecture
    0: ("blosc2", 0, "raw"),  # x1.333   x0.43    x1.89
    1: ("blosc2_lz4", 1, "zigzag"),  # x0.955   x0.87    x2.12
    2: ("blosc2_lz4", 9, "zigzag"),  # x0.928   x0.92    x2.10
    3: ("blosc2_lz4", 1, "smart"),  # x0.866   x0.97    x2.71
    4: ("blosc2_lz4", 9, "smart"),  # x0.837   x1.05    x2.84
    5: ("blosc2_zstd", 1, "zigzag"),  # x0.769   x1.27    x2.28
    6: ("blosc2_zstd", 1, "smart"),  # x0.722   x1.49    x2.96
}
# barreaux pris quand « smart » est demandé sans niveau (choix de Baptiste,
# 10/08) : ils dépendent de la CIBLE. En RAM (dumps/dumpb), le premier qui
# compresse, le moins cher à écrire — l'appelant paie la compression. Vers un
# FICHIER (dump/append), le plus petit : la compression part au fil
# d'écriture après le retour de dump, son surcoût ne bloque plus l'appelant.
# Un autre barreau se demande par son numéro
bareme_smart_defaut_ram = 1
bareme_smart_defaut_fichier = 6
# niveaux réservés : ce qui RESTE de l'échelle 0-9 une fois le barème posé,
# donc rien à tenir à jour le jour où un barreau est ajouté. Ils sont refusés
# avec un message qui le dit, plutôt que rabattus en silence sur le dernier
bareme_smart_reserves = tuple(n for n in range(10) if n not in bareme_smart)
use_blosc2_cpp = False
# vrai quand la libblosc2 chargée est NOTRE fork déterministe : son
# multi-thread INTERNE produit alors des octets identiques au mono-thread
# (patch « commit des blocs dans l'ordre », rapidjson/blosc2_determinisme.patch)
use_blosc2_fork = False
try:
    import os as _os
    from serializejson import rapidjson as _rapidjson

    _fork_lib = _os.path.join(
        _os.path.dirname(_rapidjson.__file__), "libblosc2_serializejson.so"
    )
    if _os.path.exists(_fork_lib):
        use_blosc2_cpp = bool(_rapidjson.load_blosc_library(_fork_lib))
        use_blosc2_fork = use_blosc2_cpp
    if not use_blosc2_cpp:
        from importlib.util import find_spec as _find_spec

        _blosc2_spec = _find_spec("blosc2")
        if _blosc2_spec is not None:
            use_blosc2_cpp = bool(
                _rapidjson.load_blosc_library(
                    _os.path.join(
                        _os.path.dirname(_blosc2_spec.origin), "lib", "libblosc2.so"
                    )
                )
            )
except Exception:
    use_blosc2_cpp = False
    use_blosc2_fork = False


def sans_prefixe_longueur(string):
    # préfixe « <n>: » écrit devant le base64 par le sérialiseur (il permet
    # au parseur de sauter le scan de la chaîne) : ':' est hors de l'alphabet
    # base64, sa présence signe le préfixe ; anciens fichiers : intacts
    if string[:1].isdigit():
        deux_points = string.find(":", 1, 21)
        if deux_points != -1:
            return string[deux_points + 1 :]
    return string


def blosc_chunks_decompress(frame, as_bytearray=False):
    # trames blosc concaténées dans l'ordre (compression parallèle
    # déterministe) : décompression parallèle en C, chaque trame vers sa
    # position finale
    from serializejson import rapidjson

    if type(frame) is str:
        frame = b64decode(sans_prefixe_longueur(frame), validate=True)
    return rapidjson.blosc_decompress_chunks(frame, 1 if as_bytearray else 0)


def blosc_decompress(frame, as_bytearray=False):
    # v1 (octet de version <= 3) COMME blosc2 : tout est relu par notre C
    # (le fork relit les trames v1, vérifié sur les 5 codecs x 3 shuffles) —
    # python-blosc n'est plus une dépendance ; replis sans libblosc2 :
    # roue python-blosc2 (v2 seulement), puis python-blosc (v1)
    if use_blosc2_cpp:
        from serializejson import rapidjson

        return rapidjson.blosc_decompress_chunks(
            frame, 1 if as_bytearray else 0
        )
    if frame[:1] and frame[0] >= 4:
        import blosc2  # dernier recours v2 : la roue python-blosc2 (3.11+)

        decompressed = blosc2.decompress(frame)
        if as_bytearray:
            return bytearray(decompressed)
        return decompressed
    import blosc  # dernier recours v1 : python-blosc, s'il est installé

    if as_bytearray:
        return blosc.decompress(frame, as_bytearray=True)
    return blosc.decompress(frame)
# encoding & decoding --------------

properties = (
    {}
)  # properties for loaded classes. keys are classes, values are True (for automtic properties detection) or list of ["attribut1","attribut2",..]}
# decoding ---------------------
authorized_classes = set()  # qualified names of classes autorized to be loaded
setters = (
    {}
)  # setters for loaded classes. keys are string corresponding to the qualified name, values are True (for automatic setters detection) or dictionnary of {"attribut" : "setAttribut" }
constructors = (
    {}
)  # custom construtors for loaded classes. keys are string corresponding to the class qualified name, value is the constructor
decoder_parameters = {}  # decoder extra parameters for plugins with their default value
# mode rehydrate : lecteurs virtuels des clés "~…" (ex. "~children" -> enfants
# d'un widget), pour retrouver l'homologue vivant d'un objet à recharger
rehydrate_getters = {}
# mode rehydrate : un homologue vivant REMPLACÉ (arguments inapplicables) est
# confié au premier « défausseur » dont il est instance (Qt : le détacher de
# son parent, sinon il y reste en doublon du neuf)
rehydrate_discarders = {}
consts = {}  # dictionnary associating const string to const values

# @profile


def getstate(
    self,
    *,
    split_dict_slots=True,
    keep=None,
    add=None,
    remove=None,
    remove_types=None,
    filter_="_",
    properties=False,
    getters=False,
    extra_getters=None,
    sort_keys=True,
    lasts=None,
    last_classes=None,
    remove_default_values=False,
    default_values=None,
):
    r"""
    Generic __gestate__ method to retrieve the state of an object .

    Args:
        split_dict_slots : True if you want to stay compatible with pickle
        keep :   names of attributes/properties/getters to keep (and order if sort_keys is False)
        add :    names of attributes to add even if should be filtered by the filter
        remove:  names of attributes to remove even if not filtered by the filter
        remove_types:  types (not strings) of attributes to remove even if not filtered by the filter


        filter\_: (bool or str) filter attributes starting with the given string. ("_" by default)

        properties :
                Whether properties will be saved.
                - `False`: (default) no properties are saved
                - `True` : all properties (or only thus in keep) are saved
                - `list/tuple` : names of properties to save
        getters :
                Whether values from getters will be saved.
                - `False` :(default) None getters are saved
                - `True` : all getters (or only thus in keep) are saved. (getters are guessed with introspection)
                - `dict` : dictionnary of "attribut": "getter". ex: {"a":"getA","b":"getB", ("c","d") : "getCD"} this option allow the finest control and is faster because getters are not guessed from introspection. With tuple as key in this dict, you can retrieve several attributes values from one getter.

        extra_getters
                dictionnary of extra getters.    ex: {"c":"retrive_c"}
                useful when getters is True and not all gettters are guessed by introspection.

        sort_keys (True by default )
                whether sort the state alphabeticaly.
                Be careful, if False the restoration of the object attributes may be in an arbitrary order.


        lasts : names of attributes/properties/getters to put at last  (and order if sort_keys is False)
        last_classes (set):
                set of classes to put at the end (even if sort_keys is True)
                Useful for classes referencing other objets, when you want to be sure that the referenced obejcts has already been serialized sooner in order to serialize only reférences.
                (ex : Qt Layouts)


        remove_default_values :(False, True)
                whether attribut/properties/getter with same value as default value will be
                removed for lighter and more readable serialized files.
                If remove_default_values is True, add you still want to keep a attribut value even if same as his default value,
                use add = "attribut_name" parameter

        default_values : (None or dict)
                - `dict` : dict of {"attribut":"attribut_default_value",...;}
                - `None` :  serializejson will create an new instance of the object's class, calling __init__() without any argument to know the default values.
    """
    #            ,...,("x","y",None):"getXYZ"}
    #        With tuple as key ou can retrieve several attributes values from one getter.
    #        with None in this tuple you can skip values returned by this getter.
    #             list or tuple : names of attributs having getters to save. (getters are guessed with introspection)
    # or type(getters) in (list,tuple):
    #
    #    elif type(getters) in (list,tuple):
    #        getters = {getter:class_getters[getter] for getter in getters}

    if filter_ is True:
        filter_ = "_"
    _getattribute = self.__getattribute__
    _dict = getattr(self, "__dict__", {})
    has_slots = hasattr(type(self), "__slots__")

    if (properties is True) or (getters is True):
        (
            slots,
            class_properties,
            class_getters,
            _,
        ) = slots_properties_getters_setters_from_class(type(self))
        if properties is True:
            properties = class_properties
        if getters is True:
            getters = class_getters
    else:
        if has_slots:
            slots = slots_from_class(type(self))
        if getters is False:
            getters = {}
    if extra_getters:
        getters.update(extra_getters)
    if split_dict_slots and (has_slots or properties or getters):
        # ATTENTION PAS LE CAS SI PAS DE __SLOT__ ?
        state_dict = dict()
        state_slots = dict()
        splited_dict_slots = True
    else:
        state_dict = state_slots = dict()
        splited_dict_slots = False

    if keep is not None:
        for key in keep:
            if key in getters:
                state_slots[key] = _getattribute(getters[key])()
            elif key in properties:
                # on commenc par voir si existe sous forme de propriété
                state_slots[key] = _getattribute(
                    key
                )  # le stocker dans state_slots permet à pickle de restaurer des properties dans pickle._dumps.load_build :if slotstate:for k, v in slotstate.items():setattr(inst, k, v)
            elif key in slots:
                if hasattr(self, key):
                    state_slots[key] = _getattribute(key)
            elif key in _dict:  # optimisable pour eviter de lire deux fois
                state_dict[key] = _dict[key]
            else:
                state_slots[key] = _getattribute(
                    key
                )  # permet de marcher avec attribut référencés null part est accessible uniquement via self.__getattr__() ?

    else:
        if remove is None:
            remove = set()
        if add is None:
            add = set()

        # get poperties ------------------
        if properties:
            for key in properties:
                if key not in remove:
                    value = _getattribute(key)
                    if remove_types and (type(value) in remove_types):
                        continue
                    # le stocker dans state_slots permet à pickle de restaurer des properties dans pickle._dumps.load_build :if slotstate:for k, v in slotstate.items():setattr(inst, k, v)
                    state_slots[key] = value
        # get getters -------------
        if getters:
            for key, getter_name in getters.items():
                if type(key) is tuple:
                    result = _getattribute(getter_name)()
                    for k, value in zip(key, result):
                        if (
                            k is not None
                            and k not in remove
                            and not (remove_types and (type(value) in remove_types))
                        ):
                            state_slots[k] = value
                elif key not in remove:
                    try:
                        value = _getattribute(getter_name)()
                        if remove_types and (type(value) in remove_types):
                            continue
                        state_slots[key] = value
                    except TypeError:
                        # n'arrive pas à regler le pb avec inspect qui n'arrive pas à parser arguement du getter:
                        pass

        # get __slots__ attributs ----------------
        check_prop_getters = bool(state_slots)
        if has_slots:
            if remove or filter_ or check_prop_getters or remove_types:
                for key in slots:
                    if (
                        key not in remove
                        and hasattr(self, key)
                        and ((key in add) or not (filter_ and key.startswith(filter_)))
                        and not (
                            check_prop_getters
                            and (
                                key in state_slots
                                or (key.startswith("_") and key[1:] in state_slots)
                            )
                        )
                    ):
                        value = _getattribute(key)
                        if remove_types and (type(value) in remove_types):
                            continue
                        state_slots[key] = value
            else:
                for key in slots:
                    if hasattr(self, key):
                        state_slots[key] = _getattribute(key)
        # get __dict__ attributs -----------------
        if remove or filter_ or check_prop_getters or remove_types:
            for key in _dict:
                if (
                    key not in remove
                    and ((key in add) or not (filter_ and key.startswith(filter_)))
                    and not (
                        check_prop_getters
                        and (
                            key in state_slots
                            or (key.startswith("_") and key[1:] in state_slots)
                        )
                    )
                ):
                    value = _dict[key]
                    if remove_types and (type(value) in remove_types):
                        continue
                    state_dict[key] = value
        else:
            if not state_slots or splited_dict_slots:
                # no copie   A REVOIR , ON SPLIT DICT ET SLOT MEME SI PAS SPLITE A LA BASE:
                state_dict = _dict
            else:
                state_dict.update(_dict)

    if remove_default_values is True:
        if default_values is None:
            default_values = default_state_from_class(type(self))
        for key, default_value in default_values.items():
            if key not in add:
                if key in state_dict:
                    if state_dict[key] == default_value:
                        if state_dict is _dict:
                            state_dict = _dict.copy()
                        del state_dict[key]
                elif splited_dict_slots and key in state_slots:
                    if state_slots[key] == default_value:
                        del state_slots[key]

    if sort_keys and state_dict:
        state_dict = sorted_dict(state_dict)
    if last_classes is not None:
        for key, value in state_dict.items():
            if isinstance(value, last_classes):
                state_dict[key] = state_dict.pop(key)
    if lasts is not None:
        for key in lasts:
            if key in state_dict:
                state_dict[key] = state_dict.pop(key)
    if splited_dict_slots and state_slots:
        if sort_keys:
            state_dict = sorted_dict(state_dict)
        if state_dict:
            # peut planter si self n'a pas de __dict__ et  pas de __setstate__
            return state_dict, state_slots
        if state_slots:
            return None, state_slots

    return state_dict


# def getstate_factory(split_dict_slots = True, keep=None, add= None, remove=None, filter_="_", properties=False, getters=False, sort_keys = True, remove_default_values = False):
#    return lambda self :getstate(self ,split_dict_slots = split_dict_slots, keep=keep, add= add, remove=remove, filter_=filter_, properties=properties, getters=getters, sort_keys = sort_keys, remove_default_values = remove_default_values)


def setstate(
    self,
    state,
    properties=False,
    setters=False,
    extra_setters=None,
    restore_default_values=False,
    default_values=None,
    order=None,
):
    """
    Generic __setstate_ method to restore the state of an object .

    Args:
        self     object instance to restore.
        state    dictionnary containing the state of the object to restore.

        properties :
                False: (default) no properties are saved
                True : all properties (or only thus in keep) are saved
                list or tuple : names of properties to save
        setters :
                False :(default) None setters are called
                True : all getters are calaed (setters are guessed with introspection, parsing methodes with setXxx, set_xxx or setxxx name)
                dict : dictionnary of "attribut": "setter". ex: {"a":"setA","b":"setB",("c","d"):"setCD"}
                this option allow the finest control and is faster because getters are not guessed from instropection and it allow to call multi-attributs setters (ex : setCD restor "c" and "d")

        extra_setters
                dictionnary of extra setters.    ex: {"c":"restore_c"}
                useful when setters is True and not all settters are guessed by introspection.

        restore_default_values :(False, True)
                whether attribut/properties/setter not present in state
                will be restaured with there default value.
                Useful when __init__() is not called (update = True or object as not __reduce__() methode)
                and we have encoded with remove_default_values = True .

        default_values : (None or dict)
                dict : dict of {"attribut":"attribut_default_value",...;}
                None :  serializejson will create an new instance of the object's
                class, calling __init__() without any argument to know the default values.

        order  :
                None : attributs are restored in state dictionnary key's order
                list or tuple : attributs are restored in this order
                If a attribut belong to a multi-attributs setters  (like {("c","d"):"setCD"}), the setter will be called when one of the attribut occure .

    """

    """methode qu'on utilsera dans les object"""
    # same as pickle
    # Commenté pour eviter boucle infinie
    ## setstate = getattr(self, "__setstate__", None)
    # if setstate is not None:
    # setstate(state)
    # return
    # data_driven (bool):
    # True : attributs are restored in state dictionnary key's order
    # False : attribut are restored in the fallowin order : __slots__,properties,setters, other state dictionnary key's order

    # on a un dictionnaire ou eventuellemnet un tuple  (__dict__,__state__) si serializé avec pickle
    passed_dict_setters = isinstance(setters, dict)
    if (
        isinstance(state, tuple) and len(state) == 2
    ):  # n'arrivera pas venant de json(sauf si on a mis strict_pickle = True) , mais arriver venant de pickle
        dict_state, state = state
        if dict_state:
            state.update(dict_state)

    if not type(state) is dict:
        raise Exception(
            "try to restore object to a no dictionary state and without __setstate__ method"
        )

    if restore_default_values:
        # est-ce utile si pas d'update et qu'on vient de recrer l'objet  ?
        if default_values is None:
            default_values = default_state_from_class(type(self))
        for key, default_value in default_values.items():
            if key not in state:
                state[key] = default_value

    if setters is True or properties is True or hasattr(type(self), "__slots__"):
        (
            slots,
            class_properties,
            _,
            class_setters,
        ) = slots_properties_getters_setters_from_class(type(self))
        if setters is True:
            setters = class_setters
        if properties is True:
            properties = class_properties
        setattr_ = set(slots)
    else:
        if setters is False:
            setters = {}
        setattr_ = set()
    if extra_setters:
        setters.update(extra_setters)
    # if data_driven :
    if properties:
        setattr_.update(properties)
    if setters is False:
        setters = set()
    intern = sys.intern

    attribut_to_multi_attributs = {}
    if passed_dict_setters or extra_setters:
        for attribut in setters:
            if isinstance(attribut, tuple):
                for attr in attribut:
                    attribut_to_multi_attributs[attr] = attribut
    if order is None:
        for attribut, value in state.items():
            if attribut[:1] == "~":
                # clé virtuelle d'un greffon (enfants, connexions) : ses
                # valeurs ont agi en se construisant, rien à poser
                continue
            if attribut in setattr_:
                # marche pour les attribut de __dict__, slots et properties :
                try:
                    setattr(self, attribut, value)
                except AttributeError as erreur:
                    raise AttributeError(
                        f"serializejson : impossible de poser l'attribut "
                        f"{attribut!r} en rechargeant un objet "
                        f"{type(self).__name__} (clé du JSON sans slot ni "
                        f"setter correspondant ? attribut renommé ?) : "
                        f"{erreur}"
                    ) from erreur
            elif attribut in attribut_to_multi_attributs:
                attributs = attribut_to_multi_attributs[attribut]
                if attributs:
                    values = []
                    for k in attributs:
                        values.append(state[k])
                        attribut_to_multi_attributs[k] = False  # groupe appliqué une fois [API-9]
                    getattr(self, setters[attributs])(*values)
            elif attribut in setters:
                getattr(self, setters[attribut])(value)
            else:
                self.__dict__[intern(attribut)] = value
    else:
        for attribut in order:
            if attribut not in state:
                # absent du document, ou membre d'un groupe déjà appliqué
                continue
            value = state.pop(attribut)  # popitem() ne prend pas de clé [API-9]
            if attribut[:1] == "~":
                continue
            if attribut in setattr_:
                # marche pour les attribut de __dict__, slots et properties
                try:
                    setattr(self, attribut, value)
                except AttributeError as erreur:
                    raise AttributeError(
                        f"serializejson : impossible de poser l'attribut "
                        f"{attribut!r} en rechargeant un objet "
                        f"{type(self).__name__} (clé du JSON sans slot ni "
                        f"setter correspondant ? attribut renommé ?) : "
                        f"{erreur}"
                    ) from erreur
            elif attribut in attribut_to_multi_attributs:
                attributs = attribut_to_multi_attributs[attribut]
                if attributs:
                    values = []
                    for k in attributs:
                        if k == attribut:
                            # attribut as already be poped , state[k] doesn't exciste anymore
                            values.append(value)
                        else:
                            values.append(state.pop(k))
                        attribut_to_multi_attributs[k] = False  # groupe appliqué une fois [API-9]
                    getattr(self, setters[attributs])(*values)
            elif attribut in setters:
                getattr(self, setters[attribut])(value)
            else:
                self.__dict__[intern(attribut)] = value
        if state:
            raise Exception(
                f"{list(state.keys())} are not in __setstate__ order parameter"
            )
    # else :
    #    sentinel = []
    #    for key in slots :
    #        value = state.pop(key,sentinel)
    #        if value is not sentinel:
    #            setattr(self,key,value)
    #    for key in properties :
    #        value = state.pop(key,sentinel)
    #        if value is not sentinel:
    #            setattr(self,key,value)
    #    for key in setters :
    #        if isinstance(key,tuple):
    #            values = ( state.pop(k) for k in key )
    #            getattr(self,setters[key])(*values)
    #        else :
    #            value = state.pop(key,sentinel)
    #            if value is not sentinel:
    #                getattr(self,setters[key])(value)
    #    for key, value in state.items():
    #        self.__dict__[intern(key)] =  value


class Reference:
    def __init__(self, obj, sup_str=""):
        self.obj = obj
        self.sup_str = sup_str


# --- INTERNAL ---------------------------------------

# --- Conversion Class <-> qualified name ------------------------

class_from_class_str_dict = constructors
# cache des VALEURS de type ({"__class__": "type", "__init__": ...}) :
# séparé du registre des constructeurs, qui remplace certaines classes
_type_values_cache = {}
class_from_class_str_dict["base64.b64decode"] = lambda string_b64: b64decode(
    string_b64, validate=True
)  # allow to accelerete base 64 decode


def class_from_class_str(
    string,
):  # il ne faut pas mettre en caching sinon ne peut pas bidouiller class_from_class_str_dict
    path_name = string.rsplit(".", 1)
    if len(path_name) == 2:
        path, name = path_name
        try:
            return getattr(import_module(path), name)
        except ModuleNotFoundError:
            path_name2 = path.rsplit(".", 1)
            if len(path_name2) == 2:
                path2, name2 = path_name2
                return getattr(getattr(import_module(path2), name2), name)
            raise
    else:
        return __builtins__[string]


@cached_one_arg_func
def module_str_from_class_str(class_str):
    stop = class_str.rfind(".")
    while stop != -1:
        class_str = class_str[:stop]
        if class_str in sys.modules:
            return class_str
        stop = class_str.rfind(".")
    # print(class_str)


@cached_one_arg_func
def import_str_from_class_str(class_str):
    if class_str in constructors and class_str.find(".") == -1:
        # permet de gerer le cas numpyB64
        class_ = constructors[class_str]
        if class_.__name__ == class_str:
            return f"from {class_.__module__} import {class_str}"
        else:
            return f"from {class_.__module__} import {class_.__name__} as {class_str}"
    else:
        module_str = class_str
        stop = module_str.rfind(".")
        while stop != -1:
            module_str = module_str[:stop]
            if module_str in sys.modules:
                true_module_str = sys.modules[module_str].__name__
                if module_str == true_module_str:
                    return f"import {module_str}"
                else:
                    parent_module, sub_module = true_module_str.rsplit(".", 1)
                    if module_str == sub_module:
                        return f"from {parent_module} import {module_str}"
                    else:
                        return (
                            f"from {parent_module} import {sub_module} as {module_str}"
                        )
            stop = module_str.rfind(".")
        # print(class_str)


@cached_one_arg_func
def class_str_from_class(class_):
    module = class_.__module__
    # ce n'est pas une bonne idée de tenter de suprimer ou modifier "__main__" car
    # il ne retrouvera pas le bon module , alors que le module pointé par __main__
    # contiendra toujour les definition de class_ , si c'est toujours lui qu'on execute .
    if module == "builtins":
        if class_ is types.ModuleType:
            return "types.ModuleType"
        else:
            return class_.__qualname__
    elif module is None:
        raise AttributeError(f"{class_.__name__}.__module__ is None")
    else:
        return f"{module}.{class_.__qualname__}"


# --- Introspection ------------------------------


@cached_one_arg_func
def default_state_from_class(class_):
    obj = class_()
    return getstate(
        obj,
        split_dict_slots=False,
        properties=True,
        getters=True,
        sort_keys=False,
        remove_default_values=False,
    )


@cached_one_arg_func
def slots_properties_getters_setters_from_class(class_):
    slots = []
    properties = []
    getters = {}
    setters = {}
    property_types_ = tuple(property_types)
    for base_class in class_.__mro__:
        # slots
        # print(base_class)
        for slot in getattr(
            base_class, "__slots__", ()
        ):  # on utilise pas directement base_class.__slots__  car une classe de base n'a pas forcement redefinit __slots__
            if slot != "__dict__":
                slots.append(slot)
        for key, value in base_class.__dict__.items():
            # print(key)
            if isinstance(value, property_types_):
                # if hasattr(value, "__set__") and hasattr(value, "__get__"):
                # if inspect.isdatadescriptor(value):
                properties.append(key)
            elif (
                key.startswith("set")
                and len(key) > 3
                and ismethod_methoddescriptor_or_function(value)
            ):  # and callable(value):
                c = key[3]
                if c == "_":
                    attribut_name = key[4:]
                elif len(key) > 4 and key[4].isupper():
                    attribut_name = key[3:]
                else:
                    attribut_name = c.lower() + key[4:]
                if (
                    attribut_name not in setters
                ):  # on a peut etre definit deux setters set_x et setX dans deux classes de base différente, on gard la p
                    setters[attribut_name] = key
                    for getter_name in (attribut_name, "g" + key[1:], "is" + key[3:]):
                        getter_methode = getattr(base_class, getter_name, None)
                        if getter_methode is not None:
                            if (
                                getter_methode not in getters
                                and ismethod_methoddescriptor_or_function(
                                    getter_methode
                                )
                            ):  # and callable(getter_methode):
                                getters[attribut_name] = getter_name
                                break
    for property_ in properties:
        if property_ in setters:
            del setters[property_]
            if property_ in getters:
                del getters[property_]
    return slots, sorted(properties), sorted_dict(getters), sorted_dict(setters)


@cached_one_arg_func
def slots_from_class(class_):
    slots = list()
    for base_class in class_.__mro__:
        for slot in getattr(
            base_class, "__slots__", ()
        ):  # on utilise pas directement base_class.__slots__  car une classe de base n'a pas forcement redefinit __slots__
            if slot != "__dict__":
                slots.append(slot)
    return slots


@cached_one_arg_func
def setters_names_from_class(class_):
    if class_.__base__ is None:
        setters = {}
    else:
        setters = setters_names_from_class(class_.__base__).copy()
    for key, value in class_.__dict__.items():
        if key.startswith("set") and len(key) > 3:
            c = key[3]
            if c == "_":
                attribut_name = key[4:]
            else:
                attribut_name = c.lower() + key[4:]
            setters[attribut_name] = key
    return setters


# --- Dump -------------------------------------------


# @profile
def tuple_from_instance(obj, protocol=4):
    # recuperation de Class ,  initArgs et state
    # un peu comme le __reduce__ des newstyle object , mais contrairment à ce dernier peut retourner None
    # pour en deuxième position signifier qu'il n'y a pas d'appel à __init__() à faire lors du unpickling

    # SERIALIZEJSON SPECIAL CASES -----------------------------------------------------------

    # builtins ------
    tuple_from_type = serializejson_builtins.get(obj.__class__)
    if tuple_from_type is not None:
        tuple_ = tuple_from_type(obj)
        if len(tuple_) < 6:
            tuple_ += (None,) * (6 - len(tuple_))
        return tuple_

    if not serialize_parameters.strict_pickle:
        # plugins  ------
        tuple_from_type = serializejson_.get(obj.__class__)
        if tuple_from_type is not None:
            tuple_ = tuple_from_type(obj)
            if len(tuple_) < 6:
                tuple_ += (None,) * (6 - len(tuple_))
            return tuple_
        # __serializejson__ method, cherchée sur la CLASSE comme toute méthode
        # spéciale : un __getattr__ d'instance peut lever autre chose
        # qu'AttributeError (dict.__getitem__) ou rendre None (dict.get)
        if getattr(obj.__class__, "__serializejson__", None) is not None:
            tuple_ = obj.__serializejson__()
            if len(tuple_) < 6:
                tuple_ += (None,) * (6 - len(tuple_))
            return tuple_

    # PICKLE CASES  --------------------------------

    reduced = reduce(obj, protocol)
    return tuple_from_reduce(*reduced, obj=obj)


def tuple_from_reduce(func, args, state=None, listitems=None, dictitems=None, obj=None):
    initArgs = None
    newArgs = None
    if func is __newobj__ or func is __newobj_ex__:
        # a prirori les methode __reduce_ex__ et __reduce__ n'ont  pas ete reimplemente et correspondent aux methodes héritées de object
        if func is __newobj__:
            class_ = args[0]
            if serialize_parameters.strict_pickle:
                if not hasattr(class_, "__new__"):
                    raise PicklingError("args[0] from __newobj__ args has no __new__")
                if obj is not None and class_ is not obj.__class__:
                    raise PicklingError(
                        "args[0] from __newobj__ args has the wrong class"
                    )
            if len(args) > 1:
                # le reduce n'a pas été réimplémenté , on doit pas utiliser d'initArgs
                newArgs = args[1:]
        else:  # func is __newobj_ex__
            class_, new_largs, new_kwargs = args
            if serialize_parameters.strict_pickle:
                if not hasattr(class_, "__new__"):
                    raise PicklingError(
                        "args[0] from {} args has no __new__".format(
                            getattr(func, "__name__", "")
                        )
                    )
                if obj is not None and class_ is not obj.__class__:
                    raise PicklingError(
                        "args[0] from {} args has the wrong class".format(
                            getattr(func, "__name__", "")
                        )
                    )
            if new_largs:
                # on met les new_largs dans new_kwargs (l'enumerate manquait :
                # cette forme plantait depuis toujours sur des largs positionnels)
                new_parameters_names = list(signature(class_.__new__).parameters)
                for index, new_arg in enumerate(new_largs):
                    new_kwargs[new_parameters_names[index]] = new_arg
            newArgs = new_kwargs
        if not serialize_parameters.strict_pickle:

            if type(state) is tuple:
                # ATTENTION en vrais rien ne nous dit qu'on a pas voulu retourne un autre tuple de longeur deux, si c'est le cas on a codé
                if not class_has_user_getstate(class_) or not class_has_method(
                    class_, "__setstate__"
                ):
                    __dict__, state = state
                    if __dict__:
                        # fusionne slots et __dict__ dans un seul dictionnaire
                        state.update(__dict__)

            if type(state) is dict:
                if not class_has_user_getstate(class_):
                    # on devrait mettre ce qui suit pour être exacte mais couteux pour cas qui n'arrivera jamais : and ( class_.__reduce__ is object.__reduce__) and (class_.__reduce_ex__ is object.__reduce_ex__):
                    # le __reduce_ex__ a déjà recupéra les slots et attributs du __dict__

                    # add properties and getters (need obj)
                    _getters = serialize_parameters.getters

                    if _getters is True:
                        _getters = getters.get(class_, True)
                    elif type(_getters) is dict:
                        _getters = _getters.get(class_, False)
                    _properties = serialize_parameters.properties
                    if _properties is True:
                        _properties = properties.get(class_, True)
                    elif type(_properties) is dict:
                        _properties = _properties.get(class_, False)

                    if _getters is True or _properties is True:
                        (
                            class_slots,
                            class_properties,
                            class_getters,
                            class_setters,
                        ) = slots_properties_getters_setters_from_class(class_)
                        _getattribute = obj.__getattribute__
                        _dict = getattr(obj, "__dict__", None)
                        if _getters is True:
                            _getters = class_getters
                        if _properties is True:
                            _properties = class_properties
                    if _properties:
                        if state is _dict:
                            state = state.copy()
                        for key in _properties:
                            if "_" + key in state:
                                del state["_" + key]
                            state[key] = _getattribute(
                                key
                            )  # le stocker dans state_slots permet à pickle de restaurer des properties dans pickle._dumps.load_build :if slotstate:for k, v in slotstate.items():setattr(inst, k, v)
                    if _getters:
                        if state is _dict:
                            state = state.copy()
                        for key, getter_name in _getters.items():
                            try:
                                state[key] = _getattribute(getter_name)()
                            except TypeError:
                                pass

                    # remove default values (Je l'ai viré car il faut faire appel au __init__ et donc avoir recodé le reduce() pour pouvoir se permetre d'enlever les valeures par défaut):
                    """
                    ##remove_default_values = serialize_parameters.remove_default_values
                    ##if type(remove_default_values) is set :
                    ##    remove_default_values = (class_ in remove_default_values)
                    ##if remove_default_values:
                    ##    _dict = getattr(obj, "__dict__",None)
                    ##    default_values = default_state_from_class(class_)
                    ##    for key, default_value in default_values.items() :
                    ##        if key in state :
                    ##            if state[key] == default_value:
                    ##                if state is _dict:
                    ##                    state = _dict.copy()
                    ##               del(state[key])"""
                    attributes_filter = serialize_parameters.attributes_filter
                    if type(attributes_filter) is set:
                        attributes_filter = class_ in attributes_filter
                    state = sorted_filtered(state, attributes_filter)

    elif func is apply:
        class_, initLargs, initArgs = args
        # if initLargs is not None:
        #    raise PicklingError("args[2] from apply args must be None for pickle compatibility")
    elif (
        obj is not None
        and getattr(func, "__module__", "") is None
        and getattr(func, "__name__", "") == "_unpickle_type"
    ):
        # sip (PyQt6) : _unpickle_type(module, nom, arguments) rappelle la
        # classe. Elle est écrite elle-même : la fonction n'a pas de module, et
        # l'autoriser autoriserait toute classe sip [API-31]
        class_ = obj.__class__
        initArgs = args[2]
    else:
        class_ = func
        initArgs = args
    if dictitems and not isinstance(dictitems, dict):
        dictitems = dict(dictitems)
    if listitems and not isinstance(listitems, list):
        listitems = list(listitems)
    return class_, initArgs, state, listitems, dictitems, newArgs


def reduce(obj, protocol):
    # Check private dispatch table if any, or else copyreg.dispatch_table

    reduce_func = dispatch_table.get(obj.__class__)
    if reduce_func is not None:
        reduced = reduce_func(obj)
    else:
        # Check for a class with a custom metaclass; treat as regular class
        # try:
        #    issc = issubclass(t, type)
        # except TypeError: # t is not a class (old Boost; see SF #502085)
        #    issc = False
        # if issc:
        #    self.save_global(obj)
        #    return

        # Check for a __reduce_ex__ method, fall back to __reduce__
        reduce_func = getattr(obj, "__reduce_ex__", None)
        if reduce_func is not None:
            # try :
            # fait appel à __gestate__() si on n'a pas réimplementé __reduce__()
            reduced = reduce_func(protocol)
            # except :
            #    reduced =  generic__reduce_ex__(obj)
        else:
            reduce_func = getattr(obj, "__reduce__", None)
            if reduce_func is not None:
                reduced = reduce_func()
            else:
                raise PicklingError(
                    "Can't pickle %r object: %r" % (type(obj).__name__, obj)
                )

    if isinstance(reduced, str):
        raise ValueError(
            "{} reduce's methode return a string. It is not yet suported by serializejson"
        )  # A REVOIR !!!

    if serialize_parameters.strict_pickle:
        # Check for string returned by reduce(), meaning "save as global"
        if isinstance(reduced, str):
            return reduced
        # Assert that reduce_func() returned a tuple
        if not isinstance(reduced, tuple):
            raise PicklingError("%s must return string or tuple" % reduce_func)

        # Assert that it returned an appropriately sized tuple
        if not (2 <= len(reduced) <= 5):
            raise PicklingError(
                "Tuple returned by %s must have " "two to five elements" % reduce_func
            )

        if not callable(reduced[0]):
            raise PicklingError(
                f"first element returned by {obj.__class__.__name__}.__reduce_ex__()  or {obj.__class__.__name__}.__reduce__() must be callable"
            )
    return reduced


def generic__reduce_ex__(self, protocol=4):
    if (
        hasattr(self, "__reduce_ex__")
        and self.__class__.__reduce_ex__ is not object.__reduce_ex__
    ):
        return self.__reduce_ex__(protocol)
    if (
        hasattr(self, "__reduce__")
        and self.__class__.__reduce__ is not object.__reduce__
    ):
        return self.__reduce__()
    state, dictitems, listitems = None, None, None
    if hasattr(type(self), "__getstate__"):
        state = self.__getstate__()
    else:
        # state = getstate(self,filter_ = None,sort_keys = False)
        if hasattr(type(self), "__slots__"):
            slots = dict()
            for slot in slots_from_class(type(self)):
                if hasattr(self, slot):
                    slots[slot] = self.__getattribute__(slot)
            state = getattr(self, "__dict__", None), slots
        else:
            state = getattr(self, "__dict__", None)

    if isinstance(self, Mapping):
        dictitems = iter(self.items())
    if isinstance(self, MutableSequence):
        listitems = iter(self)

    if hasattr(type(self), "__getnewargs_ex__"):
        new_args, kwargs = self.__getnewargs_ex__()
        return (
            __newobj_ex__,
            (self.__class__, new_args, kwargs),
            state,
            listitems,
            dictitems,
        )
    elif hasattr(type(self), "__getnewargs__"):
        new_args = self.__getnewargs__()
        return __newobj__, (self.__class__, *new_args), state, listitems, dictitems
    else:
        return __newobj__, (self.__class__,), state, listitems, dictitems


def _onlyOneDimSameTypeNumbers(list_or_tuple):
    if len(list_or_tuple):
        type_first = type(list_or_tuple[0])
        if type_first in _bool_int_and_float_types:
            return all(type(elt) is type_first for elt in list_or_tuple)
    return False


def _onlyOneDimNumbers(list_or_tuple):
    if len(list_or_tuple):
        return all(type(elt) in _bool_int_and_float_types for elt in list_or_tuple)
    return False


if use_numpy:
    _bool_int_and_float_types = set(
        (
            float,
            int,
            bool,
            numpy.bool_,
            numpy.int8,
            numpy.int16,
            numpy.int32,
            numpy.int64,
            numpy.uint8,
            numpy.uint16,
            numpy.uint32,
            numpy.uint64,
            numpy.float32,
            numpy.float64,
        )
    )
else:
    _bool_int_and_float_types = set(
        (
            float,
            int,
            bool,
        )
    )


# --- Load -------------------------------------------------------


def const(self):
    return consts[self]
    # raise ValueError(f"{self} : {value} don't seems to be a const value")


class RefEnAttente(str):
    """Path of a ``{"$ref": ...}`` whose target is not known yet, replaced at
    the end of the document. A type of its own: a dict of the user may look the
    same. The marker itself stays a plain dict, as every reader expects."""

    attente = None  # (inst, state) posé par attend_ref


def attend_ref(inst, state):
    """Whether `state` holds a `$ref` that can only be resolved at the end of
    the document. ``inst.__setstate__`` is then called again once it is: for a
    ``__setstate__`` that uses its values at once instead of storing them."""
    for partie in state if type(state) is tuple else (state,):
        for value in (partie or {}).values():
            ref = value.get("$ref") if type(value) is dict else None
            if type(ref) is RefEnAttente:
                # portée par le marqueur, l'attente disparaît avec lui si le
                # chargement échoue
                ref.attente = (inst, state)
                return True
    return False


# @profile
def instance(
    __class__=object,
    __init__=None,
    __state__=None,
    __new__=None,
    __initArgs__=None,
    __items__=None,
    __dict__=None,
    **argsSup,
):
    """créer une instance d'un objet :
    instance(dictionnaire)
    instance(**dictionnaire)
    instance(class_,__init__,__state__)
    instance(class_,__init__,**attributesDict)
    instance(class_(*__init__),__state__)
    instance(class_(*__init__),**attributesDict)
    instance(__class__=...,__init__=...,attribute1 = ..., attribute2 = ...)
    """
    if __initArgs__ is not None:
        __init__ = __initArgs__  # pour retro-compatibilité avec anciens json
    inst = None
    if type(__class__) is str:
        if (
            __class__ == "type"
        ):  # == ne permet pas de comparer numpy.dtype(), is fait planter array.array('i', [1, 2, 3])
            if __init__ == "NoneType":
                return type(None)
            elif __init__:
                # cache DÉDIÉ aux valeurs de type (⚠ PAS
                # class_from_class_str_dict : c'est aussi le registre des
                # constructeurs, où "bytes" vaut bytesB64) — la résolution
                # passait par la machinerie d'import à CHAQUE objet type
                try:
                    return _type_values_cache[__init__]
                except KeyError:
                    class_ = _type_values_cache[__init__] = (
                        class_from_class_str(__init__))
                    return class_
            else:
                return type
        try:
            # acceleration en allant directement charcher la class_ à partir de la string dans un dictionnaire de cash
            class_ = class_from_class_str_dict[__class__]
        except Exception:  # pas KeyboardInterrupt [API-9]
            class_ = class_from_class_str_dict[__class__] = class_from_class_str(
                __class__
            )
    else:
        if type(__class__) is dict:
            # permet de gere le cas ou on donne directement un dictionnaire en premier argument
            return instance(**__class__)
        elif isinstance(__class__, type):  # isclass, sans l'appel python
            class_ = __class__
        elif type(__class__) not in notInstanceTypes and hasattr(
            __class__, "__new__"
        ):
            # isInstance en ligne : une instance DÉJÀ construite (mode
            # rehydrate, $ref matérialisé, serializeRepr) — chemin pris une
            # fois par objet applicatif, les appels python y comptent
            inst = __class__
            class_ = inst.__class__
        else:
            raise Exception(
                "erreure lors de la creation d'instance le premier parametre de Instance() n'est ni une classe , ni string representant un classe , ni une instance, ni un dictionnaire, ni un callable (fonction)"
            )

    if inst is None:

        if __new__ is not None or __init__ is None:
            __new__type = type(__new__)
            if __new__type in (list, tuple):
                inst = class_.__new__(class_, *__new__)
            elif __new__type is dict:
                inst = class_.__new__(class_, **__new__)
            elif __new__ is not None:
                # when braces have been removed during serialization
                inst = class_.__new__(class_, __new__)
            else:
                inst = class_.__new__(class_)  # __init__ is None
            if (
                __init__ is not None
            ):  # EN VRAI N'ARRIVE JAMAIS AVEC PICKLE, pourrait arriver avec methode __serialisejson__ ou plugin
                __init__type = type(__init__)
                if __init__type in (list, tuple):
                    inst.__init__(*__init__)
                elif __init__type is dict:
                    inst.__init__(**__init__)
                else:
                    # when braces have been removed during serialization
                    inst.__init__(__init__)
        elif __init__ is not None:
            __init__type = type(__init__)
            if __init__type in (list, tuple):
                inst = class_(*__init__)
            elif __init__type is dict:
                inst = class_(**__init__)
            else:
                # when braces have been removed during serialization
                inst = class_(__init__)

    if __items__:
        if isinstance(inst, list):
            # avant update : un dérivé de list peut en avoir une à lui [DAT-31]
            inst.extend(__items__)
        else:
            try:
                inst.update(__items__)
            except Exception:  # pas KeyboardInterrupt [API-9]
                inst.extend(__items__)

    if __dict__ is not None:
        # partage physique du __dict__ (clé "__dict__" écrite par l'encodeur
        # pour un état déjà sérialisé ailleurs) : ASSIGNATION, pas recopie —
        # les objets qui partageaient leur __dict__ le partagent à nouveau
        inst.__dict__ = __dict__

    if argsSup:
        __state__ = argsSup

    if (__state__ is inst and isinstance(inst, dict)
            and not hasattr(type(inst), "__setstate__")):
        # dict qui est son propre __dict__ (accès o.cle) [DAT-35]
        inst.__dict__ = inst
    elif __state__:
        if hasattr(type(inst), "__setstate__"):
            # j'ai du remplacer hasMethod(inst,"__setstate__") par hasattr(inst,"__setstate__") pour pouvoir deserialiser des sklearn.tree._tree.Tree en json "__setstate__" n'est pas reconnu comme étant une methdoe !? alors que bien là .
            inst.__setstate__(etat_pour_setstate(type(inst), __state__))
        else:
            _setters = serialize_parameters.setters
            if _setters is True:
                _setters = setters.get(class_, True)
            elif type(_setters) is dict:
                _setters = _setters.get(class_, False)
            _properties = serialize_parameters.properties
            if _properties is True:
                _properties = properties.get(class_, True)
            elif type(_properties) is dict:
                _properties = _properties.get(class_, False)
            setstate(inst, __state__, setters=_setters, properties=_properties)
    return inst


valid_char_for_var_name = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")


class RenvoiAmbigu(Exception):
    """Chemin traversant un dict encore à l'état d'enveloppe, dont les clés sont
    les graphies ÉCRITES ("2" pour l'entier 2, "'2'" pour la chaîne) : à suivre
    à la fin du document. Même règle que sj_resolve_ref_path [DAT-22]"""


def _cles_encodees(dic):
    # dict écrit en enveloppe {"__class__": "dict", ...} ; sinon ses clés sont
    # écrites telles quelles (miroir de sj_cles_encodees) [DAT-29]
    return ("__class__" in dic or "$ref" in dic
            or not all(isinstance(cle, str) for cle in dic))


def from_name(path, accept_dict_as_object=False, materialize=None, brut=False,
              **variables):
    """Voir `_from_name` ; relit aussi les chemins de l'ANCIENNE grammaire.

    Avant DAT-5, une clé ['...'] s'écrivait sans échappement et le segment se
    fermait sur le premier « '] » : une clé finissant par « \\ » ou contenant
    « \\\\ » ne se relit plus dans la grammaire échappée. Si la lecture échoue,
    le chemin est réécrit dans la grammaire actuelle et relu [DAT-13].
    """
    try:
        return _from_name(path, accept_dict_as_object, materialize, brut,
                          **variables)
    except RenvoiAmbigu:
        raise
    except Exception:
        neuf = _chemin_ancien_vers_neuf(path) if "\\" in path else path
        if neuf == path:
            raise
        try:
            return _from_name(neuf, accept_dict_as_object, materialize, brut,
                              **variables)
        except Exception:
            pass
        raise


def _chemin_ancien_vers_neuf(path):
    from serializejson.indexation import chemin_cle

    morceaux = []
    i = 0
    while True:
        debut = path.find("['", i)
        if debut < 0:
            morceaux.append(path[i:])
            return "".join(morceaux)
        fin = path.find("']", debut + 2)
        if fin < 0:
            morceaux.append(path[i:])
            return "".join(morceaux)
        morceaux.append(path[i:debut + 2])
        morceaux.append(chemin_cle(path[debut + 2:fin]))
        morceaux.append("']")
        i = fin + 2


def _from_name(path, accept_dict_as_object=False, materialize=None, brut=False,
               **variables):
    """fonction qui permet d'evaluer une expression pour acceder à une valeure à partir de son nom qualifié
    fonctionne comme eval, mais securisé en acceptant juste la qualification avec "." et l'indexation avec des []
    ATTENTION cette fonction n'a pas été testée à fond,il faudrait ecrire des tests!

    examples :
    variable.attribute
    variable["key"]
    variable['key']
    variable[variable2]

    variable.attribute.attribute
    variable.attribute["key"]
    variable.attribute['key']
    variable.attribute[variable2]

    variable["key"].attribute
    variable["key"]["key"]
    variable["key"]['key']
    variable["key"][variable2]

    par contre à priori ne marche pas avec :
    variable[variable2.attribute]


    """
    # return(ast.literal_eval(path))
    # return(eval(path,{},variables))
    # current = root
    current = None
    in_simple_quotes = False
    in_double_quotes = False
    in_squares = False
    # in_curly = False
    is_first = True
    # is_var = False
    in_var = False
    in_attribute = False
    first_ch_of_square = False
    backslash_escape = False
    element_chars = []
    for i, ch in enumerate(path):
        if in_squares:
            if first_ch_of_square:
                first_ch_of_square = False
                # if ch == "{":
                #    in_curly = True
                #    is_var = True
                # el
                in_double_quotes = False
                in_simple_quotes = False
                in_number = False
                in_var = False
                if ch == '"':  # "
                    in_double_quotes = True
                elif ch == "'":
                    in_simple_quotes = True
                elif ch.isdigit():
                    in_number = True
                    element_chars.append(ch)
                else:
                    in_var = True
                    element_chars.append(ch)
                    # raise Exception("%s is not a valid path in json" % path)
            else:

                # if in_curly:
                #    if ch == "}":
                #        in_curly = False
                #    else:
                #        element_chars.append(ch)
                # el
                if in_number:
                    if ch.isdigit():
                        element_chars.append(ch)
                    elif ch == "]":
                        in_squares = False
                        if element_chars:
                            index = int("".join(element_chars))
                            if type(current) is _ArgumentsVivants:
                                # index après __init__ : simple obj[index],
                                # sauf les natifs écrits en arguments (DAT-6)
                                current = current.obj
                                arguments = _arguments_natifs(current)
                                if arguments is not None:
                                    current = arguments
                            current = current[index]
                            is_first = False
                        element_chars = []
                    else:
                        raise Exception("%s is not a valid path in json" % path)
                elif in_simple_quotes:
                    if backslash_escape:
                        # caractère échappé (« \\ », « \' ») : gardé tel quel
                        # (DAT-5 ; il était perdu, une clé à antislash cassait)
                        backslash_escape = False
                        element_chars.append(ch)
                    elif ch == "\\" and path[i + 1 : i + 2] in ("\\", "'"):
                        # « \ » n'échappe que « \ » et « ' » (DAT-5) : un ancien
                        # json à clé contenant un antislash brut se relit tel quel
                        backslash_escape = True
                    elif ch == "'" and path[i + 1 : i + 2] == "]":
                        # la clé peut contenir des apostrophes (b'k',
                        # 'true'...) : le segment ne se ferme que sur « '] »
                        in_simple_quotes = False
                    else:
                        element_chars.append(ch)
                elif in_double_quotes:
                    if backslash_escape:
                        # caractère échappé (« \\ », « \' ») : gardé tel quel
                        # (DAT-5 ; il était perdu, une clé à antislash cassait)
                        backslash_escape = False
                        element_chars.append(ch)
                    elif ch == "\\":  # \
                        # we are in a quote and we see a backslash; escape next char:
                        backslash_escape = True
                    elif ch == '"':
                        in_double_quotes = False
                    else:
                        element_chars.append(ch)
                elif ch == "]":
                    if element_chars:
                        key = "".join(element_chars)
                        if in_var:
                            key = _variable(key, variables)
                        if (type(current) is _ArgumentsVivants
                                and isinstance(current.obj, dict)):
                            # clé après __init__ sur un dict (Counter,
                            # OrderedDict) : aucun accesseur, le décodage
                            # de clé ci-dessous s'applique
                            current = current.obj
                        if isinstance(current, dict) and type(key) is str:
                            # ENVELOPPE de dict à clés non-str : le chemin
                            # porte le texte encodé de la clé, le dict
                            # reconstruit la clé décodée — décodage d'abord
                            # (une clé int 2 et une clé str '2' coexistantes
                            # s'écrivent '2' et "'2'" : sans cette priorité,
                            # ['2'] tomberait sur la mauvaise)
                            from serializejson import _decode_cle
                            cle = _decode_cle(key)
                            if brut and key in current:
                                # document resté en dicts : ses clés sont
                                # celles que le chemin porte
                                current = current[key]
                            elif cle is not key and cle in current:
                                # materialize : le document se lit encore
                                if (materialize is not None
                                        and "__class__" in current):
                                    raise RenvoiAmbigu(path)
                                if (type(cle) is str and key in current
                                        and not _cles_encodees(current)):
                                    cle = key
                                current = current[cle]
                            else:
                                current = current[key]
                        else:
                            current = _getitem(current, key)
                        # is_first = False
                        element_chars = []
                    else:
                        raise Exception("%s is not a valid path in json" % path)
                    in_squares = False
                    in_var = False

                elif in_var:
                    if ch in valid_char_for_var_name:
                        element_chars.append(ch)
                    else:
                        raise Exception("%s is not a valid path in json" % path)
        # elif in_curly:
        #    if ch == '}':
        #        in_curly = False
        #    else :
        #        element_chars.append(ch)
        # elif ch == '{':
        #    in_curly = True
        #    is_curly = True

        elif ch == "[":

            # is_var = False
            if element_chars:
                element = "".join(element_chars)
                if is_first:
                    if in_var:
                        current = _variable(element, variables)
                    else:
                        raise Exception(
                            "firts element of path must be a name_of_variable"
                        )
                    is_first = False
                else:
                    if in_var:
                        element = _variable(element, variables)
                    current = _getattr(
                        current, element, accept_dict_as_object, materialize
                    )  # permet de marcher avec slot et properties,mais pas getters
                element_chars = []
            in_squares = True
            in_var = False
            first_ch_of_square = True

        elif ch == ".":
            if not element_chars and path[i - 1 : i] != "]":
                # ".a" ou "root..a" : pas vide [CRA-6]
                raise ValueError(f"{path!r} is not a valid path")
            if element_chars:
                element = "".join(element_chars)
                if is_first:
                    if in_var:
                        current = _variable(element, variables)
                    else:
                        raise Exception(
                            "firts element of path must be a name_of_variable"
                        )
                    is_first = False
                else:
                    if in_var:
                        element = _variable(element, variables)
                    current = _getattr(
                        current, element, accept_dict_as_object, materialize
                    )  # permet de marcher avec slot et properties,mais pas getters
                element_chars = []
            in_var = False
            in_attribute = True
        elif in_attribute:
            element_chars.append(ch)
        else:
            element_chars.append(ch)
            in_var = True

    if element_chars:  # on est sur le dernier element
        element = "".join(element_chars)
        if is_first:
            if in_var:
                current = _variable(element, variables)
            else:
                raise Exception("firts element of path must be a name_of_variable")
        else:
            if in_var:
                element = _variable(element, variables)
            current = _getattr(
                current, element, accept_dict_as_object, materialize
            )  # permet de marcher avec slot et properties,mais pas getters
    elif in_squares or path[-1:] == ".":
        # "root." ou "root[" : chemin tronqué, rendait l'objet courant [CRA-6]
        raise ValueError(f"{path!r} is not a valid path")
    if type(current) is _ArgumentsVivants:
        current = current.obj
    return current


# noms à double soulignement qu'un chemin $ref peut traverser : les clés
# réservées de l'enveloppe. Tout autre dunder (__class__, __globals__,
# __call__...) sortait du document [SEC-2]
_DUNDERS_DE_CHEMIN = frozenset(
    ("__init__", "__new__", "__items__", "__state__", "__dict__"))
_CLES_ENVELOPPE = _DUNDERS_DE_CHEMIN | {"__class__", "__initArgs__"}


def _refuse_dunder(nom):
    if (type(nom) is str and nom[:2] == "__" and nom[-2:] == "__"
            and nom not in _DUNDERS_DE_CHEMIN):
        raise ValueError(f"{nom!r} is not allowed in a $ref path")


def _variable(nom, variables):
    # premier élément d'un chemin, ou index [nom] : une variable fournie par
    # l'appelant (root), jamais un builtin (exit, open...) [SEC-2]
    try:
        return variables[nom]
    except KeyError:
        raise ValueError(f"unknown name {nom!r} in path") from None


def _arguments_natifs(obj):
    # arguments `__init__` qu'écrit l'encodeur pour slice, range et complex
    # (rapidjson.cpp, branche « complex / range / slice ») : un $ref vers
    # « root[0].__init__[1] » les désigne
    type_ = type(obj)
    if type_ is slice or type_ is range:
        return (obj.start, obj.stop, obj.step)
    if type_ is complex:
        return (obj.real, obj.imag)
    return None


class _ArgumentsVivants:
    # `x.__init__` sur un objet DÉJÀ construit : ses arguments de constructeur
    # ne se lisent plus que par accesseur (parent() d'un QObject). Seul ce pas
    # autorise l'appel d'un accesseur ; partout ailleurs un [clé] est un
    # simple obj[clé] [SEC-2]
    __slots__ = ("obj",)

    def __init__(self, obj):
        self.obj = obj


def _getitem(obj, key):
    if type(obj) is not _ArgumentsVivants:
        return obj[key]
    obj = obj.obj
    try:
        return obj[key]
    except TypeError:
        if type(key) is not str:
            raise
        _refuse_dunder(key)
        valeur = getattr(obj, key)
        if not callable(valeur):
            return valeur
        # seul un ACCESSEUR est appelé, reconnu à son setter (parent /
        # setParent), même règle que _descend : `root.a.__init__['clear']`
        # n'appelle plus a.clear() [SEC-2]
        if not callable(getattr(obj, "set" + key[:1].upper() + key[1:], None)):
            raise ValueError(f"{key!r} is not an accessor of {type(obj).__name__}")
        return valeur()


def _getattr(obj, attribut, accept_dict_as_object, materialize=None):
    _refuse_dunder(attribut)
    if type(obj) is _ArgumentsVivants:
        obj = obj.obj
    if (attribut == "__state__" and isinstance(obj, dict)
            and "__class__" in obj and "__state__" not in obj):
        # enveloppe laissée en dict (classe non autorisée) : son état y est
        # à plat [DAT-46]
        return {cle: v for cle, v in obj.items()
                if cle not in _CLES_ENVELOPPE}
    if accept_dict_as_object and type(obj) is dict :#and "__class__" in obj:
        try:
            return obj[attribut]
        except KeyError:
            # valeur d'une ENVELOPPE de dict à clés non-str : le chemin porte
            # le texte encodé de la clé ('2', b'k'...), le dict reconstruit
            # porte la clé DÉCODÉE
            from serializejson import _decode_cle
            try:
                return obj[_decode_cle(attribut)]
            except KeyError:
                # attribut ou méthode d'un OBJET encore en construction (le
                # chemin traverse son dict d'enveloppe) : résolu sur
                # l'instance, que materialize crée par anticipation
                if materialize is None or "__class__" not in obj:
                    raise
                return getattr(materialize(obj), attribut)
    else:
        # chemin vers l'intérieur d'une ENVELOPPE de collection
        # (root[0].__items__[0], root[0].__init__['a']...) : sur l'objet
        # reconstruit, les éléments sont l'objet lui-même (deque,
        # OrderedDict, Counter), et __init__ la fabrique d'un defaultdict.
        # __init__ s'intercepte AVANT getattr (toujours résolu, en méthode) ;
        # un vrai attribut de données ne porte jamais ces noms réservés
        # (l'encodeur route un état à clé réservée sous __state__)
        if attribut == "__init__":
            fabrique = getattr(obj, "default_factory", None)
            return fabrique if fabrique is not None else _ArgumentsVivants(obj)
        if attribut == "__new__":
            # arguments de __new__ d'un tuple = le tuple (comme en C) [DAT-28]
            return obj
        if attribut[:1] == "~":
            # cle virtuelle d'un greffon sur un objet deja construit
            # (root.~windows[0].~children[2]) : son lecteur la rend
            getter = rehydrate_getters.get(attribut)
            if getter is not None:
                return getter(obj)
        try:
            # permet de marcher avec slot et properties,mais pas getters
            return getattr(obj, attribut)
        except Exception:  # pas KeyboardInterrupt [API-9]
            for methode in [
                f"get{attribut}",
                f"get_{attribut}",
                f"get{attribut[0].upper()}{attribut[1:]}",
            ]:
                if hasattr(obj, methode):
                    return getattr(obj, methode)()
            if attribut == "__items__":
                return obj
            if attribut == "__state__" and hasattr(obj, "__dict__"):
                # la classe n'a plus de __setstate__ : l'état y a été posé
                return obj.__dict__
            raise


def _get_getters(extra_getters):
    if isinstance(extra_getters, bool):
        return extra_getters
    else:
        getters_ = getters.copy()
        if isinstance(extra_getters, dict):
            for class_, class_getters in extra_getters.items():
                getters_[class_] = class_getters
        elif isinstance(extra_getters, (list, set, tuple)):  # dict accepté [API-9]
            for class_ in extra_getters:
                getters_[class_] = True
        elif extra_getters is not None:
            raise TypeError(
                "Encoder getters argument must be None, bool, list, tuple, set or dict, not '%s'"
                % type(extra_getters)
            )
        return getters_


def _get_setters(extra_setters):
    if isinstance(extra_setters, bool):
        return extra_setters
    elif extra_setters is None:
        return setters
    else:
        setters_ = setters.copy()
        if isinstance(extra_setters, dict):
            for class_, class_setters in extra_setters.items():
                setters_[class_] = class_setters
        elif isinstance(extra_setters, (list, set, tuple)):  # dict accepté [API-9]
            for class_ in extra_setters:
                setters_[class_] = True
        else:
            raise TypeError(
                "Decoder setters argument must be None, bool, list, tuple, set or dict, not '%s'"
                % type(extra_setters)
            )
        return setters_


def _get_properties(extra_properties):
    if isinstance(extra_properties, bool):
        return extra_properties
    elif extra_properties is None:
        return properties
    else:
        properties_ = properties.copy()
        if isinstance(extra_properties, dict):
            for class_, class_properties in extra_properties.items():
                properties_[class_] = class_properties
        elif isinstance(extra_properties, (list, set, tuple)):  # dict accepté [API-9]
            for class_ in extra_properties:
                properties_[class_] = True
        else:
            raise TypeError(
                "Decoder properties argument must be None, bool, list, tuple, set or dict, not '%s'"
                % type(extra_properties)
            )
        return properties_


# --- Import of plugins -------------------------------------------------------
from . import plugins  # le laisser à la fin ! needed for plugin regord
