# Vigie

Un outil Windows gratuit qui surveille ta connexion en continu et te dit d'où vient le problème quand ça rame : ta box, ton Wi-Fi, ton opérateur ou le jeu. Il vérifie aussi ton PC : optimisation pour les jeux, performances, plantages, pilotes, logiciels, démarrage et disques. Et il te montre quelle pièce changer pour mieux jouer, avec celles qui vont sur ton PC et leur prix approximatif.

## Installer

[**Télécharger la dernière version**](https://github.com/Snylaw/Vigie/releases/latest) : prends le fichier `Vigie-…-installation.exe`.

Pour Windows 10 et 11. L'installation ne demande aucun droit d'administrateur. Vigie n'en a besoin que si tu débloques l'accès complet ou si tu corriges un réglage qui touche tout le PC : Windows te demande alors ton accord. Windows peut afficher « Windows a protégé votre ordinateur », parce que l'installateur n'a pas de certificat payant : clique sur « Informations complémentaires », puis « Exécuter quand même ».

## Mises à jour

Vigie regarde ici toutes les 2 minutes s'il existe une nouvelle version. Elle ne télécharge que ce qui a changé, puis se relance toute seule quand ça ne te gêne pas, jamais pendant une partie. Chaque version est signée, et Vigie refuse un fichier modifié.

## Tes données

Les mesures restent sur ton PC. Vigie ne les envoie à personne.

## Le code

Vigie est écrite en Python, avec la bibliothèque standard seule. Pour la lancer depuis ses sources, double-clique sur `surveille.pyw`.

| Dossier | Contenu |
| --- | --- |
| `vigie/` | Le programme : un fichier par sujet. |
| `ressources/` | Les icônes et la liste des pièces de l'onglet Config. |
| `tests/` | Les tests. |
| `outils/` | La fabrication et la signature de l'installateur, et l'assemblage de la liste des pièces. |

Dans `vigie/`, on s'y retrouve ainsi :

- **La fenêtre :** `surveille`, les écrans `page_*`, `dessin`, `lisse` et `plateau` (l'icône près de l'heure).
- **La connexion :** `moteur`, `debit`, `diagnostic`, `bande`, `wifi`, `liaisons`, `rythme`, `services`, `programmes`.
- **Les jeux et les performances :** `performances`, `comparaison`, `photo`, `jeu`, `reglages_jeux`, `optimiser_jeux`, `priorites`.
- **Les réglages à corriger :** `optimiser`, `controle`, `corrections`, `bascules`, `oublis`, `navigateurs`, `lancements`.
- **L'état du PC :** `materiel`, `pilotes`, `plantages`, `logiciels`, `reparer`, `sante`, `garde`, `espace`, `menage`.
- **L'onglet Config :** `atelier`, `composants`, `configurateur`, `pieces`.
- **Le reste :** `demarrage` (emplacements et raccourcis), `droits` (accès administrateur), `apart` (programmes à part), `maj` (mises à jour).

```
python outils/tester.py                 tous les tests
python outils/tester.py test_maj        un seul fichier de tests
python outils/fabriquer.py              l'installateur, dans dist/ (demande PyInstaller et NSIS)
```

## Licence

Le code est sous [licence MIT](LICENSE). La liste des pièces, `ressources/pieces.xz`, ne l'est pas : elle vient de [BuildCores OpenDB](https://github.com/buildcores/buildcores-open-db) et reste sous [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.fr), sans usage commercial.
