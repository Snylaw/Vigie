import struct
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import materiel as m
from materiel import CarteMere, etapes, lire_fiche


def rythme(l, h, hz, noir=(160, 40), entrelace=False):
    """Un réglage détaillé d'une fiche d'écran."""
    nl, nh = noir
    points = round((l + nl) * (h + nh) * hz / 10000)
    x = struct.pack("<H", points) + bytes([l & 255, nl & 255, (l >> 8) << 4 | nl >> 8, h & 255, nh & 255, (h >> 8) << 4 | nh >> 8])
    return x + bytes(9) + bytes([0x80 if entrelace else 0])


def fiche(*rythmes, suites=()):
    base = (bytes(54) + b"".join(rythmes)).ljust(128, b"\0")
    return base + b"".join(s.ljust(128, b"\0") for s in suites)


def suite(*rythmes):
    return bytes([2, 3, 4, 0]) + b"".join(rythmes)


def suite_recente(genre, l, h, hz, noir=(80, 41)):
    """Le bloc des écrans rapides (DisplayID)."""
    points = round((l + noir[0]) * (h + noir[1]) * hz / (10000 if genre == 3 else 1000)) - 1
    corps = points.to_bytes(3, "little") + b"\0" + struct.pack("<8H", l - 1, noir[0] - 1, 0, 0, h - 1, noir[1] - 1, 0, 0)
    return bytes([0x70, 0x12, 23, 0, 0, genre, 0, len(corps)]) + corps


class TestEcrans(unittest.TestCase):
    def test_fiche(self):
        self.assertEqual(lire_fiche(fiche(rythme(1920, 1080, 60))), ((1920, 1080), 60))
        self.assertEqual(lire_fiche(fiche(rythme(1920, 1080, 60), suites=[suite(rythme(1920, 1080, 144))])), ((1920, 1080), 144))
        for genre in (0x03, 0x22):
            self.assertEqual(lire_fiche(fiche(rythme(2560, 1440, 60), suites=[suite_recente(genre, 2560, 1440, 165)])), ((2560, 1440), 165))
        # La taille courante d'abord, la vraie ensuite ; une autre taille plus rapide ne compte pas.
        self.assertEqual(lire_fiche(fiche(rythme(1920, 1080, 120), rythme(3840, 2160, 60))), ((3840, 2160), 60))
        self.assertEqual(lire_fiche(fiche(rythme(1920, 1080, 60), rythme(1920, 1080, 120, entrelace=True))), ((1920, 1080), 60))

    def test_fiche_illisible(self):
        self.assertEqual([lire_fiche(x) for x in (b"", bytes(50), bytes(128), bytes(300))], [((0, 0), 0)] * 4)


class Arbre:
    """Ce que Windows dit de la place d'une carte : chaque appareil et son parent."""

    def __init__(self, *noms):
        self.noms = noms

    def CM_Get_Device_ID_List_SizeW(self, taille, *_):
        taille._obj.value = len(self.noms[0]) + 2

    def CM_Get_Device_ID_ListW(self, _, liste, *__):
        liste[: len(self.noms[0]) + 2] = self.noms[0] + "\0\0"
        return 0

    def CM_Locate_DevNodeW(self, appareil, *_):
        appareil._obj.value = 0
        return 0

    def CM_Get_Parent(self, parent, appareil, _):
        numero = appareil.value + 1
        parent._obj.value = numero
        return 0 if numero < len(self.noms) else 13

    def CM_Get_Device_IDW(self, appareil, nom, *_):
        nom.value = self.noms[appareil.value]
        return 0


