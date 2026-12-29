# Audit complet du dépôt serializejson — 27/12/2026

Demande de Baptiste (27/12/2026, 22 h 04) : « fait un audit complet du dépot
/DATA/Python/serializejson ». Audit en LECTURE SEULE, branche master, tip adcdedf.
Aucun fichier de code, de test ni de configuration n'a été modifié.

Niveaux de preuve :
- **W1** : exécuté par moi (contre-épreuve `serializejson_essais/audit/verif_bloquants.py`,
  SmartPython 3.13.14, `.so` du dépôt épinglé par `tests/conftest.py`, journal
  `verif_bloquants.log`) ;
- **R** : reproduit par un sous-agent (Python système 3.14, `.so` du dépôt, module `apply`
  remplacé par un bouchon) ;
- **L** : lu seulement. « probable » ou « à vérifier » : à confirmer avant correctif.

Les numéros de ligne sont ceux du tip adcdedf.

## 0. Synthèse

### Les dix constats majeurs, classés

1. **[bloquant, W1] Exécution de code arbitraire depuis un json, `authorized_classes` par
   défaut.** `serializejson/__init__.py:3199-3205` (`_inst_from_dict`) : un `__class__` qui
   n'est pas une chaîne part vers `instance(**inst)` sans aucune garde. L'enveloppe `type`
   le fabrique.
   - `{"__class__":{"__class__":"type","__init__":"fractions.Fraction"},"__init__":[1,3]}`
     rend `Fraction(1, 3)`, alors que la forme directe lève bien TypeError « not in
     authorized_classes ».
   - Avec `subprocess.Popen` et `[["touch","X"]]`, le fichier est créé (R).
   - C'est vrai avec rehydrate actif et inactif. La voie C (EndObject ~4160-4200, valeur de
     classe non chaîne) n'arrête rien non plus, et `_materialize` (l.3113) a la même branche.
   - → N'accepter un `__class__` non-str que s'il sort du décodeur lui-même, et repasser
     toute classe par la garde.
2. **[bloquant, W1] `$ref` appelle et traverse n'importe quoi.** `tools.py:1587-1598`
   (`_getitem`), 1344 (`from_name`), 1600-1648 (`_getattr`), et `rapidjson.cpp:1578-1700`
   (`sj_resolve_ref_path`).
   - `{"a":1,"b":{"$ref":"exit['__call__']"}}` lève SystemExit (W1). Le pas `['…']`
     appelle (`tools.py:1596-1597`, `valeur() if callable(valeur)`) : `breakpoint`,
     `globals`, `exit`, `help`, `input`, `vars` suffixés de `['__call__']` sont APPELÉS.
     Nus, ils ne le sont pas : l'objet builtin est rendu tel quel (vérif. Superviseur).
   - `root['a']['clear']` est appelé (la liste est vidée) ; `root.a.clear` ne l'est pas.
   - `root.__class__.__base__.__subclasses__` rend la méthode sans l'appeler (W1).
   - Le premier pas d'un chemin retombe sur `__builtins__`. Les dunders ne sont pas filtrés,
     les properties sont exécutées, et un `except:` nu (tools.py:1637) enchaîne sur
     `get<x>()`.
   - → Un `$ref` ne doit désigner qu'un objet déjà décodé du document : pas d'appel, pas de
     dunder, pas de builtins.
3. **[bloquant, W1] `"type"` est autorisé par défaut** (`__init__.py:288`, `tools.py`
   1229-1244 et 698-713).
   - `{"__class__":"type","__init__":"os.system"}` rend `os.system` (W1).
   - Tout module nommé est importé, avec ses effets de bord (R).
   - Ce point, combiné au n° 1, donne l'exécution de code.
   - README.rst:44 et la docstring promettent « safely load untrusted sources » : c'est faux
     aujourd'hui.
   - → Retirer `type` des autorisations par défaut, ou restreindre sa valeur aux classes
     elles-mêmes autorisées.
