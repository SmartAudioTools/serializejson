# 2026-12-30 — PUB-11, DAT-16, DAT-17, DAT-18, DAT-19, DAT-20, FIL-4b, CRA-10b, API-13, DOC-6 — W13

## Demandes

- Baptiste, 29/12/2026 19:17 : « traite le maximum d'items sans limite de quotas ».
- Baptiste, 30/12/2026 10:39 (rapporté par Worker 321) : « ce genre de problème ne doit plus arriver, il aurait du
  etre détécté par des tests » → PUB-11.
- Baptiste, 30/12/2026 10:38, « oui » à la protection de la clé `__class__` des dotdict → DAT-16.

## PUB-11 — module compilé qui ne va pas avec le Python

- Cause : les copies `serializejson/rapidjson*.so` (hors git), celles que les applications importent, étaient restées
  anciennes après 3bce493. `tests/conftest.py` charge `rapidjson/*.so` : rien ne pouvait le voir.
- Correctif : `_INTERFACE` (`__init__.py`) et `SJ_INTERFACE` (`rapidjson.cpp`), comparés à l'import. L'ImportError nomme
  le fichier et le remède. À augmenter des deux côtés quand le C et le Python ne vont plus l'un sans l'autre.
- `tests/test_module_compile.py` : refus d'un module d'un autre numéro ou sans numéro, même numéro dans les sources,
  copies identiques octet pour octet, import en sous-processus sans conftest.
- `build_pgo.sh` écarte ce fichier de sa passe de profil : la copie y diffère du module en construction.
- Geste à faire après toute PGO : copier `rapidjson/*.so` sur `serializejson/` (temporaire puis `mv`), contrôler par
  `cmp`. Le test d'identité le rappelle.

## DAT-16 — clés réservées d'un dotdict

- Cause : `_dict_from_instance` rendait `dict(inst)` sans échapper `__class__` ni `$ref`.
- Correctif : même échappement que pour un dict. Un objet de classe non autorisée lu en dotdict devient un
  `_ObjetEnDotdict` (sous-classe privée), réécrit à l'identique. Écarté : tout échapper, qui changerait ces objets en
  données à la réécriture.
- Limite, inchangée : un dict écrit sous enveloppe (clé réservée ou non-str) se relit en `dict`, même avec `dotdict=True`.
- `tests/test_dotdict_cles_reservees.py` : 6 rouges sur 3bce493, 10 verts après.

## DAT-17, DAT-18, DAT-19, DAT-20 — écritures en vol

- DAT-18 : le rangement de l'index est ordonné derrière celui du dump précédent vers le même document
  (`rangeApres(tache, document)`).
- DAT-17 : (1) l'index en clair n'est retiré qu'après le renommage du document chiffré ; s'il ne pourra pas l'être,
  PermissionError AVANT d'écrire ; (2) cible d'un autre utilisateur en dossier sticky : écriture en place, après
  attente de l'écriture précédente ; (3) les chiffrements en vol sont comparés sur le chemin réel.
  Limite voulue de (2) : en place, une erreur ne laisse pas l'ancien document intact.
- DAT-19 : l'enfant d'un fork abandonne les écrivains hérités (reconnus à leur pid) sans attendre leur fil.
- DAT-20 : `_append_jette` vide la file de l'écrivain sans l'écrire, et arrête une écriture entre deux `write()`.
- `tests/test_ecritures_en_vol.py` : 11 rouges sur 3bce493, 14 verts après. Les 3 autres sont des témoins.

## FIL-4b, API-13 — état gardé par l'encodeur

- `_root` et les mémos sont vidés à la sortie de l'appel, même raté ; un dump imbriqué rend ceux de l'appel englobant.
- API-13 (2) : une Reference hors document lève la même ValueError par les deux voies.
- API-13 (1) : le scénario était faux, `sort_keys` n'est pas modifiable après la création.
- Limite : un encodeur partagé entre deux fils peut encore perdre ses mémos quand l'appel de l'autre échoue.

## CRA-10b — nbytes = 2^32-1

