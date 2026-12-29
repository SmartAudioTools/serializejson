# 2026-12-29 — Construction et propreté du dépôt (Worker 5)

## Demande

Baptiste, 29/12/2026 09:18, option « Reste de W3 » : « PUB-6, DEP-1/2/3/7 (setup, MANIFEST,
.github, scripts, .gitignore, conftest) ; DEP-6 CRLF en dernier, seul ». DEP-6 n'est pas traité
ici (confié à part, signalé au Superviseur).

## PUB-6 — les tests réécrivaient des fichiers suivis

Avant : chaque run de `tests/test_serialize_vs_pickle.py` réécrivait `tests/serialized/*.txt`,
`dumps_times.json`, `loads_times.json` (suivis) et posait `.dumps_times.json`/`.loads_times.json`
(index sidecar, non suivis) ; `tests/test_iterator.py` réécrivait `my_list.json` à la racine (suivi).

Fait :
- `test_serialize_vs_pickle(tmp_path)` écrit dans le `tmp_path` de pytest. La variable
  `SERIALIZEJSON_GOLDENS=<dossier>` les écrit ailleurs : `tests/serialized` pour régénérer les
  références après un changement de format (puis `git diff`, comme en 6c80ecb et 15303a2).
- `test_iterator(tmp_path)` : `my_list.json` dans `tmp_path` ; le `my_list.json` suivi à la racine
  est retiré (artefact de run).
- `tests/lance_batterie.py` : un dossier de goldens par version (`SERIALIZEJSON_GOLDENS`) dans un
  dossier temporaire, comparés entre versions puis effacés ; `restaurer_goldens()` (git checkout)
  supprimé, il n'a plus rien à restaurer.

Choix : `tmp_path` plutôt qu'ignorer les fichiers dans `.gitignore`. Alternative écartée :
désuivre `tests/serialized` — ces goldens sont les témoins de format lus par `git diff`.

Preuve : rouge sur le code commité (versions HEAD des deux tests lancées à côté sous 3.13 :
14 fichiers suivis réécrits), vert sur le nouveau code (`git status` vide sur `tests/serialized`
et `my_list.json`) ; `SERIALIZEJSON_GOLDENS=$TMPDIR/g` y écrit bien 16 fichiers. Suite complète
× 3 : voir plus bas.

## DEP-2 — .gitignore

Ajoutés : `c-blosc2/` (clone épinglé, vérifié par `construit_wasm.sh`), `*.log`,
`rapports_benchmarks/`, `sons_benchmarks/`, `tests/rapport_batterie_*.pdf`, `._*` (fourches
macOS). Vérifié avant : aucun fichier suivi ne tombe sous ces motifs.

## DEP-1 — c-blosc2 modifié sans patch versionné

Déjà couvert, rien à changer : le diff local de `c-blosc2/` (HEAD d52cbeec) est identique ligne à
ligne à `rapidjson/blosc2_determinisme.patch` (versionné en c6e92e4/5efa7c4, dans MANIFEST.in),
appliqué par `scripts/construit_libblosc2_serializejson.sh`, contrôlé par `construit_wasm.sh`
(`cmp`). Preuve de rejeu : clone local neuf, checkout d52cbeec, `git apply --check` OK, puis
`git apply` et `git diff HEAD` identique au patch (`cmp`).

## DEP-3 — fichiers morts

Retirés (`git rm --cached` + corbeille) : `requirements.txt` (seuls les .bat le lisaient), les 15
`scripts/*.bat` (Windows, Python 3.9 sur D:), `Notes/testCircularRef.py`,
`rapidjson/consolide_nuit.sh` (PGO × 5 avec 3.10/3.11 disparus), `serializejson/_smartframework/serialize/`
(7 lignes, `ExceptionPyQt` utilisée nulle part), `tests/objects/objects_for_serializeJson_update.py`
(ni dans `MODULES` de `tests/objects/__init__.py` ni importé ailleurs), 2 fourches AppleDouble
`images_benchmarks/clic/._*.png`. `setup.cfg` réduit à son bloc `[flake8]` (le reste était
commenté). `MANIFEST.in` : `my_list.json requirements.txt` retirés de la ligne `exclude`.

