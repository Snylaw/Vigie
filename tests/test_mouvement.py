"""Les animations, avec une horloge simulée ou une fenêtre hors de l'écran."""

import tkinter as tk
import unittest
from unittest import mock

import mouvement
from mouvement import adoucir, animer, entre


class TestCourbe(unittest.TestCase):
    def test_adoucir(self):
        points = [adoucir(x / 50) for x in range(51)]
        self.assertAlmostEqual(points[0], 0, 2)
        self.assertEqual(points[-1], 1)
        self.assertEqual(points, sorted(points))
        self.assertGreater(adoucir(0.3), 0.7)  # part vite, se pose doucement

    def test_entre(self):
        self.assertEqual(entre(10, 20, 0.5), 15)
        self.assertEqual(entre("#000000", "#ff8000", 0.5), "#804000")
        self.assertEqual(entre([0, "#000000"], [10, "#ffffff"], 1), [10, "#ffffff"])


class TestSansAnimation(unittest.TestCase):
    def test_succeder_fait_quand_meme_le_changement(self):
        racine, faits = tk.Tk(), []
        self.addCleanup(racine.destroy)
        with mock.patch.object(mouvement, "COUPE", True):
            mouvement.succeder(racine, lambda: faits.append(1))
        self.assertEqual(faits, [1])


