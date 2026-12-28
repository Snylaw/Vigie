import re
import struct
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import espace
import sante
from espace import A_VOIR, BIEN, GRAVE, NEUTRE
from garde import ERREURS, PANNE, SECTEURS, USURE
from sante import DUR, NVME, SSD, USB, Sante, annoncer, chiffres, juger, lire_sata, lire_usure, nommer, precisions

MAINTENANT = datetime(2026, 12, 26, 12).timestamp()
JOUR = 86400
# Ceux d'un vrai SSD : usé à 21 %, 41 °C, 12 520 h, 17 coupures. Rien n'y désigne le disque.
JOURNAL = bytes.fromhex("003a01640515") + bytes(26) + b"".join(n.to_bytes(16, "little") for n in (36_203_000, 65_590_000, 0, 0, 900, 1338, 12520, 17, 0, 0)) + bytes(8)


def table(cases):
    """Les 512 octets que rend un disque SATA."""
    lignes = [struct.pack("<BHBB6sx", i, 0, v, v, b.to_bytes(6, "little")) for i, (v, b) in cases.items()]
    return (b"\x10\x00" + b"".join(lignes)).ljust(512, b"\0")


def lire_cases(texte):
    return {int(i): (int(v), int(b)) for i, v, b in (x.split(":") for x in texte.split())}


def fiche(marque, produit, branche):
    """Ce que Windows répond quand on lui demande qui est un disque."""
    x, ou = bytearray(40), [0, 0]
    for i, texte in enumerate((marque, produit)):
        if texte:
            ou[i] = len(x)
            x += texte.encode() + b"\0"
    struct.pack_into("<2I", x, 12, *ou)
    struct.pack_into("<I", x, 28, branche)
    return bytes(x).ljust(1024, b"\0")


class VraisReleves(unittest.TestCase):
    """118 disques de toutes marques (github.com/linuxhw/SMART), confrontés à l'usure que certains annoncent aussi dans les règles."""

    @classmethod
    def setUpClass(cls):
        cls.releves = [x.split("\t") for x in Path(__file__).with_suffix(".txt").read_text("utf-8").splitlines()]

    def test_disques(self):
        self.assertEqual(len(self.releves), 118)
        for genre, modele, cases, vie, ecrit, heures, allumages in self.releves:
            genre = {"HDD": DUR, "SSD": SSD}[genre]
            lu = lire_sata(genre, modele, 0, bytes(4) + table(lire_cases(cases)))
            with self.subTest(modele):
                self.assertEqual((lu["alerte"], "secteurs" in lu, "vie" in lu), (False, genre == DUR, genre == SSD))
                if vie:
                    self.assertAlmostEqual(lu["vie"], int(vie), delta=2)
                if ecrit:
                    self.assertAlmostEqual(lu["ecrit"] / int(ecrit), 1, delta=0.03)
                if heures:
                    self.assertAlmostEqual(lu["heures"], int(heures), delta=max(2, int(heures) / 50))
                if allumages:
                    self.assertEqual(lu["allumages"], int(allumages))
                self.assertIn(lu["temp"] or 30, range(10, 61))

    def test_disques_durs(self):
        lus = [(lire_sata(DUR, x[1], 0, bytes(4) + table(lire_cases(x[2])))["secteurs"], lire_cases(x[2])) for x in self.releves if x[0] == "HDD"]
        self.assertEqual([n for n, _ in lus], [c[5][1] + c[197][1] for _, c in lus])
        self.assertEqual((len(lus), sum(n > 0 for n, _ in lus)), (16, 7))


