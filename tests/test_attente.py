import time
import unittest

import dessin
from attente import Attente, Passant
from test_page_liste import Ecran, px


class TestPassant(Ecran):
    def cercle(self, duree, ecoule=0, haut=600):
        self.racine.geometry(f"900x{haut}+-9000+0")
        s = Attente(self.racine, px, duree, "Vérification en cours…", time.monotonic() - ecoule)
        s.place(relwidth=1, relheight=1)
        self.racine.update()
        s._avancer()
        self.racine.update()
        return s

    def test_il_ne_vient_que_si_c_est_long(self):
        for duree, ecoule, voulu in ((40, 0, False), (40, 2, True), (3, 2, False), (3, 8, True)):  # le dernier : bien plus long que prévu
            s = self.cercle(duree, ecoule)
            self.assertEqual(bool(s.passant), voulu, (duree, ecoule))
            s.destroy()

    def test_il_parle_puis_s_en_va_avec_le_cercle(self):
        s = self.cercle(40, 2)
        p = s.passant
        self.assertTrue(p.winfo_ismapped())
        self.assertGreater(p.winfo_y(), s.coords("reste")[1])  # sous le cercle
        self.assertEqual((p.monte, p.itemcget("texte", "text")), (1.0, Passant.TEXTE))
        s.finir()
        self.assertEqual((p.monte, p.bulle, p.itemcget("texte", "text")), (0.0, 0.0, ""))
        # La vérification repart : il reviendra.
        s.repartir(time.monotonic())
        self.assertIsNone(s.passant)
        self.assertFalse(p.winfo_exists())

    def test_sans_la_place_le_cercle_reste_seul(self):
        s = self.cercle(40, 2, haut=400)
        self.assertFalse(s.passant.winfo_ismapped())
        self.racine.geometry("900x700")
        self.racine.update()
        self.assertTrue(s.passant.winfo_ismapped())

    def test_changer_de_theme(self):
        p = self.cercle(40, 2).passant
        self.addCleanup(dessin.choisir_theme, "sombre")
        dessin.reteindre(self.racine, "clair")
        clair = dessin.THEMES["clair"]
        self.assertEqual((p["bg"], p.itemcget("texte", "fill")), (clair["fond"], clair["texte"]))
        self.assertEqual(p.photo.get(0, 0), tuple(bytes.fromhex(clair["fond"][1:])))


if __name__ == "__main__":
    unittest.main()
