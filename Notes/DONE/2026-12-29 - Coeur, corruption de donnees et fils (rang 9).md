# Cœur, corruption de données et fils (rang 9) — Worker 9, 29/12/2026

## Demande

Baptiste, 29/12/2026 15:48, au menu du Superviseur (« Il reste 14 items ouverts dans les TODO … Ouvrir un
Worker 9 dessus ? ») : « traite tous les itmes , meme si on consomme du quotas ».
Brief : `serializejson_essais/equipe/briefs/Worker_9.md` (DAT-8/9/11/13/14/15, FIL-4, CRA-10, DOC-4,
API-12 partie `__init__.py`).

## DAT-8 — index périmé à taille égale

**Défaut reproduit** (`serializejson_essais/equipe/w9/dat8.py`) : `{"aaaa": [0..199], "bbbb": [200..399]}`
écrit avec son sidecar, puis réécrit SANS index en échangeant les deux clés (même taille) :
`load(p, path="root['bbbb']")` rendait `[200, 201, …]`, la valeur de `aaaa`, sans erreur. La fraîcheur
(`root == [0, taille]`) passait, et le test « deux octets » (la tranche ouvre et ferme un conteneur) aussi.

**Correctif** (`indexation._bien_borne`, appelé par `charge` pour toute entrée autre que `root`) : on relit
ce qui entoure la tranche. Derrière : « , » ou la fermeture du parent. Devant : pour un membre de dict ou
un attribut, la clé du DERNIER segment du chemin suivie de « : » (chaîne json décodée, comparée à la clé
du segment désechappée comme `chemin_cle` l'a échappée) ; pour un élément de liste, « [ » ou « , ».
Une valeur json qui commence au bon endroit a une fin unique : clé juste + tranche relue entière = l'objet
demandé. Un écart lève `IndexDecale` (« the index … is stale »), comme le décalage d'un octet déjà testé.
Coût : deux lectures de 256 octets (+ 6 × longueur de la clé) par tranche chargée.

**Reste non attrapé, écrit dans le code** : un ÉLÉMENT de liste dont le rang a changé et dont la place tombe
pile sur le début d'un autre élément (aucun texte ne dit le rang ; le compter coûterait la lecture du parent).

**Alternatives écartées.**
- Date du sidecar comparée à celle du document (sidecar plus vieux = ignoré) : attrape À TORT toute copie
  où le sidecar arrive avant le document (`cp -r`, Dropbox, rsync dans un ordre quelconque) — l'index serait
  ignoré en silence ; et la résolution grossière des dates (≈ 4 ms) laisse passer une réécriture rapide.
- Empreinte du document dans l'index : la vérifier demande de lire tout le document, ce que l'index évite.
- Repli silencieux sur la lecture du document entier au lieu de lever : écarté pour rester dans le choix
  existant (`test_index_decale_crie` : un index faux CRIE).

**Compléments après relecture** (deux faux rejets d'index FRAIS, reproduits par le relecteur) :
- attribut au nom porteur d'un point (`root.a.b` = attribut « a.b ») : la clé lue est acceptée si le
  chemin finit par « .<clé> » ;
- indentation profonde (> 256 octets de blancs) : la fenêtre de relecture double tant que des blancs ou la
  clé la remplissent (verdict « fenêtre insuffisante » distinct de « faux »), jusqu'au début du fichier.
Tests : `test_index_attribut_a_point_reste_frais`, `test_index_profond_indente_reste_frais`.
Seconde relecture (16 h 42) : trois autres cas, reproduits. Deux faux rejets venaient de ce correctif, le
troisième est un défaut silencieux qui existait avant lui :
- document COMMENTÉ (`/* */`, `//`, admis par le décodeur) : si un « / » se trouve devant la tranche ou
  derrière elle, l'index est cru comme avant DAT-8. Pour une clé contenant « / », le contrôle de DAT-8 en
  est affaibli : c'est accepté ;
- attribut nommé « a[0] » (`root.a[0]`) : si un « : » précède la tranche, la voie de la clé s'applique,
  avec la même acceptation par suffixe que pour le point ;
- `_SEGMENT` sans `re.S` coupait une clé à saut de ligne : `root['a\nb']['in']` rendait `root['in']`.
  C'est un AUTRE objet, sans erreur, et cela précédait DAT-8.
Tests : `test_index_document_commente_reste_frais` (×2), `test_index_attribut_a_crochet_reste_frais`,
`test_index_cle_a_saut_de_ligne`. `tests/test_indexation.py` : 75 tests verts (3.13).

**Preuve.** Rouge avant : `dat8.py` rendait la valeur de `aaaa`. Vert après : `tests/test_indexation.py::
test_index_perime_a_taille_egale_crie` ; aucun faux rejet sur les graphies de clés difficiles
(`test_index_cles_echappees_restent_fraiches` : « a\ », « a\\b », « x']y », non-ASCII, guillemet, « a,"b »,
élément de liste) ; `tests/test_indexation.py` 69 verts (3.13).

## DAT-9 — références empruntées tenues pendant RECURSE

**Défaut reproduit** (`serializejson_essais/equipe/w9/dat9.py`, `-X dev`) : un élément dont `__reduce__` vide
la liste qui le contient → **segfault** (liste générique, liste de flottants à tête hétérogène, tuple dans
une liste) : la boucle relisait `PyList_GET_ITEM(object, i)` au-delà de la nouvelle taille et récursait sur
des éléments libérés. Dict : pas de plantage, mais un dict qui GRANDIT sous l'écrivain sortait des clés
ajoutées en cours de route, sans erreur (« dict_croit » : 23 698 octets au lieu de l'erreur).

**Correctif** (`rapidjson.cpp`) :
- macro `RECURSE` : la valeur est tenue (INCREF/DECREF) le temps de la récursion — UN seul endroit couvre
  toutes les boucles (listes, tuples, dicts, état, recette, plan), puisque chaque conteneur tenu garde ses
  enfants vivants ; coût : un INCREF/DECREF par récursion (les str et scalaires en ligne n'y passent pas) ;
- liste générique : taille relue à chaque tour ;
- dict trié : valeurs ET clés tenues dès la collecte (une mutation libérait les SUIVANTES, et le tampon
  UTF-8 de leur clé, avant leur tour) ;
- dict non trié : un changement de taille pendant la récursion lève `RuntimeError("dictionary changed size
  during serialization")`, comme l'itération python.

**Compléments après relecture** (relecteur, 29/12 16 h 27 — deux segfaults restants, reproduits) :
- voie « plan de forme » (dict de mêmes clés que le précédent à cette profondeur) : valeurs collectées
  empruntées → tenues (`SjOwnedRefs`) + même contrôle de taille ;
- attributs d'objet (`FastAttr`, voie `__dict__`) : clé (dont le tampon UTF-8 est lu) et valeur tenues ;
  la voie slots les tenait déjà ;
- arguments `__init__`/`__new__` écrits en liste : taille relue à chaque tour.
Tests : `test_dict_de_meme_forme_vide_pendant_l_ecriture`, `test_attributs_vides_pendant_l_ecriture`
(rc 139 sur le .so 3.14 d'avant, verts après).

**Alternative écartée** : INCREF/DECREF dans chaque boucle (≈ 20 sites) — plus long, et un site oublié
suffit ; la macro ne peut pas en oublier. Les voies typées (listes homogènes d'int, float, bool) n'appellent
aucun code python : rien à tenir.

**Reste, sans correctif** : un `__getstate__` qui vide son propre dict d'état pendant l'écriture rend un
état tronqué sans erreur (aucune mémoire touchée ; les boucles d'état n'ont pas le contrôle de taille).

**Preuve.** Rouge avant : segfault (`dat9.py liste|liste_flottants|tuple_liste`). Vert après (build 3.13
hors PGO) : `tests/test_donnees_fausses.py::test_liste_videe_pendant_l_ecriture`,
`::test_dict_qui_change_de_taille_pendant_l_ecriture` ; fichier entier 44 verts.

## DAT-13 — anciens $ref vers une clé à antislash ; json_path() non échappé

**Défaut** : depuis DAT-5, « \ » échappe « \ » et « ' » dans un segment ['…'] de chemin. Un document
écrit AVANT, dont la clé finit par « \ » (`root['a\']['x']`) ou contient « \\ », ne se relisait plus :
KeyError (« a']['x »). `Encoder.json_path()` rendait la clé brute (illisible par le résolveur).

**Correctif** :
- `rapidjson.cpp`, `sj_resolve_ref_path` : si la lecture échappée échoue (clé absente ou segment non
  fermé) et que le segment contenait un échappement, relecture dans l'ANCIENNE grammaire (fermeture
  sur le premier « '] », clé brute) ;
- `tools.from_name` : même repli — le chemin est réécrit dans la grammaire actuelle
  (`indexation.chemin_cle`) et relu ; l'erreur d'origine remonte si le repli échoue aussi ;
- `encoder_json_path` : clé passée par `sj_chemin_cle`, comme les $ref écrits.

**Alternative écartée** : détecter la version du document (aucune marque de version dans le format) ;
priorité à l'ancienne grammaire (un document neuf à clé « a\\ » serait mal lu).
Ambiguïté résiduelle : un document neuf où les DEUX lectures trouvent une clé est lu dans la grammaire
neuve (correct pour lui).

**Preuve.** Rouge avant (HEAD, .so 3.13 et tools.py de HEAD) : 4 échecs KeyError. Vert après :
`tests/test_donnees_fausses.py::test_ancien_ref_vers_cle_a_antislash` (« a\ », « a\\b », « \ », voies C et
python) et `::test_json_path_echappe_la_cle`.

## DAT-14 — cycle sous un set : ValueError claire au lieu de RecursionError

**Défaut reproduit** (`w9/dat14.py`) : `p.me = p`, `dumps({p})` → RecursionError (C stack). Même chose pour
un cycle passant par une liste interne au set. Depuis DAT-12, rien n'est inscrit au mémo sous un set.

**Correctif** (`rapidjson.cpp`, macro `RECURSE`) : sous un set (`sousEnsemble > 0`), chaque objet (sauf
int, str et float exacts) est empilé dans `PathTracker::ancetresEnsemble` le temps de sa récursion. S'il
y est déjà, c'est un cycle : `ValueError("cyclic reference inside a set or frozenset element: a $ref
cannot point into a set")`. Coût hors set : un test d'entier par récursion.

**Alternative écartée** (piste du TODO) : inscrire au mémo sous le set et lever si un $ref vise la cible.
Elle lèverait aussi sur un simple PARTAGE (`[{r}, r]`, écrit deux fois aujourd'hui, sans erreur), ce qui
ferait régresser DAT-12. Seul le cycle est irreprésentable.

**Preuve.** Rouge avant : RecursionError. Vert après : `tests/test_donnees_fausses.py::
test_cycle_dans_un_set_erreur_claire` (cycle direct, cycle via une liste, partage sans cycle toujours
accepté) ; fichier entier 49 verts (3.13 hors PGO).

## Arrêt au seuil de contexte (83 %)

Traités : DAT-8, DAT-9, DAT-13, DAT-14. DAT-11 : piste A retenue par le Superviseur (six conditions), non
commencé. Non commencés : DAT-15, FIL-4, CRA-10, DOC-4, API-12 (partie `__init__`).

## Cinq points du Superviseur (n° 13, 17 h 58), après relecture du diff entier

1. DAT-8 : la tolérance des commentaires réagissait à n'importe quel « / » dans la tête, si bien que des clés « a/aa » et « b/bb »
   échangées à taille égale rendaient le mauvais objet. Elle ne réagit plus qu'aux marqueurs `*/` et `//`. Test :
   `test_index_cles_a_barre_echangees_crie`.
2. DAT-9 : dans le dict non trié et dans les deux boucles d'état (`state_obj`, getstate et setstate), la CLÉ n'était pas
   tenue. Le segment de chemin pointe sur son tampon UTF-8, et un `__reduce__` qui vide puis remplit le dict à taille égale
   le libérait. La clé est maintenant tenue, avec un INCREF/DECREF autour de PATH_PUSH/POP. Test :
   `test_cle_non_ascii_tenue_pendant_l_ecriture`, rouge sur le .so intermédiaire sous PYTHONMALLOC=debug, vert ensuite.
3. Liste générique et boucle des arguments : relire la taille à chaque tour faisait boucler sans fin un default() qui
   ajoute. La boucle est maintenant bornée à la fois par la taille d'origine et par la taille courante. Test :
   `test_liste_qui_grandit_pendant_l_ecriture_termine`, qui ne finissait jamais sur le .so intermédiaire.
4. DAT-13 : une assertion directe sur `json_path()` (`root['a\\']['x']`) vise maintenant `encoder_json_path`. Le repli de
   `from_name` couvrait seul l'ancien test. Avec l'ancien .so, le test est rouge.
5. Deux tests ajoutés pour les voies qui n'en avaient pas : `test_dict_trie_vide_pendant_l_ecriture` (sort_keys) et
   `test_args_vides_pendant_l_ecriture`. Tous deux plantent (core dump) sur le .so d'avant DAT-9.

## Bilan W9

Quatre items sur dix sont traités : DAT-8, DAT-9, DAT-13 et DAT-14 (le seuil de contexte est atteint).
Le Superviseur a statué le 29/12 à 18 h 18 : DAT-11, DAT-15, FIL-4, CRA-10, DOC-4 et API-12 (partie `__init__`) sont HORS
PÉRIMÈTRE et passent à W11. DAT-11 a été rendu à « A FAIRE ». La piste A est validée par le Superviseur, avec six
conditions ; elles sont dans son message et ont été relayées au registre de W9.
