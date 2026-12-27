import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from array import array
from pathlib import Path
from unittest import mock

import detours
import renvoi
import wasapi
from renvoi import FERMEE, MARCHE, PANNE, RELANCE, SANS_CASQUE, SILENCE, Dosage, Renvoi

JEU = os.path.abspath(__file__).lower()
LIBRE, CASQUE, ECRAN = "libre", "casque", "ecran"


class TestDosage(unittest.TestCase):
    def fort(self, d, valeur=0.5, fois=1):
        """La valeur la plus forte qui sort, après `fois` paquets."""
        for _ in range(fois):
            r = d.appliquer(array("f", [valeur, -valeur] * 480))
        return max(map(abs, r))

    def test_volume(self):
        d = Dosage()
        for gain in (0.4, 1.0, 0.0):
            d.gain = gain
            self.assertAlmostEqual(self.fort(d, fois=40), 0.5 * gain, places=5)
        d.gain, d.plafond = 5.0, 1.0  # le jeu est à 20 % pour les autres, l'utilisateur à 100 %
        self.assertAlmostEqual(self.fort(d, 0.2, 40), 1.0, places=5)

    def test_sans_claquement(self):
        """Une hausse prend plusieurs paquets ; dans chacun, le volume glisse."""
        d = Dosage()
        d.gain = 1.0
        r = d.appliquer(array("f", [0.5] * 960))
        self.assertLess(max(r), 0.01)
        self.fort(d, fois=40)
        d.gain = 0.0
        r = d.appliquer(array("f", [0.5] * 960))
        self.assertAlmostEqual(r[0], 0.5, places=5)
        self.assertEqual(r[0], r[1])  # les deux oreilles ensemble
        self.assertTrue(all(a >= b for a, b in zip(r, r[1:])))
        self.assertLess(r[-1], 0.01)

    def test_jamais_plus_fort_que_voulu(self):
        """0 % pour les autres : tout est multiplié par 1000. Si l'appli remonte son volume toute seule, rien ne doit exploser."""
        d = Dosage()
        d.gain, d.plafond = 400.0, 0.4
        self.assertAlmostEqual(self.fort(d, 0.001, 60), 0.4, places=3)
        self.assertLessEqual(self.fort(d, 1.0), 0.4201)

    def test_silence(self):
        d = Dosage()
        d.gain = 0.7
        self.assertEqual(self.fort(d, 0.0, 40), 0)
        self.assertAlmostEqual(d.fait, 0.7)


class FausseSeance:
    def __init__(self, numero, volume=1.0, etat=wasapi.ACTIVE):
        self.numero, self.etat, self.valeur, self.historique = numero, etat, volume, []

    @property
    def volume(self):
        return self.valeur

    @volume.setter
    def volume(self, v):
        self.historique.append(v)
        self.valeur = v


class FauxMoteur:
    tous = []
    rate = None
    vivant = True

    def __init__(self, prise, cible):
        self.prise, self.cible, self.dosage, self.pret, self.arrete = prise, cible, Dosage(), threading.Event(), False
        self.pret.set()
        self.tous.append(self)

    def start(self):
        pass

    def is_alive(self):
        return self.vivant and not self.arrete

    def arreter(self):
        self.arrete = True


