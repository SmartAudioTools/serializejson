[API-18] [DAT-22] Itération : `$ref` d'un élément suivis pendant sa lecture (W13, 30/12/2026)

## Demande

API-18, trouvé par W13 : `load(p, iterator=True)` donnait au constructeur le marqueur `{"$ref": …}` au lieu de l'objet. DAT-22, trouvé en le corrigeant, **plus grave** : l'itération pouvait rendre un MAUVAIS objet sans erreur. `[[0], [[7], [[8]], {"$ref": "root[1][0]"}]]` : le deuxième élément rendait `[8]` au lieu de `[7]`.

## Cause

L'itération décode chaque élément seul. Ses `$ref` partent de la racine du fichier (`root[1][0]`), et le C les suivait depuis l'élément pris comme racine : soit rien (marqueur laissé, d'où le constructeur), soit un autre objet.

## Choix

- Le rang de l'élément est passé au C (`_decode(…, ref_rang=N)`). `SuitChemin` retire le préfixe `root[N]` et suit le reste ; un chemin vers un autre élément n'est pas suivi.
- **Renvoi vers un autre élément** : `ValueError` qui nomme le chemin et donne `load(file, path="root[N]")`. L'itération n'a qu'un élément en mémoire. L'élément suivant reste lisible.
- **Clés non-str** : pendant la lecture, un dict qui porte encore `__class__` a ses clés telles qu'ÉCRITES (`"2"` pour l'entier 2, `"'2'"` pour la chaîne). À n'importe quel niveau du chemin, seul le texte écrit y désigne la clé ; si la clé décodée existe aussi, le renvoi attend la fin. Même règle dans le C (`sj_resolve_ref_path`) et dans `from_name` (`RenvoiAmbigu`). Sans elle, `{2: …, "2": …}` confondait les deux clés. La première garde ne regardait que la racine : refusée par le Superviseur sur un cas imbriqué.
- **Pourquoi le `load` entier était juste** : sa voie rapide range directement les clés décodées dans le dict final. L'itération et `loads(…, dotdict=True)` n'ont pas cette voie ; `dotdict=True` rendait donc déjà le mauvais objet, corrigé ici aussi.
- **Rang** : seulement si le premier caractère non blanc du fichier est `[`, quel que soit le nombre de blancs ; une suite de documents n'en a pas.
- `_INTERFACE` passe à 2 : python et C ne vont plus l'un sans l'autre.
- Écarté : tout résoudre après coup en python. Le constructeur est appelé pendant la lecture, il lui faut l'objet à ce moment.

## Vérifications

- `tests/test_iteration_references.py`, 47 tests : verts avec le correctif, 19 rouges sans. Dont les éléments OrderedDict, defaultdict et deque, dont les renvois en `__items__` restaient non résolus ou levaient `KeyError('__items__')`.
- Fuzz du Superviseur, 4 jeux de clés, 6000 documents chacun, `load` et itération : aucun objet faux, aucun cas juste à HEAD perdu ; de 188 à 212 faux corrigés par jeu.
- Fuzz de W13 (1000 fichiers, objets et collections mêlés) : 382 écarts entre itération et `load` avant, 35 après, classés un par un par script. 34 sont un marqueur `$ref` dans un tuple [DAT-26] ; 1 est un `load` entier qui échoue sur un dict à clé tuple [DAT-28]. Les deux sont préexistants et ouverts.
- `.so` reconstruits en PGO en 3.12, 3.13 et 3.14 ; suite complète sur copies, lot DAT-23/24/25 compris : 969 réussis, 1 sauté dans chacune.
- Vitesse (3.13, µs processeur, charge 34 à 37, base 55f730e mesurée avant et après le correctif à chaque tour) :
  - itération de 3000 éléments portant deux `$ref`, médiane de 5 tours : 30 098 avec, 74 597 et 72 347 sans ;
  - `loads` du même document, médiane de 14 tours : 4175 avec, 4040 et 4277 sans (minimums : 3925 contre 3795 et 3794, soit 3 % de plus) ;
  - `loads` sans `$ref` : 1492 avec, 1441 et 1511 sans ; `dumps` : 1352 avec, 1329 et 1556 sans. Médianes de `loads` et `dumps` dans la dispersion.
- Relu deux fois sur la première version (confusion de clés et blancs en tête, corrigés), puis refusé par le Superviseur sur le cas imbriqué, corrigé ici. Version finale relue et rejouée par lui en 3.13, avec son propre fuzz (4 jeux de clés, 2500 documents chacun) : aucun cas juste perdu.

## Reste

- Un constructeur qui valide son argument lève sa propre erreur, avant la `ValueError`, sur un renvoi vers un autre élément ; `__setstate__` reçoit le marqueur avant elle. Le `load` entier du premier cas lève la même erreur.
- Après une erreur de décodage ou de constructeur, l'itération s'arrête : inscrit au TODO [API-19].
- Fichier avec BOM : l'itération lève `JSONDecodeError`, comme avant.
