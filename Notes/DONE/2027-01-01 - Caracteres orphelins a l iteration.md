API-32

# Itération : « } » orpheline et antislash hors d'une chaîne

Demande du Superviseur (01/01/2027) : « API-32, avec ces trois textes. Cherche la cause dans sj_scan_appended, sans
changer ce que lisent les autres formes qui s'en servent. »

## Cause (exécutée)
`sj_scan_appended` découpe le fichier en éléments, que l'analyseur lit ensuite. Deux caractères le trompaient :
- « } » sans « { » : le compte d'accolades passait à -1. Plus aucun élément ne se fermait ensuite, ou la « } » était
  avalée avec la fin de la liste. « [ } ] » rendait [].
- un antislash hors d'une chaîne : ignoré, il n'était rattaché à aucun élément. C'est le cas des trois textes du
  Superviseur : une chaîne s'y ferme plus tôt qu'il ne semble, et l'antislash suivant est dehors.

## Correction (`rapidjson/rapidjson.cpp`, `sj_scan_appended`)
Ces deux caractères ouvrent une valeur simple, comme n'importe quelle lettre inattendue. Elle est remise à
l'analyseur, qui la refuse. Aucune fonction neuve.
Écarté : lever l'erreur dans le scanner. `_bornes_maillons` (rattrapage d'un append) s'en sert aussi, et le message
aurait différé de celui de l'analyseur.

## Preuves
- Itération contre `json.loads` sur 3835 textes (sonde du Superviseur, `sup30/iterM.py`, 3.13) : 7 écarts de verdict
  avant, 0 après.
- Autres formes : 20 000 tirages de listes, de suites de documents et de listes tronquées, lus par 1, 3, 7 et 65536
  octets, soit 236 640 découpages : bornes et états identiques à l'ancien scanner (`w13/scan32.py`, 3.13).
  Un document juste n'a jamais ces caractères hors d'une chaîne.
- `tests/test_iteration_separateurs.py` : 79 cas ajoutés, 11 rouges sans la correction. Les autres étaient déjà
  refusés selon la taille de lecture ; ils gardent le comportement.
- Suite complète, .so PGO : 3248 réussis, 5 sautés, aucun échec en 3.12.13, 3.13.14 et 3.14.6.
- Coût, en instructions par passage, lecture d'avance coupée, deux mesures alternées par version : entiers seuls
  +0,2 % et +0,2 % ; petits dicts -0,1 % et +1,4 % ; dicts de 20 clés -1,2 % et 0,0 %. La même version varie de 2 %
  d'une mesure à l'autre : aucun coût visible.

## Rattrapage d'un append sur un fichier fautif
Essayé par le Superviseur (3.13 et 3.14, `sup30/scanN.py`) : append de deux éléments sur 8 fichiers, dont 5 ont une
« } » ou un antislash orphelin, octets écrits identiques avant et après. L'append ne signale pas ces fautes, comme avant.
