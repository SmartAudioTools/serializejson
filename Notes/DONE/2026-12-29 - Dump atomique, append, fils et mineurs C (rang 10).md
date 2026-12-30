# 2026-12-29 - Dump atomique, append, fils et mineurs C (rang 10)

Worker 11. Demande de Baptiste (29/12/2026 15:48) : « traite tous les itmes , meme si on consomme du quotas ».
Brief : `serializejson_essais/equipe/briefs/Worker_11.md` (DAT-11, DAT-15, FIL-4, CRA-10, DOC-4, API-12).

## DAT-11 — dump vers un chemin : l'original n'est plus détruit par une erreur (EN COURS, non commité)

**Défaut reproduit** : `dump(obj, chemin)` ouvrait la cible en `"wb"` (troncature) AVANT de
sérialiser. Une exception de `__getstate__` ou de chiffrement laissait un fichier vide ou partiel.
`tests/test_dump_atomique.py` (20 cas), sans le correctif (3.13) : 7 échecs.
- erreur de sérialisation ×2, grand document, erreur de chiffrement ×2 ;
- FIFO : ESPIPE, l'index sidecar par défaut relisait la FIFO ;
- `/dev/null` : ENODEV, fallocate.
Log : `serializejson_essais/equipe/w11/dat11_rouge.log`. Avec le correctif : 20/20. Suite
complète 3.13 : 677 réussis, 0 échec (testeur ; le .so a été échangé quelques secondes pendant
ce run pour une mesure : la suite est à rejouer au PGO).

**Correctif (piste A validée par le Superviseur)** :
- Écriture dans un voisin `.<nom>.sj-tmp` du même dossier, puis fdatasync et `rename` faits par le
  fil d'écriture C (`WriterThread::remplaceApres`, `synchronise`, `renomme`). Ensuite seulement
  vient la tâche `apres` (index sidecar sur le NOM FINAL).
- Erreur de sérialisation (`abandonne`) ou d'écriture : le fil C jette le voisin, la cible reste
  intacte.
- Voie chiffrée (`_ouvre_chiffre` → `_ecrit_chiffre` → `_pose_voisin`) : même schéma, en Python.
- Dumps vers un même chemin sérialisés par un verrou par `realpath` (`_verrou_chemin`, compteur,
  libéré à vide). Un voisin restant est attendu par `_attend_ecritures()` puis retiré.
- Mode de l'original recopié ; un lien symbolique est suivi (on remplace la cible réelle).
- Append (fd persistant) : écrit en place, sans voisin.

**Choix et écarts à la lettre du brief** :
- FIFO, périphérique : écriture directe ET sans index sidecar. Cela corrige aussi ESPIPE et ENODEV
  (fallocate ignore désormais ENODEV).
- Cible = dossier → `IsADirectoryError` ; fichier `0o444` → `PermissionError`, levées avant toute
  écriture.
- Dossier en lecture seule avec cible inscriptible : écriture EN PLACE comme avant, et non une
  erreur. Refuser casserait un usage qui marchait ; la garantie n'y vaut pas.
- Nom de plus de 255 octets : voisin au nom haché `.sj-<sha1[:20]>.sj-tmp`.
- Voisin à nom FIXE plutôt qu'unique (essai W7 : `.nom.pid.n.sj-tmp`) : un seul reste possible par
  cible, retiré au dump suivant. L'ordre des renames est garanti par le verrou par chemin.

**Limites** :
- Windows (`MoveFileExA`, chemins ANSI) non testé ici.
- Un lien physique est rompu par le rename ; le propriétaire n'est pas recopié.

**Coût mesuré** (`serializejson_essais/equipe/w11/cout_dat11.py`, 3.13, ext4, même chemin
réécrit) :

| Document          | dump + wait_writes avant | après     |
|-------------------|--------------------------|-----------|
| petit             | 209 µs                   | 17,4 ms   |
| 2 000 listes      | 2,8 ms                   | 23 ms     |

