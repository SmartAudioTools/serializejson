"""Fuzz minimal de loads, sans dépendance (CRA-9, W10 29/12/2026).

Hors collecte pytest (nom fuzz_*). Lancement, depuis la racine du dépôt :

    python tests/fuzz_loads.py --duree 10 --graine 0

Mute les documents de tests/fuzz_corpus/ (graine fixe) et les décode dans un
SOUS-PROCESSUS (-X faulthandler) : une exception Python est normale, un
plantage (code de retour négatif), une sortie anormale ou un blocage est une
trouvaille, sauvée avec sa graine, son entrée minimisée et la trace.
Variantes : loads brut, loads rehydrate + authorized_classes, load(path,
iterator=True) sur un fichier dont les octets sont remplacés en place (taille
gardée, index suivi) APRÈS la pose de son index, loads chiffré.
--genere-corpus réécrit le corpus de départ.
"""

import argparse
import base64
import json
import os
import random
import subprocess
import sys
import tempfile
import time

ICI = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(ICI, "fuzz_corpus")
VARIANTES = ("loads", "rehydrate", "iterator", "chiffre")
CLE = "fuzz"
# racine et éléments au-delà du seuil d'indexation (1024 octets) : index sidecar posé
OBJET_ITERATION = [{"n": i, "s": "x" * 1100, "l": list(range(20))} for i in range(6)]
AUTORISEES = ["fractions.Fraction", "collections.OrderedDict", "collections.Counter"]
JETONS = [b'{"$ref":"root"}', b'{"$ref":"root[0]"}', b'{"$ref":"exit[\'__call__\']"}', b'"__class__"',
          b'{"__class__":"type","__init__":"os.system"}', b'{"__class__":"fractions.Fraction","__init__":[1,0]}',
          b'1e999999', b'-0', b'9' * 400, b'"\\ud800"', b'"\xc1\x81"', b'[' * 2000, b'{"a":' * 500,
          b'{"__class__":"numpyB64","__init__":["AAAA","uint8",[1,2305843009213693952],"blosc2_diff"]}',
          b'{"__class__":"bytes","__new__":["8:AAAA","b64_blosc2"]}', b'["!!!!","b64"]', b'null', b'"', b'\\']


def _serializejson():
    sys.path.insert(0, ICI)
    import conftest  # noqa: F401  (module compilé chargé par chemin)
    import serializejson
    return serializejson


# --- enfant : décode un lot, annonce chaque cas avant de le lancer -------------------


def _decode(sj, variante, donnees, dossier):
    if variante == "loads":
        sj.loads(donnees)
    elif variante == "rehydrate":
        sj.loads(donnees, authorized_classes=AUTORISEES, rehydrate=True)
    elif variante == "chiffre":
        sj.loads(donnees, encryption_key=CLE)
    else:  # iterator : index posé par un dump valide, puis octets remplacés EN PLACE
        # (taille gardée : l'index n'est suivi que si la taille n'a pas changé) ;
        # donnees = triplets (position sur 2 octets, octet neuf)
        chemin = os.path.join(dossier, "it.json")
        sj.dump(OBJET_ITERATION, chemin)
        sj._attend_ecritures()
        with open(chemin, "rb") as f:
            doc = bytearray(f.read())
        for i in range(0, len(donnees) - 2, 3):
            doc[int.from_bytes(donnees[i:i + 2], "little") % len(doc)] = donnees[i + 2]
        with open(chemin, "wb") as f:
            f.write(doc)
        for _ in sj.load(chemin, iterator=True):
            pass


def enfant(lot):
    sj = _serializejson()
    with open(lot) as f:
        cas = [json.loads(ligne) for ligne in f]
    dossier = tempfile.mkdtemp(prefix="fuzz_enfant_")
    for i, (variante, d) in enumerate(cas):
        print(i, flush=True)
        try:
            _decode(sj, variante, base64.b64decode(d), dossier)
        except Exception:
            pass


# --- parent : mutations, lots, minimisation bornée -----------------------------------


def muter(rng, doc):
    d = bytearray(doc)
    for _ in range(rng.randint(1, 4)):
        geste = rng.randrange(6)
        p = rng.randrange(len(d) + 1)
        if geste == 0 and d:
            del d[p:]
        elif geste == 1 and d:
            d[min(p, len(d) - 1)] = rng.randrange(256)
        elif geste == 2:
            d[p:p] = rng.choice(JETONS)
        elif geste == 3 and d:
            q = rng.randrange(len(d) + 1)
            d[p:p] = d[min(p, q):max(p, q)]
        elif geste == 4 and d:
            del d[p:p + rng.randint(1, 16)]
        else:
            d[p:p] = str(rng.choice([2 ** 64, -2 ** 63 - 1, 10 ** 30, 1.7e308, 5e-324])).encode()
    return bytes(d)


