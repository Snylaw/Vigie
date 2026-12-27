import gc
import tempfile
import time
import tkinter as tk
import types
import unittest
from pathlib import Path
from unittest import mock

import apart
import dessin
import garde
from garde import ERREURS, PANNE, SECTEURS, USURE, Alerte
from sante import DUR, NVME, Sante, juger
from test_annonce_maj import F, surveille

ICI = Path(garde.__file__).parent
VIEUX = Sante(DUR, "WD10EZEX", 10**12, "D", secteurs=8)


def alerte(genre=SECTEURS, nombre=8, qui="A"):
    return Alerte(qui, genre, nombre, "Un titre", "Un texte.")


class Dossier(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier, self.jour = Path(dossier.name), "2026-12-27"
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(garde, "time", types.SimpleNamespace(strftime=lambda _: self.jour, time=time.time)).start()

    def regarder(self, s):
        garde.regardes(self.dossier, [(s, juger(s, time.time()))])


class TestSouvenirs(Dossier):
    def test_une_fois_vu(self):
        """Regardé dans l'écran Disques : plus rien à dire, sauf si ça empire nettement."""
        mien = garde.nommer(VIEUX)
        self.assertEqual(garde.a_voir(self.dossier, [alerte(qui=mien)]), [alerte(qui=mien)])
        self.regarder(VIEUX)
        for nombre, dit in ((8, False), (11, False), (12, True), (4000, True)):
            self.assertEqual(bool(garde.a_voir(self.dossier, [alerte(nombre=nombre, qui=mien)])), dit, nombre)
        self.regarder(VIEUX._replace(secteurs=3))  # des secteurs relus depuis : le plus haut compte
        self.assertFalse(garde.a_voir(self.dossier, [alerte(nombre=9, qui=mien)]))
        self.regarder(VIEUX._replace(secteurs=0))  # remplacé par un neuf : repartir de zéro
        self.assertTrue(garde.a_voir(self.dossier, [alerte(nombre=1, qui=mien)]))

    def test_chaque_souci_compte_a_part(self):
        self.regarder(VIEUX)
        self.assertTrue(garde.a_voir(self.dossier, [alerte(PANNE, 1, garde.nommer(VIEUX))]))
        jumeau = garde.nommer(VIEUX._replace(lettres="E"))
        self.assertTrue(garde.a_voir(self.dossier, [alerte(nombre=1, qui=jumeau)]))

    def test_une_bulle_par_jour(self):
        a = alerte()
        garde.dites(self.dossier, [a])
        self.assertEqual((garde.a_dire(self.dossier, [a]), garde.a_voir(self.dossier, [a])), ([], [a]))  # dite, mais pas vue
        self.assertEqual(garde.a_dire(self.dossier, [a, alerte(PANNE, 1)]), [alerte(PANNE, 1)])
        self.jour = "2026-12-28"
        self.assertEqual(garde.a_dire(self.dossier, [a]), [a])

    def test_le_jour_meme_si_ca_empire(self):
        a = alerte(qui=garde.nommer(VIEUX))
        garde.dites(self.dossier, [a])
        self.regarder(VIEUX)
        pire = a._replace(nombre=16)
        self.assertEqual(garde.a_dire(self.dossier, garde.a_voir(self.dossier, [pire])), [pire])
        garde.dites(self.dossier, [pire])  # la dire ne la fait pas passer pour vue
        self.assertEqual(garde.a_voir(self.dossier, [pire]), [pire])
        self.assertFalse(garde.a_voir(self.dossier, [a._replace(nombre=9)]))  # ni oublier ce qu'il avait vu

    def test_disque_sain(self):
        self.regarder(Sante(NVME, "P3", 5 * 10**11, "C", vie=90, heures=2000))
        self.assertEqual(list(self.dossier.iterdir()), [])

    def test_fichier_abime(self):
        for texte in ("", "[]", "3", "null", '{"A": 3}', '{"A": {"secteurs": 8}}', '{"A": {"secteurs": ["x", ""]}}', '{"A": {"secteurs": [8]}}', "\x00\x00"):
            (self.dossier / garde.VUS).write_text(texte, "utf-8")
            self.assertEqual(garde.a_dire(self.dossier, garde.a_voir(self.dossier, [alerte()])), [alerte()], texte)
        self.regarder(VIEUX)  # il est refait
        self.assertFalse(garde.a_voir(self.dossier, [alerte(qui=garde.nommer(VIEUX))]))

    def test_dossier_interdit(self):
        nulle_part = self.dossier / "absent"
        garde.dites(nulle_part, [alerte()])
        garde.regardes(nulle_part, [(VIEUX, juger(VIEUX, 0))])
        self.assertEqual(garde.a_voir(nulle_part, [alerte()]), [alerte()])


class TestLecture(Dossier):
    """Le programme à part, avec de faux disques."""

    def lire(self, corps):
        faux = self.dossier / "faux.py"
        faux.write_text(f"import sys\nsys.path.insert(0, {str(ICI)!r})\nsys.dont_write_bytecode = True\nimport apart, sante\nfrom sante import *\n{corps}\napart.servir(*sys.argv[1:])\n", "utf-8")
        with mock.patch.object(apart, "__file__", str(faux)):
            return garde.lire(self.dossier)

    def test_la_plus_grave_d_abord(self):
        self.regarder(VIEUX._replace(secteurs=20, lettres="E"))
        lues = self.lire("""
sain = Sante(NVME, "P3", 5 * 10**11, "C", vie=90, heures=2000)
vieux = Sante(DUR, "WD10EZEX", 10**12, "D", secteurs=8)
sante.lire = lambda: [sain, sain._replace(vie=0), vieux, vieux._replace(secteurs=24, lettres="E"), vieux._replace(lettres="FG", alerte=True), sain._replace(temp=90)]""")
        self.assertEqual([(x.qui, x.genre, x.nombre, x.titre) for x in lues], [
            ("WD10EZEX|1000000000000|FG", PANNE, 1, "Le disque de F: et G: risque de lâcher"),
            ("WD10EZEX|1000000000000|D", SECTEURS, 8, "Ton disque D: est à surveiller"),
            ("WD10EZEX|1000000000000|E", SECTEURS, 24, "Ton disque E: s'abîme"),
            ("P3|500000000000|C", USURE, 4, "Ton disque C: a dépassé la durée de vie prévue"),
        ])  # fmt: skip
        self.assertEqual(lues[2].texte.split(".")[0], "24 secteurs abîmés, contre 20 la dernière fois")
        self.assertEqual([x.qui[-1] for x in garde.a_voir(self.dossier, lues)], ["G", "D", "C"])

    def test_lecture_ratee(self):
        self.assertIsNone(self.lire("sante.lire = lambda: 1 / 0"))

    def test_ce_pc(self):
        """Sur le vrai PC : la lecture aboutit, et chaque alerte est complète."""
        lues = garde.lire(self.dossier)
        self.assertIsNotNone(lues)
        self.assertTrue(all(x.titre and x.texte and x.nombre >= 1 for x in lues))


class TestBulle(Dossier):
    """La suite des événements, sans vraie fenêtre."""

    def setUp(self):
        super().setUp()
        self.jeu, self.film, self.absent, self.etat, self.plus_tard = False, False, 0, "normal", []
        f = self.f = types.SimpleNamespace(dossier=self.dossier, bulle=None, alertes=[], alerte_attend=False, patience=surveille.PATIENCE, ecran="disques", state=lambda: self.etat, colorer_menu=mock.Mock(), surveillance=mock.Mock(), aller=mock.Mock(), ouvrir=mock.Mock())
        f._en_jeu = lambda: self.jeu
        f.after = lambda ms, quoi: self.plus_tard.append((ms // 1000, quoi))
        f._montrer_bulle = mock.Mock()
        for nom in ("_garder_disques", "_disques_lus", "_prevenir", "_ouvrir_disques", "_disques_regardes"):
            setattr(f, nom, types.MethodType(getattr(F, nom), f))
        mock.patch.object(surveille, "_plein_ecran", lambda: self.film).start()
        mock.patch.object(surveille, "_sans_toucher_s", lambda: self.absent).start()

    def suivant(self):
        s, quoi = self.plus_tard.pop(0)
        quoi()
        return s

    def test_jamais_pendant_une_partie(self):
        with mock.patch.object(surveille.threading, "Thread") as fil:
            self.jeu = True
            self.f._garder_disques()
            self.assertFalse(fil.called)
            self.jeu = False
            self.assertEqual(self.suivant(), surveille.EN_JEU_MAJ_S)
            self.assertEqual([x for x, _ in self.plus_tard], [surveille.REFAIRE_DISQUES_S])
            with mock.patch.object(garde, "lire", return_value=[alerte()]) as lire:
                fil.call_args.kwargs["target"]()
        lire.assert_called_once_with(self.dossier)
        self.f.surveillance.sorties.put.assert_called_once_with(("disques", [alerte()]))

    def test_attend_quelqu_un(self):
        for gene, valeur, sans in (("jeu", True, False), ("film", True, False), ("absent", 999, 0)):
            setattr(self, gene, valeur)
            self.f._disques_lus([alerte(qui=gene)])
            self.assertFalse(self.f._montrer_bulle.called, gene)
            setattr(self, gene, sans)
            self.assertEqual(self.suivant(), surveille.ABSENT_S)
            self.assertEqual((self.f._montrer_bulle.call_count, self.plus_tard), (1, []))
            self.f._montrer_bulle.reset_mock()
        self.f.bulle = 1  # une autre est déjà là : ne pas la remplacer
        self.f._disques_lus([alerte(qui="B")])
        self.assertEqual((self.f._montrer_bulle.called, len(self.plus_tard)), (False, 1))

    def test_une_seule_attente(self):
        """Personne pendant trois jours : une seule boucle, et la bulle dit ce qui est vrai à la fin."""
        self.absent = 999
        self.f._disques_lus([])
        self.assertEqual(self.plus_tard, [])  # rien à dire, rien à attendre
        for n in range(6):
            self.f._disques_lus([alerte(nombre=n + 1)])
        self.assertEqual(len(self.plus_tard), 1)
        self.f._disques_lus([alerte(PANNE, 1)])
        self.absent = 0
        self.suivant()
        self.assertEqual((self.f._montrer_bulle.call_count, self.plus_tard, garde.a_dire(self.dossier, [alerte(PANNE, 1)])), (1, [], []))
        self.assertEqual(self.f._montrer_bulle.call_args.args[4], "panne")
        self.assertTrue(garde.a_dire(self.dossier, [alerte()]))

    def test_plein_ecran_sans_fin(self):
        """Une surcouche invisible fait croire au plein écran toute la journée : la bulle vient quand même. L'absence, elle, ne compte pas."""
        self.film, self.absent = True, 999
        self.f._disques_lus([alerte()])
        for _ in range(300):
            self.suivant()
        self.absent, essais = 0, 0
        while self.plus_tard:
            self.suivant()
            essais += 1
        self.assertEqual((essais, self.f._montrer_bulle.call_count, self.f.patience), (surveille.PATIENCE, 1, surveille.PATIENCE))
        self.f._disques_lus([])  # rien à dire : la patience ne s'use pas
        self.assertEqual(self.f.patience, surveille.PATIENCE)

    def test_une_seule_fois_par_jour(self):
        for _ in range(3):
            self.f._disques_lus([alerte()])
        self.assertEqual((self.f._montrer_bulle.call_count, self.f.alertes), (1, [alerte()]))
        self.assertEqual(self.f._montrer_bulle.call_args.args[:2], ("Un titre", "Un texte.\n\nClique ici pour voir sa santé."))
        self.assertEqual(self.f._montrer_bulle.call_args.args[3:], (30, "alerte"))
        self.jour = "2026-12-28"
        self.f._disques_lus([alerte(), alerte(ERREURS, 2, "B")])
        self.assertEqual(self.f._montrer_bulle.call_count, 2)
        self.assertIn("Un autre de tes disques a aussi un souci.", self.f._montrer_bulle.call_args.args[1])
        self.f._disques_lus([alerte(ERREURS, 2, "B")])  # l'autre aussi a été dite
        self.assertEqual(self.f._montrer_bulle.call_count, 2)

    def test_un_clic_montre_les_disques(self):
        self.f._disques_lus([alerte(qui=garde.nommer(VIEUX))])
        self.f._montrer_bulle.call_args.args[2]()
        self.f.aller.assert_called_once_with("disques")
        self.assertTrue(self.f.ouvrir.called)
        self.f._disques_regardes([(VIEUX, juger(VIEUX, 0))])
        self.assertEqual(self.f.alertes, [])
        self.jour = "2026-12-28"
        self.f._disques_lus([alerte(qui=garde.nommer(VIEUX))])
        self.assertEqual((self.f._montrer_bulle.call_count, self.f.alertes), (1, []))

    def test_affiches_sans_etre_vus(self):
        """L'écran s'est rempli fenêtre fermée, ou après être passé à un autre : la bulle reste à montrer."""
        mien = alerte(qui=garde.nommer(VIEUX))
        self.f._disques_lus([mien])
        for etat, ecran in (("withdrawn", "disques"), ("iconic", "disques"), ("normal", "pilotes")):
            self.etat, self.f.ecran = etat, ecran
            self.f._disques_regardes([(VIEUX, juger(VIEUX, 0))])
            self.assertEqual((self.f.alertes, garde.a_voir(self.dossier, [mien])), ([mien], [mien]))
        self.etat, self.f.ecran = "zoomed", "disques"
        self.f._disques_regardes([(VIEUX, juger(VIEUX, 0))])
        self.assertEqual((self.f.alertes, garde.a_voir(self.dossier, [mien])), ([], []))

    def test_lecture_ratee(self):
        """Ne rien savoir n'efface pas ce qu'on savait."""
        self.f._disques_lus([alerte()])
        self.f._disques_lus(None)
        self.assertEqual(self.f.alertes, [alerte()])
        self.f._disques_lus([])
        self.assertEqual(self.f.alertes, [])

    def test_vue_pendant_l_attente(self):
        self.absent = 999
        self.f._disques_lus([alerte(qui=garde.nommer(VIEUX))])
        self.f._disques_regardes([(VIEUX, juger(VIEUX, 0))])
        self.absent = 0
        self.suivant()
        self.assertEqual((self.f._montrer_bulle.called, self.plus_tard), (False, []))

    def test_menu(self):
        """L'icône de Disques prend la couleur d'alerte, même depuis un autre écran."""
        for alertes, panne, voulu in (([], False, []), ([alerte()], False, ["disques"]), ([alerte()], True, ["connexion", "disques"])):
            entrees = {x: (None, mock.Mock(), mock.Mock()) for x in ("connexion", "disques", "pilotes")}
            f = mock.Mock(menu=entrees, ecran="connexion", en_panne=panne, alertes=alertes, c=surveille.COULEURS, acces=(None, mock.Mock(), mock.Mock()))
            with mock.patch.object(surveille, "police"):
                F.colorer_menu(f)
            self.assertEqual([x for x, (_, dessin, _) in entrees.items() if dessin.configure.call_args.kwargs["fg"] == surveille.COULEURS["alerte"]], voulu)


class TestVraieBulle(unittest.TestCase):
    def test_un_clic(self):
        """Hors de l'écran : le titre a sa couleur, et un clic ferme la bulle avant d'ouvrir quoi que ce soit."""
        racine = tk.Tk()
        self.addCleanup(gc.collect)  # après l'avoir détruite : ramassée plus tard par un autre fil, elle arrêterait Python net
        self.addCleanup(racine.destroy)
        racine.withdraw()
        dessin.preparer_polices(racine)
        racine.c, racine.px, racine.bulle, racine._alleger = surveille.COULEURS, int, None, mock.Mock()
        racine._fermer_bulle = types.MethodType(F._fermer_bulle, racine)
        ouvertures = []
        for couleur in ("panne", "alerte"):
            with mock.patch.object(surveille.ctypes.windll.user32, "SystemParametersInfoW"):  # un écran de taille nulle : elle tombe à côté
                F._montrer_bulle(racine, "Un titre", "Un texte.", lambda: ouvertures.append(racine.bulle), 30, couleur)
            racine.update()
            titre, texte = racine.bulle.winfo_children()
            self.assertLess(racine.bulle.winfo_x() + racine.bulle.winfo_width(), 0)
            self.assertEqual((titre["fg"], texte["text"].split()), (surveille.COULEURS[couleur], ["Un", "texte."]))
            texte.event_generate("<Button-1>")
            racine.update()
        self.assertEqual((ouvertures, racine.bulle), ([None, None], None))


class TestPleinEcran(unittest.TestCase):
    def test_etats(self):
        for etat, voulu in ((0, False), (1, True), (2, "devant"), (3, True), (4, True), (5, False), (6, False), (7, False)):
            def repondre(ou, etat=etat):
                ou._obj.value = etat

            with mock.patch.object(surveille.ctypes.windll.shell32, "SHQueryUserNotificationState", repondre), mock.patch.object(surveille, "_couvre_tout", return_value="devant"):
                self.assertEqual(surveille._plein_ecran(), voulu, etat)

    def couvre(self, place, style=0x14000000, fil=7, ecran=(-1920, 0, 0, 1080)):
        def mesurer(_, ou):
            ou._obj.left, ou._obj.top, ou._obj.right, ou._obj.bottom = place

        def decrire(_, fiche):
            fiche[1:9] = [*ecran, 0, 0, 1, 1]

        reponses = {"GetForegroundWindow": lambda: 10, "GetShellWindow": lambda: 20, "GetWindowThreadProcessId": lambda f, _: {10: fil, 20: 99}[f.value]}
        reponses |= {"GetWindowLongW": lambda f, n: style, "GetWindowRect": mesurer, "MonitorFromWindow": lambda f, n: 30, "GetMonitorInfoW": decrire}
        with mock.patch.multiple(surveille.ctypes.windll.user32, **reponses):
            return surveille._couvre_tout()

    def test_devant(self):
        for quoi, voulu, place, *autre in (
            ("un film, un jeu", True, (-1920, 0, 0, 1080)),
            ("un jeu qui déborde", True, (-1930, -10, 10, 1090)),
            ("un pixel de moins, exprès ou arrondi", True, (-1919, 1, -1, 1079)),
            ("une fenêtre ordinaire", False, (-1800, 100, -200, 900)),
            ("la barre des tâches reste visible", False, (-1920, 0, 0, 1040)),
            ("il manque la gauche", False, (-1900, 0, 0, 1080)),
            ("il manque la droite", False, (-1920, 0, -20, 1080)),
            ("il manque le haut", False, (-1920, 20, 0, 1080)),
            ("agrandie, sur un écran sans barre des tâches", False, (-1928, -8, 8, 1088), 0x17CF0000),
            ("un jeu « agrandi », sans barre de titre", True, (-1920, 0, 0, 1080), 0x15000000),
            ("une barre de titre, mais sur tout l'écran", True, (-1920, 0, 0, 1080), 0x14CF0000),
            ("le bureau", False, (-1920, 0, 2560, 1440), 0x14000000, 99),
        ):
            self.assertEqual(self.couvre(place, *autre), voulu, quoi)

    def test_vraie_fenetre_de_devant(self):
        """Quelle qu'elle soit au moment du test : une réponse nette, sans erreur."""
        self.assertIn(surveille._couvre_tout(), (True, False))


if __name__ == "__main__":
    unittest.main()
