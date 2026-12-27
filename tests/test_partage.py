import gc
import json
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import detours
import direct
import partage
import wasapi
from partage import Partage
from wasapi import COUPURE_A_PART, ECRAN, ENCEINTES, OPTIQUE, VOLUME_A_PART, Sortie

LES_DEUX = VOLUME_A_PART | COUPURE_A_PART
JEU, DISCORD = r"D:\SteamLibrary\steamapps\common\Essai\Essai.exe", r"C:\Users\x\AppData\Local\Discord\app-1.0.9\Discord.exe"

# À la place de renvoi.py : il écrit ce qu'il reçoit, dit ce qu'on lui demande, et ne touche à aucun son.
DOUBLURE = """import json, pathlib, sys
dossier = pathlib.Path(sys.argv[1])
print("marche", flush=True)
recus = []
for x in sys.stdin:
    recus.append(x.strip())
    if x.startswith("autres 0.9"):
        print("relance d:/jeux/essai.exe", flush=True)
    if x.startswith("autres 0.8"):
        sys.exit(1)
    if x.startswith("autres 0.7"):
        print("panne", flush=True)
        break
    if x.startswith("fin"):
        break
(dossier / "recus.json").write_text(json.dumps([sys.argv[2:], recus]), "utf-8")
"""


def setUpModule():
    """Les images des fenêtres d'essai se jettent ici : jetée dans le fil de Partage, chacune le bloquerait une seconde."""
    gc.collect()


def seance(numero, volume=1.0, etat=wasapi.ACTIVE):
    return types.SimpleNamespace(numero=numero, volume=volume, etat=etat)


class TestChoix(unittest.TestCase):
    def setUp(self):
        self.sorties, self.seances, self.ecran = [], {}, False
        self.defauts = {0: "casque", 2: "appels"}
        mock.patch.multiple(wasapi, ouvrir_com=lambda: None, sorties=lambda: self.sorties, seances=lambda i: self.seances.get(i, []), par_defaut=lambda role=0: self.defauts[role], volume=lambda _: 0.4).start()
        mock.patch.multiple(direct, ecran_entier=lambda: self.ecran, chemin_de=lambda n: DISCORD if n == 4 else JEU, voit_les_applis=lambda: True).start()
        self.addCleanup(mock.patch.stopall)

    def test_libres(self):
        def sortie(ident, nom="Realtek", canaux=2, forme=ENCEINTES, coupee=False, a_part=LES_DEUX, db=0.0):
            self.sorties.append(Sortie(ident, nom, canaux, forme, coupee, a_part, db))

        sortie("casque", forme=OPTIQUE)
        sortie("appels", forme=OPTIQUE)
        sortie("enceintes")
        sortie("ecran", forme=ECRAN, coupee=True)
        sortie("optique", forme=OPTIQUE, a_part=0)
        sortie("optique coupée", forme=OPTIQUE, coupee=True, a_part=0)  # elle se tairait aussi pour Vigie
        sortie("bruyante", a_part=VOLUME_A_PART)  # rien pour la faire taire
        sortie("à zéro", a_part=COUPURE_A_PART, db=-96.0)
        sortie("7.1", canaux=8)
        sortie("bluetooth", forme=5)
        sortie("mélangeur", nom="Haut-parleurs (MIXLINE)")
        sortie("occupée")
        self.seances = {"occupée": [seance(1)], "enceintes": [seance(1, etat=wasapi.ARRETEE)]}
        self.assertEqual([s.ident for s in partage.libres()], ["optique", "ecran", "enceintes"])

    def test_ecran_entier(self):
        """Discord écoute alors toutes les sorties : elles n'en sont pas moins libres."""
        self.sorties = [Sortie(i, i, 8 if i == "casque" else 2, OPTIQUE, False, COUPURE_A_PART, 0.0) for i in ("casque", "a", "b")]
        self.seances = {"a": [seance(4)], "b": [seance(4), seance(5)]}
        self.assertEqual(partage.libres(), [])
        self.ecran = True
        self.assertEqual([s.ident for s in partage.libres()], ["a"])
        self.assertEqual(partage.regarder(), partage.Vue(partage.libres(), True, 0.4, True))

    def test_sans_casque(self):
        self.defauts = {0: None, 2: None}
        self.assertEqual(partage.regarder(), partage.Vue([], False, None, True))