class Pieges(unittest.TestCase):
    """Les modèles qui rangent leur usure à leur façon, et les cases jamais remplies : mieux vaut ne rien dire."""

    def vie(self, modele, cases):
        return lire_usure(modele, lire_cases(cases), 0)[0]

    def test_compteurs(self):
        phison, sandforce = "168:100:0 173:100:0 218:100:0", "171:0:0 172:0:0 177:0:0 181:0:0 182:0:0 230:100:100"
        for modele, cases, voulu in (
            ("KINGSTON SA400S37240G", "9:100:900 231:9:91", 91),  # la valeur est l'usure, le nombre brut ce qui reste
            ("KINGSTON SUV400S37240G", "9:100:900 231:88:12", 88),  # et là, l'inverse
            ("KINGSTON RBUSNS8180DS3128GJ", phison + " 231:98:98", 98),
            ("KINGSTON SKC600256G", "160:100:0 161:100:9 164:100:9 165:100:9 166:100:9 167:100:9 169:100:97", 97),
            ("PNY CS900 240GB SSD", phison + " 231:100:0", None),  # case jamais remplie
            ("Corsair Force GT", sandforce + " 231:0:1", None),
            ("Corsair Force GT", sandforce + " 231:92:0", 92),
            ("CT500MX500SSD1", "5:100:0 173:90:150 202:90:10", 90),
            ("CT500MX500SSD1", "5:100:0 202:253:103", 0),  # plus usé que prévu : le compteur est reparti de 255
            ("CT240BX500SSD1", "5:100:0 173:97:40 202:97:97", 97),
            ("Samsung SSD 850 EVO 250GB", "5:100:0 177:83:334", 83),
            ("SanDisk SSD U100 24GB", "5:100:0 230:100:2300", 77),
            ("SanDisk SDSSDH3 500G", "5:100:0 230:100:" + str(2 << 40 | 0x0512 << 16 | 7), 95),
            ("SanDisk SD8SNAT-128G-1006", "5:100:0 230:100:" + str(9 << 16 | 0x0B20), 89),
            ("SanDisk SD7SB3Q128G", "5:100:0 230:100:47", None),
            ("SK hynix SC311 SATA 256GB", "5:100:0 169:95:9 177:91:88", 91),
            ("TOSHIBA THNSNJ128GCSU", "9:90:9 173:193:0", 93),
            ("INTEL SSDSC2KW256G8", "5:100:0 233:96:0", 96),
            ("Marque inconnue", "5:100:0 177:3:900 231:5:5", None),
        ):
            with self.subTest(modele):
                self.assertEqual(self.vie(modele, cases), voulu)

    def test_ecritures(self):
        for modele, cases, voulu in (("Samsung SSD 860 EVO 500GB", "241:99:4000000", 4_000_000 * 512), ("CT500MX500SSD1", "202:99:1 246:100:4000000", 4_000_000 * 512), ("INTEL SSDSC2BW120A4", "241:100:5000", 5000 * 2**25), ("SanDisk SDSSDH3 500G", "241:100:5000", 5000 * 2**30), ("SanDisk SDSSDH3 500G", "241:100:4000000000", 4_000_000_000 * 512), ("Samsung SSD 860 EVO", "177:99:1", None), ("CT500MX500SSD1", "167:100:900 246:100:4000", 4000 * 512)):
            with self.subTest(modele):
                self.assertEqual(lire_usure(modele, lire_cases(cases), 10**12)[1], voulu)

        # La même puce, deux façons de compter : seule l'usure de la mémoire les distingue.
        puce = "160:100:0 161:100:9 164:100:9 165:100:723 166:100:48 169:100:92 167:100:"
        for usures, compte, voulu in ((124, 21836, 21836 * 2**30), (17, 54365, 54365 * 2**25), (3, 1200, 1200 * 2**25), (0, 0, None)):
            self.assertEqual(lire_usure("ADATA SU630", lire_cases(f"{puce}{usures} 241:100:{compte}"), 960 * 10**9)[1], voulu)

    def test_sandisk_et_wd(self):
        """Un quart de ces modèles laisse sa case vide. Ce que la norme dit de l'usure, lui, est toujours juste."""
        wd = "5:100:0 9:100:5325 230:1:"
        vie = lambda modele, brut, use=None: lire_usure(modele, lire_cases(wd + str(brut)), 480 * 10**9, {"use": use})[0]
        self.assertEqual([vie("WDC WDS480G2G0A-00JH30", 0, use) for use in (None, 7, 0, 100, 140)], [None, 93, 100, 0, 0])
        plein = 0x5900 << 16 | 7  # « 89 % usé » d'après sa case
        self.assertEqual([vie("SanDisk SDSSDH3 250G", plein, use) for use in (None, 7)], [11, 93])
        # Ceux que HP met dans ses PC comptent ce qu'ils écrivent par 16 Mio.
        ecrit = lire_usure("SanDisk SD8SN8U-256G-1006", lire_cases("5:100:0 230:100:784 241:100:305853 242:100:209836"), 256 * 10**9)[1:]
        self.assertEqual(ecrit, (305853 * 2**24, 209836 * 2**24))

    def test_norme(self):
        """Pour les autres marques, leur table d'abord ; la norme ne fait que combler les trous, et seulement si elle tient debout."""
        to = 10**12
        lu = lambda modele, cases, taille=to, **norme: lire_usure(modele, lire_cases(cases), taille, norme)
        self.assertEqual(lu("CT500MX500SSD1", "202:90:10 246:100:4000000", use=55, ecrit=9 * to), (90, 4_000_000 * 512, None))
        self.assertEqual(lu("Marque inconnue", "9:100:10", use=5, ecrit=50 * to, lu=20 * to), (95, 50 * to, 20 * to))
        for use, pleines, voulu in ((5, 9, None), (5, 10, 95), (5, 180, 95), (5, 181, None), (0, 0.5, 100), (0, 31, None), (100, 900, 0), (100, 100, None)):
            self.assertEqual(lu("Marque inconnue", "9:100:10", use=use, ecrit=pleines * to)[0], voulu, (use, pleines))
        self.assertEqual([lu("Marque inconnue", "9:100:10", **x)[0] for x in ({"use": 5}, {"use": 5, "ecrit": 50 * to, "taille": 0}, {"ecrit": 50 * to})], [None] * 3)

    def test_marque_inconnue(self):
        """La case 231 n'est crue que si l'usure et ce qui reste, comptés à part, font 100."""
        self.assertEqual([self.vie("Marque inconnue", f"9:100:10 231:{v}:{b}") for v, b in ((97, 3), (97, 0x0A000003), (100, 100), (100, 0), (99, 0), (90, 90), (0, 100))], [97, 97, None, None, None, None, 0])

    def test_disque_dur_ecrit(self):
        cases = {5: (100, 0), 9: (100, 500), 12: (100, 40), 241: (100, 2 * 10**9), 242: (100, 10**9)}
        lu = lambda cases, **norme: {k: v for k, v in lire_sata(DUR, "ST2000DM008", 2 * 10**12, bytes(4) + table(cases), norme).items() if k in ("ecrit", "lu", "heures", "allumages")}
        self.assertEqual(lu(cases), {"heures": 500, "allumages": 40, "ecrit": 1024 * 10**9, "lu": 512 * 10**9})
        self.assertEqual(lu(cases, ecrit=7, lu=8, heures=9, allumages=6), {"heures": 500, "allumages": 40, "ecrit": 7, "lu": 8})
        self.assertEqual(lu({5: (100, 0), 9: (100, 0), 1: (1, 0), 2: (1, 0)}, heures=9, allumages=6, ecrit=0, lu=0), {"heures": 9, "allumages": 6, "ecrit": None, "lu": None})
        # Plus de 20 000 fois sa capacité : le disque répond n'importe quoi.
        self.assertEqual(lu(cases, ecrit=4 * 10**16, lu=4 * 10**16 - 1), {"heures": 500, "allumages": 40, "ecrit": 1024 * 10**9, "lu": 4 * 10**16 - 1})

    def test_table(self):
        normale = {5: (100, 0), 9: (100, 500), 12: (100, 40), 194: (60, 38 | 20 << 16)}
        lu = lire_sata(DUR, "", 0, bytes(4) + table(normale))
        self.assertEqual((lu["heures"], lu["allumages"], lu["temp"], lu["secteurs"], lu["alerte"]), (500, 40, 38, 0, False))
        # Windows prévoit une panne : à dire même quand le reste est illisible.
        self.assertEqual([lire_sata(DUR, "", 0, b"\1\0\0\0" + x)["alerte"] for x in (table(normale), bytes(512))], [True, True])
        self.assertEqual(lire_sata(SSD, "", 0, bytes(516)), {"alerte": False})
        # Autre chose qu'une table : trop courte, aucune case connue, une case en double.
        for x in ({9: (1, 1)}, {200 + i: (1, 1) for i in range(9)}):
            self.assertEqual(sante.lire_table(table(x)), {})
        self.assertEqual(sante.lire_table(table(normale)[:50] + table({9: (1, 1)})[2:14] + bytes(450)), {})

    def test_valeurs_impossibles(self):
        lu = lambda **c: lire_sata(DUR, "", 0, bytes(4) + table({5: (1, 0), 9: (1, 10), 12: (1, 5), 1: (1, 0)} | {int(k[1:]): (1, v) for k, v in c.items()}))
        self.assertEqual(lu(c9=0xAABBCC000100)["heures"], 256)  # Seagate range autre chose au-dessus
        self.assertEqual([lu(c9=x)["heures"] for x in (0, 200_000, 149_999)], [None, None, 149_999])
        self.assertEqual([lu(c194=x)["temp"] for x in (0, 255, 41)], [None, None, 41])
        self.assertEqual(lu(c190=35)["temp"], 35)
        self.assertEqual([lu(c197=x, c198=y)["secteurs"] for x, y in ((8, 8), (0, 965), (0xFFFFFFFF, 0))], [8, 965, 0])
        self.assertEqual(lu(c5=0x7E00000003F8)["secteurs"], 1016)


