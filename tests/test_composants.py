"""Ce que le BIOS et Windows disent du PC, relu sur des tables inventées. Rien n'y est modifié."""

import struct
import unittest
from collections import namedtuple
from datetime import datetime

import composants
import photo
import pieces
from composants import COMPACT, PORTABLE, TOUR, Barrettes, Disque
from test_pieces import CATALOGUE

DDR4, DDR5, LPDDR5, FLASH = 0x1A, 0x22, 0x23, 0x09
DIMM, SODIMM, PUCES, SOUDEE = 0x09, 0x0D, 0x0B, 0x10
Fabricant = namedtuple("Fabricant", "marque modele bios")
Volume = namedtuple("Volume", "lettre taille libre")


def fiche(genre, corps, textes=b"Kingston\0"):
    return bytes([genre, 4 + len(corps), 0, 0]) + corps + textes + b"\0"


def barrette(go, sorte=DDR4, vitesse=3600, format_=DIMM, mo=None):
    """Un emplacement de mémoire, comme le BIOS le décrit ; 0 Go : il est vide."""
    corps, mo = bytearray(80), go * 1024 if mo is None else mo
    struct.pack_into("<H", corps, 8, 0x7FFF if mo >= 0x7FFF else mo)
    corps[10], corps[14] = format_, sorte if mo else 0x02
    struct.pack_into("<I", corps, 24, mo if mo >= 0x7FFF else 0)
    struct.pack_into("<HH", corps, 17, 0, vitesse if mo else 0)
    struct.pack_into("<H", corps, 28, vitesse if mo else 0)
    return fiche(17, bytes(corps))


FIN = fiche(127, b"")


class TestMemoire(unittest.TestCase):
    def lire(self, *barrettes):
        return composants.lire_barrettes(fiche(1, b"\0" * 23) + b"".join(barrettes) + FIN)

    def test_emplacements(self):
        self.assertEqual(self.lire(barrette(0), barrette(16), barrette(0), barrette(16)), Barrettes(32, "DDR4", 3600, [0, 16, 0, 16], False, False))
        self.assertEqual(self.lire(barrette(8, vitesse=3200), barrette(8, vitesse=2666)).vitesse, 2666)  # elles tournent toutes à la plus lente

    def test_grosse_barrette(self):
        self.assertEqual(self.lire(barrette(48, DDR5, 6000), barrette(48, DDR5, 6000)), Barrettes(96, "DDR5", 6000, [48, 48], False, False))

    def test_portables(self):
        self.assertEqual(self.lire(barrette(8, DDR5, 4800, SODIMM), barrette(0, format_=SODIMM)), Barrettes(8, "DDR5", 4800, [8, 0], True, False))
        for x in (barrette(16, LPDDR5, 6400, PUCES), barrette(16, LPDDR5, 6400, SOUDEE), barrette(8, DDR4, 3200, PUCES)):
            self.assertTrue(self.lire(x).soudees)
        for ordre in ((PUCES, SODIMM), (SODIMM, PUCES)):
            moitie = self.lire(*(barrette(8, DDR4, 3200, x) for x in ordre))
            self.assertEqual((moitie.go, moitie.petites, moitie.soudees), (16, True, True))

    def test_puce_du_bios(self):
        self.assertEqual(self.lire(barrette(8), barrette(0, FLASH, mo=16)).places, [8])

    def test_bios_muet(self):
        self.assertEqual(composants.lire_barrettes(b""), Barrettes(0, "", None, [], False, False))
        self.assertEqual(self.lire(barrette(8, sorte=0x02, vitesse=0))[:3], (8, "", None))
        self.assertEqual(composants.lire_barrettes(fiche(17, b"\0" * 6) + FIN).places, [])  # une fiche trop courte pour être lue


class TestChassis(unittest.TestCase):
    def test_forme(self):
        for genres, batterie, attendu in (((3,), False, TOUR), ((7,), False, TOUR), ((10,), True, PORTABLE), ((0x80 | 31,), False, PORTABLE), ((13,), False, COMPACT), ((35,), False, COMPACT), ((), False, TOUR), ((2,), True, PORTABLE)):
            with self.subTest(genres):
                self.assertEqual(composants.lire_forme(b"".join(fiche(3, bytes([1, g, 0, 0, 0])) for g in genres) + FIN, batterie), attendu)

    def test_onduleur(self):
        """Un onduleur branché en USB passe pour une batterie : une tour reste une tour."""
        self.assertEqual(composants.lire_forme(fiche(3, bytes([1, 3, 0, 0, 0])) + FIN, True), TOUR)


