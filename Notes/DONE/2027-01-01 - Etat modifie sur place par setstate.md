# DAT-47, DAT-48 — état modifié sur place par `__setstate__`, propriété qui rend une copie

Worker 13, nuit du 31/12/2026 au 01/01/2027, base 785b184. Demande : Superviseur, message n° 31 (« Ensuite : DAT-47 (mesure du coût d'abord), puis DAT-48 »).
Lecture seule : ni le format ni la voie d'écriture ne changent, les documents déjà écrits en profitent.

## DAT-47 — conteneur imbriqué modifié sur place

- Défaut : la copie de l'état gardée pour les renvois (DAT-44) n'était que de surface. `e["w"].reverse()` rendait un objet pour un autre, en silence ; `pop` et `clear` levaient `IndexError` ou `KeyError`.
- Fait : `SjCopieImbriques` copie aussi, avant `__setstate__`, les list, deque, dict et dérivés de dict de l'état, à toute profondeur, tuples traversés. La copie est rangée dans `argsEcrits` sous l'adresse du conteneur + 2 (`sj_conteneur_ecrit`) : un renvoi vers le conteneur rend l'original, un renvoi à travers lui suit ce qui était écrit.
- Rien n'est copié quand aucun renvoi ne peut viser l'intérieur (textes, nombres, booléens, None).
- Écarté : mettre les copies à la place des originaux dans l'état gardé, un renvoi vers le conteneur aurait rendu la copie.
- La copie se fait par le stockage natif (`SjCopieBrute`), jamais par `keys()` ou `__iter__` du dérivé, qui peuvent filtrer ou lever.
- Un dérivé de dict qui redéfinit `__getitem__` n'est pas copié : son contenu ne se lit pas comme celui d'un dict.

## DAT-48 — propriété homonyme qui rend une copie

- Fait : un renvoi suit l'objet écrit si l'objet lu le tient encore, sous n'importe quel nom (`tientEcrit`), ou si l'attribut rend une copie neuve à chaque lecture (`copieNeuve`). La propriété n'est plus lue quand l'objet tient l'écrit : 64 000 renvois passaient par autant de copies.
- Reste, choix de DAT-44 : quand `__setstate__` ne garde QUE sa copie (`self.w = list(w)`), le renvoi rend cette copie, là où pickle rend une liste séparée.

## Défauts trouvés par la relecture, corrigés avant ce lot

- Un contenant ancêtre encore ouvert était copié à moitié ; de même une collection dont l'instance existe déjà.
- Coût en n² d'une liste tenue par n états, exponentiel sur des tuples partagés : chaque conteneur partagé n'est vu qu'une fois.
- La copie appelait `keys()` ou `__iter__` d'un dérivé : `loads` échouait là où 785b184 lisait.
- Trouvé par mon fuzz : les dérivés de dict n'étaient jamais copiés.

## Preuves

- `tests/test_etat_modifie_sur_place.py`, 158 cas, pickle fait foi : 140 échecs sur les 155 premiers en 785b184 ; les 3 derniers gardent contre la copie par le code de l'utilisateur.
- Fuzz contre pickle, 6 graines de 6000 documents (conteneurs partagés, ancêtres, dérivés, attributs) : aucun écart ; 785b184 en a de 17 à 18 %.
- Suites complètes en 3.12, 3.13 et 3.14 (`.so` PGO) : 3020 réussis, 5 sautés, aucun échec.
- Mémoire stable, durée linéaire jusqu'à 64 000 états.

## Coût de lecture

Compté en instructions (3.13, PGO, un seul cœur, témoin 785b184 contre lui-même à moins de 1 %) ; les durées étaient inexploitables, charge de 38.

- Document sans aucun renvoi : 0 %, la copie ne se fait pas. Classes sans `__setstate__` : 0 % aussi.
- Document avec au moins un renvoi, classes à `__setstate__` : +1 % (valeurs simples), +3 % (liste de nombres), +9 % (liste d'objets, ou grande liste de nombres), +16 % (milliers de petites listes), +40 % (petits états qui imbriquent plusieurs conteneurs, le pire cas mesuré).
- Durées relevées par le Superviseur à 64 000 renvois, 5 passes alternées sous forte charge, donc indicatives : environ +50 % sur de petits objets, +45 % sur une liste inversée.
- Les conteneurs de seules valeurs simples sont écartés avant toute recherche : ce cas coûtait 53 % au lieu de 16.
- Seule la lecture change ; je n'ai rien conclu du banc d'écriture, illisible sous cette charge.

## Reste ouvert

- DAT-49 (inscrit) : `__setstate__` qui réordonne une liste ancêtre encore en cours de lecture. Préexistant, non traité ici.
