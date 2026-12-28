# 2026-12-28 — Construction et propreté (Worker 3) : PUB-1, PUB-3, PUB-4, PUB-5, PUB-8, PUB-9, PUB-10, DEP-4, DEP-5

Demande de l'utilisateur (28/12/2026 19:24, citée par le brief du Superviseur) : « dispatch les TODO par
ordre d'urgence décroisssante ». Constats d'origine : `Notes/AUDIT 2026-12-27 - Audit complet du depot.md`.

## PUB-1 — la CI publie sans pytest ni contrôle tag == CHANGELOG

- Constat : `python-publish.yml` construisait et publiait sur tout tag `v*`, avec un smoke d'import seul.
- Changement : job `controle_version` en tête (`scripts/controle_version_tag.sh "$GITHUB_REF_NAME"`,
  nouveau : lit la 1re ligne « Version » de CHANGELOG.rst comme setup.py, `\r` retiré), dont dépendent les
  roues et le sdist ; `test-command` de cibuildwheel = smoke (fork blosc2 chargé, aller-retour compressé)
  PUIS pytest complet sur une copie de `tests/` dans `/tmp/sj_tests` (cwd = la copie) avec
  `SERIALIZEJSON_TESTS_ROUE=1`. Dans ce mode `tests/conftest.py` n'épingle plus les .so du dépôt et
  aliase `rapidjson` sur `serializejson.rapidjson` de la roue installée.
- Preuve : contrôle tag simulé (v0.4.0 → 0, v0.4.1 → 1, 0.4.0 → 0, v0.4 → 1) ; yaml et toml relus par
  `yaml.safe_load` / `tomllib`. Suite normale 3.13 : 424 verts. Simulation de roue (copie de
  `serializejson/` en site, tests copiés hors dépôt, 3.13) : 1re passe 419/424 (4 « blosc library not
  loaded » : `import rapidjson` des tests trouvait un autre module ; 1 écriture dans le cwd `/`), corrigé
  (alias + cwd), 2e passe 424 verts, aucun chemin du dépôt dans le journal, modules importés = la copie.
- Choix : copie de `tests/` hors dépôt plutôt que `pytest {project}/tests` — sinon les sources et les .so du
  dépôt passent devant la roue (c'est ce que l'ancien commentaire disait déjà du smoke).
- Reste : la CI réelle n'a pas tourné (pas de réseau) ; les tests Qt y seront sautés si PySide6 manque.

## PUB-4 — libblosc2_serializejson.so suivi, bâti en -march=native

- Constat : le -march=native venait des CFLAGS/CXXFLAGS de la machine (CMakeCache de c-blosc2/build),
  `WITH_NATIVE_INSTRUCTIONS` étant OFF.
- Changement : `git rm --cached rapidjson/libblosc2_serializejson.so` + `.gitignore`. Le fichier reste sur
  le disque. setup.py le construit s'il manque (voir PUB-3).

## PUB-3 — sdist sans libblosc2, blosc2 non déclaré

- Changement (setup.py) : sous Linux seulement, `_copie_blosc2` lance `scripts/construit_libblosc2_serializejson.sh` si la lib
  manque ; échec → RuntimeError qui nomme les exigences (bash, git, cmake, compilateur C, réseau github.com)
  et l'échappatoire `SERIALIZEJSON_BLOSC2=aucun`. Extra `blosc2` = repli de compression (paquet pip, trames
  non déterministes). MANIFEST : `global-exclude *.so` gardé, commentaire mis à jour.
- Preuve : `python setup.py --version` → 0.4.0 ; sdist construit dans
  `/DATA/Python/serializejson_essais/w3/sdist/` (contenu dans `contenu.txt`) : 158 entrées, 0 .so, patch
  et script de construction présents, PKG-INFO `Requires-Python >=3.12`, extras dev/test/blosc2.
  Il a fallu un HOME à gitconfig `safe.directory=*` (setuptools-scm, propriétaire du dépôt ≠ claude).
- Choix : construire à l'installation plutôt que déclarer `blosc2` obligatoire — le paquet pip ne porte pas
  le correctif de déterminisme.
- À confirmer par l'utilisateur : cette exigence de construction (réseau et cmake à l'installation d'un sdist).

## PUB-5 — .so 310/311 périmés, 3.10 annoncé

- Changement : `git rm --cached` des deux .so + `.gitignore` ; classifiers 3.10/3.11 retirés,
  `python_requires=">=3.12"`, cibuildwheel `cp312 cp313 cp314`.
