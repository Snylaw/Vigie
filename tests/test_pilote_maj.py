import types
import unittest
from datetime import datetime
from unittest import mock
from urllib.parse import quote

import pilote_maj
import pilotes
import surveille

URL = "https://fr.download.nvidia.com/Windows/621.47/621.47-desktop-win10-win11-64bit-international-dch-whql.exe"
NOTES = quote(
    "<b>Game Ready for Path of Exile 2</b><br />This driver supports the latest games including Path of Exile 2, Rayman Legends Retold, and Assetto Corsa EVO.<br />"
    "<b>Fixed Gaming Bugs</b><ul><li>Nioh 3: Colors may appear incorrect [1]</li></ul><b>Fixed General Bugs</b><ul><li>Notebooks: panel [2]</li></ul>"
)


def bleu(jour):
    return ["plantage", f"2026-{jour}T10:00:00", "Microsoft-Windows-Kernel-Power", "41", "278"]


class Apport(unittest.TestCase):
    def test_un_jeu_installe(self):
        self.assertEqual(pilote_maj.apport(NOTES, ["NIOH 3"]), "Corrige un bug dans Nioh 3, un jeu que tu as.")
        self.assertEqual(pilote_maj.apport(NOTES, ["Path of Exile™ 2"]), "Optimisé pour Path of Exile 2, un jeu que tu as.")

    def test_aucun_des_tiens(self):
        self.assertEqual(pilote_maj.apport(NOTES, ["Assetto Corsa"]), "Optimisé pour Path of Exile 2, Rayman Legends Retold, Assetto Corsa EVO. Corrige 1 bug de jeu.")

    def test_titre_sans_lettre_latine(self):
        self.assertNotIn("que tu as", pilote_maj.apport(quote("<b>Fixed Gaming Bugs</b><ul><li>: x</li></ul>"), ["原神"]))

    def test_notes_illisibles(self):
        self.assertEqual(pilote_maj.apport("", ["X"]), "")
        self.assertEqual(pilote_maj.apport("Bonjour", []), "")


class Suspects(unittest.TestCase):
    MAINTENANT = datetime(2026, 12, 29)

    def dire(self, *jours, journal="2026-01-01T00:00:00"):
        return pilote_maj.suspects([["depuis", journal], *(bleu(x) for x in jours)], "2026-12-01T08:00:00", self.MAINTENANT)

    def test_plus_qu_avant(self):
        self.assertIn("3 écrans bleus depuis ce pilote, installé le 01/12 (aucun sur la même durée avant)", self.dire("12-05", "12-10", "12-20"))

    def test_journal_trop_court(self):
        self.assertNotIn("avant)", self.dire("12-05", "12-10", journal="2026-11-20T00:00:00"))

    def test_rien_a_dire(self):
        self.assertEqual(self.dire("12-05"), "")  # un seul
        self.assertEqual(self.dire("11-05", "11-10", "12-05", "12-10"), "")  # pas plus qu'avant
        self.assertEqual(pilote_maj.suspects(None, "2026-12-01T08:00:00"), "")
        self.assertEqual(pilote_maj.suspects([bleu("12-05")], ""), "")


class MiseAJour(unittest.TestCase):
    """Le programme élevé est toujours simulé : rien n'est téléchargé ni installé."""

    def setUp(self):
        mock.patch.object(pilote_maj.ctypes.windll.user32, "AllowSetForegroundWindow", create=True).start()
        self.addCleanup(mock.patch.stopall)

    def test_adresse_etrangere_refusee(self):
        lancer = mock.Mock()
        for url in ("https://exemple.com/x.exe", "http://fr.download.nvidia.com/Windows/1/x.exe", "https://fr.download.nvidia.com/Windows/1/x.exe';calc;'", "https://fr.download.nvidia.com.exemple.com/Windows/1/x.exe"):
            self.assertFalse(pilote_maj.mettre_a_jour(url, lancer)[0])
        lancer.assert_not_called()

    def test_accord_refuse(self):
        self.assertIn("accord", pilote_maj.mettre_a_jour(URL, mock.Mock(return_value=(None, "non")))[1])

    def test_issue(self):
        for code, reussi, dit in ((0, True, "installé"), (11, False, "signé"), (12, False, "restauration"), (99, False, "abouti")):
            r = pilote_maj.mettre_a_jour(URL, mock.Mock(return_value=(7, "")), lambda _: code)
            self.assertEqual((r[0], dit in r[1]), (reussi, True), code)

    def test_la_signature_passe_avant_le_lancement(self):
        s = pilote_maj._SCRIPT
        ordre = [s.index(x) for x in ("Checkpoint-Computer", "icacls.exe", "DownloadFile", "Get-AuthenticodeSignature", "Start-Process")]
        self.assertEqual(ordre, sorted(ordre))


class Page(unittest.TestCase):
    PC = ["pc", "A", "B", "A", "B"]
    CARTE = ["pilote", "NVIDIA GeForce RTX 3070", "DISPLAY", "32.0.16.1088", "oem1.inf", "NVIDIA", "PCI\\VEN_10DE"]

    def test_bouton_et_note(self):
        r = pilotes.analyser([self.CARTE, self.PC], [], [["nvidia", "621.47", "https://www.nvidia.com/x", URL, NOTES]], {}, jeux=["Nioh 3"])
        x = r.lignes[0]
        self.assertEqual((x.bouton, x.lien, x.note), ("Mettre à jour", f"faire:{URL}", "Corrige un bug dans Nioh 3, un jeu que tu as."))

    def test_annonce(self):
        sorties = [["carte", "32.0.16.1088"], ["nvidia", "621.47", "", URL, ""]]
        with mock.patch.object(pilotes, "executer", return_value=sorties), mock.patch.object(pilotes, "jeux_installes", return_value=[]):
            self.assertEqual(pilotes.nouveau_nvidia(), ("621.47", ""))
            sorties[0][1] = "32.0.16.2147"
            self.assertIsNone(pilotes.nouveau_nvidia())


class Alerte(unittest.TestCase):
    def setUp(self):
        self.choix, self.jeu, self.attentes = {}, False, []
        f = self.f = types.SimpleNamespace(bulle=None, reglages=lambda: self.choix, _en_jeu=lambda: self.jeu, _retenir=self.choix.__setitem__, _montrer_bulle=mock.Mock(), _ouvrir_pilotes=None, _guetter_pilote=None)
        f.after = lambda ms, quoi: self.attentes.append(ms // 1000)
        mock.patch.object(surveille, "_plein_ecran", lambda: False).start()
        self.addCleanup(mock.patch.stopall)

    def trouve(self):
        surveille.Fenetre._pilote_trouve(self.f, ("621.47", "Corrige un bug."))

    def test_une_fois_par_version(self):
        self.trouve()
        self.trouve()
        self.assertEqual((self.f._montrer_bulle.call_count, self.attentes), (1, [86400, 86400]))

    def test_pas_pendant_un_jeu(self):
        self.jeu = True
        self.trouve()
        self.assertEqual((self.f._montrer_bulle.called, self.attentes, self.choix), (False, [900], {}))


if __name__ == "__main__":
    unittest.main()
