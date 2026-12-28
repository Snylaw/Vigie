import unittest

from logiciels import A_FAIRE, GRAVE, Logiciel, analyser, bilan, faille, lire, nom_court

TABLEAU = """\r   - \r
Nom                    ID                         Version         Disponible
-----------------------------------------------------------------------------
7-Zip 23.01 (x64)      7zip.7zip                  23.01           26.06
Battle.net             Blizzard.BattleNet         Unknown         2.0.0.4232
Ubisoft Connect        Ubisoft.Connect            < 175.4.0.13459 175.4.0.13459
Google Chrome          Google.Chrome.EXE          159.0.8154.112  159.0.8154.113
Git                    Git.Git                    2.53.0          2.56.1.2
VLC media player       VideoLAN.VLC               3.0.20          3.0.21
VC++ v14 (x64) - 14.52 Microsoft.VCRedist.2015+.x64 14.52.1       14.52.2
VC++ v14 (x86) - 14.52 Microsoft.VCRedist.2015+.x86 14.52.1       14.52.2
7 mises à niveau disponibles.
3 package(s) a(ont) des numéros de version qui ne peuvent pas être déterminés.
"""


class Lecture(unittest.TestCase):
    def test_tableau(self):
        liste = lire(TABLEAU)
        self.assertEqual(liste[0], Logiciel("7-Zip", "7zip.7zip", "23.01", "26.06"))
        self.assertEqual([x.id for x in liste], ["7zip.7zip", "Google.Chrome.EXE", "Git.Git", "VideoLAN.VLC", "Microsoft.VCRedist.2015+.x64", "Microsoft.VCRedist.2015+.x86"])
        self.assertEqual(lire("Aucune mise à jour applicable 1 2 3"), [])

    def test_nom_court(self):
        for nom, attendu in (
            ("Python 3.13.5 (64-bit)", "Python"),
            ("Microsoft Windows Desktop Runtime - 6.0.35 (x64)", "Microsoft Windows Desktop Runtime"),
            ("K-Lite Codec Pack 18.5.0 Full", "K-Lite Codec Pack Full"),
            ("Visual Studio Build Tools 2022", "Visual Studio Build Tools 2022"),
            ("Microsoft Visual Studio Code (User)", "Microsoft Visual Studio Code"),
        ):
            self.assertEqual(nom_court(nom), attendu)

    def test_failles(self):
        def cas(identifiant, version):
            return faille(Logiciel("", identifiant, version, "99")) or ""

        self.assertIn("pirates", cas("RARLab.WinRAR", "7.11.0"))
        self.assertIn("grave et connue", cas("RARLab.WinRAR", "7.13.0"))
        self.assertEqual(cas("RARLab.WinRAR", "7.23.0"), "")
        self.assertIn("pirates", cas("7zip.7zip", "24.09"))
        self.assertIn("grave et connue", cas("7zip.7zip", "25.01"))
        self.assertEqual(cas("7zip.7zip", "26.02"), "")
        self.assertEqual(cas("VideoLAN.VLC", "1.0"), "")


class Tri(unittest.TestCase):
    def test_sections(self):
        r = analyser((0, TABLEAU))
        self.assertEqual(r.titre, "1 logiciel à mettre à jour d'urgence")
        self.assertEqual([x.titre for x in r.lignes if x.etat is not None], ["7-Zip", "VLC media player", "Composants pour les jeux et programmes (2)", "Git", "1 logiciel : rien à faire ici"])
        self.assertEqual((r.lignes[0].etat, r.lignes[0].lien), (GRAVE, "faire:7zip.7zip"))
        self.assertEqual(r.lignes[3].lien, "faire:Microsoft.VCRedist.2015+.x64,Microsoft.VCRedist.2015+.x86")
        self.assertEqual(r.lignes[-1].bouton, "")

    def test_a_jour_et_echecs(self):
        self.assertEqual(analyser((0x8A15002B, "")).titre, "Tes logiciels sont à jour")
        self.assertEqual(analyser((0x8A150045, "")).titre, "La vérification a échoué")
        absent = analyser(None)
        self.assertEqual((absent.titre, absent.lignes[0].etat), ("Impossible de vérifier", A_FAIRE))
        self.assertTrue(absent.lignes[0].lien.startswith("ms-windows-store:"))

    def test_icones(self):
        """Celle du logiciel installé, même quand winget a coupé son nom ; sinon, peut-être un programme du Store."""
        tableau = "-----\nGit Git.Git 1.0 2.0\nUn nom très lo… Un.Autre 1.0 2.0\nTerminal Microsoft.WindowsTerminal 1.0 2.0"
        lignes = analyser((0, tableau), {"git": "g.ico", "un nom très long": "u.ico"}).lignes
        self.assertEqual({x.titre: x.icone for x in lignes if x.etat is not None}, {"Git": "g.ico", "Un nom très lo…": "u.ico", "Terminal": "paquet:Microsoft.WindowsTerminal"})
        self.assertIsNone(analyser(None).lignes[0].icone)

    def test_identifiant_coupe(self):
        (x,) = analyser((0, "-----\nLong nom Un.Identifiant.Trop… 1.0 2.0")).lignes
        self.assertEqual(x.bouton, "")


class Bilan(unittest.TestCase):
    def test_un_seul(self):
        self.assertEqual(bilan({"a": 0}), (True, "C'est à jour."))
        self.assertEqual(bilan({"a": 0x8A150109}), (True, "C'est à jour. Redémarre le PC pour terminer."))
        self.assertEqual(bilan({"a": 0x8A150101})[0], False)
        self.assertIn("ferme-le", bilan({"a": 0x8A150101})[1])
        self.assertIn("code 8A150006", bilan({"a": 0x8A150006})[1])
        self.assertIn("ne répond pas", bilan({"a": None})[1])

    def test_plusieurs(self):
        self.assertEqual(bilan({"a": 0, "b": 0}), (True, "Tout est à jour."))
        self.assertEqual(bilan({"a": 0, "b": 0x8A150105}), (False, "1 sur 2 à jour. Pour b : il n'y a plus assez de place sur le disque."))


if __name__ == "__main__":
    unittest.main()
