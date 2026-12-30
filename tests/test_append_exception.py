# DAT-21 : une exception au milieu d'un maillon ne doit pas laisser un document
# illisible que les appends suivants continuent sans rien dire
import io
import os

import pytest

import serializejson


class Boum:
    def __reduce__(self):
        raise RuntimeError("boum")



def _lit(p):
    serializejson.wait_writes()
    return serializejson.load(p)


GROS = "é\n\"" * 300000  # part au fil d'écriture, échappé par lui


@pytest.mark.parametrize("ouvre", ["chemin", "w+b", "wb", "BytesIO"])
@pytest.mark.parametrize("gros", [False, True])
@pytest.mark.parametrize("indent", ["\t", None])
@pytest.mark.parametrize("avant", [0, 1, 3])
def test_maillon_rate(tmp_path, ouvre, gros, indent, avant):
    p = str(tmp_path / "a.json")
    e = serializejson.Encoder(indent=indent)
    cible = (p if ouvre == "chemin" else io.BytesIO() if ouvre == "BytesIO"
             else open(p, ouvre))

    def lu():
        if ouvre == "BytesIO":
            return serializejson.loads(cible.getvalue())
        return _lit(p)
    d = {}
    attendu = []
    for i in range(avant):
        e.append([d, d, i, "a,]\n"], cible)
        attendu.append([{}, {}, i, "a,]\n"])
    with pytest.raises(RuntimeError, match="boum"):
        e.append([d, GROS if gros else 1, bytes(range(256)) * 999, Boum()],
                 cible)
    assert lu() == attendu
    if ouvre == "wb":
        if avant:  # le flux ne se relit pas : refus, liste intacte
            with pytest.raises(io.UnsupportedOperation):
                e.append(1, cible)
            assert lu() == attendu
        return
    for i in range(2):
        e.append([d, d], cible)
        attendu.append([{}, {}])
    if ouvre != "BytesIO":
        e.close()
    relu = lu()
    assert relu == attendu
    assert relu[-1][0] is relu[-1][1]
    if ouvre == "chemin":
        # mise en forme inchangée
        f = serializejson.Encoder(indent=indent)
        q = str(tmp_path / "b.json")
        for x in attendu:
            f.append([d, d] + x[2:], q)
        f.close()
        serializejson.wait_writes()
        assert open(p, "rb").read() == open(q, "rb").read()


@pytest.mark.parametrize("contenu", ["[]", "[0]", "[\n\t0,\n\t{\"a\": [1]}\n]"])
@pytest.mark.parametrize("rang", [0, 2])
def test_fichier_deja_rempli(tmp_path, contenu, rang):
    # rang du maillon inconnu : la coupe se retrouve sans lui
    p = str(tmp_path / "a.json")
    with open(p, "w") as fp:
        fp.write(contenu)
    attendu = serializejson.loads(contenu)
    e = serializejson.Encoder()
    for i in range(rang):
        e.append(i, p)
        attendu.append(i)
    d = {}
    for _ in range(2):
        with pytest.raises(RuntimeError, match="boum"):
            e.append([d, d, Boum()], p)
        assert _lit(p) == attendu
    e.append([d, d], p)
    e.close()
    relu = _lit(p)
    assert relu == attendu + [[{}, {}]] and relu[-1][0] is relu[-1][1]


@pytest.mark.parametrize("index", ["sidecar", "comment"])
def test_index_apres_un_maillon_rate(tmp_path, index):
    p = str(tmp_path / "a.json")
    e = serializejson.Encoder(index=index, index_threshold=1)
    e.append({"a": [1, 2]}, p)
    with pytest.raises(RuntimeError, match="boum"):
        e.append({"faux": [1, 2], "b": Boum()}, p)
    e.append({"b": [3, 4]}, p)
    e.close()
    serializejson.wait_writes()
    assert serializejson.load(p) == [{"a": [1, 2]}, {"b": [3, 4]}]
    assert serializejson.load(p, path="root[1]['b']") == [3, 4]
    assert serializejson.load(p, path="root[0]['a'][1]") == 2


