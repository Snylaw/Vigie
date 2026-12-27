import ctypes
import struct
import tempfile
import unittest

import random
from diagnostic import expliquer_lag, lire_parties
from moteur import Journal, Mesure
from performances import CHAUD, FIL, GPU, LIBRE, MEMOIRE, PLAFOND, PROCESSEUR, VRAM, CarteGraphique, Etat, Parties, Resume, fils_du_processus, limite_probable, occupation, occupation_du_fil


def etat(processeur=20, fil=40, memoire=50, gpu=60, temp=60, vram=4.0, images=None):
    """`images` : par seconde."""
    return Etat(processeur, fil, memoire, gpu, 0, temp, 84, vram, 12.0, images and [round(1000 / images, 2)] * images)


class Temperature(unittest.TestCase):
    def test_lecture_impossible(self):
        """116 °C a été lu une fois sur une carte limitée à 84 : elle se serait éteinte avant."""
        carte = CarteGraphique()
        self.addCleanup(carte.fermer)
        carte.poignee, carte.luid, carte.limite, carte._segments = 1, None, 84, lambda _: {}
        for lue, attendue in ((61.2, 61), (90, 90), (104, 104), (116, None), (0, None)):
            carte._demander = lambda *_, lue=lue: ctypes.create_string_buffer(struct.pack("<56xI4x", round(lue * 10)), 64)
            self.assertEqual(carte.lire()[0], attendue, lue)


class Verdict(unittest.TestCase):
    def test_limites(self):
        for attendu, options in (
            (LIBRE, {}),
            (GPU, {"gpu": 99, "fil": 98}),  # les deux à fond : la carte graphique limite
            (FIL, {"gpu": 55, "fil": 97}),
            (PROCESSEUR, {"processeur": 96, "gpu": 70, "fil": 95}),
            (MEMOIRE, {"memoire": 96, "gpu": 99}),
            (VRAM, {"vram": 11.8, "gpu": 99}),
            (CHAUD, {"temp": 86, "gpu": 99}),
        ):
            self.assertEqual(Resume([etat(**options)] * 30).limite(), attendu, options)

    def test_a_sa_limite_d_images(self):
        """Dead by Daylight, bloqué à 120 par ses propres réglages : son processeur est à fond, mais ne le freine pas."""
        for attendu, options in (
            (PLAFOND, {"gpu": 55, "fil": 97}),
            (PLAFOND, {}),
            (PLAFOND, {"processeur": 96, "gpu": 70, "fil": 95}),
            (PLAFOND, {"vram": 11.8}),
            (GPU, {"gpu": 99}),  # dans un décor immobile, elle donne aussi toujours la même cadence
            (MEMOIRE, {"memoire": 96}),
            (CHAUD, {"temp": 86}),
        ):
            self.assertEqual(Resume([etat(**options, images=120)] * 30).limite(), attendu, options)

    def test_ce_qui_n_est_pas_une_limite(self):
        freine = lambda *cadences: Resume([etat(fil=97, images=c) for c in cadences])
        self.assertEqual(freine(*[120] * 240, *[70] * 70).limite(), PLAFOND)  # plus des trois quarts du temps
        self.assertEqual(freine(*[120] * 240, *[70] * 85).limite(), FIL)
        self.assertEqual(freine(*[120] * 26, *[70] * 4).limite(), PLAFOND)  # en direct, sur 30 s : il en faut davantage
        self.assertEqual(freine(*[120] * 25, *[70] * 5).limite(), FIL)
        self.assertEqual(freine(*[119, 120, 121] * 10).limite(), PLAFOND)  # la mesure tremble
        self.assertEqual(freine(*[238, 240, 242] * 10).limite(), PLAFOND)
        self.assertEqual(freine(*[29, 30, 31] * 10).limite(), PLAFOND)
        self.assertEqual(freine(*[117, 120, 123] * 10).limite(), FIL)
        self.assertEqual(freine(*range(80, 110)).limite(), FIL)
        self.assertEqual([freine(*[120] * n).limite() for n in (5, 11, 12)], [FIL, FIL, PLAFOND])  # d'abord trop tôt pour le dire
        self.assertEqual(Resume([etat(fil=97)] * 30).limite(), FIL)  # sans les images, comme avant

    def test_une_vraie_partie_freinee(self):
        """Une cadence qui dérive d'une scène à l'autre, même peu, n'est jamais prise pour une limite."""
        hasard = random.Random(3)
        for _ in range(20):
            r, derive = Resume(), 0.0
            for _ in range(300):
                derive += -derive / 20 + hasard.gauss(0, 0.013)
                r.ajouter(etat(fil=97, images=round(118 * (1 + derive) * hasard.gauss(1, 0.012))))
            self.assertEqual(r.limite(), FIL, r.souvent)

    def test_cadence_exacte(self):
        """Arrondir chaque image au dixième donnait 145 pour un jeu à 144."""
        r = Resume([etat(images=144)] * 10)
        self.assertEqual((r.cadence, r.souvent), (144, "144 (100 %)"))
        self.assertEqual(Resume([etat(images=120)] * 3 + [etat(images=60)]).souvent, "120 (75 %)")
        self.assertEqual(Resume([etat()]).souvent, "")

    def test_pics_courts_ignores(self):
        self.assertEqual(Resume([etat(gpu=99)] * 10 + [etat()] * 20).limite(), LIBRE)
        self.assertEqual(Resume([]).limite(), LIBRE)

    def test_carte_inconnue(self):
        r = Resume([Etat(20, 97, 50, None, None, None, 85, None, None)] * 30)
        self.assertEqual((r.gpu, r.limite()), (None, LIBRE))  # sans la carte graphique, ne pas accuser le processeur


