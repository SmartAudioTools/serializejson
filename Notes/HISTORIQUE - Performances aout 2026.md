# Historique — campagnes de performance, 05/08 → 10/08/2026

Récits copiés TELS QUELS du CLAUDE.md du dépôt le 29/12/2026 (consolidation DOC-5, W6),
lignes de l'ancien fichier indiquées. Ce qui y est devenu faux est signalé dans la section
« Périmés » de CLAUDE.md ; le texte ci-dessous n'est PAS corrigé (c'est un récit daté).

<!-- ancien CLAUDE.md, lignes 1-551 -->

# Passation — nuit du 05 au 06/08/2026, close le 06 à 10 h

## Addendum 09/08/2026 — campagne $ref/enveloppes (commit 7669ef7)

Trois retouches C++ commitées (raccourci $ref SAX −32 %, recyclage
des dicts d'enveloppe ~10-15 ns, anneau dumped_classes), PGO des 5
versions, 204 tests verts partout. Essayé et rejeté : itération
directe des sets (_PySet_NextEntry interne depuis 3.13), cache dédié
aux noms de classes (valCache couvre déjà).

Pistes identifiées, NON tentées, à reprendre le cas échéant :

1. **Création différée du dict d'enveloppe en lecture.** Aujourd'hui
   chaque StartObject alloue (ou recycle) un dict inséré aussitôt
   chez le parent via Handle(mapping) ; pour une enveloppe il est
   jeté à EndObject. Différer la création jusqu'à la première clé
   non-enveloppe supprimerait alloc + insertion + remplacement,
   plusieurs dizaines de ns par enveloppe. INVASIF : revoir
   l'insertion hâtive chez le parent et tous les points touchant
   current.object. À ne faire que sur binaire de chantier avec A/B
   min-de-N.
2. **Plancher $ref restant** (121-133 ns contre ~18 ns le memo
   pickle) : ce qui reste = poussée de contexte + dict vide (créé
   puis jeté, résorbable par la piste 1) + sonde du cache. Au-delà,
   c'est une décision de FORMAT (cf. « Le mur restant »).

Piège nouveau : le greffon pytest typeguard est trop vieux pour
3.14 (ImportError ast.Str) — lancer avec `-p no:typeguard`.

## Addendum 09/08/2026 fin de journée — campagne 3, tête d'enveloppe
## fusionnée + dict différé (lecture)

La piste 1 de l'addendum précédent est FAITE, combinée à une
reconnaissance LEXICALE de la tête d'enveloppe par le reader :

- **SjTryEnvelopeHead (reader.h)** : devant `{`, pure lecture en
  avant du motif `{"__class__": "nom", "__new__"|"__init__":` —
  rien n'est consommé tant que le handler n'a pas accepté ; remis au
  PyHandler en UN événement SjEnvelopeHead (StartObject + 2 parses
  de clé + 1 parse de chaîne économisés). Décliné à la racine, si
  string/start_object hooks actifs, ou pour numpyB64.
- **Dict d'enveloppe DIFFÉRÉ** : le contexte est empilé avec
  object=nullptr ; le cas nominal (EnvelopeConstruct à la fermeture)
  ne crée ni ne détruit plus aucun dict. Au moindre écart de forme,
  EnvFlush → EnvDeferMaterialize recrée le dict et l'insère chez le
  parent à l'identique de la voie classique (cas $ref vidage :
  insertion dans la tranche d'attente du parent + décalage des
  attenteBase plus profonds). Invariant : object==nullptr ⟺
  envState∈{3..6} et envClass≠nullptr.
- **EndArray dédoublonné** : son bloc de remplacement (end_array)
  dupliquait la fin de ReplaceInParent SANS les états d'enveloppe →
  remplacé par ReplaceInParent (−44 lignes). Au passage, la
  liste-valeur d'un slot d'enveloppe n'est PLUS soumise à end_array
  (la voie python la reconvertissait en liste par tolist() de toute
  façon ; l'ancien code C++ ne « marchait » que par une incohérence :
  il insérait le tableau dans le dict jeté et construisait sur la
  capture restée liste). Les listes imbriquées dans les args restent
  converties — vérifié identique au binaire de référence.

Gains lecture PGO contre PGO commité (min de 5 tours interlacés,
3.13) : datetime −17,8 % (3,36 → 2,77× pickle), tuples −16 %
(4,16 → 3,50), sets −15,6 % (2,42 → 2,04), bytes −8,9 %
(8,76 → 7,97) ; dicts/listes/écriture neutres (±1 %). 204 tests
verts sur les 4 versions, empreinte d'écriture identique, sonde des
écarts de forme (9 cas : clé en plus, $ref dans args, classe
inconnue, __class__ non-chaîne, end_array numpy) verte.

