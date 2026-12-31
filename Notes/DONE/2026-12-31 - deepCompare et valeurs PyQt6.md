# API-29, API-30, API-31 — deepCompare fiable, valeurs PyQt6 écrites

Demandes du Superviseur serializejson (31/12/2026), en complément du brief W13.

## API-29 et API-30 — `deepCompare` (`_smartframework/tools/objects.py`)

Seul `tests/test_serialize_vs_pickle.py` s'en sert. Elle jugeait égaux : des listes de longueurs
différentes (`zip`), un tableau contenant nan et un autre sans, deux `Counter` de contenus
différents, deux sous-classes de `date` différentes. Elle levait sur un tableau de chaînes ou
d'objets et sur un cycle, et jugeait différents deux objets à slots égaux tenant des objets sans `__eq__`.

- Une seule fonction interne rend `None` ou le premier couple différent ; signature et triplet de
  `return_reason=True` gardés.
- Contenu tenu en C : comparé par le `__reduce__` écrit en C (arguments d'une exception ou d'un
  `partial`, `maxlen` d'un `deque`, fabrique d'un `defaultdict`), sinon par le `==` du premier type C
  de la classe. Un `__eq__` ou `__reduce__` écrit en python est ignoré : c'est l'état qui est comparé.
  **Écarté** : un cas par type, que la relecture a montré sans fin.
- Dict, list, tableau et ensemble dérivés : contenu ET attributs. Le type des clés et des éléments
  d'ensemble compte (1 et True).
- L'ordre des clés compte pour un dict, pas pour les attributs d'un objet (le json les trie).
- Cycles : un couple déjà rencontré n'est pas repris.
- API-30 : les signaux que PySide6 met en cache dans `__dict__` sont ignorés (repris de
  SmartFramework, `_signal_types` et `_state_dict`).
- **Limite** : l'état C++ d'un QObject n'est pas vu (deux boutons de textes différents sont égaux) ;
  un type C sans `==` ni `__reduce__` en C non plus (`random.Random`) ; au-delà d'environ mille
  niveaux d'imbrication, `RecursionError`.

**Ce que la suite cachait** : un écart entre l'objet relu par pickle et celui relu par serializejson
était seulement IMPRIMÉ. Avant la correction, 80 écarts s'imprimaient, test vert. Avec l'ordre des
attributs ignoré, il n'en reste aucun : aucun défaut de serializejson n'est révélé. L'écart est
désormais une erreur pour les sérialiseurs `serializejson*`.

## API-31 — PyQt6 (`tools.tuple_from_reduce`)

`QPoint.__reduce__()` rend `sip._unpickle_type`, dont `__module__` vaut `None` : `dumps` levait.
La classe est écrite elle-même : `{"__class__": "PyQt6.QtCore.QPoint", "__init__": [1, 2]}`.

- **Écarté** : écrire `PyQt6.sip._unpickle_type`. L'autoriser aurait autorisé toute classe sip.
- Aucune autorisation ajoutée : `authorized_classes` doit nommer la classe.
- PyQt5 avait le même défaut et suit la même voie (essai manuel, pas de test : PyQt5 et PyQt6 dans
  un même processus de test).
- Inchangé : une fonction de reconstruction qui a un module.

## Vérifications

- `tests/test_deepcompare.py` (60), `tests/test_pyqt6_sip.py` (10). Rouge sans, sur le lot
  précédent : 36 échecs sur 60 pour le premier, 10 sur 10 pour le second.
- Relecture : dix familles de couples mal jugés dans la première version de `deepCompare`, corrigées et
  testées, sauf les limites ci-dessus. Rien trouvé sur API-30 et API-31.
- Relectures : dix familles de couples mal jugés corrigées après la première ; la seconde en a trouvé deux autres, corrigées (`ValueError` des pointeurs ctypes, `name` d'une `AttributeError`), et rien sur API-30 ni API-31.
- Commités avec DAT-44, DAT-45 et API-28 : mêmes suites complètes, voir `2026-12-31 - Renvois vers un etat consomme.md`.
