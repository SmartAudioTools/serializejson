[DAT-26] [DAT-27] [DAT-42] [DAT-43] [API-19] [API-21] [API-22] [API-27] Erreurs signalées et écritures imbriquées (W13, 31/12/2026)

## Demande

Suites des lots précédents : défauts préexistants trouvés par W13, son relecteur et le Superviseur, inscrits aux TODO « Corruption de donnees » et « API python et greffons ». Cadre : Baptiste, 29/12/2026, « traite le maximum d'items sans limite de quotas ». DAT-42 : Baptiste, 31/12/2026 ≈ 18:58, « Lever une erreur ».

## Avant

- **DAT-42** : `loads(dumps(R(1)), obj=[0])` rendait `[0]`, sans erreur.
- **DAT-43** : une classe à `__slots__` ayant `__setstate__` sans `__getstate__` recevait un seul dict fusionné, là où pickle donne `(dict ou None, dict des slots)` : un `__setstate__` écrit pour pickle échouait.
- **DAT-26** : un `$ref` restait un dict brut dans un tuple, ou un namedtuple, qui se contient lui-même à travers un autre objet.
- **API-19** : après l'erreur d'un élément, l'itération s'arrêtait comme si le fichier était fini.
- **API-21** : un cycle de références gardait le `Decoder` (son fil, son fichier) jusqu'au ramasse-miettes.
- **API-22** : `pathlib.Path` était refusé partout, pas seulement en itération comme le disait le TODO.
- **API-27** : dans un flux en écriture seule (`"ab"`, `"wb"`), tout append sur une liste existante ou après une erreur levait `UnsupportedOperation`.
- **DAT-27** : un `__reduce__` qui écrit dans le flux de l'append en cours donnait un fichier illisible ; un `os.fork()` y tuait l'enfant (« free(): invalid pointer »).

## Choix

- **DAT-42** : `TypeError` qui nomme les deux classes, voie par défaut seule (sauf quand `__reduce__` nomme une fabrique qui rend bien la classe d'`obj`) ; `rehydrate=False` rend toujours un neuf. Limite : un document à racine native (list, dict, tuple, bytes, deque, OrderedDict, dérivée de dict) rend un neuf comme avant, sans erreur.
- **DAT-43** : l'état est recoupé À LA LECTURE (`etat_pour_setstate`, tools.py) ; le format écrit ne change pas. Clé qui est un slot → seconde partie, les autres → première (`None` si vide) ; aucun slot rempli → simple dict, comme pickle. Concerne une classe à slots, `__setstate__` sans `__getstate__`, sans `__reduce__` python ni greffon ; les autres gardent le plan C, sans coût. **Documents déjà écrits : ils deviennent lisibles.** Un `__setstate__` qui attendait le dict fusionné reçoit un tuple, comme avec pickle : dit au CHANGELOG. Écarté, codé puis retiré : écrire le tuple dans le json. Les `$ref` passant par cet état (`root[0].__state__.__new__[1]['a']`) ne se relisaient plus, et `obj=` ne mettait plus l'enfant à jour sur place. Limites : un `__reduce__` écrit en python qui rend `(dict, slots)` donne toujours le dict fusionné ; avec le filtre par défaut un slot `_x` n'est pas écrit, donc une classe dont tous les slots remplis sont en `_` reçoit le simple dict.
- **API-19** : le lecteur finit de sauter l'élément fautif, puis l'erreur est levée ; l'itération reprend si l'appelant la rattrape. Un `StopIteration` venu d'un constructeur devient `RuntimeError`, sinon il passait pour la fin.
- **API-21** : `construct` donné par son nom, que le C résout ; `end_array` par un proxy faible. Limite : une erreur en attente dans la file du fil d'avance garde encore le décodeur par sa trace.
- **API-22** : une seule fonction, `_nom_de_fichier`, à chaque entrée. Les chemins `bytes` restent refusés.
- **API-27** : `_relecture` relit le fichier par son chemin quand le flux ne se lit pas ; un flux ouvert par `os.fdopen`, sans chemin, lève `UnsupportedOperation` comme avant.
- **Lecture par l'index** (trouvé en chemin) : deux `$ref` vers une même tranche la chargeaient deux fois et rendaient deux copies ; une connexion Qt perdait ainsi son émetteur, que seul le cycle de API-21 gardait en vie. Une tranche n'est plus chargée qu'une fois.
- **DAT-27, même flux** : registre C des flux sur lesquels un append écrit ; tout encodeur qui reçoit l'un d'eux lève `RuntimeError`. Un autre flux, ou `dumps`, reste permis. Limite : un second flux ouvert sur le même fichier n'est pas reconnu.
- **DAT-27, fork** : l'enfant sort en `RuntimeError`, sans écrire, ni toucher à l'index, ni réparer ou jeter le fichier du parent. `WriterThread::herite()` compare un compteur de forks et non plus `getpid()`, car il est maintenant appelé à chaque bloc. Un `fork` fait en C sans les rappels de Python n'est donc plus vu ; `os.fork` et `multiprocessing` les appellent.

## Vérifications

- Rouge sur 3acb4d9 (3.13) : `test_setstate_slots` 11 échecs, `test_tuples_cycliques` 38, `test_mise_a_jour_partages` 3, `test_indexation` 1 ; `test_append_flux` en échecs puis bloqué dans un enfant de `fork` (arrêté à 60 s). `test_obj_dont_reduce_nomme_une_fabrique` et `test_verrous_de_chemin_rendus` gardent des défauts que ce lot avait lui-même introduits : verts avant.
- `test_append_exception` : le refus attendu en `"wb"` est retiré, API-27 permettant la suite.
- Graphes aléatoires (3.13) : aller-retour avec cycles, itération, append, mise à jour `obj=`, sans perte ni marqueur ; sur 3 743 graphes à tuples cycliques, 594 marqueurs et 360 exceptions avant, 0 après. Les différences restantes de `obj=` (attribut en trop gardé, ordre des clés) sont le comportement connu.
- Deux relectures du lot : neuf défauts trouvés et corrigés, un test chacun, dont trois à la seconde (slot non rempli, descripteur de l'appelant fermé, exception à slots).
- Non vérifié : Windows et wasm (lecture seule du C), Python sans GIL.

## Suites et mesures

- PGO ×3 (2,52 Mo) puis suite complète : 2592 réussis, 5 sautés, aucun échec, en 3.12.13, 3.13.14 et 3.14.6.
- Vitesse (3.13, machine CHARGÉE, processus alternés, témoin A/A) : le lot reste dans l'écart entre les deux témoins. `loads` avec `$ref` : meilleur 5388 µs contre 5502 ; `loads` : 1918 contre 1929 ; `dumps` : 1729 contre 1788. Append, minimum du total : petit 11,6 µs (témoins 12,3 et 11,3) ; 20 Ko 71,3 (71,3 et 88,8) ; 1 Mo 2095 (2264 et 2171) ; 20 Ko dans un fichier de l'appelant 129,5 (120,0 et 117,4), son temps processeur 78,9 (89,9 et 76,7). Un écart de moins de 10 % ne se verrait pas dans ces conditions.
- Relevés courts faits sans sous-agent quand une ou deux commandes suffisaient.
