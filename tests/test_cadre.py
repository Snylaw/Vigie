"""La barre de titre de Vigie : ce que Windows y touche, ses boutons, et celle de Windows quand elle ne peut pas s'installer."""

import ctypes
import gc
import sys
import time
import tkinter as tk
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import cadre
import dessin

HAUT, BOUTON, BORD = 40, 44, 5
RIEN, BARRE, REDUIRE, AGRANDIR, HAUT_, COIN_G, COIN_D, FERMER = 1, 2, 8, 9, 12, 13, 14, 20

cadre._u.SendMessageW.argtypes, cadre._u.SendMessageW.restype = (ctypes.c_void_p, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t), ctypes.c_ssize_t


class TestCadre(unittest.TestCase):
    def setUp(self):
        faux = mock.patch.object(cadre, "gc")  # tester.py règle déjà le vrai
        self.gc = faux.start()
        self.addCleanup(faux.stop)
        self.addCleanup(gc.collect)
        self.r = tk.Tk()
        self.addCleanup(self.r.destroy)
        self.r.update_idletasks()
        self.c = cadre.installer(self.r, HAUT, BOUTON, BORD)
        self.r.geometry("600x400+-9000+0")
        self.r.update()

    def toucher(self, x, y, h=None):
        ici = self.c._origine()
        return self.envoyer(0x84, 0, x + ici.x, y + ici.y, h)

    def envoyer(self, message, w, x=0, y=0, h=None):
        return cadre._u.SendMessageW(h or self.c.h, message, w, (y & 0xFFFF) << 16 | x & 0xFFFF)

    def test_la_page_monte_jusqu_en_haut(self):
        """Tk et Windows sont d'accord sur la taille, même après l'avoir changée : la fenêtre ne grandit pas toute seule."""
        for taille in ("600x400", "700x500", "700x500"):
            self.r.geometry(taille)
            self.r.update()
            fenetre, page = wintypes.RECT(), wintypes.RECT()
            cadre._u.GetWindowRect(self.c.h, ctypes.byref(fenetre))
            cadre._u.GetWindowRect(self.r.winfo_id(), ctypes.byref(page))
            self.assertEqual((page.top, f"{page.right - page.left}x{page.bottom - page.top}"), (fenetre.top, taille))
            self.assertTrue(self.r.geometry().startswith(taille))
            self.assertEqual(self.r.winfo_rooty(), page.top)

    def test_ce_qu_on_touche(self):
        for (x, y), voulu in {(300, 20): BARRE, (300, 2): HAUT_, (3, 2): COIN_G, (597, 2): COIN_D, (598, 20): FERMER, (556, 20): FERMER, (555, 20): AGRANDIR, (500, 20): REDUIRE, (467, 20): BARRE, (300, HAUT): RIEN, (300, 300): RIEN}.items():
            with self.subTest(x=x, y=y):
                self.assertEqual(self.toucher(x, y), voulu)

    def test_les_elements_de_la_barre_laissent_passer(self):
        """On déplace la fenêtre en tirant le logo ; sous la barre, le menu garde ses clics."""
        x = tk.Canvas(self.r, width=200, height=80, highlightthickness=0)
        x.place(x=10, y=0)
        self.c.laisser_passer(x)
        self.r.update()
        h = x.winfo_id()
        for (ou, y), passe in {(50, 0): True, (50, 20): True, (50, 39): True, (50, 40): False, (50, 60): False}.items():
            with self.subTest(x=ou, y=y):
                self.assertEqual(self.toucher(ou, y, h) == -1, passe)

    def test_boutons(self):
        """Un bouton agit quand on le relâche, et seulement si c'est lui qu'on avait pressé."""
        with mock.patch.object(cadre._u, "PostMessageW") as ordre:
            self.envoyer(0xA1, FERMER)
            self.assertEqual((self.c.survol, self.c.appui), ("fermer", "fermer"))
            self.envoyer(0xA2, AGRANDIR)
            ordre.assert_not_called()
            self.assertIsNone(self.c.appui)
            for quoi, voulu in ((FERMER, 0xF060), (REDUIRE, 0xF020), (AGRANDIR, 0xF030)):
                self.envoyer(0xA1, quoi)
                self.envoyer(0xA2, quoi)
                self.assertEqual(ordre.call_args.args[:3], (self.c.h, 0x112, voulu))
            with mock.patch.object(cadre._u, "IsZoomed", return_value=1):
                self.envoyer(0xA1, AGRANDIR)
                self.envoyer(0xA2, AGRANDIR)
            self.assertEqual(ordre.call_args.args[2], 0xF120)
        self.envoyer(0xA1, FERMER)
        self.envoyer(0x2A2, 0)
        self.assertEqual((self.c.survol, self.c.appui), (None, None))

    def test_fermer_previent_vigie(self):
        ferme = mock.Mock()
        self.r.protocol("WM_DELETE_WINDOW", ferme)
        self.envoyer(0xA1, FERMER)
        self.envoyer(0xA2, FERMER)
        self.r.update()
        ferme.assert_called_once()

    def test_repond_pendant_la_visite(self):
        """Une autre fenêtre garde les clics : on peut quand même fermer et réduire, depuis la barre de titre ou celle des tâches."""
        ferme, voile = mock.Mock(), tk.Toplevel(self.r)
        self.r.protocol("WM_DELETE_WINDOW", ferme)
        voile.geometry("1x1+-9000+0")
        voile.update()
        voile.grab_set()
        cadre._u.SetCapture(voile.winfo_id())  # ce que Tk fait dès que la souris passe sur Vigie, hors de cette fenêtre
        self.envoyer(0x112, 0xF060)
        self.r.update()
        ferme.assert_called_once()
        cadre._u.SetCapture(voile.winfo_id())
        self.envoyer(0x112, 0xF020)
        self.r.update()
        self.assertTrue(cadre._u.IsIconic(self.c.h))

    def test_les_boutons_se_repeignent(self):
        dessin.preparer_polices(self.r)
        self.r.configure(bg="#202020")
        b = dessin.BoutonsFenetre(self.r, lambda n: n, self.c)
        b.place(relx=1, y=0, anchor="ne")
        self.r.geometry("+0+0")  # hors de l'écran, Windows ne demande pas de repeindre
        self.r.update()
        self.c._noter(survol="fermer", agrandie=True, actif=False)
        fin = time.time() + 3
        while time.time() < fin and b.fermer < 1:
            self.r.update()
        self.assertEqual((b.fermer, b.agrandir, b.itemcget("signe&&agrandir", "text")), (1.0, 0.0, "\ue923"))
        self.assertEqual(b.itemcget("signe&&fermer", "fill"), "#ffffff")

    def test_une_erreur_ne_fige_rien(self):
        with mock.patch.object(self.c, "_origine", side_effect=OSError):
            self.assertEqual(self.envoyer(0x84, 0, -30000, 0), 0)  # la réponse de Windows : rien ici
        self.assertEqual(self.toucher(300, 20), BARRE)

    def test_tenue_les_animations_attendent(self):
        """Pendant qu'on la déplace, rien ne doit la retenir."""
        for message, tenue in ((0x231, True), (0x232, False)):
            self.envoyer(message, 0, 0)
            self.assertEqual(cadre.mouvement.EN_MAIN, tenue)

    def test_menage(self):
        """Python ne le fait plus de lui-même : jeter une image pendant un appel de Windows l'arrêterait net."""
        self.gc.disable.assert_called_once()
        for _ in range(300):
            self.c.menage()
        self.assertEqual([x.args[0] for x in self.gc.collect.call_args_list], [1] * 299 + [2])

    def test_fermee_elle_ne_laisse_rien(self):
        r = tk.Tk()
        r.update_idletasks()
        avant = set(cadre._suivies)
        cadre.installer(r, HAUT, BOUTON, BORD)
        self.assertEqual(len(set(cadre._suivies) - avant), 2)
        r.destroy()
        self.assertEqual(set(cadre._suivies), avant)


class TestRefus(unittest.TestCase):
    def test_windows_refuse(self):
        r = tk.Tk()
        self.addCleanup(r.destroy)
        r.update_idletasks()
        for reponses in ([0], [1, 0]):
            with self.subTest(reponses), mock.patch.object(cadre._c, "SetWindowSubclass", side_effect=reponses), mock.patch.object(cadre, "gc") as ramasse:
                self.assertIsNone(cadre.installer(r, HAUT, BOUTON, BORD))
                self.assertEqual((cadre._suivies, ramasse.disable.called), ({}, False))


if __name__ == "__main__":
    unittest.main()
