[API-20] [API-23] `Encoder.append` écrit le « ] » à chaque ajout ; l'itération signale un fichier coupé (W13, 30/12/2026)

## Demande

Baptiste, 30/12/2026 : « le "]" n'est pas écrit à chaque fois par l'écrivain qui fait un seek(-1) pour ecraser le "]" à chaque nouvelle ecriture ? », puis « pourquoi ne pas addapter Encoder pour faire la meme chose ? que serializejson.append ? ». Choix posés vers 16 h 15 : « Écrire le ] à chaque ajout », par défaut pour tous, et « Erreur à la fin » pour la lecture élément par élément.

## Avant

- `serializejson.append` rouvre et referme le fichier : « ] » toujours là. `Encoder.append` gardait la fin en mémoire : « ] » à `close()` seulement, fichier illisible si le programme est tué, contrairement à ce que disait sa docstring.
- L'itération d'un fichier coupé entre deux éléments s'arrêtait sans rien dire ; un nombre coupé (« [1,23 » pour « [1,234] ») était rendu comme 23.

## Choix

- **Écrasement en une écriture** : après chaque élément, « ] » puis vidage vers le fil. L'élément suivant recule de la longueur du crochet et écrit « ,élément] » d'un seul `write`, sans troncature : il est toujours plus long que ce qu'il recouvre. Écarté : appeler `close=True` à chaque ajout (rouvre le fichier).
- **`O_APPEND`** : le noyau écrit en fin de fichier où qu'on se place ; rien n'y est posé avant `close()` ou un tampon plein (64 Ko), éléments compris, comme avant : voir [API-26]. Un tube est refusé par `append` (non repositionnable), comme avant.
- **`wait_writes`** n'attendait pas l'Encoder encore ouvert : chaque ajout compte désormais comme une écriture en vol. L'itération l'appelle avant de lire, sinon un fichier que le même processus écrit encore passerait pour coupé.
  Compté une fois l'élément entier seulement : compté dès le début, un `load` ou un `wait_writes` appelé par un `__reduce__` attendait son propre élément, sans fin.
- **Fichier ouvert par l'appelant** : `append` y attend le disque avant de rendre la main. L'appelant peut refermer aussitôt, et le système redonne le même descripteur à un autre fichier : l'écriture en retard y tombait (162 fichiers abîmés sur 300 essais avant correction, 0 après). Écarté : dupliquer le descripteur, qui laisserait `wait_writes` nécessaire avant toute relecture par l'appelant.
- **Itération** : l'erreur vient APRÈS tous les éléments complets. Une valeur simple sans « , » ni « ] » derrière elle n'est pas rendue. Si le « ] » lu a été écrasé entre-temps par un ajout, la liste était complète quand on l'a lue : fin normale.
- **Défaut trouvé en vérifiant**, préexistant : une lecture qui s'arrêtait pile sur le « [ » donnait ce crochet au décodeur comme début du premier élément (liste vide, ou erreur de syntaxe). Corrigé dans le lecteur C et dans sa version python.
- **WebAssembly, gzip, BytesIO, utf-16** : ces fichiers passent par la voie python, qui écrivait déjà le « ] » à chaque ajout.

- **Octets nuls en queue** (coupure de courant) : même erreur ; ils passaient pour la fin du fichier, ou levaient `TypeError`.

## Limites

- Le « ] » manque PENDANT l'écriture d'un élément. Un autre programme qui lit à ce moment reçoit l'erreur « not closed ». S'il lit en plusieurs fois, il peut aussi voir un ancien « ] » suivi du nouvel élément : lecture à cheval, pas un défaut d'écriture (un seul `read` : 126 valides, 55 sans crochet, 0 autre).
- Disque plein : l'élément coupé reste dans le fichier ; l'ajout suivant ou `close()` lève `OSError`, l'itération rend les éléments complets puis lève.
- Si la mémoire manque au moment précis où un ajout est remis au fil, il peut être décompté deux fois et `wait_writes` attendre sans fin (lu à la relecture, jamais vu) : [FIL-20].
- Restent ouverts : [API-24] (séparateurs fautifs, BOM) et [API-25] (mise en page).

## Vérifications

- **Suite complète**, `.so` PGO : 2079 réussis, 5 sautés, 0 échec en 3.12.13, 3.13.14 et 3.14.6.
- **Tests neufs** : `tests/test_append_crochet.py`, `tests/test_iteration_coupee.py`. Une version antérieure de ces tests donnait 354 échecs sur le code d'avant.
- **Tests adaptés** au nouveau comportement : `tests/test_append_iter.py`, `tests/test_append_sans_close.py`, `tests/test_ecritures_en_vol.py`.
- **Coût d'un ajout**, PGO, 3.13, médianes en µs, avant / après / avant rejoué, machine chargée (charge 26 à 37) :

| Élément | Chemin | Fichier ouvert par l'appelant |
|---|---|---|
| petit | 5,5 / 11,2 / 5,6 | 4,7 / 18,6 / 4,4 |
| 20 Ko | 96 / 61 / 89 | 75 / 79 / 69 |
| 1 Mo | 1827 / 1759 / 1915 | 1749 / 2121 / 1811 |

  Conclusion : environ 6 µs de plus par petit ajout vers un chemin, 14 µs vers un fichier de l'appelant (attente du disque). À 1 Mo dans un fichier de l'appelant, environ 20 % de plus en temps, pas en processeur (3421 / 3353 / 3416). Le gain à 20 Ko vers un chemin n'est pas expliqué : ne pas le citer comme acquis.
- **Lecture et `dumps`** (`$ref`, sans `$ref`, écriture), six passages alternés avant / après : pas de ralentissement mesurable.
- Mesures et essais faits par W13 lui-même : ils dépendaient du code en cours d'écriture.