En rafale, le retour de dump passe de 103 µs à 17,8 ms : le suivant attend le fsync du précédent.

Second banc (18 h 30, charge 58, témoin = ancienne écriture en place dans la MÊME boucle, ×2) :

| Document     | témoin       | piste 2 (sans fsync) | piste 1 (fdatasync) |
|--------------|--------------|----------------------|---------------------|
| petit        | 1,2 ms       | 1,4-1,5 ms (×1,2)    | 21 ms (×17)         |
| 2 000 listes | 10,7-14,4 ms | 12,7-12,9 ms (≈×1)   | 30-35 ms (×2,5)     |

Le retour de dump en rafale suit les mêmes rapports. Les valeurs absolues ne valent rien sous
cette charge : seuls les rapports comptent.

Avis du Superviseur : piste 3, piste 1 écartée (×17-80 sur tout dump vers un chemin). C'est un
ajout d'API, donc la décision revient à Baptiste. Les trois écarts sont acceptés si le DONE et la
docstring disent que la garantie ne tient pas pour un dossier non inscriptible.

**Décision demandée au Superviseur le 29/12 18 h 25.** Trois options :
1. fdatasync toujours ;
2. rename sans fsync (intact sur erreur ou plantage du processus, pas garanti sur coupure) ;
3. paramètre `durable=False` par défaut, fdatasync si True (recommandé).

**Décision de Baptiste (29/12, 19 h, AskUserQuestion, avis du Superviseur joint) : « Paramètre
durable (Recommandé) ».**
- `Encoder(durable=False)` par défaut : rename seul, l'original reste intact sur erreur ou
  plantage du processus. La docstring ne promet RIEN sur coupure (auto_da_alloc n'est ni
  garanti ni présent hors ext4).
- `durable=True` : fdatasync du voisin avant le rename, côté C (`WriterThread::durable`) comme
  côté Python (voie chiffrée, `_pose_voisin`). La docstring dit le coût et la sérialisation
  des rafales.
- Preuve : strace (3.13) montre `fdatasync` + `rename` avec True, `rename` seul avec False ;
  tests `test_durable` ×4 et `test_durable_chiffre_fsync` ×2 (os.fsync espionné).
- La docstring dit aussi que la garantie ne tient pas pour un dossier non inscriptible
  (écriture en place).

Incident 18 h 31 → 19 h 00 : l'arbre vivant (`__init__.py` neuf + `.so` 313 ancien) cassait les
importateurs en place (« unexpected keyword argument 'replace' »). Remis à 2522d34 à 19 h 01.
Depuis, construction dans une copie (`serializejson_essais/equipe/w11/arbre`, git archive +
liens vers libsodium et c-blosc2), puis bascule .py + .so ×3 d'un seul geste.

Relecture (fiche relecteur) et corrections :
- grave 1, verrou non tenu sur la voie chiffrée : tout le dump chiffré (ouverture, sidecar,
  chiffrement, pose) est maintenant dans `_verrou_chemin(file)` ;
- grave 2, nom de voisin fixe (`.nom.sj-tmp`) : un autre fil ou un autre processus effaçait ou
  renommait le voisin en vol. Nom unique `.nom.<pid>.<n>.sj-tmp` (`itertools.count`), haché
  `.sj-<sha1[:20]>` au-delà de 255 octets ; jeté TOUJOURS en cas d'échec, puisqu'il n'est qu'à
  nous. L'ordre des renames vers une même cible est gardé : si le voisin précédent existe
  encore, on attend les écritures (`_derniers_voisins`). Contrepartie : un processus tué laisse
  son `.sj-tmp` (docstring) ;
- moyen 3, verrou hérité tenu après fork : `os.register_at_fork(after_in_child=…)` réinitialise ;
- moyen 4, échec de fsync avalé : relevé, sauf EINVAL/ENOTSUP (système de fichiers sans sync) ;
  la voie Python utilise `fdatasync` comme le C ;