class Lecture(unittest.TestCase):
    def test_occupation(self):
        def nom(pid, moteur, genre):
            return f"pid_{pid}_luid_0x0_0x1_phys_0_eng_{moteur}_engtype_{genre}"

        releves = [(nom(1, 0, "3d"), 40.0), (nom(2, 0, "3d"), 25.0), (nom(1, 12, "3d"), 3.0), (nom(3, 6, "videoencode"), 48.4), (nom(3, 9, "copy"), 90.0)]
        self.assertEqual(occupation(releves), (65, 48))
        self.assertEqual(occupation([]), (0, 0))

    def test_fils(self):
        def processus(numero, fils, suivant):
            bloc = bytearray(256 + 80 * len(fils))
            struct.pack_into("<II", bloc, 0, len(bloc) if suivant else 0, len(fils))
            struct.pack_into("<Q", bloc, 80, numero)
            struct.pack_into("<Q", bloc, 24, 1000 + numero)
            for i, (fil, noyau, reste) in enumerate(fils):
                struct.pack_into("<2q", bloc, 256 + 80 * i, noyau, reste)
                struct.pack_into("<Q", bloc, 256 + 80 * i + 48, fil)
            return bytes(bloc)

        tampon = ctypes.create_string_buffer(processus(4, [(8, 1, 1)], True) + processus(77, [(80, 5, 10), (84, 0, 3)], False))
        self.assertEqual(fils_du_processus(tampon, 77), (1077, {80: 15, 84: 3}))
        self.assertEqual(fils_du_processus(tampon, 99), (0, {}))

    def test_fil_le_plus_charge(self):
        # Windows n'a compté que 60 % du temps, mais les cycles disent un cœur et quart.
        self.assertEqual(occupation_du_fil({1: 0, 2: 0}, {1: 80, 2: 20, 3: 500}, 1.25), 100)
        self.assertEqual(occupation_du_fil({1: 0, 2: 0}, {1: 50, 2: 50}, 1.0), 50)
        self.assertEqual(occupation_du_fil({1: 5}, {1: 5}, 0.0), 0)


