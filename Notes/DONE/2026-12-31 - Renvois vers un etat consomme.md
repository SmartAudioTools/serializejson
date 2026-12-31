[DAT-44] [DAT-45] [API-28] Renvois vers un état consommé, erreurs de constructeur à l'itération (W13, 31/12/2026)

## Demande

Superviseur, 31/12/2026 ≈ 20:35 : « Ensuite : DAT-44, puis cet item neuf » (API-28). Cadre : Baptiste, 29/12/2026, « traite le maximum d'items sans limite de quotas ».

## Avant

- **DAT-44** : `loads(dumps([G(x), x]))` levait `AttributeError` dès que `G.__setstate__` range l'état sous un autre nom : le renvoi (`root[0].k[0]`, `root[0].__state__.__new__[0]`) décrit l'état ÉCRIT, que l'objet construit ne rend plus.
- **API-28** : à l'itération, une `JSONDecodeError` levée par le constructeur d'un élément passait pour un défaut du fichier ; les éléments suivants étaient perdus.

## Choix

- **DAT-44** : le lecteur C garde l'état écrit de chaque objet à `__setstate__`, à côté des arguments déjà gardés pour DAT-30 (`argsEcrits`, troisième élément), et le résolveur de renvois l'y suit. Format écrit inchangé, documents déjà écrits lisibles.
  - Gardé seulement si le texte contient `$ref"` (un flux ne se relit pas : toujours) et si l'état passe par `__setstate__` ou `__state__`. Sans renvoi, une seule recherche de texte, au lieu de deux avant.
  - C'est une COPIE superficielle : un `__setstate__` peut vider l'état reçu (`etat.pop("k")`). Limite : s'il vide une liste IMBRIQUÉE de cet état, le renvoi vers son contenu lève encore.
  - L'état écrit fait foi. S'il s'avère que l'objet tient autre chose sous le même nom, un second suivi passe par ce qu'il tient, et il est retenu tant que chaque pas a le type de l'écrit et n'est pas un AUTRE objet écrit : une copie faite par `__setstate__` (liste, tableau, objet, même en profondeur) reste partagée comme avant ; un élément rangé à une autre place n'est plus pris pour la cible, ce que fa311f5 faisait en silence.
  - Écartés, codés puis retirés sur relecture : comparer le seul type (mauvais objet rendu) ; comparer le contenu (copies d'objets sans `__eq__` refusées, `[1]` et `[True]` confondus) ; ignorer ce que tient l'objet, comme pickle (perdait des partages que fa311f5 gardait).
  - Limites, identiques à fa311f5 : un `__setstate__` qui range sous le même nom un objet écrit ailleurs que sur le chemin, ou qui modifie sa copie, fait rendre ce qu'il tient.
  - Contenants de plus de 64 éléments : identités gardées dans un ensemble pendant la lecture, sinon n renvois coûtaient n² (6,7 s à 128 000 éléments, 0,29 s ensuite, hors PGO, contre 0,19 s sur fa311f5).
  - Écarté : écrire l'objet partagé hors de l'état (change le format) ; garder l'état de tous les objets (coût pour rien).
  - Coût : ces états vivent jusqu'à la fin de la lecture du document. Lecture d'un FICHIER ou d'un flux, dont on ne sait pas d'avance s'il contient un renvoi : environ +30 % sur 100 000 objets à `__getstate__`/`__setstate__` (0,20 s → 0,26 s, relecteur, hors PGO) ; les autres objets ne gardent rien. `loads` sans renvoi : pas d'écart net.
- **API-28** : l'erreur de l'analyseur, levée en C, n'a pas de trame python sous celle de l'itération ; celle d'un constructeur en a une. Limite : un constructeur écrit en C qui lèverait `JSONDecodeError` lui-même passerait encore pour un défaut du fichier.
- `tools.etat_pour_setstate` ne change ni de nom ni de signature.

## Vérifications

- Tests : `test_renvois_vers_etat.py` (neuf), `test_iterator.py` (constructeur qui lit du json, fil d'avance et voie directe, blocs de 7 octets et de 64 Kio).
- Rouge sur fa311f5 : 54 échecs sur 93 dans `test_renvois_vers_etat.py` (la copie dans un autre type y est verte : elle ne cassait que sur la version retirée), 17 dans `test_iterator.py`.
- Suites complètes avec les `.so` PGO : 2862 réussis, 5 sautés, 0 échec en 3.12, 3.13 et 3.14 ; PGO ×3 (≈ 2,53 Mo).
- Fuzz (partages, objets, mise à jour), graines 5 à 9 : aucun écart. Fuites : 0 objet, 0 Kio.
- Une quatrième relecture, sur la version des ensembles, a fait retirer le rendu du lot : les dictionnaires et les attributs restaient en n² (105 s à 64 000 renvois, contre 0,5 s sur fa311f5) ; une copie rangée dans une suite d'un autre type perdait le partage que fa311f5 gardait ; un ordre changé dans un objet ou une deque de l'état rendait le mauvais élément, en silence. Corrigé : ensemble d'identités pour tout contenant, « même genre » (suites entre elles, dicts entre eux) au lieu du même type pour un contenant traversé, attributs d'un objet comptés comme écrits sauf s'il a lui-même consommé un état.
- Une cinquième relecture a trouvé un coût en n² sur un long chemin faux (4,6 s pour 32 Ko, 1 ms sur fa311f5) : un nom n'est plus allongé que 64 fois par pas. Trois défauts préexistants inscrits : DAT-46, DAT-47, DAT-48.
- A/B PGO avec témoin, machine chargée (charge 40) : `loads` d'un document fait de renvois, minimum 4568 µs contre 4226 sur fa311f5 (+8 %) ; `loads` sans renvoi, `dumps` et ajouts dans le bruit.

## DAT-45 — nom d'attribut contenant « . » ou « [ »

- Le chemin écrit n'échappe pas ces noms (`root[0].a.b[0]`). À la lecture, quand l'objet ne porte pas le nom court, le même pas est relu en allongeant le nom jusqu'au séparateur suivant (64 fois au plus par pas) ; un chemin faux finit toujours en erreur. Rien ne change sur la voie normale, ni dans le format.
- Écarté : échapper ces noms à l'écriture (change le format, et ne répare pas les documents existants).
- Limite sans remède au format actuel : un objet qui porte à la fois « a » et « a.b » ; le nom court l'emporte.
- Tests : `tests/test_noms_a_point.py`, 62 échecs sur 86 sans le correctif.

## Temps de lecture (PGO, 3.13, meilleur de 6, ms)

| Partagé dans l'état | renvois | fa311f5 | lot |
|---|---|---|---|
| liste | 8000 | 17 | 11 |
| liste | 16000 | 24 | 22 |
| liste | 32000 | 68 | 44 |
| liste | 64000 | 106 | 93 |
| dict | 8000 | 22 | 35 |
| dict | 16000 | 46 | 72 |
| dict | 32000 | 110 | 151 |
| dict | 64000 | 235 | 266 |
| etat | 8000 | 23 | 30 |
| etat | 16000 | 49 | 52 |
| etat | 32000 | 107 | 130 |
| etat | 64000 | 272 | 254 |

Deux cas plus lents, mesurés par le Superviseur (3.13, temps processeur, meilleur de 3, machine chargée, fa311f5 → lot) :

- un renvoi par petit objet à état : 14 → 22 ms à 8 000 renvois, 121 → 242 ms à 64 000 ;
- liste que `__setstate__` range à l'envers : 4 → 15 ms à 8 000, 64 → 145 ms à 64 000.

Le coût est proportionnel au nombre de renvois. Sur la version retirée, 64 000 renvois dans un dict prenaient 105 s.
