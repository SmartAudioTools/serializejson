# 2026-12-30 — API-15 — W13

Trouvé par W13 en écrivant le test d'API-14 ; préexistant (même résultat sur 3bce493).

## Défaut

PySide6 : `loads(dumps([w]))`, `w` ayant un signal connecté à sa propre méthode, levait « Connection: signal must be a Qt signal… ». À la racine ou dans un dict, le chargement était bon. Dans une liste, `root[0]` n'est rangé qu'une fois lu : le `$ref` restait un marqueur, remplacé seulement à la fin du document, après `Connection.__setstate__`.

## Correction

- `tools.attend_ref(inst, state)` : si l'état contient un marqueur, l'attente est posée sur ce marqueur ; `_resolve_duplicates` rappelle `__setstate__` avec les cibles, dans l'ordre du document. `Connection.__setstate__` s'en sert.
- Le marqueur d'un `$ref` non résolu reste un dict ordinaire ; sa valeur est un `tools.RefEnAttente` (sous-classe de `str`), qui porte l'attente en attribut : elle disparaît avec lui si le chargement échoue. Écarté : une liste globale, à vider après chaque échec et par fil.
- Première version (attente sous une clé du marqueur) refaite après relecture : elle prenait un dict de l'utilisateur `{"$ref": …}` pour un marqueur, et avec `load(p, path=…)` elle perdait sans erreur une connexion dont la cible est hors de la tranche. `indexation._resolveur` passe maintenant ces cibles à `_resolve_duplicates` (`externes`).
- Deuxième version (marqueur sous-classe de `dict`) refaite aussi : un `__dict__` différé gardait `{"$ref": …}` sans erreur, le code testant partout `type(x) is dict`.
- `dotdict=True` : le marqueur était copié en dotdict, et les dotdict n'étaient pas parcourus, donc un `$ref` en avant y restait tel quel. Corrigé.
- Écarté : connaître la racine liste dès l'ouverture (code C, tous les documents concernés).
- Le contrôle des types [SEC-7] s'applique aussi à une connexion différée.

## Vérification (3.13.14)

- `tests/test_connexion_dans_une_liste.py` : liste, liste imbriquée, avec et sans `rehydrate`, itération, ordre des slots, faux signal refusé, lecture par l'index avec cibles hors tranche, dicts ressemblant à un `$ref`. Rouge sans le correctif ; rouge aussi sur la première version, au cas de l'index (les cas suivants n'y ont pas été joués).
- Suite complète avec API-14 et API-15 ensemble : 774 réussis, 1 sauté, jouée dans le dépôt après la bascule de aec9d9a, en 3.12.13, 3.13.14 et 3.14.6.
