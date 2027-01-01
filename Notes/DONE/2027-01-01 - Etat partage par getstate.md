# DAT-46 — dict rendu par `__getstate__` ou `__reduce__` et tenu aussi ailleurs

Worker 13, 01/01/2027, base a8a10c7. Demandes : Baptiste, « on a pas déjà $ref pour ça ? », puis, à 18 h 22, « oui, fais-le si l'écriture ne ralentit pas ».

- Défaut : `dumps([S(d), d])`, `S.__getstate__` rendant `d` lui-même, écrivait `d` deux fois ; à la relecture, deux dicts distincts. pickle garde le partage.
- Écriture : l'état reste à plat dans l'enveloppe et s'inscrit, une fois écrit, sous « <chemin de l'objet>.__state__ ». Rencontré ensuite, le dict s'écrit `{"$ref": "root[0].__state__"}` ; écrit avant l'objet, c'est l'état qui devient `"__state__": {"$ref": ...}`.
- Coût : l'état n'est regardé que si son compte de références montre un détenteur de plus que l'objet et l'appel (seuil 2 en C, calibré à l'import en Python, il varie selon la version).
- Écarté : inscrire tout état rendu (+8 % à l'écriture d'un objet qui garde son état) ; changer le format (`$ref` suffisait).
- Lecture : le dict que `__setstate__` reçoit est gardé, seulement si le document contient « .__state__ ». Classe laissée en dict : le renvoi rend ses clés d'état. Classe qui a perdu `__setstate__` : son `__dict__`.
- Ce test coûtait 1 % sur la voie Python de `__reduce__` : compensé en remplaçant la boucle de `_state_has_reserved_key` par `isdisjoint`.
- En passant : la recherche de « .__init__ » dans le texte s'arrêtait à chaque point, donc à chaque flottant ; elle cherche le « _ ».
- Un document sans ce partage est identique à l'octet.

## Limites

- Cycle qui passe par l'état : écrit comme avant (valeurs justes, dict de tête recopié).
- État vide : non écrit, donc non partagé. État que l'objet ne garde pas et qu'un seul autre tient : non détecté.
- `loads(obj=..., rehydrate=False)`, qui met à jour des objets vivants : valeurs justes, partage non rétabli.
- Sous-classe de list (voie `default()`) dont un élément contient, pour la première fois, le même dict que son état : l'état est cherché avant l'écriture de `__items__`, il est donc recopié (valeurs justes, partage perdu, comme avant). Exemple : `[{"__class__":"L","__init__":[],"__items__":[{"é":null}],"é":null}]`.
- Une version antérieure de serializejson ne lit pas un document portant ce renvoi (compatibilité descendante seulement).

## Trouvé par la relecture, corrigé avant ce lot

- L'état gardé restait posé sur le décodeur après un `__setstate__` qui lève : l'objet suivant perdait son état en silence.
- Un `__setstate__` qui relit avec le même décodeur vidait le dict partagé du document extérieur.

