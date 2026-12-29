# serializejson — consignes de travail (consolidé le 29/12/2026, DOC-5)

Ce fichier garde ce qui sert à CHAQUE session : démarrage, invariants par sous-système,
pièges (une ligne chacun, datée), ce qui reste ouvert. Les récits datés des campagnes
(août → septembre 2026) sont copiés EN ENTIER, tels quels, dans `Notes/HISTORIQUE - *.md`
(section 6) ; chaque invariant pointe vers son récit. Une leçon neuve s'écrit ICI en une
ligne + son récit dans `Notes/DONE/AAAA-MM-JJ - <sujet>.md`, jamais en addendum ici.

## 1. Démarrage

- **Interpréteurs** : `/DATA/Python/SmartPython/CachyOS/versions/SmartPython-3.1x.yy_2026-07-26/bin/python3`
  (3.12.13, 3.13.14 ; variable `SERIALIZEJSON_VENVS` de `rapidjson/build_pgo_tous.sh`). Le 29/12
  il n'existe pas de `SmartPython-3.14.6_2026-07-26` (seulement `versions/3.14.6`) : retrouver
  l'interpréteur 3.14 avant de citer une validation × 3. 3.10 a disparu le 09/08 ; 3.11.15 n'est
  pas exécutable depuis ce compte (18/09). Seuls les `.so` 312/313/314 sont suivis par git
  (310/311 désuivis en d203598, copies locales périmées).
- **Import** : jamais `import serializejson` nu depuis la racine — le dossier `rapidjson/` masque
  le module compilé. `tests/conftest.py` charge `rapidjson/rapidjson<EXT_SUFFIX>` PAR CHEMIN et
  l'épingle sous `rapidjson` ET `serializejson.rapidjson` ; tout script du dépôt fait
  `import conftest` (19/09). `SERIALIZEJSON_TESTS_ROUE=1` (CI) teste la roue installée à la place.
- **Tests** : depuis la RACINE, `python -m pytest tests/ -q -p no:typeguard` (typeguard casse sous
  3.14). Après un run, restaurer les goldens `tests/serialized/*.json` (`git checkout`).
  pytest ne teste PAS la roue (conftest force les sources).
