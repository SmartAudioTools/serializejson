from ..tools.dictionaries import remove
import inspect
import collections
from pathlib import PurePath
import sys
import _ctypes
import types
from collections import OrderedDict

try:
    import numpy

    use_numpy = True
except:
    use_numpy = False


def from_id(obj_id):
    """ Inverse of id() function. """
    return _ctypes.PyObj_FromPtr(obj_id)


_QT_CORE_MODULES = ("PySide6.QtCore", "PySide2.QtCore", "PyQt6.QtCore", "PyQt5.QtCore")


def _signal_types():
    """(types de signal lié, types de signal de classe) des bindings Qt importés."""
    bound, declared = [], []
    for name in _QT_CORE_MODULES:
        module = sys.modules.get(name)
        for attr, kinds in (
            ("SignalInstance", bound),
            ("pyqtBoundSignal", bound),
            ("Signal", declared),
            ("pyqtSignal", declared),
        ):
            kind = getattr(module, attr, None)
            if isinstance(kind, type):
                kinds.append(kind)
    return tuple(bound), tuple(declared)


def _state_dict(obj):
    """__dict__ de obj sans les signaux liés que PySide6 y met en cache [API-30].

    Trié : l'ordre des attributs n'est pas une différence (le json les trie).
    Un signal rangé par le code sous un nom qui n'est pas celui d'un signal
    de la classe reste comparé."""
    bound, declared = _signal_types()
    cls = type(obj)
    return {
        key: value
        for key, value in sorted(obj.__dict__.items(), key=lambda item: str(item[0]))
        if not (
            isinstance(value, bound) and isinstance(getattr(cls, key, None), declared)
        )
    }


_ABSENT = object()


def _slots_state(obj):
    """valeur de chaque slot de obj ; _ABSENT s'il n'est pas rempli."""
    state = {}
    for cls in type(obj).__mro__:
        slots = cls.__dict__.get("__slots__", ())
        for slot in (slots,) if isinstance(slots, str) else slots:
            if slot in ("__dict__", "__weakref__"):
                continue
            if slot.startswith("__") and not slot.endswith("__"):
                slot = "_" + cls.__name__.lstrip("_") + slot
            state[cls, slot] = getattr(obj, slot, _ABSENT)
    return state


def _hashable_key(value):
    """clé d'un élément haché : son type compte (1 et True), nan est égal à nan."""
    if isinstance(value, float) and value != value:
        return type(value), "nan"
    if isinstance(value, tuple):
        return type(value), tuple(map(_hashable_key, value))
    if isinstance(value, frozenset):
        return type(value), frozenset(map(_hashable_key, value))
    return type(value), value


def _c_reduced(obj):
    """arguments et état rendus par le __reduce__ écrit en C de obj, ou None.

    C'est là que se voit ce qu'un type C ne montre pas autrement : arguments
    d'une exception ou d'un partial, maxlen d'un deque, fabrique d'un
    defaultdict, octets d'un scalaire numpy."""
    cls = type(obj)
    if cls.__reduce_ex__ is not object.__reduce_ex__:
        method = cls.__reduce_ex__
    else:
        method = cls.__reduce__
        if method is object.__reduce__:
            return None
    if isinstance(method, types.FunctionType):
        return None
    try:
        reduced = obj.__reduce_ex__(4)
    except Exception:  # pas sérialisable (TypeError, ValueError de ctypes...)
        return None
    if not isinstance(reduced, tuple):
        return None
    state = reduced[2] if len(reduced) > 2 else None
    if isinstance(state, dict):
        # les attributs sont comparés avec __dict__ ; le reste ne se voit
        # qu'ici (name d'une AttributeError)
        attributes = getattr(obj, "__dict__", ())
        state = {k: v for k, v in state.items() if k not in attributes}
    return reduced[1], state


def _c_equal(a, b):
    """== du premier type C de la classe ; None si aucun n'en a.

    Un == écrit en python est ignoré : c'est l'état qui est comparé."""
    for cls in type(a).__mro__[:-1]:
        method = cls.__dict__.get("__eq__")
        if method is not None and not isinstance(method, types.FunctionType):
            return method(a, b) is True
    return None


