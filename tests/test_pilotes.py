import unittest
from datetime import date

from pilotes import A_JOUR, MAJ, PANNE, RIEN, analyser, page_du_pc, version_nvidia

PC = ["pc", "Gigabyte Technology Co., Ltd.", "B550 AORUS", "Gigabyte Technology Co., Ltd.", "B550 AORUS"]
CARTE = ["pilote", "NVIDIA GeForce RTX 4070", "DISPLAY", "32.0.16.1664", "oem1.inf", "NVIDIA", "PCI\\VEN_10DE&DEV_2786&SUBSYS_1"]
WIFI = ["pilote", "Atheros AR938x Wireless Network Adapter", "NET", "10.0.0.352", "oem2.inf", "Qualcomm Atheros", "PCI\\VEN_168C&DEV_0030&SUBSYS_3"]
SOURIS = ["pilote", "Souris HID", "MOUSE", "10.0.1", "msmouse.inf", "Microsoft", "HID\\X"]
DATES = {("oem1.inf", "32.0.16.1664"): "2026-08-24", ("oem2.inf", "10.0.0.352"): "2017-06-19"}
NVIDIA = [["nvidia", "621.47", "https://www.nvidia.com/fr-fr/drivers/details/1/"]]


def essai(*pilotes, windows=(), nvidia=NVIDIA):
    return analyser([*pilotes, PC], windows if windows is None else list(windows), nvidia, DATES, date(2026, 12, 23))


class Versions(unittest.TestCase):
    def test_page_chipset(self):
        from pilotes import page_chipset

        for carte, chipset, socle in (("TUF GAMING B550-PLUS", "B550", "am4"), ("B550M PRO4", "B550", "am4"), ("ROG STRIX X670E-F", "X670E", "am5"), ("B650I AORUS", "B650", "am5")):
            self.assertEqual(page_chipset(carte)[0], chipset, carte)
            self.assertIn(f"/{socle}/{chipset.lower()}.html", page_chipset(carte)[1])
        self.assertEqual(page_chipset("Z790 AORUS"), ("", ""))

    def test_nvidia(self):
        self.assertEqual(version_nvidia("32.0.16.1664"), "616.64")
        self.assertEqual(version_nvidia("31.0.15.3699"), "536.99")
        self.assertEqual(version_nvidia("bizarre"), "bizarre")

    def test_comparaison(self):
        self.assertEqual(essai(CARTE).lignes[0].etat, MAJ)
        self.assertEqual(essai(CARTE, nvidia=[["nvidia", "616.64", ""]]).lignes[0].etat, A_JOUR)
        # Pilote plus récent que celui publié (bêta) : pas de « mise à jour » en arrière.
        self.assertEqual(essai(CARTE, nvidia=[["nvidia", "599.99", ""]]).lignes[0].etat, A_JOUR)

    def test_lien_inattendu_remplace(self):
        x = essai(CARTE, nvidia=[["nvidia", "621.47", "https://autre.example/x"]]).lignes[0]
        self.assertTrue(x.lien.startswith("https://www.nvidia.com/"))


class Resume(unittest.TestCase):
    def test_a_jour(self):
        r = essai(WIFI, SOURIS)
        self.assertEqual((r.titre, len(r.lignes), r.lignes[0].etat), ("Rien à mettre à jour", 1, RIEN))
        self.assertIn("du 19/06/2017", r.lignes[0].detail)
        self.assertIn("Vieux pilote", r.lignes[0].detail)
        self.assertIn("1 autre pilote est fourni", r.note)

    def test_windows_update(self):
        maj = ["maj", "Atheros - Net", "AR938x", "pci\\ven_168c&dev_0030", "2027-01-02"]
        r = essai(WIFI, windows=[maj])
        self.assertEqual((r.titre, len(r.lignes), r.lignes[0].etat), ("1 pilote à mettre à jour", 1, MAJ))
        self.assertIn("02/01/2027", r.lignes[0].detail)
        inconnu = essai(WIFI, windows=[["maj", "Autre", "Imprimante", "usb\\x", "2027-01-02"]])
        self.assertEqual([x.nom for x in inconnu.lignes], ["Imprimante", WIFI[1]])

    def test_panne(self):
        r = essai(["panne", "Carte son", "28"], ["panne", "Webcam", "22"])
        self.assertEqual((r.titre, r.lignes[0].etat, len(r.lignes)), ("1 appareil en panne", PANNE, 1))
        self.assertIn("n'a pas de pilote", r.lignes[0].detail)

    def test_sources_muettes(self):
        r = essai(CARTE, nvidia=None)
        self.assertIn("incomplète", r.titre)
        self.assertIn("NVIDIA n'a pas répondu", r.note)
        self.assertNotIn("Windows n'a rien", essai(WIFI, windows=None).lignes[0].detail)
        self.assertIn("Impossible", essai(CARTE, windows=None, nvidia=None).titre)
        self.assertIn("échoué", analyser(None, [], [], {}).titre)

    def test_pas_de_nvidia(self):  # réponse vide, sans carte NVIDIA : rien d'incomplet
        self.assertEqual(essai(WIFI, nvidia=[]).titre, "Rien à mettre à jour")
        self.assertNotIn("NVIDIA", essai(WIFI, nvidia=[]).note)

    def test_regroupements(self):
        son = ["pilote", "NVIDIA High Definition Audio", "MEDIA", "1.4", "x.inf", "NVIDIA Corporation", "H"]
        casque = ["pilote", "Casque", "MEDIA", "1", "y.inf", "Logitech", "U"]
        bus = ["pilote", "G HUB Bus", "SYSTEM", "2", "z.inf", "Logitech", "R"]
        self.assertEqual([x.nom for x in essai(CARTE, son, casque, bus).lignes], ["NVIDIA GeForce RTX 4070", "Logitech (2 appareils)"])


class PageDuPc(unittest.TestCase):
    def test_noms(self):
        self.assertEqual(page_du_pc(PC[1:])[0], "Gigabyte B550 AORUS")
        self.assertEqual(page_du_pc(["LENOVO", "82JU", "LENOVO", "LNVNB161216"])[0], "LENOVO 82JU")
        self.assertEqual(page_du_pc(["ASUS", "System Product Name", "ASUSTeK COMPUTER INC.", "PRIME B450M-A"])[0], "ASUSTeK PRIME B450M-A")
        self.assertEqual(page_du_pc([]), ("", ""))


if __name__ == "__main__":
    unittest.main()
