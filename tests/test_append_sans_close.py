"""DAT-15 : un append jamais fermé par close() est terminé à la destruction
de l'encodeur (crochet et index), ou à la sortie de l'interpréteur."""
import gc
import os
import subprocess
import sys

import pytest
import serializejson
from serializejson import indexation


@pytest.mark.parametrize("indent", ["\t", None])
@pytest.mark.parametrize("mode", ["fast_release", "blocking"])
def test_del_termine_l_append(tmp_path, indent, mode):
    p = str(tmp_path / "liste.json")
    e = serializejson.Encoder(p, indent=indent, disk_write_mode=mode)
    e.append(1)
    e.append({"a": 2})
    del e
    gc.collect()
    assert serializejson.load(p) == [1, {"a": 2}]
    serializejson.wait_writes()
    assert serializejson.load(p, path="root[1]") == {"a": 2}


def test_fp_de_l_appelant_reste_ouvert(tmp_path):
    p = str(tmp_path / "liste.json")
    fp = open(p, "wb+")
    e = serializejson.Encoder(fp)
    e.append(1)
    e.append(2)
    del e
    gc.collect()
    assert not fp.closed
    fp.close()
    assert serializejson.load(p) == [1, 2]


def test_sortie_sans_close(tmp_path):
    p = str(tmp_path / "liste.json")
    racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = ("import sys; sys.path[:0] = [%r, %r]; import conftest, "
            "serializejson; global e; e = serializejson.Encoder(%r, index='sidecar', index_threshold=1); "
            "e.append(1); e.append(list(range(30)))" % (
                os.path.join(racine, "tests"), racine, p))
    subprocess.run([sys.executable, "-c", code], check=True, cwd=racine)
    assert serializejson.load(p) == [1, list(range(30))]
    # l'index aussi est terminé, pas seulement le crochet
    assert "root[1]" in indexation.lit(p)["paths"]


def test_garde_amortie_des_parametres(monkeypatch):
    # FIL-4 : paramètres bâtis une fois PAR INSTANCE ; passer de l'une à
    # l'autre ne rebâtit rien, changer un attribut si
    vrai = serializejson.Encoder._update_serialize_parameters
    pousses = []

    def compte(self):
        pousses.append(self)
        return vrai(self)

    monkeypatch.setattr(serializejson.Encoder,
                        "_update_serialize_parameters", compte)
    a, b = serializejson.Encoder(), serializejson.Encoder()
    a.dumps([1])
    a.dumps([2])
    assert pousses == [a]
    b.dumps([3])
    assert pousses == [a, b]
    a.dumps([4])
    assert pousses == [a, b]
    a.indent = None
    a.dumps([5])
    assert pousses == [a, b, a]


def test_encodeur_appele_peut_mourir():
    import weakref
    e = serializejson.Encoder()
    e.dumps([1])
    r = weakref.ref(e)
    del e
    gc.collect()
    assert r() is None


def test_fp_ferme_par_l_appelant_n_ecrit_nulle_part(tmp_path):
    # le descripteur d'un fp fermé par l'appelant a pu être repris par un
    # autre fichier : la fin de la liste ne doit pas y atterrir
    p = str(tmp_path / "liste.json")
    q = str(tmp_path / "autre.txt")
    fp = open(p, "wb")
    e = serializejson.Encoder(fp)
    e.append(1)
    fd = fp.fileno()
    fp.close()
    autre = open(q, "wb")
    if autre.fileno() != fd:
        autre.close()
        pytest.skip("descripteur non repris")
    autre.write(b"HELLO")
    autre.flush()
    with pytest.warns(ResourceWarning):
        del e
        gc.collect()
    autre.close()
    with open(q, "rb") as f:
        assert f.read() == b"HELLO"


def test_close_en_echec_ne_range_pas_d_index(tmp_path):
    # append() qui échoue (descripteur fermé sous l'encodeur) : la destruction
    # ne doit ni réécrire ni ranger un index dans le document tronqué
    p = str(tmp_path / "liste.json")
    e = serializejson.Encoder(p, index_threshold=1)
    for i in range(3):
        e.append({"k%d" % j: list(range(20)) for j in range(20)})
    serializejson.wait_writes()
    with open(p, "rb") as f:
        avant = f.read()
    # descripteur rendu inutilisable en écriture SANS libérer son numéro :
    # os.close le laisserait reprendre par un autre fichier, que fp
    # refermerait plus tard (fp retenu par la trace de pytest.raises)
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, e.fp.fileno())
    os.close(nul)
    with pytest.raises(OSError):
        e.append(1)
        e.close()
    del e
    gc.collect()
    serializejson.wait_writes()
    with open(p, "rb") as f:
        assert f.read() == avant
    assert indexation.lit(p) is None
