"""L'écran Désinstaller : la recherche, puis les restes à cocher."""

import time
import unittest
from unittest import mock

import desinstaller
import mouvement
import page_liste
from desinstaller import JEUX, LOGICIELS_, Appli
from liste_dessinee import Piece
from page_desinstaller import Confirmation, Fiche, GardeFou, PageDesinstaller, Suivi
from test_page_liste import Ecran, FausseApp


def visibles(page):
    """Les noms des cartes posées dans la liste, dans l'ordre."""
    return [b.titre for b in page.zone.blocs if isinstance(b, Fiche)]


def boutons_de(page):
    return [x[0] for x in page.actions.voulus]


class Recherche(Ecran):
    def page(self, lignes=None):
        page = PageDesinstaller(self.racine, FausseApp(), "Désinstaller", lambda: None, 300)
        page.pack(fill="both", expand=True)
        page._remplir(lignes or [Appli(3, "7-Zip", "Igor\nplace", "Désinstaller", "faire:desinstaller\tx", "", 5, LOGICIELS_, 0, False),
                                 Appli(3, "Discord", "Discord Inc.\nplace", "Désinstaller", "faire:desinstaller\ty", "", 9, JEUX, 80_000_000, True)])
        page._montrer_saisie()
        page.update()
        return page

    def test_la_recherche_cache_les_autres(self):
        page = self.page()
        page.saisie.mettre("7zip")
        page.filtrer()
        self.assertEqual(visibles(page), ["7-Zip"])
        page.saisie.mettre("")
        page.filtrer()
        self.assertEqual(visibles(page), ["Discord", "7-Zip"])  # les jeux d'abord

    def test_les_categories(self):
        page = self.page()
        page._choisir(JEUX)
        self.assertEqual(visibles(page), ["Discord"])
        page._choisir("En arrière-plan")
        self.assertEqual(visibles(page), ["Discord"])
        page._choisir("Tout")
        self.assertEqual(visibles(page), ["Discord", "7-Zip"])

    def test_la_selection_de_plusieurs(self):
        page = self.page()
        self.assertEqual(boutons_de(page), ["trier", "exporter"])
        page._choisir_celui("x")
        page._choisir_celui("y")
        self.assertIn(("forcer", "Supprimer de force (2)", False), page.actions.voulus)
        self.assertIn(("desinstaller", "Désinstaller (2)", True), page.actions.voulus)
        with mock.patch.object(page_liste.PageListe, "ouvrir") as ouvrir:
            page._forcer_les_choisis()
        self.assertEqual(ouvrir.call_args.args[1], f"faire:forcer\tx{desinstaller.SEPARE}y")
        page._tout_decocher()
        self.assertEqual(boutons_de(page), ["trier", "exporter"])
        page._cocher_tout()
        self.assertEqual(sorted(page.choisis), sorted(page.visibles))
        self.assertTrue(page.tout.coche)
        page._cocher_tout()
        self.assertEqual(page.choisis, [])
        page._choisir_celui("x")
        self.assertEqual((page.tout.coche, page.tout.moins), (True, True))  # une partie : le « moins »

    def test_un_simple_dossier(self):
        """Un seul bouton pour le supprimer, rien à voir dans le registre, et jamais envoyé à un désinstallateur."""
        page = self.page([Appli(3, "Outil", "D:\\Outil\nPas installé", "Supprimer…", "faire:forcer\td", "", 5, desinstaller.PORTABLES, 0, False, "", "", "D:\\Outil"),
                          Appli(3, "7-Zip", "Igor\nplace", "Désinstaller", "faire:desinstaller\tx", "", 5, LOGICIELS_, 0, False)])
        carte = next(f for _, f in page.cartes if f.numero == "d")
        zones = {cle.partition(":")[2] for cle in page.zone.zones if cle.startswith(f"{carte.tag}:")}
        self.assertIn("Dossier", zones)
        self.assertFalse({"Registre", "Supprimer de force"} & zones)
        page._cocher_tout()
        self.assertIn(("forcer", "Supprimer de force (2)", False), page.actions.voulus)
        self.assertIn(("desinstaller", "Désinstaller (1)", True), page.actions.voulus)
        with mock.patch("page_desinstaller.GardeFou") as garde:
            page._confirmer_la_desinstallation()
        self.assertEqual([f.numero for f in garde.call_args.args[3]], ["x"])

    def test_rien_ne_part_sans_confirmation(self):
        lignes = [Appli(3, f"Logiciel {i}", "x\nplace", "Désinstaller", "faire:desinstaller\t%d" % i, "", 5, LOGICIELS_, 0, False) for i in range(6)]
        page = self.page(lignes)
        page._cocher_tout()
        with mock.patch.object(page, "ouvrir") as ouvrir:
            page._confirmer_la_desinstallation()
            garde, = [x for x in page.winfo_children() if isinstance(x, GardeFou)]
            self.assertEqual([x[0] for x in garde.boutons.voulus], ["annuler"])  # beaucoup : d'abord la case
            garde._accorder()
            ouvrir.assert_not_called()
            garde._repondre("oui")
        self.assertEqual(ouvrir.call_count, 6)

    def test_pas_de_bouton_pour_celui_qui_part_deja(self):
        page = self.page()
        page._choisir_celui("x")
        page.file = [("desinstaller\tx", None)]
        page._montrer_le_choix()
        self.assertNotIn("desinstaller", boutons_de(page))
        self.assertNotIn("forcer", boutons_de(page))
        page.file = []

    def test_plusieurs_desinstalles_une_seule_recherche(self):
        page = self.page()
        page.a_chercher = ["x", "y"]
        with mock.patch.object(page_liste.PageListe, "ouvrir") as ouvrir:
            page._suite()
        ouvrir.assert_called_once()
        self.assertEqual(ouvrir.call_args.args[1], f"faire:forcer\tx{desinstaller.SEPARE}y")

    def test_vigie_se_cache_la_question_aussi(self):
        """Fermée par la barre des tâches : ni la question ni son voile ne restent sur le bureau, et rien n'est désinstallé."""
        page = self.page()
        page._choisir_celui("x")
        with mock.patch.object(page, "ouvrir") as ouvrir:
            page._confirmer_la_desinstallation()
            garde, = [x for x in page.winfo_children() if isinstance(x, GardeFou)]
            page.update()
            self.assertTrue(garde.winfo_exists())
            self.racine.withdraw()
            fin = time.time() + 3
            while garde.winfo_exists() and time.time() < fin:
                page.update()
        self.assertFalse(garde.winfo_exists())
        self.assertIsNone(self.racine.grab_current())
        ouvrir.assert_not_called()

    def test_desinstalle_il_quitte_la_liste(self):
        page = self.page()
        page.partis = ["x"]
        with mock.patch.object(desinstaller, "parti", lambda n: True):
            page._retirer()
        mouvement.tout_finir(page)
        self.assertEqual(visibles(page), ["Discord"])
        self.assertIsInstance(page.toast, Confirmation)

    def test_les_restes_s_ouvrent_tout_seuls(self):
        page = self.page()
        page.a_voir = ["x"]
        with mock.patch.dict(desinstaller._fiches, {"x": {"nom": "7-Zip"}}), mock.patch.dict(desinstaller._trouves, {"x": ([("service", "a")], [])}):
            page._suite()
            mouvement.tout_finir(page)
        self.assertEqual(page.vue, "x")

    def test_plusieurs_filtres_puis_reinitialiser(self):
        page = self.page()
        page._choisir(JEUX)
        page._choisir(LOGICIELS_)
        self.assertEqual(visibles(page), ["Discord", "7-Zip"])
        page._choisir(LOGICIELS_)
        self.assertEqual(visibles(page), ["Discord"])
        page._reinitialiser()
        self.assertEqual((page.choix, visibles(page)), (set(), ["Discord", "7-Zip"]))

    def test_rien_ne_correspond(self):
        page = self.page()
        page.saisie.mettre("zzz")
        page._chercher()
        self.assertEqual(visibles(page), [])
        self.assertTrue(any(isinstance(b, Piece) for b in page.zone.blocs))
        mascotte = page.zone.blocs[0].piece
        page.saisie.effacer()
        self.assertFalse(mascotte.winfo_exists())
        self.assertEqual((page.saisie.entree.get(), len(visibles(page))), ("", 2))

    def test_replier_une_categorie(self):
        page = self.page()
        page._replier(JEUX)
        mouvement.tout_finir(page)  # la liste est refaite une fois les cartes recouvertes
        self.assertEqual(visibles(page), ["7-Zip"])
        self.assertNotIn("y", page.visibles)
        page._replier(JEUX)
        mouvement.tout_finir(page)
        self.assertEqual(visibles(page), ["Discord", "7-Zip"])
        page._replier(JEUX)
        page._replier(JEUX)  # deux clics de suite : le premier mouvement est fini avant le second
        mouvement.tout_finir(page)
        self.assertEqual(visibles(page), ["Discord", "7-Zip"])

    def test_le_haut_se_cache_en_descendant_et_revient_en_remontant(self):
        page = self.page([Appli(3, f"Logiciel {i}", "Éditeur\nplace", "Désinstaller", "faire:desinstaller\t%d" % i, "", 5, LOGICIELS_, 0, False) for i in range(40)])
        page.zone.mener(600)
        mouvement.tout_finir(page)
        self.assertTrue(page.entete_cachee)
        page.update()
        self.assertEqual((page.corps.winfo_y(), page.zone.couvert), (0, 0))
        page.zone.mener(300)
        mouvement.tout_finir(page)
        self.assertFalse(page.entete_cachee)
        page.update()
        haut = page.champ.winfo_height()
        self.assertEqual((page.corps.winfo_y(), page.zone.couvert), (haut, haut))

    def test_les_cartes_ne_se_chevauchent_pas(self):
        """À toute largeur, chaque bloc commence sous le précédent, et rien ne dépasse à droite."""
        page = self.page()
        for largeur in (1200, 700):
            self.racine.geometry(f"{largeur}x700")
            page.update()
            page.zone.finir_de_dessiner()
            blocs = page.zone.blocs
            self.assertTrue(all(a.bas <= b.y for a, b in zip(blocs, blocs[1:])))
            self.assertLessEqual(max(x1 for (_, _, x1, _), _, _ in page.zone.zones.values()), page.zone.toile.winfo_width())

    def test_un_clic_sur_la_carte_suit_son_bouton(self):
        page = self.page()
        fiche = next(b for b in page.zone.blocs if isinstance(b, Fiche))
        with mock.patch.object(page, "ouvrir") as ouvrir:
            (x0, y0, x1, y1), action, _ = page.zone.zones[f"{fiche.tag}:action"]
            action()
        self.assertEqual(ouvrir.call_args.args, ("faire:desinstaller\ty", fiche))

    def test_la_fiche_suit_sa_desinstallation(self):
        page = self.page()
        fiche = next(b for b in page.zone.blocs if isinstance(b, Fiche))
        hauteur = fiche.bas - fiche.y
        suivi = Suivi(page, fiche)
        suivi.attendre(False)
        self.assertFalse(f"{fiche.tag}:action" in page.zone.zones)  # plus cliquable
        self.assertGreater(fiche.bas - fiche.y, hauteur)  # la barre
        with mock.patch.object(page, "prevenir"):
            suivi.finir(False, "Il reste des choses.")
        self.assertEqual((fiche.phrase, fiche.bouton[0]), ("Il reste des choses.", "Réessayer"))
        fiche.viser(None)
        self.assertEqual(fiche.bas - fiche.y, hauteur)

    def test_la_recherche_se_deplie(self):
        page = self.page()
        repliee = int(page.saisie["width"])
        page._ouvrir_la_recherche(True)
        mouvement.tout_finir(page)
        self.assertGreater(int(page.saisie["width"]), repliee)
        self.assertGreater(page.puces.debut, repliee)  # les filtres la suivent
        page._ouvrir_la_recherche(False)
        mouvement.tout_finir(page)
        self.assertEqual(int(page.saisie["width"]), repliee)

    def test_le_sommaire_suit_le_defilement(self):
        page = self.page([Appli(3, f"{c} {i}", "x\nplace", "Désinstaller", "faire:x", "", 1, c, 0, False) for c in (JEUX, LOGICIELS_) for i in range(30)])

        def proposees():
            for _ in range(3):  # le défilement, puis la barre : leurs animations, menées au bout
                page.update()
                mouvement.tout_finir(page)
            page.update()
            return [t for _, t, _ in page.sommaire.voulus]

        self.assertEqual(proposees(), ["Logiciels · 30 ↓"])  # « Jeux » est sous les yeux
        self.assertEqual(len(visibles(page)), 60)
        page.aller_a(LOGICIELS_)
        self.assertEqual(proposees(), [])  # dépassée
        page.zone.toile.yview_moveto(0)
        self.assertEqual(proposees(), ["Logiciels · 30 ↓"])

    def test_pas_de_recherche_pendant_la_verification(self):
        page = self.page()
        page.debut = 0.0
        page._montrer_progres()
        self.assertEqual(page.puces.winfo_manager(), "")
        page.progres.destroy()

    def test_seuls_les_restes_coches_sont_demandes(self):
        page = self.page()
        sur, doute = [("service", "a")], [("service", "b")]
        with mock.patch.dict(desinstaller._fiches, {"n": {"nom": "X"}}), mock.patch.dict(desinstaller._trouves, {"n": (sur, doute)}), mock.patch.object(page, "ouvrir") as ouvrir:
            page.voir("n")
            page.restes._repondre("effacer")
        self.assertEqual(ouvrir.call_args.args[0], f"faire:effacer\tn\t{desinstaller.numeroter(sur[0])}")
        page.restes.fermer()

    def test_tout_selectionner_coche_tout_puis_rien(self):
        page = self.page()
        with mock.patch.dict(desinstaller._fiches, {"n": {"nom": "X"}}), mock.patch.dict(desinstaller._trouves, {"n": ([("service", "a")], [("service", "b")])}):
            page.voir("n")
            tous = list(page.restes.restes.items())
            page.restes._tout(tous)
            self.assertEqual(page.restes.coches, set(page.restes.restes))
            page.restes._tout(tous)
            self.assertEqual(page.restes.coches, set())
            page.restes.fermer()

    def test_vigie_reduite_les_restes_attendent_son_retour(self):
        page = self.page()
        with mock.patch.dict(desinstaller._fiches, {"n": {"nom": "X"}}), mock.patch.dict(desinstaller._trouves, {"n": ([("service", "a")], [])}):
            page.voir("n")
            page.update()
            self.racine.withdraw()
            fin = time.time() + 3
            while not page.restes.cachee and time.time() < fin:
                page.update()
            self.assertEqual((page.restes.finie, page.restes.state()), (False, "withdrawn"))
            self.racine.deiconify()
            fin = time.time() + 3
            while page.restes.cachee and time.time() < fin:
                page.update()
            self.assertEqual((page.restes.finie, page.restes.cachee), (False, False))
            page.restes.fermer()

        page = self.page()
        with mock.patch.dict(desinstaller._fiches, {"n": {"nom": "X"}}), mock.patch.dict(desinstaller._trouves, {"n": ([("service", "a")], [])}):
            page.voir("n")
            page.restes._repondre("retour")
            self.assertEqual(page.vue, "n")  # pas encore parti
            self.assertEqual([x[0] for x in page.restes.boutons.voulus], ["rester", "quitter"])
            self.assertIn("il reste 1", page.restes.sous_titre["text"].replace("\xa0", " "))
            page.restes._repondre("quitter")
        self.assertEqual((page.vue, page.restes), (None, None))


class Alertes(Ecran):
    def test_une_bulle_seulement_si_on_regarde_ailleurs(self):
        app = FausseApp()
        app._montrer_bulle = mock.Mock()
        page = PageDesinstaller(self.racine, app, "Désinstaller", lambda: None, 300)
        page.prevenir("fini")  # pas affichée : la personne ne la voit pas
        app._montrer_bulle.assert_called_once()

    def test_le_menu_suit_le_travail_en_cours(self):
        page = PageDesinstaller(self.racine, FausseApp(), "Désinstaller", lambda: None, 300)
        self.assertIsNone(page.analyse)
        page.debut_travail = 0.0
        self.assertGreater(page.analyse, 0)


if __name__ == "__main__":
    unittest.main()
