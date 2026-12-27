import tempfile
import unittest
from collections import Counter
from datetime import datetime
from pathlib import Path

import rythme
from liaisons import Duel, comparer, comparer_tout, dire, entre
from moteur import CAUSES, LIGNE, LOCAL, Journal

A, B = "2,4 GHz", "5 GHz"


def heures(jour, lesquelles, liaison, bugs=0, duree=3600):
    """({heure: secondes}, {heure: bugs}) d'une journée sur une liaison ; `bugs` : un nombre, ou un par heure."""
    siennes = [(f"2026-12-{jour:02} {h:02}", liaison) for h in lesquelles]
    return Counter(dict.fromkeys(siennes, duree)), Counter(dict(zip(siennes, bugs if isinstance(bugs, (list, tuple)) else [bugs] * len(siennes))))


def duel(*morceaux):
    temps, bugs = Counter(), Counter()
    for t, b in morceaux:
        temps += t
        bugs += b
    return comparer(temps, bugs, A, B)


class Comparer(unittest.TestCase):
    def test_ecart_a_chaque_heure(self):
        d = duel(heures(20, range(18, 24), A, 1), heures(21, range(18, 24), B, 4))
        self.assertEqual(d, Duel(A, B, 1, 4, True))
        self.assertTrue(d.net)
        self.assertEqual(duel(heures(20, range(18, 24), A, 4), heures(21, range(18, 24), B, 1))[:2], (B, A))

    def test_une_seule_mauvaise_heure(self):
        """Quarante coupures dans la même heure pèsent dans la moyenne, mais ne prouvent rien."""
        d = duel(heures(20, range(18, 24), A, 1), heures(21, range(18, 24), B, [1, 1, 40, 1, 1, 1]))
        self.assertEqual((d.mieux, d.beaucoup, d.sur, d.net), (A, 7.5, False, False))

    def test_tantot_l_une_tantot_l_autre(self):
        d = duel(heures(20, range(16, 24), A, [0, 6, 0, 6, 0, 6, 0, 6]), heures(21, range(16, 24), B, [7, 0, 7, 0, 7, 0, 7, 0]))
        self.assertFalse(d.sur)

    def test_ecart_sur_mais_petit(self):
        d = duel(heures(20, range(12, 24), A, 4), heures(21, range(12, 24), B, 5))
        self.assertEqual((d.sur, d.net), (True, False))
        self.assertTrue(d._replace(peu=2.5).net)

    def test_seulement_les_memes_heures(self):
        """Mauvais le soir, calme le matin : une liaison utilisée surtout le soir n'y est pour rien."""
        soir, matin = range(18, 24), range(6, 12)
        self.assertIsNone(duel(heures(20, soir, A, 9), heures(21, matin, B, 0)))
        self.assertIsNone(duel(heures(20, soir, A, 9), heures(21, matin, B, 0), heures(22, range(18, 22), B, 9)))  # quatre heures en commun
        d = duel(heures(20, soir, A, 9), heures(20, matin, A, 1), heures(21, soir, B, 9))
        self.assertEqual((d.peu, d.beaucoup, d.sur), (9, 9, False))

    def test_chaque_heure_compte_autant(self):
        """Une heure suivie dix jours de suite ne pèse pas plus qu'une heure suivie un seul jour."""
        d = duel(heures(20, range(18, 24), A, 2), *(heures(j, [18], B, 20) for j in range(1, 11)), heures(21, range(19, 24), B, 2))
        self.assertEqual(d.beaucoup, 5)

    def test_bugs_rapportes_au_temps_suivi(self):
        d = duel(heures(20, range(18, 24), A, 1, 1200), heures(21, range(18, 24), B, 1))
        self.assertEqual(d[:4], (B, A, 1, 3))
        self.assertIsNone(duel(heures(20, range(18, 24), A, 1, 1199), heures(21, range(18, 24), B, 1)))  # moins de 20 minutes : trop court

    def test_rien_nulle_part(self):
        d = duel(heures(20, range(18, 24), A), heures(21, range(18, 24), B))
        self.assertEqual((d.peu, d.beaucoup, d.net), (0, 0, False))