class TestPartage(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = Path(dossier.name)
        code = self.dossier / "code"
        code.mkdir()
        (code / "renvoi.py").write_text(DOUBLURE, "utf-8")
        self.change, self.nouveau = [], threading.Condition()
        self.ouverts, self.rendues = {}, []
        self.genre, self.libres = direct.APPLI, [types.SimpleNamespace(ident="libre"), types.SimpleNamespace(ident="autre")]
        for patch in (
            mock.patch.object(partage, "__file__", str(code / "partage.py")),
            mock.patch.multiple(partage, VEILLE_S=0.01, GUET_S=0.01, libres=lambda: self.libres),
            mock.patch.object(direct, "en_direct", lambda: self.genre),
            mock.patch.multiple(wasapi, ouvrir_com=lambda: None, Aiguillage=lambda: types.SimpleNamespace(lire=lambda _: "libre", poser=lambda n, i: self.rendues.append((n, i))), couper=mock.Mock()),
            mock.patch.object(detours, "ouverts", lambda _: dict(self.ouverts)),
        ):
            patch.start()
        self.addCleanup(mock.patch.stopall)
        self.p = Partage(self.dossier, self.changer)
        self.addCleanup(self.p.fermer)

    def changer(self):
        with self.nouveau:
            self.change.append((self.p.etat, self.p.en_cours))
            self.nouveau.notify_all()

    def attendre(self, *vu):
        with self.nouveau:
            self.assertTrue(self.nouveau.wait_for(lambda: vu in self.change, 15), self.change)
            self.change.clear()

    def recus(self):
        return json.loads((self.dossier / "recus.json").read_text("utf-8"))

    def attente(self, chemin):
        (self.dossier / detours.FICHIER).write_text(json.dumps({"applis": {chemin: ["libre", None]}, "coupees": ["libre"]}), "utf-8")

    def rendu(self):
        for _ in range(500):
            if not (self.dossier / detours.FICHIER).exists():
                return True
            time.sleep(0.01)
        return False

    def test_du_debut_a_la_fin(self):
        self.genre = None
        self.p.activer(0.4, 1)
        time.sleep(0.1)
        self.assertEqual((self.p.actif, self.p.en_cours, self.change), (True, False, []))
        self.genre = direct.APPLI  # le partage commence
        self.attendre("marche", True)
        self.p.regler(0.5, 0.25)
        self.p.couper()
        self.attendre("", False)
        self.assertEqual(self.recus(), [["libre", "0.400", "1.000"], ["toi 0.400", "autres 1.000", "toi 0.500", "autres 0.250", "fin"]])
        time.sleep(0.1)
        self.assertEqual((self.p.actif, self.p.en_cours, self.change), (False, False, []))  # le partage dure encore, mais on n'en veut plus
        self.p.regler(1, 1)  # plus personne ne l'écoute

    def test_une_capture_d_un_instant(self):
        """Discord fait des miniatures de chaque fenêtre quand on choisit quoi partager."""
        with mock.patch.object(direct, "en_direct", side_effect=[direct.APPLI, None] * 1000):
            self.p.activer(1, 1)
            time.sleep(0.1)
            self.p.fermer()
        self.assertEqual(self.change, [])

    def test_la_sortie_choisie(self):
        for voulue, prise in (("autre", "autre"), ("débranchée", "libre")):
            self.p.activer(1, 1, voulue)
            self.attendre("marche", True)
            self.p.fermer()
            self.assertEqual(self.recus()[0][0], prise)

    def test_aucune_sortie(self):
        self.libres = []
        self.p.activer(1, 1)
        self.attendre("sans_sortie", False)
        self.genre = None
        self.attendre("", False)

    def test_a_relancer(self):
        self.p.activer(1, 0.9)
        self.attendre("relance", True)
        self.assertEqual(self.p.appli, "d:/jeux/essai.exe")

    def test_moteur_tue(self):
        """Ce qu'il n'a pas pu rendre l'est ici, et il ne recommence qu'au partage suivant."""
        self.p.activer(0.4, 1)
        self.attendre("marche", True)
        self.attente(__file__.lower())
        self.ouverts[5] = __file__.lower()
        self.p.regler(0.4, 0.8)
        self.attendre("panne", False)
        self.assertTrue(self.rendu())
        self.assertEqual((self.rendues, self.p.en_attente), ([(5, None)], []))
        wasapi.couper.assert_called_with("libre", False)
        time.sleep(0.1)
        self.assertFalse(self.p.en_cours)
        self.p.regler(0.4, 1)
        self.genre = None
        self.attendre("", False)
        self.genre = direct.APPLI
        self.attendre("marche", True)

    def test_abandon(self):
        self.p.activer(1, 0.7)
        self.attendre("panne", False)

    def test_attend_son_retour(self):
        """Vigie s'ouvre alors qu'une appli attend encore le sien."""
        self.attente(__file__.lower())
        p = Partage(self.dossier, self.changer)
        self.addCleanup(p.fermer)
        with mock.patch.object(partage, "nom_lisible", lambda _: "Essai"):
            self.assertEqual((p.en_attente, self.rendues, p.en_cours), (["Essai"], [], False))
        self.ouverts[5] = __file__.lower()
        self.attendre("", False)
        self.assertEqual((self.rendues, p.en_attente), ([(5, None)], []))

    def test_fermer_puis_reprendre(self):
        """L'utilisateur a voulu quitter, puis non : l'appli fermée doit encore retrouver sa sortie."""
        self.p.activer(1, 1)
        self.attendre("marche", True)
        self.attente(__file__.lower())
        self.p.fermer()
        self.assertEqual((self.p.en_cours, self.p.fil, self.recus()[1][-1], len(self.p.en_attente)), (False, None, "fin", 1))
        self.p.demarrer()
        self.ouverts[5] = __file__.lower()
        self.assertTrue(self.rendu())
        self.assertFalse(self.p.en_cours)

    def test_lancement_impossible(self):
        with mock.patch.object(partage.subprocess, "Popen", side_effect=OSError) as lance:
            self.p.activer(0.4, 1)
            self.attendre("panne", False)
            time.sleep(0.1)
            self.assertEqual(lance.call_count, 1)

    def test_commande_de_l_exe(self):
        with mock.patch.object(partage.subprocess, "Popen", side_effect=OSError) as lance, mock.patch.object(sys, "frozen", True, create=True):
            self.p.activer(0.4, 1)
            self.attendre("panne", False)
        self.assertEqual(lance.call_args[0][0], [sys.executable, "--renvoi", str(self.dossier), "libre", "0.400", "1.000"])

    def test_windows_ne_repond_pas(self):
        """Un pilote audio qui redémarre ne doit pas tuer le fil."""
        with mock.patch.object(direct, "en_direct", side_effect=wasapi.Rate(5)):
            self.p.activer(1, 1)
            time.sleep(0.1)
        self.attendre("marche", True)
