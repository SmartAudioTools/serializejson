# Historique — chiffrement authentifié age v1 (19/09 → 26/09/2026)

Récits copiés TELS QUELS du CLAUDE.md du dépôt le 29/12/2026 (consolidation DOC-5, W6),
lignes de l'ancien fichier indiquées. Ce qui y est devenu faux est signalé dans la section
« Périmés » de CLAUDE.md ; le texte ci-dessous n'est PAS corrigé (c'est un récit daté).

<!-- ancien CLAUDE.md, lignes 1018-1069 -->

## Addendum nuit du 19 au 20/09/2026 — chiffrement authentifié optionnel,
## format age v1 (ordre de Baptiste 20 h 59 « code les tests, implémente,
## puis optimise »), plan ~/.claude/plans/hazy-dazzling-creek.md

Bibliothèque GÉNÉRALISTE : aucun nom, test ni exemple n'évoque l'usage qui a
motivé la demande (consigne explicite de Baptiste).

- **API : un seul argument `encryption_key=None`** (str = mot de passe) sur
  dump/dumps/dumpb/load/loads/Encoder/Decoder. dumpb → binaire age, dumps →
  armure ASCII age (str), load/loads reconnaissent les deux. Second argument
  `encryption_in_base64=None` (Encoder seul, pas le Decoder qui détecte) :
  None suit la sortie (texte → armure), True force l'armure (octets, chemin),
  False force le binaire et lève ValueError vers un texte. append,
  iterator, path= et un index demandé + clé → ValueError ; dump chiffré vers
  un chemin n'écrit AUCUN index et supprime un sidecar périmé (il décrirait
  la structure). Chiffré lu sans clé → ValueError « pass its password as
  encryption_key » (détecté APRÈS l'échec du parse : chemin nominal gratuit) ;
  clé sur un clair → DecryptionError. `DecryptionError(ValueError)` exportée.
  Extra `serializejson[crypto]` = cryptography>=47 (import paresseux).
- **serializejson/_encryption.py** : spec age v1, stanza scrypt seule ;
  analyse STRICTE (une stanza, base64 canonique, logN décimal ≤ 22 vérifié
  AVANT tout scrypt), segments 64 Kio ChaCha20-Poly1305, dernier segment vide
  refusé sauf s'il est seul. Écriture logN 18 (défaut de l'outil age, ~1 s).
- **Branchement à coût nul sans clé** : un Encoder/Decoder à clé est une
  instance d'une SOUS-CLASSE créée à la volée (_classe_chiffrante, même nom,
  isinstance préservé, sous-classes utilisateur comprises) ; les classes
  sans clé ne voient pas un test de plus. `encoder(obj)` direct chiffre aussi.
- **Cache d'écriture = EN-TÊTE ENTIER + file key**, par (mot de passe,
  logN) — PAS le sel seul avec une file key neuve : la stanza emballe sous
  nonce NUL imposé, deux file keys sous la même clé scrypt réutiliseraient
  (clé, nonce) de ChaCha20-Poly1305. La charge reste unique par document
  (nonce aléatoire 128 bits → clé de flux). Révèle seulement que deux
  documents du même processus ont le même mot de passe. Un document LU au
  logN d'écriture amorce ce cache : relire puis réécrire = un seul scrypt.
