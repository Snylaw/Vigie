"""La visite guidée : une seule fois, jusqu'au bout, et toujours d'accord avec les écrans qu'elle montre."""

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import mouvement
import test_interface
import visite


class TestVisite(unittest.TestCase):
    setUp_, fausse, fausse_veille, ouvrir = (getattr(test_interface.TestFenetre, x) for x in ("setUp", "fausse", "fausse_veille", "ouvrir"))

    def setUp(self):
        avant, mouvement.COUPE = mouvement.COUPE, True
        self.addCleanup(setattr, mouvement, "COUPE", avant)
        self.setUp_()
        self.journal.regler("visite", "")

    def commencer(self):
        f = self.ouvrir()
        f._remplir = lambda *_: None  # aucune vraie analyse
        f._accueillir()
        f.update()
        return f

    def avancer(self, f, sens=1):
        """D'une étape, une fois que Vigie a tout dit."""
        v = f.visite
        while not v.guide.derniere:
            v.guide.suivante()
        v.avancer(sens)
        f.update()

    def test_une_seule_fois(self):
        f = self.commencer()
        while f.visite:
            self.assertNotIn("visite", self.journal.reglages())  # retenue à la fin seulement
            self.avancer(f)
        self.assertIsNone(f.visite)
        self.assertEqual(self.journal.reglages()["visite"], "vue")
        f._accueillir()
        self.assertIsNone(f.visite)
        f.visiter()  # depuis Paramètres
        self.assertEqual(f.visite.rang, 0)

    def test_seuls_les_boutons(self):
        """Ni un clic à côté, ni une touche, ne coupent Vigie avant ses boutons."""
        f = self.commencer()
        v = f.visite
        v.avancer()
        self.assertEqual((v.rang, v.guide.rang), (0, 0))
        while not v.guide.derniere:
            v.guide.suivante()
        for rang in range(3):
            v._cliquer(5, 5)
            v._cliquer(f.winfo_width() / 2, f.winfo_height() / 2 - 60)
            self.assertEqual(v.rang, rang)
            x, y = next(g + l / 2 for cle, g, l in v.guide._boutons() if cle == "suite"), v.guide._haut_des_boutons() + 5
            v._cliquer(x, y)
            f.update()
            self.assertEqual(v.rang, rang + 1)
            while not v.guide.derniere:
                v.guide.suivante()

    def test_clic_droit(self):
        """Il finit la phrase en cours, sans passer à la suivante."""
        f = self.commencer()
        g = f.visite.guide
        with mock.patch.object(visite, "animer"):  # la phrase reste en route
            g._parler("Bonjour toi", "")
        g.dit = "Bon"
        f.visite.event_generate("<Button-3>")
        self.assertEqual((g.dit, g.parle, g.rang, f.visite.rang), ("Bonjour toi", False, 0, 0))
        g.tout_dire = self.fail  # plus rien à finir
        f.visite.event_generate("<Button-3>")

    def test_reprend_ou_elle_en_etait(self):
        f = self.commencer()
        self.avancer(f)
        self.avancer(f)
        f.cacher()
        self.assertIsNone(f.visite)
        f.deiconify()
        f.update()
        f._accueillir()
        self.assertEqual(f.visite.rang, 2)
        self.avancer(f, -1)
        self.assertEqual(f.visite.rang, 1)

    def test_montre_ce_qui_existe(self):
        """Chaque écran, chaque nom cité et chaque endroit éclairé sont vraiment dans Vigie."""
        f = self.ouvrir()
        noms = {ligne[2] for menu in (f.menu, f.pied) for ligne in menu.lignes.values()} | {f.bouton_test["text"], f.bouton_lag["text"]}
        for etape in visite.ETAPES:
            with self.subTest(etape.texte[0][0]):
                self.assertIn(etape.ecran, f.ecrans)
                textes = [ligne for x, _ in etape.texte for ligne in x.split("\n")]
                self.assertLessEqual(set(re.findall("« (.+?) »", " ".join(textes))), noms)
                self.assertTrue(all(len(x) <= 40 for x in textes), "personne ne lit un long texte")
                if etape.ou and (zone := etape.ou(f)):
                    x, y, l, h, _ = zone
                    self.assertTrue(l > 0 and h > 0 and x >= -8 and y >= -8 and x + l <= f.winfo_width() + 8 and y + h <= f.winfo_height() + 8, zone)

    def test_la_croix_qui_arrete(self):
        """Pour qui a choisi que la croix arrête Vigie, l'étape qui dit le contraire est sautée."""
        self.journal.regler("croix", "quitter")
        f = self.ouvrir()
        self.assertNotIn(visite._croix, [e.ou for e in visite.etapes(f)])


if __name__ == "__main__":
    unittest.main()
