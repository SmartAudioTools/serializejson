# 2026-12-30 — DAT-21 — W13

Trouvé à la relecture d'API-17 (W13), exécuté, préexistant.

## Défaut

`e.append([d, d], p)`, puis `e.append([d, Boum()], p)` dont le `__reduce__` lève : le début du maillon restait dans le tampon ou était déjà écrit. Les appends suivants et `close()` réussissaient, et le document était illisible (`[ …, [ ,[ …`).

## Correction (Python seul, le C n'a pas changé)

- À toute exception sortie d'un maillon, `Encoder._append_repare` vide et ferme l'écrivain, coupe le fichier à la fin du dernier maillon entier et referme la liste. L'exception d'origine est relancée. L'append suivant rouvre le fichier comme une liste déjà remplie.
- La fin du dernier maillon est connue à l'ouverture. Dans une série, `_bornes_maillons` (déjà utilisé pour recompter un rang) la retrouve en relisant le fichier : le coût n'est payé qu'après une exception.
- Écarté : relever la position à chaque maillon (il faut vider et joindre le fil d'écriture, donc perdre l'écriture différée) ; annuler le maillon dans le C (les octets partis au fil ne se reprennent pas, et une reconstruction PGO).
- Écriture impossible jusqu'au bout (disque plein, flux qui ne se relit pas), y compris à `close()` ou au changement de fichier : l'encodeur retient ce fichier (chemin réel, donc aussi par un lien ou « ./ »). L'append suivant le relit en entier et lève une `ValueError` si son contenu n'est ni vide ni une liste json. Peu importe donc qui l'a réécrit, et un `dump` raté ne lève pas le refus.
- Écarté : lever le refus à tout `dump` ou `clear`, ou à un changement d'inode ou de taille. Essayé, la relecture y a trouvé des fichiers illisibles acceptés (dump raté, dump derrière les débris d'un flux) et des fichiers sains refusés (réécriture sur place).
- Le descripteur ouvert par l'encodeur est fermé et oublié après un tel échec : gardé, il écrivait dans le fichier supprimé ou remplacé.
- L'index range à la fermeture ce que donne un balayage du fichier, celui de l'écrivain contenant des entrées du maillon retiré.
- Flux sans descripteur (BytesIO, gzip) : au retour sur un flux dont le rang est inconnu, les maillons sont recomptés avant l'écriture. Les `$ref` y étaient faux (`root[0]` au lieu de `root[1][0]`), cette voie n'ayant pas la réécriture d'API-16.

## Fonctions neuves

`_append_repare` (coupe et referme), `_append_clef`, `_append_rompt`, `_append_refuse` (tenue du refus). `_append_desarme` existait mais ne dit rien du fichier : il sert aussi quand le fichier est sain.

## Vérifications

- `tests/test_append_exception.py`, 78 tests, verts. Sur les 76 premiers, 73 rouges sans le correctif (code de bfaba48).
- Crochet fermant en échec sur un flux sans descripteur (trouvé par le Superviseur) : `_close_for_append` était hors du `try`, l'append suivant s'emboîtait (`[[1],[2,[3]]]`). Les deux tests ajoutés sont rouges sans la retouche.
- Suite complète, sur copies : 867 réussis, 1 sauté en 3.12.13, 3.13.14 et 3.14.6. C inchangé : `.so` PGO de bfaba48.
- Coût d'un append (3.13, ns processeur, médiane de 5 passes alternées) : 8399 avec, 8117 sans (+3 %), pour une dispersion
  de 7717 à 8692 avec et de 7955 à 8788 sans. Machine très chargée (70 à 80) : un écart de quelques pour cent n'est ni établi ni exclu.
- Relu trois fois par un relecteur : quatre défauts, puis six, puis deux mineurs, tous corrigés.

## Reste

- Le refus tient à l'encodeur : un autre encodeur, ou un autre processus, ne le connaît pas (comme avant).
- Flux de l'appelant ouvert sous un nom relatif, échec irréparable puis `os.chdir` : la clé change et le refus peut être contourné. Lu dans le code, non reproduit en silence.
- `Encoder()` sans fichier, après un échec irréparable : `clear()` demande un fichier, il ne vide plus le dernier ouvert.

DAT-23 (append rappelé depuis un `__reduce__`) et DAT-24 (itération d'un fichier qui n'est pas une liste), préexistants, inscrits au TODO.
