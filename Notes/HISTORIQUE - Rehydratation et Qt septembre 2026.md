# Historique — greffon Qt, réhydratation au fil du parse, SmartFramework, qtpy6 (16/09 → 20/09/2026)

Récits copiés TELS QUELS du CLAUDE.md du dépôt le 29/12/2026 (consolidation DOC-5, W6),
lignes de l'ancien fichier indiquées. Ce qui y est devenu faux est signalé dans la section
« Périmés » de CLAUDE.md ; le texte ci-dessous n'est PAS corrigé (c'est un récit daté).

<!-- ancien CLAUDE.md, lignes 552-906 -->

## Addendum nuit du 16 au 17/09/2026 — connexions Qt par introspection
## PySide6 (ordre de Baptiste « vas-y, implémente ça dans le greffon pour
## PySide6 »), COMMITÉ git 3ddae9b (18/09 22 h 15)

Le greffon serializejson_PyQt5_PySide2.py sérialise les connexions
signal→slot SANS surcharger connect (ancien hack new_connect/parse
SUPPRIMÉ, avec l'import `parse`) :

- **connections(root)** : dumpObjectInfo() de chaque QObject de l'arbre
  créé par python (Shiboken.createdByPython), lignes captées par
  qInstallMessageHandler. dumpObjectInfo nomme le récepteur par
  (classe, objectName), ambigu entre enfants anonymes → objectName
  temporaires `~sj<index>` posés puis restaurés (émet objectNameChanged).
  Signaux `destroyed` ignorés. Chaque connexion est stockée UNE fois,
  sous la clé "~connections" (triée en dernier) du plus proche ancêtre
  Qt commun émetteur/récepteur : les deux bouts sont déjà écrits quand
  le $ref l'est. Signal surchargé → index par sa signature C++
  (`valueChanged['int']`, `deux['int,QString']`). Signal→signal marche.
- **Connection.__setstate__** reconnecte en UniqueConnection : une
  connexion refaite par le __init__ de l'objet rechargé n'est pas doublée.
- **Non couvert** : lambdas/fonctions libres (« <functor or function
  pointer> », non retrouvables) ; PyQt5/6 (PyQtSlotProxy opaque, aucune
  introspection sans hook) → liste vide, comportement d'avant.
- **Décodeur (générique, tools.py + __init__.py)** : un $ref vers
  l'attribut d'un objet EN COURS de construction (`root.on_value` alors
  que root est encore un dict) échouait en KeyError. from_name reçoit
  `materialize` : sur KeyError d'un dict porteur de `__class__`, il
  pré-crée l'instance (Decoder._materialize, rangée dans
  dict["__class__"] comme le faisait déjà end_object) et prend l'attribut
  dessus. end_object simplifié en conséquence.
- Test : tests/test_pyside6_connections.py (sous-processus PySide6
  offscreen, 6 connexions dont surchargée et inter-branches, preuve par
  le rouge avec `--sans-lister`). 225 tests × 3.12/3.13/3.14.
  Coût mesuré : arbre de 390 widgets, dumps 1,4 → 10 ms (dumpObjectInfo
  par objet, O(n × profondeur)).
- Préexistant, constaté, NON touché : au rechargement les enfants créés
  par __init__ ET ceux recréés du json coexistent (4 QLabel pour 2) ;
  serializejson_QSpinBox n'écrit pas de parent ; les classes QtCore
  (QTimer) ne sont pas autorisables par le greffon.

Fichiers du chantier (les MIENS) : serializejson/plugins/
serializejson_PyQt5_PySide2.py, serializejson/tools.py,
serializejson/__init__.py, tests/test_pyside6_connections.py, ce fichier.

