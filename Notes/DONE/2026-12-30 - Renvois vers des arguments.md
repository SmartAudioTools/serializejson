DAT-28, DAT-30, DAT-32, DAT-33, DAT-34

# Renvois vers les arguments d'un constructeur, et conteneurs relus dans un objet vivant

Demande : le Superviseur (30/12/2026), lot C avec une seule PGO. Défauts tous préexistants, à la LECTURE : le format ne
change pas, les documents déjà écrits se relisent maintenant juste.

## Causes et corrections
- DAT-30, DAT-33 : `root[0].__init__[0]` désigne un argument ÉCRIT, mais il était cherché sur l'objet déjà construit.
  Le lecteur C garde les arguments de chaque objet construit (`argsEcrits`), seulement si le texte contient
  `.__init__` ou `.__new__` (toujours pour un flux) ; une enveloppe encore ouverte les donne depuis son dict.
- DAT-28 : clé composée (tuple) d'un chemin décodée par `_decode_cle_exotique` ; `.__new__` d'un tuple déjà construit
  est le tuple lui-même.
- DAT-32 : un dict fermé ayant sa propre clé `"__class__"` n'est plus pris pour une enveloppe en cours.
  La règle est dans une seule fonction, `sj_enveloppe_ouverte`, servant au chemin et à sa cible.
- Retouche demandée par le Superviseur : `{"__class__": M(a, a)}` était passé d'une erreur à un résultat faux en
  silence. Même cause que DAT-32 : le dict, déjà décodé, était pris pour une enveloppe à cause de sa clé.
  `.__init__` / `.__new__` d'un dict exact est maintenant sa clé quand elle existe.
- Retouche, mémoire en lecture d'un flux : les arguments faits de seules valeurs simples, et ceux de numpy, bytes et
  bytearray, ne sont plus gardés. Aucun renvoi vers la liste d'arguments elle-même trouvé (tuple partagé,
  `__reduce__` et `__getnewargs__`) : l'écrivain réécrit le tuple ou vise l'attribut.
- DAT-34 : `.nom` d'un dérivé de dict cherche l'attribut, puis la clé (dotdict).
- DAT-34, `obj=` : un dérivé de dict ou de list écrit VIDE rendait le vivant avec ses anciens éléments, en silence.
  Un dérivé vivant de dict, list ou deque qui a des éléments n'est plus jamais adopté (`SjConteneurPlein`,
  `_conteneur_plein`) : remplacé par un neuf, comme il l'était déjà quand le document avait des éléments.
- Pile `decoder.ancestors` (mise à jour, `rehydrate=False`) : un renvoi résolu par le C y laissait un ancêtre de trop,
  et une enveloppe intérieure restait un dict brut. Trouvé en testant ce lot.
- Mise à jour (`obj=`, `rehydrate=False`, `updatables_classes`), Python seul : un vrai dict ayant une clé
  `"__class__"`, déjà recréé, était repris pour une enveloppe, partagé ou non (`_dicts_recrees`) ; un objet modifiable sous un dict
  intermédiaire restait un dict, seul le parent direct étant marqué (`node_has_descendants_to_recreate`).
- `__setstate__` cherché sur la classe aussi dans l'écrivain C (suite de DAT-31).

Écarté : relire l'argument sur l'objet construit par son nom (`inspect.signature`) : faux dès que le constructeur
transforme ou ne garde pas l'argument.

Écarté après essai : vider le vivant puis le remplir sur place. La relecture et les mesures ont montré trois pertes
absentes d'avant : contenu perdu si la lecture échoue plus loin (document coupé, classe interdite), contenu passé en
argument de `__init__` effacé après l'adoption, même vivant à deux places écrasé par la seconde lecture.

## Limites
- Flux (non relisible) : les arguments composés restent en mémoire jusqu'à la fin de la lecture. 40 objets recevant
  chacun une liste de 100 000 entiers : pic de 141 Mo au lieu de 3 Mo. Tableaux numpy : 123 Mo, comme avant.
- Encore en erreur, comme avant (jamais en silence) -> DAT-38 (clé tuple dans un dict ayant une clé `"__init__"` ou
  `"__new__"`), DAT-39 (argument unique qui est un dict ayant une clé `"__class__"`).
