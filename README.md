<img src="ressources/logo.svg" width="80" alt="">

# Vigie

Un outil Windows gratuit qui surveille ta connexion en continu et te dit d'où vient le problème quand ça rame : ta box, ton Wi-Fi, ton opérateur ou le jeu. Il désinstalle aussi un logiciel et nettoie ses restes (dossiers, registre, raccourcis, services, tâches), après ton accord, en gardant tes sauvegardes de jeu. Les applications du Microsoft Store y sont aussi, comme les programmes lancés avec Windows qui n'ont jamais été installés, et la liste s'exporte. Il vérifie aussi ton PC : optimisation pour les jeux, performances, plantages, pilotes, logiciels, démarrage et disques. Son Centre des incidents note tout seul ce qui plante, rame ou casse, dit pourquoi, et quoi faire. Et il te montre quelle pièce changer pour mieux jouer, avec celles qui vont sur ton PC et leur prix approximatif. Il règle enfin ton casque et ton micro, avec des réglages à partager entre potes.

## Installer

[**Télécharger la dernière version**](https://github.com/Snylaw/Vigie/releases/latest) : prends le fichier `Vigie-…-installation.exe`.

Pour Windows 10 et 11. Windows peut afficher « Windows a protégé votre ordinateur », parce que l'installateur n'a pas de certificat payant : clique sur « Informations complémentaires », puis « Exécuter quand même ».

## L'accès complet

À la fin de l'installation, Windows te demande ton accord, une seule fois. Si tu avais déjà Vigie, elle te le demande à l'ouverture. Elle le garde, même quand ton PC redémarre. Elle peut alors corriger les réglages de tout le PC en un clic, compter les images par seconde et voir quel programme télécharge.

Tu peux dire non : Vigie marche quand même, et les écrans où il manque te proposent de le donner. Pour le retirer : « Paramètres », en bas à gauche, puis « Accès administrateur », tout en bas. La fenêtre de Vigie n'a jamais ces droits. Seule une petite copie les a. Elle est rangée dans `Program Files`, où les autres programmes ne peuvent pas la modifier, et le Planificateur de tâches de Windows la lance quand Vigie en a besoin.

## Mises à jour

Vigie regarde ici toutes les 2 minutes s'il existe une nouvelle version. Elle ne télécharge que ce qui a changé, puis se relance toute seule quand ça ne te gêne pas, jamais pendant une partie ni devant un film en plein écran. Chaque version est signée, et Vigie refuse un fichier modifié.

## Le son

L'onglet Son règle ton casque et ton micro : des réglages tout prêts, tes propres réglages, et un code à copier pour les donner à un pote. Pour les entendre dans tes jeux, il faut [Equalizer APO](https://sourceforge.net/projects/equalizerapo/), un moteur audio gratuit. Vigie ne l'installe que si tu le demandes : elle le prend sur son site officiel et vérifie que c'est le bon fichier. Il n'est pas signé par Microsoft : tant qu'il est installé, Windows accepte ce genre de module audio. Sans lui, Vigie te donne les chiffres à recopier dans le logiciel de ton casque.

« Partage Discord » donne deux volumes à ce que tu partages : un pour toi, un pour ceux qui te regardent. Tu l'actives une fois ; ensuite, ça se met en route tout seul dès que tu partages un jeu, une appli ou ton écran sur Discord, et ça s'arrête avec le partage. Pendant ce temps, tes applis jouent sur une sortie audio que tu n'écoutes pas (prise optique, son d'un écran…) et Vigie te les rejoue dans ton casque, avec 2 centièmes de seconde de retard et en stéréo. Rien à installer.

## Le Centre des incidents

Vigie surveille ton PC en continu : écrans bleus, coupures, plantages, programmes figés, ralentissements, pilotes, services, mises à jour, réseau, disques, mémoire, chaleur de la carte graphique. Elle lit ce que Windows note dans ses journaux, et regarde elle-même ce qu'il ne note pas. Chaque problème a sa fiche : un numéro, ses dates, sa cause probable, sa gravité, les journaux et rapports de Windows, une solution, et son statut. Un problème qui revient est signalé, et un problème passé se referme tout seul. En haut, une frise montre les plantages du mois.