- faible 5, voisin non jeté si l'échec précède l'écrivain : corrigé (même jet) ;
- non corrigés, rangés en limites : sticky bit (un rename sur la cible d'autrui échoue EPERM),
  Windows non compilable de toute façon (`dlfcn.h`) ; faible 6 (`clear()` compare le nom de
  fp, ResourceWarning avec close=False) préexistant, hors DAT-11.
Tests ajoutés : voisin d'un autre processus intouché, deux dumps chiffrés concurrents vers le
même chemin (fast_release et blocking : cible = le second, aucun voisin restant).

Autorisation de commit (29/12, 20 h 06), en réponse à la question « commiter cette nuit, item
par item, en commits git séparés sans push, ce qui aura été construit ×3, testé ×3, relu et
validé par le Superviseur : DAT-11, DAT-15, CRA-10, DOC-4, API-12 » — Baptiste : « oui ».

## DAT-15 — `Encoder(p); append; del` laissait « [\n\t »

Cause : `serialize_parameters._owner` (et `_decoder_owner`) tenait une référence FORTE vers le dernier encodeur
qui avait poussé les paramètres globaux ; l'encodeur ne mourait donc jamais, et sans `close()` la liste restait
ouverte sur le disque. Correctif :
- `_owner`/`_decoder_owner` deviennent des `weakref.ref` (python : `_ref_de`, `_proprietaire` ; C :
  `sj_params_owner_is`, qui compare la cible du weakref — jamais `id()`, une adresse réutilisée serait un succès
  à tort ; toute autre valeur vaut « pas poussé », une repoussée de trop ne coûte rien).
- `Encoder.__del__` termine un append resté ouvert (crochet fermant, fichier fermé s'il est à l'encodeur, index
  rangé) ; `atexit` fait de même pour les encodeurs encore vivants à la sortie (`_appends_ouverts`, WeakSet).
- Docstrings d'`append` et `close` : appeler `close()` ; la fin automatique est un filet, au mieux, avec un
  ResourceWarning si elle échoue.
Alternative écartée : un `weakref.finalize` par encodeur (un objet de plus par append, et l'ordre à la sortie
ne garantit pas que le fil d'écriture vit encore) ; `__del__` + atexit suffit et ne coûte rien sans append.
- Seconde retenue, trouvée au premier PGO (22 h 40, encodeur toujours vivant après `gc.collect()`) :
  `_update_serialize_parameters` recopie tout `self.__dict__` dans le module, y compris la méthode LIÉE
  `_cle_json` (rappel des clés non-str), qui tient l'encodeur. Elle est retirée du module après la recopie ;
  seul le C la lit, et sur l'encodeur lui-même. Alternative écartée : ne plus ranger `_cle_json` dans
  `self.__dict__` (le C la prend dans le `__dict__` de l'encodeur à chaque dump, `sj_rappel` ; son
  absence y vaut « voie native désactivée » : changement de contrat C, pour rien).
Tests : `tests/test_append_sans_close.py` (8 ; 7 rouges sur 755b524, verts ×3 avec le correctif).

Coût (banc_dat15.sh, 3.13, HEAD/NEUF/HEAD2 interlacés ×5, `w11/banc_dat15.log`) : médianes dump court
HEAD 5 607, HEAD2 5 334, NEUF 6 263 ; encodeurs alternés HEAD 25 244, HEAD2 20 680, NEUF 26 544 (ns). Le témoin
A/A varie de 5 à 20 % (et jusqu'à ×2 d'un tour à l'autre : machine chargée) : aucun écart attribuable n'est
mesurable à ce bruit. Le surcoût attendu est d'un weakref déréférencé par poussée des paramètres.
PGO ×3 (23 h 10) : 698 passés ×3.

## CRA-10 — mineurs du décodeur et de l'écrivain (30/12, 00 h 30)

Base : rapidjson.cpp de DAT-15 corrigé (6825d6e) ; 51 blocs, chaque correction marquée `[CRA-10]` dans le code.
Traités : double DECREF de ReplaceInParent (PyList_SetItem relâche déjà) ; échecs mémoire de Key/Int/Double et de
PyList_Append qui inséraient NULL ou perdaient l'élément en silence (PyErr_NoMemory) ; PyErr_Clear qui avalait
KeyboardInterrupt/SystemExit (seules les Exception valent « pas d'homologue ») ; tp_new nul (type non instanciable :
plantage) ; validator qui acceptait « {}\0poubelle » (Parse s'arrête au premier NUL) ; is_infinite_name au lieu de
is_nan_name dans module_exec ; noms internés testés un à un ; ASSERT_VALID_SIZE sans DECREF ; dumpedClassesSet et
factory defaultdict qui fuyaient ; sj_type_names_cache borné (il tenait les classes en vie) ; clés de classPlans
tenues ; str de plus de 4 Gio refusés (SizeType 32 bits) ; blosc_set_nthreads hors int16 refusé (65537 devenait 1) ;
zigzag_ok remis à faux ; recette « flat » à clé non-str : erreur claire au lieu de SystemError.
Après relecture (Superviseur) : la sonde « recette flat à clé non-str » cherchait `__setstate__` sur TOUTE recette
à état dict (str créé, lookup, AttributeError levée puis effacée : ≈ 0,3-0,5 µs par objet, chemin chaud). Ordre
inversé : la passe de clés d'abord, `__setstate__` (nom interné, PyObject_GetOptionalAttr) seulement si une clé
non-str est trouvée ; Ctrl-C/SystemExit propagés.
Relecteur frais : `nom` emprunté au cache des noms de type (borné par CRA-10, donc vidable par un PyDict_Clear
réentrant pendant classPlanFn ou un write() de flux) est tenu jusqu'à la sortie du bloc (unique_ptr : la macro
CONTAINER_MEMO_OR_REF peut sortir) ; le texte d'une clé non-str convertie passe par sj_utf8_32 (borné à 4 Gio) aux
DEUX sites où il part en (SizeType). Témoins nommés en commentaire (document sain, `"__init__": []`).
NON traité : nbytes = 2^32-1 confondu avec l'échec (2341-2345) — reste au TODO (CRA-10b).
Tests : `tests/test_mineurs_c.py` (16 cas ; le cas > 4 Gio sous SERIALIZEJSON_TESTS_GROS=1). Sur les .so de DAT-15 :
tous rouges hors le témoin « document sain » (10 échecs, et un segfault sur les cas de classe non instanciable), verts après. PGO ×3 : 715 passés ×3
(1 sauté : > 4 Gio). .so ≈ 2,51 Mo.

## FIL-4 — passé à W12 (consigne du Superviseur) ; relevé laissé pour lui

FIL-4, relevé fait pour le plan :
- `serialize_parameters` est un module rempli par `Encoder._update_serialize_parameters`
  (poussée amortie, `_owner`), lu par le C (`sj_params_module`) ;
- il est importé par `tools.py` et les greffons builtins/array/numpy/Qt ;
- `blosc_set_nthreads` écrit `serializejson_blosc2_nthreads_global` (serializejson.h:1446,
  writerthread.h:360).

## DOC-4 et API-12 (partie __init__.py), préparés sur copies (20 h 40)

- DOC-4 : docstring du module réécrite courte (Python ≥ 3.12 d'après `python_requires` et cibuildwheel cp312-cp314,
  fork blosc2, Pyodide, dump asynchrone, index sidecar, réhydratation, age v1, sécurité) ; avertissement `__class__`
  réduit au seul `serializejson.dotdict` (un dict ordinaire est échappé) ; `encryption_key` documenté dans le Decoder
  (vérifié sous 3.13 : clé sur document clair → DecryptionError, mauvaise clé → DecryptionError, sans clé sur
  document chiffré → ValueError) ; `s:` → `json:` dans `Decoder.loads` ; chaîne nue morte après la docstring
  d'Encoder retirée.
- API-12 : repli de `_dict_from_instance` passe par `Encoder._cle_json(self, key)` (par la classe : l'instance porte
  `_cle_json = None` quand l'écriture native est désactivée) ; sorties identiques sur clés tuple, frozenset, float,
  None, bool, bytes, int, avec défaut, sort_keys, strict_pickle. `__version__ = "0+unknown"` sans métadonnées.
  ÉCARTÉ : factoriser `default`/`_default_one_line` (commun = quelques lignes, un appel de plus sur le chemin chaud).
- Relevés hors item (non corrigés, au TODO : DAT-16, DOC-6, API-13) : `dotdict({"__class__": "set"})` se relit en `set()` ; README annonce
  encore 3.10-3.14 et l'interdit `__class__` ; `_cle_json` resté None après sort_keys remis à False (vitesse seule) ;
  `Reference` hors document : TypeError dans `_default_one_line` au lieu du ValueError de `default`.
- API-12 commité seul (30/12, 01 h 40), patch rejoué sur le commit DOC-4 : suite complète 715 ×3 ; sonde clés tuple/frozenset/float/None/bool/bytes/int identique avec ou sans sort_keys (3.12, 3.14).
- DOC-4 commité seul (30/12, 01 h 30) après bascule de la copie : suite complète ×3 (3.12, 3.13, 3.14) ; à la relecture, `numpy_array_use_numpyB64` (paramètre vivant, décrit seulement dans le bloc mort retiré) documenté dans Args d'Encoder, vérifié par sonde (True : numpyB64 compressé ; False : numpy.ndarray + bytearray, 533 457 octets pour 400 000).

## DAT-11, seconde relecture (Superviseur relevé + relecteur frais, 21 h) : corrections

- `/dev/...` et chemin finissant par le séparateur → écrits en place, sans index (`/dev/fd/N` d'un tube : realpath
  rend `/proc/PID/fd/pipe:[N]` où rien ne se crée ; un stdout redirigé aurait vu son inode remplacé ; « a.json/ » :
  realpath avalait le « / »). Cible absente et création du voisin en échec (tout OSError sauf FileExistsError) →
  écriture en place, l'erreur naturelle remonte.
- Disque plein : `fp.close()` revidait le tampon et relevait ENOSPC, sautant `_jette_voisin` → fermeture sous
  `try/except OSError` dans `_dump_dans` et `_ecrit_chiffre`. Voie sans descripteur : `_pose_voisin` entré dans le try.
- `clear()` après `dump(close=False)` : le fp porte le nom du voisin → marqueur `_fp_a_nous` (posé par dump, append,
  clear) au lieu de la comparaison de nom (régression API-4 évitée).
- Propriétaire recopié (`os.chown`) quand l'uid de la cible diffère ; `_derniers_voisins` purgé au-delà de 256
  entrées (seuls les voisins encore sur le disque restent).
- writerthread.h : `NOMINMAX` avant `<windows.h>` (inerte sous Linux).
- **Défaut PRÉEXISTANT trouvé par le test du tube** (HEAD aussi) : `reservePlace` interrogeait `fstatvfs` sur un
  tube ; le pipefs annonce `f_bavail = 0` → faux ENOSPC sur tout dump vers `/dev/fd/N` ou `/dev/stdout` en tube
  (les octets partaient quand même). Corrigé : `fstat` d'abord, ni contrôle ni réservation hors fichier ordinaire.
  Ce changement C impose le PGO ×3 refait (21 h 20).
- Docstrings : `durable` dit qu'un dump vers un chemin dont le précédent est en vol l'attend quel que soit durable ;
  docstring du test (nom `.<nom>.<pid>.<n>.sj-tmp`, fdatasync si durable).
- Tests ajoutés : tube `/dev/fd/N`, chemin finissant par « / », disque plein (voisin jeté), clear après
  dump(close=False). `test_deux_dumps_en_vol` : le sidecar du DERNIER dump existe sous le nom final — avec un dernier
  document assez gros pour être indexé (un document sous le seuil n'a pas d'index, HEAD compris : le sidecar
  périmé est retiré, c'est le comportement voulu ; l'assertion proposée sur `{"dernier": True}` était fausse).
- **Second défaut PRÉEXISTANT, trouvé par le PGO 3.12** (`test_deux_dumps_en_vol[4]`, intermittent) : le sidecar
  se range par un fil à part dans un temporaire `<sidecar>.tmp<pid>` — commun à deux rangements du même processus.
  Deux dumps vers un même chemin en vol : l'un renomme le temporaire de l'autre, l'autre échoue ENOENT
  (remonté par `wait_writes`, HEAD compris : reproduit par une boucle de 300 couples de dumps). Corrigé dans
  `indexscan.h` : pid + compteur atomique dans le nom. `test_deux_dumps_en_vol` ne vérifie plus le sidecar : après `wait_writes()`, 6 couples sur 300 ont l'index d'un autre dump (dont 2 sans index) — rangements non ordonnés, au TODO en DAT-18, hors de ce commit (Superviseur).
  PGO ×3 refait (21 h 55).

### DAT-15 — corrections après relecture (Superviseur + relecteur, 23 h 20)

1. **fp fourni puis fermé par l'appelant** avant la fin de l'append : l'écrivain C gardait le descripteur brut et
   écrivait « 1\n] » dans le fichier qui l'avait repris. Désormais `_termine_append` voit `fp.closed` (fp non ouvert
   par l'encodeur), jette le tampon SANS écrire (méthode C neuve `_append_jette` : le destructeur de FdWriteStream ne
   vide pas, l'écrivain est joint), oublie l'index et avertit (ResourceWarning). Alternative écartée : écrire quand
   même par le chemin (fp n'en a pas forcément).
2. **close() en échec** : l'écrivain détruit, `_append_a_ranger` restait vrai et `__del__` rangeait l'index dans le
   document tronqué. `_append_desarme()` (drapeau, fd, index oublié) avant de relever, dans close() comme dans
   `_termine_append`.
3. Commentaire de `_LectureAvance` (propriétaire « référence FORTE ») récrit : les propriétaires sont effacés.
4. `_appends_ouverts.discard` dans le try de `_termine_append` (module démonté à la sortie).
Tests : `test_fp_ferme_par_l_appelant_n_ecrit_nulle_part` (rouge avant : « HELLO1\n] »),
`test_close_en_echec_ne_range_pas_d_index` (rouge avant : index présent ; index_threshold=1 nécessaire, sous le
seuil il n'y a pas d'index ; descripteur rendu inutilisable par dup2 de /dev/null, jamais par os.close : le numéro libéré était repris par un autre fichier puis refermé par fp, retenu par la trace de pytest.raises — EBADF dans test_blosc2 à la 1re passe PGO). Hors périmètre noté : DAT-19 (fork + exit avec un append ouvert, HEAD aussi).

## Clôture W11 (30/12, 01 h 50)

Commits : 755b524 (DAT-11), 6825d6e (DAT-15), 07c9e18 (CRA-10), c35da07 (DOC-4), dd9aaee (API-12), puis ce
commit documentaire : `tests/test_fils_parametres.py` (FIL-4, xfail strict : deux fils rouge, imbriqué vert ×3 ;
1 passé 1 xfail sous 3.12, 3.13, 3.14), constat FIL-4 au TODO Fils (passé à W12), doubles marqueurs
« [FAIT][A FAIRE] » du TODO Propreté nettoyés, shas posés sur DOC-4 et API-12. Restent ouverts : CRA-10b,
DAT-16, DAT-18 à DAT-20, API-13, DOC-6, FIL-4.
