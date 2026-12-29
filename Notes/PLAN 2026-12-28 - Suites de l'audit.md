# Plan — suites de l'audit du 27/12/2026

Baptiste, 28/12/2026 12:33 : « il faudrait faire un plan et un liste de fichier TODO par thèmatique, puis un TODO
urgence avec les items par ordre décroissant d'urgence ».

Source : `Notes/AUDIT 2026-12-27 - Audit complet du depot.md`. Les items sont répartis dans 8 TODO thématiques
(`Notes/TODO/`), soit 69 identifiants ; l'ordre d'urgence est dans `Notes/TODO/ORDRE des TODO par urgence.txt`.

## Décision préalable (Baptiste)

Le durcissement du décodage (SEC-1 à SEC-3, SEC-5 à SEC-7) change des comportements : `type` cesse d'être autorisé
par défaut, `$ref` ne désigne plus que des objets du document, plus aucun appel de méthode nommée par le json. La
mémoire du dépôt pose « API intouchable : au rapport, pas au code » : il faut ton accord sur ces trois règles avant
de coder. SEC-4 (retirer « safely load untrusted » du README) peut se faire tout de suite.

## Étapes

| Étape | Items | Taille | Préalable |
|---|---|---|---|
| 1. Tests rouges des bloquants | PUB-2 (un test par bloquant, rouge sur adcdedf) | S | — |
| 2. Promesse de sécurité retirée | SEC-4 | S | — |
| 3. Données par défaut | DAT-1, DAT-2, DAT-3 (+ A/B de coût de DAT-1) | M | étape 1 |
| 4. Plantages C | CRA-1 à CRA-6 | M | étape 1 |
| 5. Durcissement du décodage | SEC-1, 2, 3, 5, 6, 7, 8 | M-L | décision de Baptiste |
| 6. Rebuild PGO ×3 + 424 tests | (clôt 3 à 5, et PUB-7) | S | étapes 3-5 |
| 7. CI et publication | PUB-1, PUB-3, PUB-4, PUB-5 | M | étape 6, avant tout tag |
| 8. Données rares, fils, API | DAT-4..11, FIL-*, API-1..7 | M-L | — |
| 9. Documentation | DOC-1, DOC-2, puis DOC-3..5 | M | étapes 5 et 7 (décrire l'état réel) |
| 10. Propreté | DEP-*, CRA-9/10, API-8/9 | S-M | — |

Les étapes 3 et 4 touchent `rapidjson.cpp` : un seul worker à la fois sur ce fichier (builds en course déjà payés).
Aucune nouvelle publication PyPI avant la fin de l'étape 7.