def page(numero, **mots):
    """Une page de statistiques : {position: valeur}, avec les deux bits qui la disent tenue à jour, sauf avis contraire."""
    x = bytearray(512)
    x[2] = numero
    for ou, n in mots.items():
        struct.pack_into("<Q", x, int(ou[1:]), n if n >> 56 else n | 3 << 62)
    return bytes(x)


class Statistiques(unittest.TestCase):
    """Ce que la norme SATA fait compter à tous de la même façon."""

    # Celles d'un vrai WD Green de 480 Go.
    GENERALE = page(1, o8=0xC0000000000008E5, o16=0xC0000000000014CD, o24=0xC0000009301C6009, o40=0xC0000011F92B9B22)
    USURE = page(7, o8=0xE000000000000007)

    def test_vrai_disque(self):
        lu = sante.lire_statistiques(self.GENERALE, self.USURE)
        self.assertEqual(lu, {"heures": 5325, "allumages": 2277, "ecrit": 0x9301C6009 * 512, "lu": 0x11F92B9B22 * 512, "use": 7})
        self.assertEqual(lu["ecrit"] // 2**30, 18_816)  # ce que dit aussi sa table

    def test_pas_tenue_a_jour(self):
        """Un compteur que le disque ne tient pas n'est pas un zéro."""
        for bits in (0, 1, 2):
            self.assertEqual(sante.lire_statistiques(page(1, o16=5325 | bits << 62 | 1 << 56), page(7, o8=7 | bits << 62 | 1 << 56)), dict.fromkeys(("heures", "allumages", "use")) | {"ecrit": 0, "lu": 0})
        self.assertEqual(sante.lire_statistiques(b"", page(7, o8=0xE0000000FFFFFF07))["use"], 7)  # un seul octet compte
        self.assertEqual(sante.lire_statistiques(b"", b""), dict.fromkeys(("heures", "allumages", "use")) | {"ecrit": 0, "lu": 0})

    def demandes(self, modele, journaux):
        """(ce qu'on en tire, ce qu'on a demandé) à un disque qui tient ces `journaux`, {(numéro, page): 512 octets}."""
        faites = []

        def demander(numero, protocole, sorte, valeur, page=0):
            faites.append((valeur, page))
            self.assertEqual((numero, protocole, sorte), (3, 2, 2))
            return journaux.get((valeur, page), b"")

        with mock.patch.object(sante, "demander", demander):
            return sante._statistiques(3, modele), faites

    def test_ce_qui_est_demande(self):
        """Seulement ce que le disque annonce tenir. À ceux d'Intel, rien : deux séries se bloquent."""
        annuaire, liste = bytes(8) + b"\x08\0" + bytes(502), bytes(8) + bytes([3, 0, 1, 7]) + bytes(500)
        tout = {(0, 0): annuaire, (4, 0): liste, (4, 1): self.GENERALE, (4, 7): self.USURE}
        lu, faites = self.demandes("WDC WDS480G2G0A-00JH30", tout)
        self.assertEqual((lu["use"], lu["heures"], faites), (7, 5325, [(0, 0), (4, 0), (4, 1), (4, 7)]))
        self.assertEqual(self.demandes("INTEL SSDSA2CW120G3", tout), ({}, []))
        self.assertEqual(self.demandes("X", {**tout, (0, 0): bytes(512)}), ({}, [(0, 0)]))
        self.assertEqual(self.demandes("X", {}), ({}, [(0, 0)]))
        lu, faites = self.demandes("X", {**tout, (4, 0): bytes(8) + bytes([2, 0, 1]) + bytes(501)})
        self.assertEqual((lu["use"], lu["heures"], faites), (None, 5325, [(0, 0), (4, 0), (4, 1)]))
        lu, _ = self.demandes("X", {**tout, (4, 7): self.GENERALE})  # une autre page que celle demandée
        self.assertEqual((lu["use"], lu["heures"]), (None, 5325))

    def test_question(self):
        """Ce qui part vers Windows, et où est la réponse."""
        vues = []

        def repondre(chemin, code, question, taille, ou=44):
            vues.append((chemin, code, struct.unpack("<12I", question), taille))
            return (bytes(24) + struct.pack("<I", ou) + bytes(ou - 20) + b"ici").ljust(taille, b"\0")

        with mock.patch.object(espace, "_interroger", repondre):
            x = sante.demander(3, 2, 2, 4, 7)
        with mock.patch.object(espace, "_interroger", lambda *a: repondre(*a, ou=32)):
            self.assertEqual(sante.demander(3, 2, 2, 4), b"ici" + bytes(509))  # jamais plus que demandé
        self.assertEqual((x[:3], vues[:1]), (b"ici", [(r"\\.\PhysicalDrive3", 0x2D1400, (50, 0, 2, 2, 4, 7, 40, 512, 0, 0, 0, 0), 560)]))
        with mock.patch.object(espace, "_interroger", lambda *_: None):
            self.assertEqual(sante.demander(3, 2, 2, 4), b"")


class Nvme(unittest.TestCase):
    def test_journal(self):
        self.assertEqual(sante.lire_nvme(JOURNAL), {"vie": 79, "heures": 12520, "ecrit": 65_590_000 * 512_000, "lu": 36_203_000 * 512_000, "allumages": 1338, "coupures": 17, "temp": 41, "chaud": 0, "reserve": 100, "erreurs": 0, "alerte": False})

    def test_alertes(self):
        lu = lambda ou, octet: sante.lire_nvme(JOURNAL[:ou] + bytes([octet]) + JOURNAL[ou + 1 :])
        self.assertEqual([lu(0, x)["alerte"] for x in (0, 1, 2, 4, 8, 6)], [False, True, False, True, True, True])  # 2 : il a seulement chaud
        self.assertEqual([lu(5, x)["vie"] for x in (0, 100, 255)], [100, 0, 0])
        self.assertEqual((lu(192, 9)["chaud"], lu(196, 3)["chaud"], lu(160, 2)["erreurs"]), (9, 3, 2))

    def test_pas_un_journal(self):
        for x in (b"", bytes(512), b"\xff" * 512, JOURNAL[:100]):
            self.assertEqual(sante.lire_nvme(x), {})


class Interroger(unittest.TestCase):
    """De faux disques, qui répondent comme Windows."""

    def pc(self, lecteurs, disques):
        """`lecteurs` : {lettre: numéros} ; `disques` : {numéro: (marque, modèle, branchement, plateaux, journal NVMe, table SATA)}."""

        def repondre(chemin, code, question, taille):
            if code == 0x560000:
                numeros = lecteurs[chemin[4]]
                return struct.pack("<I4x", len(numeros)) + b"".join(struct.pack("<I20x", n) for n in numeros) if numeros else None
            marque, modele, branche, plateaux, journal, smart = disques[int(chemin[17:])]
            if code == 0x700A0:
                return bytes(24) + struct.pack("<Q", 10**12)
            if code == 0x2D1100:
                return smart and bytes(4) + smart
            return {0: fiche(marque, modele, branche), 7: None if plateaux is None else bytes(8) + bytes([plateaux]) + bytes(3), 50: journal and struct.pack("<8x4I2I16x", 0, 0, 0, 0, 40, 512)[:24] + struct.pack("<I", 40) + bytes(20) + journal.ljust(512, b"\0")}[question[0]]

        for nom, faux in (("_interroger", repondre), ("lettres", lambda: list(lecteurs))):
            self.addCleanup(mock.patch.object(espace, nom, faux).start and mock.patch.stopall)
            mock.patch.object(espace, nom, faux).start()
        mock.patch.object(sante, "_premiers_fichiers", lambda lettres: None).start()
        return sante.lire()

    def test_chaque_sorte(self):
        dur, ssd = table({5: (100, 3), 9: (100, 41000), 12: (100, 900), 194: (100, 33)}), table({5: (100, 0), 9: (100, 700), 12: (100, 90), 177: (96, 40)})
        lus = self.pc(
            {"C": [0], "D": [1], "E": [0], "F": [2], "G": [3], "H": [], "I": [4], "J": [5]},
            {0: ("NVMe    ", "CT500P3SSD8     ", 17, 0, JOURNAL, None), 1: ("WDC WD10", "EZEX-08WN4A0    ", 11, 1, None, dur), 2: ("Samsung ", "SSD 860 EVO 1TB ", 11, 0, None, ssd), 3: ("WD      ", "Elements 25A2   ", 7, 1, None, None), 4: ("", "Un NVMe derrière le RAID d'Intel", 8, 0, JOURNAL, None), 5: ("Msft    ", "Virtual Disk    ", 15, 0, None, None)},
        )
        self.assertEqual([(x.genre, x.nom, x.lettres, x.vie, x.heures, x.secteurs) for x in lus], [
            (NVME, "Crucial P3", "CE", 79, 12520, None), (DUR, "WD10EZEX", "D", None, 41000, 3), (SSD, "Samsung SSD 860 EVO", "F", 96, 700, None), (USB, "WD Elements 25A2", "G", None, None, None),
            (NVME, "Un NVMe derri\ufffd\ufffdre le RAID d'Intel", "I", 79, 12520, None),
        ])  # fmt: skip
        self.assertEqual({x.taille for x in lus}, {10**12})

    def test_derriere_un_raid(self):
        """Le contrôleur d'AMD ne dit pas si le disque a des plateaux : son nom le dit."""
        for nom, genre in (
            ("ST2000DM008-2FR1", DUR), ("ST9500325AS", DUR), ("WDC WD10EZEX-08WN4A0", DUR), ("TOSHIBA DT01ACA100", DUR), ("TOSHIBA MQ04ABF100", DUR), ("HGST HTS721010A9E630", DUR), ("SAMSUNG HD103SJ", DUR),
            ("ST480FN0021", SSD), ("WDC WDS500G2B0A-00SM50", SSD), ("TOSHIBA THNSNJ256GCSU", SSD), ("Samsung SSD 860 EVO 1TB", SSD), ("HFS256G39TND", SSD), ("CT500MX500SSD1", SSD), ("Un inconnu", SSD),
        ):  # fmt: skip
            self.assertEqual(self.pc({"C": [0]}, {0: ("", nom, 8, None, None, None)})[0].genre, genre, nom)
        self.assertEqual(self.pc({"C": [0]}, {0: ("", "ST2000DM008-2FR1", 11, 0, None, None)})[0].genre, SSD)  # quand Windows sait, c'est lui qui a raison

    def test_muet_a_cause_du_raid(self):
        """Quand le disque ne dit rien, la phrase nomme le vrai responsable."""
        dit = lambda branche, journal=None: juger(self.pc({"C": [0]}, {0: ("", "ST2000DM008-2FR1", branche, None, journal, None)})[0], MAINTENANT).phrase
        self.assertIn("contrôleur RAID", dit(8))
        self.assertEqual(dit(11), "Il ne dit rien de sa santé.")
        self.assertNotIn("RAID", dit(8, JOURNAL))  # il a répondu malgré tout

    def test_lecteur_sur_deux_disques(self):
        lus = self.pc({"C": [0], "D": [1, 2]}, {n: ("", f"Disque {n}", 17, 0, JOURNAL, None) for n in range(3)})
        self.assertEqual([(x.nom, x.lettres) for x in lus], [("Disque 0", "C"), ("Disque 1", "D"), ("Disque 2", "D")])

    def test_ce_pc(self):
        """Sur le vrai PC : au moins un disque, et rien d'absurde."""
        lus = sante.lire()
        self.assertTrue(lus)
        self.assertEqual(sorted("".join(x.lettres for x in lus)), sorted({x for y in lus for x in y.lettres}))
        for x in lus:
            self.assertGreater(x.taille, 10**9)
            self.assertIn(x.temp or 30, range(5, 100))
            juger(x, MAINTENANT), chiffres(x, MAINTENANT), precisions(x)

    def test_noms(self):
        for modele, voulu in (("CT500P3SSD8", "Crucial P3"), ("CT1000P3PSSD8", "Crucial P3 Plus"), ("CT1000MX500SSD1", "Crucial MX500"), ("Crucial_CT240M500SSD1", "Crucial M500"), ("WDC WD10EZEX-08WN4A0", "WD10EZEX"), ("WD Blue SN580 2TB", "WD Blue SN580"), ("ST1000DM010-2EP102", "Seagate ST1000DM010"), ("KINGSTON SA400S37240G", "Kingston SA400S37240G"), ("Samsung SSD 970 EVO Plus 1TB", "Samsung SSD 970 EVO Plus"), ("SAMSUNG MZVLB512HBJQ-000L7", "Samsung MZVLB512HBJQ-000L7"), ("120GB SSD", "120GB SSD"), ("TOSHIBA KSG60ZMV256G M.2 2280 256GB", "Toshiba KSG60ZMV256G M.2 2280")):
            self.assertEqual(nommer(modele), voulu)
        self.assertEqual(sante.lire_fiche(fiche("KINGSTON", " SA400S37240G   ", 11)), (11, "KINGSTON SA400S37240G"))
        self.assertEqual([sante.capacite(x) for x in (500107862016, 2000398934016, 1500 * 10**9, 960197124096, 1024209543168, 18 * 10**12)], ["500 Go", "2 To", "1,5 To", "960 Go", "1 To", "18 To"])


class Verdicts(unittest.TestCase):
    def disque(self, genre=NVME, jours=1000, **champs):
        return Sante(genre, "", 10**12, "C", MAINTENANT - jours * JOUR if jours else None, **champs)

    def dire(self, *a, **k):
        return juger(self.disque(*a, **k), MAINTENANT)

    def test_duree_de_vie(self):
        for vie, heures, jours, voulu in (
            (78, 12521, 1161, "En bonne santé. À 11 h par jour, il en a encore pour plus de 10 ans."),
            (50, 12000, 1000, "En bonne santé. À 12 h par jour, il en a encore pour environ 3 ans."),
            (29, 9000, 1000, "Déjà bien usé, mais il ne signale aucun problème. À 9 h par jour, il en a encore pour environ 13 mois."),
            # Peu servi, ou recopié depuis un vieux disque : impossible à distinguer, alors les deux.
            (60, 2000, 1000, "En bonne santé. À 2 h par jour, il en a encore pour environ 4 ans, et environ 12 mois à 8 h par jour."),
            (80, 2000, 1000, "En bonne santé. À 2 h par jour, il en a encore pour plus de 10 ans, et environ 3 ans à 8 h par jour."),
            (97, 2000, 3000, "En bonne santé. À 8 h par jour, il en a encore pour plus de 10 ans."),
            (60, 20000, 360, "En bonne santé. À 8 h par jour, il en a encore pour environ 10 ans."),  # 55 h par jour : la date est fausse
            (50, 12000, None, "En bonne santé. À 8 h par jour, il en a encore pour environ 4 ans."),
            (97, 400, 60, "En bonne santé. Il est trop récent pour dire combien de temps il tiendra."),
        ):
            with self.subTest(vie=vie, heures=heures):
                self.assertEqual(self.dire(vie=vie, heures=heures, jours=jours), (BIEN, voulu, None))

    def test_ce_qui_ne_va_pas(self):
        for champs, etat, mot in (
            ({"alerte": True, "vie": 99}, GRAVE, "problème grave"), ({"secteurs": 1, "genre": DUR}, A_VOIR, "Un secteur abîmé :"), ({"secteurs": 1200, "genre": DUR}, A_VOIR, "1\u202f200 secteurs"), ({"erreurs": 2, "vie": 90}, A_VOIR, "2 fois"),
            ({"vie": 0, "heures": 30000}, A_VOIR, "a dépassé"), ({"vie": 10, "heures": 30000}, A_VOIR, "arrive au bout de la durée de vie prévue. À 24 h par jour"), ({"vie": 1, "heures": 30000}, A_VOIR, "pour environ 1 mois. Garde une copie"), ({"vie": 10, "heures": 300}, A_VOIR, "prévue. Garde une copie"), ({"vie": 40, "heures": 1500, "jours": 70}, A_VOIR, "s'use très vite"),
            ({"vie": 90, "temp": 70}, A_VOIR, "très chaud"), ({"secteurs": 0, "temp": 55, "genre": DUR}, A_VOIR, "très chaud"), ({"vie": 90, "temp": 69}, BIEN, "bonne santé"), ({"secteurs": 0, "temp": 54, "genre": DUR}, BIEN, "Aucun secteur abîmé."), ({"secteurs": 0, "heures": 40000, "genre": DUR}, BIEN, "beaucoup tourné"),
            ({"heures": 500, "genre": SSD}, BIEN, "ne dit pas"), ({"genre": SSD}, NEUTRE, "ne dit rien"), ({"genre": USB}, NEUTRE, "USB"),
        ):  # fmt: skip
            with self.subTest(champs):
                v = self.dire(**{"jours": 1250, **champs})
                self.assertEqual(v.etat, etat)
                self.assertIn(mot, v.phrase)

    def test_de_quoi_prevenir(self):
        """Ce qui abîme les fichiers ou annonce la fin. La chaleur va et vient : pas de bulle pour elle."""
        for champs, voulu in (
            ({"alerte": True, "secteurs": 9, "genre": DUR}, (PANNE, 1)), ({"secteurs": 9, "erreurs": 2, "vie": 0}, (SECTEURS, 9)), ({"erreurs": 2, "vie": 0}, (ERREURS, 2)), ({"vie": 0, "heures": 30000}, (USURE, 4)), ({"vie": 10, "heures": 30000}, (USURE, 2)),
            ({"vie": 40, "heures": 1500, "jours": 70}, (USURE, 1)), ({"vie": 11, "heures": 20000, "jours": 5000}, None), ({"vie": 90, "temp": 85}, None), ({"secteurs": 0, "temp": 70, "genre": DUR}, None), ({"secteurs": 0, "heures": 90000, "genre": DUR}, None), ({"genre": USB}, None),
        ):  # fmt: skip
            self.assertEqual(self.dire(**{"jours": 1250, **champs}).souci, voulu, champs)

    def annonce(self, vu=0, lettres="D", **champs):
        s = self.disque(**{"jours": 1250, **champs})._replace(lettres=lettres)
        return annoncer(s, juger(s, MAINTENANT), vu)

    def test_annonces(self):
        copie = "Garde une copie de tes fichiers importants ailleurs"
        for quoi, titre, texte in (
            (self.annonce(alerte=True), "Ton disque D: risque de lâcher", "Il signale lui-même un problème grave. Copie tes fichiers importants ailleurs dès maintenant, puis remplace-le."),
            (self.annonce(secteurs=24), "Ton disque D: est à surveiller", f"24 secteurs abîmés : des fichiers peuvent devenir illisibles. {copie}, et remplace-le si ce nombre monte."),
            (self.annonce(8, "DE", secteurs=1024), "Le disque de D: et E: s'abîme", "1\u202f024 secteurs abîmés, contre 8 la dernière fois. Copie tes fichiers importants ailleurs dès maintenant, puis remplace-le."),
            (self.annonce(1, "CDE", erreurs=3), "Le disque de C:, D: et E: s'abîme", "Il n'a pas réussi à relire des données 3 fois, contre 1 la dernière fois. Copie tes fichiers importants ailleurs dès maintenant, puis remplace-le."),
            (self.annonce(vie=10, heures=10000), "Ton disque D: arrive au bout de la durée de vie prévue", f"À 8 h par jour, il en a encore pour environ 4 mois. {copie}, et prévois un remplaçant."),
            (self.annonce(1, vie=0, heures=10000), "Ton disque D: a dépassé la durée de vie prévue", "Il peut encore tenir, mais sans garantie : garde une copie de tes fichiers importants ailleurs, et prévois un remplaçant."),
            (self.annonce(vie=40, heures=1500, jours=70), "Ton disque D: s'use très vite", f"À 21 h par jour, il en a encore pour environ 2 mois. {copie}, et prévois un remplaçant."),
        ):  # fmt: skip
            self.assertEqual(quoi, (titre, texte))

    def test_jamais_de_phrase_mal_formee(self):
        for vie in (None, 0, 1, 5, 10, 11, 50, 99, 100):
            for heures in (None, 10, 999, 1000, 90000):
                for jours in (None, 0, 5, 40, 3000):
                    v = self.dire(vie=vie, heures=heures, jours=jours)
                    self.assertTrue(re.fullmatch(r"[A-ZÀ].*[^.]\.", v.phrase) and "  " not in v.phrase, v.phrase)

    def lignes(self, **k):
        return {x.nom: (x.valeur, x.unite, x.precision, x.alerte) for x in chiffres(self.disque(**k), MAINTENANT)}

    def test_chiffres(self):
        self.assertEqual(self.lignes(jours=1161, vie=78, heures=12521, ecrit=33_600 * 10**9, temp=42, chaud=0), {
            "Vie restante": ("78", "%", "de la durée prévue", False), "En service depuis": ("oct. 2023", "", "d'après ses fichiers", False), "Allumé": ("12\u202f521", "h", "soit 522 jours", False),
            "Écrit": ("33,6", "To", "29 Go par jour", False), "Température": ("42", "°C", "jamais trop chaud", False),
        })  # fmt: skip
        self.assertEqual(self.lignes(genre=DUR, jours=None, secteurs=0, heures=20), {"Secteurs abîmés": ("0", "", "", False), "Allumé": ("20", "h", "", False)})
        rouge = self.lignes(vie=9, temp=75, chaud=300, secteurs=2)
        self.assertEqual({k for k, x in rouge.items() if x[3]}, {"Vie restante", "Température", "Secteurs abîmés"})
        self.assertEqual([self.lignes(temp=50, chaud=x)["Température"][2] for x in (None, 0, 75, 5400)], ["", "jamais trop chaud", "trop chaud 75 min", "trop chaud 90 h"])
        self.assertEqual([self.lignes(ecrit=x * 10**9)["Écrit"][:2] for x in (0.4, 7, 999, 1500, 412_000, 1_412_000)], [("400", "Mo"), ("7", "Go"), ("999", "Go"), ("1,5", "To"), ("412", "To"), ("1\u202f412", "To")])

    def test_date(self):
        """Elle vient des fichiers : un disque recopié ou réutilisé la fausse, et ça se voit à ses heures."""
        quand = lambda **k: self.lignes(vie=90, **k).get("En service depuis", ("",) * 3)[::2]
        self.assertEqual(quand(jours=360, heures=2000), ("déc. 2025", "d'après ses fichiers"))
        self.assertEqual(quand(jours=360, heures=20000), ("déc. 2025", "il avait déjà servi"))
        self.assertEqual(quand(jours=3000, heures=500), ("", ""))  # recopié depuis un vieux disque
        self.assertEqual(quand(jours=5, heures=30), ("déc. 2026", "d'après ses fichiers"))
        self.assertEqual(quand(jours=5, heures=None)[0], "déc. 2026")
        self.assertEqual(quand(jours=-3, heures=30), ("", ""))  # horloge déréglée
        self.assertEqual(self.lignes(jours=3000, heures=500, ecrit=10**12)["Écrit"][2], "")
        self.assertIsNone(sante.par_jour(self.disque(jours=10, heures=90), MAINTENANT))

    def test_precisions(self):
        self.assertEqual(precisions(self.disque(allumages=1338, coupures=17, lu=18_500 * 10**9, erreurs=0, reserve=100)), "Démarré 1\u202f338 fois, dont 17 après une coupure brutale. 18,5 To lus. Aucune erreur de lecture. Réserve de secours intacte.")
        self.assertEqual(precisions(self.disque(allumages=1000, coupures=900, reserve=40)), "Démarré 1\u202f000 fois. Réserve de secours : 40 %.")
        self.assertEqual(precisions(self.disque()), "")


if __name__ == "__main__":
    unittest.main()