## Addendum 09/08/2026 soir — campagne « paquets de caractères »

Écriture uniquement, sortie inchangée à l'octet près (sha256 sur 11
cas × 3 configs), lecture neutre (±3 %). Trois leviers :

- **Écritures fusionnées** : séparateurs `,\n`+indentation et `": "`
  en UNE réservation (SepEtIndent), têtes d'enveloppe au memcpy,
  charge bytes imprimable en une réservation au pire cas. Gains PGO
  contre PGO commité (min de 5 tours interlacés) : datetime −57 %
  (0,36× pickle), tuples −34 % (2,24), decimal −32 % (0,39),
  bytes −22 %, sets −21 % (2,49).
- **Corpus PGO enrichi** (pgo_workload.py) : flottants à graphie
  LONGUE (sans eux le chemin complet de dtoa compile froid : ×1,7
  mesuré sur flottants quelconques) + les six familles à enveloppe.
  list_float −46 % (5,4 → 2,76× pickle).
- **Essayé et REJETÉ : élagage des options rapidjson** (modes figés
  en dur dans dumps_internal) : −9 à +4 % selon le placement du code,
  aucun signal — les 257 branches de mode sont parfaitement prédites,
  gratuites. Ne pas y revenir.

⚠ **L'environnement 3.10 a DISPARU de la machine** au redémarrage du
09/08 après-midi (versions/3.10.20 et SmartPython-3.10.20_2026-07-26
absents). Le .so 310 du dépôt reste celui du commit 7669ef7 : il
fonctionne mais ne correspond plus aux sources — à reconsolider si
l'environnement revient.

