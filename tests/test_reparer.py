import tempfile
import unittest
from pathlib import Path
from unittest import mock

import corrections
import droits
import menage
import reparer
from reparer import agir, lire_journal

SR = "{} , Info                  CSI    00000009 [SR] {}\n".replace(" ,", ",")
AVANT, PENDANT = "2026-12-25 10:00:00", "2026-12-25 11:00:00"
ENTIER = "Verify complete"
REMPLACE = r'Repairing corrupted file [l:36]"\??\C:\Windows\System32"\[l:7]"x.dll" from store'
PERDU = "Cannot repair member file [l:9]'y.json' of Microsoft-Windows-Truc, Version = 10.0, hash mismatch"


class Base(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.journal = Path(dossier.name, "CBS.log")

    def ecrire(self, *lignes):
        self.journal.write_text("".join(SR.format(quand, dit) for quand, dit in lignes) + "suite d'un message\n", "utf-8")


class TestJournal(Base):
    def test_compte_seulement_cette_fois(self):
        self.ecrire((AVANT, ENTIER), (AVANT, PERDU), (PENDANT, "Verifying 100 components"), (PENDANT, REMPLACE), (PENDANT, REMPLACE), (PENDANT, REMPLACE.replace("x.dll", "z.dll")), (PENDANT, "Repairing 2 components"), (PENDANT, ENTIER))
        self.assertEqual(lire_journal(AVANT, self.journal), (True, 2, 1))
        self.assertEqual(lire_journal("2026-12-25 10:30:00", self.journal), (True, 2, 0))
        self.assertEqual(lire_journal("2026-12-25 12:00:00", self.journal), (False, 0, 0))


class TestWindows(Base):
    def reparer(self, *lignes, reponse=(set(), "")):
        self.ecrire(*((PENDANT, x) for x in lignes))
        demandes = []
        with mock.patch.object(corrections, "en_administrateur", lambda *a: demandes.append(a) or reponse), mock.patch.object(reparer, "lire_journal", lambda debut: lire_journal(AVANT, self.journal)):
            reussi, phrase, *bouton = agir("windows\t")
        self.assertEqual(demandes, [([("windows", "reparer")], reparer.DUREE_MS)])
        return reussi, phrase, bouton

    def test_resultats(self):
        for lignes, attendu, dit, lien in (
            ((ENTIER,), True, "tous les fichiers de windows sont en bon état", "ecran:pilotes"),
            ((REMPLACE, ENTIER), True, "a remplacé un de ses fichiers", "faire:redemarrer\t0"),
            ((REMPLACE, REMPLACE.replace("x.dll", "z.dll"), ENTIER), True, "a remplacé 2 de ses fichiers", "faire:redemarrer\t0"),
            ((REMPLACE, PERDU, ENTIER), False, "n'arrive pas à remplacer", "ms-settings:recovery"),
        ):
            reussi, phrase, ((_, vers),) = self.reparer(*lignes)
            self.assertEqual((reussi, dit in phrase.lower(), vers), (attendu, True, lien), phrase)

    def test_sans_internet(self):
        """La réserve de Windows n'a pas pu être vérifiée en ligne, mais ses fichiers l'ont été."""
        self.assertTrue(self.reparer(ENTIER, reponse=({"windows"}, ""))[0])

    def test_echecs(self):
        self.assertEqual(self.reparer(reponse=({"windows"}, droits.REFUSE)), (False, corrections.SANS_ACCORD, []))
        self.assertIn("au bout", self.reparer("Verifying 100 components", reponse=({"windows"}, droits.ECHEC))[1])
        self.journal = Path(self.journal.parent, "absent", "CBS.log")
        with mock.patch.object(corrections, "en_administrateur", lambda *_: (set(), "")), mock.patch.object(reparer, "lire_journal", side_effect=FileNotFoundError):
            self.assertFalse(agir("windows\t")[0])


class TestDisques(unittest.TestCase):
    VOLUMES = [["volume", "C", "Fixed", "NTFS", "2"], ["volume", "D", "Fixed", "NTFS", "2"], ["volume", "E", "Removable", "NTFS", "2"], ["volume", "F", "Fixed", "exFAT", "2"], ["fin"]]

    def verifier(self, demande, apres=(), reponse=(set(), "")):
        demandes, lus = [], [self.VOLUMES] * ("\t" not in demande or demande.endswith("\t")) + [[*self.VOLUMES, *apres]]
        with mock.patch.object(reparer, "executer", lambda _: lus.pop(0)), mock.patch.object(corrections, "en_administrateur", lambda x, duree: demandes.append(x) or reponse):
            resultat = agir(demande)
        return demandes, resultat

    def test_lesquels(self):
        """Tous les disques fixes que Windows sait vérifier, ou celui qu'on lui montre."""
        demandes, (reussi, phrase, bouton) = self.verifier("disque\t")
        self.assertEqual((demandes, reussi, bouton[1]), ([[("disque", "C"), ("disque", "D")]], True, "ecran:disques"))
        self.assertIn("sur C: et D:.", phrase)
        demandes, (_, phrase, _) = self.verifier("disque\tD")
        self.assertEqual((demandes, "sur D:." in phrase), ([[("disque", "D")]], True))

    def test_resultats(self):
        abime = ["volume", "D", "Fixed", "NTFS", "53262"]
        _, (reussi, phrase, bouton) = self.verifier("disque\t", [abime], ({"disque"}, ""))
        self.assertEqual((reussi, bouton), (False, ("Redémarrer", "faire:redemarrer\t0")))
        self.assertIn("des erreurs sur D: et les réparera au démarrage", phrase)
        self.assertTrue(self.verifier("disque\tC", [abime])[1][0])  # un autre disque : pas celui demandé
        self.assertIn("n'a pas pu tout vérifier", self.verifier("disque\t", (), ({"disque"}, ""))[1][1])
        self.assertEqual(self.verifier("disque\t", (), ({"disque"}, droits.REFUSE))[1], (False, corrections.SANS_ACCORD))
        with mock.patch.object(reparer, "executer", lambda _: None):
            self.assertFalse(agir("disque\t")[0])

    def test_ce_pc(self):
        """Se lit sans droits, et Windows y est."""
        import os

        self.assertIn(os.environ["SystemDrive"][0], reparer._volumes())


class TestRedemarrer(unittest.TestCase):
    def test_deux_clics(self):
        """Jamais au premier, et depuis les deux écrans qui le proposent."""
        ordres = []
        with mock.patch.object(corrections, "_commande", lambda *m: ordres.append(m)):
            for faire in (agir, menage.agir):
                reussi, _, (_, lien) = faire("redemarrer\t0")
                self.assertEqual((reussi, lien, ordres), (None, "faire:redemarrer\t1", []))
            self.assertTrue(agir("redemarrer\t1")[0])
        self.assertEqual(ordres, [("shutdown.exe", "/r", "/t", "0")])


if __name__ == "__main__":
    unittest.main()