Gardés après vérification :
- `serializejson/_smartframework/files` : importé par `tests/test_serialize_vs_pickle.py`.
- `tests/objects/*.py` : chargés dynamiquement par `importlib` (`MODULES`, `basic_objects`,
  `numpy_objects`, `pyqt_objects`) ou importés par le banc (`crochets_objects`,
  `document_objects`, `heriting_basic_object`, `log`).
- Les 25 `Notes/*.rtf` : rangés exprès en 00f86ea ; décision de Baptiste (voir « reste »).

Preuve roue : `python -m build --sdist --no-isolation` réussit (140 fichiers) ; aucun fichier
retiré n'y figure ; le patch, `rapidjson.cpp` et `_smartframework/files` y sont.

## DEP-7 — .git à 428 Mo

Mesures : 3058 objets libres pour 421,8 Mio, un pack de 8 Mio. Un repack de tout l'atteignable
(`git rev-list --objects --all | git pack-objects --stdout | wc -c`) fait 186 Mo : un `git gc`
gagnerait ≈ 240 Mo SANS réécrire l'historique. Le poids atteignable vient des `.so` commités à
chaque build (≈ 120-140 versions par interpréteur, ≈ 1 Go décompressé) ; les 3 PNG `clic`
(9,7 Mo) sont un corpus du banc (`lance_benchmarks.py` parcourt les sous-dossiers) et ne gagnent
rien hors réécriture.

Décision de Baptiste (29/12 09:35) : `git gc` seul, depuis son compte. L'arrêt du suivi des `.so`
et la réécriture de l'historique sont écartés : le premier sort de mon périmètre, la seconde
casse les clones existants. J'ai d'abord joué le `git gc` à blanc sur un clone (FIN 0, 188 Mo).
Baptiste l'a lancé à 12:40 ; `gc.log` se termine par `FIN 0`. Le `.git` passe de 432 à 187 Mo
(0 objet libre, pack de 186,27 Mio). `git fsck --connectivity-only` rend 0 et ne signale que des
objets fantômes (« dangling »), sans aucune erreur.

## Niveau de preuve

Rouge/vert PUB-6 relevés ; DEP-1 par application à froid ; DEP-3 par recherche de références et
sdist ; DEP-7 par mesure sans écriture dans `.git`.

Relecture (relecteur) : deux défauts corrigés. Le pied de page du PDF de la batterie disait
encore « git checkout ». Les `.txt` passaient par `joinPath`, et `cleanPath` change `//` en
antislashs : on utilise maintenant `os.path.join` et le dossier passe par `os.path.normpath`.
Le test attend aussi la fin de ses écritures (`_attend_ecritures()`), car `dump()` vers un chemin
est asynchrone : sans cela, une erreur d'écriture tombait dans `atexit`, une fois le test vert.

Suite complète × 3 (testeur, 09:25), après chaque run `git status` de `tests/serialized` VIDE
(seul le retrait indexé de `my_list.json` apparaît) :
- 3.12 : 21 échecs, 548 réussis ;
- 3.13 : 26 échecs, 550 réussis ;
- 3.14 : 28 échecs, 7 erreurs, 541 réussis.

Aucun échec dans mes fichiers :
- `tests/test_donnees_fausses.py` : non suivi, posé par une autre session (DAT/SEC, rouge attendu) ;
- PySide6 sous 3.14 : setup ;
- après 09:28, `test_iterator_index_arme` échoue avec `FileNotFoundError` de `wait_writes`. La
  version commitée du test échoue de même : le changement vient des modifications en cours d'une
  autre session (`serializejson/*.py` et le `.so` 313 rebâti). Signalé au Superviseur.

## Reste

- Arrêter de suivre les `.so` (roues CI) : non demandé, hors de mon périmètre (`rapidjson/*.so`).
- `.rtf` de `Notes/` : gardés (décision de Baptiste, 29/12 09:35).
- DEP-6 (CRLF) : non traité, signalé au Superviseur.