class Suivi(unittest.TestCase):
    def setUp(self):
        self.ouverts = {10: r"C:\Jeux\partie.exe", 11: r"C:\chrome.exe", 12: r"C:\Discord.exe", 13: r"C:\Jeux\autre.exe"}
        self.p = Parties(lambda n: self.ouverts.get(n, ""))
        self.jeux = {r"c:\jeux\partie.exe", r"c:\jeux\autre.exe"}

    def jouer(self, debut, duree, processus):
        finies = []
        for t in range(debut, debut + duree):
            numero, nom = self.p.jeu_devant(self.jeux, processus)
            finies += [f for f in [self.p.ajouter(1_800_000_000 + t, numero, nom, etat() if nom else None)] if f]
        return finies

    def test_jeu_devant(self):
        self.assertEqual(self.p.jeu_devant(self.jeux, 10), (10, "partie"))
        self.assertEqual(self.p.jeu_devant(self.jeux, 11), (None, None))
        self.assertEqual(self.p.jeu_devant(self.jeux, 12), (None, None))

    def test_retour_au_bureau_puis_fermeture(self):
        self.assertEqual(self.jouer(0, 200, 10) + self.jouer(200, 100, 11) + self.jouer(300, 100, 10), [])
        self.assertEqual(self.p.en_cours()["durée (s)"], "399")
        del self.ouverts[10]
        (fiche,) = self.jouer(400, 5, 11)
        self.assertEqual((fiche["jeu"], fiche["durée (s)"], fiche["limite"], fiche["carte graphique (%)"]), ("partie", "399", LIBRE, "60"))
        self.assertEqual((fiche["images/s"], fiche["images/s le plus souvent"]), ("", ""))
        self.assertIsNone(self.p.en_cours())

    def test_cadence_notee(self):
        for t in range(200):
            self.p.ajouter(1_800_000_000 + t, 10, "partie", etat(fil=97, images=120))
        fiche = self.p.terminer()
        self.assertEqual((fiche["limite"], fiche["images/s"], fiche["images/s le plus souvent"]), (PLAFOND, "120", "120 (100 %)"))
        self.assertEqual(fiche["cœur le plus chargé (%)"], "97")

    def test_coeur_le_plus_charge(self):
        """En moyenne, sur les seules secondes où Windows l'a dit."""
        for t in range(200):
            self.p.ajouter(1_800_000_000 + t, 10, "partie", etat(fil=80 if t % 4 == 0 else 60 if t % 4 == 1 else None))
        self.assertEqual(self.p.terminer()["cœur le plus chargé (%)"], "70")
        for t in range(200):
            self.p.ajouter(1_900_000_000 + t, 10, "partie", etat(fil=None))
        self.assertEqual(self.p.terminer()["cœur le plus chargé (%)"], "")

    def test_limite_probable(self):
        """Les parties d'avant la 3.18 ne disaient pas la cadence la plus tenue : un cœur à fond tout près de 120 images par seconde, c'est le jeu qui s'arrête là."""
        ancienne = {"limite": FIL, "images/s": "118"}
        self.assertEqual(limite_probable(ancienne), 120)
        for autre in ({"images/s": "110"}, {"images/s": ""}, {"images/s": "121"}, {"limite": GPU}, {"images/s le plus souvent": "118 (40 %)"}):
            self.assertIsNone(limite_probable(ancienne | autre), autre)

    def test_longue_absence_et_changement_de_jeu(self):
        self.jouer(0, 200, 10)
        self.assertEqual(len(self.jouer(200, 400, 11)), 1)
        self.jouer(600, 200, 10)
        self.assertEqual([f["jeu"] for f in self.jouer(800, 5, 13)], ["partie"])

    def test_trop_courte(self):
        self.jouer(0, 60, 10)
        self.assertIsNone(self.p.terminer())

    def test_journal(self):
        self.jouer(0, 200, 10)
        fiche = self.p.terminer()
        with tempfile.TemporaryDirectory() as d:
            Journal(d).partie(fiche)
            self.assertEqual(lire_parties(d), [fiche])


class Lag(unittest.TestCase):
    def lag(self, **options):
        mesures = []
        for i in range(30):
            m = Mesure(1_800_000_000 - 30 + i, 4, [7, 8], True, "Câble")
            m.pc = etat(**options)
            mesures.append(m)
        return expliquer_lag(mesures, 1_800_000_000)

    def test_pc(self):
        f = self.lag(gpu=99)
        self.assertEqual(f["cause"], "Ce PC")
        self.assertIn("La carte graphique donne tout (99 % en moyenne", f["explication"])

    def test_a_sa_limite_d_images(self):
        """Le PC tient la limite du jeu : ce n'est pas lui."""
        f = self.lag(gpu=55, fil=97, images=120)
        self.assertEqual(f["cause"], "Pas la connexion")
        self.assertIn("Le PC aussi avait de la marge", f["explication"])

    def test_marge(self):
        f = self.lag()
        self.assertEqual(f["cause"], "Pas la connexion")
        self.assertIn("carte graphique 60 %", f["explication"])
        self.assertIn("du côté du jeu ou de son serveur", f["explication"])


if __name__ == "__main__":
    unittest.main()