- Alternative écartée : garder 3.10/3.11 — l'interpréteur 3.11 n'est pas exécutable ici et 3.10 a disparu.
  Maintenant que la CI lance pytest par roue, les rendre possible est une décision de l'utilisateur.
- Hors périmètre, restent à changer : README.rst:28 et :32, CHANGELOG.rst:47 (« Python 3.10 to 3.14 »).

## PUB-8 — actions par SHA

- Changement : les cinq actions épinglées par SHA de commit, relevé le 28/12/2026 par l'API GitHub
  (checkout v4.4.0, cibuildwheel v4.2.1 déréférencé du tag annoté, upload-artifact v4.6.2,
  download-artifact v4.3.0, gh-action-pypi-publish v1.14.3 = tête de la branche release/v1), tag en commentaire.

## PUB-9 — construit_wasm.sh sans contrôle

- Constat : lz4/zlib-ng/zstd ne sont pas des archives téléchargées par le script mais les sources du `_deps`
  de la construction native ; les archives d'origine sont encore dans `*-subbuild/*-populate-prefix/src/`.
- Changement : contrôle du commit de `c-blosc2/` (lu dans construit_libblosc2_serializejson.sh) et que ses
  modifications sont EXACTEMENT `rapidjson/blosc2_determinisme.patch` (`git diff HEAD` comparé octet
  à octet au patch : identiques, 198 lignes) ; sha256 des trois archives vérifiés puis réextraction dans `$TRAVAIL/deps` ; emsdk au
  commit e566f7bd, emscripten 4.0.9, pyodide-build 0.39.1 (relevés sous /DATA/Python/outils_wasm) ;
  installer_outils_wasm.sh installe ces mêmes versions.
- Preuve : les contrôles extraits du script, rejoués, passent ; rouges sur un commit emsdk faux et sur un
  patch différent.
- Reste : sha256 de zlib-ng et zstd relevés sur les archives présentes (lz4 concorde avec le hash publié) ;
  la construction wasm complète n'a pas été relancée.

## PUB-10 — setup.py ne pose les drapeaux qu'avec g++

- Changement : tout CXX unix ; `-Wl,--exclude-libs,ALL` seulement sous Linux (refusé par ld de macOS).

## DEP-4 — egg-info périmé

- Constat : chaque `setup.py sdist` réécrivait `serializejson.egg-info/` suivi (vu en construisant le sdist).
- Changement : `git rm --cached` de `serializejson.egg-info/` ET de `rapidjson/python_rapidjson.egg-info/`
  (hérité de python-rapidjson, même nature), `*.egg-info/` au `.gitignore`.
- Alternative écartée : régénérer et garder suivi — se repérimerait au prochain build.

## DEP-5 — chemins en dur

- Changement : `SERIALIZEJSON_VENVS` (build_pgo_tous.sh, consolide_nuit.sh, tests/lance_batterie.py),
  `SERIALIZEJSON_OUTILS_WASM` (construit_wasm.sh, installer_outils_wasm.sh), `SERIALIZEJSON_PYTHON_WASM`
  (installateur) ; défaut = valeur d'avant. `bash -n` / `py_compile` verts.

## Relecture

Relecteur (diff complet) : trois défauts, tous corrigés.
1. construit_wasm.sh : « fichiers modifiés + `apply -R --check` » laissait passer une ligne ajoutée hors des
   hunks ou une modification indexée → remplacé par la comparaison exacte `git diff HEAD` / patch.
2. setup.py : hors Linux, l'installation aurait échoué (le script copie un .so et appelle nproc) → construction
   tentée sous Linux seulement, ailleurs on s'en passe comme avant.
3. installer_outils_wasm.sh : `fetch && checkout` sous `set -e` sautait le checkout en silence si le fetch
   échouait → deux lignes.
Le reste a été relu sans remarque : ordre de TRAVAIL, quoting, `{project}`, appel limité à build_ext,
`needs`, conftest.

## Passe de simplification

- setup.py : `BLOSC2_EXIGENCES` sert au message d'erreur et à la doc, gardé ; rien à enlever.
- construit_wasm.sh : le contrôle par fichiers modifiés et `apply -R` cède la place à un seul `cmp`.
- pyproject.toml : le smoke d'avant est gardé en tête, car il échoue plus vite et plus clairement que pytest
  si le fork blosc2 manque.
- conftest.py : il fallait une branche `else` (alias de rapidjson), sans quoi 4 tests sont rouges en mode roue.

## Non commité ici

Les entrées sorties de `Notes/TODO/*` et de l'ORDRE : `Notes/TODO` n'a encore aucun commit, la mise à jour
partira avec le commit qui les ajoute.