class TestCarteMere(unittest.TestCase):
    def test_modeles(self):
        for marque, modele, systeme, attendu in (
            ("Gigabyte Technology Co., Ltd.", "B550 AORUS ELITE V2", "Gigabyte Technology Co., Ltd.", ("Gigabyte", "B550", False, False)),
            ("Micro-Star International Co., Ltd.", "B450 TOMAHAWK MAX (MS-7C02)", "", ("MSI", "B450", False, False)),
            ("ASUSTeK COMPUTER INC.", "ROG STRIX B650E-I GAMING WIFI", "ASUS", ("ASUS", "B650E", True, False)),
            ("ASRock", "AB350M Pro4", "", ("ASRock", "B350", False, False)),
            ("ASRock", "Z690M-ITX/ax", "", ("ASRock", "Z690", True, False)),
            ("ASUSTeK COMPUTER INC.", "PRIME A520M-K", "", ("ASUS", "A520", False, False)),
            ("HP", "8A2B", "HP", ("HP", "", False, True)),
            ("HP", "8A2B", "OMEN", ("HP", "", False, True)),
            ("Acer", "B460H6-EM", "Acer", ("Acer", "B460", False, False)),
            ("Dell Inc.", "0KWVT8", "Alienware", ("Dell", "", False, True)),
            ("LENOVO", "3717", "LENOVO", ("Lenovo", "", False, True)),
            ("Micro-Star International Co., Ltd.", "MS-7D22", "", ("MSI", "", False, False)),
            ("NZXT", "N7 B550", "", ("NZXT", "B550", False, False)),
        ):
            with self.subTest(modele):
                m = composants.lire_mere(Fabricant(marque, modele, datetime(2022, 11, 14)), systeme)
                self.assertEqual((m.marque, m.chipset, m.mini, m.fermee), attendu)


class TestDisques(unittest.TestCase):
    def lire(self, volumes, windows="C"):
        numeros, genres, tailles = {"C": 0, "D": 0, "E": 1, "F": 2, "G": None}, {0: "SSD NVMe", 1: "Disque dur", 2: None}, {0: 500, 1: 2000, 2: 64}
        return composants.lire_disques([Volume(*x) for x in volumes], windows, numeros.get, genres.__getitem__, tailles.get)

    def test_un_par_disque(self):
        self.assertEqual(self.lire([("C", 300, 100), ("D", 150, 50), ("E", 1990, 900)]), [Disque("SSD NVMe", 500, 150, "CD", True), Disque("Disque dur", 2000, 900, "E", False)])

    def test_celui_de_windows_d_abord(self):
        self.assertEqual([d.lettres for d in self.lire([("C", 1, 1), ("E", 1, 1)], windows="E")], ["E", "C"])

    def test_ni_cle_usb_ni_lecteur_reseau(self):
        self.assertEqual(self.lire([("F", 64, 10), ("G", 1000, 10)]), [])


class TestCePc(unittest.TestCase):
    def test_lu_en_vrai(self):
        pc = composants.lire(CATALOGUE)
        self.assertIn(pc.forme, (TOUR, PORTABLE, COMPACT))
        self.assertTrue(pc.cpu_nom and pc.memoire.go >= 1 and pc.disques)
        self.assertEqual(sum(d.windows for d in pc.disques), 1)
        self.assertEqual(pc.memoire.vitesse, photo.vitesse_memoire())

    def test_processeur_d_avant_le_catalogue(self):
        vieux = "Intel(R) Core(TM)2 Quad CPU    Q6600  @ 2.40GHz"
        x = composants.trop_vieux(vieux, Barrettes(4, "", None, [2, 2], False, False))
        plus_faibles = sum(c.puissance < x.puissance for c in CATALOGUE.cpu.values() if c.puissance)
        self.assertLess(plus_faibles, len(CATALOGUE.cpu) / 20)
        self.assertIsNone(x.prix)
        self.assertIsNone(composants.trop_vieux("Un processeur sorti demain", Barrettes(32, "DDR5", 6000, [16, 16], False, False)))
        self.assertIsNone(pieces.trouver_cpu(CATALOGUE, vieux))


if __name__ == "__main__":
    unittest.main()
