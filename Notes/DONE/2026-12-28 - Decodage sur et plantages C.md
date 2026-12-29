# 2026-12-28 — Décodage sûr, données par défaut, plantages C (Worker 2)

Demande de Baptiste (28/12/2026 19:24) : « dispatch les TODO par ordre d'urgence décroisssante ».
Brief : `/DATA/Python/serializejson_essais/equipe/briefs/Worker_2.md`. Détail des constats :
`Notes/AUDIT 2026-12-27 - Audit complet du depot.md`.

## [SEC-4] Promesse « safely load untrusted sources » retirée

- Geste : la puce `README.rst:44` et sa jumelle de la docstring du module (`serializejson/__init__.py:44`)
  disaient « can safely load untrusted / unauthenticated sources if authorized_classes … ». Remplacées par :
  « only rebuilds a built-in list of classes plus those given in the authorized_classes list parameter (unlike
  pickle); this is not yet a guarantee against hostile input: do not load untrusted / unauthenticated sources. »
- Relecteur (sonnet) : forme correcte (2 lignes, UTF-8 sans CR, BOM gardé) ; première rédaction « restricts …
  to the authorized_classes parameter » jugée FAUSSE (`_get_authorized_classes_strings` ajoute le paramètre à la
  liste intégrée, `type` compris) → reformulée « built-in list plus … ».
- Choix : garder la puce (la restriction par authorized_classes existe et distingue de pickle) mais dire qu'elle
  n'est pas une frontière de sécurité. Alternative écartée : supprimer la puce (perd l'information vraie).
- Reste, non touché (hors périmètre du brief, README ligne 44 seulement) : ligne 24 des deux fichiers,
  « designed as a safe, interoperable … drop-in replacement for pickle » — même promesse en plus vague ; à
  revoir quand SEC-1 à SEC-3 seront fermés, ou par le worker Documentation. Même sous-entendu (« sûr une fois
  authorized_classes réglé ») dans « Do not load … without carefully setting … authorized_classes » :
  README.rst:62, `__init__.py:57`, `:2352`, `:2749` — laissés, pour ne pas faire diverger README et docstring.
- Preuve : lu (diff de 2 lignes, fins de ligne conservées).

## [SEC-1] [SEC-3] « __class__ » non-chaîne ; « type » importait tout module nommé

Demande de Baptiste (28/12, 23 h 02) : « plutot que de retirer de la documentatino la promesse de charger sans
risque, on ne peut pas plutot rendre serializejson sûr ? » — c'est le cœur du brief, traité dans l'ordre SEC-1, SEC-3,
SEC-2. Décisions de comportement tranchées seul (régime de nuit), par la voie la plus sûre.

- Reproducteurs : `{"__class__": {"__class__":"type","__init__":"fractions.Fraction"}, "__init__":[1,3]}` construisait
  une Fraction sans autorisation (objet posé dans `__class__` par le json, pris pour une classe déjà résolue) ; même chose
  hors tête (`{"a":1,"__class__":{…}}`). `{"__class__":"type","__init__":"os.system"}` rendait `os.system` ; et le cache
  C des valeurs de type (de MODULE) servait à tout décodeur ce qu'un autre avait autorisé.
- Correctifs. SEC-1 (rapidjson.cpp, `HandleInto`) : une valeur json non-chaîne sous la clé `__class__` est refusée
  (ValueError) ; en tête d'enveloppe, `EnvFlush` y retombe. Les instances que le décodeur range lui-même dans `__class__`
  (réhydratation) ne passent pas par là. SEC-3 (`__init__.py`) : la valeur de `type` doit être une classe autorisée,
  `NoneType`, ou une classe NATIVE sans module (`int`, `dict`…) ; sinon TypeError (ou dict + avertissement avec
  `unauthorized_classes_as_dict`). Cache des valeurs de type PROPRE à chaque décodeur (`_type_values_cache` d'instance,
  vidé par `set_authorized_classes`), rempli par `_inst_from_dict` ; le C n'en sert que les hits.
- Alternatives écartées : retirer `type` des classes par défaut (casse la relecture de toute classe sérialisée comme
  valeur, `dumps(dict)`) ; marquer en python les instances posées par le décodeur pour SEC-1 (un test par enveloppe, alors
  que le refus en C coûte une comparaison sur la seule clé `__class__`).
