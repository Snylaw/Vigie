import tkinter as tk
import unittest
from unittest import mock

import dessin
from moteur import Mesure
from page_performances import Images


def px(n):
    return n


def mesure(t, net=10, box=5):
    return Mesure(t, box, [net, net], True, "Wi-Fi 5 GHz", 90)


class TestCadrans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.racine = tk.Tk()
        cls.racine.withdraw()
        dessin.preparer_polices(cls.racine)

    @classmethod
    def tearDownClass(cls):
        cls.racine.destroy()

    def test_barre_de_telechargement(self):
        clics = []
        b = dessin.Telechargement(tk.Frame(self.racine, bg=dessin.FOND), px, "Relancer", lambda: clics.append(1))
        allumes = lambda: sum(b.toile.itemcget(t, "fill") == dessin.COULEURS["ok"] for t in b.traits)

        def avancer(n):
            for _ in range(n):
                b._avancer()

        b.suivre("Vigie 9.9.9", 0.5)
        avancer(40)
        self.assertEqual((allumes(), b.part["text"], b.bouton), (18, "50 %", None))
        b.suivre("Vigie 9.9.9", 0.2)  # ne recule jamais
        b.suivre("prête", 1)
        avancer(5)
        self.assertFalse(b.pleine)
        avancer(30)
        self.assertEqual((allumes(), b.pleine, b.bouton), (len(b.traits), True, None))
        b.proposer()
        b.bouton.invoke()
        self.assertEqual(clics, [1])
        b.destroy()

    def test_barre_retiree_en_cours_de_route(self):
        """La connexion coupe pendant un téléchargement : rien ne reste en attente, sinon Tk ouvre une boîte d'erreur."""
        attentes = lambda: set(self.racine.tk.splitlist(self.racine.tk.call("after", "info")))
        avant = attentes()
        b = dessin.Telechargement(tk.Frame(self.racine, bg=dessin.FOND), px, "Relancer", None)
        b.suivre("Vigie 9.9.9", 0.5)
        b._avancer()
        self.assertEqual(len(attentes() - avant), 1)
        b.destroy()
        self.assertEqual(attentes() - avant, set())

    def test_barre_qui_se_remplit_seule(self):
        """Le bouton « Relancer » n'arrive qu'une fois la barre pleine à l'écran."""
        vus = []

        def regarder():
            vus.append((b.pleine, b.bouton is not None))
            if vus[-1] == (True, True) or len(vus) > 2000:
                self.racine.quit()
            else:
                self.racine.after(1, regarder)

        with mock.patch.object(dessin.Telechargement, "PAS_MS", 2):
            b = dessin.Telechargement(tk.Frame(self.racine, bg=dessin.FOND), px, "Relancer", None)
            b.suivre("Vigie 9.9.9", 1)
            b.proposer()
            regarder()
            self.racine.mainloop()
        self.assertEqual((vus[0], vus[-1], set(vus)), ((False, False), (True, True), {(False, False), (True, True)}))
        b.destroy()

    def test_chaque_seconde_garde_sa_place(self):
        c = dessin.Cadran(self.racine, px)
        # Des heures un peu irrégulières, puis 5 s sans mesure.
        for t in (100.0, 101.45, 102.51, 103.49, 108.5):
            c.ajouter(mesure(t))
        self.assertEqual([place for place, _ in c.traces], [0, 1, 2, 3, 8])

    def test_le_tour_ne_se_recouvre_pas(self):
        c = dessin.Cadran(self.racine, px)
        for t in range(500):
            c.ajouter(mesure(t))
        c.dessiner()
        self.assertEqual(len(c.traits), c.TOUR - c.VIDE)
        self.assertEqual(len({place % c.TOUR for place in c.traits}), c.TOUR - c.VIDE)
        self.assertEqual(c.derniere, 499)

    def test_couleurs(self):
        c = dessin.Cadran(self.racine, px)
        for t, (net, box) in enumerate(((10, 5), (None, 5), (400, 5), (130, 120))):
            c.ajouter(mesure(t, net, box))
        c.dessiner()
        self.assertEqual([x[1] for x in c.traits.values()], ["ok", "panne", "alerte", "alerte"])
        self.assertEqual([x[0] for x in c.traits.values()][1:3], [1, 1])

    def test_images_par_seconde(self):
        c = Images(self.racine, px)
        points = [mesure(t) for t in range(20)]
        serie = [100] * 20
        serie[5], serie[7] = 40, None
        c.montrer(points, serie, 100, "", "images par seconde")
        self.assertEqual([v[1] for v in c.traits.values()].count("alerte"), 1)
        self.assertEqual(len(c.traits), 19)
        points.append(mesure(20))
        c.vise = (100, 3)
        c.montrer(points, serie + [90], 100, "", "images par seconde")
        self.assertEqual((c.derniere, c.dit[0]), (1, 90))
        self.assertIsNotNone(c.vise)
        c.montrer(points, serie + [12], 100, "%", "carte graphique")
        self.assertIsNone(c.vise)  # la valeur survolée était en images par seconde
        self.assertNotIn("alerte", [v[1] for v in c.traits.values()])


if __name__ == "__main__":
    unittest.main()