def _difference(a, b, seen):
    """None si a et b sont égaux, sinon le premier couple qui diffère."""
    if a is b:
        return None
    cls = type(a)
    if cls is not type(b):
        return cls, type(b)
    if isinstance(a, (type, types.FunctionType, types.ModuleType)):
        return a, b  # comparés par identité
    pair = (id(a), id(b))
    if pair in seen:  # cycle, ou déjà comparés
        return None
    seen[pair] = a, b  # tenus : leurs id ne peuvent pas resservir
    different = None
    if use_numpy and isinstance(a, numpy.ndarray):
        if a.dtype != b.dtype:
            return a.dtype, b.dtype
        if a.shape != b.shape:
            return a.shape, b.shape
        a_array, b_array = numpy.asarray(a), numpy.asarray(b)
        if a.dtype.kind in "OV":
            different = _difference(
                a_array.ravel().tolist(), b_array.ravel().tolist(), seen
            )
        elif not numpy.array_equal(
            a_array, b_array, equal_nan=a.dtype.kind in "fcmM"
        ):
            return a, b
    elif isinstance(a, (set, frozenset)):
        if collections.Counter(map(_hashable_key, a)) != collections.Counter(
            map(_hashable_key, b)
        ):
            return a, b
    elif isinstance(a, PurePath):  # ses slots sont des caches
        return None if a == b else (a, b)
    else:
        reduced = _c_reduced(a)
        if reduced is not None:
            different = _difference(reduced, _c_reduced(b), seen)
        if different is not None:
            return different
        if isinstance(a, (list, tuple, collections.deque)):
            if len(a) != len(b):
                return a, b
            for a_elt, b_elt in zip(a, b):
                different = _difference(a_elt, b_elt, seen)
                if different is not None:
                    return different
        elif isinstance(a, dict):
            if list(map(_hashable_key, a)) != list(map(_hashable_key, b)):
                return a.keys(), b.keys()
            for a_elt, b_elt in zip(a.values(), b.values()):
                different = _difference(a_elt, b_elt, seen)
                if different is not None:
                    return different
        elif reduced is None:
            if isinstance(a, complex):
                different = _difference((a.real, a.imag), (b.real, b.imag), seen)
            elif not (isinstance(a, float) and a != a and b != b):
                equal = _c_equal(a, b)
                if equal is None:
                    # rien de visible : égaux seulement si la classe est en python
                    equal = (
                        cls is object
                        or hasattr(a, "__dict__")
                        or hasattr(cls, "__slots__")
                    )
                if not equal:
                    return a, b
    slots = _slots_state(a)
    if different is None and slots:
        different = _difference(slots, _slots_state(b), seen)
    if different is None and hasattr(a, "__dict__"):
        different = _difference(_state_dict(a), _state_dict(b), seen)
    return different


def deepCompare(a, b, return_reason=False):
    """Compare a et b en profondeur : type, contenu, __slots__ et __dict__.

    nan est égal à nan. ⚠ L'état C++ d'un QObject (texte, géométrie...) n'est
    pas vu : deux widgets qui ne diffèrent que par lui sont jugés égaux. De
    même pour tout type C sans == ni __reduce__ en C (random.Random).

    Avec return_reason=True, rend (égal, raison_a, raison_b)."""
    different = _difference(a, b, {})
    if return_reason:
        return (different is None, *(different or (None, None)))
    return different is None


def hasMethod(obj, method):
    return hasattr(obj, method) and inspect.ismethod(getattr(obj, method))


def class_has_method(class_, method):
    method = getattr(class_, method, None)
    if method is not None:
        return callable(method)
    return False


# ---- TESTS -------------------------------------------------


def isQWidget(obj):
    return hasattr(
        obj, "disconnect"
    )  # ATTENTION SI CHANGE, DOIT CHANGER EGALEMENT LE HACK (FAUSSE METHODE) DANS SmarFace/models.py  pyqtConfigure ne marche pas avec PySide2


builtInTypes = (
    type(None),
    bool,
    memoryview,
    bytearray,
    bytes,
    complex,
    dict,
    float,
    frozenset,
    int,
    list,
    range,
    set,
    slice,
    str,
    tuple,
)


