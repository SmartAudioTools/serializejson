# 2026-12-30 — Paramètres d'encodeur par fil (FIL-4, rang 11) — W12

## Demande

- Baptiste, 29/12/2026 19:17 : « traite le maximum d'items sans limite de quotas ».
- Baptiste, 29/12/2026 20:06 : « oui » aux commits de nuit item par item, sans push, de ce qui est
  construit ×3, testé ×3, relu et validé par le Superviseur.
- Item : `Notes/TODO/TODO - Fils et robustesse.txt` [FIL-4] — `serialize_parameters` et
  `blosc_set_nthreads` globaux, partagés entre fils.

## Cause du vert « imbriqué » sur HEAD (creusée en premier)

`test_dump_imbrique_garde_ses_parametres` écrivait `[DONNEE, Imbrique(B), DONNEE]` : le MÊME tableau
deux fois. Le second s'écrit `{"$ref": "root[0]"}` sans rappeler le greffon numpy ; la lecture
fautive de `serialize_parameters` n'avait donc jamais lieu. Sonde
(`serializejson_essais/equipe/w12/sonde_imbrique.py`, 3.13) : avec un second tableau DISTINCT
(`DONNEE.copy()`), HEAD écrit `numpyB64` (paramètres de B) là où A demande une liste lisible —
le défaut imbriqué existait bien. Les lecteurs lisaient le module à chaque appel du greffon ; il n'y
avait aucun cache. Test corrigé : un tableau distinct par place (`_distincts`), dans les deux tests.

## Ce qui est fait (voie A, en C)

- Chaque Encoder/Decoder bâtit UNE fois un dict `_params_pousses` : tout son `__dict__` sauf les
  attributs volatils, plus `plugins_parameters` et les valeurs résolues (threads, seuils). Le dict
  est effacé par `__setattr__`, hors attributs volatils.
- Le tp_call C pose ce dict dans un `thread_local sj_params_courants` le temps de l'appel. La RAII
  `SjParamsFil` est déclarée avant le `try` des enveloppes `encoder_call`/`decoder_call` et rend,
  à la sortie, les paramètres de l'appel englobant (imbrication, réentrance).
- Le module `serialize_parameters` reçoit pour `__class__` un type tas
  `serializejson.ParametresParFil` (sous-classe de ModuleType). Son `tp_getattro` lit d'abord le dict
  du fil, puis le module (défauts). Les greffons, `tools.py` et les greffons tiers ne changent pas.
- `blosc_set_nthreads` suit le même traitement : `serializejson_blosc2_nthreads_global` (la seule
  valeur que lit la compression, toujours dans le fil appelant ; le fil d'écriture la reçoit capturée
  dans `Bloc::nthreads`) devient `thread_local`. Il est posé à chaque appel d'encodeur depuis
  `bytes_compression_threads`. `blosc2_set_nthreads` (global de la bibliothèque) reste appelé
  mais n'est plus lu : toute la compression passe par l'API à contextes.
- L'itération (`_decode_maillon`, voie brute sans tp_call) pose et restaure ses paramètres par
  `rapidjson._params_pose`. Le bloc qui poussait les paramètres par valeurs dans `_LectureAvance`
  est retiré.
- `_owner`, `_decoder_owner`, `_ref_de`, `_proprietaire` et `sj_params_owner_is` sont supprimés.

## Réponses aux quatre points du Superviseur (30/12 02 h 10)

1. **nthreads dans le fil d'écriture.** `serializejson_blosc2_nthreads_global` n'est lu qu'à trois
   endroits, tous dans le fil APPELANT, sous GIL :
   - `serializejson.h` `sj_differe_compresse_sync` (« EXIGE le GIL », appelée par `writer.h` 482/531) ;
   - `serializejson.h` ~1730 (compression appelée depuis Python) ;
   - `writerthread.h` 368 `pousseCompresse`, qui CAPTURE la valeur dans `Bloc::nthreads` au moment
     où l'appelant confie la trame.

   Le fil d'écriture et le compresseur d'avance n'utilisent que `bloc.nthreads` (writerthread.h 893)
   et ne lisent jamais la variable. Pas de test d'octets : le fork blosc2 rend des octets identiques
   quel que soit nthreads, un tel test passerait donc aussi avec un mauvais nthreads. La preuve est
   la capture par trame, lue dans le code.

   Effet de bord : `rapidjson.blosc_set_nthreads(n)` appelé par l'utilisateur ne vaut plus que pour
   son fil, et il est écrasé à l'appel suivant par `bytes_compression_threads` de l'encodeur.
   L'encodeur fait foi ; avant, la valeur survivait jusqu'à la poussée suivante.
