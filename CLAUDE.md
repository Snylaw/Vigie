# Règles de collaboration

Deux personnes travaillent sur Vigie en même temps, chacune avec son Claude : Snylaw (propriétaire du dépôt) et ImEr0z. Ces règles valent pour les deux.

`main` est toujours une version qui marche. Personne ne pousse directement dessus : tout passe par une branche et une pull request (PR).

## Avant de modifier

1. `git fetch`, puis lire ce que l'autre a changé.
2. `git switch main` et `git pull --ff-only`.
3. Regarder les PR ouvertes (`gh pr list`). Si l'une touche aux mêmes fichiers, prévenir la personne avant de commencer.
4. Créer une branche par sujet, au nom court : `git switch -c corrige-wifi`.

## Pendant

- Une branche = un seul sujet. Pas de nettoyage ni de reformatage sans rapport : c'est ce qui crée des conflits.
- De petits commits, avec un message en français qui dit ce qui change.
- Suivre le style du code autour. Tout nouveau comportement a son test, dans le `test_….py` du module.
- Un test ne touche jamais aux vrais réglages du PC : clés de registre d'essai, dossiers temporaires, commandes simulées.

## Avant de pousser

1. `git fetch`, puis `git merge origin/main` dans sa branche si `main` a avancé.
2. Relire tout le diff (`git diff origin/main...HEAD`) : erreurs, fichiers sans rapport, clés ou données personnelles. Le dépôt est public.
3. Lancer tous les tests (environ 35 secondes). Le code de sortie doit être 0 :

   ```
   python -c "import sys, fabriquer; sys.exit(any([p.wait() for p in fabriquer.tester()]))"
   ```

4. Pousser la branche et ouvrir la PR. Elle dit ce qui change, pourquoi, et comment ça a été vérifié.

## Fusionner

- L'autre personne relit et approuve la PR. On ne fusionne pas la sienne sans cet accord.
- Fusionner avec « Squash and merge », puis supprimer la branche.
- En cas de conflit, ne jamais choisir une version en silence : montrer les deux, et décider avec l'autre personne.

## Interdit

- `git push --force` sur `main` ou sur la branche de l'autre.
- Réécrire des commits déjà sur `main`.
- Supprimer une version publiée, une étiquette ou la branche `pieces` : les Vigie installées s'en servent.

## Publier une version

Seul Snylaw publie, car la clé de signature reste sur son PC. Lui seul change `VERSION` dans `maj.py`. Publier uniquement depuis `main`, à jour et sans modification en cours : `fabriquer.py` prend les fichiers du dossier, pas ceux de GitHub.

## Pour Claude

- Ne pousser, n'ouvrir une PR et ne fusionner que si la personne avec qui tu travailles le demande.
- Dire franchement ce qui n'a pas été testé.