def test_flux_sans_position():
    # un tube ne se repositionne pas : refusé dès l'ouverture, rien d'écrit
    r, w = os.pipe()
    e = serializejson.Encoder()
    with open(w, "wb") as fp:
        with pytest.raises(OSError):
            e.append([Boum()], fp)
    with open(r, "rb") as fp:
        assert fp.read() == b""


def test_reparation_impossible(tmp_path, monkeypatch):
    # plus moyen de couper : l'encodeur refuse la suite, même refermé, jusqu'à
    # ce que le fichier reparte de zéro ; un autre fichier reste permis
    p, q = str(tmp_path / "a.json"), str(tmp_path / "b.json")
    e = serializejson.Encoder(p)
    e.append(0)

    def plein(self, *a):
        raise OSError("plein")
    with monkeypatch.context() as m:
        m.setattr(serializejson.Encoder, "_append_fin", plein)
        with pytest.raises(RuntimeError, match="boum"):
            e.append([[], Boum()])
    for _ in range(2):
        with pytest.raises(ValueError, match="incomplete"):
            e.append(1)
        with pytest.raises(ValueError, match="incomplete"):
            e.append(1, "".join(list(p)))
        e.close()
    e.append(1, q)
    e.close()
    assert _lit(q) == [1]
    with pytest.raises(ValueError, match="incomplete"):
        e.append(1)
    e.clear()
    e.append(2)
    e.close()
    assert _lit(p) == [2]


def _casse(e, p, m):
    # maillon raté dont la coupe échoue aussi
    def plein(self, *a):
        raise OSError("plein")
    with m.context() as c:
        c.setattr(serializejson.Encoder, "_append_fin", plein)
        with pytest.raises(RuntimeError, match="boum"):
            e.append([[], Boum()], p)


def test_refus_tenu_par_fichier(tmp_path, monkeypatch):
    a, b, c = (str(tmp_path / n) for n in ("a.json", "b.json", "c.json"))
    e = serializejson.Encoder(c)
    for p in (a, b):
        e.append(0, p)
        _casse(e, p, monkeypatch)
    os.symlink(a, str(tmp_path / "lien"))
    # ni un second fichier rompu, ni un dump ou un clear ailleurs ne l'oublient
    e.dump(1, c)
    e.clear(close=True)
    for p in (a, b, str(tmp_path / "." / "a.json").replace("a.json", "./a.json"),
              str(tmp_path / "lien")):
        with pytest.raises(ValueError, match="incomplete"):
            e.append(1, p)
    # réécrit par dump, ou supprimé : ce n'est plus le même contenu
    e.dump([0], a)
    e.append(1, a)
    os.unlink(b)
    e.append(2, b)
    e.close()
    assert _lit(a) == [0, 1] and _lit(b) == [2]


@pytest.mark.parametrize("ferme", [False, True])
@pytest.mark.parametrize("mode", ["blocking", "fast_release"])
def test_disque_plein_a_la_fermeture(tmp_path, ferme, mode):
    # l'écriture échoue après le maillon, et la coupure tombe sur un « ] »
    resource = pytest.importorskip("resource")
    p = str(tmp_path / "a.json")
    e = serializejson.Encoder(indent=None, disk_write_mode=mode)
    e.append("a", p)
    e.close()
    serializejson.wait_writes()
    limites = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (3002, limites[1]))
    try:
        with pytest.raises(OSError):
            e.append([[] for _ in range(5000)], p, close=ferme)
            e.close()
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limites)
    with pytest.raises(ValueError, match="incomplete"):
        e.append("z", p)
    e.dump([], p)
    e.append("z", p)
    e.close()
    assert _lit(p) == ["z"]