- `obj=` : argument imbriqué de même classe faux et objet partagé dédoublé, comme avant -> DAT-40. Mise à jour avec
  `rehydrate=False` : il reste des faux et des erreurs -> DAT-36 (chiffres au TODO).
- Dérivé de Counter relu dans un vivant VIDE : contenu perdu, comme avant ce lot -> DAT-37 (ouvert).
- Classe à éléments qui n'est ni dict, ni list, ni deque : remplacée si le document a des éléments ; écrite VIDE, le
  vivant garde ses anciens éléments, comme avant (on ne sait pas la vider).
- Les objets contenus dans le conteneur vivant ne sont pas adoptés : ils sont reconstruits, comme avant.

## Preuves (exécuté)
- `tests/test_renvois_vers_arguments.py` : 280 tests, 208 rouges sans la correction, 32 rouges avec la
  première version du lot (avant les retouches).
- Fuzz des arguments du Superviseur (`fza.py`, graines 1 à 4, 6000 documents, construction ordinaire 3.13), avant -> après :
  3082 erreurs et 1013 faux devenus justes, 12 faux devenus erreurs, 272 erreurs inchangées ; 0 erreur devenue
  fausse, 0 faux restant, aucun juste perdu. Rien n'y relève donc de DAT-26. Même bilan avec `rehydrate=False`
  (284 erreurs restantes, 0 faux). En itération, 5844 erreurs avant comme après, 0 faux.
- Fuzz de mise à jour (`fzo.py`, graines 1 et 2, 3000 documents relus dans une copie du même objet), avant -> après :
  `obj=` : 1161 erreurs et 314 faux devenus justes, 87 erreurs et 12 faux devenus justes en valeurs mais objet partagé
  dédoublé, 2 erreurs devenues fausses (DAT-40), aucun juste perdu dans ce tirage. Le tirage plus
  large du Superviseur en a trouvé 1 sur 40000 environ : valeurs égales, partage perdu (DAT-40). `rehydrate=False` avec `updatables_classes` :
  410 erreurs et 1007 faux devenus justes, 53 erreurs devenues fausses, 1 juste devenu erreur (DAT-36).
- Fuzz du Superviseur, 3.13, 4 jeux de 2500 documents : graine 7000, 4026 documents en TypeError avant, 0 après, aucun
  juste perdu ; graine 9000 (nouvelle) : 0 échec.
- 16 000 tours de lectures, dont une en erreur : ni objets ni mémoire en hausse.
  (fuite mesurée à 16 000 tours et graines 7000 et 9000 : construction ordinaire ; graine 11000, 0 échec : PGO.)
- PGO × 3 (312, 313, 314) de la version finale, puis suite complète : 1560 réussis, 1 sauté en 3.12.13, 3.13.14 et 3.14.6.
  `fza.py` (graines 1 à 4), `fz.py` (graine 41000), mémoire du flux et fuite refaits sur cette PGO.
- Lecture en échec (document coupé, classe interdite), avec et sans `updatables_classes`, `rehydrate` True et False : le
  conteneur vivant est intact, comme avant (16 cas). Un objet ordinaire imbriqué, déjà lu, garde ses nouvelles valeurs :
  c'était déjà le cas.
- Coût, 3.13 PGO, machine chargée (charge 27 à 37), 5 passages alternés avec témoin A/A, minimum en µs, lecture avec
  renvois / sans / écriture : dépôt 3716 / 1161 / 1156, même code recopié 3660 / 1253 / 1146, ce lot 3624 / 1219 / 1204.
  Écart dans l'étendue du témoin ; un surcoût de quelques pour cent ne serait pas vu.
- Deux autres relectures des retouches : la première a trouvé deux lectures en mise à jour cassées par le lot, la
  seconde (72 000 cas, aucun juste perdu) le même dict partagé, encore faux ; corrigés et testés. Non relus : réentrance
  sur un même Decoder, `__setstate__` en mise à jour.
- Deux relectures par un agent : la première a trouvé la perte de contenu décrite plus haut, la seconde (2 496 cas) un
  écart entre C et Python pour une classe qui redéfinit `__len__`, corrigé et testé.
