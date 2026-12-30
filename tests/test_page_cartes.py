import tkinter as tk
import unittest

import dessin
import logiciels
import lancements
import mouvement
import pilotes
import plantages
from page_cartes import Pastille, PageLogiciels, PagePilotes, Tiroir
from page_disques import Puce
from page_suivi import Frise, PageDemarrage, PagePlantages

from test_page_liste import Ecran


class TestCartes(Ecran):
    def dedans(self, x, genre):
        for y in x.winfo_children():
            if isinstance(y, genre):
                yield y
            yield from self.dedans(y, genre)

    def page(self, classe, lignes, agir=None):
        p = classe(self.racine, self.app, "Essai", lambda: pilotes.Resultat("Titre", lignes, ""), 60, agir)
        p.pack(fill="both", expand=True)
        p.lancer()
        self.attendre(lambda: p.affiche is not None and not p.en_cours)
        self.racine.update()
        return p

    def attendre(self, vrai):
        for _ in range(600):
            self.racine.update()
            if vrai():
                return
            self.racine.after(10)
        self.fail("jamais")

    def boutons(self, p):
        return {x["text"]: x for x in self.dedans(p.zone.contenu, dessin.Bouton)}

    def test_demarrage(self):
        """Les plus lourds s'arrêtent d'un bouton, sauf ceux qui demandent un accord ; les arrêtés sont repliés."""
        demandes = []
        def ligne(nom, etat, mo, accord=""):
            return lancements.Ligne(etat, nom, f"Utilise {mo} Mo en ce moment. Avis.{accord}", "Ne plus lancer", f"faire:{nom}", "", mo)
        lignes = [lancements.Ligne(None, "Tu peux les arrêter"), ligne("A", 1, 800), ligne("B", 1, 400), ligne("C", 1, 300, " Windows te demandera ton accord."), ligne("D", 3, 2)]
        lignes += [lancements.Ligne(None, "Déjà arrêtés"), lancements.Ligne(3, "E", "Ne se lance plus.", "Réactiver", "faire:E")]
        p = self.page(PageDemarrage, lignes, lambda x: demandes.append(x) or (True, "Fait."))
        self.assertFalse(self.boutons(p)["Réactiver"].winfo_ismapped())  # replié
        tiroir = next(self.dedans(p.zone.contenu, Tiroir))
        tiroir.basculer()
        self.racine.update()
        self.assertTrue(self.boutons(p)["Réactiver"].winfo_ismapped())
        tiroir.basculer()
        self.racine.update()
        self.boutons(p)["Arrêter les 2 plus lourds"].invoke()
        self.attendre(lambda: not p.file)
        self.assertEqual(demandes, ["A", "B"])

    def test_le_haut_se_cache_et_un_groupe_ouvert_se_montre(self):
        arretes = [lancements.Ligne(3, f"Programme {i}", "Ne se lance plus.", "Réactiver", f"faire:{i}") for i in range(30)]
        lignes = [lancements.Ligne(None, "Tu peux les arrêter")] + [lancements.Ligne(1, f"A{i}", "Utilise 90 Mo en ce moment. Avis.", "Ne plus lancer", f"faire:a{i}", "", 90) for i in range(30)]
        p = self.page(PageDemarrage, lignes + [lancements.Ligne(None, "Déjà arrêtés"), *arretes])
        p.zone.mener(600)
        mouvement.tout_finir(p)
        self.racine.update()
        self.assertEqual((p.entete_cachee, p.corps.winfo_y(), p.zone.couvert), (True, 0, 0))
        p.zone.mener(300)
        mouvement.tout_finir(p)
        self.racine.update()
        self.assertEqual((p.entete_cachee, p.corps.winfo_y()), (False, p.champ.winfo_height()))
        for reprendre in (lambda: p.pack_configure(pady=(0, 40)), p.lancer):  # fenêtre redimensionnée, vérification relancée : le haut revient
            p.zone.molette(-1)
            mouvement.tout_finir(p)
            self.racine.update()
            self.assertTrue(p.entete_cachee)
            reprendre()
            self.racine.update()
            self.assertFalse(p.entete_cachee)
        self.attendre(lambda: not p.en_cours)
        mouvement.tout_finir(p)
        p.zone.toile.yview_moveto(1)
        avant = p.zone.toile.canvasy(0)
        next(self.dedans(p.zone.contenu, Tiroir)).basculer()
        for _ in range(100):  # la vue suit une fois le dépliage fini
            self.racine.after(10)
            self.racine.update()
        mouvement.tout_finir(p)
        self.assertGreater(p.zone.toile.canvasy(0), avant)

    def test_plantages(self):
        """Le nombre de jours tranquilles, la frise du mois et le rapport à copier."""
        lignes = [plantages.Ligne(plantages.GRAVE, "Écran bleu, 1 fois", "Le 20/12/2026. Cause. Conseil.", "Voir les pilotes", "ecran:pilotes")]
        p = PagePlantages(self.racine, self.app, "Essai", lambda: pilotes.Resultat("Titre", lignes, "", (3, 3, 9)), 60)
        p.pack(fill="both", expand=True)
        p.lancer()
        self.attendre(lambda: p.affiche is not None and not p.en_cours)
        self.racine.update()
        frise = next(self.dedans(p.zone.contenu, Frise))
        self.assertEqual((frise.jours[-4], frise.jours[-10], sum(frise.jours)), (2, 1, 3))
        frise.viser(len(frise.jours) - 4)
        self.assertIn("2 plantages", frise.dit())
        copie = []  # le presse-papiers de la personne ne se touche pas
        p.clipboard_clear, p.clipboard_append = lambda: None, copie.append
        self.boutons(p)["Copier le rapport"].invoke()
        self.assertIn("Écran bleu, 1 fois", copie[0])

    def test_le_bandeau_ne_colle_pas_au_bord_quand_le_haut_se_cache(self):
        lignes = [plantages.Ligne(plantages.GRAVE, "Écran bleu, 1 fois", f"{i}. Cause.") for i in range(30)]
        self.app.acces_complet, self.app.debloquer = False, lambda: None
        p = PagePlantages(self.racine, self.app, "Essai", lambda: pilotes.Resultat("Titre", lignes, "", (3, 3, 9)), 60, manque=("Écran bleu", "Il manque."))
        p.pack(fill="both", expand=True)
        p.lancer()
        self.attendre(lambda: p.affiche is not None and not p.en_cours)
        self.racine.update()
        visible = p.bandeau.winfo_rooty()
        self.assertGreaterEqual(visible, p.champ.winfo_rooty() + p.champ.winfo_height())  # sous le titre, pas dessus
        p.zone.molette(-4)
        mouvement.tout_finir(p)
        self.racine.update()
        self.assertEqual(p.bandeau.winfo_rooty() - p.winfo_rooty(), self.app.px(10))

    def test_logiciels(self):
        """Côte à côte ; « Tout mettre à jour » laisse les outils de développement."""
        demandes = []
        lignes = logiciels.analyser((0, "Nom  Id  Version  Disponible\n-----\nAlpha  A.Alpha  1.0  1.1\nBeta  B.Beta  2.0  2.1\nGit  Git.Git  2.0  2.1\n")).lignes
        p = self.page(PageLogiciels, lignes, lambda ids: demandes.append(ids) or (True, "C'est à jour."))
        tuiles = [x for x in self.dedans(p.zone.contenu, dessin.Panneau)]
        self.assertEqual(tuiles[0].winfo_y(), tuiles[1].winfo_y())
        textes = [x["text"] for x in self.dedans(p.zone.contenu, tk.Label)]
        self.assertIn("1.0 → 1.1", textes)
        self.boutons(p)["Tout mettre à jour (2)"].invoke()
        self.attendre(lambda: not p.file)
        self.assertEqual(demandes, ["A.Alpha", "B.Beta"])  # une à la fois, chaque tuile suit la sienne
        self.assertEqual([x.winfo_manager() for x in self.dedans(p.zone.contenu, dessin.Bouton)], ["", "", "", "pack"])  # seul Git garde le sien

    def test_pilotes(self):
        """À faire, à vérifier, à jour : trois groupes, chacun sa couleur."""
        lignes = [pilotes.Ligne(pilotes.MAJ, "Carte graphique", "X", "1", "Installé : 1, du 02/01/2026. NVIDIA propose la 2.", "Voir chez NVIDIA", "https://x")]
        lignes += [pilotes.Ligne(pilotes.RIEN, "Carte mère", "AMD", "1", "Vieux.", "Voir chez AMD", "https://y")]
        lignes += [pilotes.Ligne(pilotes.A_JOUR, "Son", f"S{i}", "1", "Installé : 1. Windows n'a rien de plus récent.") for i in range(2)]
        p = self.page(PagePilotes, lignes)
        textes = [x["text"].replace("\xa0", " ") for x in self.dedans(p.zone.contenu, tk.Label)]
        self.assertTrue({"1", "pilote à mettre à jour", "1 → 2", "À vérifier chez le fabricant", "À jour", "Installé : 1."} <= set(textes), textes)
        self.assertEqual([x.texte for x in self.dedans(p.puces, Puce)], ["2 à jour", "1 à vérifier"])
        self.assertEqual([x.couleur for x in self.dedans(p.zone.contenu, Pastille)], ["alerte", "accent", "ok", "ok"])
        self.boutons(p)["Voir chez NVIDIA"].invoke()
        self.windows.assert_called_with("https://x")

    def test_un_texte_n_elargit_pas_sa_colonne(self):
        """Sinon le texte et sa colonne se remesurent sans fin, et la fenêtre reste figée."""
        lignes = [plantages.Ligne(1, nom, f"Le 04/10/2026 à 11:24. {nom}", "", "") for nom in ("A", "L'explorateur Windows : figé 1 fois " * 6)]
        p = self.page(PagePlantages, lignes)
        court, long = (x.corps for x in self.dedans(p.zone.contenu, dessin.Panneau) if hasattr(x, "corps"))
        self.assertEqual(court.winfo_reqwidth(), long.winfo_reqwidth())
        self.assertGreater(long.winfo_reqheight(), court.winfo_reqheight())  # il passe à la ligne


if __name__ == "__main__":
    unittest.main()
