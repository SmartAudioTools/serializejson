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
