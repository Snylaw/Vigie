import unittest
from collections import Counter

from programmes import INCONNU, Programmes


class Designation(unittest.TestCase):
    def setUp(self):
        self.p = Programmes()
        self.p.noms = {x: x for x in ("discord", "chrome", "steam")}

    def test_envoi(self):
        self.assertEqual(self.p.designer(Counter(discord=3.5, chrome=0.1), 0.2, 3.6), ("discord", 3.5))

    def test_presque_rien(self):
        self.assertIsNone(self.p.designer(Counter(discord=0.2), 0.3, 0.2))

    def test_telechargement_classique_malgre_un_partage_d_ecran(self):
        for _ in range(60):
            self.p.designer(Counter(discord=3.5, steam=0.1), 0.2, 3.6)
        self.assertEqual(self.p.designer(Counter(discord=3.6, steam=3.0), 50, 4), ("sans doute steam", 50))

    def test_un_gros_envoi_ne_masque_pas_le_telechargement_suivant(self):
        for _ in range(9):
            self.p.designer(Counter(steam=17.3), 0.3, 20)
        self.p.designer(Counter(discord=3.5), 0.2, 3.6)
        self.assertEqual(self.p.designer(Counter(discord=2.8, steam=2.9), 50, 3), ("sans doute steam", 50))

    def test_non_identifie(self):
        self.assertEqual(self.p.designer(Counter(), 60, 1), (INCONNU, 60))
        self.assertEqual(self.p.designer(Counter(chrome=0.1), 1, 20), (INCONNU, 20))

    def test_compteurs_remis_a_zero(self):
        self.assertIsNone(self.p.designer(Counter(chrome=1), 26000, 17000))


if __name__ == "__main__":
    unittest.main()
