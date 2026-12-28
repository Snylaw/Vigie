import random
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import rythme
from moteur import CAUSES, LIGNE, LOCAL, SERVICE
from rythme import APPREND, PARTOUT, PLAGE, VIDE, calculer, dire

FIN = datetime(2026, 12, 24, 23, 59)


def incident(debut, minutes=1, cause=LOCAL, liaison="Wi-Fi 5 GHz", charge="non"):
    fin = debut + timedelta(minutes=minutes)
    return {"début": f"{debut:%Y-%m-%d %H:%M:%S}", "fin": f"{fin:%Y-%m-%d %H:%M:%S}", "cause": CAUSES[cause], "liaison": liaison, "PC chargé": charge}


class Heures(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.addCleanup(rythme._lus.clear)
        self.dossier = Path(dossier.name)

    def surveiller(self, jours, heures=range(24)):
        """Un fichier par jour ; renvoie les minuits, du plus vieux au plus récent."""
        rythme._lus.clear()
        minuits = [FIN.replace(hour=0, minute=0) - timedelta(days=k) for k in reversed(range(jours))]
        for t in minuits:
            lignes = [f"{t:%Y-%m-%d} {h:02}:{m:02};3;60;{'Câble' if m < 15 else 'Wi-Fi 5 GHz'}" for h in heures for m in range(60)]
            (self.dossier / f"mesures-{t:%Y-%m-%d}.csv").write_text("\n".join(["minute;box;mesures;liaison", *lignes, ""]), "utf-8-sig")
        return minuits

    def calculer(self, incidents):
        return calculer(self.dossier, incidents, FIN)

    def test_plage_du_soir(self):
        jours = self.surveiller(10)
        r = self.calculer([incident(t + timedelta(hours=h, minutes=5)) for t in jours[:8] for h in (20, 21, 22)] + [incident(jours[2] + timedelta(hours=9))])
        self.assertEqual((r.etat, r.plage, r.retours, r.source), (PLAGE, (20, 23), (8, 10), rythme.WIFI))
        titre, detail, conseil = dire(r)
        self.assertEqual(titre, "Ça rame surtout entre 20 h et 23 h")
        self.assertIn("8 jours sur 10, et presque jamais aux autres heures. Ça vient du Wi-Fi", detail)
        self.assertIn("câble", conseil)

    def test_vieux_jours_oublies(self):
        """Ce qui a plus de quatre semaines ne reste pas en mémoire."""
        self.surveiller(3)
        for jours, voulu in ((1, 3), (rythme.JOURS, 1), (40, 0)):
            rythme.surveillance(self.dossier, FIN + timedelta(days=jours))
            self.assertEqual(len(rythme._lus), voulu)

    def test_plage_a_cheval_sur_minuit(self):
        jours = self.surveiller(9)
        r = self.calculer([incident(t + timedelta(hours=h), cause=LIGNE) for t in jours[:-1] for h in (23, 24, 25)])
        self.assertEqual((r.etat, r.plage, r.retours[0], r.fois), (PLAGE, (23, 2), 8, None))
        self.assertIn("jamais aux autres heures. Ça vient de plus loin que ta box", dire(r)[1])
        self.assertIn("opérateur", dire(r)[2])

    def test_une_seule_mauvaise_soiree(self):
        """Quarante coupures le même soir ne font pas une habitude."""
        jours = self.surveiller(10)
        r = self.calculer([incident(jours[4] + timedelta(hours=20, minutes=4 * k)) for k in range(40)])
        self.assertEqual((r.etat, r.incidents, sum(r.touchees)), (VIDE, 40, 3))

    def test_pc_allume_seulement_le_soir(self):
        """Tout tombe le soir parce que le PC n'est allumé que le soir : ne pas l'accuser."""
        jours = self.surveiller(10, range(19, 23))
        self.assertEqual(self.calculer([incident(t + timedelta(hours=20)) for t in jours]).etat, APPREND)
        jours = self.surveiller(10, range(16, 24))
        r = self.calculer([incident(t + timedelta(hours=16 + (3 * k + j) % 8)) for k, t in enumerate(jours) for j in (0, 4)])
        self.assertEqual(r.etat, PARTOUT)
        self.assertIn("n'importe quel moment", dire(r)[1])

    def test_le_hasard_n_est_presque_jamais_annonce(self):
        jours, sort, annonces = self.surveiller(14), random.Random(1), 0
        for _ in range(60):
            incidents = []
            for t in jours:
                if sort.random() < 0.7:  # une mauvaise passe de quelques heures, n'importe quand
                    debut = sort.randrange(24)
                    incidents += [incident(t + timedelta(hours=(debut + k) % 24)) for k in range(sort.randint(1, 4))]
            annonces += self.calculer(incidents).etat == PLAGE
        self.assertLessEqual(annonces, 7)

    def test_apprend(self):
        self.assertEqual(dire(self.calculer([]))[:2], ("Vigie apprend tes heures : jour 0 sur 5", "Aucun incident en 0 h de mesures. C'est trop tôt pour dire à quelles heures ça revient."))
        jours = self.surveiller(1)
        titre, detail, _ = dire(self.calculer([incident(jours[0] + timedelta(hours=8))]))
        self.assertIn("jour 2 sur 5", titre)  # avant 5 h, c'est encore la veille
        self.assertIn("1 incident en 24 h de mesures. Ça vient du Wi-Fi", detail)

    def test_ce_qui_ne_compte_pas(self):
        jours = self.surveiller(8)
        vieux = jours[0] - timedelta(days=60)
        r = self.calculer([incident(jours[1], cause=SERVICE), incident(vieux)])
        self.assertEqual((r.etat, r.incidents), (VIDE, 0))

    def test_longue_coupure_et_causes(self):
        jours = self.surveiller(8)
        r = self.calculer([incident(jours[3] + timedelta(hours=9, minutes=50), 130)])
        self.assertEqual([h for h in range(24) if r.touchees[h]], [9, 10, 11, 12])
        base = jours[3] + timedelta(hours=9)
        for source, options in ((rythme.CABLE, {"liaison": "Câble"}), (rythme.PROGRAMME, {"charge": "oui"}), (rythme.LIGNE_INTERNET, {"cause": LIGNE})):
            self.assertEqual(self.calculer([incident(base, **options)]).source, source)
        self.assertIsNone(self.calculer([incident(base), incident(base, cause=LIGNE)]).source)

    def test_quatre_semaines_restent_legeres(self):
        jours = self.surveiller(29)
        incidents = [incident(t + timedelta(hours=h)) for t in jours for h in (3, 12, 20, 21)]
        debut = time.perf_counter()
        premier = self.calculer(incidents)
        lecture = time.perf_counter() - debut
        self.assertEqual(self.calculer(incidents), premier)
        self.assertLess(time.perf_counter() - debut - lecture, 0.1)
        self.assertLess(lecture, 2)
        self.assertLessEqual(len(rythme._lus), rythme.JOURS)


if __name__ == "__main__":
    unittest.main()
