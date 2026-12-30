DAT-29

# Clés "a" et "'a'" dans un même dict : le renvoi rendait l'autre objet

Demande : le Superviseur (30/12/2026, 13:13), défaut trouvé par son fuzz, préexistant et silencieux.
`y=[1] ; loads(dumps([{"a":[0], "'a'":y, "z":y}]))` rendait `z = [0]`.

## Cause
Le chemin écrit est `root[0][''a'']`. Un dict à clés toutes str s'écrit tel quel : `'a'` y est la clé elle-même.
Un dict écrit en enveloppe `{"__class__": "dict"}` encode ses clés : `'a'` y serait la graphie de `a`. Le lecteur
appliquait toujours la seconde lecture. L'écriture n'est pas ambiguë : l'encodeur n'écrit l'enveloppe que s'il y a
une clé non-str, `__class__` ou `$ref`.

## Correction
Quand les DEUX clés existent, et alors seulement, le lecteur regarde si le dict a une clé de ce genre
(`sj_cles_encodees` en C, `_cles_encodees` en python) : sinon, la clé brute gagne. Une enveloppe encore ouverte et
décodée au fil (`envState` 7) compte comme encodée : sa clé non-str peut ne pas être lue encore.
Format inchangé, les documents déjà écrits se relisent justes.

Écarté : changer la graphie du chemin (question de format, et les documents déjà écrits resteraient faux).
Limite : le parcours des clés est refait à chaque renvoi en conflit ; aucun coût hors conflit.

## Preuves (exécuté)
- `tests/test_cles_a_apostrophes.py` : 176 tests, 44 rouges sans la correction (sur les 174 premiers) ; les 2
  derniers couvrent l'enveloppe ouverte, l'un rouge avec ma première version.
- Fuzz du Superviseur (4 jeux de clés, 2500 documents, loads, dotdict, itération), 3.13 : aucun cas juste perdu,
  aucun objet faux, 683 lectures corrigées. C'est lui qui a montré que ma première version cassait 3 documents.
- PGO × 3 terminée ; suite complète 1145 réussis, 1 sauté en 3.12, 3.13 et 3.14 ; fuzz rejoué sur le binaire PGO 3.13.