- Non atteignable : 90 en-têtes forgés sur 90 sont déjà refusés proprement par 3bce493, et la voie par trames
  (`blosc_decompress_chunks`) borne `nbytes` à INT32_MAX avant usage (lu). Aucun changement de C ; un test témoin.

## DOC-6

- README : Python 3.12 à 3.14, dump asynchrone et `wait_writes()`, clé `__class__`. CHANGELOG « Unreleased » complété.

## Dossier courant changé avant le rangement de l'index (trouvé à la relecture)

- Défaut : le sidecar d'un document donné par un chemin relatif était calculé relatif, puis rangé plus tard. Un `os.chdir` entre `dump` et `wait_writes` (ou entre `append` et `close`) l'envoyait dans le nouveau dossier, où il écrasait ou supprimait un fichier du même nom. La forme `sidecar` avait déjà ce défaut ; le chemin réel de DAT-18 rendait la forme `comment` silencieuse aussi.
- Correction : `_chemin_index` rend un chemin absolu dès l'appel, un seul endroit pour le dump, l'append et le balayage. Écarté : `realpath`, qui poserait le sidecar à côté de la cible d'un lien et non du nom donné.
- `test_dossier_courant_change_avant_le_rangement` : 4 cas, rouges sur la base, verts après (3.13).

## Test corrigé par PUB-11

- `test_work_factor_14_tient_en_16_mio` lançait un sous-processus sans conftest : il mesurait le module compilé du dépôt installé, pas celui de la copie testée. Le contrôle d'interface l'a fait échouer dans la passe PGO ; il importe maintenant conftest.

## Vérification

- PGO n° 2 (3.12, 3.13, 3.14) : 762 réussis, 1 sauté dans la passe de tests de chaque construction (`test_module_compile.py` exclu, il compare des copies pas encore remplacées) ; sources C identiques entre la copie de travail et les trois constructions.
- PUB-11, joué dans une COPIE du paquet, sur les trois versions : anciennes copies `serializejson/*.so` → 4 rouges (3 comparaisons, import sans conftest refusé avec le message prévu), 3 verts ; copies neuves → 7 verts, aucun saut.
- Défaut du test trouvé en faisant cette preuve : `assert a.read() == b.read()` ne rendait pas la main (pytest détaille l'écart de deux bytes de 2 Mo). Remplacé par `filecmp.cmp(..., shallow=False)`, 2 à 4 s en rouge.
- Rouge sans / vert avec (3.13) : écritures en vol 4 cas « dossier courant » et 11 autres ; dotdict 6 rouges sur la base, 10 verts.
- Suite complète avec les modules PGO dans `rapidjson/` ET `serializejson/` (copie de travail) : 769 réussis, 1 sauté, en 3.12.13, 3.13.14 et 3.14.6.
- Vitesse (3.13.14). À l'horloge, charge 60 : non concluant, le témoin A/A bouge jusqu'à 25 %. En instructions utilisateur par appel (`perf stat`, un cœur fixé, deux passes base et neuf alternées) :

| cas | base | neuf |
|---|---|---|
| `Encoder.dumps` d'un petit dict | 17 890 / 17 852 | 18 497 / 18 549 (+4 %) |
| `serializejson.dumps` du même | 15 524 / 15 538 | 16 205 / 16 197 (+4 %) |
| `dumps` de 300 dicts | 1 344 822 / 1 360 301 | 1 343 219 / 1 349 892 |
| `dump` du petit dict vers un fichier | 469 765 / 467 816 | 479 857 / 481 318 (+2,5 %) |
| `loads` minuscule | 33 792 / 33 808 | 33 831 / 33 834 |

  Coût fixe d'environ 650 instructions par appel, attribué à la lecture du diff à FIL-4b (attributs de l'appel englobant lus puis rendus, échec compris) ; gardé, un raccourci ferait dépendre l'imbrication d'un cas particulier.

## Remarque de relecture écartée

`serialize_parameters.__getattr__` (FIL-4c) appelle `blosc_set_nthreads` au premier accès. Sans effet (lu, non exécuté) : pendant un dump les paramètres de l'appel sont servis avant lui, et `encoder_call` pose puis restaure le nombre de fils ; hors appel, il reçoit la valeur par défaut, celle voulue.