Constaté le 17/09 au soir (questions de Baptiste sur la ré-hydratation),
PRÉEXISTANT, non touché : `loads(json, obj=existant, updatables_classes=
[QtWidgets.QSpinBox])` est INERTE sur les widgets Qt — le json porte
`"QtWidgets.QSpinBox"` (type_str retire le préfixe d'API) alors que
set_updatables_classes bâtit `PySide6.QtWidgets.QSpinBox` ; la
comparaison de _exploreToUpdate échoue en silence, identités conservées
mais état non appliqué (spin 0 au lieu de 7). Identique sur les sources
commitées (vérifié par stash). Pendant json du mode
`create_QWidget=False` de SmartFramework/serializePython : à raccorder
(normaliser le nom dans set_updatables_classes par le même type_str).
→ CORRIGÉ la nuit suivante (_UpdatableClasses, addendum ci-dessous).

## Addendum nuit du 17 au 18/09/2026 — réhydrater ou recréer une application
## AU FIL DU PARSE (rehydrate — DÉFAUT depuis 01 h 22 —, qt_tree=True,
## load_application), COMMITÉ git 3ddae9b (18/09 22 h 15)

Demande de Baptiste (17/09 soir) : « réhydrater une application ou en
recréer une de toutes pièces en désérialisant (loader qui crée
l'application ?) », après revue des alternatives. Décision de Baptiste
(23 h 39) : PAS de double passe — le mode `obj=` actuel (tout le json en
dicts puis _exploreToUpdate) était PROVISOIRE, on construit/adopte
au fur et à mesure. Plan : ~/.claude/plans/eager-humming-wilkes.md.
Sortie de l'écrivain identique. Côté lecture, `rehydrate` est le DÉFAUT
(voir « Addendum 18/09, 01 h 22 » plus bas) ; qt_tree et load_application
restent opt-in.

### Volet A — décodeur : crochet `construct` (rapidjson.cpp + __init__.py)

- `Decoder(rehydrate=True)` (propagé par load/loads/Decoder.loads ; le
  module `loads` passe par `Decoder.loads` → `_appel`, qui garde `obj`
  dans `_live_root` SANS le passer au C : la voie update python n'est
  jamais prise). `rehydrate=False` laisse `construct` à None côté C :
  un test de pointeur nul, rien d'autre — c'est la voie classique, y
  compris l'ancien mode update `obj=` en python.
- C++ : l'enveloppe est en TÊTE du dict, les enfants arrivent après.
  À la première clé d'état (SjKeyConstruit, dans Key, hors __class__/
  __items__/$ref/__new__/__init__) ou à la fermeture sans état
  (EndObject), SjConstruit instancie (natives dict/type/numpyB64 →
  rien ; plan de classe connu et rehydrateEnC → tp_new/call en C ;
  sinon appel python `_construct(classe, args, slot, ancêtre, clés,
  stateless)`) et range l'INSTANCE dans `__class__` de l'enveloppe.
  Les `$ref` vers cet objet résolvent aussitôt (SjCibleRef, factorisé
  des deux sites) ; à la fermeture, SjAppliqueEtat (factorisé des deux
  blocs by_setattr/__dict__ dupliqués) applique l'état sur l'instance
  trouvée dans `__class__`, en sautant les clés `~…`. Chaîne des clés
  bornée au plus proche ancêtre construit (SjChaine) ; SjAncre :
  adoption sans état SEULEMENT si l'ancêtre est un argument du
  constructeur (enfant Qt anonyme) — sinon une enveloppe-valeur (QColor,
  Decimal) serait figée. `updatables_classes` non vide → voie python.
- Python `_construct` : authorized_classes, classe via `constructors`,
  homologue vivant par `_descend` (attribut / clé / index / lecteur
  `rehydrate_getters` pour les clés `~…`, accesseur Qt appelé si
  méthode), adopté si `type(vivant) is cls` (et dans updatables_classes
  si donné), sinon `tools.instance`. `__init__` jamais rejoué sur un
  adopté. Racine avec obj= adoptée sans vérification.
- `_UpdatableClasses(set)` : noms ET classes résolues — corrige
  l'inertie préexistante (« QtWidgets.QSpinBox » du greffon contre
  « PySide6.QtWidgets.QSpinBox » de class_str_from_class).
- Mémoire : pic = résultat + O(profondeur), indépendant de N (test
  test_rehydrate_memoire_bornee : transitoire(1000) < 2×transitoire(100)).

### Volet B — greffon Qt, écriture (qt_tree=True)

`encoder_parameters["qt_tree"]=False`. Avec True : `~windows`
(QCoreApplication, topLevelWidgets créés par python, triées (type,
objectName, windowTitle)), `~children` (QWidget créés par python, ordre
de création, identité POSITIONNELLE), `~layout` (grille : `[élément,
row, col, rowSpan, colSpan(, alignment)]`, sous-layouts, addLayout/
addWidget idempotents), propriétés minimales (windowTitle/geometry des
fenêtres, text/checked, centralWidget), `~connections` en dernier.
Lecteurs `rehydrate_getters["~children"|"~layout"|"~windows"]`.
`connections(root)` accepte l'application comme racine (connexions
inter-fenêtres), filtre `in_document` et slots privés `_q_`.
Correctifs préexistants : QSpinBox/QLineEdit/QPlainTextEdit écrivent
leur parent ; QLayout unifié (l'ancien QGridLayout rendait None) ;
`Encoder.default` → ValueError nommant une Reference hors document.

### Volet C — loader

`constructors` QApplication/QGuiApplication/QCoreApplication →
`application()` rend l'instance existante ou la crée (argv du json
ignoré). `load_application(fichier, obj=None, **kw)` = instance assurée
+ `load(..., rehydrate=True)` ; `app.exec()` reste à l'appelant.

### Tests

tests/test_rehydrate.py (7, sans Qt : adoption, remplacement sur classe
différente, sans état ancré/remplacé — voie C prouvée par sonde
decode_class_plan —, updatables_classes, recréation, mémoire bornée) ;
tests/test_pyside6_application.py (sous-processus offscreen : --ecrit,
--recree processus vierge, --rehydrate ×2 identités conservées ;
--sans-rehydrate ROUGE attendu = doublons de la voie classique).