@pytest.mark.parametrize("indent", ["\t", None])
def test_references_apres_retour_a_un_flux(indent):
    # flux sans descripteur : rang recompté au retour
    d = {}
    s, t = io.BytesIO(), io.BytesIO()
    e = serializejson.Encoder(indent=indent)
    e.append(0, s)
    e.append(0, t)
    e.append([d, d], s)
    e.append({"x": d, "y": d}, s)
    lu = serializejson.loads(s.getvalue())
    assert lu == [0, [{}, {}], {"x": {}, "y": {}}]
    assert lu[1][0] is lu[1][1] and lu[2]["x"] is lu[2]["y"]


class _Flux:
    # flux réduit à l'essentiel : ni readable, ni hachable
    def __init__(self, octets=b""):
        self._f = io.BytesIO(octets)
        self.panne = 0

    def __eq__(self, autre):
        return self is autre

    def __getattr__(self, nom):
        if nom in ("write", "read", "seek", "tell", "flush", "close"):
            return getattr(self._f, nom)
        raise AttributeError(nom)

    def truncate(self, *a):
        if self.panne:
            # l'ouverture passe, pas la réparation
            self.panne -= 1
            if not self.panne:
                raise OSError("plein")
        return self._f.truncate(*a)


def test_flux_sans_readable():
    f = _Flux(b"[1,2]")
    e = serializejson.Encoder()
    e.append(3, f)
    assert serializejson.loads(f._f.getvalue()) == [1, 2, 3]


def test_flux_rompu():
    f, sain = _Flux(), _Flux()
    e = serializejson.Encoder(chunk_size=16)
    e.append(0, f)
    f.panne = 2
    with pytest.raises(RuntimeError, match="boum"):
        e.append([[1], [], [], [], [], [], [], Boum()], f)
    assert not f.panne
    with pytest.raises(ValueError, match="incomplete"):
        e.append(1, f)
    # écrit derrière les débris : toujours pas une liste
    e.dump([3], f, close=False)
    with pytest.raises(ValueError, match="incomplete"):
        e.append(1, f)
    # un autre flux n'est pas concerné
    e.append(1, sain)
    assert serializejson.loads(sain._f.getvalue()) == [1]
    # vidé par l'appelant
    f.seek(0)
    f.truncate()
    e.append(2, f)
    assert serializejson.loads(f._f.getvalue()) == [2]


@pytest.mark.parametrize("suite, attendu", [
    ("supprime", ["z"]), ("remplace", [5, "z"]), ("sur place", [5, "z"]),
    ("bom", [5, "z"]),
    ("vide", ["z"]), ("clear", ["z"]), ("dump", [5, "z"]),
    ("dump rate", None)])
def test_fichier_rompu_puis_reecrit(tmp_path, monkeypatch, suite, attendu):
    # même encodeur, même objet chemin : son ancien descripteur ne sert plus
    p = str(tmp_path / "a.json")
    e = serializejson.Encoder(p, indent=None)
    e.append("a")
    _casse(e, p, monkeypatch)
    if suite == "supprime":
        os.unlink(p)
    elif suite == "remplace":
        serializejson.dump([5], p)
    elif suite in ("sur place", "bom", "vide"):
        with open(p, "wb") as f:
            f.write({"sur place": b"[5]", "bom": b"\xef\xbb\xbf[5]",
                     "vide": b""}[suite])
    elif suite == "clear":
        e.clear()
    elif suite == "dump":
        e.dump([5], p)
    else:
        with pytest.raises(RuntimeError, match="boum"):
            e.dump(Boum(), p)
        with pytest.raises(ValueError, match="incomplete"):
            e.append("z")
        return
    e.append("z")
    e.close()
    assert _lit(p) == attendu


def test_avertissement_nomme_le_fichier(tmp_path, monkeypatch):
    p = str(tmp_path / "a.json")
    e = serializejson.Encoder()
    e.append(0, p)
    ferme = serializejson.Encoder._append_ferme

    def plein(self):
        ferme(self)
        raise OSError("plein")
    with monkeypatch.context() as c:
        c.setattr(serializejson.Encoder, "_append_ferme", plein,
                  raising=False)
        with pytest.warns(ResourceWarning, match="a.json"):
            e._termine_append()


