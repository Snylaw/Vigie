import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from performances import Etat
from priorites import AUTO, BASSE, CHALEUR_S, COUPE, DECIDER_S, INUTILE, MEILLEURES, NORMALE, REFAIRE_S, TOUJOURS, UTILE, Energie, Priorites, _k, bridage


NOM = f"vigie-derriere-{os.getpid()}.exe"  # deux séries de tests peuvent tourner ensemble


def priorite(p):
    return _k.GetPriorityClass(int(p._handle))


class TestPriorites(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(dossier.cleanup)
        self.derriere, self.jeu = Path(dossier.name) / NOM, Path(dossier.name) / "vigie-jeu.exe"
        for x in (self.derriere, self.jeu):
            shutil.copyfile(r"C:\Windows\System32\PING.EXE", x)
        self.p = Priorites((f"\\{NOM}",))

    def lancer(self, quoi, options=0):
        p = subprocess.Popen([quoi, "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW | options)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def test_partie(self):
        a, jeu, deja_bas = self.lancer(self.derriere), self.lancer(self.jeu), self.lancer(self.derriere, BASSE)
        etat = lambda: [priorite(x) for x in (a, jeu, deja_bas)]
        self.p.suivre(True, 0)
        self.assertEqual(etat(), [NORMALE, NORMALE, BASSE])  # pas activé
        self.p.actif = True
        self.p.suivre(False, 1)
        self.assertEqual(etat(), [NORMALE, NORMALE, BASSE])
        self.p.suivre(True, 2)
        self.assertEqual(etat(), [BASSE, NORMALE, BASSE])
        tardif = self.lancer(self.derriere)
        self.p.suivre(True, 2 + REFAIRE_S)
        self.assertEqual(priorite(tardif), BASSE)
        self.p.suivre(False, 70)
        self.assertEqual((etat(), priorite(tardif)), ([NORMALE, NORMALE, BASSE], NORMALE))

    def test_annuler_pendant_une_partie(self):
        a = self.lancer(self.derriere)
        self.p.actif = True
        self.p.suivre(True, 0)
        self.p.actif = False
        self.p.suivre(True, 1)
        self.assertEqual(priorite(a), NORMALE)

    def test_leger(self):
        debut = time.perf_counter()
        self.p.actif = True
        self.p.suivre(True, 0)
        self.assertLess(time.perf_counter() - debut, 0.5)


JEU, AUTRE = (4, "Roblox"), (5, "ROB RUN")


def pc(fil=30, gpu=40, processeur=20, temp=60, images=None):
    return Etat(processeur, fil, 50, gpu, 0, temp, 84, 2, 12, images and [1000 / images] * images)


LEGER, LOURD, CARTE = pc(), pc(100, 60, 60), pc(100, 99)


class FausseEnergie(Energie):
    def __init__(self, mode=bytes(16), batterie=False, portable=False):
        self.notes = []
        super().__init__(self.notes.append)
        self.mode, self.choix, self.branche = mode, AUTO, (batterie, portable)
        self._regarder_la_chaleur = lambda t: None

    def _courant(self):
        return self.branche

    def lire(self):
        return self.mode

    def _mettre(self, octets):
        self.mode = octets

    def jouer(self, secondes, etat, jeu=JEU):
        for t in range(secondes):
            self.suivre(jeu, etat, t)
        return self.mode == MEILLEURES


class TestEnergie(unittest.TestCase):
    def test_jeu_leger(self):
        """Roblox sur un portable : rien ne force, rien ne change."""
        e = FausseEnergie(portable=True)
        self.assertFalse(e.jouer(1200, LEGER))
        self.assertEqual((e.etat, e.notes), (INUTILE, []))
        self.assertIn("Roblox n'en a pas besoin", e.dire())

    def test_jeu_retenu_par_le_processeur(self):
        e = FausseEnergie()
        self.assertFalse(e.jouer(DECIDER_S - 1, LOURD))  # pas tout de suite
        self.assertTrue(e.jouer(1, LOURD))
        self.assertEqual((e.etat, e.notes), (UTILE, [bytes(16).hex()]))
        e.suivre(None)
        self.assertEqual((e.mode, e.notes[1:]), (bytes(16), [""]))
        self.assertTrue(e.jouer(1, LOURD))  # de retour dans le même jeu : déjà décidé

    def test_carte_graphique_a_fond(self):
        """Le processeur n'y est pour rien : le pousser ne ferait que chauffer."""
        self.assertFalse(FausseEnergie().jouer(600, CARTE))
        self.assertFalse(FausseEnergie().jouer(600, pc(100, None)))
        self.assertTrue(FausseEnergie().jouer(600, pc(None, None, 95)))

    def test_jeu_a_sa_limite_d_images(self):
        """Bloqué à 120 et tenu sans la pleine puissance : elle ne ferait que chauffer."""
        a_sa_limite, plus_bas = pc(100, 60, 60, images=120), [pc(100, 60, 60, images=80 + i % 25) for i in range(200)]
        e = FausseEnergie(portable=True)
        self.assertFalse(e.jouer(900, a_sa_limite))
        self.assertEqual((e.etat, e.notes), (INUTILE, []))
        # Une scène plus lourde : le jeu ne tient plus sa limite, le processeur le freine vraiment.
        for x in plus_bas:
            pousse = e.jouer(1, x)
        self.assertTrue(pousse)
        # Revenu à sa limite grâce à elle : ne pas l'enlever, il retomberait.
        self.assertTrue(e.jouer(900, a_sa_limite))
        # Le jeu suivant repart de zéro.
        self.assertFalse(e.jouer(DECIDER_S - 1, LOURD, AUTRE))
        self.assertTrue(e.jouer(1, LOURD, AUTRE))

    def test_ecran_de_chargement(self):
        e = FausseEnergie()
        for _ in range(4):
            self.assertFalse(e.jouer(40, LOURD))
            self.assertFalse(e.jouer(90, LEGER))

    def test_jeu_devenu_leger(self):
        e = FausseEnergie()
        self.assertTrue(e.jouer(300, LOURD))
        self.assertTrue(e.jouer(60, LEGER))
        self.assertFalse(e.jouer(120, LEGER))
        self.assertTrue(FausseEnergie().jouer(900, LOURD))

    def test_ne_fait_pas_le_yoyo(self):
        """Poussé, le processeur respire un peu mieux : ce n'est pas une raison d'arrêter."""
        e = FausseEnergie()
        e.jouer(100, LOURD)
        self.assertTrue(e.jouer(900, pc(72, 60, 50)))

    def test_chaleur(self):
        chaud = pc(100, 60, 60, 80)
        fixe, portable = FausseEnergie(), FausseEnergie(portable=True)
        for e in (fixe, portable):
            self.assertTrue(e.jouer(100, LOURD))
        self.assertTrue(fixe.jouer(60, chaud))
        self.assertFalse(portable.jouer(CHALEUR_S, chaud))
        self.assertFalse(portable.jouer(900, LOURD))  # plus de toute la partie
        self.assertIn("chauffait trop", portable.dire())
        self.assertFalse(fixe.jouer(CHALEUR_S, pc(100, 60, 60, 84)))
        e = FausseEnergie(portable=True)
        e.jouer(100, LOURD)
        e.bride = 1
        self.assertTrue(e.jouer(1, LOURD))
        e.bride = 2  # Windows ralentit déjà le processeur, et ce n'est pas une erreur
        self.assertFalse(e.jouer(1, LOURD))

    def test_une_temperature_mal_lue(self):
        """Une seule lecture fausse ne doit pas arrêter la pleine puissance pour toute la partie."""
        e = FausseEnergie()
        self.assertTrue(e.jouer(100, LOURD))
        for _ in range(20):
            self.assertTrue(e.jouer(CHALEUR_S - 1, pc(100, 60, 60, 95)))
            self.assertTrue(e.jouer(1, LOURD))
            self.assertTrue(e.jouer(1, pc(100, 60, 60, None)))

    def test_windows_ralentit_deux_fois_de_suite(self):
        """La vraie question est posée à Windows dans un fil à part, toutes les 30 s."""
        e = Energie(lambda _: None)
        for reponses, attendu in (((True, False, True), 1), ((True, True), 2), ((True, True, False), 0)):
            e.bride = 0
            for i, reponse in enumerate(reponses):
                e.verifie = None
                with mock.patch("priorites.bridage", lambda reponse=reponse: reponse):
                    e._regarder_la_chaleur(i)
                    for fil in threading.enumerate():
                        if fil is not threading.current_thread() and fil.name.endswith("(demander)"):
                            fil.join(5)
            self.assertEqual(e.bride, attendu, reponses)

    def test_toujours(self):
        """Dès le lancement et même pour un jeu léger, mais pas sur batterie."""
        e = FausseEnergie(portable=True)
        e.choix = TOUJOURS
        self.assertTrue(e.jouer(1, LEGER))
        self.assertTrue(e.jouer(900, LEGER))
        self.assertTrue(e.jouer(200, pc(100, 60, 60, 80)))
        self.assertEqual(e.dire(), "")
        e.branche = (True, True)
        self.assertFalse(e.jouer(1, LOURD))
        self.assertIn("sur batterie", e.dire())
        e.branche = (False, True)
        self.assertTrue(e.jouer(1, LOURD))
        e.suivre(None)
        self.assertEqual((e.mode, e.notes[-1]), (bytes(16), ""))

    def test_changer_d_avis_en_pleine_partie(self):
        e = FausseEnergie()
        self.assertFalse(e.jouer(300, LEGER))
        e.choix = TOUJOURS
        self.assertTrue(e.jouer(1, LEGER))
        e.choix = AUTO
        self.assertFalse(e.jouer(1, LEGER))
        e.choix = TOUJOURS
        e.jouer(1, LEGER)
        e.choix = COUPE
        self.assertFalse(e.jouer(1, LOURD))
        self.assertEqual((e.mode, e.dire()), (bytes(16), ""))

    def test_autre_jeu(self):
        e = FausseEnergie()
        e.jouer(100, LOURD)
        self.assertFalse(e.jouer(50, LOURD, AUTRE))
        self.assertTrue(e.jouer(50, LOURD, AUTRE))

    def test_change_a_la_main_pendant_la_partie(self):
        e = FausseEnergie()
        e.jouer(100, LOURD)
        e.mode = b"x" * 16
        e.rendre()
        self.assertEqual(e.mode, b"x" * 16)

    def test_sur_batterie(self):
        e = FausseEnergie(batterie=True, portable=True)
        self.assertFalse(e.jouer(300, LOURD))
        e.branche = (False, True)
        self.assertTrue(e.jouer(DECIDER_S, LOURD))
        e.branche = (True, True)  # débranché en pleine partie
        self.assertFalse(e.jouer(1, LOURD))

    def test_deja_au_maximum(self):
        e = FausseEnergie(MEILLEURES)
        e.jouer(100, LOURD)
        e.rendre()
        self.assertEqual((e.mode, e.notes), (MEILLEURES, []))

    def test_arret_brutal(self):
        e = FausseEnergie(MEILLEURES)
        e.reprendre(bytes(16).hex())
        self.assertEqual((e.mode, e.notes), (bytes(16), [""]))

    def test_vraies_lectures(self):
        self.assertIn(bridage(), (True, False))
        self.assertEqual([type(x) for x in Energie._courant()], [bool, bool])


if __name__ == "__main__":
    unittest.main()
