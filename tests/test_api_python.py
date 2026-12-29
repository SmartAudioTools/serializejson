"""API python : appels publics qui levaient ou ignoraient un argument (API-1..5)."""
import io
import json
import os
import subprocess
import sys
import types

import pytest

import serializejson


class _Slots:
    __slots__ = ("x", "y")

    def __init__(self):
        self.x = 1
        self.y = 2


class _Attributs:
    def __init__(self):
        self.a = 1
        self.b = 2


# API-1 ---------------------------------------------------------------------

def test_loads_iterator_lit_le_json():
    assert list(serializejson.loads("[1, 2, 3]", iterator=True)) == [1, 2, 3]
    assert list(serializejson.loads(b'[{"a": 1}]', iterator=True)) == [{"a": 1}]


def test_loads_iterator_racine_simple():
    # comme l'itération d'un fichier : une racine qui n'est pas une liste
    # est rendue comme seul élément
    assert list(serializejson.loads('{"a": 1}', iterator=True)) == [{"a": 1}]


def test_iterator_refuse_obj(tmp_path):
    p = str(tmp_path / "l.json")
    serializejson.dump([1, 2], p)
    serializejson._attend_ecritures()
    with pytest.raises(ValueError):
        serializejson.load(p, obj=[], iterator=True)
    with pytest.raises(ValueError):
        serializejson.loads("[1]", obj=[], iterator=True)


# API-2 ---------------------------------------------------------------------

@pytest.mark.parametrize("racine", [{"a": {"b": 1}}, [1, 2], 3])
def test_add_jsonpath_racine_sans_attributs(tmp_path, racine):
    p = str(tmp_path / "r.json")
    serializejson.dump(racine, p)
    serializejson._attend_ecritures()
    assert serializejson.load(p, add_jsonpath=True) == racine
    assert serializejson.Decoder(p, add_jsonpath=True).load() == racine


def test_add_jsonpath_objet_garde_son_chemin(tmp_path):
    p = str(tmp_path / "o.json")
    serializejson.dump(_Attributs(), p)
    serializejson._attend_ecritures()
    o = serializejson.load(p, add_jsonpath=True,
                           authorized_classes=[_Attributs])
    assert o._jsonpath == p


# API-3 ---------------------------------------------------------------------

def test_recognized_classes_slots():
    d = serializejson.Decoder(recognized_classes=[_Slots])
    o = d.loads('{"x": 5, "y": 6}')
    assert isinstance(o, _Slots) and (o.x, o.y) == (5, 6)


def test_recognized_classes_par_nom():
    nom = __name__ + "._Attributs"
    d = serializejson.Decoder(recognized_classes=[nom],
                              authorized_classes=[nom])
    o = d.loads('{"a": 5, "b": 6}')
    assert isinstance(o, _Attributs) and (o.a, o.b) == (5, 6)


# API-4 ---------------------------------------------------------------------

def test_clear_sans_fichier_leve_valueerror():
    with pytest.raises(ValueError):
        serializejson.Encoder().clear()


def test_clear_fichier_neuf_puis_append(tmp_path):
    p = str(tmp_path / "c.json")
    e = serializejson.Encoder(p)
    e.clear()
    e.append(1)
    e.append(2)
    e.clear()
    e.append(3)
    e.close()
    serializejson._attend_ecritures()
    assert serializejson.load(p) == [3]


def test_clear_ferme_l_ancien_fp(tmp_path):
    p = str(tmp_path / "c.json")
    e = serializejson.Encoder(p)
    e.append(1)
    ancien = e.fp
    e.clear()
    assert ancien.closed and e.fp is not ancien
    e.clear(close=True)
    serializejson._attend_ecritures()
    assert os.path.getsize(p) == 0


def test_clear_fichier_ouvert_par_l_appelant():
    fp = io.BytesIO(b"[1,2]")
    fp.seek(5)
    e = serializejson.Encoder(fp)
    e.clear()
    assert fp.getvalue() == b"" and fp.tell() == 0 and not fp.closed


