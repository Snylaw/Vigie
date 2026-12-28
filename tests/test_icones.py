import struct
import sys
import tkinter as tk
import unittest
import zlib

import icones


class TestPng(unittest.TestCase):
    def points(self, *points):
        """Ce que l'image donne à lire : rouge, vert, bleu et opacité de chaque point."""
        cote = round(len(points) ** 0.5)
        x = icones.png(b"".join(map(bytes, points)), cote)
        taille = struct.unpack(">I", x[33:37])[0]
        lignes = zlib.decompress(x[41 : 41 + taille])
        return [tuple(lignes[y * (4 * cote + 1) + 1 + 4 * i :][:4]) for y in range(cote) for i in range(cote)]

    def test_couleurs(self):
        """Windows donne le bleu d'abord, et des couleurs déjà assombries par la transparence."""
        self.assertEqual(self.points((1, 2, 3, 255), (50, 0, 100, 128), (9, 9, 9, 0), (0, 0, 0, 255)), [(3, 2, 1, 255), (199, 0, 99, 128), (0, 0, 0, 0), (0, 0, 0, 255)])

    def test_vieille_icone(self):
        """Sans aucune opacité, elle est pleine, pas invisible."""
        self.assertEqual(self.points((1, 2, 3, 0)), [(3, 2, 1, 255)])


class TestCePc(unittest.TestCase):
    """Sur le vrai PC, en lecture seule."""

    def test_un_programme(self):
        x = icones.lire(sys.executable, 24)
        racine = tk.Tk()
        self.addCleanup(racine.destroy)
        racine.withdraw()
        image = tk.PhotoImage(master=racine, data=x)
        self.assertEqual((image.width(), image.height()), (24, 24))

    def test_rien_a_montrer(self):
        for source in (r"C:\absent\rien.exe", "paquet:Absent.Rien", "paquet:", "n'importe quoi"):
            self.assertEqual(icones.lire(source, 24), b"", source)

    def test_logiciels(self):
        for nom, fichier in icones.des_logiciels().items():
            self.assertTrue(nom and fichier)
            self.assertNotRegex(fichier, r'^"|,-?\d+$')


if __name__ == "__main__":
    unittest.main()
