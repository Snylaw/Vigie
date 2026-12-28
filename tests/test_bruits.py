"""Les deux petits sons. Rien ne se joue : ce qui partirait vers Windows est noté."""

import unittest
from array import array
from unittest import mock

import bruits


class TestBruits(unittest.TestCase):
    def setUp(self):
        self.joues = []
        for quoi in (mock.patch.object(bruits.mouvement, "COUPE", False), mock.patch.object(bruits, "_jouer_de_windows", lambda son, _, options: self.joues.append((son, options)))):
            quoi.start()
            self.addCleanup(quoi.stop)

    def fort(self, son):
        return max(map(abs, array("h", son[son.index(b"data") + 8 :])))

    def test_coupes_un_par_un(self):
        with mock.patch.object(bruits, "FINI", False):
            bruits.fini()
            bruits.cran()
        self.assertEqual(len(self.joues), 1)
        with mock.patch.object(bruits, "CRAN", False):
            bruits.cran()
            self.assertEqual(len(self.joues), 1)
            bruits.essayer("cran")  # le bouton « Écouter », même coupé
        self.assertEqual(len(self.joues), 2)

    def test_volume(self):
        """Au milieu, le fichier tel quel ; du plus bas au plus haut, toujours un peu plus fort, sans jamais saturer ni changer de durée."""
        for nom in ("fini.wav", "cran.wav"):
            sons = [bruits._charger(nom, v) for v in range(1, bruits.VOLUME_MAX + 1)]
            forces = [self.fort(x) for x in sons]
            self.assertEqual(sons[bruits.VOLUME_DU_FICHIER - 1], (bruits.RESSOURCES / nom).read_bytes())
            self.assertEqual((forces, len({len(x) for x in sons})), (sorted(set(forces)), 1))
            self.assertLess(forces[-1], 32767)


if __name__ == "__main__":
    unittest.main()
