DAT-52, DAT-53

# Mise à jour avec obj= d'une liste copiée par un constructeur ; objet contenu dans ses propres arguments

Demande du Superviseur (01/01/2027) : « DAT-52 : cause à prouver, comparer à la lecture sans obj= ; même règle de
coût. » ; « EstScalaire est le double exact de SjSimple, et PeutTenirListe refait SjArgsSansCible / SjSuiteSimple […]
Appelle l'existant, retire les deux neuves » ; « DAT-53 : au minimum une erreur qui nomme la classe et dit que l'objet
est contenu dans ses propres arguments. Le lire comme pickle seulement si c'est simple et sans coût ; sinon dis-moi
pourquoi. »

## DAT-52 : `loads(t, obj=vivant, rehydrate=False)`
- Cause : `Decoder._maj` versait d'un coup tous les noeuds bruts dans la liste, puis les remplaçait un à un. Un
  constructeur ou un `__setstate__` qui copie la liste y trouvait son enveloppe et celles des éléments suivants.
  Sans `obj=`, la même lecture est juste (`[1]`).
- Correction : la liste (ou le dict neuf) est vidée puis remplie au fur et à mesure, si le document a des renvois
  (`_avec_renvois`, posé aussi par le C : les renvois suivis au vol ne laissent pas de marqueur en python).
- Écarté : remplir toujours au fur et à mesure, +9 à +18 % d'instructions sans renvoi sur de petites listes ;
  `_renvois_connus` comme drapeau, aveugle aux renvois suivis par le C.

## Doublons C
`EstScalaire` et `PeutTenirListe` retirées ; `SjArgsSansCible` et `SjSuiteSimple` les remplacent.

## DAT-53
- Renvoi vers l'objet, seul argument d'un objet interne : le marqueur était pris pour des arguments nommés
  (« unexpected keyword argument '$ref' »). TypeError qui nomme la classe et le renvoi.
- PERTE SILENCIEUSE trouvée au passage, préexistante : à la racine ou en attribut, le renvoi crée l'objet avec les
  seuls arguments déjà lus. `K([N(k)], 7)` était relu avec `y = None` ; un argument encore ouvert était passé à l'état
  de dict. Les arguments passés sont comparés à la fin du document à ceux du document : TypeError s'ils diffèrent.
- Pas lu comme pickle : pickle écrit les arguments en entier puis l'objet à l'endroit de la boucle. Notre document nomme
  l'objet par son chemin, et les arguments suivants ne sont pas encore lus quand le renvoi arrive. Il faudrait lire
  d'avance, ou créer l'objet après ses arguments et corriger ce que les constructeurs internes ont déjà copié.
- Restent lus : cycle par le dernier argument, quand il est un conteneur ordinaire.

## Coût
Instructions, .so PGO 3.13, témoin A/A jusqu'à 0,8 %.
| documents | avant → après |
|---|---|
| lecture sans obj=, sans renvoi | -0,5 à +0,6 % |
| lecture sans obj=, avec renvois | -0,2 à +0,7 % |
| obj=, sans renvoi, listes et dicts | -2,7 à +1,3 % |
Le drapeau coûte une lecture d'attribut par liste ; elle est compensée en ne cherchant plus un objet absent parmi les
vivants déjà pris. Pire cas : +1,1 à +1,3 % sur une liste plate de 2000 entiers relue avec obj=.

## Preuves
- 12 000 graphes à cycles contre pickle, quatre modes (`w13/fz52.py`), plus 3 gestes sur la liste × 3000 : avec `obj=`,
  plus aucune enveloppe brute dans ces graphes hors le reste DAT-55 ; aucune lecture juste dégradée ; toute lecture devenue erreur
  était fausse avant.
- `tests/test_objet_dans_ses_arguments.py` et `test_mise_a_jour` : 43 rouges sans la correction, tous verts avec.
- Relecture : deux régressions trouvées et corrigées avant le rendu, chacune avec son test. `dotdict=True` copie le dict
  argument à sa fermeture (pris pour un argument perdu) ; un constructeur qui relit avec le même décodeur retirait la
  liste des renvois. Écarté pour cela : ranger les arguments passés dans un attribut du décodeur, ils sont portés par
  le marqueur lui-même. 4000 graphes de plus avec `dotdict=True`, aucun juste dégradé.
- Relecture du Superviseur : pour une classe NON autorisée, l'erreur « is not in authorized_classes » était masquée par
  la nouvelle. Elle est de nouveau rendue telle quelle ; test rouge sans, vert avec.
- Suite complète, .so PGO : 3367 réussis, 5 sautés, 0 échec en 3.12.13, 3.13.14 et 3.14.6. Mémoire comme avant.

## Restes, préexistants, inscrits
- DAT-54 : un constructeur ou un `__setstate__` qui copie un DICT ancêtre y garde l'enveloppe.
- DAT-55 : un constructeur qui copie une liste contenant directement son propre objet garde `{"$ref": "root"}`.
- DAT-56 : un constructeur qui relit avec le décodeur en cours perd les renvois en attente.
