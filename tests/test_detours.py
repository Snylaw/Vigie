import json
import os
import tempfile
import unittest
import winreg
from pathlib import Path
from unittest import mock

import detours
import surveille
import wasapi
from detours import Detours

ESSAI = r"Software\VigieEssaiDetours"
JEU, AUTRE = os.path.abspath(__file__).lower(), detours.__file__.lower()  # deux fichiers qui existent
LIBRE, ENCEINTES = "libre", "enceintes"


class FauxAiguillage:
    """À la place de Windows : retient la sortie de chaque chemin, et l'écrit comme lui."""

    def __init__(self, ouverts):
        self.ouverts, self.sorties, self.muets, self.poses = ouverts, {}, set(), []

    def lire(self, numero):
        if numero not in self.ouverts or numero in self.muets:
            raise wasapi.Rate(wasapi.Aiguillage.FERMEE)
        return self.sorties.get(self.ouverts[numero])

    def poser(self, numero, ident):
        self.lire(numero)
        self.poses.append((numero, ident))
        self.sorties[self.ouverts[numero]] = ident
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{ESSAI}\{numero}_0") as cle:
            winreg.SetValueEx(cle, "", 0, winreg.REG_SZ, self.ouverts[numero])
            if ident:
                winreg.SetValueEx(cle, "000_000", 0, winreg.REG_SZ, ident)


