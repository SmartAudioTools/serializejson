[DAT-23] [DAT-24] [DAT-25] Encodeur rappelé pendant un append, itération : fichier sans liste, renvois bruts (W13, 30/12/2026)

## Demande

Trouvés par W13 en relisant DAT-21 et en testant API-18, préexistants. Enchaînés sur accord du Superviseur (30/12/2026).

## DAT-23

Le `__reduce__` (ou `__getstate__`) d'un objet en cours d'`append` rappelle le même encodeur. `append` mêlait les deux éléments dans le fichier. `append` vers un autre fichier, `dump`, `close` et `clear` détruisaient l'écrivain en cours : **erreur de segmentation**, plus grave que ce que l'item disait.

Correctif : `_append_maillon`, déjà posé pendant l'écriture d'un élément, sert de témoin. `append`, `close` et `_append_reset` (donc `dump` et `clear`) lèvent `RuntimeError` s'il est posé. L'`append` extérieur échoue à son tour et DAT-21 retire l'élément : le fichier garde les précédents et se continue. `dumps` n'écrit pas dans la liste et reste permis.

Écarté : mettre l'élément intérieur en attente. Son rang, donc ses `$ref`, dépendrait de l'ordre d'écriture.

Fonction neuve : `_append_occupe`, le message d'erreur commun aux trois entrées.

## DAT-24

`load(iterator=True)` d'un fichier qui ne commence pas par `[` : le découpage attendait un `[` d'ouverture et prenait le premier venu, à l'intérieur d'un document. `{"b": [3], "c": 1}` rendait une itération vide.

Correctif : sans `[` en tête (blancs sautés), le découpage part comme si la liste était déjà ouverte. Chaque document est rendu entier, et ses `$ref` restent pris depuis sa propre racine.

Écarté : lever une erreur, piste du TODO. Ces fichiers sans `[` interne s'itéraient déjà correctement.

## DAT-25

Trouvé à la relecture. Un renvoi résolu après coup restait `{"$ref": …}`, en silence, quand il se trouvait sous une `deque`, un `OrderedDict`, un `defaultdict` ou tout autre héritier de `dict` ou de `list` : le parcours qui remplace les marqueurs n'entrait que dans les `dict` et `list` exacts. Il entre maintenant dans tous.

## Relecture

- Trouvé et corrigé : après un `fork`, si un autre fil était en plein `append`, l'encodeur de l'enfant restait « occupé » pour toujours. Le témoin est remis à zéro dans l'enfant.
- Non corrigés, préexistants, inscrits au TODO : renvoi brut dans un tuple [DAT-26] ; `encoder(obj, fp=flux)` et `fork` depuis le `__reduce__` [DAT-27].

## Vérifications

- `tests/test_append_exception.py`, 25 cas neufs : 24 rappels qui échouent tous sans le correctif (lancés un par un, 9 au moins finissent en plantage de Python : 8 erreurs de segmentation et 1 abandon) ; le 25e garde le droit d'appeler `dumps`.
- `tests/test_iteration_documents.py`, 24 cas neufs, 16 rouges sans le correctif.
- DAT-25 : 5 cas neufs, 4 rouges sans le correctif ; le `fork` : 1 cas, rouge sans.
- Fuzz (1000 fichiers aléatoires, itération comparée à `load`) : 630 écarts avant ce lot, 382 après, aucun nouveau. Les 382 restants n'ont pas été vérifiés un par un ; causes probables : DAT-22 (renvoi suivi depuis l'élément) et DAT-26 (renvoi dans un tuple). À classer après DAT-22.
- Suite complète sur copies : 922 réussis, 1 sauté en 3.12 et 3.13. En 3.14, 921 réussis et 1 échec, `test_iterator_abandon_ne_fuit_pas`, sous une charge de 55 à 60 ; rejoué 31 fois, il passe. Le défaut existe sans ce lot et est inscrit au TODO [API-21].
- Vitesse d'`append` (3.13, ns processeur, médianes de 5 passes) : 6905 avec, 7079 sans, dans la dispersion (5958 à 8864).