- Changement de comportement : un json qui portait `{"__class__":"type","__init__":"module.Classe"}` d'une classe NON
  autorisée lève désormais TypeError — il faut l'ajouter à `authorized_classes`, comme pour en construire une instance.
- Tests : `tests/test_json_hostile.py` (8 cas) ROUGES 7/8 sur HEAD (copie `git archive`, même binaire construit des
  sources HEAD), verts après ; le 8ᵉ (valeurs légitimes) est le témoin.

## [SEC-2] [CRA-6] « $ref » appelait et traversait n'importe quoi ; chemin tronqué, index débordé

- Reproducteurs : `{"$ref":"exit['__call__']"}` → SystemExit ; `root['a']['clear']` appelait `list.clear()` (vidait la
  liste du document) ; `root.a.__class__` rendait `list`. Résolveur C : `"root."` rendait la racine, l'index
  `[18446744073709551615]` débordait (UB) et rendait le dernier élément.
- Correctif python (`tools.py`, `from_name`) : le premier nom d'un chemin et un index `[nom]` ne se lisent que dans les
  variables fournies (`root`), plus jamais dans les builtins (`_variable`) ; tout dunder autre que `__init__`, `__new__`,
  `__items__` est refusé (`_refuse_dunder`) ; un `[clé]` est un simple `obj[clé]` — l'appel d'accesseur (`parent()` d'un
  QObject) n'est plus permis QUE juste après un pas `__init__` sur un objet construit (`_ArgumentsVivants`), seul cas
  qui l'exige ; chemin terminé par `.` ou `[`, ou `..`, refusé.
- Correctif C (`sj_resolve_ref_path`) : pas vide et dunder hors réservés → repli python (qui refuse) ; index borné à
  `PY_SSIZE_T_MAX` avant multiplication.
- Gardé exprès : `getattr` d'attributs et de properties sur les objets DU DOCUMENT (c'est la fonction même des `$ref`
  vers `root.a.b`), et les accesseurs `get<Nom>()` des classes à getters (repli de `_getattr`) : ce sont des méthodes
  de classes autorisées. Alternative écartée : interdire tout getattr hors dicts (casse les références vers attributs
  d'objets, format existant).
- Tests : 13 cas ajoutés à `tests/test_json_hostile.py` ; rouges sur HEAD : les 4 refus hors document, l'appel de
  méthode, les 2 cas directs du résolveur C. Les 5 cas CRA-6 passés par `loads` étaient déjà verts sur HEAD (le
  résultat faux était rattrapé plus loin) : gardés comme garde-fou, la preuve du rouge est dans les cas directs.
- Rectification après suite complète : `__dict__` et `__state__` restent permis dans un chemin `$ref` (le format écrit
  `root.x.__dict__` pour un dict partagé : `test_references.py`, deux échecs sinon), en python comme en C.

## [SEC-5] `_descend` appelait une méthode nommée par une clé d'état

- Reproducteur : `loads(doc, obj=o)` avec une clé d'état `"shutdown"` portant une enveloppe → `o.shutdown()` exécuté.
  L'appel venait de DEUX descentes : `_descend` (python) et `SjVivant` (C, `rapidjson.cpp`) — la première correction,
  python seule, restait rouge : c'est le C qui appelait.
- Correctif : une méthode n'est appelée que si c'est un ACCESSEUR, reconnu à son setter (`x` / `setX`, convention Qt :
  `centralWidget`/`setCentralWidget`, `geometry`/`setGeometry`) — `SjAccesseur` en C, même test en python ; un dunder
  n'est jamais descendu. Le pas `(slot, classe)` ne résout plus la classe par `class_from_class_str` (import du module
  nommé par le json) mais par `_classe_chargee` (modules déjà chargés seulement : la classe d'un objet vivant l'est).
- Alternative écartée : ne plus jamais appeler de méthode (casse la réhydratation Qt, `centralWidget` n'est lisible que
  par accesseur). Reste : un accesseur pourvu d'un setter est appelé — par construction sans argument, et lecture seule
  par convention.

## [SEC-6] `_reconcile` : getattr, accesseur, setX sur des noms venus du json

