DAT-31

# Une classe dérivée de dict ou de list perdait son contenu à l'écriture

Demande : le Superviseur (30/12/2026, 13:34), « le plus grave, à faire AVANT DAT-30 ». Préexistant et silencieux.
`class D(dict)` : `dumps(D(a=1))` écrivait `{"__class__":"…D"}`, relu `{}`. Idem pour une classe dérivée de list.

## Cause
Le plan « attributs » (écriture rapide en C) était retenu pour ces classes : il n'écrit que les attributs. La voie
python écrivait déjà les éléments sous `"__items__"`, comme pour OrderedDict et deque.

## Correction
- `serializejson/__init__.py` : les dérivés de dict et de list ne prennent plus le plan « attributs ».
- `serializejson/tools.py`, `instance()` : une instance déjà construite d'un dérivé de dict était refusée comme si
  c'était un dict de description (exception à la lecture dès qu'elle avait un attribut).
- `_exploreToUpdate` (`obj=`, `rehydrate=False`) : `"__items__"` remplace les éléments de l'objet vivant, au lieu
  d'être posé en attribut. Le même défaut touchait OrderedDict et deque dérivés. Un document sans `"__items__"` vide
  l'objet vivant, sauf si la classe a son propre `__reduce__` (contenu transmis autrement). deque et defaultdict
  exacts restent recréés, comme avant.
- `instance()` : un dérivé de list se remplit par `extend`, même s'il a une méthode `update` à lui.
- Méthodes spéciales (`__serializejson__`, `__setstate__`, `__getstate__`, `__slots__`…) cherchées sur la CLASSE et non
  sur l'instance : avec `__getattr__ = dict.__getitem__` (recette courante), `dumps` levait
  KeyError('__serializejson__') ; avec `dict.get`, la mise à jour appelait None. Trouvé par le Superviseur sur ma
  première version. Le `__setstate__` d'une classe compilée (cas sklearn du commentaire) est bien sur le type.

Format : `"__items__"` existait déjà, aucun format nouveau. Un document écrit avant ne contient pas les éléments
perdus : il se relit vide, comme avant.

Écarté : écrire `"__items__"` depuis le plan C (plus rapide, mais du C et une PGO ; à rouvrir si un profil le montre).

## Limites
- Écriture d'un petit dérivé de dict : environ 3,5 µs, contre 1 µs pour un OrderedDict (machine chargée, 3.13).
  Objets ordinaires, dict et OrderedDict : même code qu'avant, mesures trop bruitées pour conclure à mieux.
- Par défaut, un objet vivant dérivé de dict ou de list (`obj=`) est remplacé par un objet neuf au contenu juste.
  Avant, il restait le même objet mais gardait son ANCIEN contenu. Suite en DAT-34.
- Mode update : un dérivé de list qui se contient lui-même lève TypeError (« unhashable »), comme un dérivé de dict
  avant et après ; avant, la liste gardait son ancien contenu sans erreur. Même erreur quand un dérivé de dict ou de
  list est partagé par deux attributs (`o.c = o.d = D(a=1)`) : DAT-36. Une méthode `clear` surchargée est appelée.
- `self.__dict__ = self` dans `__init__` : toujours illisible, DAT-35.
- Clé et attribut de même nom, tous deux partagés : renvoi faux, DAT-34 (C, lot DAT-30).

## Preuves (exécuté)
- `tests/test_derives_de_dict_et_list.py` : 135 tests, 100 rouges sans la correction.
- Suite complète : 1280 réussis, 1 sauté en 3.12, 3.13 et 3.14. Aucun `.so` changé, donc pas de PGO.
- Fuzz du Superviseur (4 jeux, 2500 documents chacun), 3.13 : sorties identiques avant et après.
- Relecture par un agent séparé : ma première version vidait un deque ou un defaultdict exact imbriqué en mode update,
  et plantait sur une classe à `__reduce__` qui n'est ni dict ni list. Corrigé, avec un test pour chacun.
