# -*- coding: utf-8 -*-
"""PUB-11 : le module compilé chargé est celui qui va avec le Python."""
import filecmp
import os
import re
import subprocess
import sys
import sysconfig

import pytest

import serializejson

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUE = bool(os.environ.get("SERIALIZEJSON_TESTS_ROUE"))
depot = pytest.mark.skipif(ROUE, reason="roue installée")


def _python(code, dossier):
    # ni conftest ni dossier courant : ce que voit une application
    chemin = "" if ROUE else "sys.path.insert(0, %r)\n" % RACINE
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run([sys.executable, "-c", "import sys\n" + chemin + code],
                          capture_output=True, text=True, timeout=120,
                          cwd=str(dossier), env=env)


def _copie(abi):
    nom = "rapidjson.cpython-%s-x86_64-linux-gnu.so" % abi
    copie = os.path.join(RACINE, "serializejson", nom)
    if not os.path.exists(copie):
        pytest.skip("pas de copie " + nom)
    return copie, os.path.join(RACINE, "rapidjson", nom)


@pytest.mark.parametrize("numero", ["", "m._sj_interface = -1"])
def test_module_d_une_autre_version_refuse(tmp_path, numero):
    r = _python("""
import types
m = types.ModuleType("serializejson.rapidjson")
m.__file__ = "/ailleurs/rapidjson.perime.so"
%s
sys.modules["serializejson.rapidjson"] = m
import serializejson
""" % numero, tmp_path)
    derniere = r.stderr.strip().splitlines()[-1]
    assert derniere.startswith("ImportError: serializejson: "), r.stderr
    assert "/ailleurs/rapidjson.perime.so" in derniere
    assert "Reinstall" in derniere


@depot
def test_meme_numero_dans_les_sources():
    with open(os.path.join(RACINE, "rapidjson", "rapidjson.cpp"), encoding="utf-8") as f:
        c = re.findall(r"#define SJ_INTERFACE (\d+)", f.read())
    assert c == [str(serializejson._INTERFACE)]


@depot
@pytest.mark.parametrize("abi", ["312", "313", "314"])
def test_copie_identique_au_module_construit(abi):
    # la copie est ce que les applications importent, les tests chargent
    # l'autre : attrape aussi un numéro d'interface non augmenté
    copie, construit = _copie(abi)
    # filecmp : sur l'écart de deux bytes de 2 Mo, pytest ne rend pas la main
    assert filecmp.cmp(copie, construit, shallow=False), (
        "à remplacer par celle de rapidjson/ : " + copie)


def test_import_sans_conftest(tmp_path):
    if not ROUE:
        _copie(sysconfig.get_config_var("py_version_nodot"))
    r = _python("""
import serializejson
class A:
    def setX(self, v):
        self.x = v + 100
sys.modules["__main__"].A = A
a = A(); a.x = 3
s = serializejson.dumps(a)
assert serializejson.loads(s, authorized_classes=[A]).x == 103
assert serializejson.loads(s, authorized_classes=[A], setters=False).x == 3
print(serializejson.rapidjson.__file__)
""", tmp_path)
    assert r.returncode == 0, r.stderr[-1500:]
    if not ROUE:
        assert os.path.dirname(r.stdout.strip()) == os.path.join(RACINE, "serializejson")