class TestRenvoi(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = Path(dossier.name)
        self.ouverts, self.seances, self.coupees = {7: JEU, 8: "autre"}, {LIBRE: [], CASQUE: []}, []
        self.defaut, self.branchees, self.heure = CASQUE, {LIBRE, CASQUE, ECRAN}, 1000.0
        self.a_part = {LIBRE: wasapi.COUPURE_A_PART}
        self.sorties, self.reste = {}, 1.0
        self.moteurs = type("Moteur", (FauxMoteur,), {"tous": []})
        aiguillage = types.SimpleNamespace(lire=lambda n: self.sorties.get(self.ouverts[n]), poser=lambda n, i: self.sorties.__setitem__(self.ouverts[n], i))
        for patch in (
            mock.patch.multiple(
                wasapi, Aiguillage=lambda: aiguillage, par_defaut=lambda role=0: self.defaut, branchee=lambda i: i in self.branchees, a_part=lambda i: self.a_part.get(i, 0),
                attenuation=lambda _: self.reste, seances=lambda i: self.seances.get(i, []), coupee=lambda i: i in self.coupees,
                couper=lambda i, oui: self.coupees.append(i) if oui else self.coupees.remove(i), sorties=lambda: [types.SimpleNamespace(ident=i) for i in self.branchees],
            ),  # fmt: skip
            mock.patch.multiple(detours, ouverts=lambda _: dict(self.ouverts), _traces=dict),
            mock.patch.object(renvoi, "Moteur", self.moteurs),
            mock.patch.object(renvoi, "time", types.SimpleNamespace(monotonic=lambda: self.heure, sleep=lambda _: None)),
        ):
            patch.start()
        self.addCleanup(mock.patch.stopall)
        self.r = Renvoi(self.dossier, JEU.upper(), LIBRE, "0.4", "1")

    def gain(self):
        return self.r.moteur.dosage.gain

    def test_un_partage(self):
        r = self.r
        self.assertEqual(r.tour(), SILENCE)
        self.assertEqual((self.sorties, self.coupees, self.moteurs.tous[0].prise, self.moteurs.tous[0].cible), ({JEU: LIBRE}, [LIBRE], LIBRE, CASQUE))
        s = FausseSeance(7, 0.4)
        self.seances[LIBRE] = [s, FausseSeance(8, 0.3)]
        self.assertEqual((r.tour(), s.volume, self.seances[LIBRE][1].volume), (MARCHE, 1.0, 0.3))  # les autres applis ne bougent pas
        self.assertAlmostEqual(self.gain(), 0.4)
        r.recevoir("autres 0.5\n")
        r.recevoir("toi 0.8")
        r.tour()
        self.assertEqual(s.volume, 0.5)
        self.assertAlmostEqual(self.gain(), 1.6)
        self.assertAlmostEqual(r.moteur.dosage.plafond, 0.8)
        r.arreter()
        self.assertEqual((self.sorties, self.coupees, s.volume, len(self.moteurs.tous), self.moteurs.tous[0].arrete), ({JEU: None}, [], 0.4, 1, True))
        self.assertEqual(list(self.dossier.iterdir()), [])

    def test_a_zero(self):
        s = FausseSeance(7)
        self.seances[LIBRE] = [s]
        self.r.recevoir("autres 0")
        self.r.tour()
        self.assertEqual(s.volume, renvoi.MUETTE)
        self.assertAlmostEqual(self.gain(), 400)
        self.r.recevoir("toi 0")
        self.r.tour()
        self.assertEqual(self.gain(), 0)
        self.r.recevoir("toi 7")
        self.assertEqual(self.r.toi, 1)

    def test_volume_de_windows_sur_la_sortie(self):
        """Une sortie que Windows a baissée se rattrape."""
        self.reste, self.seances[LIBRE] = 0.5, [FausseSeance(7)]
        self.r.tour()
        self.assertAlmostEqual(self.gain(), 0.8)

    def test_fermee_puis_relancee(self):
        self.seances[LIBRE] = [FausseSeance(7)]
        self.r.recevoir("autres 0.5")
        self.r.tour()
        del self.ouverts[7]
        self.seances[LIBRE] = []
        self.assertEqual(self.r.tour(), FERMEE)
        self.ouverts[9] = JEU
        self.seances[LIBRE] = [FausseSeance(9, 0.5)]  # Windows a retenu son volume sur cette sortie
        self.assertEqual((self.r.tour(), self.seances[LIBRE][0].volume), (MARCHE, 0.5))
        self.r.arreter()
        self.assertEqual(self.seances[LIBRE][0].volume, 1.0)  # celui d'avant tout, pas celui du dernier lancement

    def test_joue_encore_ailleurs(self):
        self.seances[CASQUE] = [FausseSeance(7)]
        self.assertEqual(self.r.tour(), SILENCE)
        self.heure += 4
        self.assertEqual(self.r.tour(), RELANCE)
        self.seances[LIBRE] = [FausseSeance(7)]
        self.assertEqual(self.r.tour(), MARCHE)

    def test_plus_de_casque(self):
        self.r.tour()
        self.defaut = LIBRE  # Windows est passé dessus tout seul : c'est elle qu'on écoute maintenant
        self.assertEqual((self.r.tour(), self.coupees, self.r.moteur), (SANS_CASQUE, [], None))
        self.defaut = None
        self.assertEqual(self.r.tour(), SANS_CASQUE)
        self.defaut = ECRAN
        self.assertEqual((self.r.tour(), self.r.moteur.cible, self.coupees), (SILENCE, ECRAN, [LIBRE]))

    def test_sortie_choisie_avant(self):
        """L'appli jouait déjà ailleurs que le reste : c'est là qu'on l'entend."""
        self.sorties[JEU] = ECRAN
        self.r.tour()
        self.r.tour()
        self.assertEqual(self.r.moteur.cible, ECRAN)
        self.branchees.discard(ECRAN)
        self.r.tour()
        self.assertEqual(self.r.moteur.cible, CASQUE)
        self.r.arreter()
        self.assertEqual(self.sorties[JEU], ECRAN)

    def test_prise_optique_sans_coupure(self):
        """La couper la ferait taire pour Vigie aussi."""
        self.a_part = {}
        self.r.tour()
        self.assertEqual(self.coupees, [])

    def test_pannes(self):
        self.moteurs.vivant, self.moteurs.rate = False, 0x8889000A
        etats = []
        for _ in range(12):
            etats.append(self.r.tour())
            self.heure += 1.1
        self.assertEqual((etats[0], etats[-1]), (SILENCE, PANNE))
        self.assertEqual(self.sorties, {})  # rien n'a été détourné tant que rien ne s'entend

    def test_une_panne_passagere(self):
        self.r.tour()
        self.r.moteur.rate, self.r.moteur.vivant = 0x88890004, False
        self.heure += 2
        self.r.tour()
        self.assertEqual((len(self.moteurs.tous), self.r.pannes), (2, 1))
        self.heure += 6
        self.r.tour()
        self.assertEqual((len(self.moteurs.tous), self.r.pannes), (2, 0))

    def test_tourner(self):
        """Chaque état une fois, et tout remis à la fin, même après une erreur."""
        suite, dits = iter([SILENCE, MARCHE, MARCHE, FERMEE, "fin"]), []

        def tour():
            x = next(suite)
            if x == "fin":
                self.r.fini = True
                return FERMEE
            return x

        with mock.patch.object(self.r, "tour", tour), mock.patch.object(self.r, "arreter") as arreter, mock.patch.object(renvoi, "RYTHME_S", 0):
            self.r.tourner(dits.append)
        self.assertEqual((dits, arreter.call_count), ([SILENCE, MARCHE, FERMEE], 1))
        self.r.fini = False
        with mock.patch.object(self.r, "tour", side_effect=ValueError), mock.patch.object(self.r, "arreter") as arreter, self.assertRaises(ValueError):
            self.r.tourner(dits.append)
        self.assertEqual(arreter.call_count, 1)

    def test_oubliee(self):
        """Dix minutes sans le jeu : le partage est fini."""
        self.ouverts.clear()
        with mock.patch.object(renvoi, "RYTHME_S", 0), mock.patch.object(self.r, "tour", side_effect=lambda: setattr(self, "heure", self.heure + 100) or FERMEE) as tour:
            self.r.tourner(lambda _: None)
        self.assertEqual(tour.call_count, 7)


class TestProgramme(unittest.TestCase):
    def test_les_ordres(self):
        """Un tuyau coupé vaut « fin » : Vigie s'est fermée, même brutalement."""
        lire, ecrire = os.pipe()
        recus = []
        vrai = os.read
        with mock.patch.object(renvoi, "os", types.SimpleNamespace(read=lambda _, n: vrai(lire, n))):
            fil = threading.Thread(target=renvoi._ecouter, args=(types.SimpleNamespace(recevoir=recus.append),))
            fil.start()
            for x in (b"toi 0.", b"4\nautres 1\nto", b"i 0.5\n"):
                os.write(ecrire, x)
            os.close(ecrire)
            fil.join(5)
        os.close(lire)
        self.assertEqual(recus, ["toi 0.4", "autres 1", "toi 0.5", "fin"])

    def test_lance_de_travers(self):
        """Il ne dit qu'un mot, n'affiche rien, et ne touche à aucun son."""
        r = subprocess.run([sys.executable, renvoi.__file__], capture_output=True, stdin=subprocess.DEVNULL, timeout=30, check=False)
        self.assertEqual((r.stdout.split(), r.stderr, r.returncode), ([PANNE.encode()], b"", 1))

    def test_leger(self):
        """Le moteur tourne à côté d'un jeu : ni fenêtre ni réseau chargés pour rien."""
        r = subprocess.run([sys.executable, "-c", "import sys, renvoi; print(*sys.modules)"], capture_output=True, text=True, timeout=30, check=True, cwd=os.path.dirname(renvoi.__file__))
        self.assertFalse({"tkinter", "ssl", "socket", "subprocess", "surveille"} & set(r.stdout.split()))