class TestDetours(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = Path(dossier.name)
        self.ouverts, self.coupees = {}, set()
        self.a = FauxAiguillage(self.ouverts)
        for patch in (
            mock.patch.multiple(detours, TRACES=ESSAI, ouverts=lambda _: dict(self.ouverts)),
            mock.patch.multiple(wasapi, coupee=lambda i: i in self.coupees, couper=self.couper),
        ):
            patch.start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(self.effacer)

    def effacer(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ESSAI) as racine:
                noms = [winreg.EnumKey(racine, i) for i in range(winreg.QueryInfoKey(racine)[0])]
            for x in noms:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{ESSAI}\{x}")
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, ESSAI)
        except OSError:
            pass

    def couper(self, ident, oui):
        if ident == "débranchée":
            raise wasapi.Rate(0x88890004)
        (self.coupees.add if oui else self.coupees.discard)(ident)

    def ouvrir(self):
        d = Detours(self.dossier)
        d.regarder()
        return d

    def ecrit(self):
        return {nom: {k: v[0] for k, v in x.items()} for nom, x in detours._traces().items()}

    def test_aller_et_retour(self):
        self.ouverts[7] = JEU
        d = self.ouvrir()
        self.assertTrue(d.detourner(self.a, JEU, LIBRE))
        self.assertEqual((self.a.sorties, self.ecrit()), ({JEU: LIBRE}, {"7_0": {"": JEU}}))  # il ne le retrouvera pas au prochain démarrage du PC
        self.assertTrue(d.detourner(self.a, JEU, LIBRE))
        self.assertEqual(len(self.a.poses), 1)
        self.assertTrue(d.rendre(self.a, JEU))
        self.assertEqual((self.a.sorties, list(self.dossier.iterdir())), ({JEU: None}, []))

    def test_celle_qu_il_avait_choisie(self):
        """Une sortie posée par l'utilisateur dans Windows revient, écrite comme avant."""
        self.ouverts[7] = JEU
        self.a.poser(7, ENCEINTES)
        d = self.ouvrir()
        d.detourner(self.a, JEU, LIBRE)
        self.assertEqual(self.ecrit(), {"7_0": {"": JEU, "000_000": ENCEINTES}})
        self.assertTrue(self.ouvrir().rendre(self.a, JEU))
        self.assertEqual((self.a.sorties, self.ecrit()), ({JEU: ENCEINTES}, {"7_0": {"": JEU, "000_000": ENCEINTES}}))

    def test_fermee_puis_rouverte(self):
        self.ouverts[7] = JEU
        self.ouvrir().detourner(self.a, JEU, LIBRE)
        self.ouverts.clear()
        d = self.ouvrir()  # une autre Vigie, plus tard
        self.assertFalse(d.rendre(self.a, JEU))
        self.ouverts[9] = JEU
        self.a.muets.add(9)  # ouverte, mais elle n'a pas encore regardé les sorties : Windows refuse d'en parler
        d.regarder()
        d.rendre_les_autres(self.a)
        self.assertEqual((list(d.applis), self.a.sorties[JEU]), ([JEU], LIBRE))
        self.a.muets.clear()
        d.rendre_les_autres(self.a, JEU)
        self.assertEqual(self.a.sorties[JEU], LIBRE)  # celle du partage en cours
        d.rendre_les_autres(self.a)
        self.assertEqual((d.applis, self.a.sorties[JEU]), ({}, None))

    def test_plusieurs_programmes_au_meme_chemin(self):
        """Un navigateur en ouvre dix, un seul joue le son."""
        self.ouverts.update({1: JEU, 2: JEU, 3: JEU})
        self.a.muets.update({1, 3})
        self.assertTrue(self.ouvrir().detourner(self.a, JEU, LIBRE))
        self.assertEqual(self.a.poses, [(2, LIBRE)])

    def test_trop_tot(self):
        self.assertFalse(self.ouvrir().detourner(self.a, JEU, LIBRE))
        self.ouverts[7] = JEU
        with mock.patch.object(self.a, "poser", side_effect=wasapi.Rate(1)):  # fermée pendant l'appel
            self.assertFalse(self.ouvrir().detourner(self.a, JEU, LIBRE))
        d = self.ouvrir()
        self.assertEqual(d.applis, {JEU: (LIBRE, None)})
        self.assertTrue(d.rendre(self.a, JEU))
        self.assertEqual(self.a.poses, [])  # elle n'y était pas

    def test_une_autre_choisie_entre_temps(self):
        self.ouverts[7] = JEU
        d = self.ouvrir()
        d.detourner(self.a, JEU, LIBRE)
        self.a.sorties[JEU] = "écran"
        self.assertTrue(d.rendre(self.a, JEU))
        self.assertEqual((self.a.sorties[JEU], d.applis), ("écran", {}))

    def test_sorties_coupees(self):
        d = self.ouvrir()
        d.couper(LIBRE)
        d.couper(LIBRE)
        self.coupees.add("déjà")
        d.couper("déjà")  # par l'utilisateur : ce n'est pas à Vigie de la rouvrir
        self.assertEqual((self.coupees, d.coupees), ({LIBRE, "déjà"}, [LIBRE]))
        d.coupees.append("débranchée")
        self.ouvrir().rouvrir()
        self.assertEqual(self.coupees, {"déjà"})
        d.rouvrir()
        self.assertEqual(d.coupees, ["débranchée"])
        d.coupees = []
        d.noter()
        self.assertEqual(list(self.dossier.iterdir()), [])

    def test_fichier_abime(self):
        for x in ("", "{", "[1]", "null", '{"applis": {"a": 1}, "coupees": []}', '{"applis": {}, "coupees": 3}'):
            (self.dossier / detours.FICHIER).write_text(x, "utf-8")
            d = Detours(self.dossier)
            self.assertEqual((d.applis, d.coupees), ({}, []))

    def test_jeu_desinstalle(self):
        (self.dossier / detours.FICHIER).write_text(json.dumps({"applis": {JEU: [LIBRE, None], r"c:\parti\jeu.exe": [LIBRE, None]}, "coupees": []}), "utf-8")
        self.assertEqual(Detours(self.dossier).applis, {JEU: (LIBRE, None)})

    def test_le_nom_du_fichier(self):
        self.assertEqual(surveille.DETOURS, detours.FICHIER)  # la fenêtre regarde s'il existe sans charger ce module


class TestOuverts(unittest.TestCase):
    def test_soi_meme(self):
        r = detours.ouverts({})
        self.assertIn("python", r[os.getpid()])
        self.assertEqual(detours.ouverts({os.getpid(): "gardé"})[os.getpid()], "gardé")
