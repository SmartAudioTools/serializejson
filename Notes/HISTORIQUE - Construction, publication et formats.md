# Historique — PyPI, installation éditable, datetime RFC 9557, WebAssembly (19/09 → 25/09/2026)

Récits copiés TELS QUELS du CLAUDE.md du dépôt le 29/12/2026 (consolidation DOC-5, W6),
lignes de l'ancien fichier indiquées. Ce qui y est devenu faux est signalé dans la section
« Périmés » de CLAUDE.md ; le texte ci-dessous n'est PAS corrigé (c'est un récit daté).

<!-- ancien CLAUDE.md, lignes 907-922 -->

## Addendum 19/09/2026 — publication PyPI (git 28b96d0)

Trusted Publishing (OIDC, environnement « pypi », workflow
`.github/workflows/python-publish.yml` — NE PAS le renommer sans mettre
à jour pypi.org). Déclenché par un tag `v*`. Roues Linux x86_64 cp310 →
cp314 par cibuildwheel, PGO dans `setup.py` (`SERIALIZEJSON_PGO=auto` :
passe generate, `rapidjson/pgo_workload.py`, passe use), libblosc2 du
fork construite dans le conteneur par
`scripts/construit_libblosc2_serializejson.sh`. Roue testée en local
(cp313) ; cp310/311, cibuildwheel et le clone réseau : CI seulement.
SmartFramework embarqué sous `serializejson/_smartframework`.

Pièges : `sed -i` convertit les CRLF de CHANGELOG.rst en LF (diff de
150 lignes pour 3) ; pytest ne teste PAS la roue (`tests/conftest.py`
force les sources) — le test de cibuildwheel est un smoke depuis `/`.


<!-- ancien CLAUDE.md, lignes 1070-1102 -->

## Addendum 19/09/2026 21 h 31 — problèmes de l'installation éditable RÉGLÉS
## (demande de Baptiste « tu peux régler les problèmes dus à l'installation
## éditable ? »)

