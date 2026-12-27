import math
import threading
import types
import unittest
from array import array
from unittest import mock

import egaliseur as e
import son
from egaliseur import CASQUE, MICRO


class FauxFlux:
    """Un appareil audio qui n'existe pas : rien ne joue, rien n'est enregistré."""

    ouverts, dit, casse = [], b"", ""

    def __init__(self, sens, numero, canaux, combien):
        if self.casse == sens:
            raise son.Muet
        self.sens, self.numero, self.canaux, self.poignee, self.joue, self.ferme = sens, numero, canaux, None, [], False
        self.blocs = [(types.SimpleNamespace(raw=self.dit), types.SimpleNamespace(recus=len(self.dit))) for _ in range(combien)]
        self.ouverts.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.ferme = True

    def _faire(self, *_):
        return 0

    def envoyer(self, i):
        pass

    def attendre(self, i, fin):
        return not fin.is_set()


class TestSon(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.multiple(FauxFlux, ouverts=[], dit=b"", casse="").start()
        mock.patch.object(son, "_Flux", FauxFlux).start()
        mock.patch.object(son.ctypes, "memmove", lambda vers, octets, n: FauxFlux.ouverts[-1].joue.append(octets)).start()

    def test_appareils(self):
        """Ceux de ce PC, s'il en a."""
        for ecran in (CASQUE, MICRO):
            trouves = son.appareils(ecran)
            self.assertEqual(sorted(x.numero for x in trouves), list(range(len(trouves))))
            self.assertTrue(all(x.nom and e._GUID.fullmatch(x.guid) for x in trouves), trouves)

    def test_ce_qui_s_entend_est_ce_qui_est_calcule(self):
        suite = e.filtres(e.preset(CASQUE, "Pas et tirs").gains) + [e.passe_haut(80)]
        for hz in (100, 2000, 9000):
            chaine = son.Chaine(suite)
            note = [math.sin(math.tau * hz * i / son.TAUX) for i in range(9600)]
            sortie = [v for i in range(0, 9600, 2400) for v in chaine(note[i : i + 2400])][4800:]
            force = 20 * math.log10(math.sqrt(2 * sum(v * v for v in sortie) / len(sortie)))
            self.assertAlmostEqual(force, e.reponse(suite, hz), delta=0.1)

    def test_demo(self):
        """Jamais écrasée, même tous les curseurs en haut ; et pas de craquement d'un réglage à l'autre."""
        d = son.Demo(0, [])
        blocs = d.blocs()
        for gains in (e.PLAT, (12,) * 10, (-12,) * 10, e.preset(CASQUE, "Basses").gains):
            d.regler(e.filtres(gains))
            for _ in range(12):
                bloc = next(blocs)
                self.assertEqual(len(bloc), 4 * son.BLOC)
                self.assertLess(max(map(abs, array("h", bloc))), 32767, gains)
        for rang in range(5):  # à des moments différents du grondement
            d.regler(e.filtres((12, 12, 12) + (0,) * 7))
            suite = b"".join(next(blocs) for _ in range(13))
            d.regler([])
            suite += next(blocs)
            gauche = array("h", suite)[0::2]
            ici = 13 * son.BLOC
            saut = max(abs(b - a) for a, b in zip(gauche[ici - 3 : ici + 2], gauche[ici - 2 : ici + 3]))
            self.assertLess(saut, 120, rang)

    def test_demo_s_arrete(self):
        d = son.Demo(3, [])
        d.start()
        while not (FauxFlux.ouverts and len(FauxFlux.ouverts[0].joue) > 5):
            self.assertTrue(d.is_alive())
        d.arreter()
        d.join(3)
        flux = FauxFlux.ouverts[0]
        self.assertEqual((d.is_alive(), d.rate, flux.ferme, flux.numero, flux.canaux), (False, False, True, 3, 2))

    def test_debranche(self):
        for casse, ecoute in (("Out", son.Demo(0, [])), ("In", son.Essai(0, 0, [], 0))):
            FauxFlux.casse = casse
            ecoute.run()
            self.assertTrue(ecoute.rate)

    def test_micro_rejoue_puis_oublie(self):
        """Cinq secondes, avec le réglage et le volume choisis."""
        FauxFlux.dit = array("h", [4000, -4000] * (son.BLOC // 2)).tobytes()
        x = son.Essai(1, 2, [], 6)
        x.run()
        micro, casque = FauxFlux.ouverts
        self.assertEqual((micro.sens, micro.numero, casque.sens, casque.numero, casque.canaux), ("In", 1, "Out", 2, 1))
        self.assertEqual((x.etape, x.reste, x.rate, micro.ferme, casque.ferme, len(casque.joue)), (son.FINI, 0, False, True, True, son.ENREGISTRER))
        self.assertAlmostEqual(array("h", casque.joue[0])[0], 4000 * 10 ** (6 / 20), delta=2)
        self.assertAlmostEqual(x.niveau[0], 20 * math.log10(4000 / 32768) + 6, delta=0.1)

    def test_micro_arrete_en_route(self):
        x = son.Essai(1, 2, [], 0)
        x.arreter()
        x.run()
        self.assertEqual((x.niveau, x.rate, [f.sens for f in FauxFlux.ouverts]), (None, False, ["In"]))

    def test_micro_bloque_par_windows(self):
        """Il s'ouvre, mais ne donne rien."""
        x = son.Essai(1, 2, [], 0)
        x.run()
        self.assertTrue(x.rate)

    def test_juger(self):
        silence, voix, fort = [0] * 100, [3000, -3000] * 50, [32767, -32768] * 50
        self.assertLess(son.juger([silence] * 10)[0], -90)
        niveau, ecrases = son.juger([silence] * 5 + [voix] * 5)  # on ne parle pas tout le temps
        self.assertTrue(son.FAIBLE_DB < niveau < -15 and ecrases == 0, niveau)
        self.assertEqual(son.juger([fort] * 3)[1], 1)

    def test_un_appareil_muet_ne_bloque_pas(self):
        mock.patch.stopall()
        flux, fin = mock.Mock(blocs=[(None, mock.Mock(etat=0))]), mock.Mock(wait=lambda s: False)
        self.assertRaises(son.Muet, son._Flux.attendre, flux, 0, fin)
        self.assertFalse(son._Flux.attendre(flux, 0, mock.Mock(wait=lambda s: True)))
        flux.blocs[0][1].etat = 1
        self.assertTrue(son._Flux.attendre(flux, 0, threading.Event()))


if __name__ == "__main__":
    unittest.main()
