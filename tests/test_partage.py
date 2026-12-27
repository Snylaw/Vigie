import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

import detours
import partage
import wasapi
from partage import Partage
from wasapi import COUPURE_A_PART, ECRAN, ENCEINTES, OPTIQUE, VOLUME_A_PART, Sortie

LES_DEUX = VOLUME_A_PART | COUPURE_A_PART
JEU = r"D:\SteamLibrary\steamapps\common\Essai\Essai.exe"

# À la place de renvoi.py : il écrit ce qu'il reçoit, dit ce qu'on lui demande, et ne touche à aucun son.
DOUBLURE = """import json, pathlib, sys
dossier = pathlib.Path(sys.argv[1])
print("marche", flush=True)
recus = []
for x in sys.stdin:
    recus.append(x.strip())
    if x.startswith("autres 0.9"):
        print("fermee", flush=True)
        break
    if x.startswith("autres 0.8"):
        sys.exit(1)
    if x.startswith("fin"):
        break
(dossier / "recus.json").write_text(json.dumps([sys.argv[2:], recus]), "utf-8")
"""


def seance(numero, volume=1.0, etat=wasapi.ACTIVE):
    return types.SimpleNamespace(numero=numero, volume=volume, etat=etat)


class TestChoix(unittest.TestCase):
    def setUp(self):
        self.sorties, self.seances = [], {}
        self.defauts = {0: "casque", 2: "appels"}
        self.chemins = {}
        for patch in (
            mock.patch.multiple(wasapi, sorties=lambda: self.sorties, seances=lambda i: self.seances.get(i, []), par_defaut=lambda role=0: self.defauts[role]),
            mock.patch.multiple(partage, chemin_de=lambda n: self.chemins.get(n, ""), jeux_connus=set, nom_lisible=lambda c: c.rsplit("\\", 1)[-1][:-4]),
            mock.patch("services.nom_lisible", lambda c: c.rsplit("\\", 1)[-1][:-4]),
        ):
            patch.start()
        self.addCleanup(mock.patch.stopall)

    def test_applis(self):
        self.sorties = [types.SimpleNamespace(ident=i) for i in ("casque", "libre")]
        self.chemins = {1: r"C:\Program Files\Zic\Zic.exe", 2: JEU, 3: r"C:\Users\x\AppData\Local\Discord\app-1.0.9\Discord.exe", 4: r"C:\Windows\explorer.exe", 5: sys.executable, 6: r"C:\a\Muet.exe", 7: r"C:\Program Files\Logi\MIXLINE\mixline-service.exe"}
        self.seances = {"casque": [seance(n, 0.4) for n in (1, 2, 3, 4, 5, 7, 8)] + [seance(6, etat=wasapi.ARRETEE)], "libre": [seance(6, 0.7), seance(2, 0.1, wasapi.ARRETEE)]}
        self.assertEqual([(a.nom, a.jeu, a.joue, a.volume) for a in partage.applis()], [("Essai", True, True, 0.4), ("Muet", False, True, 0.7), ("Zic", False, True, 0.4)])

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
        for patch in (
            mock.patch.object(partage, "__file__", str(code / "partage.py")),
            mock.patch.object(partage, "VEILLE_S", 0.01),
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

    def recus(self):
        return json.loads((self.dossier / "recus.json").read_text("utf-8"))

    def attente(self, chemin):
        (self.dossier / detours.FICHIER).write_text(json.dumps({"applis": {chemin: ["libre", None]}, "coupees": ["libre"]}), "utf-8")

    def test_du_debut_a_la_fin(self):
        self.p.commencer(JEU, "libre", 0.4, 1)
        self.attendre("marche", True)
        self.p.regler(0.5, 0.25)
        self.p.arreter()
        self.assertEqual((self.p.etat, self.p.en_cours), ("", False))
        self.assertEqual(self.recus(), [[JEU, "libre", "0.400", "1.000"], ["toi 0.500", "autres 0.250", "fin"]])
        self.p.regler(1, 1)  # plus personne ne l'écoute
        self.p.arreter()

    def test_fini_tout_seul(self):
        self.p.commencer(JEU, "libre", 0.4, 1)
        self.attendre("marche", True)
        self.p.regler(0.4, 0.9)
        self.attendre("fermee", False)

    def test_moteur_tue(self):
        """Ce qu'il n'a pas pu rendre, le veilleur le rend."""
        self.p.commencer(JEU, "libre", 0.4, 1)
        self.attendre("marche", True)
        self.attente(__file__.lower())
        self.ouverts[5] = __file__.lower()
        self.p.regler(0.4, 0.8)
        self.attendre("panne", False)
        self.p.garde.join(5)
        self.assertEqual((self.rendues, (self.dossier / detours.FICHIER).exists(), self.p.en_attente), ([(5, None)], False, []))
        wasapi.couper.assert_called_with("libre", False)

    def test_attend_son_retour(self):
        """Vigie s'ouvre alors qu'une appli attend encore le sien."""
        self.attente(__file__.lower())
        p = Partage(self.dossier, self.changer)
        with mock.patch.object(partage, "nommer", lambda _: "Essai"):
            self.assertEqual((p.en_attente, self.rendues, p.en_cours), (["Essai"], [], False))
        self.ouverts[5] = __file__.lower()
        p.garde.join(5)
        self.assertEqual((self.rendues, p.en_attente), ([(5, None)], []))
        self.attendre("", False)
        p.fermer()

    def test_un_seul_a_la_fois(self):
        """Le veilleur s'arrête avant que le moteur ouvre le fichier."""
        self.attente(__file__.lower())
        p = Partage(self.dossier, self.changer)
        garde = p.garde
        p.commencer(JEU, "libre", 0.4, 1)
        self.assertFalse(garde.is_alive())
        p.fermer()
        self.assertEqual((p.garde, p.en_cours), (None, False))
        self.assertTrue((self.dossier / detours.FICHIER).exists())

    def test_lancement_impossible(self):
        with mock.patch.object(partage.subprocess, "Popen", side_effect=OSError):
            self.p.commencer(JEU, "libre", 0.4, 1)
        self.assertEqual((self.p.etat, self.p.en_cours), ("panne", False))

    def test_commande_de_l_exe(self):
        with mock.patch.object(partage.subprocess, "Popen", side_effect=OSError) as lance, mock.patch.object(sys, "frozen", True, create=True):
            self.p.commencer(JEU, "libre", 0.4, 1)
        self.assertEqual(lance.call_args[0][0], [sys.executable, "--renvoi", str(self.dossier), JEU, "libre", "0.400", "1.000"])