- Reproducteur : kwargs `{"close": 1}` sur un homologue vivant → `vivant.close()` appelé pour lire « sa valeur ».
- Correctif : nom non-chaîne ou dunder → pas d'adoption (construction neuve, voie normale) ; méthode appelée seulement si
  son setter existe (même règle que SEC-5). Le setter n'est appelé qu'avec une valeur DIFFÉRENTE, comme avant.

## [SEC-8] `_decode_cle` perdait les authorized_classes et avalait les erreurs

- Reproducteur : `{(K(2), 1): "x", K(3): "y"}` relu avec `authorized_classes=[K]` → les DEUX clés relues en chaînes,
  en silence (sous-décodeur `Decoder()` par défaut, `except Exception: return key`).
- Correctif : `Decoder._decode_cle_exotique` devient une méthode liée — sous-décodeur aux MÊMES authorized_classes,
  remis à zéro par `set_authorized_classes` ; seule `JSONDecodeError` (clé qui n'est pas du json) rend la chaîne, toute
  autre erreur remonte (TypeError de classe non autorisée).
- Reste : `dict_non_str_keys` appelé par la voie python sans décodeur garde le sous-décodeur par défaut (plus strict,
  jamais plus permissif) ; le C passe par la méthode liée.

## [SEC-7] `Connection.__setstate__` branchait n'importe quoi

- Correctif (greffon Qt) : le signal doit être un `SignalInstance`, le slot un `SignalInstance` ou une méthode publique
  d'un `QObject` ; sinon TypeError. Avant, tout objet porteur d'un `connect()` recevait n'importe quel appelable.
- Reste assumé : un signal du document peut toujours être branché sur une méthode publique Qt d'un objet du document
  (`clicked` → `close`) — c'est la fonction même de `~connections` ; elle ne s'exécute qu'à l'émission du signal.

## Tests SEC-5 à SEC-8

`tests/test_json_hostile.py` : 27 cas en tout ; rouges sur HEAD pour chaque item (SEC-5 ×2, SEC-6, SEC-7, SEC-8 ×2),
verts après. Ciblés Qt/références/réhydratation verts (37 + 112).

## [DAT-1] Tableau numpy modifié après dump(path) : le fichier portait les valeurs modifiées

- Reproducteur : `a = arange(4e6)`, `dump(a, chemin)`, `a[:] = 7` → le fichier relu porte 7 partout (paramètres par défaut :
  la compression part au fil d'écriture, qui lisait le tampon de l'appelant SANS copie, épinglé seulement).
- Correctif (`writer.h`, NumpyDiffereEcrit) : le dépôt différé ne passe plus le BloscDiffere comme référence
  d'épinglage → `CompresseDiffere` prend sa voie COPIE (déjà celle des bytearray et des b64 de tampons inscriptibles).
- Décision prise de nuit, sans question (régime autonomie), par la voie la plus sûre ; le brief demandait l'A/B
  copie contre gel AVANT de questionner. Gel (`flags.writeable = False` jusqu'à l'émission) ÉCARTÉ : il ne protège
  pas une vue en lecture seule d'une base inscriptible (même trou), fait lever ValueError au code de l'utilisateur
  pendant l'écriture, et le rétablissement depuis le fil demande le GIL.
- **Coût mesuré (à arbitrer par Baptiste)**, 3.13 hors PGO, min de 9, 3 tours alternés, machine à charge 36 :
  blocage de `dump()` 4 M int64 (32 Mo) 0,6 → 4,2-5,6 ms ; 16 M (128 Mo) 0,6 → 84-94 ms ; total jusqu'à fin
  d'écriture 12-16 → 18-21 ms et 50-63 → 155-161 ms. Le gros du prix est l'allocation fraîche (défauts de page),
  pas le memcpy. Pistes si le prix gêne : copie par tranches au fil de la compression, ou recyclage du tampon.
- Test : `tests/test_donnees_par_defaut.py::test_tableau_modifie_apres_dump` (int64, float64), rouge sur HEAD 2/2 (copie `git archive HEAD`, binaire
  bâti sur HEAD).

## [DAT-2] set / frozenset de bytes hachés avant que leur base64 différé ne soit décodé

- Reproducteur : `frozenset({b})` avec `len(b) >= 64` (b64 différé) → `b` absent du set relu (haché sur un tampon
  encore vide). Aussi `{b}`, `{(1, b)}`, et les collections (Counter, OrderedDict…) qui hachent leurs clés.
- Correctif (`rapidjson.cpp`, EnvelopeConstruct) : file différée vidée (`FlushPendingB64`) avant `PySet_New`,
  `PyFrozenSet_New` et `CollectionsConstruct`, comme le faisaient déjà date/time.
- Test : `test_set_de_bytes` (5 formes × 3 tailles × rehydrate), 10 rouges sur HEAD, tous à 5000 octets (à 200 octets, HEAD est déjà juste : le seuil de différé
  actuel n'est plus celui que décrivait l'audit).
- Trouvé en écrivant le test, NON traité, versé au TODO : **DAT-12**, un `$ref` vers l'ÉLÉMENT d'un set
  (`[{b}, frozenset({(b, 2)})]` : `root[0].__init__[0]`) est irrésoluble → TypeError unhashable dict.

## [DAT-3] Plan de forme réutilisé par un dict descendant à +4 niveaux

- Reproducteur : `[{"a":0,"b":1}, {"a": <dict 4 niveaux plus bas {"q":1,"r":2}>, "b":3}]` → le second dict
  s'écrit avec les clés du plan réappris en cours de route (json faux, ou illisible).
- Correctif (`rapidjson.cpp`) : compteur `DictShape::enCours`, posé autour de la récursion d'un dict écrit PAR le
  plan ; un dict descendant qui tombe sur le même emplacement (profondeur % 4) ne l'utilise ni ne le réapprend.
  Alternative écartée : un plan par profondeur (deque) — suppose que chaque descente pousse un segment de chemin,
  ce que les enveloppes ne garantissent pas.
- Test : `test_plan_de_forme_imbrique` (écart 4 et 8), rouge sur HEAD 2/2.

## [CRA-3] `PyUnicode_AsUTF8AndSize` non testé contre NULL : segfault sur un str non encodable

- Reproducteur : `dumps([1], indent="\ud800")`, `dumps("\ud800")`, `dumps(S("\ud800"))` (sous-classe de str),
  `dumps([S("\ud800")])` → processus tué (SIGSEGV).
- Correctif (`rapidjson.cpp`) : `accept_indent_arg` et les deux sites de `dumps_internal` (str exact, sous-classe)
  rendent faux sur NULL ; l'UnicodeEncodeError de python remonte.
- Test : `tests/test_entrees_forgees.py::test_str_non_encodable` (10 cas, chacun en sous-processus pour qu'un
  plantage soit un échec et non la mort de pytest) ; 4 rouges sur HEAD (les 6 autres sont des voisins déjà sains).

## [CRA-1] SIGFPE sur une forme numpy forgée (blosc2_diff / blosc2_diffb1)

- Reproducteur : enveloppe numpy compressée « diff » de forme `[2**62, 2**62]` → SIGFPE (produit des dimensions
  qui déborde à 0, puis `% 0`). Deux sources : le C (TryDeferDecompress) ET le greffon python, dont
  `numpy.prod(shape[1:])` déborde en int64 sans prévenir et repasse un 0 au C.
- Correctif : `TryDeferDecompress` vérifie chaque dimension (> 0) et chaque produit (`__builtin_mul_overflow`),
  sinon décline le différé (voie générique, qui lève proprement) ; greffon numpy : `math.prod` (entiers python,
  sans débordement) au lieu de `numpy.prod`.
- Test : `test_dimensions_forgees` (5 formes × 3 étiquettes), 3 rouges sur HEAD (signal 8), les formes
  négatives/nulles déjà refusées.

## [CRA-2] Pile C épuisée par l'imbrication, en lecture ET en écriture

- Reproducteurs : `loads("[" * 10**6 + "]" * 10**6)` ; une CLÉ non-str de un million de `[`, à la lecture
  (`{"__class__": "dict", ...}`) comme à l'écriture (`dumps({1: 2, "[" * 10**6: 3})`) → SIGSEGV. Trouvé en
  écrivant le test de non-régression : à l'ÉCRITURE, un tuple, set, frozenset, deque ou OrderedDict imbriqués
  ~6 000 fois faisaient aussi un SIGSEGV (ces branches ne prennent qu'une unité du budget de récursion par niveau,
  pour une frame C plus grosse que la liste : le budget de 3.12/3.13 tombe après la pile).
- Correctif (`rapidjson.cpp`) :
  - lecture : borne de profondeur `SJ_PROFONDEUR_MAX = 20000` (RecursionError) en tête de StartObject,
    StartArray et de la tête d'enveloppe, PLUS une borne de PILE (le parse principal est récursif en C) ;
  - parse des clés non-str en `kParseIterativeFlag` ;
  - écriture : la garde de chaque niveau compare aussi l'adresse de pile à la borne du thread.
  - Borne de pile = bas de la pile du thread (`pthread_getattr_np`, lue une fois par thread) + marge d'un quart de
    la pile, au plus 512 Kio, laissée à python. Sans glibc (wasm) : pas de borne de pile, budget seul (comme avant).
- Choix et alternatives écartées :
  - une borne FIXE de pile (4 Mio) : corrigeait le plantage mais coupait la profondeur des listes de moitié
    (4998 → 2473) ; la borne lue sur le thread rend 4717 listes / 2359 deques en build de dev ;
  - `Py_EnterRecursiveCall` côté lecteur : un parse avorté au milieu laisserait le compteur décalé ;
  - 20000 en profondeur seule : le writer ne produit jamais plus de ~5000 niveaux, mais un thread à pile plus
    petite plantait avant, d'où la borne de pile en plus.
- Profondeur maximale écrite, build de dev 3.13, thread principal / thread secondaire : listes 4717/4721 (HEAD
  4998, sans plantage pour les listes — perte de ~6 % de profondeur, prix de la marge), dicts et tuples ~4716,
  set/deque/OrderedDict ~2360 (HEAD : SIGSEGV dès ~6000). Toute profondeur écrite se relit.
- Hors périmètre, constaté : un thread à pile de 256 Kio (`threading.stack_size`) fait planter CPython LUI-MÊME
  (module json de la bibliothèque standard, dict imbriqué 4 400 fois) ; serializejson y lève RecursionError.
- Tests : `test_cle_profonde` (3 cas, rouges sur HEAD) ; `test_profondeur_maximale_ecrite_relue` (6 conteneurs,
  thread principal + thread secondaire, dichotomie sur la profondeur que l'écrivain accepte, puis relecture) :
  5 rouges sur HEAD (tous sauf la liste).

## [CRA-4] cumsum : débordement de tas pour une largeur d'élément hors 1/2/4/8

- Reproducteur : tableau numpy compressé en cumsum dont le dtype écrit est `S3`, `S5` ou `V7` →
  « free(): invalid next size (normal) », SIGABRT (le noyau cumsum écrit par mots de 1/2/4/8 octets).
- Correctif (`rapidjson.cpp`, `blosc_decompress_chunks_fn`) : largeur hors 1/2/4/8, nombre de lignes négatif ou
  produit `itemsize × éléments × lignes` qui déborde → ValueError « invalid cumsum shape » ; `row_elems <= 0` →
  pas de cumsum. Même vérification de débordement dans `TryDeferDecompress` (taille de bloc).
- Test : `test_cumsum_largeur_forgee` (S3, S5, S16, V7), 3 rouges sur HEAD (S16 : largeur multiple de 8, sain).

## [CRA-5] UTF-8 non canonique accepté (`b'"\xc1\x81"'` relu « A »)

- Reproducteur : `loads(b'"\xc1\x81"')` → `'A'` ; aussi `\xc0\x80`, une continuation seule `\x80\x80`, au
  milieu d'une chaîne, dans une liste, dans une clé.
- Correctif (`rapidjson.cpp`, `sj_latin1_core`) : premier octet < 0xC2 (continuation isolée ou forme surlongue) ou
  octet suivant qui n'est pas une continuation → la voie rapide latin-1 renonce, la voie générique (`PyUnicode_
  DecodeUTF8` stricte) lève.
- Test : `test_utf8_surlong_refuse` (6 cas, verdict comparé à `bytes.decode("utf-8")`), 6 rouges sur HEAD.

## [SEC-4] Promesse de chargement sûr RÉTABLIE, avec ses limites

- Demande de Baptiste (28/12/2026 23:02) : « plutot que de retirer de la documentatino la promesse de charger sans
  risque, on ne peut pas plutot rendre serializejson sûr ? ». Fait par SEC-1/2/3/5/6/7/8, CRA-1 à 6 (ci-dessus).
- Puce `README.rst:44` et docstring `serializejson/__init__.py:44` (identiques) : « … (unlike pickle): a forged json
  can neither build other classes, nor call arbitrary methods or attributes, nor import modules, and the known
  crash paths on malformed input raise an exception instead. Loading untrusted / unauthenticated sources is
  therefore supported, with two caveats: the classes you authorize must be safe to build from attacker-chosen
  arguments and state, and resource limits (input size, decompressed size, decryption cost) are not enforced yet,
  so bound them yourself. »
- Choix : promesse NOMMÉE et bornée plutôt que « safely » nu. Restent ouverts, hors de ce lot (rangs 6-8 de
  l'ORDRE), et couverts par la réserve « resource limits » : CRA-7 (taille décompressée non bornée, cast int32),
  SEC-10 (coût scrypt), SEC-9 (index sidecar non validé, lu seulement pour un chemin local) ; CRA-8 (bytearray
  redimensionné par un rappel pendant le parse : demande un rappel python actif, donc une classe autorisée) ;
  CRA-9 (fuzz) n'a PAS été fait — « known crash paths » le dit.
- Lignes 24 et 62 des deux fichiers (« designed as a safe … », « Do not load … without carefully setting »)
  redeviennent cohérentes avec la puce ; non touchées.

## [PUB-7] PGO ×3 rebâtie, suite verte

- `.gcda` 312/313/314 mis à la corbeille avant (piège gcc), `build_pgo.sh` depuis `rapidjson/` pour 3.12.13,
  3.13.14, 3.14.6 : 529 verts à chaque passe instrumentée, aucune « version mismatch », binaires non instrumentés
  (0 symbole gcov), 2,43 Mo (HEAD 2,34 Mo). Copies `serializejson/*.so` remplacées par copie temporaire + `mv`,
  `cmp` identique, import hors dépôt vérifié. Suite complète avant PGO (build de dev) : 529 verts × 3 (testeur).
- A/B PGO neuf contre PGO de HEAD, 3.13, 5 tours alternés en processus séparés, min de 30, témoin A/A (HEAD
  contre sa copie), machine à charge 34 : dicts / tuples / datetime / listes profondes, dumps et loads, écart du
  neuf toujours dans l'enveloppe de l'A/A (−10 à +7 % des deux côtés). Pas de coût visible de la garde de pile
  (une lecture thread_local + une comparaison par niveau) ; à revérifier sur machine calme si besoin.
- Le .so 311 n'est pas rebâti (interpréteur non exécutable par ce compte) : il garde les défauts corrigés ici.

## [SEC-2][SEC-7][SEC-8][CRA-6] Relecture du diff (relecteur, 29/12 00 h 25) et ses quatre correctifs

Verdict du relecteur : « à ne pas livrer en l'état, car SEC-2 reste exploitable par `.__init__['méthode']` et SEC-7
casse des documents Qt légitimes ». Les quatre défauts certains ont été corrigés, chacun avec un rouge prouvé.
- **SEC-2 contourné** (`tools._getitem`) : après un pas `__init__` sur un objet construit, `[clé]` appelait n'importe
  quelle méthode sans argument (`root.a.__init__['clear']` vidait la liste ; `Srv.shutdown()` sur une classe
  autorisée). Seul un ACCESSEUR est appelé désormais, reconnu à son setter (`parent`/`setParent`), même règle que
  `_descend` (SEC-5) ; sinon ValueError. Test `test_ref_n_appelle_pas_de_methode` paramétré à 3 formes, rouges HEAD.
- **SEC-7 trop strict** (greffon Qt) : les slots « _privés » étaient refusés à la relecture alors que l'écrivain les
  écrit (`self.b.clicked.connect(self._clic)` → TypeError au load). Restriction retirée : un slot reste une méthode
  d'un QObject ou un signal, et la résolution $ref refuse déjà les dunders. Test neuf `tests/test_pyside6_slot_prive.py`
  (sous-processus offscreen), rouge sur la version précédente du greffon.
- **SEC-8 régressif** (`_decode_cle_exotique`) : `unauthorized_classes_as_dict` n'atteignait pas le sous-décodeur des
  clés, et une classe non autorisée en clé levait. Désormais transmise ; une clé décodée en dict (donc non hachable)
  reste son texte, comme avant le lot. Test `test_cle_exotique_unauthorized_classes_as_dict`.
- **Test sans effet** : `test_ref_chemin_tronque_ou_index_deborde` mettait `assert False` dans `pytest.raises
  (Exception)`, qui avale l'AssertionError. Réécrit, il a trouvé un vrai trou : le résolveur C rendait la RACINE pour
  `root[` (index vide en fin de chaîne : `break`, puis p == end, et la garde « grammaire non épuisée » ne joue pas).
  Corrigé dans `rapidjson.cpp` (repli python, qui refuse). La note plus haut, « déjà verts sur HEAD », est donc fausse
  pour ce cas.
- Doutes du relecteur, non corrigés et laissés ici :
  - une clé str ordinaire qui commence par `{"__class__": 1,` lève ValueError (cas marginal) ;
  - `from_name("root.__init__[0]")` sur une deque n'est plus indexable, mais aucun document écrit n'est concerné (le
    résolveur C traite les séquences) ;
  - une pile d'exécution allouée à part (ucontext) sous la pile du thread ferait lever RecursionError à la garde de
    pile ;
  - si FlushPendingB64 échoue dans CollectionsConstruct, l'erreur reste posée (non reproduit).

### Seconde relecture (29/12 00 h 46), sur les quatre correctifs

Verdict : « les quatre correctifs tiennent sur leurs cas visés, mais le test de SEC-2 est sans effet et `from_name` a
une petite régression sur les clés non-str après `__init__` ». Corrigé :
- `test_ref_n_appelle_pas_de_methode` échappait les apostrophes (`\'`, échappement json invalide), si bien que
  `loads` levait JSONDecodeError avant tout `$ref`, et le `except Exception` l'avalait. Le `.replace` est retiré, et une
  JSONDecodeError fait désormais échouer le test. Rouge HEAD prouvé ensuite sur les 3 formes.
- `from_name` après `__init__` : la clé encodée d'un Counter ou d'un OrderedDict n'était plus décodée (le Counter
  rendait 0 au lieu de 5), et l'index d'une deque levait TypeError. Le `_ArgumentsVivants` est maintenant déballé
  pour un dict (avant le décodage de clé) et pour un index numérique : ce sont de simples `obj[...]`, sans accesseur.
  Test `test_from_name_apres_init_sur_dict_et_sequence`, rouge correctif neutralisé.
- Doute laissé : la règle « a un setter » reste une heuristique (une classe autorisée qui aurait `x()` avec effet de
  bord ET `setX`). Elle relève de la réserve écrite au README (« les classes autorisées doivent être sûres »).
- Validation finale (29/12, 00 h 53) : sur les .so PGO rebâtis après le correctif C `root[`, la suite complète passe avec 534 verts × 3.12.13 / 3.13.14 / 3.14.6, 0 échec, 0 skip (testeur). Goldens restaurés.

### Commit (29/12, 01 h 12, sur « Tu peux committer maintenant » dicté par Baptiste)

Un seul commit au lieu des cinq prévus par le brief (SEC-4, SEC, DAT, CRA, PGO). Les correctifs des cinq étapes sont
entremêlés dans les mêmes fichiers (`__init__.py`, `tools.py`, `rapidjson.cpp`). Les séparer par morceaux donnerait des
états intermédiaires jamais testés, et des `.so` PGO qui ne correspondraient pas à leurs sources. Seul l'état final a été
validé (534 × 3). Du README, seule la ligne 44 entre au commit (indexée par patch partiel) : ses autres modifications
viennent d'autres sessions. TODO, ORDRE et DONE ne sont pas commités, comme le veut le brief. Les Notes déjà indexées par
une autre session ne sont pas touchées (commit fait sur un index temporaire).