### Passe de simplification (par fichier du commit)

- __init__.py : `_construct` construisait lui-même (liste/dict/
  scalaire/remove_add_braces) → remplacé par `tools.instance` (−9 l.) ;
  reste regardé, rien à enlever.
- rapidjson.cpp : SjPlan (cache decode_class_plan en ligne factorisé),
  SjCibleRef (deux sites $ref), SjAppliqueEtat (deux blocs d'état) ;
  raccourci memcmp des natives GARDÉ (évite un appel python par
  enveloppe dict) ; SjAncre gardé, couvert par test.
- greffon : hack new_connect/parse/ctypes, connection_infos, get_parents,
  QGridLayout séparé SUPPRIMÉS ; regardé, rien de plus.
- tools.py : regardé, rien à enlever.

### Pièges payés cette nuit

- Le module `loads()` court-circuitait `_appel` (obj passé au C → voie
  update python, rehydrate inerte) : router par Decoder.loads.
- Le crochet est lié à la CRÉATION du Decoder (`__new__`) : pas de
  bascule après coup.
- Un bouton anonyme référencé par une connexion mais hors document →
  TypeError obscur : filtre `in_document` dans connections().
- Les layouts exposent des SignalInstance (junk) → `remove_types`.
- Une classe Qt du greffon s'autorise par son NOM écrit
  (« QtWidgets.QFrame »), pas par l'objet classe.
- Mesure mémoire : garder le résultat vivant, sinon `courant` le perd.
- dump() vers un chemin est asynchrone : `wait_writes()` avant lecture.
- **PGO : un .gcda périmé (gcc 16.1, du 10/08) fait ÉCHOUER en silence
  le run instrumenté sous gcc 16.2** (« libgcov profiling error: Version
  mismatch »), et la passe use compile à vide — supprimer
  `rapidjson/build/temp.*-3XX/rapidjson.gcda` avant generate (le .so
  312 du 01:07 a été rebâti pour ça). Un run interrompu laisse un .so
  INSTRUMENTÉ (5 Mo au lieu de 2,2) en place.
- L'environnement 3.11.15 n'est pas exécutable depuis ce compte
  (« Permission non accordée ») : le .so 311 reste celui du 16/08.

### Validation finale (18/09, 01 h 10 → 01 h 25)

- PGO ×3 (3.12/3.13/3.14) rebâtie à gcda neuf, .so ≈ 1,99 Mo chacun ;
  233 tests verts sur chaque version, goldens tests/serialized restaurés
  et diff-clean après chaque run. Sortie de l'écrivain inchangée.
- A/B lecture PGO contre PGO commité (5372044), même 3.13, tours
  interlacés, min de 60 à 200 loads, charge 3-5 : tout est dans le bruit
  (±4 %, signes qui s'inversent d'un run à l'autre) SAUF datetime,
  +8 à +11 % sur 800 objets, retrouvé trois fois. Ciblé ensuite :
  datetime_200 +14 %, datetime_800 +10 %, datetime_3200 +0,7 %,
  time_800 −0,1 %, date_800 +5 %, decimal_800 −8,5 %. Un coût réel par
  enveloppe croîtrait avec N, et time/date prennent EXACTEMENT le même
  chemin (SjEnvelopeHead → EndObject → EnvelopeConstruct, dont la seule
  addition est un PyUnicode_CheckExact en tête) : c'est un effet de
  placement PGO sur la branche datetime, pas un coût du crochet. Le
  crochet inactif est un test de `rehydrateOn` dans Key() et deux dans
  EndObject, rien de plus. Non retouché — à revérifier au prochain
  rebuild PGO si l'écart persiste dans le même sens.

## Addendum 18/09, 01 h 22 → 02 h — `rehydrate` devient le DÉFAUT

Question de Baptiste (01 h 19) : « on peut lancer une application par un
simple load ? ». Réponse : sans `rehydrate=True`, un load ordinaire prend
la voie classique et double les enfants créés par les `__init__`.
Baptiste (01 h 22) : « ce n'est pas vraiment ce qu'on veut ! » → le
crochet est actif par défaut (`Decoder(rehydrate=True)` dans la
signature, `rehydrate=False` = voie classique, mode update `obj=`
inclus). Aucun changement d'API : le mot-clé existait déjà, seule sa
valeur par défaut change ; l'écrivain n'est pas touché.

### Ce que le défaut a fait surgir, et les correctifs

- **pendingB64 (piège)** : `test_bytes_blosc2` rendait « corrupted
  blosc chunked payload ». SjConstruit tirait pour la classe `bytes`
  dont la charge était un DIFFÉRÉ b64 pas encore rempli (placeholder à
  zéros) → `bytesB64.__new__` décompressait des zéros. bytes/bytearray
  rejoignent numpyB64 dans la liste des natifs que SjConstruit saute
  (la voie classique vide la file avant d'instancier). Vérifié sur 8
  combinaisons seuil/compression + bytearray.
- **Coût du crochet sur les classes à plan** (A/B on/off MÊME binaire,
  9 tours interlacés, min de 100 loads, charge ~2,5) : première mesure
  plain +34 %, slots +25 %, arbre +84 % (avec_init −70 % : construit en
  C au lieu de python). Trois resserrements EN C :
  1. `envFresh` (HandlerContext) : instance issue de `object.__new__`
     sans args → `__dict__` vide, aucun homologue vivant possible
     dessous, état affecté d'un bloc (`__dict__ = mapping`) comme la
     voie classique ; SjChaine décline sans allouer sous un ancêtre
     frais.
  2. SjChaine en deux passes (repérage sans allocation, liste bâtie
     seulement si un vivant est possible) ; SjVivant par
     `PyObject_GetOptionalAttr` (≥ 3.13, sinon `_PyObject_LookupAttr`) :
     pas d'exception créée puis effacée.
  3. `envConstruit` (HandlerContext) : la construction d'un niveau
     n'est tentée qu'UNE fois — faite ou déclinée ; les clés d'état
     suivantes ne repassent plus par le GetItem `__class__`, et une
     classe déclinée par python n'est plus rappelée à chaque clé.
     SjKeyConstruit commence par ce drapeau et par `specialKey`
     (un dict de données = un test booléen). `plansParType` : find
     avant emplace (emplace allouait un nœud à chaque objet).
  Résultat (même protocole) : plain +3,5 %, slots +9,8 %, arbre
  +12 %, avec_init −71 % ; données (dict_int, list_str, tuples,
  datetime, bytes, nested) dans le bruit (−0 à +7 %, signes mêlés
  d'un run à l'autre). Résidu ≈ 40-50 ns par objet construit
  (SjPlan par nom + tp_new déplacé de EndObject vers Key + 2 find).
  Chasse arrêtée là : sous le bruit de la machine chargée.
  Sur le binaire PGO final (3.13, même protocole, charge ~4) : plain
  +7 %, slots +3,5 %, arbre +0,6 %, nested +3,8 %, avec_init −75 % ;
  dict_int, list_str, tuples, datetime, bytes −0 à −8 %.
- Tests : test_rehydrate.py affirme `construct is not None` par défaut
  et None avec `rehydrate=False` ; test_pyside6_application
  `--sans-rehydrate` passe `rehydrate=False` (rouge attendu).
- PGO ×3 rebâtie sur la source finale (les .so 312/314 de 01 h 11
  étaient antérieurs aux deux correctifs C).

## Addendum 18/09, 02 h → 03 h — SmartFramework passe sur le paquet
## (demande de Baptiste « peut tu passer SmartFramework sur la nouvelle
## voie ? »), COMMITÉ git 3ddae9b, hg SmartFramework r146-148, SmartOS r129

Réponse à « qu'est-ce qui empêche SmartFramework d'utiliser la version
actuelle ? l'absence de serializePython ? » : NON. Quatre obstacles, tous
levés : (1) le fork de 2023 dans `SmartFramework/serialize/` avec ses
propres registres ; (2) le paquet n'était importable d'aucun venv (pas
installé) ; (3) les greffons du paquet importaient
`SmartFramework.serialize.tools` EN PRIORITÉ (`try: from SmartFramework…
except:`) → deux jeux de registres selon l'ordre des imports ; (4) la
branche Qt de SerializeInterface ne savait réhydrater qu'en python.
serializePython reste dans SmartFramework et partage désormais les
registres du paquet.

Côté paquet (mes fichiers, en plus du chantier des deux nuits) : les 5
greffons (builtins, datetime, array, numpy, Qt) importent directement
`serializejson.tools` / `serializejson` — plus de préférence à
SmartFramework. `tools.py` lignes 2-9 importe toujours
`SmartFramework.tools.dictionaries` / `objects` (servi par le vrai
SmartFramework, ou par le stub du dépôt). 233 tests × 3.12/3.13/3.14
verts après ce changement.

Côté SmartFramework (hg, non commité) : serializejson.py/tools.py/
serialize_parameters.py/plugins/serializejson_numpy.py = relais
`sys.modules[__name__] = module du paquet` ; dotdict.py et les greffons
builtins/datetime/array/Qt/pickle_Qt RETIRÉS (`hg rm`) ; plugins/__init__
ne charge que omegaconf ; serializeRepr : `_recette_ndarray` pur python
(b64 + blosc v1) pour le format python — le greffon numpy du paquet rend
des objets C (RawBytesToBase64, BloscDiffere) que seul l'écrivain C sait
écrire ; `SmartFramework/__init__.py` : import paresseux de
serialize_parameters (import SmartFramework reste sans Qt) ;
SerializeInterface : format défaut "json", sniff d'un .dat python
existant au premier caractère, widget Qt réhydraté par
`serializejson.loads(string, obj=widget, authorized_classes=[type(widget),
*authorizedClasses])`, `filtre` str → booléen `attributes_filter` (le
fork refusait déjà la str : branche json jamais utilisée avant).
Test manuel neuf `serialize/tests/test_SerializeInterface_rehydrate.py`
(json + python OK, `--sans-rehydrate` rouge : spin à 0).

Côté machine : depuis le 19/09/2026, le dépôt est `/DATA/Python/serializejson`
(plus de lien depuis `GITHUB/`), installé en éditable `editable_mode=compat`
par les requirements SmartPython de SmartOS (le mode par défaut laisse
gagner le dossier du dépôt, paquet espace de noms vide, car `/DATA/Python`
est sur `sys.path`).

Cas limite CONNU de l'adoption, non couvert : `self.a = self.b = Fils()`
(un même enfant sous deux attributs) — le second est un `$ref`, adopté
tel quel ; sans problème tant que le json vient du même code.

Pièges payés : les .dat au format python écrits avant le 18/09 importent
`numpyB64`/`instance` depuis `SmartFramework.serialize.…` → migrés par
`SmartFramework/serialize/migre_dat_vers_paquet.py` (18/09 23 h 10, plus
aucun relais dans SmartFramework ; Dropbox à migrer par Baptiste) ;
`authorized_classes`
est obligatoire pour la classe cible (TypeError « not in
authorized_classes » sinon, même en rehydrate : `_construct` décline
puis `_inst_from_dict` tranche).

## Addendum nuit du 18 au 19/09/2026 — doublons de widgets à la relecture
## json d'un .dat SmartFace, migration des .dat, COMMITÉ 19/09 au soir

Point de départ : « quelle serait la meilleure méthode pour migrer tous
mes fichiers .dat en json ? » puis « peux-tu écrire un script qui permette
d'orchestrer tout ça ? ». Le premier aller-retour sur
SmartFace/patchs/SmartFaceEditUI.dat (1,8 Mo python) rechargé depuis son
json DOUBLAIT 35 QWidget (contenus de dock anonymes, group boxes, labels,
PlotUI) : l'adoption d'une enveloppe SANS ÉTAT n'était autorisée que si
l'ancêtre construit figurait dans ses arguments, or un contenu de dock
anonyme s'écrit `root.dockWidgetContents_N` avec pour seul argument son
QDockWidget (lui-même adopté), pas la racine.

- **Ancre = registre des ADOPTÉS** (rapidjson.cpp `adoptes`/SjAdopte/
  SjAncre, `Decoder._adopted` créé par parse dans `_appel` avec l'id de la
  racine vivante, lu par le C par l'attribut interné `_adopted`) : une
  enveloppe sans état est adoptée ssi l'un de ses arguments de constructeur
  est un objet déjà adopté ; chaque adoption (C ou `_construct`) s'inscrit.
  Remplace l'ancienne règle « ancêtre dans les args ou traversée »
  (drapeau `traversee` supprimé). Les enveloppes-valeur (Decimal, QColor :
  args scalaires) restent jamais adoptées.
- **Chaîne à travers une enveloppe pas encore construite** (SjChaine /
  SjEnveloppeTraversee, `_descend` sur pas-tuple) : un objet donné au
  `__init__` d'un enfant nommé (le parent écrit en plein dans
  `root.X.__init__['parent']`, référencé ensuite par $ref) est atteint par
  un pas `(slot, classe_str)` — l'homologue vivant doit être de cette
  classe exacte, le pas suivant lit l'argument par son accesseur Qt
  (`parent()`, méthode liée appelée sans argument).
- Greffon Qt : `qt_tree` lu par `getattr(serialize_parameters, "qt_tree",
  False)` (paramètre absent d'un `serialize_parameters` importé avant le
  greffon) ; `connections()` ignore les attributs `_…` et les
  `remove_types` en cherchant les objets du document ; tools `_getitem`
  descend par clé, sinon attribut, accesseur appelé si méthode.
- Validé : sonde de doublons vide (findChildren par (type, objectName,
  parent) avant/après), re-dump python A (dat) == B (json), json A == B
  (2 172 228 octets), 233 tests × 3.12/3.13/3.14 sur PGO rebâtie (02 h 24,
  .so ≈ 1,99 Mo, gcda supprimés avant), goldens restaurés.
- Script livré côté SmartFramework : `serialize/migre_dat_vers_json.py`
  (voir le CLAUDE.md de SmartFramework, section serialize/). Dans le bac à
  sable seul SmartFaceEditUI.dat est migrable (4 lignes d'écart : vidéo
  Dropbox invisible → `--garde-diff`) ; SmartFaceUI/SmartFaceRecordUI ne
  s'importent pas ici (ids_peak, playsound — préexistant), Dropbox/Data/
  DAT invisible : la migration réelle est à lancer par Baptiste.

Fichiers du chantier (les MIENS) : rapidjson/rapidjson.cpp, .so ×3 PGO,
serializejson/{__init__.py,tools.py}, serializejson/plugins/
serializejson_PyQt5_PySide2.py, tests/objects/*.py (imports vers le
paquet), ce fichier. Le .so 311 apparaît modifié : PAS à moi, ne pas le
commiter.


<!-- ancien CLAUDE.md, lignes 923-1017 -->

## Addendum 19/09/2026 — greffons QTimer/QAction, enums PySide6, ancre
## « ancêtre ouvert » (question de Baptiste « on ne peut pas créer des
## greffons pour ces objets ? »)

- **qt_state (greffon Qt)** : QTimer (interval, singleShot, timerType,
  active en dernier → start()) et QAction (text, shortcut, checkable,
  checked, enabled, visible) écrivent leur état Qt via getters, reposé
  par setters dans __setstate__. toolTip/statusTip ÉCARTÉS exprès :
  toolTip vaut le texte par défaut, l'écrire le figerait. Autorisés :
  "QtCore.QTimer", "QtGui.QAction", "QtWidgets.QAction" (Qt5), "const".
- **Défaut PRÉEXISTANT corrigé : aucune valeur d'enum PySide6 n'était
  sérialisable** (KeyError dans serializejson_Enum) — les membres d'un
  enum python ne sont pas dans le __dict__ du parent. register_consts
  parcourt les membres de chaque classe d'enum ; QtCore couvert en plus
  de QtGui/QtWidgets.
- **Défaut corrigé : en RECRÉATION (sans obj=), les enfants sans état
  d'une racine construite par __init__ étaient DOUBLÉS** (2 QLabel /
  4 QWidget pour 1 / 2) : l'ancre n'acceptait que les objets adoptés.
  Ancre élargie aux ANCÊTRES CONSTRUITS ENCORE OUVERTS (SjOuvert : pile
  des contextes, envConstruit, instance dans __class__/envClass) ;
  tranchée en C pour les deux voies (python reçoit stateless=False si
  ancré ; `_anchored` supprimé). Première tentative REJETÉE : inscrire
  tout objet construit par __init__ comme adopté — trop large, un
  argument FERMÉ (le Vec d'un Point) faisait adopter une enveloppe-valeur
  vivante. Test test_rehydrate_argument_construit_ferme_n_ancre_pas,
  rouge (0 ≠ 5) sur cette version.
- Tests : tests/test_pyside6_qobjects.py (recréation + réhydratation,
  `--rouge` = voie classique qui double) ; 235 tests × 3.12/3.13/3.14
  sur PGO rebâtie (19/09 18 h 30, gcda supprimés avant).

## Addendum 19/09/2026 soir — critère d'adoption : réconciliation PAR
## ARGUMENT (plan ~/.claude/plans/eager-humming-wilkes.md)

Défaut de départ : un enfant créé par le `__init__` de son parent, avec
arguments de constructeur ET état, était adopté en IGNORANT ses arguments
(`SegEtat(3, 4)` rouge relu `0 0 rouge`). La règle d'ancre (sans état →
adopté seulement si ancré ; avec état → toujours adopté) ne regardait pas
les arguments. Baptiste a refusé d'étendre l'ancre (« c'est du sparadra »)
et demandé de comparer les alternatives avant de choisir.

Alternatives écartées (détail dans le plan) : B lire les arguments du vivant
par son RÉDUCTEUR (le réducteur Qt calcule état + connexions par
dumpObjectInfo : ×N sur un arbre, et les positionnels restent sans nom) ;
C tout appliquer par nom sans comparer (setParent CACHE le widget même à
parent identique) ; D reconstruire puis transplanter l'état (widgets non
transplantables, enfants du neuf pointant sur le neuf) ; E déclaration par
classe (intrusif, déjà rejeté en 2021) ; F déplacer les arguments dans
l'état côté écrivain (change la sortie, ne répare pas les json existants).

**Retenu (G) : réconcilier argument par argument, PAR NOM, sur le vivant de
même type exact.**
- json sans arguments (nullptr, liste/tuple/dict vide) → adopté en C, aucun
  appel python (chemin chaud des données inchangé) ;
- sinon `Decoder._reconcile(vivant, args, slot)` : noms du dict de kwargs,
  ou `inspect.signature(cls)` pour un positionnel (cache par classe ;
  argument unique écrit DÉBALLÉ et remove_add_braces emballés d'abord) ;
  valeur vivante lue par attribut, ou par accesseur appelé (Qt) ; égale
  (identité, ou même type et `==`) → rien ; différente → setter `setNom`
  (accesseur) ou attribut inscriptible (property avec fset, descripteur de
  données, `__dict__`) ; illisible/inapplicable → Faux, l'appelant
  construit un neuf. Différences appliquées seulement si TOUTES passent
  (jamais de mutation partielle), avant l'état. Sans noms : comparaison en
  bloc au réducteur, rien d'applicable.
- Le parent d'un enfant Qt est un argument égal par identité : l'ancienne
  ancre devient un cas particulier. SUPPRIMÉS : SjAncre, SjOuvert, SjAdopte,
  le registre `adoptes`/`Decoder._adopted`, le paramètre stateless (C et
  `_construct`), remplacés par SjSansArgs + `decoderReconcile`.
- Étage 3 (reconstruit) : l'ancien vivant est DÉFAUSSÉ EN FIN DE PARSE
  (`tools.rehydrate_discarders`, Qt : setParent(None) + deleteLater). Pas
  en cours de route : détacher un enfant décalerait les rangs `~children`
  des frères suivants.
- Connexions (question de Baptiste) : celles du json sont déjà différées
  (`~connections` en dernier, UniqueConnection) ; celles du `__init__` sont
  du code utilisateur — hors périmètre, comme le risque d'un signal émis
  pendant la restauration, qui existait déjà pour l'état.
- Risque assumé : modifier sur place un vivant PARTAGÉ le modifie pour tous
  ses détenteurs (déjà vrai pour l'état adopté).

Tests : tests/test_adoption.py (neuf, 9 cas × valeurs/voie × recréation/
réhydratation : échelle/fige reconstruits, les autres adoptés) ;
test_rehydrate (Valeur égale adoptée telle quelle, différente modifiée sur
place) ; test_pyside6_qobjects (Echelle Qt reconstruite sans doublon,
l'ancienne détachée — ROUGE sans défausse —, label adopté resté visible).

Validation (19/09, 19 h 45) : PGO ×3 rebâtie (gcda supprimés, .so ≈ 1,99
Mo), 272 tests verts × 3.12/3.13/3.14, aucun test Qt sauté, goldens
restaurés. A/B lecture 3.13 PGO contre PGO commité ab79a30 (7 tours
interlacés, min de 40 loads, charge 3-4) : dans le bruit — un A/A
(commité contre sa propre copie) donne déjà jusqu'à ±10 % sur ce
protocole inter-processus, le neuf reste dans cette fourchette (−2,5 à
+7,8 %, signes mêlés, avec_init/slots/plain légèrement devant).
Piège : un A/B ENTRE PROCESSUS sans A/A témoin fait croire à une
régression de +9-16 % sur les données (premier passage) — toujours
lancer l'A/A dans la même boucle.


<!-- ancien CLAUDE.md, lignes 1164-1260 -->

## Addendum 20/09/2026 — qtpy remplacé par qtpy6 (decision de Baptiste
## « je veux remplacer qtpy par qtpy6 »)

Les deux greffons Qt (`serializejson_PyQt5_PySide2.py`,
`pickle_PyQt5_PySide2.py`) prennent `qtpy6` (PySide6/PyQt6, PySide6 par
défaut) au lieu de `qtpy` (qui part sur PyQt5 quand `QT_API` n'est pas
posé — c'est ce qui se mesurait ici, dans un shell nu). Repli inchangé
en cascade si qtpy6 est absent : PySide6 direct → PyQt5 (ses alias
`pyqt*` posés en place) → PySide2 → `API = None`. **PyQt6 n'est pas
proposé en repli direct** : enums scopées et noms `pyqt*`, deux branches
du greffon (`API != "PyQt6"`) supposent la normalisation de la couche.

- Le patch `QtCore.SignalInstance` disparaît : qtpy6 le garantit, la
  branche PyQt5 le pose elle-même.
- `_smartframework/image/image_conversion.py` (seul autre import qtpy,
  importé par le greffon seul) ne choisit plus de couche : il prend
  `QtGui`/`QtCore` **publiés par le greffon dans `sys.modules`** — son
  binding, jamais un second.
- `tests/objects/pyqt_objects.py` exigeait déjà `PyQt5.sip` : il importe
  PyQt5 directement ; le drapeau `use_qtpy` de `test_serialize_vs_pickle`
  devient `use_pyqt5` (il dit ce qu'il allume).
- Format json INCHANGÉ (`type_str` retire le préfixe d'API, relecture par
  `sys.modules["QtCore"…]`) : goldens et anciens json intacts, les chaînes
  `"qtpy.QtCore.*"` d'`authorized_classes` restent (compat de lecture).
- `setup.py`/`setup.cfg`/`egg-info` : extra `dev` = qtpy6 + PySide6.

**Défaut PRÉEXISTANT trouvé en exerçant ce qu'aucun test ne couvrait
(question de Baptiste « tu as tout testé ? »), corrigé** : la
sérialisation d'un QImage était ROUGE sous PySide (donc sous tout lanceur
posant `QT_API=PySide6`, et désormais par défaut) — `constBits()` rend un
`sip.voidptr` à dimensionner sous PyQt mais un `memoryview` déjà
dimensionné sous PySide, et `image_conversion` appelait `setsize`
inconditionnellement. `_octets_dimensionnes` sert les deux formes (tranche
à la même longueur que l'ancien `setsize`, octets identiques) ; test neuf
`tests/test_pyside6_qimage.py`, rouge prouvé correctif neutralisé.

Branches de repli du greffon exercées une par une (finder qui masque les
modules) : qtpy6 → PySide6 direct → PyQt5 (alias `Signal`/`SignalInstance`
posés, modules publiés) → `API = None`. PySide2 n'est pas testable ici
(son `shiboken2` natif ne charge pas sous 3.13).

Validé : 375 tests × 3.12/3.13/3.14 (venvs SmartPython, qtpy6 installé,
API_NAME = PySide6), dont les 56 tests Qt réellement exécutés (pas
skippés) ; goldens restaurés après run. Constatés au passage, PRÉEXISTANTS
et hors périmètre : `libblosc2.so` est introuvable dans ces venvs, la
compression ne se fait donc plus (les goldens réécrits par un run passent
de `b64_blosc2` à `b64`) ; `tests/objects/pyqt_objects.py` casse à
l'import (widgets créés sans QApplication) — code mort, `use_pyqt5`
est faux.

## Addendum 20/09/2026 — tests complétés sur le périmètre Qt (demande de
## Baptiste « peux-tu compléter les tests ? »)

Ce qui n'avait été vérifié que par scripts jetables est versionné, et le
reste du périmètre touché est couvert. Quatre défauts de plus, tous
PRÉEXISTANTS mais tous rendus visibles PAR DÉFAUT par le passage à PySide6,
trouvés en écrivant ces tests et corrigés (chacun prouvé par le rouge,
correctif neutralisé un par un) :

- **Le pas des lignes (`bytesPerLine`) était ignoré** : toute QImage dont la
  largeur utile n'est pas un multiple de 4 octets (Grayscale8, RGB888 ou
  RGB16 de 5 pixels) se relisait DÉCALÉE, en silence — sous PyQt comme sous
  PySide. `_octets_image` (image_conversion) prend les octets au pas réel et
  les remet au pas aligné sur 32 bits, seul pas que
  `QImage(bytes, w, h, format)` suppose à la relecture ; une image bâtie sur
  un tampon étranger au pas imposé est redécoupée. Les images alignées (tout
  ARGB32/RGB32) ne changent pas d'un octet.
- **`QImage_to_numpy` était inappelable** (`array.QImage = qimage` sur un
  ndarray nu, sans `__dict__`) → sous-classe `_ArrayQImage`.
- **`numpy_to_QImage(array, Format_RGB32)` levait OverflowError** : `array *
  65793` sur un uint8, que numpy ≥ 2 refuse de promouvoir → `.astype` avant.
- **Le greffon PICKLE était rouge sous PySide6** : `int(obj.style())` sur une
  enum PySide6 lève TypeError, et son constructeur refuse l'entier en retour
  — les enums sont désormais transmises telles quelles (elles se picklent),
  comparées par `.value` (`_entier`). Au passage `reduce_QPen` perdait les
  largeurs fractionnaires (`width()` arrondit : 2,5 relu 3) → `widthF()`.

Tests neufs (37 cas) :
  - `tests/test_pyside6_qimage.py` étendu : aller-retour 5 formats × largeur
    alignée/non alignée, pas des lignes, pas étranger, image nulle, Indexed8
    (les octets passent, la table de couleurs NON — limite du format, le json
    ne porte que octets/largeur/hauteur/format), `QImage_to_compressed_bytes`,
    `QImage_to_numpy`, `numpy_to_QImage` (6 formes + 2 refus).
  - `tests/test_qt_plugins_fallback.py` : les quatre branches de la cascade
    d'import des DEUX greffons, chacune en sous-processus, modules masqués par
    un chercheur en tête de `sys.meta_path` — qtpy6, PySide6 direct, PyQt5
    (avec ses alias `Signal`/`SignalInstance`/`Slot`/`Property`), aucune API
    (serializejson reste utilisable). Vérifie aussi les modules `QtCore`/
    `QtGui`/`QtWidgets` publiés dans `sys.modules`, dont `image_conversion`
    dépend. Rouge prouvé en retirant la publication, puis un alias.
  - `tests/test_qt_pickle_plugin.py` : réducteurs du greffon pickle (QPen ×4,
    QBrush ×3, QPolygon/QPolygonF) et, en sous-processus offscreen, les
    widgets (QSpinBox, QCheckBox, QLineEdit, QPlainTextEdit, QWidget).

Validé : **412 tests verts + 1 skip × 3.12/3.13/3.14**, goldens restaurés,
aucun `.so` touché (changements purement python).

