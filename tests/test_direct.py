import os
import types
import unittest
import winreg
from unittest import mock

import direct
import wasapi
from direct import APPLI, ECRAN

DISCORD = r"c:\users\x\appdata\local\discord\app-1.0.9\discord.exe"
CLE = rf"Software\Vigie-essai-{os.getpid()}"


class TestCapture(unittest.TestCase):
    """Dans une clé d'essai, jamais dans celles de Windows."""

    def setUp(self):
        self.ouverts, self.nes = {4: DISCORD, 5: r"c:\jeux\essai.exe"}, {4: 1000, 5: 1}
        mock.patch.multiple(direct, CAPTURES=CLE, ouverts=lambda _: self.ouverts, _ne_le=self.nes.get).start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(self.effacer, CLE)

    def effacer(self, chemin):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chemin) as cle:
                sous = [winreg.EnumKey(cle, i) for i in range(winreg.QueryInfoKey(cle)[0])]
        except OSError:
            return
        for x in sous:
            self.effacer(rf"{chemin}\{x}")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, chemin)

    def noter(self, programme, debut, fin):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{CLE}\NonPackaged\{programme.replace(chr(92), '#')}") as cle:
            winreg.SetValueEx(cle, "LastUsedTimeStart", 0, winreg.REG_QWORD, debut)
            winreg.SetValueEx(cle, "LastUsedTimeStop", 0, winreg.REG_QWORD, fin)

    def test_en_cours(self):
        self.assertEqual((direct.voit_les_applis(), direct.capture()), (False, False))
        self.noter(DISCORD, 2000, 2500)
        self.noter(r"C:\obs\obs64.exe", 2000, 0)
        self.assertEqual((direct.voit_les_applis(), direct.capture()), (True, False))
        self.noter(DISCORD.title(), 3000, 0)  # Windows garde les majuscules, pas nous
        self.assertTrue(direct.capture())
        self.assertFalse(direct.capture({5: "autre"}))  # Discord est fermé

    def test_discord_avait_plante(self):
        """La capture sans fin est plus vieille que lui : elle date de sa vie d'avant."""
        self.noter(DISCORD, 900, 0)
        self.assertFalse(direct.capture())

    def test_une_autre_version(self):
        self.noter(DISCORD.replace("1.0.9", "1.0.8"), 3000, 0)
        self.assertFalse(direct.capture())

    def test_les_noms(self):
        for x, oui in ((DISCORD, True), (r"C:#a#DiscordPTB.exe", True), (r"c:\a\discordcanary.exe", True), (r"c:\a\mondiscord.exe", False), (r"c:\discord\jeu.exe", False)):
            self.assertEqual(direct.est_discord(x), oui, x)


class TestNeLe(unittest.TestCase):
    def test_soi_meme(self):
        self.assertGreater(direct._ne_le(os.getpid()), 130_000_000_000_000_000)  # après 2012, en dixièmes de microseconde depuis 1601
        self.assertIsNone(direct._ne_le(0))


class TestEnDirect(unittest.TestCase):
    def setUp(self):
        self.ecoutees, self.capture = set(), False
        discord, jeu = types.SimpleNamespace(numero=4, etat=wasapi.ACTIVE), types.SimpleNamespace(numero=5, etat=wasapi.ACTIVE)
        muet = types.SimpleNamespace(numero=4, etat=wasapi.ARRETEE)
        mock.patch.multiple(wasapi, idents=lambda: ["casque", "libre", "ecran"], seances=lambda i: [jeu, discord if i in self.ecoutees else muet]).start()
        mock.patch.multiple(direct, chemin_de={4: DISCORD, 5: "jeu.exe"}.get, capture=lambda _: self.capture).start()
        self.addCleanup(mock.patch.stopall)

    def test_les_signes(self):
        self.assertIsNone(direct.en_direct("libre"))
        self.ecoutees = {"casque"}  # quelqu'un parle : ce n'est pas un partage
        self.assertIsNone(direct.en_direct("libre"))
        self.ecoutees = {"casque", "libre"}
        self.assertEqual((direct.en_direct("libre"), direct.en_direct()), (APPLI, None))
        self.ecoutees, self.capture = set(), True
        self.assertEqual(direct.en_direct(), APPLI)
        self.ecoutees = {"casque", "libre", "ecran"}
        self.assertEqual(direct.en_direct(), ECRAN)

    def test_une_seule_sortie(self):
        self.ecoutees = {"casque"}
        with mock.patch.object(wasapi, "idents", lambda: ["casque"]):
            self.assertIsNone(direct.en_direct())
