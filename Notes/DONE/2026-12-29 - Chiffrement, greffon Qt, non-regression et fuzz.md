# 29/12/2026 — Chiffrement, greffon Qt, non-régression et fuzz (Worker 10)

Demande : Baptiste, 29/12/2026 15:48, au menu du Superviseur (« Il reste 14 items ouverts dans les TODO … ») :
« traite tous les itmes , meme si on consomme du quotas ». Brief : `serializejson_essais/equipe/briefs/Worker_10.md`
(SEC-10, API-10, API-12 partie Qt, PUB-2, CRA-9).

## SEC-10 — plafond scrypt de lecture, réglage `_logn_par_cle`

- Constat (audit 27/12, l. 486-488) : `LOGN_MAX = 22` laisse un fichier hostile réclamer 4 Gio et ~15 s de scrypt ;
  `_logn_par_cle` n'est pas borné, garde les mots de passe, n'est pas vidé par `_vide_caches`.
- Décision (avis du Superviseur, 29/12 15:53, piste A) : **plafond 22 gardé**. C'est celui de l'outil age ; l'outil
  age écrit 18 ; le vecteur officiel `scrypt_work_factor_23` (tests/test_encryption.py) prouve le refus au-delà,
  vérifié AVANT tout calcul (`_stanza`, l. 332). Surface acceptée : 4 Gio / ~15 s par fichier hostile, maintenant
  écrite dans la docstring de `work_factor`.
  Écartées : B, plafond 20 (1 Gio, ~4 s) — refuse à tort tout fichier légitime écrit à 21-22 (par `work_factor` ou un
  age réglé hors défaut) ; C, plafond réglable à la lecture — change l'API.
- `_logn_par_cle` est un RÉGLAGE posé par l'appelant (`work_factor`), pas un cache alimenté par les fichiers lus : il
  ne grandit qu'aux appels de l'appelant. Correctif : `work_factor(pw, LOGN_ECRITURE)` retire l'entrée (et le mot de
  passe qu'elle tient) ; docstring qui le dit. La rétention du mot de passe y est la même que dans les caches de
  lecture/écriture (bornés à 32, `_TAILLE_CACHE`). Pas de vidage dans `_vide_caches` : c'est l'aide des tests, et
  vider un réglage y changerait en silence le coût écrit (la fixture de test_encryption.py le remet déjà à `{}`).