- **Construction PGO** : `cd rapidjson && ./build_pgo.sh /chemin/python3` (jamais depuis la racine :
  crée un `rapidjson.cpp` vide + InvalidVersion). Supprimer `rapidjson/build/temp.*-3XX/rapidjson.gcda`
  avant (gcda d'une autre version de gcc = échec silencieux). Un .so PGO fait ≈ 2,43 Mo depuis
  libsodium liée (a5bffcc ; ≈ 1,99 Mo avant) ; un run interrompu laisse un .so INSTRUMENTÉ, bien
  plus gros. Les copies `serializejson/*.so` se remplacent par `cp` vers un temporaire + `mv`.
- **Bibliothèque GÉNÉRALISTE** (consigne de Baptiste, 19/09) : aucun nom, test ni exemple n'évoque
  l'usage applicatif qui a motivé une demande.
- **Installation éditable** (`editable_mode=compat`, requirements SmartPython de SmartOS ; le mode
  par défaut laisse gagner le dossier du dépôt, paquet espace de noms vide, car `/DATA/Python` est
  sur `sys.path`) : toute réinstallation rebâtit `rapidjson/*.so` HORS PGO → `git checkout` de ces .so.
  → HISTORIQUE Construction (19/09 21 h 31) et Réhydratation et Qt (18/09 02 h).
- **dump() vers un chemin est ASYNCHRONE** et pose un index sidecar PAR DÉFAUT : `_attend_ecritures()`
  (ou `rapidjson.wait_writes()`) avant toute lecture du fichier ; `load()` synchronise.
- **Commits** : git, fichiers nommés un par un, jamais de push sans demande, sans mention Claude.
- **Suivi** : `Notes/TODO/` (ordre : `ORDRE des TODO par urgence.txt`), `Notes/DONE/`, audit
  complet `Notes/AUDIT 2026-12-27 - Audit complet du depot.md` (architecture § 2),
  plan `Notes/PLAN 2026-12-28 - Suites de l'audit.md`.

## 2. Invariants par sous-système

**Écriture (writer C++).** Zéro repli python sur tout le catalogue, sauf clés tuple/frozenset et
premier passage (remplissage des caches). Têtes d'enveloppe au memcpy (EnvelopeHead), séparateurs
fusionnés (SepEtIndent) ; la règle « une ligne » des `__init__`/`__new__` vit dans le writer,
SingleLine ne sert qu'au repli numpy. Les 257 branches de mode rapidjson sont gratuites : ne pas
les élaguer (rejeté 09/08). Corpus PGO : `rapidjson/pgo_workload.py`, à étendre avec chaque voie
neuve (flottants à graphie longue, enveloppes, appends, compression différée, numpy).
→ HISTORIQUE Performances.

**Lecture (reader + PyHandler).** SjTryEnvelopeHead reconnaît `{"__class__": "nom", "__new__"|"__init__":`
sans rien consommer avant acceptation (décliné à la racine, avec string/start_object hooks, numpyB64).
Dict d'enveloppe DIFFÉRÉ : invariant `object == nullptr ⟺ envState ∈ {3..6} et envClass ≠ nullptr` ;
tout écart de forme → EnvFlush/EnvDeferMaterialize recrée le dict à l'identique de la voie classique.
EndArray passe par ReplaceInParent. dumps/dumpb/loads réutilisent une instance par défaut PAR
THREAD (réentrance gérée). Registre `constructors` = AUSSI cache de résolution des noms : tester
la nature de la valeur, jamais la présence de la clé (02/10). → HISTORIQUE Performances.

**`$ref`.** Raccourci SAX, anneau dumped_classes. Plancher ~121-133 ns (contre ~18 ns le memo
pickle) : au-delà c'est une décision de FORMAT. Un même objet sous N clés = 1 écriture + N−1 `$ref`.

**Fil d'écriture, index, append.** Les grands str partent SANS ÊTRE LUS (Bloc::Echappe, scan et
échappement dans le fil, graphie identique à Writer::EchappeUn). L'index se corrige par DELTAS :
journal (posBrut, expansion) relevé par le fil, `sj_index_corrige` au rangement (strict `<`).
Append : entrées corrigées à la mort de CHAQUE écrivain (`sj_append_ferme`, exact par époques).
Toute voie gardée par `index_ == nullptr` est inerte sur un dump par défaut (index sidecar
`indexation.FORME_DEFAUT`) : prouver la voie par sonde avant de mesurer. → HISTORIQUE Performances.

**Compression.** blosc2 du fork (`rapidjson/libblosc2_serializejson.so`, dlopen). Différée au fil
(BloscDiffere, EtiquetteDiffere) : étiquette choisie par le fil (`b64_blosc2` si csize < taille,
sinon `b64`), bloc différé compté zéro à l'index + delta au journal ; compresseur d'avance par
écrivain (avance bornée à 2 trames, blocs compressés en place). Déterminisme : contexte blosc2 en
cache CLÉ PAR TAILLE d'entrée (SjCctxKey.nbytes). numpy : remise différée seulement si
to_compress est le tampon d'origine ; repli brut porte « b64 » (lu par les seuls lecteurs neufs —
compat descendante seulement). « smart » sans niveau : barreau 1 en RAM, 6 vers fichier
(`bareme_smart_defaut_{ram,fichier}`, tools.py). Les identités d'octets valent par méthode
(la voie RAM préfixe la taille décomprimée numpy, la voie fichier non). → HISTORIQUE Performances.

**Itération (`Decoder(path)`, `load(..., iterator=True)`).** `_LectureAvance` : un maillon d'avance,
adaptatif (`_SEUIL_LECTURE_AVANCE` 500 µs, premier maillon non compté, infini sous emscripten),
décodeur tenu par référence FAIBLE, paramètres poussés par VALEURS sans s'inscrire dans
`_decoder_owner`. `_arme_index` : bornes `root[i]` de l'index frais (racine liste). Scanner
`_scan_appended` : memchr dans les chaînes. Protocole : tranche vide = relire, sauf vide-frontière
d'une valeur simple continuée. → HISTORIQUE Performances.