L'installation éditable SmartPython (19/09 19 h 58-20 h 01) avait :
- rebâti les rapidjson/*.so SUIVIS hors PGO (2,2 Mo au lieu de ≈ 1,99) →
  restaurés par `git checkout` (les .so commités en 620f02e sont PGO et
  correspondent aux sources C++, inchangées depuis) ;
- déposé des copies non suivies serializejson/rapidjson.cpython-3*.so (hors
  PGO, gitignorées) que `from . import rapidjson` PRÉFÈRE : serializejson et
  les tests tournaient sur deux modules distincts, libblosc2 chargée dans un
  seul (4 échecs « blosc library not loaded »), et — plus grave — build_pgo.sh
  profilait le binaire instrumenté sans que serializejson s'en serve.

Correctif : tests/conftest.py charge rapidjson/rapidjson<EXT_SUFFIX> PAR
CHEMIN (spec_from_file_location, indépendant du chercheur d'import) et
l'épingle sous « rapidjson » ET « serializejson.rapidjson » avant tout import
de serializejson. Les scripts du dépôt (types_seuls, bench_pyperformance_
pickle, lance_benchmarks, pgo_workload hors roue) font `import conftest` :
plus aucun idiome `import rapidjson.rapidjson`. 312 verts × 3.12/3.13/3.14 ;
rouge prouvé sans l'épingle sous le second nom (les 4 mêmes échecs).

Copies serializejson/*.so : pip les crée en mode 755, dont les bits de
groupe (r-x) deviennent le MASQUE ACL et annulent l'écriture du groupe
partagé (`group:…:rwx #effective:r-x`) — ni le propriétaire ni le partage de
/DATA/Python en cause. Non réinscriptibles ici (cp « Permission non
accordée »), MAIS le dossier l'est → remplacées par
les PGO via copie temporaire + `mv` (renommage = droit sur le dossier seul),
octets identiques à rapidjson/*.so, masque ACL rwx (lisibles par Baptiste),
import hors dépôt vérifié avec blosc du fork chargé.
Toute réinstallation éditable refera les deux dégâts (rapidjson/*.so
modifiés → `git checkout`).


<!-- ancien CLAUDE.md, lignes 1261-1302 -->

## Addendum 24/09/2026 — datetime.datetime en texte RFC 9557 (demande de
## Baptiste « pars sur la RFC 9557 », depuis plan_de_classe de SmartTeacher)

Forme écrite : `{"__class__": "datetime.datetime", "__init__": "<texte>"}`,
texte = `isoformat()` (naïf ; `datetime.timezone` sans nom propre, UTC
compris) ou `isoformat() + "[<clé ZoneInfo>]"` : le nom redonne les règles
d'heure d'été, le décalage départage le fold au passage à l'heure d'hiver.
- Naïf : branche C du writer (snprintf, identique à isoformat) ; avec
  fuseau : greffon plugins/serializejson_datetime.py. Tout autre tzinfo
  (timezone NOMMÉ, pytz, dateutil) garde la forme reduce. AVANT : un
  datetime à ZoneInfo ne se sérialisait PAS (`_unpickle.__module__ is None`).
- Lecture : case 17 du reader → `fromisoformat` en C si pas de `]` final,
  sinon voie générique → constructeur du greffon (ZoneInfo, fold essayé 0
  puis 1, ValueError si le décalage ne colle pas). Formes reduce 10 octets
  et 7 entiers toujours lues.
- tests/test_datetime_rfc9557.py (13), rouge prouvé sur l'ancien .so (les 3
  naïfs) ; 425 verts × 3.12/3.13/3.14 sous build_pgo. Fichiers :
  rapidjson.cpp, .so ×3 PGO (+ copies serializejson/*.so par cp + mv),
  greffon, test, ce fichier. Le .so 311 n'est PAS rebâti (interpréteur
  3.11 non exécutable par ce compte, cf. plus haut) : il écrit encore les
  naïfs en 10 octets, relus sans souci.

## Addendum nuit du 25/09/2026 — construction WebAssembly (Pyodide 0.29.3)

Pour le lecteur web PyQt6 de SmartTeacher. Outils (réseau) : `scripts/installer_outils_wasm.sh`, lancé par
l'utilisateur, tout sous /DATA/Python/outils_wasm. Construction hors ligne, en ~1 min : `scripts/construit_wasm.sh`
→ `dist_wasm/serializejson-<version>-cp313-cp313-pyemscripten_2025_0_wasm32.whl` (860 Kio, ignoré par git).
Les .so natifs ne sont pas touchés. Correctifs source : SSE4.2 coupé sous `__EMSCRIPTEN__` (rapidjson.cpp),
`PtrMemo::hash` sans comportement indéfini en 32 bits, `_descripteur` → None sous emscripten (__init__.py).
Pièges (payés) :
  - zlib-ng avec détection CPU à l'exécution (functable) donne un module wasm INVALIDE : `WITH_RUNTIME_CPU_DETECTION=OFF`
    (commentaire dans le script) ; le symptôme « symboles blosc2 introuvables » de tools.py est trompeur.
  - CHANGELOG.rst en CRLF : la version lue par sed portait un `\r`, nom de roue introuvable (`tr -d "\r"`).
  - Une ROUE chargée par `loadPackage`, jamais un dépaquetage : `unpackArchive` ne précharge pas les .so, compilés
    alors en synchrone à l'import (refusé par Chrome au-delà de 8 Mo). Le nom de la roue doit rester un nom de roue
    valide (`nom-version-tags.whl`), sinon Pyodide installe à moitié ; `emfs:` n'est pas accepté en 0.29.
Pas de threads sous Pyodide, d'où deux limites connues (pytest wasm : 158 verts, échecs tous de cette famille) :
`append` perd le rattrapage de rang des `$ref` (chemin fd=None), et l'itérateur ne lit pas d'avance
(`_SEUIL_LECTURE_AVANCE` infini sous emscripten). Le chiffrement différé (`_differe_chiffre`) y écrit en synchrone :
son exécuteur levait « can't start new thread » au premier enregistrement d'une copie chiffrée. Équivalence natif/wasm mesurée sur les 72 fichiers du dépôt SmartTeacher
(empreinte identique) ; lecteur web : 3 sujets ouverts sous Firefox sans interface (sonde.py).