Trois missions successives, dictées par Baptiste : « chaque type sous
×2 de pickle » (20 h 26), puis « jusqu'aux performances de pickle »
(00 h 59, « mieux que pickle c'est bien aussi »), puis « lance une
campagne pour identifier les cas les plus problématiques » (03 h 32).
Récit détaillé dans `Notes/AUDIT 2026-08-02 ... .md`, sections 17
decies → quindecies, avec la TABLE FINALE chiffrée ; ce fichier est le
résumé opérationnel.

## État — chantier CLOS, tout commité

- Binaires PGO des 5 versions (3.10 → 3.14), batterie 117 tests verte
  partout (`tests/rapport_batterie_2026-08-06_1010.pdf`).
- **Zéro repli python, écriture ET lecture**, sur tout le catalogue —
  seules exceptions : les trois clés vraiment exotiques (tuple et
  frozenset EN CLÉ) des deux dicts non-str, et le remplissage des
  caches au premier passage.
- Table finale mesurée machine calme sur les binaires définitifs, deux
  passes concordantes : six catégories PLUS RAPIDES que pickle dans un
  sens (datetime ×0,73, decimales ×0,89 et slice ×0,95 en écriture ;
  str, list, composeds en lecture), quinze sous ×2 en lecture. Ce qui
  reste au-dessus de ×2 est chiffré et justifié dans l'audit.
- Écriture : têtes d'enveloppe fusionnées (EnvelopeHead), inliner
  scalaire dans huit boucles chaudes, cache des graphies de flottants
  par motif de bits, cache classe→nom des valeurs de type, branches
  natives directes pour sets/tuples/collections/datetime/date/time/
  timedelta/struct_time/Decimal.
- Lecture : décodage AU VOL des clés non-str, EnvelopeConstruct
  aiguillé par longueur de nom, caches par parse, interception b64 dès
  2 caractères, cache partagé des valeurs de type.
- dumps/dumpb/loads réutilisent une instance PAR DÉFAUT par thread
  (~11/7 µs de construction par appel économisés ; réentrance gérée).
- DÉCISION DE FORMAT : datetime.datetime s'écrit en forme reduce
  OCTETS (10 octets b64, comme date/time) — tzinfo désormais
  transporté (avant : PERDU), ancienne forme 7 entiers toujours lue.
  Greffon python datetime supprimé.
- Le hack SingleLine des __init__/__new__ est SUPPRIMÉ : la règle vit
  dans le writer ; SingleLine ne sert plus qu'au repli numpy qui porte
  un number_mode par sous-arbre.

## Le mur restant, à ne pas réattaquer sans nouveau profil

Deux causes, toutes deux chiffrées dans la table finale de l'audit :

1. **Le format.** Texte json lisible contre opcodes binaires. Sur
   micro-objets purs (tuple de 2 ints ≈ 40 octets de json contre ~10
   d'opcodes), plancher ×2,5-3,3 malgré zéro python et des enveloppes
   écrites au memcpy. Sur charges réelles, l'écart s'efface.
2. **La compression.** bytes ≥ seuil = prix de zstd (2,7 µs les 512
   octets après le cache de contexte, contre un memcpy chez pickle).
   Échange octets ↔ µs assumé ; porter la compression dans l'écrivain
   ne gagnerait que ~0,4 µs par entrée — abandonné sur mesure.

Si une reprise est demandée : ce n'est pas une chasse aux rappels
python (il n'y en a plus), c'est une décision de FORMAT.

## Pièges (à ne pas repayer)

- **Un espion qui surcharge `Encoder.default` MENT** : la garde de
  `_configure` désactive alors le chemin natif des dicts à clés
  non-str, et l'espion compte un rappel que sa propre présence a créé.
  Compter en enveloppant `_cle_json`, hors de la garde.
- **`nohup … &` dans un appel Bash ne survit pas à la fin de l'appel**
  (log resté vide 5 min, rien lancé). Utiliser le mécanisme
  d'arrière-plan de l'outil.
- Depuis la racine, `import serializejson` échoue seul : le dossier
  `rapidjson/` du dépôt masque le module. Faire comme
  `tests/conftest.py` — `import rapidjson.rapidjson as rj` puis
  `sys.modules["rapidjson"] = rj` AVANT tout import.
- pytest et les scripts de tests depuis la RACINE ; le cwd du Bash
  PERSISTE — un build lancé du mauvais dossier échoue en SILENCE
  (« grep -c » rend 0 pour zéro erreur COMME pour zéro build : vérifier
  la ligne « copying »). Payé plusieurs fois cette nuit.
- Ne PAS éditer les sources pendant qu'une consolidation/un build
  d'arrière-plan tourne : binaires mélangés, une PGO a écrasé un build
  de chantier en course.
- Sous charge : cibles au COMPTE D'OPÉRATIONS et A/B interlacés dans
  le MÊME processus ; jamais de ratios absolus.
- `std::thread::hardware_concurrency()` est un APPEL SYSTÈME coûteux
  dans le bac à sable (~1,7 µs) : jamais dans un chemin chaud, le
  passer en `static const`.
- PyLong_FromString exige un tampon TERMINÉ : depuis le tampon de
  parse, copie bornée d'abord (int relu en float sinon — attrapé par
  le test des types de clés).
- matplotlib : parse_math=False sur tout texte porteur de `$`.
- Les scripts d'outillage ne vivent PAS dans /tmp (nettoyeur).

## Addendum nuit du 09 au 10/08 — zéro-copie str (écriture),
## COMMITÉ git 999764a (10/08 matin)

Trois pistes retenues, tout est construit et validé, RIEN n'est commité
(autorisation attendue au matin) :

- **① dumps → str sans copie terminale** : tampon adossé à un str
  ascii compact (strBacking, stealPyStrAscii). PGO/PGO : gros ascii
  −29 %, liste_str −12,6 %, petit ascii −10,4 % ; accents +3 %
  (chemin copie inchangé).
- **④ grands str propres remis zéro-copie au fil d'écriture**
  (fichier) : RawPyStrPropre remet le PRÉFIXE propre (scan SSE2),
  l'appelant échappe la queue ; référence forte rendue par
  libereRefs. PGO/PGO : liste 100×100 Ko −17,8 %, gros 10 Mo −10,3 %,
  perdant −5,4 %, témoin +1,6 % (bruit). Lecture neutre partout.
- **④bis (idée de Baptiste, 22 h 14) : le str part SANS ÊTRE LU** —
  scan ET échappement dans le fil d'écriture (Bloc::Echappe,
  ecritEchappe sur le modèle d'ecritBase64, graphie sjEchappeUn
  identique à Writer::EchappeUn à l'octet près). GARDÉE par
  `index_ == nullptr` : dump vers un chemin indexe PAR DÉFAUT, la
  taille échappée inconnue au dépôt fausserait Tell/depose — les
  populations servies sont `index=None` et les append. PGO/PGO
  (`index=None`, latence/débit) : échappements denses −88/−72 %,
  gros propre −33/−14 %, dispersés −37/−25 %, perdant −25/−13 %,
  témoin ±0,5 % ; population indexée neutre (±5 %, signes mêlés).
  Piste ouverte pour servir l'index (audit §20.7) : positions
  numériques + formatage tardif + deltas d'expansion — refonte
  indexscan, pas cette nuit.
- Fermées : ② seuil parse en place (commentaire à rapidjson.cpp:5159),
  ③ compression écrivain (= décision de FORMAT, arbitrage au matin),
  ⑤ segments dumps (2×outputHighWater couvre déjà).
- Fichiers à commiter (les MIENS seulement) : rapidjson/{fdwritestream.h,
  prettywriter.h, pybytesbuffer.h, pywritestreamwrapper.h,
  rapidjson.cpp, writer.h, writerthread.h, pgo_workload.py} + les .so
  PGO + Notes/AUDIT (§20) + ce fichier. NE PAS toucher : README.rst,
  docs_source/images/*.svg, tests/serialized/*.json (autres instances).

Suite de nuit (23 h → …) — l'INDEX N'ÉTAIT PAS UN VERROU, Baptiste
avait raison (« il suffit de cumuler des deltas ») :
- **Refonte index-par-deltas FAITE** (audit §21.3) : Bloc::posBrut,
  journal (posBrut, expansion) relevé par le fil dans ecritEchappe,
  sj_index_corrige au rangement (cumul + recherche binaire, strict <
  car une borne d'entrée ne tombe jamais dans un str). ④bis DÉGARDÉ :
  garde `index_ == nullptr || !indexeRacine` — les dumps PAR DÉFAUT
  vers un chemin prennent la voie Echappe ; seul l'append indexé
  garde le préfixe (son rangement vit dans un WriterThread(-1) sans
  journal — piste : copier le journal sous verrou à la fermeture).
- Validation : 204 pytest verts, test paramétré neuf dans
  tests/test_indexation.py (égalité stricte index écrit = balayage),
  sonde refcount prouvant la voie. A/B décongestionné (audit §21.4) :
  lat −23 à −89 % sur toute la population indexée, contre chantier
  d'avant ET contre PGO ④bis ; seul débit esc_dense en boucle serrée
  retrait (échappement scalaire chantier ~90 Mo/s) — verdict PGO/PGO.
- pgo_workload.py étendu : bytes différés (ecritBase64), dump indexé
  seuil 16 multi-entrées échappées (sj_index_corrige à chaud).

Suite (00 h 09, question de Baptiste « et append a profité ? ») —
**l'append rejoint la voie Echappe, la porte ④bis DISPARAÎT**
(audit §21.6) : les entrées d'un append sont corrigées à la mort de
CHAQUE écrivain (sj_append_ferme, après termine(), expansions
closes) — un écrivain ultérieur relit son debut du descripteur donc
repart en coordonnées réelles, la correction est exacte par époques,
le poseur WriterThread(-1) reçoit des entrées déjà réelles.
RawPyStrPropre perd `entier` et la voie préfixe (−13 lignes, une
seule voie pour tous les flux fichier). Preuve par le rouge : test
neuf append grands str (2 formes × close, le close=True exerce le
multi-époques) rouge 4/4 sur binaire à correction neutralisée.
PGO/PGO append 1 Mo indexé : propre −94 % (2,4 µs), dense −99,9 %
(1,9 µs contre 1 532), dispersé −98 %, témoin neutre ; population
dump revérifiée sans dilution. 212 tests verts × 4 versions,
corpus PGO étendu aux appends.

Suite (00 h 47, objection de Baptiste « je ne comprends pas ce qui
empêche le writer de choisir l'étiquette ») — **la compression blosc2
rejoint le fil d'écriture, la « décision de format » ③ DISSOUTE**
(audit §22) : BloscDiffere (greffons bytes/bytearray, forme compacte
et non-ascii pour bytes seulement), ecritCompresse dans le fil avec
contexte par fil, étiquette choisie par le fil (b64_blosc2 si
csize < taille, sinon b64), delta (posBrut, émis) au journal comme
Echappe ; hors flux fichier : compression synchrone, mêmes octets.
Index : bloc différé compté zéro → rétention conservative
(blocsVariables) + élagage final (sj_index_elague), preuve par le
rouge dans les deux sens (test_index_et_compression_differee_aux_
bornes_du_seuil). **Bug de déterminisme PRÉEXISTANT corrigé au
passage** : un contexte blosc2 en cache gardait le blocksize de sa
première compression → trames différentes selon l'historique (la
référence se contredisait elle-même dumps vs dumpb sur un document
multi-tailles) ; clé de cache par taille d'entrée (SjCctxKey.nbytes,
4 points d'appel). Validation : identité à l'octet 252 lignes
(mono == par-cas == référence à contexte neuf), append identique,
213 tests × 4 versions PGO, batterie rejouée sur PGO bit à bit.
Mesures PGO/PGO : lat dump −91/−94 % (4 Mo), −30 % (8×100 Ko),
append +8 % et total multi-charges +7-10 % (compression désormais en
série dans le fil au lieu de recouvrir — assumé, le cas nominal ne
wait pas), gros documents neutres. pgo_workload : cas compression
différée ajouté. Fichiers touchés en plus de la liste ci-dessus :
indexscan.h, serializejson.h, plugins/serializejson_builtins.py,
tests/test_indexation.py.

Pièges nouveaux payés cette nuit :
- **Un banc dont la setup fabrique ses documents avec le binaire testé
  mesure l'état du TAS, pas le binaire** : la copie terminale de
  l'ancien dumps libérait un bloc ≥10 Mo, relevant les seuils
  dynamiques glibc — sa disparition (zéro-copie) a fait surgir une
  fausse régression lecture ×2,7 (2 557 défauts de page/itération =
  les objets résultat rendus à l'OS). Documents de banc via json.dumps.
  Optimisation préexistante possible (seuils malloc, réglage global
  processus) → rapport, pas code.
- **Un banc de dump qui réécrit la MÊME cible mesure le writeback, pas
  le binaire** : open("wb") tronquant un fichier aux pages sales rend
  260-400 ms sur VeraCrypt congestionné (1 ms à froid) — fausse
  régression ×90 sur les échappements, et le binaire le plus rapide
  paraît le plus lent (il creuse le retard device). Correctif :
  os.sync() en frontière de cas + fsync de la cible après chaque
  wait_writes. Diagnostic par sonde à thread échantillonneur (dump ne
  tenait pas le GIL) puis chrono de l'open seul. Audit §21.4.
- zsh : `echo ===` échoue (« == not found », expansion =mot) — mettre
  les délimiteurs entre guillemets.
- `for o in $ordres` ne découpe PAS une variable non citée en zsh —
  dérouler les appels run_ref/run_new explicitement.
- build_pgo.sh SE LANCE DEPUIS rapidjson/ (depuis la racine : crée un
  rapidjson.cpp vide à la racine + InvalidVersion) — repayé.
- **dump vers un CHEMIN pose un index sidecar PAR DÉFAUT**
  (indexation.FORME_DEFAUT) : toute voie gardée par `index_ == nullptr`
  est silencieusement inerte sur les dumps par défaut — un premier A/B
  de ④bis n'a mesuré que du bruit. Avant de mesurer, PROUVER la voie
  prise par sonde : `sys.getrefcount(s)` juste après le retour de
  dump() — +1 ssi le str est parti différé (réf forte en vol).
- Le greffon pytest typeguard casse sur 3.14 (ImportError ast.Str) :
  `-p no:typeguard` partout, déjà noté plus haut mais repayé dans la
  boucle de consolidation.

## Addendum 10/08 matin — compresseur d'avance (demande de Baptiste,
## 07 h 41), COMMITÉ git 3cbabfd

La contrepartie du §22 (compression en série dans le fil : +8-10 %
pour qui attend la fin) est résorbée par un thread « compresseur
d'avance » PAR ÉCRIVAIN (writerthread.h seul touché), lancé
paresseusement au premier bloc Compresse : il compresse les blocs
encore en file, EN PLACE dans la deque (pointeurs stables, le fil
n'ôte jamais un bloc EnCours — il l'attend), avance bornée à 2
trames prêtes. États AFaire/EnCours/Pret sous le verrou existant ;
un bloc encore AFaire au front est réclamé et compressé en ligne
par le fil. ecritCompresse scindé compresseBloc/emetCompresse,
même clé de contexte par taille → même trame quel que soit le
thread. Audit §23.

Validé : sonde de voie (11/12 blocs pris d'avance), identité à
l'octet (252 lignes vs 999764a, chantier ET PGO), 213 tests.
Mesures (8 tours entrelacés, cas GROSSIS — voir piège) : débit
total −13/−30/−40 % vs commité sur 16×512 Ko, et −9/−18 % vs le
binaire d'AVANT-nuit (la régression s'inverse) ; append −11 % vs
commité mais +19 % vs avant-nuit (un spawn par maillon — worker
global partagé jugé hors de prix, à rouvrir sur profil réel).

⚠ Piège de banc NOUVEAU, payé deux fois ce matin : un banc qui met
le MÊME objet bytes sous N clés mesure l'écriture de $ref, pas la
compression (un seul bloc compressé, N−1 références). Chaque clé
doit recevoir un objet DISTINCT — le cas « 8×100 Ko » du §22.5
avait déjà ce défaut. Et sous charge 7-8, tout cas < 100 µs est du
bruit : grossir les cas jusqu'à dominer la charge, témoin obligatoire.

## Addendum 10/08 milieu de matinée — numpy différé au fil (audit §24),
## COMMITÉ git 9066da6 (10/08 10 h 24)

Question de Baptiste 09:10 (kodak bloque ∝ niveau) résolue : les
tableaux numpy rejoignent la compression différée du §22. Étiquette
TOUJOURS écrite quand la remise est possible (« b64 » si la trame
perd) → arité figée avant compression ; EtiquetteDiffere (arg séparé,
réf forte sur BloscDiffere étendu à la recette complète) ; décision
par d->issue (sync) ou FIFO issues (fil) ; bloc Etiquette compté
zéro + delta (posBrut, n+2). Remise différée SEULEMENT si to_compress
est le tampon d'origine (fork ou pas de diff0) — diff sans fork reste
synchrone (le repli brut du fil réémettrait une dérivée, faux).

Conséquences de format : compressible identique à l'octet ; repli
brut éligible porte « b64 » là où l'ancien n'écrivait rien → ancien
lecteur refuse (compat descendante seulement, assumé) ; zigzag sans
fork = ValueError (avant : trames fausses silencieuses). Lecteur :
compression == "b64" → None.

Validé : batterie identité 7 tableaux × 2 niveaux × 3 méthodes vs
999764a (seul l'incompressible diffère), 214 tests × 4 versions PGO,
append 2 époques, preuve par le rouge sur le delta d'Etiquette,
A/B kodak : blocage 184-199 ms → 0,6 ms au niveau 9 (indépendant du
niveau). pgo_workload : cas numpy différé ajouté.

Piège NOUVEAU : dump() vers un chemin est ASYNCHRONE — toute lecture
du fichier sans wait_writes() fait la course avec le fil (68 octets
vs 346 mesurés) ; load() synchronise, un aller-retour vert ne prouve
donc PAS que le fichier est complet.

Fichiers du chantier (les MIENS) : rapidjson/{serializejson.h,
writerthread.h, writer.h, prettywriter.h, fdwritestream.h,
pybytesbuffer.h, pywritestreamwrapper.h, rapidjson.cpp,
pgo_workload.py} + .so ×4 + serializejson/plugins/
serializejson_numpy.py + tests/test_indexation.py + audit §24 + ce
fichier. tests/lance_benchmarks.py = tâche SÉPARÉE (2 barres RAM),
en attente de sa propre autorisation.

## Addendum 10/08 fin de matinée — défaut « smart » par CIBLE
## (demande de Baptiste, 10 h 31), COMMITÉ git 9bdf0a5

« smart » sans niveau explicite prend désormais son barreau selon la
CIBLE : barreau 1 en RAM (dumps/dumpb — l'appelant paie la
compression, on prend le premier qui compresse), barreau 6 vers
fichier (dump/append — la compression part au fil d'écriture depuis
le §22/§24, son surcoût ne bloque plus l'appelant, on prend le plus
petit). Mécanique : bareme_smart_defaut_{ram,fichier} (tools.py),
_configure résout les DEUX profils quand le niveau est absent
(_profils_cible, None si niveau fixé), _applique_profil(fichier) en
tête de dump/append/dumps/dumpb ne réécrit les attributs QUE s'ils
changent (la poussée amortie de serialize_parameters reste amortie ;
les instances par défaut par thread de dumps/dumpb module ne
basculent jamais). Niveau explicite ou codec nommé : inchangés.

Piège vérifié au passage : la voie synchrone RAM préfixe la charge
numpy compressée de sa taille décomprimée (« 433120:BQE1… »), la
voie différée fichier non — écart de FORME par méthode PRÉEXISTANT,
les garanties d'identité sont par méthode entre binaires, pas entre
méthodes.

Figures (2ᵉ moitié de la demande) : le profil par défaut occupe DEUX
pages — benchmark_memoire_smart devient la page RAM (3 barres
dumps/dumpb/loads au barreau 1, cadre = poids mémoire) et
benchmark_fichier_smart la page disque seule (2 barres dump coupé
bloquant/fil + load, barreau 6, cadre = octets ÉCRITS index compris,
via octets_disque_*). Les deux bouts du barème (b64, min) gardent
leurs 5 barres à barreau fixe ; le camp disque « sj » mesurait DÉJÀ
les défauts, donc le barreau 6 — aucune mesure nouvelle, seulement
les fabriques. mesure_types_objets/types_seuls intacts.

Validé : 214 pytest verts (3.13, changement pur python, .so
intouchés), smoke des 4 fabriques de figures sur mesures factices,
en-tête du rapport rendue avec les vrais barreaux. Fichiers du
chantier : serializejson/{__init__.py,tools.py},
tests/{test_blosc2.py,lance_benchmarks.py}, ce fichier.
COMMITÉ git 9bdf0a5 (10/08 10 h 48) ; banc complet rejoué dessus,
rapport rapports_benchmarks/rapport_benchmarks_2026-08-10_1108.pdf
avec les deux nouvelles pages (RAM barreau 1 / disque barreau 6).

## Addendum 10/08 midi — lecture d'avance de l'itération (demande de
## Baptiste, 10 h 54), COMMITÉ git aa798b0 (10/08 11 h 23)

Pendant, côté lecture, du fil d'écriture d'append : quand on itère un
json-liste (`Decoder(path)` / `load(path, iterator=True)`), un fil
décode le maillon SUIVANT pendant que l'appelant travaille sur le
courant. Pur python (__init__.py seul), aucun changement d'API :

- **_LectureAvance** (section INTERNES) : fil par itération, UN
  maillon d'avance (sémaphore-jeton rendu par __next__ à la
  livraison), résultats par queue.SimpleQueue ("ok"/"exc"/"fin").
  Le fil ne tient le décodeur que par référence FAIBLE hors
  décodage ; weakref.finalize le réveille si l'itération est
  abandonnée (break) → fin du fil + fermeture du fichier, pas de
  fuite (testé). Re-__iter__ arrête l'ancien fil (join) avant de
  rouvrir.
- **ADAPTATIF** : la voie directe chronomètre ses décodages ; le fil
  ne s'engage que si la moyenne mobile dépasse _SEUIL_LECTURE_AVANCE
  (500 µs). Le PREMIER maillon chauffe les caches et ne compte pas
  (sans ça, son pic engageait le fil à tort : −19 % sur des
  scalaires). Petites listes : aucun fil créé, surcoût = 2
  perf_counter par maillon (~2 % mesuré, bruit).
- **Poussée des paramètres par le fil, par VALEURS et sans
  s'inscrire propriétaire** : la voie brute (_decode sans tp_call)
  ne poussait JAMAIS strict_pickle/setters/properties — l'itération
  lisait ceux du dernier encodeur/décodeur appelé (défaut
  préexistant, corrigé au passage). Ne PAS s'inscrire dans
  _decoder_owner : référence forte du module → une itération
  abandonnée ne mourrait jamais.
- **load(path, iterator=True) perdait le fichier** (Decoder() sans
  file) : corrigé + testé.
- Sémantique préservée à l'identique de la voie directe, y compris
  la limite « maillon en erreur → l'itération s'arrête ensuite »
  (parse avorté = frontière vide au lecteur borné ; vérifié
  identique sans le fil).

Mesures (A/B même binaire, fil contre voie directe) : décodage
entièrement masqué quand l'appelant rend le GIL (12×4 Mo + 10 ms de
sommeil/maillon : 124 ms contre 132, plancher idéal 120) ; travail
numpy réel +3,5-7 % ; cas GIL-bound et petits maillons : neutres
(seuil). Le gain réel dépend du temps SANS GIL de l'appelant
(entrées-sorties, numpy, pool de décompression ≥ 1 Mio — contextes
locaux par fil, vérifié sûr). 220 tests verts × 4 versions.

Fichiers du chantier : serializejson/__init__.py,
tests/test_iterator.py, ce fichier.

## Addendum 10/08 début d'après-midi — page « itération » du banc +
## scanner memchr (demande de Baptiste, 11 h 27), COMMITÉ git 5372044

Demande : une page du rapport PDF comparant la lecture sérielle d'un
pickle et la nôtre, avec un travail simulé (sleep) par maillon, pour
montrer que la désérialisation ne bloque plus quand on traite chaque
donnée chargée.

- **mesure_iteration / figure_iteration / page markdown**
  (tests/lance_benchmarks.py) : 4 camps — plancher (travail seul),
  pickle Unpickler.load() en boucle, serializejson voie directe
  (_SEUIL_LECTURE_AVANCE=inf), lecture d'avance (défaut) — sur 2
  charges à travail RÉALISTE par maillon (40 dicts 10 000 entrées ×
  5 ms ; 16 trames 1920×1080 RVB × 50 ms). La colonne porteuse du
  message est « au-dessus du plancher » = ce que la désérialisation
  coûte VRAIMENT. Chaque maillon est un objet DISTINCT (piège $ref).
  Un travail plus court que le décodage ne peut masquer que sa
  propre durée — les travaux sont calibrés par charge.
- **Scanner _scan_appended : voie rapide memchr** (rapidjson.cpp,
  sj_scan_appended) : l'intérieur d'une chaîne est transparent pour
  la machine à états — saut direct au prochain `\` ou `"` par
  memchr borné. Le scan octet à octet (~190 Mo/s) DOMINAIT le
  décodage du maillon (43 ms de scan sur 15 ms de vrai décodage
  d'une trame 8,3 Mo) : scan ×70, décodage du maillon 67,5 → 15,4
  ms. C'est ce qui fait passer la charge trames de « masquage
  partiel » à « bat pickle » (smoke : +24 ms au-dessus du plancher
  contre +38 pour pickle ; dicts : +27 contre +124).
- **Équivalence du scanner prouvée à trois niveaux** : corpus
  force-brute (9 tampons retors × 6 découpes × tous états d'entrée,
  empreinte sha256 par appel) — les 14 920 lignes divergentes ont
  TOUTES l'état d'entrée in_quotes=1 ∧ in_object=0, INATTEIGNABLE
  (in_quotes=1 n'est posé qu'avec in_object=1, ligne 11007-11008,
  et chaque retour de borne remet les deux à zéro) ; lecture de
  code ; pipeline complet identique (mêmes succès/échecs par taille
  de tranche, deux binaires). Le vieux code posait in_simple sur
  des octets EN CHAÎNE dans cet état synthétique — quirk, pas un
  comportement.

Piège PRÉEXISTANT constaté, non corrigé : chunk_size minuscule (7)
+ guillemets échappés denses (('q"'*30000)+"\\") perd des maillons —
identique sur le binaire commité, à reprendre si un jour un chunk
si petit sert vraiment. Piège sandbox NOUVEAU : le dossier
jobs/<id>/tmp est écrivable par l'outil Write mais PAS depuis Bash
(redirections « lecture seulement ») — les logs bash vont dans le
dépôt ou $TMPDIR. Un chunk_size PLUS GRAND (16 Mo) est PIRE que
64 Ko : ne pas « optimiser » par là.

Fichiers du chantier : tests/lance_benchmarks.py,
rapidjson/rapidjson.cpp, .so ×4 PGO, ce fichier.

## Addendum 10/08 midi et demi — l'itération se sert de l'index
## (demande de Baptiste, 12 h 13), COMMITÉ git 5372044

- **_arme_index (__init__.py)** : si `indexation.lit(chemin)` rend un
  index (sa fraîcheur root == [0, fin] fait déjà foi — un append nu
  le périme ENTIER, armé refusé, scan intégral), les bornes
  « root[i] » partent en deque ; read() cale chaque lecture ordinaire
  juste avant le prochain début indexé, et pile dessus rend le
  maillon EN UNE lecture contiguë (PyReadStreamWrapper prend le bytes
  tel quel) avec shedule_break. Les maillons sous le seuil (4096)
  coulent par le scan entre deux bornes. Garde d'armement restante :
  premier octet == `[` (racine liste).
- **Protocole de la tranche vide RÉPARÉ au passage** (le vrai gain) :
  une tranche vide non-frontière (queue de séparateurs épuisée)
  faisait prendre au parseur la fin du CHUNK pour la fin du FICHIER —
  un dump indenté relu au chunk 7 rendait 1 maillon sur 8, EN
  SILENCE, et le piège « chunk 7 + échappements denses » de
  l'addendum précédent était le même défaut. read() relit désormais
  sur tranche vide, SAUF le vide-frontière d'une valeur simple
  continuée (« null » coupé pile avant sa virgule : le scan ne pose
  pas shedule_break, exprès — garde `etait_simple and not
  self.in_simple`). Enveloppe read() UNIFIÉE : moteur C dans
  _scan_c, boucle python (mode texte) même protocole, fin de liste
  = None des deux côtés ; le test scanner C ≡ python compare les
  moteurs sous la même enveloppe en surchargeant _scan_c seul.
- Mesuré (A/B interlacé même processus, voie directe, charge ~5) :
  la voie index ne rend que +2-3 % (b64 100 Ko-10 Ko, dicts
  d'entiers), −1 % bruit sur 16×4 Mo — le memchr de l'addendum
  précédent a déjà mangé le gros du scan. Sans régression, gratuite
  quand l'index existe ; c'est le correctif de protocole qui paie.
- 224 tests × 4 versions ; 4 tests neufs (test_iterator.py) prouvés
  rouges sur le code commité (index armé + plages consommées, index
  refusé après append nu, chunk 7 indenté/compact, chunk 7 dense).