**Réhydratation (défaut `rehydrate=True` depuis le 18/09).** Crochet C `construct` lié à la
création du Decoder : à la première clé d'état ou à la fermeture, SjConstruit instancie et range
l'instance dans `__class__` ; état appliqué par SjAppliqueEtat (clés `~…` sautées). Natifs sautés :
dict, type, numpyB64, bytes, bytearray (charge b64 différée pas encore remplie). `envFresh` /
`envConstruit` : construction tentée UNE fois par niveau. Adoption d'un homologue vivant de même
type exact par **réconciliation PAR ARGUMENT** (19/09 soir) : sans arguments → adopté en C
(SjSansArgs) ; sinon `Decoder._reconcile` compare par nom (kwargs ou `inspect.signature`), applique
les différences par setter/attribut seulement si TOUTES passent, sinon reconstruit ; l'ancien
vivant est défaussé EN FIN DE PARSE (`tools.rehydrate_discarders`). `rehydrate=False` = voie
classique (dont l'ancien mode update `obj=`). `authorized_classes` reste obligatoire pour la
classe cible. `_UpdatableClasses` : noms ET classes. → HISTORIQUE Réhydratation et Qt.

**Greffon Qt** (`plugins/serializejson_PyQt5_PySide2.py`, et `pickle_PyQt5_PySide2.py`). Binding
par qtpy6 (PySide6 par défaut), repli PySide6 → PyQt5 → PySide2 → `API = None` ; il publie
`QtCore/QtGui/QtWidgets` dans `sys.modules` (dont dépend `_smartframework/image/image_conversion.py`).
Format json INCHANGÉ (`type_str` retire le préfixe d'API). Connexions par `dumpObjectInfo` (PySide6
seul), stockées sous `~connections` du plus proche ancêtre commun, reconnectées en
UniqueConnection. `qt_tree=True` (opt-in) : `~windows`, `~children`, `~layout`. `qt_state` :
QTimer, QAction (toolTip/statusTip exclus exprès). QImage : octets au pas réel remis au pas
aligné 32 bits. Les classes Qt s'autorisent par leur NOM écrit (« QtWidgets.QFrame »).
→ HISTORIQUE Réhydratation et Qt.

**Chiffrement age v1** (`encryption_key`, `encryption_in_base64` ; `_encryption.py`, `sjcrypto.h`).
scrypt + ChaCha20-Poly1305, segments 64 Kio, analyse stricte (logN ≤ 22 vérifié avant scrypt).
**libsodium 1.0.22 liée en statique** dans le module, natif comme wasm (a5bffcc ; clone épinglé
`libsodium/`, `rapidjson/libsodium_statique.py`) : plus de cryptography ni de libcrypto. Classes
à clé = sous-classe créée à la volée (coût nul sans clé). Cache d'écriture = EN-TÊTE ENTIER +
file key (jamais le sel seul avec une file key neuve : réutilisation (clé, nonce)). Cache des
en-têtes ouverts. Dump chiffré vers un chemin asynchrone, sans index (sidecar périmé supprimé).
Suites postérieures au récit : `work_factor`, `prime`/`salt`, sel gardé à la relecture
(9ba16ff, f0b4321, adcdedf ; CHANGELOG « Unreleased »). → HISTORIQUE Chiffrement age.

**Formats datetime.** `datetime.datetime` : texte RFC 9557 (`isoformat()`, `[clé ZoneInfo]` si
ZoneInfo), naïf écrit en C ; autres tzinfo en forme reduce ; formes 10 octets et 7 entiers
toujours lues. → HISTORIQUE Construction, publication et formats.

**Plateformes.** Roues Linux cp310→cp314 par cibuildwheel, Trusted Publishing (workflow
`.github/workflows/python-publish.yml`, NE PAS le renommer), tag `v*`. WebAssembly (Pyodide 0.29.3) :
`scripts/construit_wasm.sh`, pas de threads (append sans rattrapage des `$ref`, pas de lecture
d'avance, chiffrement différé synchrone). SmartFramework est EMBARQUÉ (`serializejson/_smartframework`) ;
les greffons importent `serializejson.tools`. → HISTORIQUE Construction, publication et formats.

## 3. Pièges (à ne pas repayer)

Bancs et mesures
- Espion qui surcharge `Encoder.default` : désactive le chemin natif qu'il compte ; envelopper `_cle_json` (06/08).
- Sous charge : cibles au compte d'opérations, A/B interlacés dans le MÊME processus, jamais de ratios absolus (06/08).
- A/B entre processus sans A/A témoin dans la même boucle : fausse régression ±10-16 % (19/09).
- Setup qui fabrique ses documents avec le binaire testé = mesure de l'état du tas : documents via `json.dumps` (10/08).
- Dump qui réécrit la même cible = mesure du writeback : `os.sync()` par cas + fsync après `wait_writes` (10/08).
- Même objet sous N clés = mesure de `$ref` : un objet DISTINCT par clé (10/08).
- Sous charge 7-8, tout cas < 100 µs est du bruit : grossir les cas, témoin obligatoire (10/08).
- Prouver la voie prise avant de mesurer (sonde `sys.getrefcount(s)` après dump : +1 = str parti différé) (10/08).
- Mesure mémoire : garder le résultat vivant (18/09).
- Écart PGO de placement possible sur une branche (datetime +8-11 % au 18/09) : revérifier au rebuild suivant.

Construction
- `build_pgo.sh` se lance depuis `rapidjson/` (10/08, repayé).
- Build lancé du mauvais dossier échoue en silence : vérifier la ligne « copying », pas `grep -c` (06/08).
- Ne pas éditer les sources pendant un build d'arrière-plan : binaires mélangés (06/08).
- gcda périmé (gcc 16.1 → 16.2) : run instrumenté en échec silencieux ; les supprimer avant (18/09).
- `std::thread::hardware_concurrency()` coûte ~1,7 µs dans le bac : `static const` (06/08).
- `PyLong_FromString` exige un tampon terminé : copie bornée d'abord (06/08).
- Réinstallation éditable : .so hors PGO + copies `serializejson/*.so` préférées à l'import (19/09).
- Fichiers CRLF (CHANGELOG.rst, `rapidjson/*.h`) : `sed -i` les convertit en LF ; version lue avec `\r` (19/09, 25/09).
- wasm : zlib-ng avec détection CPU = module invalide (`WITH_RUNTIME_CPU_DETECTION=OFF`) ; roue par
  `loadPackage`, jamais `unpackArchive` ; nom de roue valide (25/09).
- wasm : `sodium_init` jamais appelé (randombytes par EM_ASM, absent d'un side module) (26/09).
- Lancer un fil coûte > 100 µs dans le bac : un seul fil sous 1 Mio (20/09).

Bac à sable et shell
- `nohup … &` dans un appel Bash ne survit pas : arrière-plan de l'outil (06/08).
- Scripts d'outillage jamais dans `/tmp` (nettoyeur) (05/08).
- `jobs/<id>/tmp` inscriptible par Write mais pas par Bash : logs dans le dépôt ou `$TMPDIR` (10/08).
- zsh : `echo ===` échoue (guillemets) ; `for o in $var` ne découpe pas (10/08).
- Copies `serializejson/*.so` de pip en 755 : masque ACL r-x ; remplacer par copie + `mv` (19/09).

Asynchronisme et index
- dump vers un chemin : asynchrone (68 octets lus au lieu de 346) ; un aller-retour vert ne prouve rien (10/08).
- dump vers un chemin pose un index sidecar par défaut (10/08).
- chunk_size plus grand (16 Mo) est PIRE que 64 Ko (10/08).

Décodeur, réhydratation, Qt
- Le module `loads()` doit passer par `Decoder.loads` → `_appel` (sinon rehydrate inerte) (18/09).
- Le crochet est lié à `__new__` du Decoder : pas de bascule après coup (18/09).
- pendingB64 : ne jamais instancier bytes/bytearray avant que la file b64 soit vidée (18/09).
- Objet référencé hors document par une connexion → filtre `in_document` (18/09).
- Layouts Qt exposent des SignalInstance → `remove_types` (18/09).
- Inscrire tout objet construit comme adopté est trop large (enveloppe-valeur adoptée) — rejeté (19/09).
- `.dat` au format python d'avant le 18/09 : migrer (`SmartFramework/serialize/migre_dat_vers_paquet.py`).
- matplotlib : `parse_math=False` sur tout texte porteur de `$` (06/08).

## 4. Ouvert

Les TODO de `Notes/TODO/` font foi (issus de l'audit du 27/12). Restes épars des récits :
- Plancher `$ref` ; seuils malloc glibc (réglage processus, rapport pas code) (09-10/08).
- Append : un spawn de compresseur par maillon ; worker global à rouvrir sur profil réel (10/08).
- Pool de fils persistant pour le chiffrement 1-2 Mo, non fait (risque après fork) (20/09).
- Adoption : `self.a = self.b = Fils()` non couvert (18/09).
- Connexions Qt : lambdas/fonctions libres et PyQt5/6 non couverts (17/09).
- Voie classique (`rehydrate=False`) : enfants créés par `__init__` doublés (17/09).
- QImage Indexed8 : table de couleurs perdue (limite du format) ; PySide2 non testable ici (20/09).
- `tests/objects/pyqt_objects.py` casse à l'import (code mort, `use_pyqt5` faux) (20/09).
- `libblosc2.so` introuvable dans les venvs SmartPython au 20/09 (goldens réécrits en `b64`) : à revérifier.
- Interpréteurs 3.10/3.11 hors service : `build_pgo_tous.sh` les liste encore (29/12).

## 5. Périmés corrigés le 29/12/2026 (preuves dans `Notes/DONE/2026-12-29 - CLAUDE.md consolide.md`)

Ces affirmations des récits sont FAUSSES aujourd'hui (ne pas les croire en relisant l'HISTORIQUE) :
SjAncre, SjOuvert, SjAdopte, registre `_adopted` (remplacés par la réconciliation par argument) ;
`load_application` (supprimée en 3af5149) ; libcrypto par dlopen, `load_crypto_library`,
`load_sodium_library`, cryptography, façades sodium python, extra `crypto` (libsodium liée, a5bffcc) ;
« RIEN n'est commité » (10/08, commité 999764a) ; « tools.py importe SmartFramework »
(`serializejson._smartframework`) ; « 3.10 à reconsolider » (3.10 disparu, .so 310/311 désuivis
en d203598) ; « .so PGO ≈ 1,99 Mo » (≈ 2,43 Mo depuis a5bffcc) ; « datetime.datetime s'écrit en
forme reduce 10 octets » (texte RFC 9557 depuis le 24/09, f2ee0eb).

## 6. Récits (copies intégrales de l'ancien CLAUDE.md)

- `Notes/HISTORIQUE - Performances aout 2026.md` — passation 05-06/08, campagnes `$ref`/enveloppes,
  paquets de caractères, zéro-copie str, index par deltas, compression au fil, compresseur
  d'avance, numpy différé, smart par cible, lecture d'avance, memchr, itération par l'index
  (détail chiffré : `Notes/AUDIT 2026-08-02 - Python 3.11-3.14 et migration rapidjson.md`).
- `Notes/HISTORIQUE - Rehydratation et Qt septembre 2026.md` — connexions Qt, crochet construct,
  rehydrate par défaut, SmartFramework sur le paquet, doublons de widgets, QTimer/QAction,
  réconciliation par argument, qtpy6, tests Qt.
- `Notes/HISTORIQUE - Chiffrement age.md` — age v1, dump asynchrone, charge utile en C, libsodium.
- `Notes/HISTORIQUE - Construction, publication et formats.md` — PyPI, installation éditable,
  datetime RFC 9557, WebAssembly.
- Après le 26/09 : `Notes/DONE/` (etat_sans_defauts en C, publication 0.4.0, audit et suites).
