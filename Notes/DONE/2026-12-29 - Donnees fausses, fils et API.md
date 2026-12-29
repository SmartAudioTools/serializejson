# 29/12/2026 — Données fausses (rang 6), Worker 7

Demande (brief `serializejson_essais/equipe/briefs/Worker_7.md`, choisi par Baptiste le
29/12/2026 09:18, option « Rangs 6-8 du cœur ») : « DAT-4..11, FIL-*, API-*, CRA-7/8, SEC-9
sur __init__.py, tools.py, plugins, rapidjson.cpp ; un seul worker dessus ».

État : cinq items du rang 6 corrigés (DAT-4, 5, 6, 7, 12), DAT-11 essayé puis retiré. Restent DAT-8, DAT-9, DAT-10 et les
rangs 7-8 (FIL-*, CRA-7/8, SEC-9, API-*) : non attaqués (contexte de la session épuisé).

Tests : `tests/test_donnees_fausses.py` (43 cas). Rouge sur le binaire et les sources
commités : 19 échecs DAT-4/DAT-5 relevés d'abord, puis DAT-6, DAT-7, DAT-12 rouges un par
un avant correctif ; DAT-11 rouge avec `serializejson/__init__.py` remisé (`git stash`),
vert rétabli. Vert : 43/43 en 3.13 sur build de développement (non PGO).
Suite complète ×3 après tous les correctifs (builds de développement, `testeur`, 09:40) :
Sans DAT-11, sur les .so PGO (10:10) : 576 passed, 0 échec en 3.12.13, 3.13.14 et 3.14.6, goldens restaurés. Auparavant, suite 3.13 avant le dernier correctif : 4 échecs + 7 erreurs, dont
`test_balayage_C_identique_au_python` (causé par DAT-5, corrigé ensuite) ; les échecs
PySide6 (connexions, qobjects, slot_prive, application) sont à confronter à la base — à
faire par `testeur` sur 3.12/3.13/3.14 avant commit.

