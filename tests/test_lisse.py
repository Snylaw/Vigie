import tkinter as tk
import unittest

from lisse import Planche


class TestPlanche(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.racine = tk.Tk()
        cls.racine.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.racine.destroy()

    def test_couleurs_et_tailles(self):
        # Des tailles dont l'en-tête n'a pas la même longueur : un octet de travers changerait les couleurs.
        for largeur, hauteur in ((8, 9), (40, 9), (100, 38), (560, 1000)):
            with self.subTest(taille=(largeur, hauteur)):
                p = Planche(largeur, hauteur, "#102030")
                p.rectangle(0, 0, largeur, hauteur, 2, "#ff9d5c")
                photo = p.vers()
                self.assertEqual((photo.width(), photo.height()), (largeur, hauteur))
                for x, y in ((4, 4), (largeur - 4, hauteur - 5)):
                    self.assertEqual(photo.get(x, y), (0xFF, 0x9D, 0x5C))

    def test_contour(self):
        fond, trait = (0x10, 0x20, 0x30), (0xFF, 0x9D, 0x5C)
        p = Planche(40, 30, "#102030")
        p.contour(4, 5, 32, 20, 3, "#ff9d5c", 2)
        photo = p.vers()
        for x, y in ((20, 5), (20, 6), (20, 23), (20, 24), (4, 15), (5, 15), (34, 15), (35, 15)):
            self.assertEqual(photo.get(x, y), trait, (x, y))
        for x, y in ((20, 4), (20, 7), (20, 15), (20, 25), (3, 15), (6, 15), (36, 15), (4, 5)):  # ni dedans, ni dehors, ni au coin
            self.assertEqual(photo.get(x, y), fond, (x, y))

    def test_contour_en_tirets(self):
        p = Planche(200, 40, "#000000")
        p.contour(0, 0, 200, 40, 8, "#ffffff", 1, tirets=5)
        photo = p.vers()
        rangee = [photo.get(x, 0)[0] > 127 for x in range(20, 180)]
        self.assertTrue(70 <= sum(rangee) <= 90, sum(rangee))  # autant de traits que de vides
        changements = sum(a != b for a, b in zip(rangee, rangee[1:], strict=False))
        self.assertTrue(30 <= changements <= 34, changements)  # tous les 5 pixels

    def test_reprend_la_meme_image(self):
        p = Planche(18, 12, "#102030")
        self.assertEqual(p.largeur, 20)  # arrondie au multiple de 4
        photo = p.vers()
        self.assertEqual(photo.get(19, 11), (0x10, 0x20, 0x30))
        p.effacer("#f1eee6")
        self.assertIs(p.vers(photo), photo)
        self.assertEqual(str(photo.cget("data")), "")  # Tk n'en garde pas une copie de plus
        self.assertEqual(photo.get(0, 0), (0xF1, 0xEE, 0xE6))
        p.fermer()
        p.fermer()


if __name__ == "__main__":
    unittest.main()
