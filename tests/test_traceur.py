import tkinter as tk
import unittest

import traceur


class TestTraceur(unittest.TestCase):
    def test_se_trace_puis_ne_change_plus(self):
        """L'encre avance d'un bout à l'autre sans jamais reculer ; tracée, l'icône est entière."""
        forme, mou = traceur._forme("\uE7E8", "Segoe Fluent Icons", 16, 16)  # le bouton marche-arrêt : un arc et un trait
        if not forme:
            self.skipTest("police absente")
        self.assertEqual((min(t for *_, t in forme), max(t for *_, t in forme)), (0.0, 1.0))
        self.assertGreaterEqual(sum(t == 0 for *_, t in forme), 1)
        self.assertEqual(traceur.dessiner("\uE7E8", "Segoe Fluent Icons", 16, 16, "#4aa8ff", 0), b"")
        racine = tk.Tk()
        racine.withdraw()
        self.addCleanup(racine.destroy)
        vus = []
        for part in (0.3, 0.6, 1):
            image = tk.PhotoImage(master=racine, data=traceur.dessiner("\uE7E8", "Segoe Fluent Icons", 16, 16, "#4aa8ff", part))
            vus.append({(x, y) for x in range(16) for y in range(16) if not image.transparency_get(x, y)})
        self.assertTrue(vus[0] < vus[1] < vus[2])
        self.assertEqual(vus[2], {(i % 16, i // 16) for i, *_ in forme})

    def test_deux_formes_partent_ensemble(self):
        encre = [0] * 49
        for x, y in ((0, 0), (1, 0), (2, 0), (3, 0), (0, 5), (1, 5)):
            encre[7 * y + x] = 255
        quand, longueur = traceur._ordre(encre, 7)
        self.assertEqual((quand[0], quand[3], quand[35], quand[36], longueur), (0.0, 1.0, 0.0, 1.0, 3.0))
