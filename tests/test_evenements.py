"""Les évènements de Windows, d'après du XML inventé : aucun essai ne lit les journaux du PC."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import evenements

XML = """<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><Provider Name='Application Error'/><EventID Qualifiers='0'>1000</EventID>
<Level>2</Level><TimeCreated SystemTime='2026-03-04T10:20:30.1234567Z'/><EventRecordID>77</EventRecordID><Execution ProcessID='12' ThreadID='0'/><Channel>Application</Channel></System>
{}</Event>"""


class TestEvenements(unittest.TestCase):
    def test_comprendre(self):
        e = evenements.comprendre(XML.format("<EventData><Data>jeu.exe</Data><Data></Data><Data Name='x'>c0000005</Data><Binary>0A0B</Binary></EventData>"), texte="Phrase")
        self.assertEqual((e.journal, e.numero, e.source, e.id, e.niveau, e.donnees, e.binaire, e.processus, e.texte), ("Application", 77, "Application Error", 1000, 2, ["jeu.exe", "", "c0000005"], "0A0B", 12, "Phrase"))
        heure = datetime(2026, 3, 4, 10, 20, 30, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        self.assertEqual(e.quand, heure)  # à l'heure du PC

    def test_donnees_d_un_programme(self):
        """Certains rangent leurs valeurs dans leur propre bloc ; un caractère interdit ne fait pas perdre l'évènement."""
        e = evenements.comprendre(XML.format("<UserData><Truc xmlns='urn:x'><A>un\x01</A><B>deux&#x1;</B></Truc></UserData>"))
        self.assertEqual(e.donnees, ["un", "deux"])

    def test_un_journal_absent(self):
        self.assertIsNone(evenements.lire("Vigie-Essai-Absent/Rien", filtre="Level=2"))

    def test_attente(self):
        """La file est vidée dès l'abonnement : sans ça, Windows ne signale jamais rien. Chaque évènement reçu est rendu."""
        file = [2]

        def suivant(_, combien, lot, *__):
            n, file[0] = file[0], 0
            __[-1]._obj.value = n
            return n > 0

        api = mock.Mock(EvtNext=mock.Mock(side_effect=suivant))
        with mock.patch.object(evenements, "_api", lambda: api):
            a = evenements.Attente(["System"])
            self.addCleanup(a.noyau.CloseHandle, a.signal)
            self.assertEqual((file[0], api.EvtNext.call_count, api.EvtClose.call_count), (0, 2, 2))
            self.assertFalse(a.attendre(0))
            file[0] = 1
            a.reveiller()
            self.assertTrue(a.attendre(5))
            a.reveiller()
            self.assertFalse(a.attendre(5))  # réveillée pour s'arrêter, sans rien de neuf


if __name__ == "__main__":
    unittest.main()
