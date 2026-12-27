import gc
import threading
import unittest
from unittest import mock

import detours
import direct
import wasapi


class TestLecture(unittest.TestCase):
    """Les vraies sorties du PC, seulement lues ; un PC sans aucune passe aussi."""

    def test_tout_se_lit(self):
        lu = []

        def lire():
            wasapi.ouvrir_com()
            sorties = wasapi.sorties()
            seances = [x for s in sorties for x in wasapi.seances(s.ident)]
            self.assertEqual(wasapi.idents(), [s.ident for s in sorties])
            lu.append((sorties, wasapi.par_defaut(), [(wasapi.branchee(s.ident), wasapi.coupee(s.ident), wasapi.a_part(s.ident)) for s in sorties], seances, [wasapi.volume(s.ident) for s in sorties], [x.muette for x in seances]))

        fil = threading.Thread(target=lire)
        fil.start()
        fil.join(20)
        (sorties, defaut, etats, seances, volumes, muettes), noms = lu[0], [s.nom for s in lu[0][0]]
        self.assertIn(defaut, [None, *(s.ident for s in sorties)])
        self.assertEqual(etats, [(True, s.coupee, s.a_part) for s in sorties])
        self.assertTrue(all(noms) and all(s.canaux >= 1 for s in sorties))
        self.assertTrue(all(0 <= x <= 1 for x in volumes) and set(muettes) <= {True, False})
        self.assertTrue(all(x.numero and x.etat in (wasapi.ARRETEE, wasapi.ACTIVE) for x in seances))

    def test_appareil_inconnu(self):
        wasapi.ouvrir_com()
        self.assertFalse(wasapi.branchee("{0.0.0.00000000}.{00000000-0000-0000-0000-000000000000}"))
        self.assertEqual(wasapi.seances("rien"), [])
        with self.assertRaises(wasapi.Rate):
            wasapi.appareil("rien")

    def test_rien_ne_reste(self):
        """Chaque objet de Windows est rendu dès qu'il ne sert plus : renvoi.py les relit trois fois par seconde, pendant des heures."""
        wasapi.ouvrir_com()

        def lire():
            for i in wasapi.idents():
                wasapi.coupee(i), wasapi.a_part(i), wasapi.volume(i), wasapi.attenuation(i)
                [(x.volume, x.muette, x.etat) for x in wasapi.seances(i)]
            wasapi.par_defaut(), wasapi.sorties(), direct.en_direct(wasapi.par_defaut(), detours.ouverts({}))

        gc.collect()
        gc.disable()
        self.addCleanup(gc.enable)
        lire()
        self.assertEqual([x for x in gc.get_objects() if isinstance(x, wasapi.Objet)], [])

    def test_attenuation(self):
        """Un volume réglé par l'appareil lui-même ne change pas ce qu'on écoute."""
        with mock.patch.multiple(wasapi, a_part=lambda _: wasapi.VOLUME_A_PART):
            self.assertEqual(wasapi.attenuation("x"), 1)
        with mock.patch.multiple(wasapi, a_part=lambda _: wasapi.COUPURE_A_PART, activer=mock.Mock(), appareil=mock.Mock(), _db=lambda _: -20):
            self.assertAlmostEqual(wasapi.attenuation("x"), 0.1)

    def test_guid(self):
        self.assertEqual(wasapi.guid("00112233-4455-6677-8899-aabbccddeeff").hex(), "33221100554477668899aabbccddeeff")