def lance(cas, python, delai):
    with tempfile.NamedTemporaryFile("w", suffix=".lot", delete=False) as f:
        for variante, donnees in cas:
            f.write(json.dumps([variante, base64.b64encode(donnees).decode()]) + "\n")
    try:
        r = subprocess.run([python, "-X", "faulthandler", os.path.abspath(__file__), "--enfant", f.name],
                           capture_output=True, text=True, timeout=delai)
        rc, sortie, erreur = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        rc, sortie, erreur = "blocage", (e.stdout or b"").decode(), (e.stderr or b"").decode()
    finally:
        os.unlink(f.name)
    if rc == 0:
        return None
    lignes = sortie.split()
    return (int(lignes[-1]) if lignes else 0), rc, erreur


def minimise(variante, donnees, python, delai, iterations=40):
    for _ in range(iterations):
        for essai in (donnees[:len(donnees) // 2], donnees[len(donnees) // 2:]):
            if essai and lance([(variante, essai)], python, delai):
                donnees = essai
                break
        else:
            return donnees
    return donnees


def genere_corpus():
    sj = _serializejson()
    from collections import Counter, OrderedDict
    from fractions import Fraction
    commun = [1, 2]
    docs = {
        "scalaires": [None, True, 1, -2 ** 70, 1.5, "é\n\"", [], {}],
        "refs": {"a": commun, "b": commun, "c": [commun, {"d": commun}]},
        "classes": [Fraction(1, 3), OrderedDict(a=1), Counter("abca")],
        "bytes": [bytes(range(200)), bytearray(b"xy" * 50), frozenset({bytes(range(100))})],
        "profond": {"a": {"b": {"c": {"d": [1, {"e": [2, 3]}]}}}},
    }
    try:
        import numpy
        docs["numpy"] = [numpy.arange(300, dtype="int32"), numpy.zeros((3, 4), "float64")]
    except ImportError:
        pass
    os.makedirs(CORPUS, exist_ok=True)
    for nom, objet in docs.items():
        with open(os.path.join(CORPUS, nom + ".json"), "wb") as f:
            f.write(sj.dumpb(objet))
    with open(os.path.join(CORPUS, "chiffre.json"), "wb") as f:
        f.write(sj.dumpb({"secret": [1, 2, 3]}, encryption_key=CLE))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--duree", type=float, default=10.0)
    a.add_argument("--graine", type=int, default=0)
    a.add_argument("--lot", type=int, default=200)
    a.add_argument("--python", default=sys.executable)
    a.add_argument("--sortie", default=os.path.join(tempfile.gettempdir(), "fuzz_loads"))
    a.add_argument("--enfant")
    a.add_argument("--genere-corpus", action="store_true")
    args = a.parse_args()
    if args.enfant:
        return enfant(args.enfant)
    if args.genere_corpus:
        return genere_corpus()
    docs = []
    for nom in sorted(os.listdir(CORPUS)):
        with open(os.path.join(CORPUS, nom), "rb") as f:
            docs.append((nom, f.read()))
    rng = random.Random(args.graine)
    fin, total, trouvailles, n_lot = time.monotonic() + args.duree, 0, 0, 0
    while time.monotonic() < fin or n_lot == 0:
        cas = []
        for i in range(args.lot):
            # chaque variante au moins une fois par lot, documents chiffrés pour « chiffre »
            variante = VARIANTES[i % len(VARIANTES)]
            if variante == "iterator":
                cas.append((variante, bytes(rng.randrange(256) for _ in range(3 * rng.randint(1, 8)))))
                continue
            nom, doc = rng.choice([x for x in docs if (x[0] == "chiffre.json") == (variante == "chiffre")])
            cas.append((variante, muter(rng, doc)))
        resultat = lance(cas, args.python, delai=120)
        total += len(cas)
        if resultat:
            i, rc, trace = resultat
            variante, donnees = cas[i]
            if not lance([cas[i]], args.python, delai=30):
                print("lot %d : rc %s non reproduit seul (état du processus)" % (n_lot, rc))
            else:
                donnees = minimise(variante, donnees, args.python, 30)
            os.makedirs(args.sortie, exist_ok=True)
            base = os.path.join(args.sortie, "graine%d_lot%d_cas%d" % (args.graine, n_lot, i))
            with open(base + ".bin", "wb") as f:
                f.write(donnees)
            with open(base + ".txt", "w") as f:
                f.write("graine %d lot %d cas %d variante %s rc %s\n%s" % (args.graine, n_lot, i, variante, rc, trace))
            print("TROUVAILLE rc %s variante %s -> %s.bin" % (rc, variante, base))
            trouvailles += 1
        n_lot += 1
    print("%d cas, %d lots, %d trouvaille(s), graine %d" % (total, n_lot, trouvailles, args.graine))
    return 1 if trouvailles else 0


if __name__ == "__main__":
    sys.exit(main())
