import unittest

from jeu import A_VOIR, NEUTRE, Ecran, Programme, _guid, programmes_lourds, reglages_du_pc, vitesse_vendue

PC = ["pc", "Gigabyte Technology Co., Ltd.", "B550", "Gigabyte Technology Co., Ltd.", "B550"]
QHD = Ecran(True, 2560, 1440, 144, 144)


def reglages(ecrans=(QHD,), materiel=(), economie=False, batterie=False):
    return reglages_du_pc(list(ecrans), {"economie": economie, "batterie": batterie}, None if materiel is None else [PC, *materiel])


def barrette(vitesse, reference="CMH32GX4M2D3600C18"):
    return ["barrette", str(vitesse), reference]


class Reglages(unittest.TestCase):
    def test_tout_va_bien(self):
        self.assertEqual(reglages(materiel=[barrette(3600)]), ([], ["Écran (2560 × 1440) à son maximum (144 Hz)", "mémoire à sa vitesse normale"]))

    def test_ecrans(self):
        corriger, _ = reglages([QHD._replace(hz=60), Ecran(False, 1920, 1080, 60, 75)])
        self.assertEqual([(x.etat, x.titre) for x in corriger], [(A_VOIR, "Écran principal bridé à 60 Hz"), (NEUTRE, "Écran 2 bridé à 60 Hz")])
        self.assertEqual(reglages([QHD._replace(hz=59, maximum=60)])[0], [])

    def test_memoire(self):
        def titres(*barrettes):
            return [x.titre for x in reglages(materiel=barrettes)[0]]

        self.assertEqual(titres(barrette(2133), barrette(2133)), ["Mémoire bridée : 2133 au lieu de 3600"])
        self.assertEqual(titres(barrette(1800)), [])  # moitié de 3600 : autre façon de compter
        self.assertEqual(titres(barrette(3200, "M378A1K43CB2-CTD")), [])
        self.assertEqual(titres(barrette(3200), barrette(3200, "F4-3200C16-8GVK")), [])  # barrettes mélangées
        self.assertEqual(reglages(materiel=None)[0], [])

    def test_alimentation(self):
        titres = lambda **etat: [x.titre for x in reglages_du_pc([QHD], {"economie": False, "batterie": False, **etat}, None)[0]]
        # Sur batterie, l'économiseur se met tout seul : une seule ligne suffit. L'économie d'énergie est jugée par controle.py.
        self.assertEqual([titres(batterie=True, economiseur=True, economie=True), titres(economiseur=True)], [["PC sur batterie"], ["Économiseur d'énergie activé"]])

    def test_corriger_un_ecran(self):
        (ligne,), _ = reglages([QHD._replace(hz=60, nom=r"\\.\DISPLAY2")])
        self.assertEqual((ligne.bouton, ligne.lien), ("Passer à 144 Hz", "faire:ecran\t\\\\.\\DISPLAY2 144"))

    def test_memoire_d_un_portable(self):
        """Son BIOS ne propose pas d'accélérer la mémoire : inutile d'en parler."""
        demander = lambda portable: reglages_du_pc([QHD], {"economie": False, "batterie": False}, [PC, barrette(2133)], portable, ("Voir", "lien"))[0]
        self.assertEqual([[x.lien for x in demander(p)] for p in (False, True)], [["lien"], []])

    def test_references(self):
        for reference, vitesse in (("F4-3200C16-8GVK", 3200), ("F5-6000J3038F16G", 6000), ("KF436C17BB/8", 3600), ("KF560C36BBEK2-32", 6000), ("HX426C16FB3/8", 2666), ("BL8G32C16U4B.M8FE1", 3200), ("CMK32GX5M2B6000C36", 6000), ("CT16G4DFRA32A", None), ("", None), ("AX4U320016G16A-SB10", 3200), ("AX5U6000C3016G-CLARBK", 6000), ("TEAMGROUP-UD4-3600", 3600), ("3600 C18 Series", 3600)):
            self.assertEqual(vitesse_vendue(reference), vitesse, reference)

    def test_guid(self):
        self.assertEqual(_guid(bytes.fromhex("08433ba141354bfabc81f71556f20b4a")).split("-")[-1], "f71556f20b4a")


class Programmes(unittest.TestCase):
    def test_tri(self):
        jeu = r"D:\Jeux\partie.exe"
        lignes, mo, en_jeu = programmes_lourds(
            [
                Programme(r"C:\G\chrome.exe", 2200, 5, 0.2, 1),
                Programme(r"C:\D\Discord.exe", 100, 0.1, 3, 1),
                Programme(r"D:\Steam\steamwebhelper.exe", 400, 0, 0, 0),
                Programme(r"C:\X\petit.exe", 50, 0.5, 0, 1),
                Programme(r"C:\Windows\explorer.exe", 900, 9, 0, 1),
                Programme(r"C:\R\RobloxCrashHandler.exe", 900, 0, 0, 1),
                Programme(jeu, 5000, 40, 2, 1),
            ],
            {jeu.lower()},
        )
        self.assertEqual((en_jeu, mo), (["partie"], 2700))
        self.assertEqual([(x.etat, x.titre, x.bouton) for x in lignes], [(A_VOIR, "Google Chrome", "Fermer"), (NEUTRE, "Steam", ""), (NEUTRE, "Discord", "Fermer")])
        self.assertIn("Utilise 2,1 Go de mémoire et 5 % du processeur.", lignes[0].detail)
        self.assertIn("3 Mbit/s de ta connexion", lignes[2].detail)
        self.assertEqual(lignes[0].lien, "faire:fermer\t" + r"C:\G\chrome.exe")


if __name__ == "__main__":
    unittest.main()
