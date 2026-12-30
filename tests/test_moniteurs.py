import unittest

import moniteurs
from moniteurs import DERNIER, SOURIS, Moniteur

GAUCHE = Moniteur(r"\\.\DISPLAY2", (-1920, 0, 0, 1080), (-1920, 0, 0, 1040), False)
MILIEU = Moniteur(r"\\.\DISPLAY1", (0, 0, 2560, 1440), (0, 0, 2560, 1400), True)
ECRANS = [GAUCHE, MILIEU]
TAILLE = 1160, 830


class TestMoniteurs(unittest.TestCase):
    def test_les_ecrans_de_ce_pc(self):
        ecrans = moniteurs.liste()
        self.assertEqual(sum(m.principal for m in ecrans), 1)
        self.assertEqual(ecrans, sorted(ecrans, key=lambda m: m.zone[:2]))
        self.assertIsNotNone(moniteurs.sous(moniteurs.souris(), ecrans))

    def test_l_ecran_prevu(self):
        for choix, point, voulu in (
            ({}, (-5, 5), MILIEU),  # sans choix : le principal
            ({"fenetre": GAUCHE.nom}, (5, 5), GAUCHE),
            ({"fenetre": r"\\.\DISPLAY9"}, (-5, 5), MILIEU),  # débranché
            ({"fenetre": SOURIS}, (-5, 5), GAUCHE),
            ({"fenetre": SOURIS}, (9999, 9999), MILIEU),
            ({"fenetre": DERNIER, "fenetre_xy": "-1500 100"}, (5, 5), GAUCHE),
            ({"fenetre": DERNIER, "fenetre_xy": "rien"}, (5, 5), MILIEU),
            ({"fenetre": DERNIER}, (5, 5), MILIEU),
        ):
            self.assertEqual(moniteurs.prevu(choix, ECRANS, point), voulu, choix)

    def test_ou_la_fenetre_se_pose(self):
        self.assertEqual(moniteurs.coin({"fenetre": GAUCHE.nom}, TAILLE, ECRANS, (0, 0)), (-1540, 105))
        self.assertEqual(moniteurs.coin({"fenetre": DERNIER, "fenetre_xy": "-1700 40"}, TAILLE, ECRANS, (0, 0)), (-1700, 40))  # exactement là
        self.assertEqual(moniteurs.coin({"fenetre": DERNIER, "fenetre_xy": "-9000 40"}, TAILLE, ECRANS, (0, 0)), (700, 285))  # l'écran n'est plus là
        self.assertEqual(moniteurs.centre((0, 0, 800, 600), TAILLE), (0, 0))  # plus grande que l'écran : sa barre de titre reste

    def test_de_quel_cote(self):
        dessus = Moniteur("h", (0, -1080, 1920, 0), (0, -1080, 1920, 0), False)
        self.assertEqual([moniteurs.situation(m, [*ECRANS, dessus]) for m in (GAUCHE, MILIEU, dessus)], ["à gauche du principal", "le principal", "au-dessus du principal"])


if __name__ == "__main__":
    unittest.main()
