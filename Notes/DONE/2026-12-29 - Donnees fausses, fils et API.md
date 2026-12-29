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
