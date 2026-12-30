"""La surveillance permanente, sans lire un vrai journal ni attendre une vraie panne."""

import queue
import shutil
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import veille
from evenements import Evenement
from incidents import CRITIQUE, DE_RETOUR, EN_COURS, NOUVEAU, RESOLU
from veille import BoiteNoire, Veille, analyser, relire_boite

T = datetime(2026, 3, 4, 12, 0)
MIN = timedelta(minutes=1)


def service(numero, quand=T, nom="Impression"):
    return Evenement("System", numero, "Service Control Manager", 7034, 2, quand, [nom, "1"], "", 0, "")


def coupure(numero, quand=T):
    return Evenement("System", numero, "Microsoft-Windows-Kernel-Power", 41, 1, quand, ["0"] * 7, "", 0, "")


def mesure(t=0.0, processeur=5, memoire=40, jeu=None, temp=None, limite=None):
    return SimpleNamespace(t=t, processeur=processeur, memoire=memoire, jeu=jeu, pc=SimpleNamespace(temp=temp, temp_limite=limite))


class Essai(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dossier, True)
        self.journal = []  # ce que Windows aurait noté dans « System »
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(veille.evenements, "lire", self.lire).start()
        mock.patch.object(veille, "_fenetre_figee", lambda: None).start()
        self.dites = []
        self.v = Veille(self.dossier, self.dites.append)

    def lire(self, journal, depuis=0, filtre=None):
        if journal != "System":
            return None  # Windows peut en refuser
        neufs = [e for e in self.journal if e.numero > depuis]
        return neufs, max([depuis] + [e.numero for e in neufs])

    def fiches(self):
        return {f.cle: f for f in self.v.registre.lister()}


class TestJournaux(Essai):
    def test_seul_le_nouveau_est_lu(self):
        self.journal.append(service(5))
        self.assertEqual(analyser(self.dossier, maintenant=T + MIN), [1])
        self.assertEqual(analyser(self.dossier, maintenant=T + MIN), [])
        self.journal.append(service(6, T + 60 * MIN, "Son"))
        self.assertEqual(analyser(self.dossier, maintenant=T + 61 * MIN), [2])
        self.assertEqual(self.v.registre.journaux(), {"System": 6})  # celui qui est refusé n'est pas dit lu

    def test_un_arret_tout_frais_attend(self):
        """Windows écrit encore ses rapports : rien n'est rangé, et rien n'est perdu."""
        self.journal.append(coupure(1))
        pilotes = mock.Mock(return_value={})
        self.assertIsNone(analyser(self.dossier, pilotes, T + MIN))
        pilotes.assert_not_called()
        self.assertEqual(self.v.registre.lister(), [])
        self.assertEqual(analyser(self.dossier, pilotes, T + 5 * MIN), [1])
        pilotes.assert_called_once()
        self.assertIn("RECONSTITUTION", self.v.registre.passages(1)[0].texte)

    def test_la_premiere_fois_a_part(self):
        """Des mois de journaux : dans un programme à part, dont la réponse suffit."""
        with mock.patch.object(veille.apart, "demander", return_value={"fiches": []}) as demander:
            self.assertTrue(self.v.lire())
            demander.return_value = {"fiches": None}
            self.assertFalse(self.v.lire())  # trop tôt après un arrêt
            demander.return_value = None
            self.assertTrue(self.v.lire())  # raté : pas d'insistance
        self.assertEqual(demander.call_args.args[:2], ("veille", str(self.dossier)))

    def test_une_bulle_seulement_pour_le_grave_et_le_recent(self):
        r = self.v.registre
        grave = veille._constat("bleu:1", veille.BLEU, "Windows", "Écran bleu", "d", "c", CRITIQUE, "s")
        vieux = veille._constat("bleu:2", veille.BLEU, "Windows", "Vieil écran bleu", "d", "c", CRITIQUE, "s", quand=datetime.now() - timedelta(days=3))
        petit = veille._constat("petit", veille.LENTEUR, "PC", "Petit", "d", "c", 3, "s")
        self.v._annoncer(r.noter([grave, vieux, petit]))
        self.assertEqual([[f.titre for f in x] for x in self.dites], [["Écran bleu"]])
        self.v._annoncer([1])  # le même jour : la page se met à jour, sans deuxième bulle
        self.v._annoncer([])
        self.assertEqual(self.dites[1:], [[]])