Après un écran bleu ou une coupure, elle reconstitue ce qui s'est passé au redémarrage. Quand Windows ne dit pas d'où vient une erreur, elle l'écrit au lieu d'inventer une cause. Elle ne répare jamais rien sans ton accord.

## Tes données

Les mesures et les incidents restent sur ton PC. Vigie ne les envoie à personne. Une fiche ou un rapport que tu copies peut contenir le nom de ton compte Windows ou de ton Wi-Fi : relis avant d'envoyer. Quand tu testes ton micro, l'enregistrement reste en mémoire, puis il est effacé.

## Le code

Vigie est écrite en Python, avec la bibliothèque standard seule. Pour la lancer depuis ses sources, double-clique sur `surveille.pyw`.

| Dossier | Contenu |
| --- | --- |
| `vigie/` | Le programme : un fichier par sujet. |
| `ressources/` | Les icônes, les sons, la liste des pièces de l'onglet Composants et les casques mesurés de l'onglet Son. |
| `tests/` | Les tests. |
| `outils/` | La fabrication et la signature de l'installateur, et l'assemblage des listes de pièces et de casques. |

Dans `vigie/`, on s'y retrouve ainsi :

- **La fenêtre :** `surveille`, `cadre` (sa barre de titre), les écrans `page_*`, `moniteurs` (sur quel écran elle se place), `plan_ecrans` (leur dessin), `plateau` (l'icône près de l'heure).
- **Le dessin :** `dessin` (boutons, cartes, menu, cercle), `lisse` (traits et courbes), `icones` et `traceur` (les icônes, et leur tracé), `orbite` (l'écran Connexion), `loupe` (son cercle sous la souris), `mouvement` (les animations), `ouverture` (le logo au lancement), `mascotte` (le logo qui ouvre les yeux), `attente` (Vigie, sous le cercle d'une vérification), `bruits` (les petits sons).
- **La connexion :** `moteur`, `debit`, `diagnostic`, `bande`, `wifi`, `liaisons`, `rythme`, `services`, `programmes`.
- **Les jeux et les performances :** `performances`, `comparaison`, `photo`, `jeu`, `reglages_jeux`, `optimiser_jeux`, `priorites`.
- **Les réglages à corriger :** `optimiser`, `controle`, `corrections`, `bascules`, `oublis`, `navigateurs`, `lancements`.
- **L'état du PC :** `materiel`, `pilotes`, `logiciels`, `reparer`, `sante`, `garde`, `espace`, `menage`, `desinstaller`, `page_desinstaller`, `liste_dessinee`.
- **Le Centre des incidents :** `veille` (la surveillance), `evenements` (lit les journaux de Windows), `enquete` (explique une erreur, reconstitue un plantage du PC), `plantages` (ce qu'on sait de leurs causes), `incidents` (la base), `page_incidents`, `frise`.
- **L'onglet Composants :** `atelier`, `composants`, `configurateur`, `pieces`.
- **L'onglet Son :** `egaliseur` (réglages et codes), `apo` (le moteur), `son` (la démo et l'essai du micro). Pour le partage à deux volumes : `direct` (voit quand Discord partage), `partage`, `renvoi` (le programme à part qui rejoue le son), `detours` (la sortie de chaque appli), `wasapi`.
- **Le reste :** `demarrage` (emplacements et raccourcis), `droits` et `acces` (accès administrateur), `apart` (programmes à part), `maj` (mises à jour).

```
python outils/tester.py                 tous les tests
python outils/tester.py test_maj        un seul fichier de tests
python outils/fabriquer.py              l'installateur, dans dist/ (demande PyInstaller et NSIS)
```

## Licence

Le code est sous [licence MIT](LICENSE). La liste des pièces, `ressources/pieces.xz`, ne l'est pas : elle vient de [BuildCores OpenDB](https://github.com/buildcores/buildcores-open-db) et reste sous [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.fr), sans usage commercial. Les corrections de casques, `ressources/casques.xz`, viennent d'[AutoEq](https://github.com/jaakkopasanen/AutoEq), sous licence MIT, d'après les mesures de Rtings.com.
