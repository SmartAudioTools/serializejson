# 2026-12-27 — Audit complet du dépôt (Worker 1, lecture seule)

Demande de Baptiste (27/12/2026, 22 h 04) : « fait un audit complet du dépot
/DATA/Python/serializejson ». Brief : `serializejson_essais/equipe/briefs/Worker_1.md`.
Livrable : `Notes/AUDIT 2026-12-27 - Audit complet du depot.md`, avec 7 constats bloquants,
37 importants et 21 mineurs (balises comptées dans le document), les dix majeurs classés et
huit chantiers chiffrés (A à H).

## Ce qui a été fait

- Aucun fichier de code, de test ni de configuration n'a été modifié. Les deux seules
  créations sont ce DONE et l'AUDIT, ajoutés par `git add` sans commit : le commit attend
  l'autorisation du matin.
- Relevés et lectures délégués à dix sous-agents ; j'ai gardé le jugement et la rédaction :
  - `releve` : état du dépôt ;
  - `testeur` : deux passes, la première sur de mauvais interpréteurs (sans pytest ou non
    exécutables), relancée sur les venvs SmartPython ;
  - quatre lecteurs de `rapidjson.cpp`, par plages de ~3 200 lignes ;
  - un lecteur pour les en-têtes maison ;
  - deux lecteurs python : `__init__.py` en entier, puis tools, crypto et plugins ;
  - un lecteur pour la construction et la documentation.
- Constats bruts archivés dans `serializejson_essais/audit/constats_bruts.md`.
- **Contre-épreuve personnelle des bloquants** (`serializejson_essais/audit/verif_bloquants.py`
  et `.log`, SmartPython 3.13.14, `.so` du dépôt épinglé par conftest, charges inoffensives) :
  - classe indirecte par `type` : `Fraction` construite, alors que la forme directe est
    refusée ;
  - `type` → `os.system` ;
  - `$ref` vers `__subclasses__` et vers `exit['__call__']` (SystemExit) ;
  - frozenset de bytes : `b in r` rend False ;
  - numpy muté après dump : 4 M valeurs à 7 ;
  - `>i4` : écrit faux ;
  - `indent="\ud800"` : segfault.
  - Seul le SIGFPE n'a pas été rejoué par moi (il faut une trame blosc2 valide ; ma charge
    bidon lève proprement). Il reste au niveau « reproduit par un sous-agent » (rc=136).
- Tests : 424 verts, 0 sauté, sur 3.12, 3.13 et 3.14. 3.10 et 3.11 n'ont pas été exécutés
  (voir l'AUDIT, § 5).

## Goldens

Chaque run pytest a modifié des fichiers suivis de `tests/serialized/`. Le testeur a fait
`git checkout -- tests/serialized` après chaque run, et à 22 h 17 `git status` ne montre
plus aucun fichier suivi modifié. Deux fichiers non suivis créés par les tests,
`tests/serialized/.dumps_times.json` et `.loads_times.json`, ont été laissés en place :
je n'en ai pas établi l'origine avec certitude, et le brief interdit d'écrire ailleurs.
Aucun `.so` n'a été touché ; il n'y a eu ni build, ni pip, ni construit_wasm.

## Choix tranchés (régime d'autonomie, sans question)

- **Gravité « bloquant »** réservée à ce qui exécute du code, tue le processus ou corrompt
  des données en silence sous les paramètres par défaut. Alternative écartée : classer la
  sécurité en « important » au motif que les json viennent en pratique du même code. Le
  README promet pourtant « safely load untrusted sources », et la bibliothèque est publiée
  sur PyPI.
- **Chantier A (durcissement) présenté comme une décision de Baptiste, pas comme un simple
  correctif** : il change des comportements (`type`, `$ref` vers des attributs), et la
  mémoire du dépôt pose « API intouchable : au rapport, pas au code ».
- **Pas de mesure de couverture par outil** : il aurait fallu installer `coverage` (pip
  interdit par le brief). La couverture est jugée par les trous que les bloquants révèlent.
- **Lecture C++ découpée par plages et non par fonction** : la couverture est complète et
  sans trou de numérotation, mais les fonctions à cheval ont été lues deux fois (3192-3200,
  6300-6460, 9500-9599). Les plages non lues des en-têtes sont nommées dans l'AUDIT, § 4.

## Ce qui n'a pas pu être vérifié

- L'équivalence entre les `.so` et les sources : elle n'est établie que par les dates des
  commits. Réserve relevée par le Superviseur : le mtime de `rapidjson.cpp` (02/10 16:03)
  est postérieur de 2 minutes à celui du `.so` 313 (16:01).
- Les branches 3.10 et 3.11.
- Les constats marqués « probable » ou « à vérifier » :
  - débordement de tas dans cumsum (itemsize 3/5/6/7) ;
  - Encoder partagé entre fils ;
  - use-after-free sur un bytearray redimensionné ;
  - index périmé à taille égale ;
  - connexions Qt forgées.
- L'interopérabilité avec l'outil `age` réel.

## Correction après relecture du Superviseur (22 h 25)

Une vérification indépendante par un lecteur naïf (sources et reproductions, 3.13.14) a
confirmé les sept bloquants sur le fond, et l'AUDIT a été précisé sur six points :
- `$ref` : le pas `['…']` appelle, les builtins nus non ;
- table set/frozenset selon la taille et `rehydrate` ;
- étiquette exigée pour le SIGFPE ;
- pile C confirmée en lecture ET en écriture ;
- plan de forme reproduit ;
- segfaults str : distinction entre racine/indent et élément/clé.

Choix : le use-after-free `coercedKey` passe de bloquant à **important**, car aucune option
publique de serializejson ne l'atteint (`MM_ONLY_DICTS`). Alternative écartée : le garder
bloquant au motif que le module rapidjson est importable. Le bloquant n° 7 reste bloquant
par le plan de forme et les segfaults.

## Relevés faits moi-même (plus de trois commandes)

- La contre-épreuve des bloquants : c'est un jugement sur des affirmations de sous-agents, à
  ne pas confier à un autre sous-agent.
- La recherche des interpréteurs valides, après l'échec du premier testeur.
- La datation `.so` / sources.

## Suite du 28/12/2026 12:33 — plan et TODO

Demande de Baptiste : « il faudrait faire un plan et un liste de fichier TODO par thèmatique, puis un TODO urgence avec les items par ordre décroissant d'urgence ».
Fait : `Notes/PLAN 2026-12-28 - Suites de l'audit.md` (10 étapes), 8 TODO thématiques dans `Notes/TODO/` (SEC, CRA, DAT, FIL, API, PUB, DOC, DEP), 69 items, et `ORDRE des TODO par urgence.txt`. Les identifiants des TODO et de l'ORDRE ont été comparés par script : ils sont identiques. Le critère d'urgence est écrit dans l'ORDRE : exécution de code, puis perte silencieuse, puis plantage. Alternative écartée : une seule liste par chantier A-H, car les chantiers mêlent plusieurs urgences.