2. **Durée de vie du dict posé.** C'est le dict `_params_pousses` DE L'INSTANCE, posé par
   référence et non copié. Il référence les valeurs de son `__dict__` (`file`, `encryption_key`,
   `_append_*`, réglages, `plugins_parameters`), sans les attributs volatils (`_root`,
   `dumped_classes`, `_already_serialized*`) et sans `_cle_json` (méthode liée, qui ferait un cycle).
   - Il ne fait vivre rien de plus que l'encodeur lui-même.
   - Le pointeur du fil est rendu (decref) à la sortie de l'appel le plus extérieur, par la RAII.
   - Hors appel, rien n'est posé (`_params_pose(None)` rend None, testé).
   - DAT-15 reste vert (`test_append_sans_close.py`).
   - Test `test_le_dict_pose_ne_retient_rien_apres_l_appel` (weakref du gros tableau).

   Relevé en passant, PRÉEXISTANT : l'encodeur garde son dernier objet écrit dans `_root` (aussi
   sur 904de4c) → TODO Fils [FIL-4b].
3. **Écriture par un tiers.** `tp_setattro` du module :
   - pendant un appel (dict posé pour ce fil), l'écriture va dans CE dict : le fil relit sa
     valeur, le module et les autres fils ne la voient pas, et elle vaut pour l'encodeur en cours
     jusqu'à son prochain setattr ;
   - hors appel, elle va dans le module (défaut commun) ;
   - les noms `__x` vont toujours au module ;
   - `del` retire du dict du fil, sinon du module.

   Test `test_ecriture_tierce_dans_le_module`, avec et sans dict posé, et lecture depuis un autre fil.
   SmartFramework `serializePython`/`serializeTiny` écrivent hors de tout appel serializejson : leurs
   écritures vont donc au module, comme avant.
4. **Décodeur.** Même voie : `decoder_call` pose son `_params_pousses` (`strict_pickle`, `setters`,
   `properties`), et `_decode_maillon` fait de même pour l'itération. Test
   `test_deux_decodeurs_deux_fils` (même gabarit que `test_deux_fils`, classe sonde qui lit
   `strict_pickle` en se construisant) : rouge sur 904de4c (358 décodages croisés sur 600), vert
   avec FIL-4.

wasm : `thread_local` servait déjà dans du code compilé en wasm (`sj_pile_limite` de
rapidjson.cpp, `document.h`) ; rien ne suppose de fil d'écriture. Construction wasm NON relancée
(emsdk absent de ce compte).

## Relecture (sous-agent relecteur, 30/12 02 h 15) : deux défauts, corrigés

1. Un Encoder partagé par plusieurs fils levait `RuntimeError: dictionary changed size during
   iteration`. La compréhension parcourait `self.__dict__` pendant qu'un autre fil y ajoutait une
   clé. Le correctif fait `self.__dict__.copy()` (une opération C), puis retire les noms non
   poussés. Test `test_un_encodeur_partage_par_quatre_fils` : ROUGE avec la compréhension
   (37 erreurs), vert avec la copie.
2. `bytes_compression_threads` entier mais pas `int` exact (`numpy.int64`, IntEnum, True) n'était
   honoré qu'au premier appel, parce que le C ne relit qu'un `PyLong` exact. Le correctif pousse
   `int(resolved)`. Test `test_threads_entier_non_int_pousse_un_int`.

`sj_params_setattro`, getattro, RAII, `params_pose_fn` et les chemins d'erreur ont été relus sans
défaut : un nom absent passe au getattro/setattro du module, sans KeyError masqué.

## Changements de sémantique (assumés)

- Hors appel, le module rend ses défauts, et non plus les valeurs du dernier encodeur appelé.
- Une écriture `serialize_parameters.x = y` faite PENDANT un appel n'est pas vue par les lectures
  de ce fil, car le dict du fil passe devant. Hors appel, elle reste un défaut global.
  (SmartFramework `serializePython`/`serializeTiny` écrivent le module hors de tout appel
  serializejson, puis le relisent dans leur propre code : ils voient leurs valeurs.)