4. **[bloquant, W1] Corruption silencieuse d'un tableau numpy modifié après `dump(path)`.**
   - Le greffon numpy (`plugins/serializejson_numpy.py` ~260-330, `ascontiguousarray` rend le
     tableau de l'utilisateur) et `fdwritestream.h:217-222` (CompresseDiffere, zéro copie)
     font compresser le tableau par le fil APRÈS le retour de dump.
   - `a=arange(4e6); dump(a,p); a[:]=7` : le fichier relu contient 4 000 000 valeurs à 7
     (W1).
   - Ce sont les paramètres par défaut. `disk_write_mode="blocking"` est correct.
   - → Copier, ou verrouiller en écriture (`a.flags.writeable`), jusqu'à l'émission ; à
     défaut, le documenter en gras.
5. **[bloquant, W1] Les frozenset de bytes sont corrompus par le propre aller-retour de la
   bibliothèque.**
   - `rapidjson.cpp` `PyFrozenSet_New` :3919 et `PySet_New` :3829 hachent des bytes b64
     DIFFÉRÉS (différé dès `b64_length ≥ 64`, :5142) pas encore remplis (pas de
     FlushPendingB64). Le bytes garde le mauvais hash en cache.
   - `b=bytes(range(200)); b in loads(dumps(frozenset({b})))` rend **False** (W1).
   - Le résultat dépend de la taille et de `rehydrate` (vérif. Superviseur, 3.13.14) :
     - à 200 octets : `frozenset{b}` et `frozenset{(1,b)}` corrompus ; `set{b}` et
       `set{(1,b)}` corrects ;
     - à 2000 octets : `set{(1,b)}` corrompu aussi ;
     - avec `rehydrate=False` : `set{b}` et `{"s": set{(1,b)}}` corrompus également. « Le
       set simple passe » n'est vrai qu'avec rehydrate par défaut.
   - Probable aussi : Counter, OrderedDict et defaultdict à clés bytes (3493-3620).
   - → FlushPendingB64 avant tout hachage d'éléments.
6. **[bloquant, R/W1] Plantages durs du processus sur entrée forgée.**
   - SIGFPE, rc=136 (R) : `TryDeferDecompress` 2306-2346, `numpyB64` de forme
     `[1,2305843009213693952]`, étiquette `blosc2_diff` ou `blosc2_diffb1` exigée :
     `cs_cols *=` (:2314) déborde à 0, puis `nbytes % (cs_itemsize*cs_cols)` (:2345) divise
     par zéro. Avec l'étiquette `blosc2` seule, ValueError propre « array is too big ».
   - Débordement de tas probable dans cumsum, itemsize 3/5/6/7 (11386-11414,
     `serializejson.h:1056-1098` et 1162-1165).
   - Pile C, CONFIRMÉ (vérif. Superviseur, rc=-11) : `loads` d'une clé `"["*1e6` dans un
     dict `__class__ dict` (6514, Reader sans kParseIterativeFlag) ; `dumps({1:2,
     "["*1e6: 3})` plante aussi (`sj_cle_parse_json` :6509).
   - UTF-8 invalide accepté (61-79) : `b'"\xc1\x81"'` rend 'A' sous une forme non canonique
     (R, confirmé) ; le surrogate `\xed\xa0\x80` est bien refusé.
   - → Valider en C toutes les dimensions et tous les itemsize venus du json (produits en
     `size_t` vérifiés), et rejeter l'UTF-8 invalide.
7. **[bloquant, L / W1] Défauts mémoire dans l'écrivain.**
   - Plan de forme : `DictShape& shape = …shapes[segments.size() & 3]` (:7525, `DictShape
     shapes[4]` :877) est une RÉFÉRENCE réutilisée par un dict descendant à +4 niveaux.
     Reproduit (vérif. Superviseur) : `o=[{"a":0,"b":1,"c":2},
     {"a":{"x":{"y":{"z":{"p":1,"q":2,"r":3}}}},"b":1,"c":2}]` écrit pour le second dict
     `"a", "q": 1, "r": 2` au lieu de `"b": 1, "c": 2`. Il faut un gabarit appris d'abord ;
     un dict interne à une clé passe. JSON faux en silence.
   - **[important, rétrogradé]** Use-after-free de `coercedKey` avec COERCE_KEYS + SORT_KEYS
     (7724-7730) : il ne touche QUE l'API rapidjson directe
     (`rj.dumps(..., mapping_mode=MM_COERCE_KEYS_TO_STRINGS|MM_SORT_KEYS)` rend
     `{"2":1,"2":2,"2":3}`). serializejson passe `MM_ONLY_DICTS` (`__init__.py:1081`) et
     `dumps({3:1,1:2,2:3}, sort_keys=True)` est correct. Rétrogradé parce qu'aucun appel par
     l'API publique de serializejson ne l'atteint ; il reste un défaut mémoire du module
     exposé.
   - `PyUnicode_AsUTF8AndSize` non testé contre NULL (:1242 `indentStr`, ~:6655,
     :6843-6849) : `dumps([1], indent="\ud800")` (W1), `dumps("\ud800")` et une sous-classe
     de str provoquent un **segfault** (rc=-11, confirmé). En revanche `dumps(["\ud800"])` et
     `dumps({"\ud800":1})` lèvent une UnicodeEncodeError propre.
   - → Corrections locales, de taille S chacune, avec un test rouge pour chacune.
8. **[important, W1] numpy en ordre d'octets inverse écrit faux.** `write_buffer_rows`
   6406-6458 ignore le préfixe `>`.
   - `dumps(np.array([1,2,3],dtype=">i4"), numpy_array_to_list=True)` écrit
     `[16777216,33554432,50331648]` (W1).
   - → Repli `astype(dtype.newbyteorder("="))`, ou lecture permutée.
9. **[important, L] Publication fragile.**
   - Le sdist ne construit pas libblosc2 (setup.py:104-106 et 131, MANIFEST
     `global-exclude *.so`) : hors roue Linux x86_64, la compression par défaut lève « needs
     a loadable libblosc2 ».
   - `rapidjson/libblosc2_serializejson.so` est SUIVI et bâti en `-march=native` : SIGILL
     possible après `pip install git+` (README.rst:199).
   - Les `.so` 310 et 311 suivis sont périmés.
   - La CI publie sans lancer pytest et sans vérifier que le tag égale la version du
     CHANGELOG.
   - → Faire tourner pytest dans cibuildwheel, ne plus suivre de `.so` construits, déclarer
     les plateformes réellement servies.
10. **[important, L] Documentation fausse ou périmée.**
    - README :
      - « safely load untrusted » (voir n° 2 et 3) ;
      - l'index « ne coûte rien s'il n'est pas demandé », alors qu'il est écrit par défaut
        (README.rst:56 et 317) ;
      - `filter_` n'existe pas (README.rst:48, `__init__.py:46`) ;
      - « level 1 » alors que l'écriture vers fichier prend le barreau 6.
    - `docs/` est en version 0.0.4 (février 2025).
    - La docstring du module est un vieux README (Python 3.7, python-blosc).
    - CLAUDE.md décrit des mécanismes supprimés (SjAncre, registre des adoptés,
      load_application, libcrypto/dlopen, façades sodium python).
    - → Une passe documentaire, et la consolidation de CLAUDE.md proposée en § 8.

Autres constats importants, hors des dix majeurs :
- fork avec une écriture en vol : l'enfant se bloque (R) ;
- `std::thread` sans `try` : std::terminate ;
- `serialize_parameters` est global et partagé entre fils ;
- `id_to_path` n'est jamais purgé ;
- index périmé à taille égale : il rend un autre objet ;
- `_decode_cle` perd les `authorized_classes` ;
- API cassées : `loads(..., iterator=True)`, `add_jsonpath`, `_get_recognized_classes_dict`
  par nom, `dumps(module)`.

### Chantiers proposés (non entrepris)

Tailles : S ≤ ½ jour, M 1-2 jours, L > 2 jours.

| # | Chantier | Constats | Taille |
|---|---|---|---|
| A | **Durcir le décodage contre un json hostile** : garde des `__class__` non-str, `type` restreint, `$ref` limité aux objets déjà décodés, sans appel, sans dunder ni builtins, `_descend` et `_reconcile` sans appel de méthode nommée par le json, `Connection.__setstate__` borné. Change un comportement : décision de Baptiste attendue (contrainte « API intouchable »). | 1, 2, 3, I3 | M-L |
| B | **Valider les entrées du C** : forme, itemsize, nbytes, produits en `size_t` vérifiés, UTF-8 strict, `kParseIterativeFlag` sur les clés, index sidecar borné, `PyUnicode_AsUTF8AndSize` testé partout, puis un corpus de fuzz minimal (atheris ou AFL sur `loads`) | 6, 7 | M |
| C | **Défauts de données** : FlushPendingB64 avant hachage (set, frozenset, collections), `shape` par valeur, `coercedKey` gardé vivant, ordre d'octets numpy, `$ref` de slice/range/complex, `_decode_cle` avec les paramètres englobants — chacun avec son test rouge | 5, 7, 8 | M |
| D | **Dump différé et objets mutables** : copie ou gel du tableau numpy jusqu'à l'émission (A/B de coût à faire) | 4 | S-M |
| E | **Robustesse des fils** : `os.register_at_fork` (réinitialiser EnVol et l'exécuteur de chiffrement), `try` autour des `std::thread`, Reserve qui échoue proprement en mémoire insuffisante, paramètres par instance plutôt que globaux | § 4, § 3 | M |
| F | **Publication** : pytest dans cibuildwheel, tag égal au CHANGELOG, libblosc2 dans le sdist ou dépendance déclarée, plus aucun `.so` suivi, actions épinglées par SHA, 3.10 servi ou retiré | 9 | M |
| G | **Documentation** : README, docs Sphinx regénérées, docstrings, CHANGELOG des trois commits après v0.4.0, consolidation de CLAUDE.md | 10 | M |
| H | **Propreté du dépôt** : `.gitignore` (c-blosc2/, *.log, *.pdf, rapports), morts (requirements.txt, setup.cfg, `plugins/module_name.py`, `_smartframework/files` et `serialize`, Notes/testCircularRef.py, consolide_nuit.sh), egg-info 0.3.3, 74 fichiers CRLF, mineurs § 3 | § 1, § 3 | S-M |

Ordre recommandé : A et B avant toute nouvelle publication PyPI, car la bibliothèque est
publique et se dit sûre ; puis C et D (perte de données silencieuse) ; puis F, E, G, H.

## 1. État du dépôt

- 291 commits, du 31/03/2023 au 20/11/2026. Un seul tag, `v0.4.0`. CHANGELOG 0.4.0 (lu par
  setup.py) ; `serializejson.egg-info/PKG-INFO` est périmé (0.3.3). Il n'y a ni
  `pyproject.toml` ni `setup.cfg` actif.
- Sources C++ : dernier commit 7b57caf (02/10, +6 lignes d'include SSE4.1 dans
  serializejson.h). Les `.so` 312/313/314 suivis viennent de a9f4feb (02/10, 41 minutes
  avant). Ils correspondent aux sources à cet include près (probable, non reconstruit).
- `.so` 310 (09/08) et 311 (19/09) suivis et PÉRIMÉS : leurs sources sont bien antérieures,
  et 3.10 n'existe plus sur la machine. `rapidjson/` et `serializejson/` diffèrent pour le
  311 [important, L].
- `rapidjson/libblosc2_serializejson.so` (2,3 Mo, `-march=native`) est suivi [important, L].
- 79 fichiers non suivis :
  - `c-blosc2/` (61 Mo) n'est pas ignoré et porte `blosc2.c` et `context.h` modifiés
    localement, sans patch versionné ;
  - `*.log`, `*.pdf`, `rapports_benchmarks/` (4,4 Mo), `sons_benchmarks/` (13 Mo),
    `ci_echec.log` à la racine ;
  - `.gitignore` incomplet [mineur, L].
- `.git` pèse 428 Mo ; les plus gros fichiers suivis sont les PNG
  `images_benchmarks/clic/*.png`, de 3 à 3,6 Mo chacun [mineur].
- 74 fichiers suivis en CRLF (CHANGELOG.rst, rapidjson/*.h, docs/*.html) : un piège déjà
  payé avec `sed -i` [mineur].
- Chemins propres à la machine, en dur :
  - `build_pgo_tous.sh:9` ;
  - `consolide_nuit.sh:6` ;
  - `construit_wasm.sh:12` ;
  - `installer_outils_wasm.sh:5-8` ;
  - `tests/lance_batterie.py:21` [mineur].
- Morts probables :
  - `Notes/testCircularRef.py` ;
  - `rapidjson/consolide_nuit.sh` ;
  - `requirements.txt` (blosc, jinja2==3.0.3) ;
  - `setup.cfg`, entièrement commenté ;
  - `scripts/*.bat` ;
  - `plugins/module_name.py` (voir § 3) ;
  - `_smartframework/files` et `serialize`, sans importateur ;
  - 26 `Notes/*.rtf`.
  - Les `tests/objects/*.py` sans référence par nom sont peut-être chargés dynamiquement :
    à vérifier avant tout retrait.
- `apply` est la seule dépendance déclarée ; l'extra `crypto` a disparu, ce qui est
  cohérent avec libsodium, mais le README n'est pas à jour.

## 2. Architecture

```
serializejson/__init__.py (4649 l.)  API : dump/dumps/dumpb/load/loads/append, Encoder, Decoder,
  │                                  _construct/_reconcile (réhydratation), chiffrement différé
  ├── tools.py (1712)                registres globaux (authorized_classes, constructors=cache de
  │                                  résolution, setters, consts…), instance(), from_name/$ref
  ├── indexation.py (424)            index sidecar (lit/charge/forme par défaut)
  ├── _encryption.py (389)           age v1 (scrypt + ChaCha20-Poly1305), caches d'en-têtes
  ├── serialize_parameters.py        paramètres GLOBAUX poussés vers le C
  ├── plugins/                       builtins, datetime, array, numpy, Qt (serializejson_ et pickle_), module_name (gabarit)
  ├── _smartframework/               copie embarquée de SmartFramework (string, tools, image ; files/serialize morts)
  └── rapidjson.cpython-3*.so        ← rapidjson/rapidjson.cpp (12 641 l.)
         + serializejson.h (2332) writerthread.h (967) indexscan.h (993) fdwritestream.h (353)
         + sjcrypto.h (246, libsodium LIÉE statiquement) + reader.h/writer.h/prettywriter.h (rapidjson amont modifié)
         + libblosc2 du fork chargée par dlopen (rapidjson/libblosc2_serializejson.so)
```

- **Couplage SmartFramework** : il n'y a plus de repli vers `SmartFramework.*` ; `tools.py:2-9`
  importe `serializejson._smartframework.*`. CLAUDE.md dit l'inverse (périmé).
  `image_conversion.py:5-6` dépend des `sys.modules["QtGui"/"QtCore"]` posés par le greffon
  Qt : couplage implicite par effet de bord [mineur].
- **Dépendance circulaire** : `tools` ↔ `__init__` (tools appelle des fonctions du paquet,
  `__init__` importe tools), réglée par l'ordre d'import. Aucune boucle bloquante vue.
- **État global** : `serialize_parameters`, `blosc_set_nthreads`, `id_to_path`, les registres
  de `tools`, `sj_type_names_cache` et `classPlans` côté C. Les instances par fil de
  dumps/dumpb/loads ne protègent pas des paramètres globaux [important, L].
- **Doublons** :
  - `_default_one_line` recouvre `default` (tuple, Reference, ndarray) ;
  - `_cle_json` recouvre un bloc de `default` (l.2028-2038) ;
  - deux greffons Qt (serializejson_ et pickle_) ;
  - `rapidjson/setup.py` (distutils, python-rapidjson) sert encore à build_pgo.sh, à côté de
    `setup.py` [mineur].
- **Effets de bord à l'import** :
  - `pickle_PyQt5_PySide2` remplace `__reduce__` de 8 classes Qt pour toute l'application
    [important, selon l'intention] ;
  - le greffon Qt écrase `sys.modules["QtCore"…]` ;
  - `plugins/module_name.py:6` importe tout `module_name.py` présent sur sys.path
    [important].

## 3. Code python

Lu en entier : `__init__.py`. Lus : `tools.py`, `_encryption.py`, `indexation.py`,
`plugins/`.

Non lus ou lus en partie seulement : `serialize_parameters.py`, `simple_exemple*.py`, et dans
`_smartframework` les fichiers `image_conversion.py` (imports seuls), `objects.py`,
`dictionaries.py` et `ascii_printables.py`.

**Sécurité (en plus des n° 1 à 3)**
- [important, R] `__init__.py:4359-4366` `_descend` : une clé d'état du json qui nomme une
  méthode du vivant est APPELÉE. Avec `obj=o`, la clé `"shutdown"` exécute `o.shutdown()`.
- [important, L] `__init__.py:2866-2898` `_reconcile` : des noms venus du json mènent à
  getattr, puis à un appel d'accesseur, `setX` ou setattr. Limité à une classe autorisée de
  même type.
- [important, L, probable] greffon Qt `Connection.__setstate__` (950-978) : un json peut
  connecter un signal à une méthode arbitraire (`close`, `deleteLater`).

**Données et API**
- [important, R] `_decode_cle` (3888-3920) : un `Decoder()` par défaut, sans les
  `authorized_classes` englobantes, puis `except Exception: return key`. La clé `(K(2),1)`
  est relue comme une chaîne, en silence.
- [important, R] `loads(json, iterator=True)` (477-515) ignore `json` ; `load(...,
  iterator=True)` ignore `obj`.
- [important, R] `add_jsonpath=True` (2643, 3776) lève AttributeError dès que la racine est
  un dict.
- [important, R] `_get_recognized_classes_dict` (4385-4412) : une classe donnée par son nom
  lève AttributeError `__mro__` ; une classe à `__slots__` seuls aussi.
- [important, R] `clear()` (1445-1461) sans fichier lève AttributeError `fp`. Il n'attend pas
  les écritures en vol et ne ferme pas l'ancien `fp`.
- [important, L] `id_to_path` global (2645, 3778, 4649) n'est jamais purgé : il croît sans
  borne, et `jsonpath()` peut rendre le chemin d'un objet mort dont l'id a été réutilisé.
- [important, L, probable] `_attend_chiffres` (3728-3745) fait `popleft()` avant
  `exception()` : course entre fils.
- [important, L, probable] `indexation.py:267-281` : la fraîcheur se résume à
  `root == [0, taille]`. Un fichier réécrit à taille égale rend un AUTRE objet sans erreur.
  Les entrées du sidecar ne sont pas validées (390-394).
- [important, R] `plugins/serializejson_builtins.py:229` : `ModuleType` est associé à
  `serializejson_function`, si bien que `dumps(os)` lève AttributeError (la fonction de la
  l.220 est morte).
- [mineur, L] Dump vers un chemin et `_ouvre_chiffre` (1282) : le fichier est tronqué avant
  la sérialisation, donc une erreur détruit l'original. L'exécuteur de chiffrement n'est pas
  réinitialisé après fork (3717).
- [mineur] `tools.py:1650-1709` : getters, setters et properties passés en dict lèvent
  TypeError (R).
- [mineur] `tools.py:622` : `popitem(attribut)` (L).
- [mineur] `tools.py:1427/1479/1487` : `%s` jamais substitué (L).
- [mineur] `except:` nus : tools 24, 1250, 1310, 1637 ; builtins 195 ; `__init__` 2023.
- [mineur] Greffon Qt :
  - `QIcon.__eq__` faux sur une icône à tailles ;
  - `remove = "brush"` est une chaîne, d'où un filtrage par sous-chaîne ;
  - `sys.argv` est écrit dans le document ;
  - `assert ok` disparaît sous `-O` ;
  - `QBitmap.fromData` est absent des autorisations.
- [mineur] `pickle_PyQt5_PySide2.py:84` : `__reduce` au lieu de `__reduce__`.
- [mineur] Docstrings : `encryption_key` absent du Decoder ; `s` au lieu de `json` (2679) ;
  bloc mort 999-1013 ; « Python 3.7 » (l.32). `jsonpath` et `work_factor` manquent dans
  `__all__`. `__version__` peut rester non défini (171-174).
- Compatibilité 3.10 → 3.14 : aucune syntaxe récente repérée (L). 3.10 n'a pas pu être
  exécuté (§ 5).

## 4. Code C++

Répartition de la lecture :
- `rapidjson.cpp` (12 641 lignes) lu en quatre plages, par quatre sous-agents : 1-3200,
  3192-6460, 6300-9599, 9500-fin.
- En-têtes maison lus par un cinquième.

**Non lu** :
- `serializejson.h` 1-335, 750-855, 1170-1440 (dont `sj_diff`, zigzag et
  `blosc_decompress_chunks` en entier), 1765-1830 ;
- `writer.h`, `prettywriter.h` (SepEtIndent), `pybytesbuffer.h`, `pywritestreamwrapper.h`,
  presque en entier ;
- `reader.h` hors SjTryEnvelopeHead ;
- l'amont rapidjson non modifié ;
- `c-blosc2/`.

**Décodeur**
- Bloquants : n° 5 et n° 6 de la synthèse.
- [important, R] `path_tracker_string` 1077-1081 et 1654 : une clé contenant `']` casse
  l'aller-retour des `$ref` (`{"a']b":[1]}` partagé : KeyError 'a'). Ambiguïté probable avec
  `.` et `[` dans les noms d'attributs.
- [important, L] `sj_resolve_ref_path` 1591-1601 et 1684-1690 :
  - un chemin tronqué (`root.`) rend l'objet courant ;
  - `index*10+c` déborde (UB) ;
  - `root[0][18446744073709551615]` rend le dernier élément (R).
- [important, L, à vérifier] `do_decode` : un bytearray est parsé sans export de tampon ; un
  rappel python qui le redimensionne provoque un use-after-free.
- [mineur, L] Points relevés à la lecture :
  - `ReplaceInParent` 4512-4545 : double DECREF après un `PyList_SetItem` raté ;
  - `VerseTout` ignore `VerseAttente` ;
  - `Key` : `PyMem_Malloc` sans `PyErr_NoMemory` ;
  - `decoder_call` fait `seek(0)` au lieu de revenir à la position d'origine ;
  - Int/Double : NULL non testé ;
  - 2661 : `PyList_Append` ignoré ;
  - 2976 : `tp_new` non testé contre NULL ;
  - 2936 : `SjVivant` fait un PyErr_Clear qui avale même KeyboardInterrupt ;
  - 2341-2345 : nbytes = 2³²-1 est confondu avec l'échec ;
  - validator : `{}\0poubelle` est accepté (Parse s'arrête au NUL).
- [important, L] `blosc_decompress_chunks_fn` 11322-11360 : nbytes `size_t` casté en int32,
  total non borné.

**Écrivain**
- Bloquants : n° 7 de la synthèse.
- [important, L] Références empruntées tenues pendant RECURSE (un `default()` qui mute le
  conteneur) : listes 7049-7081 et 7179, dicts 7470, 7543, 7627, 7735, `__getstate__` 8451,
  recette 8739-8759, plan d'attributs 8933→9098.
- [important, L, probable] recette « flat » sans `__setstate__` avec une clé non-str
  (8743-8745) : SystemError sans exception posée.
- [important, L, probable] Plan d'attributs (8905-9110) : il ignore `memoContainers`, donc
  un `$ref` peut s'écrire dans le texte d'une clé tuple.
- [important, L, probable] complex, range et slice (7430-7444) n'ont pas de PATH_PUSH_INDEX :
  un `$ref` pointe faux vers le slice.
- [important, L, à vérifier] `mtScratch` est partagé par l'Encoder, avec le GIL rendu
  (6928, 7008) : deux fils sur un même Encoder (listes ≥ 32 768 nombres).
- [mineur, L] Points relevés à la lecture :
  - fuite de la factory defaultdict à chaque `$ref` (8809) ;
  - `sj_type_names_cache` non borné (8496) ;
  - `classPlans` indexé par `PyTypeObject*` sans INCREF ;
  - valeurs str de plus de 4 Gio tronquées par `(SizeType)` ;
  - `ASSERT_VALID_SIZE` sans DECREF ;
  - `dumpedClassesSet` fuit sur les chemins d'erreur d'`encoder_call` (10759-10811) ;
  - `module_exec` 12313 teste `is_infinite_name` au lieu de `is_nan_name` (copier-coller) ;
  - noms internés non testés (12360-12410) ;
  - `blosc_set_nthreads` tronque en int16 ;
  - `zigzag_ok` n'est pas remis à faux au rechargement.

**Fils, fichiers, index**
- [important, R] fork avec une écriture en vol : l'enfant se bloque à `wait_writes`
  (`writerthread.h:222`, EnVol statique, pas d'atfork). L'atexit bloquerait de même.
- [important, L] `std::thread` sans `try`, donc std::terminate si la création échoue :
  `sjcrypto.h:96-98`, `serializejson.h:564` et 744, `writerthread.h:252` et 347 ; bad_alloc
  dans les fils et sur la voie index (`rangeApres`, `sj_index_lit_py` ~11748).
- [important, L, probable] `fdwritestream.h:82-106` et 331-336 : Reserve rend un curseur même
  quand malloc a échoué, d'où une écriture hors tampon en mémoire insuffisante.
- [mineur, L] Autres points :
  - `indexscan.h:660` fait un `resize` jusqu'à ~2 Gio d'après un sidecar forgé ;
  - sidecar écrit de façon non atomique ;
  - récursion O(profondeur²) dans indexscan ;
  - `do_fd_encode` : un échec en append laisse un maillon partiel (à vérifier).

Vérifiés sans défaut :
- prédicats et deque de `writerthread.h` ;
- `tag[24]` ;
- nonce compteur de la crypto ;
- memchr du scanner ;
- `sj_index_corrige` et `sj_index_elague` ;
- `snprintf` des datetime ;
- garde de classe dans `decode_class_plan` et `_construct`.

## 5. Tests

Commande : `<python> -m pytest -p no:typeguard -q -rs tests`, lancée depuis la racine sur
les venvs `SmartPython/CachyOS/versions/SmartPython-3.1x.y_2026-07-26`. Journaux dans
`serializejson_essais/audit/pytest_3.1x.log`.

| Version | Passés | Échecs | Erreurs | Sautés | Avertissements | Durée |
|---|---|---|---|---|---|---|
| 3.12.13 | 424 | 0 | 0 | 0 | 0 | 107 s |
| 3.13.14 | 424 | 0 | 0 | 0 | 13 | 80 s |
| 3.14.6 | 424 | 0 | 0 | 0 | 13 | 70 s |

- **3.10 et 3.11 n'ont pas été exécutés** : aucun interpréteur 3.10 sur la machine. Les
  3.11.15, 3.13.15 et 3.14.7 ne sont pas exécutables par ce compte (nobody, `rwxr-x---`),
  et les 3.12.14, 3.13.14 et 3.14.6 « nus » n'ont pas pytest. Le `.so` 311 suivi n'est donc
  ni testé ni à jour.
- Les 13 avertissements sont des DeprecationWarning sur le code de type `'u'` d'`array`,
  retiré en 3.16 : `tests/objects/basic_objects.py:151`, et `tools.py:1300` via
  `test_serialize_vs_pickle`. C'est à traiter avant 3.16 [mineur].
- **Les tests réécrivent des fichiers suivis** (`tests/serialized/*.txt`, `dumps_times.json`,
  `loads_times.json`) à chaque run, et créent deux fichiers non suivis
  (`.dumps_times.json`, `.loads_times.json`) [important, R] : toute suite lancée salit
  l'arbre et oblige au `git checkout -- tests/serialized`. Restauré après chaque run.
- **Couverture** : aucune mesure par outil (coverage non lancé, faute de pip). Ce que montre
  l'audit :
  - aucun des sept bloquants n'est couvert, puisque la suite est verte alors qu'ils sont
    reproduits ;
  - aucun test « json hostile » (classes indirectes, `$ref` vers des builtins, formes et
    itemsize forgés) ;
  - aucun aller-retour frozenset/set/Counter de bytes ≥ 64 caractères b64 ;
  - aucun tableau numpy muté après dump ;
  - aucun dtype en ordre d'octets inverse ;
  - aucun fork pendant une écriture ;
  - aucun index sidecar périmé à taille égale ;
  - aucun Encoder partagé entre fils.
  - Ce sont les premiers tests à écrire, rouges d'abord, dans les chantiers A à E.

## 6. Construction et publication

- [important, L] Le sdist ne construit pas libblosc2 et `blosc2` n'est pas déclaré
  (setup.py:104-106 et 131, MANIFEST `global-exclude *.so`) : sur ARM, macOS ou musl, la
  compression par défaut lève une erreur à l'usage (builtins.py:157-160). Le sdist exige
  aussi réseau, git et make, ce que rien ne dit.
- [important, L] `libblosc2_serializejson.so` suivi, bâti en `-march=native` : SIGILL hors de
  cette machine après `pip install git+`. Les roues CI ne sont pas concernées.
- [important, L] `python-publish.yml` :
  - aucun pytest avant publication (seulement le smoke de cibuildwheel) ;
  - aucun contrôle tag == CHANGELOG ;
  - actions épinglées par tag mobile (`release/v1`) [mineur].
- [important, L] 3.10 est annoncé (README.rst:28 et 32, setup.py) mais le CHANGELOG:25 dit
  « 3.11 to 3.14 ». Aucun interpréteur 3.10 n'existe ici, et `lance_batterie.py:20` et
  `build_pgo_tous.sh:6` le listent.
- [mineur, L] `setup.py:46` : les drapeaux ne sont posés que si « g++ » figure dans CXX.
- [mineur, L] `construit_wasm.sh` :
  - 45-49 : `c-blosc2/` est utilisé sans vérifier ni son commit ni son patch ;
  - lz4, zlib-ng et zstd sont téléchargés par URL de tag, sans hash ;
  - emsdk et pyodide-build ne sont pas épinglés.
- Non exécuté (consigne du brief) : `build_pgo.sh`, `setup.py build`, `pip`,
  `construit_wasm.sh`. L'équivalence `.so` ↔ sources n'est établie que par les dates des
  commits.

## 7. Sécurité

- **Désérialisation** : les n° 1, 2 et 3 forment une chaîne complète, du json à l'exécution
  de commande, sous les paramètres par défaut. Le reste de la surface :
  - `_descend` et `_reconcile`, qui appellent des méthodes nommées par le json ;
  - les connexions Qt ;
  - `_decode_cle` ;
  - l'import arbitraire par `type` ;
  - les crashs durs (n° 6 et 7), qui sont un déni de service au minimum.
  - Promesse documentaire actuelle : « safely load untrusted sources ». Elle est à retirer
    tant que le chantier A n'est pas fait.
- **age v1** (`_encryption.py`, `sjcrypto.h`) : conforme sur tout ce qui a été lu.
  - En-tête :
    - stanza scrypt unique ;
    - sel de 16 octets ;
    - logN décimal canonique, vérifié avant scrypt ;
    - file key emballée sous nonce nul ;
    - MAC comparé par `hmac.compare_digest`.
  - Charge :
    - nonce de charge aléatoire de 128 bits ;
    - segments de 64 Kio ;
    - compteur 11 octets plus drapeau ;
    - dernier segment vide refusé.
  - Le cache d'en-tête plus file key est sûr, la clé de flux étant propre à chaque document.
  - Mineurs : `LOGN_MAX = 22` permet à un fichier hostile d'imposer ~4 Gio et plusieurs
    secondes de scrypt ; `_logn_par_cle` n'est pas borné et garde les mots de passe en
    mémoire (non vidé par `_vide_caches`).
  - Aucun test croisé avec l'outil `age` (déjà dit en septembre) : l'interopérabilité ne
    repose que sur les vecteurs C2SP.
- **dlopen** : seule libblosc2 est chargée ainsi. Ses symboles sont testés avant usage, sauf
  `blosc2_set_nthreads`, et les pointeurs globaux sont réécrits sans synchronisation au
  rechargement. libsodium est LIÉE (`sodium_init`, rapidjson.cpp:12198) : `load_crypto_library`
  et `load_sodium_library` n'existent plus.
- **Fichiers** : l'index sidecar est cru sans contrôle d'intégrité (§ 3), et un dump vers un
  chemin tronque avant d'écrire.

## 8. Documentation

- README.rst :
  - « safely load untrusted » (l.44) ;
  - l'index « gratuit » s'il n'est pas demandé (56, 317) ;
  - `filter_` (48) ;
  - « level 1 » (72, 84) ;
  - « every platform » (327) ;
  - l'extra crypto absent n'est pas reflété ;
  - `pip install git+` sans avertissement sur le `.so` natif.
- `docs/` et `docs_source/conf.py` : release « 0.0.4 », HTML de février 2025 ;
  `index.rst:39-53` sans dumpb, `index.rst:581-600` porte un TODO périmé.
- CHANGELOG.rst : les commits 3bdef63, 9ba16ff et adcdedf, postérieurs à v0.4.0, n'y
  figurent pas ; `prime`, `salt` et `work_factor` ne sont pas documentés ; il dit
  « 3.11 to 3.14 ».
- La docstring du module (`__init__.py:1-60`) est un ancien README (Python 3.7,
  python-blosc).

**Proposition de consolidation de CLAUDE.md (non faite)**

Le fichier fait plus de 900 lignes de récits datés. Je propose cinq parties :
1. **Démarrage** (≤ 30 lignes) : environnements valides et leurs chemins réels
   (`/DATA/Python/SmartPython/CachyOS/versions/SmartPython-3.1x_2026-07-26`), comment
   importer (conftest), `-p no:typeguard`, `build_pgo.sh` depuis `rapidjson/`, goldens à
   restaurer.
2. **Invariants par sous-système** : enveloppes et état différé, `$ref` et mémo, fil
   d'écriture, index par deltas, compression différée, réhydratation (réconciliation par
   argument), chiffrement age (libsodium liée). Une section courte chacun, sans date.
3. **Pièges**, regroupés par thème (bancs, sandbox, build, zsh, asynchronisme de dump),
   chacun en une ligne.
4. **Ouvert** : une liste unique, à reprendre de cet audit et des « non couverts » épars
   (plancher `$ref`, chunk minuscule, cas `self.a = self.b`, compat 3.10/3.11…).
5. Les récits d'addenda déplacés dans `Notes/` (un fichier par campagne). Ils sont déjà
   pour l'essentiel dans `Notes/AUDIT 2026-08-02…`.

Passages périmés à corriger au passage :
- « RIEN n'est commité » (10/08) ;
- SjAncre, SjOuvert, registre des adoptés `_adopted` (remplacés par la réconciliation) ;
- `load_application` (supprimé en 3af5149) ;
- cryptography, libcrypto par dlopen, `load_crypto_library` et `load_sodium_library`, les
  façades sodium python, l'extra `crypto` (libsodium liée depuis a5bffcc) ;
- « tools.py lignes 2-9 importe SmartFramework » (c'est `_smartframework`) ;
- l'environnement 3.10 « à reconsolider ».