@pytest.mark.parametrize("indent", ["\t", None])
def test_crochet_fermant_rate(indent):
    # flux sans descripteur : le « ] » s'écrit à part, après le maillon. Son
    # échec laissait la liste ouverte, et l'append suivant s'y emboîtait
    class Flux(io.BytesIO):
        rate = False

        def write(self, octets):
            if self.rate and bytes(octets).strip() == b"]":
                self.rate = False
                raise OSError(28, "plein")
            return super().write(octets)

    f = Flux()
    e = serializejson.Encoder(indent=indent)
    e.append([1], f)
    f.rate = True
    with pytest.raises(OSError):
        e.append([2], f)
    assert not f.rate
    assert serializejson.loads(f.getvalue()) == [[1]]
    e.append([3], f)
    assert serializejson.loads(f.getvalue()) == [[1], [3]]


class Rappel:
    def __init__(self, geste):
        self.geste = geste

    def __reduce__(self):
        self.geste()
        return complex, (1.0, 2.0)


@pytest.mark.parametrize("flux", [False, True])
@pytest.mark.parametrize("indent", ["\t", None])
@pytest.mark.parametrize("geste", [
    "append", "append ailleurs", "dump", "dump ailleurs", "close", "clear"])
def test_encodeur_rappele_pendant_un_maillon(tmp_path, geste, indent, flux):
    # DAT-23 : l'encodeur occupé, rappelé par l'objet qu'il ajoute. Les
    # maillons se mêlaient ; close() détruisait l'écrivain sous lui (plantage)
    p = str(tmp_path / "a.json")
    cible = io.BytesIO() if flux else p
    e = serializejson.Encoder(indent=indent)
    autre = str(tmp_path / "b.json")
    gestes = {
        "append": lambda: e.append([9], cible),
        "append ailleurs": lambda: e.append([9], autre),
        "dump": lambda: e.dump([9], cible),
        "dump ailleurs": lambda: e.dump([9], autre),
        "close": e.close,
        "clear": e.clear,
    }
    e.append([1], cible)
    with pytest.raises(RuntimeError, match="still writing an element"):
        e.append([5, Rappel(gestes[geste]), 6], cible)
    e.append([2], cible)
    if flux:
        relu = serializejson.loads(cible.getvalue())
    else:
        e.close()
        relu = _lit(p)
    assert relu == [[1], [2]]
    assert not os.path.exists(autre)


def test_dumps_pendant_un_maillon(tmp_path):
    # rien d'écrit dans la liste : reste permis
    p = str(tmp_path / "a.json")
    e = serializejson.Encoder()
    e.append([5, Rappel(lambda: e.dumps([9])), 6], p)
    e.append([2], p)
    e.close()
    assert _lit(p) == [[5, 1 + 2j, 6], [2]]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="pas de fork")
def test_fork_pendant_un_maillon_d_un_autre_fil(tmp_path):
    # l'append en cours ne finira jamais dans l'enfant : l'encodeur n'y doit
    # pas rester « occupé »
    import threading
    entre, sors = threading.Event(), threading.Event()
    e = serializejson.Encoder()
    p, autre = str(tmp_path / "a.json"), str(tmp_path / "b.json")

    def geste():
        entre.set()
        sors.wait(20)

    fil = threading.Thread(target=lambda: e.append([Rappel(geste)], p))
    fil.start()
    assert entre.wait(20)
    pid = os.fork()
    if pid == 0:
        try:
            e.append([9], autre)
            e.close()
            serializejson.wait_writes()
            os._exit(0)
        except BaseException:
            os._exit(7)
    try:
        assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
    finally:
        sors.set()
        fil.join()
    e.close()
    assert _lit(p) == [[1 + 2j]]
    assert _lit(autre) == [[9]]
