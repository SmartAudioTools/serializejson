[DAT-35] [DAT-36] [DAT-37] [DAT-38] [DAT-39] [DAT-40] [DAT-41] [API-26] [FIL-20] Relire dans un objet vivant (`obj=`), clés et arguments dict, suites d'append (W13, 30/12/2026)

## Demande

Défauts trouvés par le Superviseur et par W13 pendant les lots DAT-28 à DAT-34, inscrits à `TODO - Corruption de donnees.txt`. Cadre : Baptiste, 29/12/2026, « traite le maximum d'items sans limite de quotas ».

## Avant

- **DAT-35** : un dérivé de dict qui est son propre `__dict__` était illisible.
- **DAT-36** : avec `rehydrate=False`, un dérivé partagé levait `TypeError` ; une classe à `__getnewargs__` recevait un attribut `__new__` ; un argument partagé restait un dict brut.
- **DAT-37** : un dérivé de Counter relu dans un vivant vide restait vide, en silence.
- **DAT-40** : par défaut, `K(K(0))` relu dans une copie de lui-même donnait `K(K(K(0)))` ; un argument partagé avec le reste du document était dédoublé ; un vivant qui servait à deux places était rendu aux deux, même si le document y a deux objets.
- **DAT-41** (trouvé ici, préexistant, voie par défaut) : `loads(dumps(K(0)), obj=<K(3)>)` gardait 3 en silence. Même défaut pour `""`, `False`, `None` et `0.0`. `K(None)` avec `rehydrate=False` était créé sans passer par `__init__`.
- **DAT-38** : un `$ref` vers la valeur d'une clé non str (tuple, nombre) d'un dict portant aussi `"__init__"` ou `"__class__"` était écrit « .[1,2] », que la lecture refusait.
- **DAT-39** : un dict seul argument portant `"__class__"` était relu comme arguments nommés.
- **API-26** : dans un fichier ouvert en `"ab"`, `Encoder.append` n'écrivait rien avant `close()`.
- **FIL-20** : né d'API-23. Mémoire pleine au dépôt du dernier bloc : l'ajout était décompté deux fois.

## Choix

- **Argument unique** : écrit sans liste autour, `0` passait pour « pas d'argument ». Seuls une liste, un tuple ou un dict vides le signifient.
- **Comparer les arguments** : une valeur modifiable (liste, dict, objet) égale mais distincte compte pour différente. Sinon l'ancien objet reste, et le partage écrit dans le document est perdu. Écarté : comparer les partages après coup, qui demande tout le document en mémoire.
- **Un vivant n'est adopté qu'une fois par lecture** : registre `{id: vivant}` commun au C et au Python, créé à la première recherche, effacé en fin de lecture. Il n'inscrit que les adoptés ; l'ancien registre, rejeté le 19/09, inscrivait tout objet construit.
- **Recherche du vivant** : le pas « même classe » devient une liste ; en tuple, il était confondu avec une clé de dict. S'il termine le chemin, il n'y a pas d'homologue : on tombait sur le parent.
- **`rehydrate=False`** : un vivant construit avec arguments n'est gardé que si ses arguments s'appliquent, sinon il est recréé. La racine reste le même objet, voir plus bas.
- **DAT-38** : chemin écrit `['[1,2]']`, forme que l'index et la lecture emploient déjà.
- **DAT-39** : tout dict seul argument est écrit dans une liste. Les autres dicts l'étaient déjà : le format ne change que pour ceux qui étaient illisibles.
- **API-26** : l'élément est vidé, le « ] » attend `close()`. En `"ab"` on ne peut pas l'écraser.
- **Racine passée en `obj=`** (points de la relecture) : ses arguments sont maintenant comparés dans le mode par défaut aussi, elle était adoptée telle quelle. S'ils diffèrent sans pouvoir s'appliquer par leur nom, `__init__` est rappelé sur elle sans la vider, son état remis si `__init__` échoue : ce que le constructeur relie à `self` reste juste, et ses attributs absents du document sont gardés. Pas de rappel si les arguments non modifiables égalent ceux que rend son propre réducteur (argument `l`, attribut `_l`). Écarté : la vider d'abord, elle perdait ses attributs hors document et ses enfants vivants (vu par le Superviseur). Classe à `__new__` : elle reçoit en plus des siens les attributs et les `__slots__` d'un neuf ; une référence du neuf à lui-même y vise alors le neuf (limite). Exceptions : contenu tenu par un type compilé (`date`), le neuf est rendu ; objet Qt, gardé comme avant, une fenêtre racine ne se remplace pas. Écarté : lever une erreur, qui casserait des lectures aujourd'hui acceptées.
- **Racine non autorisée** : refusée ou laissée en dict, jamais modifiée, sauf si elle est nommée dans `updatables_classes` comme avant.
- **Sans argument** : avec `updatables_classes`, l'absence d'argument passait pour l'argument `None` et l'objet vivant était recréé.

