# 2026-12-30 — API-14 — W13

## Demande

Superviseur, 30/12/2026 10:49, d'après Worker 321 : « sous PyQt6, recharger une connexion déjà refaite par __init__ lève TypeError et arrête le chargement ».

## Correction

`Connection.__setstate__` (`plugins/serializejson_PyQt5_PySide2.py`) : si `connect(slot, UniqueConnection)` lève `TypeError`, une connexion ordinaire est tentée. Impossible, elle lève à son tour et l'erreur sort. Réussie, c'était un doublon : elle seule est retirée, par son identifiant (`QObject.disconnect(connexion)`).

- Écarté : filtrer le texte de l'erreur, « connect() failed » étant aussi celui d'un vrai échec.
- Écarté : `disconnect(slot)` puis reconnexion, qui change l'ordre d'appel des slots.
- PySide6 inchangé : un doublon y rend une connexion fausse, sans lever. La crainte d'un vrai échec muet n'est pas confirmée : signal sans argument vers signal(int) lève `RuntimeError`. Un slot décoré d'une autre signature y est connecté et appelé.

## Vérification (3.13.14)

- Sonde directe sous PyQt6 6.11, PySide6 6.11 et PyQt5 5.15 : slot simple, slot décoré, signal vers signal ; un seul appel, ordre gardé.
- `tests/test_connexion_deja_refaite.py`, sous PySide6 et PyQt6. Sans le correctif : PyQt6 rouge (« connection is not unique »), PySide6 vert. Avec : les deux verts. PyQt5 n'y est pas : qtpy6 le refuse (`QT_API` : pyside6 ou pyqt6).
- `SmartFramework/tests/test_chargement_dat.py` en `QT_API=pyqt6` : avant, 1 échec et 1 réussi ; après, 1 réussi et 1 SAUTÉ. Le `TypeError` a disparu, mais le chargement s'arrête ensuite faute de périphérique audio hors écran : la fin de ce chargement n'est pas vérifiée.
- Suite complète avec API-14 et API-15 ensemble, dans le dépôt : 774 réussis, 1 sauté, en 3.12.13, 3.13.14 et 3.14.6.
