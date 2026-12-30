# -*- coding: utf-8 -*-
"""FIL-4c : les paramètres lus hors d'un dump ou d'un load ont des défauts,
même dans un processus où rien n'a encore été lu ni écrit."""
import os
import subprocess
import sys

DEBUT = """
import sys
sys.path[:0] = [%r, %r]
import conftest, serializejson
from serializejson import tools, serialize_parameters, rapidjson
class A:
    def __init__(self):
        self.x = 1
    @property
    def double(self):
        return self._d
    @double.setter
    def double(self, v):
        self._d = 2 * v
    def setX(self, v):
        self.x = v + 100
"""


def _neuf(code):
    ici = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([sys.executable, "-c", DEBUT % (ici, os.path.dirname(ici)) + code],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-1500:]


def test_instance_sans_load():
    # setters et properties : les défauts du Decoder, donc comme un load
    _neuf("""
o = tools.instance(__class__=A, __state__={"x": 3, "double": 4})
assert (o.x, o._d) == (103, 8), o.__dict__
class S:
    __slots__ = ("a",)
assert tools.instance(__class__=S, __state__={"a": 5}).a == 5
d = serializejson.Decoder()
assert serialize_parameters.setters is d.setters is True
assert serialize_parameters.properties is d.properties is True
""")


def test_dict_du_fil_prime():
    _neuf("""
avant = rapidjson._params_pose({"setters": False, "properties": False,
                                "bytes_compression": 7})
try:
    assert serialize_parameters.setters is False
    assert serialize_parameters.bytes_compression == 7
    o = tools.instance(__class__=A, __state__={"x": 3})
    assert o.x == 3, o.__dict__
finally:
    rapidjson._params_pose(avant)
assert serialize_parameters.setters is True
j = '{"__class__": "__main__.A", "__state__": {"x": 3}}'
assert serializejson.loads(j, authorized_classes=[A], setters=False).x == 3
assert serializejson.loads(j, authorized_classes=[A]).x == 103
""")


def test_reducteur_et_greffons_sans_dump():
    _neuf("""
assert tools.tuple_from_instance(b"abc\\xff" * 9)[0] == "bytes"
assert tools.tuple_from_instance(A.__new__(A))[0] is not None
e = serializejson.Encoder()
e.dumps([1])
for nom, v in e._params_pousses.items():
    if nom not in ("setters", "properties"):
        assert getattr(serialize_parameters, nom) == v, nom
serializejson.Encoder(array_readable_max_size=9).dumps([1])
assert serialize_parameters.array_readable_max_size == 0
assert not hasattr(serialize_parameters, "parametre_inconnu")
""")
