import unittest
from datetime import datetime

from plantages import BLEU, GRAPHIQUE, REPARER, expliquer_appli, lire, ouvert_depuis

WER, NOYAU = "Microsoft-Windows-WER-SystemErrorReporting", "Microsoft-Windows-Kernel-Power"


def evenement(quand, source, numero, *champs):
    return ["plantage", quand, source, str(numero), *champs]


def coupure(quand, code="0", bouton="False"):
    return evenement(quand, NOYAU, 41, code, *"0000000", "0", "False", "0", "0", "False", "0", "0", bouton)


def arret(note):
    # Dernier signe de vie : 25/10/2026 à 01:57:36.
    return evenement(note, "EventLog", 6008, "01:57:36", "x", "", "", "26420", "", "", "EA-07-0A-00-00-00-19-00-01-00-39-00-24-00-61-02")


class Lecture(unittest.TestCase):
    def test_heure_de_la_panne(self):
        (t,) = lire([coupure("2026-10-25T02:29:21", "159"), arret("2026-10-25T02:29:29")])
        self.assertEqual((t.genre, t.quand), (BLEU, datetime(2026, 10, 25, 1, 57, 36)))
        self.assertEqual(lire([coupure("2026-10-25T02:29:21")]), [])  # sans code, rien ne dit un écran bleu

    def test_ouvert_depuis(self):
        """Windows note l'heure d'ouverture en hexadécimal, dans sa phrase ou dans ses valeurs."""
        ouvert = datetime(2026, 12, 20, 10)
        heure = f"{int((ouvert.timestamp() + 11644473600) * 1e7):x}"
        for texte in (f"Valeurs : jeu.exe | c0000005 | 0000000000012345 | {heure}", f"Heure de début : 0x{heure.upper()}\nChemin", f"0x0{heure}"):
            self.assertEqual(ouvert_depuis(texte, datetime(2026, 12, 20, 10, 0, 20)), 20, texte)
        self.assertIsNone(ouvert_depuis("Valeurs : jeu.exe | c0000005 | 0000000000012345", ouvert))
        self.assertIsNone(ouvert_depuis(heure, datetime(2026, 12, 19)))  # ouvert après avoir planté : l'horloge a changé

    def test_ecran_bleu_compte_une_fois(self):
        dmp = r"\\?\C:\WINDOWS\Minidump\052426-13906-01.dmp"
        lignes = [
            coupure("2026-05-24T18:05:05", "159"),
            evenement("2026-05-24T18:05:10", WER, 1001, "0x0000009f (0x3, 0xff)", dmp, "x"),
            *(evenement(f"2026-05-24T18:05:{s}", "Windows Error Reporting", 1001, "", "0", "BlueScreen", "", "0", "9f", "3", "", "", "", "", "", "", "", "", dmp) for s in (18, 26)),
        ]
        (t,) = lire(lignes)
        self.assertEqual((t.genre, t.quand), (BLEU, datetime(2026, 5, 24, 18, 5, 26)))

    def test_ecran_bleu_sans_rapport(self):
        (t,) = lire([coupure("2026-05-24T18:05:05", "159")])
        self.assertEqual(t.genre, BLEU)

    def test_carte_graphique(self):
        vieux = evenement("2026-04-24T17:00:52", "Windows Error Reporting", 1001, "", "0", "LiveKernelEvent", "", "0", "141", *[""] * 9, r"\\?\C:\WINDOWS\LiveKernelReports\WATCHDOG\WATCHDOG-20250619-1614.dmp")
        rafale = [evenement(f"2026-05-08T{h}", "nvlddmkm", n) for h, n in (("21:58:46", 13), ("21:58:46", 153), ("22:02:00", 153))]
        self.assertEqual([(t.genre, t.quand.year) for t in lire([vieux, *rafale])], [(GRAPHIQUE, 2025), (GRAPHIQUE, 2026)])


class Explications(unittest.TestCase):
    def test_programmes(self):
        for module, code, attendu in (
            ("discordhook64.dll", "c0000005", "Discord ajoute"),
            ("nvwgf2umx.dll", "c0000005", "pilote de la carte graphique"),
            ("d3d11.dll", "c0000005", "affichage 3D"),
            ("jeu.exe", "c0000005", "programme lui-même"),
            ("ucrtbase.dll", "c0000409", "erreur interne"),
            ("ntdll.dll", "c0000005", "ne sait pas"),
            ("ntdll.dll", "c0000142", "manque un composant"),
            ("dwmcore.dll", "c00001ad", "plus de mémoire libre"),
        ):
            self.assertIn(attendu, expliquer_appli("jeu.exe", code, module)[0], module)
        self.assertEqual(expliquer_appli("explorer.exe", "c0000005", "ntdll.dll", windows=True)[2], REPARER)  # proposé pour Windows, pas pour un jeu
        self.assertNotEqual(expliquer_appli("jeu.exe", "c0000005", "ntdll.dll")[2], REPARER)


if __name__ == "__main__":
    unittest.main()
