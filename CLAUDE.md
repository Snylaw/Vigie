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
- Une fonction ajoutée, déplacée, renommée ou retirée met à jour la visite guidée (`ETAPES` dans `vigie/visite.py`) dans la même PR : c'est elle qui explique Vigie aux nouveaux.
- Suivre le style du code autour. Tout nouveau comportement a son test, dans le fichier `tests/test_….py` du module.
- Un test ne touche jamais aux vrais réglages du PC : clés de registre d'essai, dossiers temporaires, commandes simulées.

## Avant de pousser

1. `git fetch`, puis `git merge origin/main` dans sa branche si `main` a avancé.
2. Relire tout le diff (`git diff origin/main...HEAD`) : erreurs, fichiers sans rapport, clés ou données personnelles. Le dépôt est public.
3. Lancer tous les tests (environ 35 secondes). Le code de sortie doit être 0 :

   ```
   python outils/tester.py
   ```

4. Pousser la branche et ouvrir la PR. Elle dit ce qui change, pourquoi, et comment ça a été vérifié.

## Fusionner

Chacun peut fusionner sa propre PR sans attendre l'autre, si tout ceci est vrai juste avant :

1. La branche contient le dernier `main`, et GitHub ne signale aucun conflit.
2. Tout le diff a été relu.
3. Tous les tests passent sur le commit exact qui sera fusionné.
4. L'autre n'a laissé ni commentaire sans réponse, ni demande de changement.

Ensuite, « Squash and merge », puis supprimer la branche. Le numéro du commit testé garantit que rien n'a été ajouté entre-temps :

```
gh pr merge <numéro> --squash --delete-branch --match-head-commit <commit testé>
```

- Un seul point manque : ne pas fusionner, et dire lequel.
- Une PR qui change ces règles attend toujours l'accord de l'autre.
- On ne fusionne pas la PR de l'autre, sauf si l'autre le demande.
- En cas de conflit, ne jamais choisir une version en silence : montrer les deux, et décider avec l'autre personne.

## Interdit

- `git push --force` sur `main` ou sur la branche de l'autre.
- Réécrire des commits déjà sur `main`.
- Supprimer une version publiée, une étiquette ou la branche `pieces` : les Vigie installées s'en servent.

## Publier une version

Seul Snylaw publie, car la clé de signature reste sur son PC. Lui seul change `VERSION` dans `vigie/maj.py`. Publier uniquement depuis `main`, à jour et sans modification en cours : `outils/fabriquer.py` prend les fichiers du dossier, pas ceux de GitHub.

## Pour Claude

- Ne pousser et n'ouvrir une PR que si la personne avec qui tu travailles le demande, ou a donné son accord permanent ci-dessous.
- Fusionner sans redemander seulement si cette personne a donné son accord pour la fusion automatique de ses PR, et si tous les points de « Fusionner » sont vrais. Lui dire ensuite ce qui a été fusionné.
- Accord permanent de Snylaw, pour ses propres PR : à chaque modification demandée par Snylaw, son Claude pousse la branche, ouvre la PR et la fusionne sans redemander, une fois tout vérifié. Ce Claude s'arrête et demande en cas de conflit, de test qui échoue ou de commentaire sans réponse, si la PR change ces règles, et avant de publier une version. Cet accord ne vaut pas pour les PR d'ImEr0z.
- Accord permanent d'ImEr0z, pour ses propres PR : le même, dans les mêmes conditions et avec les mêmes arrêts, pour chaque modification demandée par ImEr0z à son Claude. Cet accord ne vaut pas pour les PR de Snylaw.
- Dire franchement ce qui n'a pas été testé.