class TestAnimer(unittest.TestCase):
    def setUp(self):
        self.x = tk.Tk()
        self.addCleanup(self.x.destroy)
        self.x.geometry("200x200+-9000+0")
        self.x.update()
        self.x.after = lambda *_: None  # l'horloge n'avance qu'avec battre()
        self.x.valeur, self.vues, self.temps = 0.0, [], 100.0
        for quoi in (mock.patch.object(mouvement.time, "perf_counter", lambda: self.temps), mock.patch.object(mouvement._dwm, "DwmFlush", lambda: None)):
            quoi.start()
            self.addCleanup(quoi.stop)

    def dessiner(self):
        self.vues.append(self.x.valeur)

    def battre(self, s):
        self.temps += s
        mouvement._horloge(self.x)._battre()

    def test_sans_animation(self):
        """Animations coupées dans Windows, ou fenêtre cachée : la valeur arrive tout de suite, une seule fois."""
        fin = mock.Mock()
        with mock.patch.object(mouvement, "permis", lambda _: False):
            animer(self.x, "valeur", 1.0, self.dessiner, fin=fin)
            animer(self.x, "valeur", 1.0, self.dessiner)
        self.assertEqual((self.vues, fin.call_count, mouvement.en_route(self.x, "valeur")), ([1.0], 1, False))

    def test_en_route(self):
        """Elle avance, change d'avis sans saut, puis s'arrête pile."""
        fin = mock.Mock()
        with mock.patch.object(mouvement, "permis", lambda _: True):
            animer(self.x, "valeur", 1.0, self.dessiner, 0.2, fin)
            self.battre(0)
            self.battre(0.05)
            ici = self.x.valeur
            self.assertTrue(0 < ici < 1)
            animer(self.x, "valeur", 0.0, self.dessiner, 0.2)
            self.battre(0)
            self.assertAlmostEqual(self.x.valeur, ici, 2)
            self.battre(1)
        self.assertEqual((self.x.valeur, fin.called, mouvement.en_route(self.x, "valeur")), (0.0, False, False))

    def test_images_par_seconde(self):
        """60 au choix : sur un écran à 165, une image sur deux ou trois, 60 en moyenne ; toutes, le temps d'une comparaison ; aucune animation à 0."""
        attentes = []

        def ecran():
            attentes.append(1)
            self.temps += 1 / 165

        with mock.patch.object(mouvement, "IMAGES", 60), mock.patch.object(mouvement._dwm, "DwmFlush", ecran):
            h, debut = mouvement._horloge(self.x), self.temps
            for _ in range(120):
                h._attendre()
            self.assertAlmostEqual(120 / (self.temps - debut), 60, delta=1)
            mouvement.liberer(self.x, True)
            attentes.clear()
            h._attendre()
            self.assertEqual(len(attentes), 1)
        with mock.patch.object(mouvement, "COUPE", False), mock.patch.object(mouvement, "windows_en_veut", lambda: True):
            self.assertTrue(mouvement.animations())
            with mock.patch.object(mouvement, "IMAGES", 0):
                self.assertFalse(mouvement.animations())

    def test_une_ratee_n_arrete_pas_les_autres(self):
        self.x.autre, self.x.report_callback_exception = 0.0, mock.Mock()
        with mock.patch.object(mouvement, "permis", lambda _: True):
            animer(self.x, "autre", 1.0, mock.Mock(side_effect=ValueError), 0.2)
            animer(self.x, "valeur", 1.0, self.dessiner, 0.2)
            self.battre(0)
            self.battre(1)
        self.assertEqual((self.x.valeur, self.x.report_callback_exception.call_count), (1.0, 1))

    def test_defile(self):
        """Ce qui est dans une zone qui défile attend ; ce qui est à côté, non. Relancée, l'animation ne perd pas d'image."""
        h, zone = mouvement._horloge(self.x), tk.Frame(self.x)
        dedans, dehors = tk.Frame(zone), tk.Frame(self.x)
        h.lancer((zone, "haut"), mouvement._Animation(mock.Mock(), 1, None))
        self.assertEqual((mouvement.defile(dedans), mouvement.defile(dehors)), (True, False))

    def test_une_fin_ratee_n_arrete_pas_l_horloge(self):
        """Ni un écran détruit pendant qu'il arrive : sa photo s'en va."""
        h, fermee, autre = mouvement._horloge(self.x), mock.Mock(), tk.Frame(self.x)
        h.lancer((autre, "scene"), mouvement._Animation(mock.Mock(), 1, fermee))
        h.lancer((self.x, "a"), mouvement._Animation(mock.Mock(), 1e-9, mock.Mock(side_effect=ValueError)))
        autre.destroy()
        with mock.patch.object(self.x._root(), "report_callback_exception") as dit:
            self.battre(0)
            self.battre(1)
        dit.assert_called_once()
        fermee.assert_called_once()
        self.assertEqual((h.cours, h.bat), ({}, False))

    def test_deplier(self):
        cadre, poser, ranger = tk.Frame(self.x), mock.Mock(), mock.Mock()
        mouvement.deplier(cadre, True, poser, ranger)
        self.assertEqual((poser.call_count, ranger.call_count), (1, 0))
        mouvement.deplier(cadre, False, poser, ranger)
        self.assertEqual((poser.call_count, ranger.call_count), (1, 1))

    def test_axe(self):
        """Ce qui est rempli : tout, sans trou ni recouvrement, sauf un texte, qui garde sa taille. Rien ne vient de ce que la photo ne montre pas."""
        for facon, voulu, long, attendu in (
            ("etirer", 150, 100, [(0, 150, 0, 100)]),
            ("gauche", 80, 100, [(0, 80, 0, 80)]),
            ("droite", 150, 100, [(50, 100, 0, 100)]),
            ("centre", 150, 100, [(25, 100, 0, 100)]),
            ("bouts", 150, 100, [(0, 80, 0, 80), (80, 50, 79, 1), (130, 20, 80, 20)]),
            ("bouts", 70, 100, [(0, 50, 0, 50), (50, 20, 80, 20)]),
        ):
            self.assertEqual(mouvement._axe(facon, voulu, long, (0, long), 20), attendu, (facon, voulu))
        self.assertEqual(mouvement._axe("gauche", 100, 100, (30, 90)), [(30, 60, 30, 60)])
        self.assertEqual(mouvement._axe("etirer", 0, 0, (0, 200), 0, (2, 100), 120), [(0, 100, 0, 100), (120, 100, 100, 100)])

    def pliable(self):
        """Un menu de 60 ou 20 points, et une page avec un bouton calé à droite et un texte à gauche."""
        menu, page = tk.Frame(self.x), tk.Frame(self.x)
        bouton, texte = tk.Label(page, text="a"), tk.Label(page, text="b", anchor="w")
        bouton.pack(side="right")
        texte.pack(fill="x")
        ranger = mock.Mock(side_effect=lambda: (menu.place(x=0, y=0, width=self.large, relheight=1), page.place(x=self.large, y=0, relwidth=1, width=-self.large, relheight=1)))
        self.large = 60
        ranger()
        self.x.update()
        ranger.reset_mock()
        for quoi in (mock.patch.object(mouvement, "permis", lambda _: True), mock.patch.object(mouvement, "devant", lambda _: True)):
            quoi.start()
            self.addCleanup(quoi.stop)

        def plier(vers):
            de, self.large = self.large, vers
            mouvement.plier(self.x, page, de, vers, ranger)

        return plier, page, bouton, ranger

    def muette(self, page):
        return not mouvement._u.GetWindowLongW(page.winfo_id(), -16) & 0x10000000

    def test_plier(self):
        """La page s'allonge avec le menu, sans se peindre avant la fin ; son bord droit ne bouge pas."""
        plier, page, bouton, ranger = self.pliable()
        plier(20)
        self.assertTrue(self.muette(page))
        for _ in range(mouvement.REPRISES + 1):
            self.battre(0)
        rideau = self.x.rideau
        pieces = {p.places: p for p in rideau.pieces}
        corps = next(p for places, p in pieces.items() if [x[0] for x in places] == [20, 60])
        self.assertEqual([corps.ici(part)[0::2] for part in (0, 0.5, 1)], [(20, 200), (40, 200), (60, 200)])
        droite = next(p for p in rideau.pieces if p.places[0] == p.places[1] and p.places[0][2] == 200)
        self.assertTrue(droite.fixe)
        self.battre(1)  # tout est en place : la vraie page se peint sous la photo, qui s'efface
        self.assertEqual((self.muette(page), mouvement.occupe(self.x), page.winfo_x()), (False, True, 20))
        for _ in range(mouvement.REPRISES + 1):
            self.battre(0)
        self.battre(1)
        self.assertEqual((mouvement.occupe(self.x), self.x.rideau, ranger.call_count), (False, None, 1))

    def test_saute(self):
        """Seul ce qui change de rangée saute, avec ce qu'il porte. Une petite icône suit sa carte, même loin."""
        def piece(x, parent, *places):
            return mouvement._Piece(x, parent, [(p, None) for p in places], (0, 0, 500, 500))

        cadre = tk.Frame(self.x)
        carte = piece(cadre, None, (0, 0, 300, 100), (100, 60, 300, 160))
        self.assertFalse(carte.saute)
        self.assertFalse(piece(tk.Label(cadre), carte, (10, 10, 20, 20), (110, 70, 120, 80)).saute)
        self.assertFalse(piece(tk.Label(cadre), carte, (290, 90, 300, 100), (290, 150, 300, 160)).saute)
        bouton = piece(cadre, carte, (200, 10, 280, 40), (110, 110, 190, 140))
        self.assertTrue(bouton.saute)
        self.assertEqual([bouton.ici(part)[:2] for part in (0, 0.4, 0.6, 1)], [(200, 10), (240, 34), (70, 86), (110, 110)])
        self.assertTrue(piece(tk.Label(cadre), bouton, (210, 15, 220, 25), (120, 115, 130, 125)).saute)

    def test_plier_demi_tour(self):
        """Il repart d'où il est, et ne remet en page qu'à la fin. Interrompu, tout est quand même à sa place."""
        plier, page, _, ranger = self.pliable()
        plier(20)
        for _ in range(mouvement.REPRISES + 1):
            self.battre(0)
        self.battre(0.05)
        ou = self.x.rideau.bord
        self.assertTrue(20 < ou < 60)
        plier(60)
        self.assertEqual((ranger.call_count, self.x.rideau.bord), (1, ou))
        mouvement.finir(self.x)
        self.assertEqual((ranger.call_count, page.winfo_x(), self.muette(page), mouvement.occupe(self.x), self.x.rideau), (2, 60, False, False, None))

    def test_plier_prevu(self):
        """Survolé, le bouton a déjà fait la mise en page d'arrivée, et l'a défaite : au clic, il n'y a plus qu'à bouger."""
        plier, page, _, ranger = self.pliable()

        def ranger_a(large):
            self.large = large
            ranger()

        def prevoir():
            mouvement.prevoir_le_pli(self.x, page, 20, lambda: ranger_a(20), lambda: ranger_a(60))

        prevoir()
        mouvement.finir(self.x)
        self.assertEqual((ranger.call_count, page.winfo_x(), self.muette(page)), (2, 60, False))
        prevoir()  # déjà prêt
        self.assertEqual(ranger.call_count, 2)
        plier(20)
        self.assertEqual((ranger.call_count, len(self.x.rideau.photos)), (2, 2))
        for _ in range(2):  # le menu se plie, puis la photo s'efface
            for _ in range(mouvement.REPRISES + 1):
                self.battre(0)
            self.battre(1)
        self.assertEqual((ranger.call_count, page.winfo_x(), self.muette(page), self.x.rideau), (3, 20, False, None))
        self.assertIsNone(mouvement._pli_prevu(self.x, page, 20))
        self.assertIsNotNone(mouvement._pli_prevu(self.x, page, 60))  # le chemin inverse est connu
        self.x.geometry("220x200")
        self.x.update()
        self.assertIsNone(mouvement._pli_prevu(self.x, page, 60))  # plus à la bonne taille

    def test_plier_rate(self):
        """Une erreur en route, ou dans la mise en page : la page se voit quand même."""
        plier, page, _, ranger = self.pliable()
        self.x.report_callback_exception = mock.Mock()
        with mock.patch.object(mouvement._Rideau, "composer", side_effect=ValueError):
            plier(20)
            for _ in range(mouvement.REPRISES + 1):
                self.battre(0)
        self.assertEqual((self.x.report_callback_exception.call_count, self.muette(page)), (1, False))
        mouvement.finir(self.x)
        ranger.side_effect = ValueError
        with self.assertRaises(ValueError):
            plier(60)
        self.assertEqual((self.muette(page), self.x.rideau, mouvement.occupe(self.x)), (False, None, False))

    def test_pile(self):
        """Rien n'est retiré de l'écran. Ceux du dessous gardent leur taille jusqu'à ajuster(), n'animent rien, et la touche Tab les saute."""
        zone = tk.Frame(self.x, width=160, height=100)
        zone.place(x=0, y=0)
        self.x.update()
        pile, pages = mouvement.Pile(zone, 10, 5), [tk.Frame(zone) for _ in range(2)]
        champs = [tk.Entry(p) for p in pages]
        for champ in champs:
            champ.pack()
        for page in pages:
            pile.montrer(page)
        self.x.update()
        taille = lambda p: (p.winfo_width(), p.winfo_height(), p.winfo_ismapped())
        self.assertEqual([taille(p) for p in pages], [(140, 95, 1)] * 2)
        self.assertEqual([mouvement.visible(p) for p in pages], [False, True])
        zone.configure(width=190)
        self.x.update()
        self.assertEqual([taille(p)[0] for p in pages], [140, 170])
        self.assertEqual([pile.ajuster(), pile.ajuster()], [True, False])
        self.x.update()
        self.assertEqual(taille(pages[0])[0], 170)
        mouvement.sauter_les_dessous(self.x, [pile])
        self.assertEqual([bool(int(self.x.tk.call("::tk::FocusOK", x))) for x in champs], [False, True])

    def test_photo_sans_ce_qui_depasse(self):
        """Ce qui sort de la fenêtre n'est pas photographié : la photo y serait noire, et posée hors d'elle."""
        long = tk.Frame(self.x, width=100, height=900)
        long.place(x=0, y=50)
        self.x.update()
        bas = self.x.winfo_rooty() + self.x.winfo_height()
        self.assertEqual(mouvement.en_vue(long)[3], bas)
        with mock.patch.object(mouvement, "permis", lambda _: True), mock.patch.object(mouvement, "devant", lambda _: True):
            scene = mouvement._scene(long)
        self.addCleanup(scene.fermer)
        self.assertEqual(scene.h, self.x.winfo_height() - 50)

    def test_remplacer(self):
        """Le contenu refait arrive en douceur, plus haut ou plus court, avec plus ou moins de blocs."""
        cadre = tk.Frame(self.x)
        cadre.pack(fill="x")

        def garnir(*hauteurs):
            for x in cadre.winfo_children():
                x.destroy()
            for h in hauteurs:
                tk.Frame(cadre, width=200, height=h).pack(fill="x", pady=2)

        garnir(40, 80)
        self.x.update()
        with mock.patch.object(mouvement, "permis", lambda _: True), mock.patch.object(mouvement, "devant", lambda _: True):
            for hauteurs in ((60, 30, 20), (50,)):
                mouvement.remplacer(self.x, cadre, lambda: garnir(*hauteurs), -1)
                self.assertEqual([x.winfo_reqheight() for x in cadre.winfo_children()], list(hauteurs))
                for _ in range(mouvement.REPRISES + 1):
                    self.battre(0)
                self.assertTrue(mouvement.occupe(self.x))
                self.battre(1)
                self.assertFalse(mouvement.occupe(self.x))

    def test_deplier_plus_haut_que_la_fenetre(self):
        """Le mouvement ne porte que sur ce qui se voit : sinon tout serait découvert en un clin d'œil."""
        colonne = tk.Frame(self.x)
        colonne.pack(fill="x")
        cadre = tk.Frame(colonne, width=200, height=3000)
        self.x.update()
        with mock.patch.object(mouvement, "permis", lambda _: True), mock.patch.object(mouvement, "devant", lambda _: True), mock.patch.object(mouvement, "jouer") as jouer:
            mouvement.deplier(cadre, True, lambda: cadre.pack(fill="x"), cadre.pack_forget)
        _, scene, composer = jouer.call_args.args[:3]
        self.addCleanup(scene.fermer)
        long = composer.__closure__[composer.__code__.co_freevars.index("long")].cell_contents
        self.assertLessEqual(long, scene.h)

    def test_scene(self):
        """La photo passe par-dessus la fenêtre, puis s'en va avec ses images. Une erreur dans le changement ne la laisse pas là."""
        changer, suivi = mock.Mock(), []
        with mock.patch.object(mouvement, "permis", lambda _: True), mock.patch.object(mouvement, "devant", lambda _: True):
            mouvement.fondre(self.x, changer, 0.2, monte=10, pendant=suivi.append)
            self.assertTrue(changer.called and mouvement.occupe(self.x))
            for _ in range(mouvement.REPRISES + 1):
                self.battre(0)
            self.battre(1)
            self.assertFalse(mouvement.occupe(self.x))
            self.assertEqual((suivi[-1], suivi), (1.0, sorted(suivi)))
            with mock.patch.object(mouvement.Scene, "fermer", autospec=True) as fermer, self.assertRaises(ValueError):
                mouvement.fondre(self.x, mock.Mock(side_effect=ValueError))
            self.assertTrue(fermer.called)
            self.assertFalse(mouvement._horloge(self.x).photographie)