- Preuve : `tests/test_non_regression_chiffrement.py::test_work_factor_au_defaut_retire_le_reglage` ROUGE sans le
  correctif (`_encryption.py` d'origine : `{'secret': 18}` restait), VERT avec ; test_encryption.py 58 verts (3.13).

## API-10 — greffon json Qt : QBrush sans état, QPen à brush vide

- Reproduit (3.13, PySide6 par qtpy6) : `dumps(QBrush(QColor(4,5,6), Dense3Pattern))` écrivait
  `{"__class__": "QtGui.QBrush", "__init__": []}`, relu en NoBrush noir ; `QPen(QBrush(…, CrossPattern), 3)` écrivait
  ce brush vide. Trois défauts de plus trouvés en corrigeant :
  1. `serializejson_QPen` testait `brush.style() == 1` : toujours faux sous PySide6 (enum), donc le brush (vide) était
     écrit même pour un stylo plein, contrairement à l'intention du code.
  2. Brush gardé + `color` écrit : les clés triées appliquent `setColor` APRÈS `setBrush`, et `QPen::setColor`
     remplace le brush par un brush plein — le style était perdu même avec un brush complet.
  3. `brush.texture()` (QPixmap) AVORTE le processus sans QGuiApplication (Fatal Python error: Aborted) ;
     `getstate(getters=True)` et `remove_default_values=True` l'appellent (introspection, instance par défaut).
- Correctif (`plugins/serializejson_PyQt5_PySide2.py`) : `serializejson_QBrush` écrit à la main `color`, `style`,
  `textureImage` si TexturePattern, `transform` si non identité ; `serializejson_QPen` compare à
  `QtCore.Qt.SolidPattern`, n'appelle plus `texture()` (plein ⇒ sans texture), et retire `color` quand le brush est
  gardé (`remove=["color"]`) ; `remove` en listes (était la chaîne `"brush"`, test de sous-chaîne — point d'API-12).
- Format : QBrush passe de `{}` (inutilisable) à son état ; QPen plein n'écrit plus de brush vide (intention d'origine),
  QPen non plein écrit le brush complet sans `color`. Autres classes Qt inchangées. Les anciens fichiers se relisent
  comme avant (brush vide → NoBrush, comme avant).
- Existant : `getstate` de `serializejson.tools` (getters nommés essayés) ; écarté parce que `remove_default_values`
  instancie un QBrush par défaut et l'introspecte, d'où `texture()` et l'abandon du processus ; sans
  `remove_default_values`, il écrit `textureImage` nulle et `transform` identité à chaque brush.
- Non couvert : brush à dégradé (`gradient()`, QGradient) — ni avant ni après ; QBrush à texture non testé.
- Preuve : `tests/test_non_regression_qt.py` (6 tests : 4 styles de QBrush, QPen à brush hachuré, QPen plein sans
  brush) — 6 ROUGES sur le greffon d'origine (`git show HEAD:…`), 6 VERTS avec ; test_pyside6_qobjects/application
  verts (3.13).

## API-12, partie greffon Qt (la partie `__init__.py` est à Worker 9)

- `QIcon.__eq__` rendait False dès qu'une taille était disponible, même `icone == icone`. Correctif : même
  `cacheKey()` → vrai ; tailles différentes → faux ; sinon images égales à chaque taille ; autre type → NotImplemented.
- `remove = "brush"` chaîne (test de sous-chaîne dans `getstate`) : listes (voir API-10).
- QBitmap s'écrivait `"QtGui.QBitmap.fromData"` avec le PBM : non autorisé à la relecture, et `QBitmap.fromData`
  attend (taille, bits, format), donc illisible même autorisé (`TypeError: not enough arguments`). Correctif : écrit
  comme QPixmap (`"QtGui.QBitmap"`, `{"data": PBM}`), relu par `_serializejson_loadPBM` (QImage.fromData +
  `QBitmap.fromImage` + `swap`) : `loadFromData`, hérité de QPixmap, relisait en 32 bits (sonde
  `serializejson_essais/w10/sonde_bitmap.py` : MonoOnly 32 bits, swap 1 bit).
- `image_conversion` faisait `from QtGui import QImage` : noms que seul le greffon pose dans `sys.modules`. Il importe
  maintenant `QtCore, QtGui` DU greffon (même binding, dépendance explicite). Le greffon continue de publier ces noms
  (CLAUDE.md § 2 : d'autres peuvent s'y fier) ; ce fichier (`_smartframework/image/image_conversion.py`) n'était pas
  nommé dans le brief, mais l'item le vise.
- Preuve : `tests/test_non_regression_qt.py` 3 tests de plus (QBitmap aller-retour sans autorisation en plus, QIcon
  à tailles multiples, image_conversion sans les noms publiés) : 9 ROUGES sur greffon + image_conversion d'origine,
  9 VERTS ; test_pyside6_qimage et test_qt_plugins_fallback 28 verts (3.13).

## PUB-2 — non-régression des sept bloquants

Relevé (sous-agent `releve`) des tests existants pour chaque cas de l'audit
(`Notes/AUDIT 2026-12-27 - Audit complet du depot.md`, l.21-110) ; seuls les manquants sont écrits dans
`tests/test_non_regression_bloquants.py` (19 cas). Les correctifs étant déjà commités, ces tests sont VERTS dès
l'écriture : ils figent l'entrée de l'audit, ils ne prouvent pas un correctif neuf.

| Bloquant (ligne de l'audit) | Cas | Test |
|---|---|---|
| 1 (l.21) | enveloppe `type` → Fraction | existant `test_json_hostile.py:16 test_class_non_chaine_refuse` |
| 1 (l.21) | même chose avec `subprocess.Popen` + `touch` | NEUF `test_1_popen_par_enveloppe_type` (fichier témoin absent) |
| 2 (l.33) | `exit['__call__']`, builtin nu, `__globals__` | existant `test_json_hostile.py:79 test_ref_hors_document_refuse` |
| 2 (l.33) | `root['a']['clear']` | existant `test_json_hostile.py:88 test_ref_n_appelle_pas_de_methode` |
| 2 (l.33) | `root.__class__.__base__.__subclasses__`, breakpoint/globals/vars/input/help | NEUF `test_2_ref_dunder_et_builtins` |
| 3 | `{"__class__":"type","__init__":"os.system"}` | existant `test_json_hostile.py:32 test_type_n_importe_plus_tout_nom` |
| 4 | numpy modifié après `dump(path)` | existant `test_donnees_par_defaut.py:15 test_tableau_modifie_apres_dump` |
| 5 (l.65) | `frozenset({bytes(range(200))})`, `{(1, b)}` 2000 o, tels quels | NEUF `test_5_cas_de_l_audit_tels_quels` (voisin existant `test_set_de_bytes`) |
| 5 (l.65) | Counter / OrderedDict / defaultdict à clés bytes | NEUF `test_5_dicts_a_cles_bytes` |
| 6 (l.79) | numpyB64 `[1,2305843009213693952]` blosc2_diff | existant `test_entrees_forgees.py:76 test_dimensions_forgees` |
| 6 (l.79) | cumsum itemsize 3/5/7 | existant `test_entrees_forgees.py:103 test_cumsum_largeur_forgee` (S3, S5, V7) |
| 6 (l.79) | cumsum itemsize 6 | NEUF `test_6_cumsum_itemsize_6` |
| 6 (l.79) | clé `"["*1000000` | existant `test_entrees_forgees.py:95 test_cle_profonde` |
| 6 (l.79) | UTF-8 surlong `"\xc1\x81"` | existant `test_entrees_forgees.py:124 test_utf8_surlong_refuse` |
| 7 (l.93) | plan de forme `{"a","b","c"}` + `x/y/z/p/q/r` tel quel | NEUF `test_7_plan_de_forme_cas_de_l_audit` (voisin `test_plan_de_forme_imbrique`) |
| 7 (l.93) | coercedKey | existant `test_api_python.py:153 test_cles_converties_et_triees` |
| 7 (l.93) | `indent="\ud800"`, sous-classe de str | existant `test_entrees_forgees.py:60 test_str_non_encodable` |

Preuve : 19 verts (3.13), puis suite ×3 ci-dessous.

## CRA-9 — fuzz minimal sur loads

Écart au libellé du TODO (« atheris ou AFL ») : ni l'un ni l'autre. atheris est absent des trois venvs (pas de pip
ici), et sans construction instrumentée il ne guiderait que le Python ; AFL demande une construction instrumentée du
module (C++ hors brief). Retenu (avis du Superviseur, piste B) : mutateur sans dépendance, `tests/fuzz_loads.py`
(hors collecte pytest), corpus `tests/fuzz_corpus/` (7 documents produits par `--genere-corpus`). atheris reste la
suite possible.
- Décodage dans un SOUS-PROCESSUS `-X faulthandler`, stderr capturé, lots de 200 cas : un code de retour non nul
  ou un blocage (120 s) sauve graine + lot + entrée minimisée (`.bin`) + trace (`.txt`). Minimisation par moitiés,
  40 itérations au plus ; durée bornée par `--duree`.
- Variantes, chacune au moins 50 fois par lot : `loads` brut, `loads(rehydrate=True, authorized_classes=…)`,
  `load(path, iterator=True)` sur un fichier remplacé APRÈS la pose de son index, `loads(encryption_key=…)` sur un
  document chiffré muté (en-tête age tronqué compris).
- Lancement : `python tests/fuzz_loads.py --duree 10 --graine 0` depuis la racine. Pas d'ajout au workflow de
  publication ; l'intégration CI est une décision de Baptiste.
- Variante `iterator` corrigée après relecture : le premier jet dumpait 30 octets, sous le seuil d'indexation
  (1024) — aucun index posé, la voie par index jamais exercée — et un fichier remplacé de taille différente aurait
  fait ignorer l'index (`indexation.lit` contrôle la TAILLE). Désormais : objet de 7 Kio (`OBJET_ITERATION`),
  octets remplacés EN PLACE (triplets position/octet), taille gardée ; sonde
  `serializejson_essais/w10/sonde_fuzz_index.py` : index présent avant ET après mutation.
- Résultat : graine 0, 10 s, 1800 cas, 9 lots : AUCUNE trouvaille (3.13). Rien à écrire au TODO Plantages C.

## Relecture (sous-agent `relecteur`) : trois remarques
- Fuzz `iterator` sans index : CORRIGÉ (ci-dessus).
- QPen à brush dégradé : annoncé « stylo invisible » ; SONDÉ (`w10/sonde_qpen_degrade.py`) : relu SolidPattern,
  couleur valide, visible ; le dégradé est perdu, comme avant ce diff (QBrush ne porte pas `gradient()`). Limite
  laissée ouverte, déjà dite au § API-10 « non couvert : dégradés ».
- Texture à palette (QBitmap, Indexed8) : table de couleurs non écrite par `image_conversion` ; limite
  PRÉEXISTANTE du format (CLAUDE.md § 4, « QImage Indexed8 »), non traitée ici.

## Suite complète ×3 (sous-agent `testeur`, puis relance moi-même pour 3.14)

- 3.12.13 : 621 verts ; 3.13.14 : 623 verts (avant `test_non_regression_bloquants.py`).
- 3.14.6 : **segfault déterministe (3/3)** dans `tests/test_donnees_fausses.py::test_liste_videe_pendant_l_ecriture`
  (`serializejson/__init__.py:411 dumps`), test de dd136be, hors de mes fichiers ; sans lui : 640 verts, 1 échec
  (`test_dict_qui_change_de_taille_pendant_l_ecriture`). Signalé au Superviseur, non corrigé ici (C++ hors brief).
- Goldens `tests/serialized` inchangés après chaque run.
- Après relecture : les quatre fichiers de test touchés (bloquants, qt, chiffrement, test_encryption) : 86 verts ×3 (3.12.13, 3.13.14, 3.14.6).

## Suivi de 1445b56 : tests Qt en sous-processus (défaut relevé par le Superviseur, constaté par W9)
`tests/test_non_regression_qt.py` créait un QApplication DANS le processus pytest (fixture `application`) : sans
affichage (bac, CI) le processus entier avortait (« Fatal Python error: Aborted »), suite et `build_pgo.sh` stoppés ;
mes runs posaient `QT_QPA_PLATFORM=offscreen` à la main, ce qui masquait le défaut. Aligné sur le motif existant
(`test_pyside6_application.py`) : chaque cas (`cas_*`) tourne dans un sous-processus `QT_QPA_PLATFORM=offscreen`,
skip si PySide6/qtpy6 absent ; un seul test paramétré `test_greffon_qt[cas]`, 6 cas. Preuve, variable retirée
(`env -u QT_QPA_PLATFORM`, 3.13) : 6 verts ; greffon + image_conversion de 1445b56~1 : 6 rouges.
Suite complète ×3 (`testeur`, `env -u QT_QPA_PLATFORM`, test_liste_videe_pendant_l_ecriture désélectionné, segfault 3.14 confié à W9) : 643 verts ×3 (3.12.13, 3.13.14, 3.14.6), aucun « Fatal Python error », goldens inchangés.
