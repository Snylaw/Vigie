import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import navigateurs as n
from navigateurs import Fiche, rendre_la_carte

REGLAGES = b'{"a":{"enabled":false},"hardware_acceleration_mode":{"enabled":false},"hardware_acceleration_mode_previous":false,"z":"\xc3\xa9"}'
CHROME = r"C:\Chrome\chrome.exe"


def fiche(parent=1, commande=CHROME, rouvrir="--restart", chemin=CHROME):
    return Fiche(chemin, b"\0" * 8, rouvrir, parent, commande)


class TestReglage(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.f = Path(dossier.name, "Local State")
        self.f.write_bytes(REGLAGES)

    def test_seulement_ce_reglage(self):
        n._autoriser(str(self.f))
        self.assertEqual(self.f.read_bytes(), REGLAGES.replace(b'mode":{"enabled":false', b'mode":{"enabled":true'))
        self.assertEqual([x.name for x in self.f.parent.iterdir()], ["Local State"])
        for autre in (b'{"hardware_acceleration_mode":{"enabled":true}}', b"{}", b""):
            self.f.write_bytes(autre)
            n._autoriser(str(self.f))
            self.assertEqual(self.f.read_bytes(), autre)

    @contextlib.contextmanager
    def navigateur(self, reussi=True, fenetre=True, revient=(True,)):
        """Un faux navigateur : ce qu'il accepte, et s'il revient au premier puis au second essai."""
        faits, retours = [], list(revient)

        class Fermes:
            def __init__(self, processus):
                self.avec_fenetre, self.reussi = set(processus) if fenetre else set(), False

            def fermer(self):
                faits.append("ferme")
                self.reussi = reussi

            def rouvrir(self):
                faits.append("rouvre")

        with mock.patch.multiple(n, Fermes=Fermes, ouverts=lambda _: {}, fenetres=lambda: {}, _revenu=lambda *_: retours.pop(0)):
            yield faits

    def test_ferme_puis_rouvre(self):
        with self.navigateur() as faits:
            reussi, phrase = rendre_la_carte("Google Chrome", str(self.f), [4])
        self.assertEqual((reussi, faits, "s'est rouvert avec tes onglets" in phrase), (True, ["ferme", "rouvre"], True))
        self.assertIn(b'mode":{"enabled":true', self.f.read_bytes())

    def test_refuse_de_se_fermer(self):
        with self.navigateur(reussi=False) as faits:
            reussi, phrase = rendre_la_carte("Google Chrome", str(self.f), [4])
        self.assertEqual((reussi, faits, self.f.read_bytes()), (False, ["ferme"], REGLAGES))
        self.assertIn("Quitte-le toi-même", phrase)

    def test_ne_revient_pas(self):
        with self.navigateur(revient=(False, True)) as faits:
            self.assertIn("s'est rouvert", rendre_la_carte("Google Chrome", str(self.f), [4])[1])
        self.assertEqual(faits, ["ferme", "rouvre", "rouvre"])
        with self.navigateur(revient=(False, False)):
            self.assertIn("ne s'est pas rouvert tout seul", rendre_la_carte("Google Chrome", str(self.f), [4])[1])

    def test_rouvre_meme_si_l_ecriture_echoue(self):
        with self.navigateur() as faits, mock.patch.object(n, "_autoriser", side_effect=OSError), self.assertRaises(OSError):
            rendre_la_carte("Google Chrome", str(self.f), [4])
        self.assertEqual(faits, ["ferme", "rouvre"])

    def test_deja_ferme(self):
        with self.navigateur() as faits:
            self.assertIn("prochaine ouverture", rendre_la_carte("Google Chrome", str(self.f), [])[1])
        self.assertEqual((faits, b'mode":{"enabled":true' in self.f.read_bytes()), ([], True))
        with self.navigateur(fenetre=False) as faits:  # en arrière-plan seulement
            self.assertIn("prochaine ouverture", rendre_la_carte("Google Chrome", str(self.f), [4])[1])
        self.assertEqual(faits, ["ferme", "rouvre"])


class TestProcessus(unittest.TestCase):
    def test_principaux(self):
        fiches = {4: fiche(), 5: fiche(parent=4), 6: fiche(parent=5), 7: fiche(commande=f"{CHROME} --user-data-dir=D:\\robot"), 8: fiche(commande=f"{CHROME} --headless"), 9: fiche(parent=2)}
        with mock.patch.multiple(n, ouverts=lambda _: dict.fromkeys(fiches), _fiche=fiches.get):
            self.assertEqual(n.principaux("Google Chrome"), [4, 9])

    def test_ne_ferme_que_ce_qui_sait_revenir(self):
        """Une fenêtre qui n'a pas dit à Windows comment se rouvrir : ne pas risquer ses onglets."""
        with mock.patch.multiple(n, _fiche=lambda _: fiche(rouvrir=""), fenetres=lambda: {4: "x"}), mock.patch.object(n.ctypes, "WinDLL") as dll:
            for question in ("RmStartSession", "RmRegisterResources", "RmShutdown"):
                getattr(dll.return_value, question).return_value = 0  # Windows, lui, serait d'accord
            fermes = n.Fermes([4])
            fermes.fermer()
        self.assertFalse(fermes.reussi)
        dll.return_value.RmShutdown.assert_not_called()

    def test_opera(self):
        """Opera et Opera GX portent le même nom de programme."""
        chemins = {1: r"C:\Programs\Opera\opera.exe", 2: r"C:\Programs\Opera GX\opera.exe"}

        class Psapi:
            def EnumProcesses(self, numeros, _, recus):
                numeros[0], numeros[1], recus._obj.value = 1, 2, 8

        with mock.patch.object(n.ctypes, "WinDLL", lambda _: Psapi()), mock.patch.object(n, "chemin_de", chemins.get):
            self.assertEqual([list(n.ouverts(x)) for x in ("Opera", "Opera GX")], [[1], [2]])


if __name__ == "__main__":
    unittest.main()
