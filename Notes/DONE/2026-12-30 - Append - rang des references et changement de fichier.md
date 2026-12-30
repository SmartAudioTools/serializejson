# 2026-12-30 — API-16, API-17 — W13

Trouvés par W13 en relisant API-14/API-15 puis en testant API-16 ; préexistants (exécutés sur 3bce493 ou sur 8b8ba97).

## Défauts

- API-16 : `append` d'un objet Qt connecté, 2e maillon : la connexion s'écrivait `root.change['int']` au lieu de `root[1].change['int']`, et `load` échouait. Même chose sans Qt pour une `Reference` en argument de construction.
- API-17 : avec un même `Encoder`, `append(x, a)` puis `append(y, b)` sans `close()` laissait `a` à `[\n\t` (élément perdu), et `close()` levait EBADF. Un chemin égal mais d'un autre objet `str` faisait lever « can append only to serialized lists ».

## Corrections (Python seul)

- Rang inconnu (fichier déjà rempli) : le C réécrit le maillon quand il a composé un `$ref` lui-même ; les chemins demandés par le Python (`json_path_from_id`, `_get_path`) ne levaient pas ce drapeau. `_append_ref_relatif` le lève. Rang connu : `_get_path` part du rang `_append_maillon`, posé le temps du maillon.
- Écarté : compter les maillons à chaque ouverture (balayage du fichier payé par tous les appends) ; lever le drapeau dans le C (reconstruction PGO pour la même chose).
- Changer de fichier termine la liste précédente (`_termine_append(leve=True)`), et relève ses erreurs au lieu de les réduire à un avertissement. Un `str` égal désigne le même fichier, tant que la liste est ouverte et que le chemin absolu est le même.
- Fichier retrouvé vide ou absent après un `close=True` (rotation) : le rang repart de zéro. Avec le même objet `str`, l'ancien rang restait et le document était illisible (préexistant).
- Relecture : deux régressions de la première version corrigées (rang gardé pour un chemin égal après fermeture ; index impossible d'un flux quitté qui faisait échouer l'append suivant), plus un chemin relatif après `chdir`. Un test pour chacune.
- Coût : la première version coûtait environ 0,7 µs par append (15 %). Seul le rang est maintenant posé, formaté à la demande : 4,47 à 4,93 µs contre 4,35 à 5,70 µs pour le témoin (temps processeur, minimum de 15 séries, 5 passes, machine chargée).

## Vérification

- `tests/test_append_connexions.py` : PySide6 et PyQt6, fichier absent, vide ou déjà rempli, avec et sans indentation, dump après append, alternance de deux fichiers (chemins et fichiers ouverts), fichier remplacé, flux quitté, chemin relatif. 15 tests, 13 rouges sans le correctif ; les 2 autres gardent contre les régressions de la première version.
- Suite complète avec API-14, API-15, API-16 et API-17 : 789 réussis, 1 sauté, en 3.12.13, 3.13.14 et 3.14.6.

## Reste

- API-18 (TODO) : l'itération ne résout pas un `$ref` en argument de construction, même après un simple `dump`.
- DAT-21 (TODO) : une exception au milieu d'un `append` laisse un maillon à moitié écrit, et la suite réussit sans erreur sur un document illisible. Préexistant avec le même objet `str` ; API-17 l'étend aux chemins égaux, qui levaient avant.
