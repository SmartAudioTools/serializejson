# DAT-49, API-24 — liste ancêtre changée par `__setstate__`, séparateurs et BOM à l'itération

Worker 13, nuit du 31/12/2026 au 01/01/2027, base 7461204. Demande : Superviseur (« Ensuite : DAT-49. Commence par prouver la cause […], puis mesure le coût d'une correction »).
Lecture seule : ni le format ni la voie d'écriture ne changent.

## DAT-49 — cause et correction

- Cause, confirmée par l'effet du correctif : `ReplaceInParent` mettait l'objet fini à la place du DERNIER élément de la liste. Après un renvoi (ou 4096 éléments), la liste est déjà remplie, donc visible : un `__setstate__` qui la réordonne y laissait l'enveloppe brute et perdait un autre élément.
- Fait : l'enveloppe sort de la liste avant l'application de l'état (`DetacheDuParent`) et l'objet fini est ajouté à la fin, comme pickle, qui n'ajoute l'objet qu'une fois construit. Le `__setstate__` ne voit ni ne copie donc sa propre enveloppe. Si un descendant a déplacé l'enveloppe d'un englobant, elle est retrouvée par identité.
- Écarté : remplacer à la position retrouvée. L'enveloppe restait visible pendant `__setstate__`, et l'ordre s'éloignait de pickle.
- Écarté : remettre la liste en attente (`differe`), dont l'invariant est de ne jamais repasser à vrai.
- L'ordre final peut différer de pickle : pickle ajoute les éléments par lots, `__setstate__` y voit moins d'éléments que chez nous.

Preuves :
- `tests/test_ancetre_modifie_par_setstate.py`, 54 tests, verts ; 28 rouges sur 7461204, pour reverse, clear, pop, insert et la copie.
- 20 000 graphes aléatoires à cycles contre pickle : enveloppes brutes 2587 → 428, justes 15 665 → 17 043, aucun document juste devenu faux. Les 428 restants copient la liste pendant qu'un englobant est ouvert : DAT-50.
- 12 000 documents de la sonde de DAT-47 sans écart ; mémoire stable sur 9000 lectures.
- Coût en instructions, `.so` PGO : sans renvoi, au plus +0,6 % (témoin jusqu'à 0,6 %) ; avec renvois, +1,3 à +2,8 % sur des listes d'objets, 0 sur de grandes listes.

Trouvé par la relecture, corrigé avant ce lot : avec le module `rapidjson` seul (ni `end_object` ni `object_hook`), un dict à clé `__class__` disparaissait d'une liste de plus de 4096 éléments. Testé. Correction contrôlée par le Superviseur : 400 documents, listes de 3 à 8200 éléments, six façons de lire, comparés à `json` en 3.12, 3.13 et 3.14, aucun écart ; mémoire stable, y compris quand `__setstate__` lève.

## API-24 — itération

- Fait, en Python seul : `_scan_c` compte les virgules entre deux éléments ; il en faut exactement une, aucune avant le premier ni après le dernier. Une suite de documents sans crochets n'est pas concernée. Les éléments déjà lus sont rendus avant l'erreur.
- Un BOM UTF-8 en tête est passé. L'index de position n'est alors pas utilisé : il ne décrit que nos fichiers, sans BOM.
- Écarté : compter dans `sj_scan_appended` (C), qui sert aussi à d'autres formes de lecture.
- Preuves : `tests/test_iteration_separateurs.py`, 95 tests, 92 rouges sans la correction. Relecture : 2500 documents valides ou fautifs comparés à `json`, et 300 lectures de fichiers indexés, sans écart introduit. Fichier complété par fragments pendant l'itération, essayé par le Superviseur (3.13, `chunk_size` 5 et 65536) : une liste pas encore fermée lève `JSONDecodeError`, puis l'itérateur s'arrête, comme avant.
- Coût en instructions, lecture d'avance coupée : environ +8 à +10 % sur des entiers seuls, +6 à +7 % sur de petits dicts, +4 à +5 % sur des dicts de 20 clés. Il est fixe par élément.
- Reste : une « } » orpheline est encore acceptée (API-32, préexistant).

Suites complètes en `.so` PGO : 3169 réussis, 5 sautés, aucun échec, en 3.12.13, 3.13.14 et 3.14.6.
