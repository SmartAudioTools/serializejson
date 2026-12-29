# 2026-12-28 — Documentation (Worker 4 serializejson)

Demande : « dispatch les TODO par ordre d'urgence décroissante » (Baptiste, 28/12/2026 19:24), brief
`serializejson_essais/equipe/briefs/Worker_4.md` : DOC-2, DOC-3, DOC-5, puis DOC-1. DOC-4 hors périmètre
(`serializejson/__init__.py` en chantier ailleurs).

## [DOC-2] CHANGELOG.rst — section « Unreleased » et plage de versions

Fait : section « Unreleased » au-dessus de 0.4.0, couvrant les trois commits postérieurs au tag
(`git describe` : 3bdef63 = v0.4.0-3) :
- 9ba16ff `work_factor(password, logn)` ; adcdedf sel gardé à la réécriture sous un autre coût ;
  3bdef63 erreur de lecture du document déchiffré non masquée.
- `prime` / `salt` : ils existaient déjà dans v0.4.0 (`git show v0.4.0:serializejson/_encryption.py`,
  2 définitions) mais n'étaient documentés nulle part ; décrits d'après leurs docstrings.
- Note : `work_factor` et `jsonpath` sont accessibles mais hors `serializejson.__all__` (et `work_factor`
  hors `_encryption.__all__`, qui liste `salt` et `prime`). Constat seulement, pas de changement d'API.
- 0.4.0 : « Python 3.11 to 3.14 » → « 3.10 to 3.14 » : `setup.py` déclare `python_requires=">=3.10"` et les
  classificateurs 3.10 à 3.14, aujourd'hui comme au tag v0.4.0.

Choix : les aides de chiffrement sont nommées par leur chemin réel `serializejson._encryption.…` (pas de
réexport : ce serait un changement d'API, hors brief). Écarté : renvoyer à `add_jsonpath` pour `jsonpath`,
l'audit § 2 le donne cassé (AttributeError dès que la racine est un dict).

Preuve : exécuté (3.13, import par `tests/conftest.py`) — `prime`, `salt`, `work_factor`, `LOGN_ECRITURE`=18,
`LOGN_MAX`=22 présents ; `work_factor('pw', 10)` puis `dumpb`/`salt`/`loads` aller-retour vert ;
`jsonpath` présent, absent de `__all__`. Lu : diffs des trois commits. CRLF conservés (`file` : CRLF,
126 lignes sur 126).

Note DOC-2 : `setup.py` (`version()`) et `scripts/construit_wasm.sh` prennent la première ligne « Version »
du CHANGELOG ; « Unreleased » n'en est pas une, la version lue reste 0.4.0 (vérifié par lecture des deux).

## [DOC-3] docs_source/ (Sphinx) — version, dumpb, bloc TODO périmé

Fait :
- `conf.py` : `release` (et `version`) lus sur la première ligne « Version » de CHANGELOG.rst, comme
  `setup.py`, au lieu de la constante « 0.0.4 » — plus de dérive possible. Alternative écartée : écrire
  « 0.4.0 » en dur (redériverait au prochain numéro).
- `index.rst` : `autofunction:: serializejson.dumpb` ajouté ; le paragraphe « Function API internaly create
  Encoder or Decoder instances at each call » était faux : sans argument (ou avec `encryption_key` seul),
  `dumps`/`dumpb`/`loads` réutilisent une instance par thread (`_etat_par_defaut`, __init__.py:384-498),
  `dump`/`load`/`append` en créent une par appel — réécrit ainsi ;
- bloc « Future Versions (TODO) » retiré de la page publique (copie intégrale :
  `serializejson_essais/w4/bloc_todo_retire.rst`). Encore ouverts parmi ses vœux, NON reportés dans un TODO
  (hors de mes fichiers) : dict à clé `__class__`, pandas.DataFrame, singletons (`__reduce__` rendant une str),
  métaclasses, tests de combinaisons de paramètres. Périmés : pistes Cython (tout est en C++), PySide2.

Chaque nom documenté existe (lu, et `getstate`/`setstate`/`etat_sans_defauts` exécutés en 3.13).

Construction : `sphinx-build` du venv SmartPythonEditor (3.12), lanceur `serializejson_essais/w4/sphinx_lance.py`
(épingle rapidjson comme `tests/conftest.py`, dépendances `apply`/blosc2 prises du venv SmartPython 3.12,
thème alabaster car `sphinx_rtd_theme` absent). **Avertissements : 1 avant, 1 après**, le même, préexistant
et hors périmètre (docstring de `Encoder.append`, __init__.py, liste à puces sans ligne vide — à DOC-4).
Rendu après : « serializejson 0.4.0 », `serializejson.dumpb` présent, « Future Versions » absent.
Non fait : `docs/` (HTML construit de février 2025) n'est pas régénéré — il faut le thème rtd absent ici,
et rien n'indique qu'il est encore publié depuis ce dossier.
Relecteur (sonnet) : deux défauts relevés et corrigés — `loads(s, obj=x)` réutilise aussi l'instance par
défaut (`obj`/`iterator` sont hors `argsDict`), et la phrase de « Functions API » (« creation … at each
function call ») contredisait le nouveau paragraphe. Reconstruit après correction : 1 avertissement, le même.
Passe de simplification : conf.py — la lecture de version tient en trois lignes, `version = release` gardé
(Sphinx affiche `version` dans certains thèmes) ; index.rst — rien à retirer de plus.

## [DOC-1] README.rst — index par défaut, attributes_filter, barreaux, plateformes, pip git+

Garde du brief : `grep -c "safely load untrusted" README.rst` = 0 à 23 h. ⚠ README.rst porte AUSSI un
changement NON COMMITÉ d'une autre session (SEC-4, ligne 44 : « do not load untrusted … ») : mon commit
DOC-1 doit venir APRÈS le sien, ou l'emporterait.

Fait (remplacements à motif unique, vérifiés un par un) :
- `filter_ = False` → ``attributes_filter=False`` (exécuté : `_p` filtré par défaut ; paramètre lu
  __init__.py:1021). La docstring du module (__init__.py:46) dit encore `filter_` : DOC-4, pas à moi.
- index : « can write a position index » → `dump` vers un chemin l'écrit PAR DÉFAUT (sidecar, `index=None`
  pour aucun) ; « nothing is paid when the index is not asked for » → il est payé par défaut. Exécuté :
  dump vers `a.json` dépose `.a.json` ; `indexation.FORME_DEFAUT = "sidecar"`.