class TestCartes(unittest.TestCase):
    def test_au_bord_de_la_carte(self):
        """Une carte AMD récente est derrière deux aiguillages de sa propre marque : c'est le dernier qui touche la carte mère."""
        depart = lambda *noms: m._bord(Arbre(*noms), m.ctypes.c_uint(0), noms[0]).value
        amd, intel = r"PCI\VEN_1002&DEV_73DF", r"PCI\VEN_8086&DEV_A70D"
        self.assertEqual(depart(amd, r"PCI\VEN_1002&DEV_1479", r"PCI\VEN_1002&DEV_1478", r"PCI\VEN_1022&DEV_1483", r"ACPI\PNP0A08"), 2)
        self.assertEqual(depart(amd, intel), 0)  # une ancienne, branchée directement
        self.assertEqual(depart(amd), 0)
        self.assertEqual(depart(r"PCI\VEN_10DE&DEV_2786", r"PCI\VEN_10DE&DEV_1", intel), 0)

    def test_carte_intel(self):
        """Impossible de savoir comment elle est branchée : ne rien en dire, plutôt que d'accuser à tort."""
        propriete = lambda c, appareil, guid, numero: m.struct.pack("<I", 1) if numero in (10, 12) else "Carte".encode("utf-16-le")
        voies = {}
        for marque in ("8086", "10DE"):
            with mock.patch.object(m.ctypes, "WinDLL", lambda _: Arbre(rf"PCI\VEN_{marque}&DEV_56A0")), mock.patch.multiple(m, _propriete=propriete, _fenetre=lambda *_: 256):
                ((_, *voies[marque], fenetre),) = m.cartes_graphiques()
            self.assertEqual(fenetre, 256)
        self.assertEqual(voies, {"8086": [None, None], "10DE": [1, 1]})

    def test_ce_pc(self):
        for x in m.cartes_graphiques():
            self.assertTrue(x.nom)
            self.assertIn(x.voies, (None, 1, 2, 4, 8, 16))


class TestReste(unittest.TestCase):
    def test_processeur(self):
        lu = {"ProcessorNameString": "13th Gen Intel(R)  Core(TM) i7-13700K ", "Identifier": "Intel64 Family 6 Model 183 Stepping 1", "Update Revision": struct.pack("<2I", 0, 0x12B)}
        with mock.patch.object(m, "_valeurs", lambda _: lu):
            self.assertEqual(m.processeur(), ("13th Gen Intel(R) Core(TM) i7-13700K", 6, 183, 0x12B))
            lu["Update Revision"] = struct.pack("<2I", 0xA20120A, 0)  # AMD l'écrit de l'autre côté
            self.assertEqual(m.processeur().microcode, 0xA20120A)
        with mock.patch.object(m, "_valeurs", lambda _: {}):
            self.assertEqual((m.processeur(), m.carte_mere(), m.service("x")), (("", 0, 0, None), CarteMere("", "", None), None))

    def test_carte_mere(self):
        with mock.patch.object(m, "_valeurs", lambda _: {"BaseBoardManufacturer": "ASRock", "BaseBoardProduct": "B450M", "BIOSReleaseDate": "03/21/2023"}):
            self.assertEqual(m.carte_mere(), ("ASRock", "B450M", datetime(2023, 3, 21)))

    def test_etapes(self):
        for marque in ("ASUSTeK COMPUTER INC.", "Micro-Star International Co., Ltd.", "MSI", "Gigabyte Technology Co., Ltd.", "ASRock"):
            self.assertTrue(etapes("memoire", marque) and etapes("bar", marque), marque)
        self.assertEqual([etapes("bar", x) for x in ("Dell Inc.", "")], ["", ""])

    def test_rivatuner(self):
        with tempfile.TemporaryDirectory() as d:
            for texte, limite in (("[Framerate]\nLimit=60\nLimitDenominator=1\n", 60), ("[Framerate]\nLimit=0\n", 0), ("[OSD]\n", 0)):
                Path(d, "Global").write_text(texte, "utf-8")
                self.assertEqual(m.limite_de_rivatuner(str(Path(d, "Global"))), limite)
            self.assertEqual(m.limite_de_rivatuner(str(Path(d, "absent"))), 0)

    def test_sans_reseau(self):
        self.assertIsNone(m.vitesse_du_cable(None))


if __name__ == "__main__":
    unittest.main()