class TestBoiteNoire(Essai):
    def test_aller_et_retour(self):
        b = BoiteNoire(self.dossier)
        t = time.time()
        for i in range(30):
            b.ajouter(mesure(t + i, 50, 60, "Mon jeu", 70.0))
        b.ecrire()
        lus = relire_boite(self.dossier)
        self.assertEqual(len(lus), 3)  # une toutes les dix secondes
        self.assertEqual((lus[0][1], lus[0][2], lus[0][3]), ("processeur 50 %, mémoire 60 %, carte graphique 70 °C, Mon jeu devant", 70.0, 60))

    def test_coupee_au_milieu(self):
        """La dernière ligne d'un PC qui s'éteint peut manquer de sa fin."""
        b = BoiteNoire(self.dossier)
        b.ajouter(mesure(time.time()))
        b.ecrire()
        with open(b.fichier, "a", encoding="utf-8") as f:
            f.write("2026-03-04 12:0")
        self.assertEqual(len(relire_boite(self.dossier)), 1)
        self.assertEqual(relire_boite(self.dossier / "rien"), [])

    def test_elle_reste_petite(self):
        b, t = BoiteNoire(self.dossier), time.time()
        for i in range(6 * veille.GARDER):
            b.ajouter(mesure(t + 10 * i))
            b.ecrire()
        self.assertLessEqual(len(b.fichier.read_text("utf-8").splitlines()), 3 * veille.GARDER + 1)


class TestMesures(Essai):
    def pendant(self, combien, **m):
        for _ in range(combien):
            self.v.mesurer(mesure(**m))
        self.v._ecrire_les_demandes()

    def test_processeur(self):
        """Un pic n'est rien ; plusieurs minutes à fond, si. Noté une fois, puis résolu."""
        self.pendant(veille.PROCESSEUR_S - 1, processeur=99)
        self.assertEqual(self.fiches(), {})
        self.pendant(100, processeur=99)
        self.assertEqual((self.fiches()["processeur:plein"].statut, self.fiches()["processeur:plein"].fois), (EN_COURS, 1))
        self.pendant(30, processeur=10)
        self.assertEqual(self.fiches()["processeur:plein"].statut, EN_COURS)  # un répit
        self.pendant(60, processeur=10)
        self.assertEqual(self.fiches()["processeur:plein"].statut, RESOLU)

    def test_un_jeu_a_le_droit(self):
        self.pendant(2 * veille.PROCESSEUR_S, processeur=100, jeu="Mon jeu")
        self.assertEqual(self.fiches(), {})

    def test_memoire_et_chaleur(self):
        self.pendant(veille.MEMOIRE_S, memoire=97, temp=90.0, limite=88.0)
        self.assertEqual({cle: f.statut for cle, f in self.fiches().items()}, {"memoire:haute": EN_COURS, "carte-graphique:chaude": EN_COURS})
        self.assertIn("97 %", self.fiches()["memoire:haute"].description)

    def test_fenetre_figee(self):
        """Une seule fiche par blocage, avec le nom du programme."""
        with mock.patch.object(veille, "_fenetre_figee", lambda: 42), mock.patch("programmes.chemin_de", lambda numero: r"C:\Jeux\essai-vigie.exe"):
            self.pendant(3 * veille.SANS_REPONSE_S)
        (f,) = self.fiches().values()
        self.assertEqual((f.cle, f.fois, f.statut), ("figé:essai-vigie.exe", 1, NOUVEAU))

    def test_tout_le_pc_fige(self):
        self.v._pc_fige(14)
        self.assertIn("14 secondes", self.fiches()["pc:figé"].description)

    def test_les_programmes(self):
        """Lus chez Windows : celui-ci en fait partie."""
        lus = veille.programmes()
        self.assertGreater(lus[Path(sys.executable).stem][1], 2**20)
        self.assertEqual(veille._gourmands({"a": [0, 0]}, {"a": [9.0, 0], "b": [1.0, 0], "c": [0.0, 0]}), "a (90 %), b (10 %)")