- graphes : « level 1 » seul → barreau 1 pour dumps/dumpb, barreau 6 pour dump/append vers fichier
  (exécuté : `bareme_smart_defaut_ram = 1`, `_fichier = 6`). La phrase « Pure in-memory conversion — level 1 »
  (l. 84) est JUSTE (en mémoire = barreau 1) : gardée.
- « the same on every platform » → libsodium liée dans les roues Linux x86_64 et Pyodide. Écarté : affirmer
  qu'une construction depuis les sources la lie aussi — `setup.py` la construit depuis le clone `libsodium/`
  non versionné, non vérifié pour `pip install git+`.
- `pip install git+` : avertit qu'il construit l'extension C++ (un `.so` natif), compilateur C++ et en-têtes
  Python requis.
- Déjà justes, non touchés : roues « Linux x86_64, CPython 3.10 to 3.14 » (l. 28) et « Python 3.10 or greater »
  (l. 32), conformes à `setup.py` ; aucune mention d'un extra `crypto` (extras actuels : dev, test, blosc2).
Sphinx (README inclus dans index.rst) reconstruit : 1 avertissement, le même préexistant.
Preuve : exécuté (3.13) pour index, filtre, barreaux ; lu pour setup.py.

## Non fait : DOC-5 (consolidation de CLAUDE.md, 1 315 lignes)

Laissé OUVERT : contexte de la session à 72 % au retour du travail de nuit, la règle « finir l'item en
cours, ne commencer qu'un item voisin » s'applique ; consolider 1 315 lignes en garantissant chaque piège
demande une session neuve. DOC-1 (README) a été fait à la place : voisin de DOC-2/3 (mêmes faits :
setup.py, défauts de dump, README inclus dans la doc Sphinx).

## Commits

Aucun : la demande d'autorisation de 19 h 4x a reçu « j'ai rien compris » ; après 21 h, pas de question.
À demander au matin, en clair. TODO et ORDRE (fichiers en index sans aucun commit) : commit à part.

## [DOC-1] Prémisse tombée (Superviseur, 29/12 00 h 54)

W2 a RÉTABLI la promesse de chargement sûr dans README.rst (demande de Baptiste 28/12 23 h 02, SEC-4
inversé) : la garde du brief (« safely load untrusted » absent) ne tient plus. Mes hunks README ne
touchent pas cette phrase (filtre, index, barreaux, libsodium, pip git+), mais DOC-1 reste NON commité :
au matin, relire mes hunks contre la version commitée de W2 et demander à Baptiste ce que DOC-1 devient.

Relu le 29/12 à 01 h 15 contre f7022a3 (W2, promesse de chargement sûr rétablie l. 44) : il ne reste dans
le diff de README.rst que mes six hunks (filtre, index ×2, barreaux, pip git+, libsodium) ; aucun ne
touche la ligne 44 ni ne recouvre une ligne de W2. DOC-1 est commitable seul, sur l'accord de Baptiste.