- Passer d'un encodeur à l'autre ne repousse plus rien. `test_garde_amortie_des_parametres` est
  ajusté : `[a]`, `[a, b]`, `[a, b]`, puis `[a, b, a]` après un setattr.
- Une mutation EN PLACE de `plugins_parameters`, ou un greffon remplacé après le premier dump,
  n'est vue qu'après un setattr. Avant, une intervention d'un autre encodeur suffisait à les
  repousser.

## Mesures (PGO 3.13 ×3 construits, 30/12 02 h 07, charge 18-20)

`serializejson_essais/equipe/w12/banc_fil4.py` : 9 tours interlacés de sous-processus A (base
904de4c), B (FIL-4) et A' (A relancé, témoin A/A). Meilleur de 7 × 20 000 par processus, médiane
des tours.

| cas | A ns | B ns | A' ns | B/A | A'/A |
|---|---|---|---|---|---|
| dump_minuscule `[1]` | 1948,5 | 2016,6 | 2009,5 | +3,5 % | +3,1 % |
| deux encodeurs alternés | 12504,7 | 4219,9 | 12639,2 | −66,3 % | +1,1 % |
| numpy par greffon (b64) | 16126,5 | 16182,2 | 16418,4 | +0,3 % | +1,8 % |
| lecture du module hors appel | 37,5 | 58,0 | 38,7 | +54,9 % | +3,3 % |

Le dump minuscule reste dans le bruit du témoin : pas de régression mesurable.

`banc_lecteurs.py` (même processus, lecture d'un attribut) :

| voie | ns/lecture |
|---|---|
| module ordinaire | 28,3 |
| module ordinaire bis (A/A) | 29,8 |
| voie A (getattro C, dict posé) | 44,6 |
| voie B (threading.local + dict) | 101,3 |

## Voie écartée : B (lecteurs réécrits vers l'encodeur courant du fil)

- Elle est 2,3 fois plus chère par lecture que la voie A.
- Elle change l'API des greffons tiers : les `plugins_parameters` sont documentés comme lus via
  `serialize_parameters`, et SmartFramework l'écrit et le lit directement.
- Elle exigerait de réécrire tous les lecteurs, sans couvrir ceux des tiers.

## Tests

`tests/test_fils_parametres.py` :
- un tableau distinct par place (`_distincts`) ;
- `xfail` de `test_deux_fils` retiré ;
- nouveau `test_parametres_hors_appel_et_nthreads_restaures`.

Les trois tests sont ROUGES sur 904de4c (copiés dans `w12/base`, 3.13 : 3 échecs) et verts avec
le correctif. La suite complète 3.13 du prototype : 718 réussis, 0 échec.

Les tests neufs (écriture tierce, rétention, deux décodeurs, quatre fils, threads non int) sont
décrits plus haut. Suites complètes, PGO ×3 sur les sources finales (md5 stables pendant la
construction, `.so` ≈ 2,52 Mo), 30/12 02 h 30 : **723 réussis, 0 échec, 1 skip** en 3.12.13,
3.13.14 et 3.14.6. `test_fils_parametres.py` vert 5 fois sur 5 sur chaque interpréteur. Goldens
restaurés.

Les mesures datent d'avant l'ajout de `tp_setattro` et de la copie du `__dict__`. Le premier ne
touche que l'écriture du module, la seconde que la poussée (rare) : le chemin mesuré ne change pas.

## Retouches du Superviseur (30/12 02 h 39, Python seul, .so inchangés)

- `int(resolved)` seulement pour un `numbers.Integral` : None ou une chaîne inconnue sans libblosc2
  restent tolérés comme avant (le C les ignore).
- Docstring de `tests/test_append_iter.py` réécrite (plus de `_owner`).
- Reste un commentaire `_owner` dans `rapidjson.cpp` (vers l. 10001), à corriger au prochain
  commit C (pas de reconstruction PGO pour un commentaire).

## Niveau de preuve

- Défaut reproduit par des tests rouges sur 904de4c (deux fils, imbriqué avec tableaux distincts,
  deux décodeurs : 358 croisements), verts avec le correctif.
- Absence de régression du dump minuscule : A/B interlacé avec témoin A/A, écart dans le bruit
  (+3,5 % contre +3,1 % pour le témoin), sous charge 19.
- Fil d'écriture : prouvé par lecture du code (capture dans `Bloc::nthreads`), pas par un test
  d'octets, qui ne pourrait rien distinguer.
- wasm : non reconstruit.
