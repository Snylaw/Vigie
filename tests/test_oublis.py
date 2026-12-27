import os
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import oublis

RAPPORT = """<?xml version="1.0" encoding="utf-8"?>
<CompatReport><Hardware><HardwareItem HardwareType="Setup_SecureBoot"><CompatibilityInfo BlockingType="None"/></HardwareItem>
<HardwareItem HardwareType="Setup_DiskSpace"><CompatibilityInfo BlockingType="Hard"/></HardwareItem>
<HardwareItem HardwareType="Generic"><CompatibilityInfo BlockingType="Hard" Message="Votre PC" Title="Western Digital NVMe Disk"/></HardwareItem></Hardware>
<DriverPackages><DriverPackage Inf="oem34.inf" BlockMigration="True"/></DriverPackages>
<Programs><Program Name="Jeu &amp; Cie" Id="1"><CompatibilityInfo BlockingType="Hard" StatusDetail="WarnUpgrade"/></Program>
<Program Name="Innocent"><CompatibilityInfo BlockingType="None"/></Program></Programs></CompatReport>"""


def vieillir(chemin, jours):
    quand = time.time() - jours * 86400
    os.utime(chemin, (quand, quand))


class FauxPilote:
    """Rend la fiche prévue pour chaque fonction ; le réglage d'un jeu dépend du profil où il est lu."""

    def __init__(self, fiches, echecs=()):
        self.fiches, self.echecs = fiches, echecs

    def __call__(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def appeler(self, fonction, *arguments):
        if fonction in (0xEEE566B2, 0x617BFF9F) and fonction not in self.echecs:
            arguments[{0xEEE566B2: 2, 0x617BFF9F: 1}[fonction]]._obj.value = fonction
        return -1 if fonction in self.echecs else 0

    def fiche(self, fonction, taille, *arguments, **_):
        prevue = self.fiches.get(fonction)
        return prevue[arguments[1].value] if isinstance(prevue, dict) else prevue


def octets(taille, **valeurs):
    b = bytearray(taille)
    for ou, v in valeurs.items():
        b[int(ou[1:])] = v
    return bytes(b)


class TestNvidia(unittest.TestCase):
    def rythme(self, capacites, etat, coupe, **autres):
        with mock.patch.object(oublis, "Nvidia", FauxPilote({0x3B05C7E1: capacites, 0xDF8FDA57: etat, 0xB73D1EE9: coupe}, **autres)):
            return oublis.rythme_variable()

    def test_rythme_variable(self):
        sait, en_service = octets(68, o16=1, o17=1), octets(68, o16=1, o17=0b10001)
        rien, active, possible = octets(24), octets(24, o4=1), octets(24, o4=0b10)
        coupe, permis = octets(40, o8=1), octets(40)
        self.assertEqual(self.rythme(sait, rien, coupe), oublis.COUPE)
        for preuve in ((sait, active, coupe), (en_service, rien, coupe), (sait, octets(24, o4=0b10000), coupe), (sait, active, None)):
            self.assertEqual(self.rythme(*preuve), oublis.ACTIF)
        for doute in ((sait, possible, coupe), (sait, rien, permis), (sait, None, coupe), (sait, rien, None)):
            self.assertEqual(self.rythme(*doute), oublis.DOUTE)
        for incapable in ((octets(68, o16=1), rien, coupe), (octets(68, o17=1), rien, coupe), (None, rien, coupe)):
            self.assertEqual(self.rythme(*incapable), "")
        self.assertEqual(self.rythme(sait, rien, coupe, echecs=(0xAE457190,)), "")  # écran branché ailleurs que sur la carte NVIDIA

    def test_mouvement_fluide(self):
        reglage = lambda v: struct.pack("<I", v).rjust(8224, b"\0").ljust(0x3020, b"\0")

        def demander(du_jeu, commun, **autres):
            with mock.patch.object(oublis, "Nvidia", FauxPilote({0xEA99498D: {0xEEE566B2: du_jeu, 0x617BFF9F: commun}}, **autres)):
                return oublis.mouvement_fluide("jeu.exe")

        self.assertIsNone(demander(None, None))
        self.assertEqual((demander(reglage(1), None), demander(None, reglage(1))), (1, 1))
        self.assertEqual((demander(reglage(0), reglage(1)), demander(reglage(1), reglage(0))), (0, 1))  # le choix du jeu passe avant
        self.assertIsNone(demander(reglage(1), None, echecs=(0xEEE566B2,)))  # jeu inconnu du pilote

    def test_sans_carte_nvidia(self):
        with mock.patch.object(oublis, "Nvidia", side_effect=OSError):
            self.assertEqual((oublis.rythme_variable(), oublis.mouvement_fluide("jeu.exe")), ("", None))


class TestOublis(unittest.TestCase):
    def test_horloge(self):
        for hz, lente in ((10_000_000, False), (14_318_180, True), (3_579_545, True), (2_441_406, False)):
            noyau = mock.Mock(QueryPerformanceFrequency=lambda adresse, hz=hz: setattr(adresse._obj, "value", hz))
            with mock.patch.object(oublis.ctypes, "WinDLL", return_value=noyau):
                self.assertIs(oublis.horloge_lente(), lente)

    def test_puce_des_ryzen(self):
        amd = 0x414D4400
        self.assertEqual(oublis.juger_la_puce(amd, 0x0003005400000005), ("3.54.0.5", False))
        self.assertEqual(oublis.juger_la_puce(amd, 0x0003005700000005), ("3.57.0.5", True))
        self.assertEqual([oublis.juger_la_puce(amd, v)[1] for v in (0x0006000000170006, 0x0006000000180006)], [False, True])
        self.assertIsNone(oublis.juger_la_puce(amd, 0x0005000000000001))  # série jamais touchée
        self.assertIsNone(oublis.juger_la_puce(0x494E5443, 0x0003005400000005))  # Intel
        self.assertIsNone(oublis.juger_la_puce(0, 0))

    def test_navigateurs(self):
        with tempfile.TemporaryDirectory() as d:
            for nom, texte in {
                "coupe": '{"a":{"b":1},"hardware_acceleration_mode":{"enabled":false},"c":2}',
                "bon": '{"hardware_acceleration_mode":{"enabled":true},"x":{"enabled":false}}',
                "jamais": "{}",
                "discord": '{\n  "enableHardwareAcceleration": false,\n  "a": 1}',
                "firefox": 'user_pref("a", false);\nuser_pref("layers.acceleration.disabled", true);',
                "renard": 'user_pref("layers.acceleration.disabled", false);\nuser_pref("b", true);',
                "vieux": '{"hardware_acceleration_mode":{"enabled":false}}',
            }.items():
                (Path(d) / nom).write_text(texte, "utf-8")
            vieillir(Path(d) / "vieux", 40)
            fichiers = {nom: str(Path(d) / nom) for nom in ("coupe", "bon", "jamais", "discord", "firefox", "renard", "vieux", "absent")}
            self.assertEqual(oublis.sans_carte_graphique(fichiers), ["coupe", "discord", "firefox"])
            self.assertEqual(oublis.sans_carte_graphique({"tous": str(Path(d) / "*")}), ["tous"])  # plusieurs profils, un seul nom

    def test_mises_a_jour(self):
        with tempfile.TemporaryDirectory() as d:
            windows, rapports = Path(d) / "Windows", Path(d) / "[Panther]"
            (windows / "System32").mkdir(parents=True)
            rapports.mkdir()
            demander = lambda: oublis.mises_a_jour(str(windows), str(rapports))
            self.assertEqual(demander(), (None, []))
            (windows / "System32/ntoskrnl.exe").write_bytes(b"")
            vieillir(windows / "System32/ntoskrnl.exe", 130.5)
            bloque, vide = rapports / "CompatData_2026_12_25_03_29.xml", rapports / "CompatData_2026_12_25_03_28.xml"
            bloque.write_text(RAPPORT, "utf-8")
            vide.write_text("<CompatReport/>", "utf-8")
            attendu = [("Western Digital NVMe Disk", True), ("Jeu & Cie", False)]
            self.assertEqual(demander(), (130, attendu))
            vieillir(bloque, 0.02)  # une demi-heure avant : le même essai
            self.assertEqual(demander(), (130, attendu))
            vieillir(bloque, 2)  # réglé depuis
            self.assertEqual(demander(), (130, []))
            vieillir(bloque, 40), vieillir(vide, 41)  # abandonné depuis longtemps
            self.assertEqual(demander(), (130, []))

    def test_ce_pc(self):
        """Lecture réelle, sans rien modifier : aucun type inattendu, même sans carte NVIDIA ni puce de sécurité."""
        r = oublis.lire()
        self.assertIn(r.rythme, (oublis.ACTIF, oublis.COUPE, oublis.DOUTE, ""))
        self.assertIsInstance(r.horloge_lente, bool)
        self.assertTrue(r.puce is None or len(r.puce) == 2)
        self.assertGreaterEqual(r.sans_correctif_j, 0)


if __name__ == "__main__":
    unittest.main()
