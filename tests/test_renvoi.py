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
import direct
import renvoi
import wasapi
from renvoi import MARCHE, PANNE, RELANCE, SANS_CASQUE, SILENCE, Dosage, Renvoi

JEU, ZIC, DISCORD = r"d:\jeux\essai.exe", r"c:\zic\zic.exe", r"c:\x\discord\app-1\discord.exe"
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
        self.numero, self.etat, self.valeur, self.historique, self.muette = numero, etat, volume, [], False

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

    def __init__(self, prise, cible, cachee):
        self.cachee = cachee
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
        self.ouverts = {7: JEU, 8: ZIC, 9: DISCORD}
        self.seances, self.coupees = {LIBRE: [], CASQUE: [FausseSeance(7), FausseSeance(9)]}, []
        self.defaut, self.heure, self.genre = CASQUE, 1000.0, direct.APPLI
        self.a_part = {LIBRE: wasapi.COUPURE_A_PART}
        self.sorties, self.reste, self.demandes = {}, 1.0, []
        self.moteurs = type("Moteur", (FauxMoteur,), {"tous": []})
        aiguillage = types.SimpleNamespace(lire=lambda n: self.sorties.get(self.ouverts[n]), poser=self.poser)
        for patch in (
            mock.patch.multiple(
                wasapi, Aiguillage=lambda: aiguillage, par_defaut=lambda role=0: self.defaut, a_part=lambda i: self.a_part.get(i, 0), attenuation=lambda _: self.reste,
                seances=lambda i: self.seances.get(i, []), coupee=lambda i: i in self.coupees, couper=lambda i, oui: self.coupees.append(i) if oui else self.coupees.remove(i),
            ),  # fmt: skip
            mock.patch.multiple(detours, ouverts=lambda _: dict(self.ouverts), _traces=dict),
            mock.patch.object(detours.os.path, "exists", lambda _: True),
            mock.patch.object(direct, "en_direct", lambda libre, connus: self.demandes.append(libre) or self.genre),
            mock.patch.object(renvoi, "Moteur", self.moteurs),
            mock.patch.object(renvoi, "time", types.SimpleNamespace(monotonic=lambda: self.heure, sleep=lambda _: None)),
        ):
            patch.start()
        self.addCleanup(mock.patch.stopall)
        self.r = Renvoi(self.dossier, LIBRE, "0.4", "1")

    def poser(self, numero, ident):
        """Comme Windows : l'appli s'arrête d'un côté et reprend de l'autre."""
        chemin, ici = self.ouverts[numero], ident or CASQUE
        self.sorties[chemin] = ident
        for sortie, seances in self.seances.items():
            siennes = [x for x in seances if self.ouverts.get(x.numero) == chemin]
            for x in siennes:
                x.etat = wasapi.ACTIVE if sortie == ici else wasapi.ARRETEE
            if sortie == ici and not siennes:
                seances.append(FausseSeance(numero, 0.5))

    def tours(self, fois=1, ecart=1.1):
        for _ in range(fois):
            self.heure += ecart
            etat = self.r.tour()
        return etat

    def la(self, sortie, numero):
        return next(x for x in self.seances[sortie] if x.numero == numero)

    def gain(self):
        return self.r.moteur.dosage.gain

    def test_un_partage(self):
        """Tout ce qui joue y passe, sauf Discord ; et tout revient."""
        self.assertEqual(self.r.tour(), SILENCE)
        self.assertEqual((self.sorties, self.coupees), ({}, [LIBRE]))  # une notification serait déjà finie
        self.assertEqual(self.tours(), MARCHE)
        self.assertEqual((self.sorties, self.moteurs.tous[0].prise, self.moteurs.tous[0].cible, self.moteurs.tous[0].cachee), ({JEU: LIBRE}, LIBRE, CASQUE, False))
        self.assertEqual((self.la(LIBRE, 7).volume, self.gain()), (1.0, 0.4))
        self.seances[CASQUE].append(FausseSeance(8))  # une deuxième appli se met à jouer en plein partage
        self.tours(2)
        self.assertEqual((self.sorties, self.r.actives), ({JEU: LIBRE, ZIC: LIBRE}, {JEU, ZIC}))
        self.r.recevoir("autres 0.5\n")
        self.r.recevoir("toi 0.8")
        self.tours()
        self.assertEqual((self.la(LIBRE, 7).volume, self.la(LIBRE, 8).volume), (0.5, 0.5))
        self.assertAlmostEqual(self.gain(), 1.6)
        self.assertAlmostEqual(self.r.moteur.dosage.plafond, 1.0)
        self.r.arreter()
        self.assertEqual((self.sorties, self.coupees, self.la(LIBRE, 7).volume, len(self.moteurs.tous), self.moteurs.tous[0].arrete), ({JEU: None, ZIC: None}, [], 0.5, 1, True))
        self.assertEqual((self.la(CASQUE, 7).volume, self.la(CASQUE, 9).volume, list(self.dossier.iterdir())), (1.0, 1.0, []))

    def test_chacune_garde_son_volume(self):
        """Le jeu est à 40 % dans le mélangeur : 100 % pour les autres, et toi tu l'entends comme avant."""
        self.r.recevoir("toi 1")
        self.la(CASQUE, 7).volume = 0.4
        self.tours(2)
        self.assertEqual(self.la(LIBRE, 7).volume, 1.0)
        self.assertAlmostEqual(self.gain(), 0.4)
        self.seances[CASQUE].append(FausseSeance(8, 0.8))  # celle-ci est deux fois plus forte
        self.tours(2)
        self.assertAlmostEqual(self.la(LIBRE, 7).volume * self.gain(), 0.4)
        self.assertAlmostEqual(self.la(LIBRE, 8).volume * self.gain(), 0.8)
        self.assertEqual(self.la(LIBRE, 8).volume, 1.0)

    def test_coupee_expres(self):
        self.la(CASQUE, 7).muette = True
        self.assertEqual((self.tours(3), self.sorties), (SILENCE, {}))

    def test_a_zero(self):
        self.tours(2)
        self.r.recevoir("autres 0")
        self.tours()
        self.assertEqual(self.la(LIBRE, 7).volume, renvoi.MUETTE)
        self.assertAlmostEqual(self.gain(), 400)
        self.r.recevoir("toi 0")
        self.tours()
        self.assertEqual(self.gain(), 0)
        self.r.recevoir("toi 7")
        self.assertEqual(self.r.toi, 1)

    def test_volume_de_windows_sur_la_sortie(self):
        """Une sortie que Windows a baissée se rattrape."""
        self.reste = 0.5
        self.tours(2)
        self.assertAlmostEqual(self.gain(), 0.8)

    def test_ecran_entier(self):
        """Ce qu'il rejoue ne doit pas repartir dans le partage ; une fois vu, il ne change plus d'avis."""
        self.tours(2)
        self.genre = direct.ECRAN
        self.tours()
        self.assertEqual([m.cachee for m in self.moteurs.tous], [False, True])
        self.genre = direct.APPLI
        self.tours(3)
        self.assertEqual((len(self.moteurs.tous), self.moteurs.tous[0].arrete), (2, True))

    def test_fin_du_partage(self):
        self.tours(2)
        self.genre = None
        self.assertEqual([self.tours() for _ in range(4)], [MARCHE, MARCHE, None, None])
        self.assertEqual(self.demandes[0], LIBRE)

    def test_changer_de_partage(self):
        """Discord s'arrête un instant entre les deux."""
        self.tours(2)
        self.genre = None
        self.tours(2)
        self.genre = direct.APPLI
        self.assertEqual(self.tours(4), MARCHE)

    def test_fin_en_silence(self):
        """Rien ne joue : rien ne prouve que c'est fini."""
        self.tours(2)
        self.la(LIBRE, 7).etat, self.genre = wasapi.ARRETEE, None
        self.assertEqual(self.tours(50), SILENCE)
        self.assertIsNone(self.tours(10))

    def test_fermee_puis_relancee(self):
        self.tours(2)
        del self.ouverts[7]
        self.seances[LIBRE] = []
        self.assertEqual(self.tours(), SILENCE)
        self.ouverts[10] = JEU
        self.seances[LIBRE] = [FausseSeance(10, 0.3)]  # Windows l'y fait rejouer tout seul
        self.assertEqual((self.tours(), self.la(LIBRE, 10).volume), (MARCHE, 1.0))
        self.r.arreter()
        self.assertEqual(self.la(LIBRE, 10).volume, 0.5)  # celui d'avant tout, pas celui du dernier lancement

    def test_fermee_a_la_fin(self):
        """Sa sortie reste à rendre : partage.Partage s'en charge."""
        self.tours(2)
        del self.ouverts[7]
        self.r.arreter()
        self.assertEqual(list(detours.Detours(self.dossier).applis), [JEU])

    def test_ne_suit_pas(self):
        def poser(numero, ident):
            self.sorties[self.ouverts[numero]] = ident

        self.r.aiguillage.poser = poser
        self.assertEqual(self.tours(3), SILENCE)
        self.assertEqual(self.tours(2), f"{RELANCE} {JEU}")
        self.la(CASQUE, 7).etat = wasapi.ARRETEE
        self.assertEqual(self.tours(), SILENCE)

    def test_plus_de_casque(self):
        self.tours(2)
        self.defaut = LIBRE  # Windows est passé dessus tout seul : c'est elle qu'on écoute maintenant
        self.assertEqual((self.tours(), self.coupees, self.r.moteur), (SANS_CASQUE, [], None))
        self.defaut = None
        self.assertEqual(self.tours(), SANS_CASQUE)
        self.defaut = ECRAN
        self.assertEqual((self.tours(), self.r.moteur.cible, self.coupees), (MARCHE, ECRAN, [LIBRE]))

    def test_sortie_choisie_avant(self):
        """Une appli que l'utilisateur fait jouer ailleurs y reste. Celle qu'il a mise exprès sur son casque y retourne."""
        self.seances[ECRAN], self.sorties[JEU] = [FausseSeance(8)], CASQUE
        self.tours(2)
        self.assertEqual(self.sorties, {JEU: LIBRE})
        self.r.arreter()
        self.assertEqual(self.sorties, {JEU: CASQUE})

    def test_prise_optique_sans_coupure(self):
        """La couper la ferait taire pour Vigie aussi."""
        self.a_part = {}
        self.tours()
        self.assertEqual(self.coupees, [])

    def test_pannes(self):
        self.moteurs.vivant, self.moteurs.rate = False, 0x8889000A
        etats = [self.tours() for _ in range(12)]
        self.assertEqual((etats[0], etats[-1]), (SILENCE, PANNE))
        self.assertEqual(self.sorties, {})  # rien n'a été détourné tant que rien ne s'entend

    def test_une_panne_passagere(self):
        self.tours()
        self.r.moteur.rate, self.r.moteur.vivant = 0x88890004, False
        self.tours(ecart=2)
        self.assertEqual((len(self.moteurs.tous), self.r.pannes), (2, 1))
        self.tours(ecart=6)
        self.assertEqual((len(self.moteurs.tous), self.r.pannes), (2, 0))

    def test_tourner(self):
        """Chaque état une fois, et tout remis à la fin, même après une erreur."""
        for suite, dits in (([SILENCE, MARCHE, MARCHE, SILENCE, None], [SILENCE, MARCHE, SILENCE]), ([MARCHE, PANNE], [MARCHE, PANNE])):
            recus = []
            with mock.patch.object(self.r, "tour", side_effect=suite), mock.patch.object(self.r, "arreter") as arreter, mock.patch.object(renvoi, "RYTHME_S", 0):
                self.r.tourner(recus.append)
            self.assertEqual((recus, arreter.call_count), (dits, 1))
        with mock.patch.object(self.r, "tour", side_effect=ValueError), mock.patch.object(self.r, "arreter") as arreter, self.assertRaises(ValueError):
            self.r.tourner(recus.append)
        self.assertEqual(arreter.call_count, 1)

    def test_celles_qu_on_ne_touche_pas(self):
        for x, oui in (("mixline\\mixline.exe", True), ("wallpaper_engine\\wallpaper32.exe", True), ("windows\\explorer.exe", True), ("chrome\\chrome.exe", False)):
            self.assertEqual(bool(renvoi._ECARTEES.search("c:\\" + x)), oui, x)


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
