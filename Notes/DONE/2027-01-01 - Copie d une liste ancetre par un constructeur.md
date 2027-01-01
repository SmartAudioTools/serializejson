DAT-51

# Un constructeur copie une liste ancêtre encore ouverte

Demande du Superviseur (01/01/2027) : « Ensuite : DAT-51. Cause à prouver. Compare à pickle. Mesure le coût sur les
documents sans renvoi et sur ceux à renvois dont les classes ont un __init__ ; s'il est visible sans renvoi, ne code pas
et rends-moi les chiffres. Un lot séparé. »

## Défaut (préexistant, silencieux)
`I.__init__(self, l)` fait `self.w = list(l)` ; `l = [1, I(l), 2]` : la copie gardait un dict brut `{"__class__": ...}`.
Même chose avec `__new__`, et pour les objets qui contiennent `I(l)`.

## Cause, prouvée par la correction
La voie du constructeur appelait la classe sans sortir les enveloppes ouvertes, contrairement à `__setstate__` (DAT-50).
En réhydratation, la propre enveloppe de l'objet était aussi dans la liste.

## Correction (`rapidjson/rapidjson.cpp`)
- `SjConstruit` et l'appel direct de la classe sortent ces enveloppes avant l'appel (`SortEnglobantes`, DAT-50). En
  réhydratation, la sortie vient après `SjChaine`, qui lit les positions dans les listes.
- Remise à la fin : par `EndObject` si l'objet se ferme, tout de suite si l'objet reste ouvert (première clé d'état).
- `PeutTenirListe`, neuve : rien n'est sorti si tous les arguments sont des scalaires, qui ne peuvent pas tenir une liste.
- `SortEnglobantes` reconnaît aussi un objet encore en capture (dict vide dans la liste).
- Écarté : isoler le code de classe dans une fonction à part. Coût visible sans renvoi, +0,8 à +1,5 % (hors PGO).

## Coût (instructions, .so PGO 3.13 ; témoin jusqu'à 0,6 %)
| documents | rehydrate=True | rehydrate=False |
|---|---|---|
| sans renvoi | 0,0 à +0,5 % | -0,3 à +0,2 % |
| avec renvois, arguments scalaires | +0,6 à +2,7 % | +0,2 à +1,3 % |
| avec renvois, objets imbriqués par leurs arguments | +4,1 à +4,4 % | +2,4 à +2,7 % |

## Preuves
- Sonde du Superviseur (`sup30/constr.py`) : 8 cas bruts → 0.
- 10 000 graphes à cycles contre pickle, deux modes (`w13/fz51.py`, graine 1) : enveloppes brutes 2096 → 0, justes
  11 281 → 12 366. Aucun juste dégradé, y compris quand le constructeur retire, vide, ajoute, insère, double ou inverse.
- Les 19 241 lectures qui aboutissent ont la structure de pickle hors contenu des copies (`w13/oracle51.py`). Les copies
  diffèrent : pickle remplit ses listes par lots, sa copie est vide là où la nôtre a les éléments déjà lus.
- `tests/test_ancetre_copie_par_constructeur.py` : 35 tests, 29 rouges sans la correction.
- Mémoire stable, constructeur qui lève compris ; PYTHONMALLOC=debug sans erreur.
- Relecture : aucun défaut introduit (setters, registre constructors, updatables_classes, dict, tuple, capture).
- PGO ×3 ; suite complète : 3313 réussis, 5 sautés, 0 échec en 3.12.13, 3.13.14 et 3.14.6. Fuzz, mémoire et relecture
  faits sur le .so 3.13 hors PGO, même source.

## Limites
- `loads(obj=..., rehydrate=False)` : défaut toujours présent, inscrit en DAT-52.
- Après `pop()` ou `clear()`, un renvoi devenu introuvable reste en `{"$ref": ...}` (3 lectures sur 20 000, comme avant).
- Objet contenu dans ses propres arguments : TypeError, comme avant, inscrit en DAT-53.
