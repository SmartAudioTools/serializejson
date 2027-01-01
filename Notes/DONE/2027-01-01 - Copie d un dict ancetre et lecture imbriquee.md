DAT-54, DAT-55, DAT-56, API-25

# Copie d'un dict ancêtre, objet dans la liste qu'il copie, lecture imbriquée, mise en page d'append

Demande du Superviseur (01/01/2027) : « DAT-54, DAT-56, DAT-55, qui sont des pertes silencieuses. Même règle de coût :
visible sans renvoi = ne pas coder, et me le dire. Pour DAT-55, si rien de simple ne convient, une erreur claire vaut
mieux qu'un {"$ref"} laissé dans la copie. Puis API-25, DAT-4, DAT-11. »

## DAT-54 : copie d'un DICT ancêtre
- Cause (exécutée) : DAT-49 à 52 ne sortaient l'enveloppe brute que des listes ancêtres, pas des dicts.
- Correction : l'enveloppe sort aussi de son dict parent pendant le constructeur ou `__setstate__`, puis y revient,
  seulement quand le document a un renvoi suivi. L'ordre des clés est gardé : la clé ouverte est la dernière insérée.
- `obj=` : un dict vivant est rempli au fur et à mesure, comme la liste depuis DAT-52.
- `SjEnveloppeSansCible` évite ce retrait quand aucun argument ne peut viser un ancêtre : sans elle, +10 à +12 %
  d'instructions par objet après un renvoi ; avec elle, +1 à +3 %. Elle ne balaie que les listes de 8 éléments au plus :
  la première version balayait en entier une longue liste partagée, une fois par objet qui la tient (160 000 éléments,
  8000 objets : 2,2 s au lieu de 0,02 s). Vu par la PGO, dont le binaire instrumenté amplifiait le défaut ; un test le garde.

## DAT-55 : la liste copiée contient directement l'objet en construction
- Correction : à la fin du document, la copie reçoit l'objet à la place du marqueur. La lecture note les conteneurs
  encore ouverts entre l'objet et le renvoi (`_finis`), et le C y inscrit l'objet final qui remplace chacun.
- Écarté : deviner la place du marqueur dans la copie. Cette première version perdait des valeurs quand le constructeur
  trie, insère ou écrase, et bouclait sans fin sur une clé répétée (relecture) ; trois tests gardent ces cas.
- Différence avec pickle : sa copie est vide, la nôtre contient l'objet. L'erreur claire, permise par la demande, n'a
  pas été nécessaire.

## DAT-56 : constructeur qui relit avec le décodeur en train de lire
- Cause (exécutée, d56.py) : la lecture interne remplaçait les attributs de la lecture externe, puis les vidait.
- Correction : la lecture interne les sauve à l'entrée et les rend à la sortie, même sur erreur.

## API-25 : `append` et `dump`
- Cause : l'enveloppe des `bytes` et `bytearray` calculait son indentation sans le niveau de base d'`append`, que tous
  les autres types ajoutent. Une ligne dans `prettywriter.h`. Les scalaires étaient déjà identiques.
- Une liste d'un fichier écrit par `append` a désormais les mêmes octets que `dump` de cette liste. Relecture inchangée.

## DAT-4 et DAT-11
Déjà corrigés le 29/12 (W7, W11 755b524) ; l'ORDRE les citait encore. Rejoués (v64.py, 3.13) : tableau `>f4` relu égal
dans trois modes, document précédent intact après un `dump` en erreur. 29 lignes déjà faites retirées de l'ORDRE.

## Ordre des clés (relecture, non codé)
L'ordre du dict parent change si la clé de l'objet est répétée dans le document (serializejson ne l'écrit jamais) ou si
le constructeur ajoute une clé au dict reçu (`a, zz, o, b` au lieu de `a, o, zz, b`). Aucune valeur n'est perdue.

## Limites laissées, au TODO (DAT-57)
Préexistantes, en silence, mesurées sur 8000 graphes tirés au hasard : `__init__` dont la valeur est directement un objet
qui copie l'ancêtre (3 lectures) ; `dotdict=True` (12 lectures). Aussi : en itération, la
copie faite par un constructeur qui relit avec le même décodeur garde un `{"$ref"}` brut (levait une erreur avant).

## Preuves
- Rouge sans, vert avec : `tests/test_copie_de_ses_ancetres.py` (87 tests), `tests/test_mise_en_page_append.py` (33, dont
  14 en échec avant).
- Relecture en deux passes. Première : valeurs perdues et boucle sans fin, corrigées (ci-dessus). Seconde : `_finis` d'une
  lecture en échec s'accumulait (57 Mo en 5000 échecs sur un même décodeur) ; corrigé, un test le garde.
- Contrôle du Superviseur : `_finis` d'une lecture en échec faisait perdre la correction DAT-55 à la lecture suivante du
  même décodeur, en silence (`rehydrate=False`). Chaque lecture, itération comprise, le remet désormais à None à l'entrée.
  Écarté : comparer la liste des renvois pour reconnaître un reste ; le C lit l'attribut avant que Python ne compare.
- Fuzz 8000 graphes × 7 cas contre 956d99c : aucune lecture juste dégradée ; celui du relecteur (25000 documents) aussi.
- Mémoire : 12 cas × 5000 lectures, ni blocs ni références qui dérivent (3.12, 3.13, 3.14).
- Coût en instructions, hors PGO, avant / après : sans renvoi -0,9 à 0,0 % (témoin ±0,5 %) ; avec renvoi -1,2 à +1,2 % ;
  200 objets dans un dict après un renvoi -0,6 à +3,0 %.
- 4000 objets copiant un dict qui contient leur renvoi : 82 -> 140 ms (A/B alterné du Superviseur, 3.13). Le résultat
  était faux avant, coût accepté. `loads` d'un `{"a":1}`, voie classique : +0,5 % d'instructions.
- Suite complète sur les binaires PGO : 3487 réussis, 5 sautés en 3.12, 3.13 et 3.14.
