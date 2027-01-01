DAT-50

# Un __setstate__ copie une liste ancêtre pendant qu'un englobant est ouvert

Demande du Superviseur (01/01/2027) : « DAT-50 : mesure d'abord le coût de ta piste (sortir toutes les enveloppes
ouvertes pendant __setstate__). Si elle coûte aux documents sans renvoi, ne la code pas et rends-moi les chiffres. »

## Défaut (préexistant, silencieux)
`l = [1, Englobe(Copie(l))]`, où `Copie.__setstate__` fait `self.w = list(etat["w"])` : la copie gardait pour toujours
le dict brut `{"__class__": "Englobe"}`, car l'englobant n'est remplacé que dans la liste d'origine.

## Correction (`rapidjson/rapidjson.cpp`)
- `SortEnglobantes` : juste avant un `__setstate__` (ou l'appel Python de fin d'objet), les enveloppes encore ouvertes
  sortent des listes qui les contiennent. `RemetEnglobantes` les remet à la fin aussitôt après, car les renvois
  suivants les traversent.
- `renvoiSuivi` : rien n'est fait avant le premier renvoi du document. Avant lui, aucun code de classe ne peut tenir
  une liste encore ouverte.
- Fonctions neuves : `SortDeLaListe` (DAT-49) est réutilisée ; elle ne traitait que le parent direct.
- Écarté : sortir les enveloppes à chaque fin d'objet, +5,9 % avec renvois sur des classes sans `__setstate__`.
- Écarté : remettre par un destructeur, qui ne pouvait pas signaler une erreur de mémoire.

## Coût (instructions, .so PGO 3.13)
- Sans renvoi : -0,8 à +0,2 % sur six formes, +1,4 % sur la septième, où le témoin donne +1,9 %. Rien de visible.
- Objets imbriqués ayant tous `__setstate__`, avec renvois : +2,0 à +3,7 % (témoin 0,1 %).
- Classes sans `__setstate__`, avec renvois : -0,1 % (hors PGO).

## Preuves
- 20 000 graphes à cycles contre pickle (`w13/fz49.py`, graine 1) : enveloppes brutes 428 → 0, justes 17 043 → 17 315,
  aucun document juste dégradé. Graine 2 : 424 → 0.
- `tests/test_ancetre_modifie_par_setstate.py` : 30 cas ajoutés, 21 rouges sans la correction. Dont deux listes
  ancêtres, chacune avec un englobant sorti, que le `__setstate__` vide, double, remplace, ou quitte en levant.
- Mémoire stable sur ces chemins, erreurs comprises : 4 × 3000 lectures par geste, `rehydrate` vrai et faux.
- `__setstate__` qui appelle lui-même `loads` : correct (`w13/imb50.py`).
- Relecture : 6000 documents sans changement de liste, identiques avant et après (`loads`, itération, `obj=`,
  `updatables_classes`, `object_hook`, `end_object`, `end_array`).
- Suite complète, .so PGO : 3278 réussis, 5 sautés, aucun échec en 3.12.13, 3.13.14 et 3.14.6.

## Limite : pop() sur une liste ancêtre
L'englobant étant sorti, `pop()` retire l'élément d'avant. Auparavant il retirait l'enveloppe, remise ensuite : le
résultat était juste par chance. 10 000 graphes par geste contre pickle (`w13/fz50.py`) :

| geste du `__setstate__` | réparés | justes devenus faux ou en erreur |
|---|---|---|
| pop() | 138 | 52 |
| pop(0), clear, append, insert, reverse, doublement, aucun | 131 à 278 | 0 |

pickle, lui, montre une liste encore vide : il la remplit par lots. Aucun des deux ordres ne le reproduit.

Un tel document peut donc maintenant lever une erreur à la lecture (37 des 52). Arbitrage du Superviseur (01/01/2027) :
limite acceptée. Depuis DAT-49, pop() sur la liste qui contient l'objet lui-même retire déjà l'élément d'avant ; les
englobants suivent la même règle. Son essai (graine 77, 4000 graphes par geste) : pop 46 réparés, 30 dégradés ; les
autres gestes 43 à 109 réparés, 0 dégradé.

## Reste : DAT-51
Le même défaut par les constructeurs (`__init__`, `__new__`), trouvé par le Superviseur, inscrit au TODO.