- **Optimisation** : decrypt_into dans un bytearray remis tel quel au
  parseur (−10 à −19 %, 1 à 25 Mo). encrypt_into ÉCARTÉ côté écriture : il
  faudrait recopier en bytes (type public de dumpb), la copie mange le gain.
  Threads sur les segments ÉCARTÉS : plus lents à toute taille (0,4-1,6 Go/s
  contre ~2,2 séquentiel, segments de 64 Kio trop petits pour le coût par
  appel). v2 C++ (segments au fil d'écriture, recouvrement du parse) NON
  tentée : les .so de travail ont été rebâtis HORS PGO par l'installation
  éditable (voir ci-dessous) — à reprendre sur arbre propre, format inchangé.
  → FAITE plus tard dans la nuit, SANS dépendance de construction (libcrypto
  chargée par dlopen) : voir l'addendum « charge utile en C » plus bas.
- **Preuves** : 11 vecteurs officiels C2SP/CCTV versionnés dans
  tests/age_testdata, sha git vérifiés par le test (seule preuve
  d'interopérabilité : ni réseau ni binaire age ici — PAS de test croisé
  avec l'outil age) ; 40 tests tests/test_encryption.py, rouge prouvé sur
  deux variantes (MAC d'en-tête non vérifié ; étiquettes de charge
  ignorées) et sur le refus du dernier segment vide. Suite complète 308
  verts × 3.12/3.13/3.14.


<!-- ancien CLAUDE.md, lignes 1103-1163 -->

## Addendum nuit du 19 au 20/09/2026 — chiffrement : dump asynchrone,
## charge utile en C, coûts fixes (suite de l'ordre « optimise » ; Baptiste
## 21 h 5x : « je ne t'ai jamais dit de ne pas ajouter de dépendances »)

- **dump chiffré vers un chemin ASYNCHRONE** (git eff4e36) : ouverture du
  fichier et suppression du sidecar périmé SYNCHRONES dans dump (erreur
  d'ouverture levée par dump ; l'index ne survit jamais) ; chiffrement +
  écriture sur un ThreadPoolExecutor(1). `_attend_ecritures()` remplace
  rapidjson.wait_writes partout (attend aussi les dumps chiffrés en vol) ;
  un dump/load vers un même chemin attend d'abord celui en vol.
  `disk_write_mode="blocking"` reste synchrone. Latence dicts 24,6 → 18,7
  ms, 1M str 29,9 → 11,1 ms.
- **Charge utile age en C** (rapidjson/sjcrypto.h, `load_crypto_library` /
  `_age_payload`) : libcrypto (OpenSSL ≥ 1.1) chargée par dlopen comme
  libblosc2 — ni en-tête ni lien, AUCUNE dépendance du binaire ni des
  roues ; absente → voie python inchangée. EVP ChaCha20-Poly1305 par
  segment, segments en tranches contiguës sur ≤ 8 fils (≥ 8 segments par
  fil), GIL rendu, chiffré = préfixe + segments en UNE allocation, clair
  rendu en bytearray. Identité à l'octet C ≡ python prouvée par test
  (urandom figé, tailles 0 / 1 / 64 Ki / 64 Ki+1 / 20×64 Ki+3) ; toute la
  suite test_encryption tourne sur les DEUX voies (fixture `voie`).
  Mesures (3.13, hors PGO) : 64 Mo 64,7 → 10,3 ms ; surcoût contre clair
  100k dicts dumpb/loads +10/+9 % → +4/±0 %, 1M str +98/+25 % → +15/+6 %.
  Revérifié sur PGO (3.13, charge variable) : 1M str dumpb +146 % → +18 %,
  loads +31 → +9 % ; dicts +3/+12 → −6/+5 % (bruit).
  Un dernier segment chiffré plus court qu'une étiquette → None (échec
  d'authentification), sans sous-débordement de taille.
- **Coûts fixes** : HKDF/HMAC par `hmac.digest` de la stdlib au lieu des
  objets `cryptography` (hkdf 3,4 → 1,9 µs, mac 5,6 → 2,8) ; instances
  chiffrantes par défaut par thread (`_EtatParDefaut.chiffres`, clé comme
  seul argument) pour dumps/dumpb/loads. Petit document (~7 Ko) : dumpb
  42,2 → 20,8 µs (clair 12,8), loads 65,1 → 47,5 µs (clair 28,5).
  Puis cache des en-têtes OUVERTS (mot de passe, en-tête exact MAC compris)
  → file key, alimenté aussi à l'écriture : relire un en-tête déjà
  authentifié saute analyse/unwrap/MAC (_ouvre_entete 8,7 → 0,3 µs) ;
  loads chiffré ≈ 30 µs contre 20,7 en clair (même run, machine plus calme).
  Test rouge sans le cache. Reste au-dessus du clair : HKDF de la clé de
  flux (~2 µs, nonce propre au document) + ChaCha lui-même — incompressible.
- Résistance quantique (question de Baptiste) : tout est symétrique
  (scrypt + ChaCha20-Poly1305 256 bits), Grover ramène à ~128 bits, Shor
  sans objet faute de clé publique ; le maillon faible est le mot de passe.
  Extension usuelle des fichiers age : `.age` (`x.json.age`) ; serializejson
  détecte par l'en-tête, l'extension est libre.
- pgo_workload.py n'exerce PAS le chiffrement : le travail est dans
  OpenSSL, la glue C n'y gagnerait rien.
- **Gros documents (question de Baptiste « comment encore optimiser sur les
  gros fichiers ? »)** : profil d'abord (25 Mo de 1M str, 3.13). Le surcoût
  restant EST le chiffrement : dumpb +2,7 ms ≈ `_age_payload` 3,3 ms, loads
  +2,3 ms ≈ 3,0 ms. Allocations et copies sont gratuites : 9 défauts de page
  par appel, l'allocateur recycle. D'où les pistes ÉCARTÉES sur mesure :
  déchiffrement sur place (readinto), chiffrement sur place dans le tampon de
  dumpb. Et le recouvrement déchiffrement/parse : 3 ms au mieux sur 42.
  Seul levier retenu, `sjcrypto.h` : les fils ne sont plus plafonnés à 8
  mais au nombre de cœurs (12700H : 6 P + 8 E). Un seul fil jusqu'à 1 Mio
  (lancer un fil coûte plus de 100 µs dans le bac à sable). A/B même
  processus contre le .so commité, avec A/A témoin : charge utile −27 à
  −50 % dès 8 Mo (25 Mo 3,3 → 1,7 ms), 1 Mo −16/−28 %, 512 Ko neutre ;
  dumpb/loads de bout en bout dans le bruit (le chiffrement n'y pèse plus
  que ~3 ms sur 20-40). Pool de fils persistant NON fait : il ne servirait
  qu'autour de 1-2 Mo, contre un risque réel (fils perdus après fork).


<!-- ancien CLAUDE.md, lignes 1303-1315 -->

### Chiffrement sans cryptography : libsodium (nuit du 25 au 26/09/2026)

Le lecteur web ne télécharge plus rien d'un tiers : `cryptography` (jsdelivr) remplacé par libsodium 1.0.22-RELEASE,
clone épinglé non versionné dans `libsodium/` (commit vérifié par `construit_wasm.sh`, comme c-blosc2). Trois
primitives seulement, dans `sjcrypto.h` : scrypt, AEAD ChaCha20-Poly1305 IETF chiffrement/déchiffrement.
  - wasm : liée STATIQUEMENT dans le module rapidjson (`-DSJ_SODIUM_STATIQUE`, ~15 Kio gardés). `sodium_init` n'est
    JAMAIS appelé : son randombytes passe par EM_ASM, absent d'un side module ; ces trois fonctions n'en ont pas besoin.
  - natif : `load_sodium_library` (dlopen de libsodium.so.26/.23/.so), comme `load_crypto_library` pour libcrypto.
  - `_encryption._crypto()` : cryptography d'abord s'il est là, sinon trois classes-façades sur sodium ; la voie C
    `_age_payload` retombe aussi sur sodium sans libcrypto. `encrypt` tire son sel et son nonce de `os.urandom`.
Preuves : parité octet pour octet sodium/cryptography en natif ; 21 .qcm identiques sous Node+Pyodide ; lecteur web
sous Firefox sans interface, sans réseau : .qcm ouvert (~580 ms, scrypt logN 18 → tas wasm 294 Mio, qui ne rétrécit
pas), copie chiffrée enregistrée, rendue, reprise.
