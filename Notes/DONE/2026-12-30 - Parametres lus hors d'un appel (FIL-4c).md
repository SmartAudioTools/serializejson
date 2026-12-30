# 2026-12-30 — FIL-4c, paramètres lus hors d'un appel — W13

Demande du Superviseur, 30/12/2026, suite de FIL-4 ; Baptiste, 29/12/2026 19:17 : « traite le maximum d'items
sans limite de quotas ».

- Cause : depuis FIL-4 (3bce493), les paramètres vivent dans le dict du fil le temps d'un appel. Hors d'un appel,
  `setters`, `properties` et tous les noms de l'Encoder n'existaient plus sur `serialize_parameters` : AttributeError
  dans `tools.instance`, `tuple_from_instance` et les greffons bytes, bytearray, ndarray et array.
- Correctif : `setters = True` et `properties = True` (défauts du Decoder) ; les autres noms par un `__getattr__` de
  module, lus sur un Encoder sans argument. Écarté : recopier les défauts, qui se périmeraient.
- Le dict du fil prime toujours (testé). Hors appel, `properties` suit le Decoder : `tuple_from_instance` appelé
  directement inclut donc les propriétés.
- Supposé puis réfuté : « un vivant aux arguments sans nom est reconstruit au lieu d'être adopté ». La base l'adopte.
- `tests/test_parametres_hors_appel.py`, en processus neuf : 3 rouges sur 3bce493, 3 verts après.
- Suite complète sur 3bce493 + ce correctif, .so inchangés : 3.12.13, 3.13.14 et 3.14.6, 726 réussis, 1 sauté,
  0 échec chacune.
- Limite (relevée par le Superviseur, lue dans le code, non mesurée) : le premier accès à un nom absent bâtit un
  Encoder et appelle `blosc_set_nthreads` avec le réglage par défaut. Pendant un dump réglé sur un autre nombre de
  threads, ce nombre peut changer pour la fin de ce dump, une seule fois par processus.