## DAT-4 — numpy en ordre d'octets inverse écrit faux
Reproduit (3.13) : `>i4 [1,2,3]` → `[16777216, 33554432, 50331648]`, `>f8` → dénormaux,
`>u2` → `[256,512,768]`. Cause : `write_buffer_rows` ignorait le préfixe du format
(`>q`, `>d`) et lisait les octets en natif ; `l` sans préfixe vs `<l` (taille standard).
Correctif (`rapidjson.cpp`) : `sj_code_buffer_par_taille` ramène le code à la taille réelle,
un format `>`/`!` sur machine petit-boutiste est recopié permuté dans un tampon PyMem puis
écrit par `write_buffer_rows_natif` (l'ancien corps). Alternative écartée : refuser la voie
C pour ces dtypes (repli python plus lent, et le défaut restait pour d'autres appelants).

## DAT-5 — clé contenant `']`
Reproduit : clés `a']b`, `\']`, `']` partagées → $ref irrésoluble. Règle d'échappement
unique : dans `['…']`, `\` devient `\\` et `']` devient `\']`. Producteurs : `path_tracker_string`
(C), `indexscan.h` (`sj_chemin_cle`, deux sites), python (`indexation.chemin_cle`, utilisée par
`_searchSerializedParent` et le balayage d'index python ; `_SEGMENT` reconnaît `\'`). Lecteurs :
C (~1674) et `tools.from_name`. Compat : un `\` n'échappe que devant `\` ou `'`, les anciens
json à antislash brut se relisent. Défaut voisin trouvé : `from_name` PERDAIT le caractère
échappé (clé à antislash déjà cassée), corrigé.

## DAT-6 — complex/range/slice sans segment de chemin
Reproduit : `[slice(d, f), d, f]` → `relu[1] is relu[0].start` faux. Correctif : segments
`.__init__[i]` comme le tuple ; lecteur : `tools._arguments_natifs` donne (start, stop, step)
ou (real, imag) derrière `__init__`.

## DAT-7 — $ref écrit dans le texte d'une clé tuple
Reproduit : `{"avant": p, (p, 3): …}` → « avant » devient `$ref root[0]` (chemin de la clé).
Le plan d'attributs consultait et remplissait le mémo même avec `memoContainers` coupé par
`sj_cle_native`. Correctif : find/emplace du plan gardés par `memoContainers`.

## DAT-11 — RETIRÉ avant commit
Écriture à côté puis renommage codée (rouge/vert prouvés), puis retirée sur la relecture :
deux dumps en vol vers le même chemin laissent l'ANCIEN gagner (5/5 avec index sidecar),
FIFO et fichiers spéciaux remplacés, dossier en lecture seule / nom long en échec, fichier
0o444 écrasé, rename() C sans compte rendu d'erreur, Windows. Le remède demande une
conception (voisin pour fichier ordinaire seulement, dumps sérialisés par chemin, erreur
remontée) : rendu au TODO [DAT-11] avec ces constats ; essai gardé dans
`serializejson_essais/equipe/w7/__init__avec_DAT11.py`.

## DAT-12 — $ref vers un élément de set
Reproduit : tout $ref visant l'intérieur d'un set/frozenset est irrésoluble (« set object is
not subscriptable » ou dict non hachable). Correctif côté écrivain (piste de l'audit) :
`PathTracker::sousEnsemble` compté autour des éléments ; sous un set, rien n'est inscrit au
mémo (macro, plan, `__dict__`, `encoder_memo_state_dict`) mais les $ref SORTANTS restent
(`test_ref_sortant_d_un_set_garde`). Coût : un objet partagé entre un set et ailleurs est
écrit deux fois si le set vient d'abord.

## Relecture (relecteur, 29/12 09:55)
Défauts hors DAT-11 confiés au TODO : [DAT-13] ancien json à clé finissant par `\` ou
contenant `\\` visée par un $ref (l'échappement de DAT-5 change sa lecture ; piste : repli
sur le texte brut) et `json_path()` non échappé ; [DAT-14] objet cyclique dans un set →
RecursionError (avant : $ref illisible). Vérifiés sans défaut : DAT-4 (libérations sur tous
les chemins), équilibre de sousEnsemble et des segments DAT-6, cohérence des producteurs.

## Fonctions neuves (règle « l'existant d'abord »)
`sj_code_buffer_par_taille`, `write_buffer_rows_natif` (découpe de l'existant),
`sj_chemin_cle` / `indexation.chemin_cle` (rien n'échappait les clés), `_arguments_natifs`,
Relevés faits moi-même (> 3 commandes) pour lire le
code avant correction : lectures à modifier ensuite, pas des relevés purs.

## PGO et A/B
PGO ×3 rebâtie 09:50 puis 10:05 sans DAT-11 (gcda mis à la corbeille avant) : .so 312/313/314 ≈ 2,39 / 2,39 / 2,46 Mo.
A/B écriture 3.13, PGO neuf contre .so commité, processus alternés base/neuf/base (témoin
A/A), trois tours, charge 18-26 (`serializejson_essais/equipe/w7/ab_ecriture.py`, `.log`) :
médianes neuf ≤ base sur les 4 cas (objets, dicts-listes, sets, numpy en lignes) ; l'écart
A/A atteint 20 % : seule conclusion tenable, pas de régression visible. Lecture non mesurée
(seul le résolveur de chemins `$ref` y change, hors chemin chaud).

## Rang 7 — fils et robustesse (W7, 29/12 après-midi)

Tests neufs dans `tests/test_fils.py`. Chaque test a été vu ROUGE sans son correctif (fichier
remisé puis rebâti), puis VERT avec. Seule exception : FIL-3, voir plus bas.

- **FIL-6** `_attend_chiffres` : l'élément était retiré de la file avant la levée, donc un
  second fil n'attendait pas le chiffrement en vol. Désormais on parcourt une copie, on attend
  chaque futur, et seul le fil qui retire l'élément rend l'erreur.
- **FIL-1** fork pendant une écriture en vol : l'enfant se bloquait sur des fils qui
  n'existent pas chez lui. `enVolApresFork` (C, `pthread_atfork`) remplace l'état par un neuf
  et abandonne l'ancien sans le détruire (ses mutex sont peut-être tenus).
  `os.register_at_fork` vide de même la file de chiffrement.
- **FIL-2** une `std::bad_alloc` ou une `std::system_error` (spawn d'un fil) terminait le
  processus. Toutes les méthodes passent maintenant par `sj_garde`/`sj_garde_kw`, et `__call__`
  par un try qui donne MemoryError ou RuntimeError. Les spawns de fils échoués se replient sur
  l'exécution en place. Limite : une exception déroulée en plein encodage peut laisser des
  compteurs de récursion ou des références non rendues ; c'est préféré à std::terminate.
- **FIL-3** non reproduit (clé de 100 Mio sous RLIMIT_AS, rendu exact). Correctif défensif :
  `agrandit` lève bad_alloc au lieu de rendre un tampon trop petit.
- **FIL-5** `mtScratch` est désormais emprunté pour la durée de l'appel. Un second fil prend
  un brouillon neuf. Le rouge était 4 fils sur un même Encoder avec des listes de 200 000
  flottants, qui donnaient des textes faux.
- **FIL-7** `id_to_path` garde l'objet par référence faible quand c'est possible : l'entrée
  part à sa mort, et un id réutilisé n'hérite plus du chemin.
- **CRA-7** une trame blosc annonçant `nbytes > INT32_MAX` donnait SystemError (taille
  négative). Elle est maintenant refusée comme trame corrompue, et le total est borné.
- **CRA-8** `Decoder()(bytearray)` parsait sans exporter le tampon : un rappel qui
  redimensionnait le bytearray le libérait sous le parseur. Le tampon est désormais exporté
  (le redimensionnement lève BufferError). `rapidjson.loads` copiait déjà et n'était pas touché.
- **SEC-9** des bornes d'index inversées ou hors du fichier lisaient TOUT le document
  (`f.read(négatif)`) : elles lèvent maintenant `IndexDecale`. Le dégonflage est borné à
  1024 × la taille du bloc + 1 Mio, au lieu de 2 Gio. Le sidecar est écrit dans un fichier
  temporaire puis renommé (POSIX ; écriture directe gardée sous Windows).
- **FIL-4** non fait : il faut une refonte (serialize_parameters est lu par le C ; le rendre
  propre à chaque fil change son accès dans les greffons). Laissé au TODO.

Alternative écartée pour FIL-5 : un verrou par Encoder, qui aurait sérialisé les appels
concurrents alors qu'un brouillon par appel ne coûte qu'une allocation dans le cas concurrent.
Pour CRA-8, la copie du bytearray, écartée parce qu'elle coûte une copie pleine.

Relecture du rang 7 (relecteur, 9 constats), suites :
- 5 spawns de fils restants (rendu des nombres, b64 différé, blosc_decompress_chunks, diff,
  cumsum) : repliés à leur tour. Avec vol de travail, on arrête les spawns et le fil appelant
  fait le reste. Avec des tranches fixes, la tranche d'un spawn raté se fait sur place.
  Essai `serializejson_essais/equipe/w7/fil2_nproc.py` (RLIMIT_NPROC = 1) : core dump avec le
  .so commité, rendu exact avec le neuf.
- Exception rattrapée sans le GIL (levée entre Py_BEGIN/END_ALLOW_THREADS) :
  `sj_exception_cpp` reprend l'état du fil (`PyGILState_GetThisThreadState`) comme
  Py_END_ALLOW_THREADS l'aurait fait.
- `do_fd_encode` : une exception du corps n'abandonne plus l'écrivain. Elle devient ENOMEM et
  l'écrivain se termine par la voie normale (MemoryError rendue).
- La vue du bytearray (CRA-8) est rendue par RAII, même si une exception traverse. Le
  `.tmp<pid>` du sidecar est retiré si l'écriture échoue.
- Tests resserrés : CRA-7 exige « corrupted blosc chunked payload » ; dans le test du fork,
  une erreur de l'enfant échoue aussi.
- Non corrigé, limite écrite plus haut : les références et les Py_LeaveRecursiveCall sautés
  quand une exception C++ traverse l'encodage (fuite de l'Encoder dans ce cas rare).

Vérification du rang 7 : PGO ×3 (« PGO terminé », .so de 2 472 336 / 2 472 472 / 2 472 432
octets), puis 586 tests verts en 3.12.13, 3.13.14 et 3.14.6, goldens propres
(`serializejson_essais/equipe/w7/pgo_et_suite.log`). A/B d'écriture 3.13 contre le .so de
dd136be, alterné base/neuf/base, charge ≈ 24 : sans épinglage, numpy_lignes sort à +6 à +15 %
alors que 75 % de son temps est dans `ReprDouble`, que le rang 7 ne touche pas
(`ab_rang7.log`). Épinglé sur un seul cœur (`taskset -c 2`, processeur hybride P/E), le neuf
reste dans l'écart A/A sur les quatre cas (`ab_rang7_epingle.log`) : pas de régression
établie. L'écart non épinglé est attribué à l'ordonnancement ou au placement PGO ; à
revérifier au rebuild suivant (piège du CLAUDE.md).

## Bilan W7 (29/12, 14 h 20)

Rang 6 commité en dd136be, rang 7 en b3dfc60. Laissés au TODO : DAT-11 (essai retiré après les
défauts relevés à la relecture), DAT-8, DAT-9, FIL-4 (refonte de serialize_parameters par fil),
et les défauts neufs DAT-13 et DAT-14. Rang 8 (API-1..7 avec la décision API-7, DAT-10) : sur
décision de Baptiste (« Au Superviseur »), repris par le Superviseur pour un worker neuf.

## Rang 8 — API python et greffons (W8, 29/12 après-midi)

Demande : Baptiste, 29/12 09:18, option « Rangs 6-8 du cœur » (« DAT-4..11, FIL-*, API-*, CRA-7/8,
SEC-9 … ; un seul worker dessus ») ; vers 14 h 20, rang 8 confié à une session neuve (W8).
Tests neufs : `tests/test_api_python.py` (16 cas), tous ROUGES avant correctif (13 échecs relevés
le 29/12 14 h 30 sur 3.13, DAT-10 rouge jusqu'au rebuild), verts après.

- **API-1** `loads(json, iterator=True)` levait « not yet able to load_iter on NoneType » (le json
  n'était jamais passé). Correctif : le json se décode en entier, ses éléments sont rendus un à un,
  racine non-liste rendue seule (même forme que l'itération d'un fichier, vérifiée sur un dump de
  `{'a': 1}` et de `5`). `obj` + `iterator=True` (load et loads) : ValueError au lieu d'être ignoré.
  Écarté : itération maillon par maillon d'une chaîne — `_json_object_file_iterator` est un
  `io.FileIO`, l'étendre aux octets en mémoire est une refonte sans gain RAM (la chaîne est déjà
  entière en mémoire).
- **API-2** `add_jsonpath=True` : `loaded._jsonpath = …` levait AttributeError sur une racine dict,
  liste ou scalaire chargée depuis un chemin (`Decoder.load`, et voie chiffrée). Correctif :
  `_pose_jsonpath`, qui ne pose l'attribut que si l'objet l'accepte ; le chemin reste tenu par
  `_retiens_chemin` (existant). Fonction neuve : deux sites identiques, la garde ne double rien.
- **API-3** `_get_recognized_classes_dict` : `instanceVide.__dict__` levait sur une classe à
  `__slots__` seuls, `slots_from_class(class_)` sur une classe donnée par son nom (str). Correctif :
  `getattr(…, "__dict__", ())` et `slots_from_class(classToRecClass)`.
- **API-4** `clear()` : AttributeError `fp` sans fichier, rien n'attendait les écritures en vol, l'ancien
  fp ouvert par un append n'était pas fermé, un file-like n'était pas rembobiné. Correctif :
  `_attend_ecritures()` (existant) avant la troncature, fermeture de l'ancien fp s'il est ouvert sur le
  même chemin, `seek(0)` + `truncate(0)` d'un file-like (pris à `self.file`, sinon à l'ancien fp),
  ValueError claire sans fichier.
  Relevé au passage, préexistant, hors rang : `append()` sans `close()` puis destruction de l'encodeur
  perd les maillons (fichier « [\n\t ») → TODO Corruption [DAT-15].
- **API-5** `dumps(module)` : ModuleType était inscrit sous `serializejson_function` (AttributeError
  `__module__`) ; `serializejson_module` (morte) écrivait l'état du module, qu'aucune voie de lecture
  ne reconstruit. Correctif (avis du Superviseur : pas de format neuf sans besoin attesté) : TypeError
  claire « cannot serialize module 'm' », comme pickle. Écarté : écriture par nom
  (`{"__class__": "module", "__init__": "json"}`) = format et voie de lecture neufs, à rouvrir si
  Baptiste veut les modules.
- **API-6** `plugins/module_name.py` : son `import module_name` importait, au chargement des greffons,
  tout `module_name.py` du sys.path. Le fichier est GARDÉ (docs_source/index.rst:405 en fait
  l'autofunction de `XXX_serializejson`) ; seuls son import et son import dans `plugins/__init__.py`
  sont retirés. Test : un `module_name.py` qui lève SystemExit placé en tête de sys.path.
- **DAT-10** (C++) voie `MM_SORT_KEYS` + `MM_COERCE_KEYS_TO_STRINGS` : `Py_CLEAR(coercedKey)` à
  chaque tour alors que `DictItem` gardait le tampon UTF-8 de la clé → use-after-free,
  `{2:1,3:2,4:3}` écrit `{"4":1,"4":2,"4":3}`. Correctif : les clés converties sont confiées à
  `SjOwnedRefs` (gardien existant) jusqu'à la fin de l'écriture. Non atteint par l'API serializejson
  (MM_ONLY_DICTS), seulement par `rapidjson.dumps` direct.
- **PGO ×3 et suites** (testeur, 29/12 14 h 55) : .so 3.12 2 410 144 o, 3.13 2 410 112 o, 3.14
  2 476 440 o (non instrumentés), copies `serializejson/*.so` par cp + mv ; 602 passés, 0 échec sur
  3.12.13, 3.13.14 et 3.14.6 (`SmartPython-3.14.6_2026-07-26` existe le 29/12) ; goldens intacts. Les
  logs n'ont pas de ligne « copying » : la preuve que les .so portent le correctif est le test
  DAT-10, rouge avant rebuild et vert dans les trois suites. gcda passés à la corbeille (dont un 310).
- **API-7** greffon `plugins/pickle_PyQt5_PySide2.py`, importé d'office, remplaçait le `__reduce__` de
  QPen, QBrush, QPolygon(F), QSpinBox, QCheckBox, QLineEdit, QPlainTextEdit, QWidget dans toute
  l'application (widgets réduits à `type(obj),()` : état perdu sans erreur ; typo `__reduce`).
  Relevé (releve) : aucun usage hors de ses deux tests ; le json a ses propres fonctions pour ces
  neuf classes (80 tests Qt verts sans lui). Baptiste, 29/12 15:06 : codé pour « pouvoir rebasculer
  sur pickle plus tard » ; 15:09 : « laisse tomber le greffon pickle, on reviendra jamais dessus ».
  RETIRÉ : greffon et `tests/test_qt_pickle_plugin.py` à la corbeille + `git rm --cached`, import
  ôté de `plugins/__init__.py`, deux lignes ôtées de `tests/test_qt_plugins_fallback.py`. Écartés :
  opt-in (recommandé avant la réponse de Baptiste), garder d'office. Suite 3.13 : 592 passés
  (602 − les 10 tests du greffon). `SmartFramework/serialize/migre_dat_vers_paquet.py` cite encore
  son nom dans une regex de migration des anciens imports : sans effet, autre dépôt.
  Relevé au passage : QBrush écrit sans son état en json → TODO [API-10].
- **Relecteur** (29/12 15 h 12) : un défaut, `loads(..., iterator=True, numpy_array_from_list=True)`
  rendait la racine liste en UN tableau (fichier : élément par élément). Corrigé (ndarray 1D →
  `tolist()`, sinon sous-tableaux) ; test paramétré loads == load sur 3 formes ; 595 passés (3.13).
- **DEP-6** (commit séparé, feu vert du Superviseur 15:21 « seul dans le dépôt ») : `.gitattributes`
  `* text=auto eol=lf`, binaires nommés (`*.so`, images, polices, `.ods`, …) et
  `tests/age_testdata/** -text` (vecteurs à octets exacts). 69 fichiers CRLF/mixtes (37 `.h`
  rapidjson, html/css/js de docs/, rst dont CHANGELOG et LICENSE, 2 `.rtf` texte ; les 34 `.rtf`
  vus binaires par git restent intacts) convertis dans l'arbre de travail PUIS `git add
  --renormalize .` : 0 fichier CRLF suivi, diff `--ignore-cr-at-eol` vide hors TODO. Version lue
  depuis CHANGELOG : `b'Version 0.4.0'` sans `\r`. 595 passés × 3 (3.12.13, 3.13.14, 3.14.6), goldens
  intacts. Écarté : forcer `*.rtf text` (RTF à images embarquées vus binaires, risque de corruption).
- **API-8** (consigne du Superviseur 15:29 : enchaîner API-8 et API-9) : le greffon array écrit
  désormais un tableau `'w'` (3.13+) en texte comme `'u'` (`["w","coucou"]` au lieu de bytes b64 qui
  dépendaient de la taille de wchar) ; l'objet de test prend `'w'` quand `array.typecodes` le connaît.
  Avertissements de la suite : 16 → 3 (3.13, 3.14), plus aucun « 'u' type code ». 595 × 3 verts,
  goldens intacts. Un document `["u", …]` se relit toujours (3.13). Écarté : réécrire `'u'` en `'w'`
  à l'écriture (illisible avant 3.13). Reste consigné : lecture de `'u'` sous 3.16 [API-11].
- **API-9** (en partie) : `_get_getters/_get_setters/_get_properties` acceptent le dict documenté
  (le second `if` en faisait un TypeError) ; `setstate(order=…)` dépile par `state.pop(attribut)`
  (`popitem(attribut)` levait TypeError) ; les trois « %s is not a valid path » nomment le chemin ;
  7 `except:` nus → `except Exception:` (tools ×4, builtins, `__init__` ×2 ; KeyboardInterrupt n'est
  plus avalé). Tests `test_api9_*` (5 cas). 600 passés × 3 (3.12.13, 3.13.14, 3.14.6), goldens
  intacts. Le reste (greffon Qt, doublons, `__version__`, image_conversion) est consigné [API-12] :
  ce sont des changements de comportement qui demandent chacun un essai Qt.
- **Relecteur API-8/9** (15 h 39) : le setter de groupe (`setters={("a","b"): …}`) était rappelé
  pour chaque membre (marque `[attribut]` au lieu de `[k]`) et, sous `order`, levait KeyError sur le
  membre déjà dépilé (reproduit par le relecteur). Corrigé : marque par membre, membres dépilés avec le
  groupe, membre absent de l'état sauté dans la boucle `order`. Test paramétré (order None, a-b, b-a :
  un seul appel). 603 passés × 3, goldens intacts.