class TestVerifications(Essai):
    def test_place_et_appareils(self):
        """Plein, c'est noté ; ça ne se referme qu'avec une vraie marge. Un appareil réparé se referme aussi."""
        go = 2**30
        etat = SimpleNamespace(place={"C": (go, 500 * go)}, pannes={"USB\\ESSAI\\1": ("Manette d'essai", 28)})
        mock.patch.object(veille, "place", lambda: etat.place).start()
        mock.patch.object(veille, "appareils_en_panne", lambda: etat.pannes).start()
        self.v._verifier()
        self.assertEqual({f.statut for f in self.fiches().values()}, {EN_COURS})
        self.assertIn("Manette d'essai", self.fiches()["appareil:usb\\essai\\1"].titre)
        etat.place, etat.pannes = {"C": (4 * go, 500 * go)}, None  # à peine mieux ; et Windows n'a pas répondu
        self.v._verifier()
        self.assertEqual({f.statut for f in self.fiches().values()}, {EN_COURS})
        etat.place, etat.pannes = {"C": (50 * go, 500 * go)}, {}
        self.v._verifier()
        self.assertEqual({f.statut for f in self.fiches().values()}, {RESOLU})

    def test_disques(self):
        alerte = SimpleNamespace(genre="panne", qui="Disque d'essai|123", titre="Un disque lâche", texte="Il l'annonce.")
        for alertes, statut in (([alerte], EN_COURS), ([], RESOLU), ([alerte], EN_COURS)):
            self.v.disques(alertes)
            self.v._ecrire_les_demandes()
            (f,) = self.fiches().values()
            self.assertEqual((f.statut, f.gravite), (statut, CRITIQUE))
        self.assertEqual((f.fois, f.retours), (1, 0))  # revenu aussitôt : ce n'est pas une récidive
        self.assertEqual([x for x in self.dites if x], [])  # l'écran Disques a déjà sa bulle


class TestFil(Essai):
    def test_il_vit_et_s_arrete(self):
        """Réveillé par un journal, il range ce qui arrive ; une erreur ne l'arrête pas ; il s'arrête tout de suite."""
        arrivee, signal = queue.Queue(), threading.Event()

        def attendre(_):
            signal.wait(0.05)
            return signal.is_set() and not signal.clear()

        attente = mock.Mock(attendre=attendre, reveiller=signal.set)
        self.v.registre.noter([], {"System": 0})
        self.v.dire, self.v.erreur = arrivee.put, mock.Mock()
        mock.patch.multiple(veille, DEPART_S=0, REGROUPER_S=0, PAS_S=0.05).start()
        mock.patch.object(veille.evenements, "Attente", return_value=attente).start()
        mock.patch.object(self.v, "_verifier").start()
        self.v.demarrer()
        self.journal.append(service(1, datetime.now()))
        signal.set()
        self.assertEqual(arrivee.get(timeout=5), [])
        self.v.arreter()
        self.assertFalse(self.v.fil.is_alive())
        self.v.erreur.assert_not_called()
        self.assertEqual(len(self.v.registre.lister()), 1)

    def test_de_retour(self):
        self.journal.append(service(1))
        analyser(self.dossier, maintenant=T + MIN)
        self.v.registre.decider(1, RESOLU, T + 2 * MIN)
        self.journal.append(service(2, T + 60 * MIN))
        analyser(self.dossier, maintenant=T + 61 * MIN)
        self.assertEqual(self.v.registre.fiche(1).statut, DE_RETOUR)

    def test_la_piste_de_la_memoire_ne_compte_pas_double(self):
        def plante(numero, exe, quand):
            return Evenement("System", numero, "Application Error", 1000, 2, quand, [exe, "1", "0", "ntdll.dll", "1", "0", "c0000005", "0", "1", "0", rf"C:\Jeux\{exe}", "", f"r{numero}"], "", 0, "")

        ici = datetime.now().replace(microsecond=0) - timedelta(hours=5)
        self.v.registre.noter([], {"System": 0})
        self.journal += [plante(i, f"{nom}.exe", ici + i * 20 * MIN) for i, nom in enumerate("abc", 1)]
        self.v.lire()
        self.assertEqual(self.fiches()["memoire:piste"].fois, 1)
        self.journal.append(service(4, ici + 90 * MIN))
        self.v.lire()  # rien de neuf pour elle
        self.assertEqual((self.fiches()["memoire:piste"].fois, self.v.registre.passages(self.fiches()["memoire:piste"].numero)[0].lignes), (1, 1))

    def test_les_pilotes_ne_se_cherchent_que_s_il_en_manque(self):
        self.v.droits = mock.Mock(lire_pannes=mock.Mock(return_value={"a.dmp": "Essai"}))
        self.v.chercher_les_pilotes()
        self.v.droits.lire_pannes.assert_not_called()
        self.v.registre.noter([veille._constat("bleu:9f", veille.BLEU, "Windows", "Écran bleu (9F)", "", "Une cause.", CRITIQUE, "")._replace(marque="a.dmp")])
        for _ in range(2):
            self.v.chercher_les_pilotes()
        self.v.droits.lire_pannes.assert_called_once()
        self.assertIn("Essai. Une cause.", self.fiches()["bleu:9f"].cause)


if __name__ == "__main__":
    unittest.main()