# API-5 ---------------------------------------------------------------------

def test_dumps_module():
    m = types.ModuleType("module_de_test")
    m.valeur = 3
    with pytest.raises(TypeError, match="module_de_test"):
        serializejson.dumps(m)
    with pytest.raises(TypeError, match="'json'"):
        serializejson.dumps({"m": json})


# API-6 ---------------------------------------------------------------------

def test_gabarit_module_name_jamais_importe(tmp_path):
    (tmp_path / "module_name.py").write_text("raise SystemExit('importé')\n")
    code = ("import sys; sys.path.insert(0, %r); sys.path.insert(0, %r);"
            " import conftest, serializejson; print('ok')"
            % (str(tmp_path), os.path.dirname(os.path.abspath(__file__))))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, cwd=os.path.dirname(os.path.dirname(
                           os.path.abspath(__file__))))
    assert r.stdout.strip() == "ok", r.stderr[-500:]


# DAT-10 --------------------------------------------------------------------

def test_cles_converties_et_triees():
    rj = serializejson.rapidjson
    mode = rj.MM_COERCE_KEYS_TO_STRINGS | rj.MM_SORT_KEYS
    assert rj.dumps({2: 1, 3: 2, 4: 3, "x": 5}, mapping_mode=mode) == \
        '{"2":1,"3":2,"4":3,"x":5}'
    grands = {10 ** 30 + i: i for i in range(50)}
    assert json.loads(rj.dumps(grands, mapping_mode=mode)) == \
        {str(k): v for k, v in grands.items()}


@pytest.mark.parametrize("texte", ["[1,2,3]", "[[1,2],[3,4]]", '[1.5,"a"]'])
def test_api1_loads_iterateur_numpy_comme_un_fichier(tmp_path, texte):
    # racine liste convertie en tableau par numpy_array_from_list : loads
    # itère comme load sur un fichier (relecteur W8) [API-1]
    p = tmp_path / "x.json"
    p.write_text(texte)
    a = list(serializejson.loads(texte, iterator=True, numpy_array_from_list=True))
    b = list(serializejson.load(str(p), iterator=True, numpy_array_from_list=True))
    assert repr(a) == repr(b)


@pytest.mark.parametrize("nom", ["getters", "setters", "properties"])
def test_api9_getters_setters_properties_en_dict(nom):
    # un dict {classe: réglage} levait TypeError [API-9]
    from serializejson import tools

    class Classe:
        pass

    rendu = getattr(tools, "_get_" + nom)({Classe: True})
    assert rendu[Classe] is True


def test_api9_setstate_avec_order():
    # state.popitem(attribut) levait TypeError [API-9]
    from serializejson import tools

    class Classe:
        pass

    obj = Classe()
    tools.setstate(obj, {"x": 5, "y": 6}, order=["y", "x"])
    assert list(obj.__dict__.items()) == [("y", 6), ("x", 5)]


def test_api9_chemin_invalide_nomme_le_chemin():
    # le message gardait « %s » non substitué [API-9]
    from serializejson import tools

    with pytest.raises(Exception, match=r"a\[1x\] is not a valid path"):
        tools.from_name("a[1x]", a=[1])


@pytest.mark.parametrize("order", [None, ["a", "b"], ["b", "a"]])
def test_api9_setter_multi_attributs_appele_une_fois(order):
    # un setter de groupe était rappelé pour chaque membre, et sous order
    # levait KeyError sur le membre déjà dépilé (relecteur W8) [API-9]
    from serializejson import tools

    class Classe:
        appels = []

        def set_ab(self, a, b):
            self.appels.append((a, b))

    obj = Classe()
    tools.setstate(obj, {"a": 1, "b": 2}, setters={("a", "b"): "set_ab"}, order=order)
    assert Classe.appels == [(1, 2)]