# inspect.isclass/isfunction/ismodule SONT ces trois isinstance (inspect.py) :
# un seul isinstance au lieu de trois appels python, à sémantique identique
notInstanceTypes = builtInTypes + (type, types.FunctionType, types.ModuleType)


def isInstance(obj):
    return not isinstance(obj, notInstanceTypes) and hasattr(
        obj, "__new__"
    )  # permet d'eliminer les types de base (int, float etc et les fonctions)
    # return hasattr(obj,'__new__') and ( str(obj.__class__)[1:6] == 'class' or  str(type(obj)) == "<type 'numpy.ndarray'>") and not inspect.isclass(obj) and not inspect.isfunction(obj) # permet d'eliminer les types de base (int, float etc et les fonctions)


def isClass(obj):
    return inspect.isclass(obj)


def isModule(obj):
    return inspect.ismodule(obj)
    # return type(obj) == types.ModuleType


def isFunction(obj):
    return inspect.isfunction(obj)


def isCallable(obj):
    return hasattr(obj, "__call__")  # retournera true aussi pour classe.. à revoir ?


def ismethod_or_methoddescriptor(object):
    # if isclass(object) or isfunction(object):
    if isinstance(object, (type, types.FunctionType)):
        return False
    if isinstance(object, types.MethodType):
        return True
    tp = type(object)
    return hasattr(tp, "__get__") and not hasattr(tp, "__set__")


def ismethod_methoddescriptor_or_function(object):
    # if isclass(object) or isfunction(object):
    if isinstance(object, type):
        return False
    if isinstance(object, (types.MethodType, types.FunctionType, types.BuiltinFunctionType)):
        return True
    tp = type(object)
    return hasattr(tp, "__get__") and not hasattr(tp, "__set__")


def isdatadescriptor(object):
    """Return true if the object is a data descriptor.

    Data descriptors have both a __get__ and a __set__ attribute.  Examples are
    properties (defined in Python) and getsets and members (defined in C).
    Typically, data descriptors will also have __name__ and __doc__ attributes
    (properties, getsets, and members have both of these attributes), but this
    is not guaranteed."""
    # if isclass(object) or ismethod(object) or isfunction(object):
    if isinstance(object, (type, types.MethodType, types.BuiltinMethodType)):
        return False
    tp = type(object)
    return hasattr(tp, "__get__") and hasattr(tp, "__set__")


# --- COMPARAISONS -------------------


def comp(obj1, obj2):
    """code a  l arrache, il faudrait passer du temps pour voir ca mieux"""
    if hasattr(obj1, "__dict__") and hasattr(obj2, "__dict__"):
        return obj1.__dict__ == obj2.__dict__
    else:
        return obj1 == obj2


# --- AJOUTE LES INIT ARGS AUX ATTRIBUTS ----------


def add_Args(dictLocals):
    """
    permet d'ajouter automatiquement les arguments (du init par ex) comme attribute de l'objet

    def __init__(self) :
        add_Args(locals())
    """
    self = dictLocals["self"]
    for key, value in dictLocals.items():
        if key != "self":
            self.__dict__["_" + key] = value

    # SAVE INIT ARGS TOOLS ---------------

    """
    truc pour sauvegarder automatiquement initArgs à  la creation de l'objet

    def __init__(self) :
        saveInitArgsDict(locals())       # sauve  init Arguments dans dictionnaire __initArgsDict__
    def __getinitargs__(self) :
        GenerateInitArgs(self)          # demande de restaurer avec __initArgsDict__ aussi bien avec Pickle que JSON
    def __getstate__(self)
        return filtreInitArgsDict(self) # filtre '__initArgsDict__' pour ne pas le sauver dans etat objet
    """


def saveInitArgsDict(dictLocals):  # a verifier
    self = dictLocals["self"]
    del dictLocals["self"]
    self.__initArgsDict__ = dictLocals


def generateInitArgs(self):
    import inspect

    initArgsNames = inspect.getargspec(self.__init__).args[1:]
    initArgsValues = []
    for name in initArgsNames:
        initArgsValues.append(self.__initArgsDict__[name])
    return tuple(initArgsValues)


def filtreInitArgsDict(self):
    return remove(self.__dict__, "__initArgsDict__")