## Changements visibles

- En mode par défaut, la racine passée en `obj=` prend les arguments du document ; ils étaient ignorés en silence.
- `loads(obj=x, rehydrate=False)` rend un objet neuf si `x` n'est pas de la classe du document ; `x` était rendu inchangé.
- `obj=` avec `rehydrate=False` et sans `updatables_classes` met à jour l'objet racine. Avant, il était rendu intact et le document ignoré.
- Une liste modifiable du vivant est remplacée, plus prolongée.
- Un objet dont un argument est modifiable, et ne se retrouve pas sous le même nom, est recréé au lieu d'être gardé.

## Limites

- En mode par défaut, `obj=` d'une autre classe que le document reste rendu tel quel, comme avant : inscrit en [DAT-42] ; Baptiste a choisi le 31/12 d'y lever une erreur, à coder dans un item à part.
- `rehydrate=False` : un attribut périmé d'un vivant construit avec arguments reste.
- DAT-35 : un tel objet VIDE est relu sans que `__dict__` soit lui-même ; pickle ne le rend pas non plus quand il est plein.
- DAT-38, DAT-39 : les documents déjà écrits avec ces défauts restent illisibles.

## Vérifications

- `tests/test_mise_a_jour_partages.py` : 81 réussis avec ; 36 échecs sans sur les 56 premiers. `tests/test_etat_renvoi.py` : 12 échecs sur 13 sans.
- Documents au hasard, comparés au graphe d'origine (3.13, hors PGO) : adoption par défaut (`d40.py`, graines 3 à 8) aucun écart ; quatre modes (`fzo.py`, graines 1 et 2, 3000 documents, 24000 lectures) aucun résultat faux ni partage perdu. Refait avec DAT-38 et DAT-39 corrigés, graines 1 à 4 : 48000 lectures, aucune erreur ni écart ; graines 5 et 6 rejouées sur le code final : aucune.
- `tests/test_dict_argument_et_cles.py` : 19 échecs sans. `test_fichier_en_mode_ajout_elements_ecrits` : rouge sans.
- FIL-20 : pas de test au dépôt, la panne ne se provoque pas de l'extérieur. Éprouvé sur deux copies où le dépôt du dernier bloc lève `bad_alloc` à la demande : sans le correctif `wait_writes` ne rend pas la main en 10 s, avec il la rend, et le fichier contient les ajouts d'avant et d'après.
- Code final (31/12, seconde relecture corrigée : racine construite sur place, instance unique gardée) : PGO ×3 (2,52 Mo chacun), suite complète 2293 réussis, 5 sautés, 0 échec en 3.12.13, 3.13.14 et 3.14.6. Goldens inchangés.
- Vitesse, PGO 3.13, machine chargée (≈ 68) : lecture avec et sans `$ref`, écriture et append (petit, 20 Ko, 1 Mo) restent dans l'écart du témoin A/A. Ce bruit atteint 30 % : une petite régression ne serait pas vue ; à remesurer au calme.
- Non corrigé, préexistant : API-27 (fichier `"ab"`, append après une erreur de sérialisation).
- `rehydrate=False` avec arguments de constructeur : un attribut absent du document est désormais gardé, il était supprimé, racine ou imbriqué ; il peut venir des arguments, et l'argument lui-même était supprimé avec lui.
- Retouche du 31/12 au soir (racine non vidée) : python seul, `.so` de la PGO de 18:29 gardés ; 24 cas de test ajoutés.
- Suite complète après la retouche : 2317 réussis, 5 sautés, 0 échec en 3.12.13, 3.13.14 et 3.14.6 ; `fzo.py` graines 1, 2, 7 (36000 lectures) et `d40.py` graines 11 et 12 : aucun écart. Sans la retouche, 17 des 24 cas ajoutés échouent.
