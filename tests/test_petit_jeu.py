import time
import tkinter as tk
import unittest
from unittest import mock

import dessin
import petit_jeu
from attente import Attente


class TestJeu(unittest.TestCase):
    def setUp(self):
        self.racine = tk.Tk()
        self.addCleanup(self.racine.destroy)
        self.racine.geometry("700x600+-9000+0")
        dessin.preparer_polices(self.racine)
        for quoi, valeur in (("visible", lambda _: True),):
            p = mock.patch.object(petit_jeu.mouvement, quoi, valeur)
            p.start()
            self.addCleanup(p.stop)

    def jeu(self):
        x = petit_jeu.Jeu(self.racine, lambda n: n, 400, 200)
        x.pack()
        x.after_cancel(x.minuteur)  # les images avancent à la main
        return x

    def test_il_tire_seul_et_abat_un_bug(self):
        x = self.jeu()
        x.delete("bug", "tir")
        x.bugs.clear()
        x.nait(100, 100)
        x.attente, x.recharge = 99, 0
        x.viser(100)
        for _ in range(10):
            x.pas()
        self.assertEqual(x.score, 1)

    def test_vigie_se_change_en_vaisseau_avant_de_jouer(self):
        x = petit_jeu.Jeu(self.racine, lambda n: n, 400, 200, (60, 160, 36))
        x.after_cancel(x.minuteur)
        x.delete("bug", "tir")  # en test l'envol est immédiat : repartir de son milieu
        x.bugs.clear()
        x.vol, x.attente, x.recharge = 0.5, 0, 0
        x.pas()
        self.assertFalse(x.find_withtag("bug") + x.find_withtag("tir"))  # rien ne commence pendant l'envol
        x.vol = 1
        x.pas()
        self.assertTrue(x.find_withtag("bug") and x.find_withtag("tir"))

    def test_la_croix_quitte(self):
        quitte = []
        x = petit_jeu.Jeu(self.racine, lambda n: n, 400, 200, quitter=lambda: quitte.append(1))
        x._cliquer(mock.Mock(x=100, y=100))
        x.update_idletasks()
        self.assertEqual(quitte, [])
        x._cliquer(mock.Mock(x=395, y=5))
        x.update_idletasks()
        self.assertEqual(quitte, [1])
        x.destroy()

    def test_perdre_puis_rejouer(self):
        x = self.jeu()
        for _ in range(2000):
            x.pas()
        self.assertEqual((x.vies, x.minuteur), (0, None))  # plus rien ne tourne
        self.assertIn("Clique pour rejouer", x.itemcget(x.mot, "text"))
        x.recommencer()
        self.assertEqual((x.vies, x.score), (petit_jeu.VIES, 0))

    def test_en_pause_quand_on_ne_le_voit_pas(self):
        x = self.jeu()
        self.racine.update()
        avant = x.attente
        with mock.patch.object(petit_jeu.mouvement, "visible", lambda _: False):
            x.pas()
        self.assertEqual(x.attente, avant)

    def test_un_clic_sur_vigie_ouvre_le_jeu(self):
        a = Attente(self.racine, lambda n: n, 60, "Vérification…", time.monotonic() - 5)
        a.pack(fill="both", expand=True)
        for _ in range(200):
            self.racine.update()
            if a.passant:
                break
            self.racine.after(10)
        self.assertEqual(a.passant["cursor"], "hand2")
        self.assertFalse(getattr(a, "dessous", False))  # sinon mouvement le croit recouvert
        a.jouer()
        self.racine.update()
        self.assertTrue(a.jeu.winfo_ismapped())
        self.assertFalse(a.passant.winfo_ismapped())
        jeu = a.jeu
        a.finir()  # la vérification est terminée
        self.assertEqual((a.jeu, jeu.winfo_exists(), jeu.minuteur), (None, 0, None))


if __name__ == "__main__":
    unittest.main()