class Journaux(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.addCleanup(rythme._lus.clear)
        rythme._lus.clear()
        self.dossier, self.incidents = Path(dossier.name), []

    def surveiller(self, mois, jour, liaison, bugs, cause=LOCAL):
        """De 18 h à minuit, avec `bugs` incidents par heure."""
        date = f"2026-{mois}-{jour:02}"
        lignes = [f"{date} {h}:{m:02};4;9;0;6;12;0;60;{liaison};100;0,1;0,1" for h in range(18, 24) for m in range(60)]
        (self.dossier / f"mesures-{date}.csv").write_text("\n".join([";".join(Journal.ENTETE_MINUTES), *lignes]), "utf-8-sig")
        self.incidents += [{"début": f"{date} {h}:{k:02}:00", "cause": CAUSES[cause], "liaison": liaison} for h in range(18, 24) for k in range(bugs)]

    def lire(self):
        return comparer_tout(self.dossier, self.incidents, datetime(2026, 12, 24, 23, 59))

    def test_trois_liaisons(self):
        self.surveiller(12, 21, "Wi-Fi 2,4 GHz", 5)
        self.surveiller(12, 22, "Wi-Fi 5 GHz", 4)
        self.surveiller(12, 23, "Câble", 0)
        self.assertEqual([(d.mieux, d.pire, d.net) for d in self.lire()], [("câble", A, True), ("câble", B, True), (B, A, False)])
        self.assertEqual(entre(self.lire(), A, B), entre(self.lire(), B, A))
        self.assertIsNone(entre(self.lire(), A, "6 GHz"))

    def test_la_ligne_internet_ne_compte_pas(self):
        self.surveiller(12, 21, "Wi-Fi 2,4 GHz", 1)
        self.surveiller(12, 22, "Wi-Fi 5 GHz", 9, LIGNE)
        (d,) = self.lire()
        self.assertEqual((d.mieux, d.peu, d.beaucoup), (B, 0, 1))

    def test_quatre_semaines(self):
        self.surveiller(12, 21, "Wi-Fi 2,4 GHz", 1)
        self.surveiller(11, 27, "Wi-Fi 5 GHz", 4)
        self.assertEqual(len(self.lire()), 1)
        (self.dossier / "mesures-2026-11-27.csv").rename(self.dossier / "mesures-2026-11-20.csv")
        self.assertEqual(self.lire(), [])

    def test_liaison_inconnue(self):
        self.surveiller(12, 21, "Wi-Fi", 1)
        self.surveiller(12, 22, "Wi-Fi 5 GHz", 4)
        self.assertEqual(self.lire(), [])


class EnMots(unittest.TestCase):
    def test_phrases(self):
        cas = [
            (2.06, 5.59, "ça bugue 5,6 fois par heure en 5 GHz, contre 2,1 fois en 2,4 GHz"),
            (0, 3, "ça bugue 3 fois par heure en 5 GHz, jamais en 2,4 GHz"),
            (0.24, 12.4, "ça bugue 12 fois par heure en 5 GHz, contre une fois toutes les 4 heures en 2,4 GHz"),
            (0.1, 0.45, "ça bugue une fois toutes les 2 heures en 5 GHz, contre une fois toutes les 10 heures en 2,4 GHz"),
            (0.8, 1.04, "ça bugue 1 fois par heure en 5 GHz, contre 1 fois en 2,4 GHz"),
            (0.7, 0.9, "ça bugue 1 fois par heure en 5 GHz, contre 1 fois par heure en 2,4 GHz"),
        ]
        for peu, beaucoup, voulu in cas:
            self.assertEqual(dire(Duel(A, B, peu, beaucoup, True)), voulu)


if __name__ == "__main__":
    unittest.main()
