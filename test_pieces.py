"""Le catalogue livré, et tout ce qui doit le faire refuser."""

import lzma
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import demarrage
import pieces
from pieces import Invalide

LIVRE = (demarrage.RESSOURCES / pieces.FICHIER).read_bytes()
TEXTE = pieces.deplier(LIVRE)
CATALOGUE = pieces.lire(TEXTE)


def plier(texte):
    return lzma.compress(texte.encode("utf-8"), preset=0)


def sans(texte, debut):
    """Le catalogue, sans les lignes qui commencent ainsi."""
    return "\n".join(x for x in texte.split("\n") if not x.startswith(debut))


class TestNoms(unittest.TestCase):
    def test_processeurs(self):
        for brut, attendu in (
            ("AMD Ryzen 7 5800X3D 8-Core Processor           ", "Ryzen 7 5800X3D"),
            ("AMD Ryzen 5 5600G with Radeon Graphics", "Ryzen 5 5600G"),
            ("AMD Ryzen 7 PRO 4750G with Radeon Graphics", "Ryzen 7 4750G"),
            ("AMD Ryzen Threadripper PRO 5975WX 32-Cores", "Ryzen Threadripper PRO 5975WX"),
            ("Intel(R) Core(TM) i5-9400F CPU @ 2.90GHz", "Core i5-9400F"),
            ("12th Gen Intel(R) Core(TM) i7-12700K", "Core i7-12700K"),
            ("Intel Core i7 12700K OEM/Tray", "Core i7-12700K"),
            ("Intel(R) Core(TM) Ultra 7 265K", "Core Ultra 7 265K"),
            ("Intel(R) Core(TM) Ultra 7 270K Plus", "Core Ultra 7 270K Plus"),
            ("Intel(R) Xeon(R) CPU E3-1231 v3 @ 3.40GHz", "Xeon E3-1231 v3"),
            ("AMD FX(tm)-8350 Eight-Core Processor", "FX-8350"),
            ("Intel(R) Pentium(R) Gold G5400 CPU @ 3.70GHz", "Pentium Gold G5400"),
            ("AMD Athlon(tm) X4 860K Quad Core Processor", "Athlon X4 860K"),
        ):
            with self.subTest(brut):
                self.assertEqual(pieces.nom_cpu(brut), attendu)

    def test_cartes(self):
        for brut, attendu in (
            ("NVIDIA GeForce RTX 4070", "GeForce RTX 4070"),
            ("NVIDIA GeForce GTX 1060 6GB", "GeForce GTX 1060"),
            ("NVIDIA GeForce RTX 4070 SUPER", "GeForce RTX 4070 SUPER"),
            ("NVIDIA GeForce RTX 3050 6GB Laptop GPU", "GeForce RTX 3050 Laptop GPU"),
            ("AMD Radeon RX 6700 XT", "Radeon RX 6700 XT"),
            ("Radeon (TM) RX 480 Graphics", "Radeon RX 480"),
            ("Radeon RX 580 Series", "Radeon RX 580"),
            ("Radeon RX550/550 Series", "Radeon RX 550"),
            ("Radeon RX Vega", "Radeon RX Vega 56"),
            ("AMD Radeon(TM) Graphics", "Radeon Graphics"),
            ("Intel(R) Arc(TM) B580 Graphics", "Arc B580"),
            ("Intel(R) UHD Graphics 630", "UHD Graphics 630"),
        ):
            with self.subTest(brut):
                self.assertEqual(pieces.nom_gpu(brut), attendu)

    def test_le_plus_proche_a_defaut(self):
        proche = pieces.trouver_cpu(CATALOGUE, "Intel(R) Core(TM) i5-10505 CPU @ 3.20GHz")
        self.assertEqual((proche.nom, proche.puissance, proche.prix), ("Core i5-10505", CATALOGUE.cpu["Core i5-10500"].puissance, None))
        for inconnu in ("AMD Ryzen 9 7945HX with Radeon Graphics", "13th Gen Intel(R) Core(TM) i7-13620H", "Intel(R) Core(TM) i7 CPU         860  @ 2.80GHz", "Snapdragon X Elite", ""):
            with self.subTest(inconnu):
                self.assertIsNone(pieces.trouver_cpu(CATALOGUE, inconnu))

    def test_la_carte_de_la_bonne_memoire(self):
        for go, attendu in ((2.9, 3), (5.97, 6), (None, 3)):
            self.assertEqual(pieces.trouver_gpu(CATALOGUE, "NVIDIA GeForce GTX 1060 6GB", go).go, attendu)
        self.assertIsNone(pieces.trouver_gpu(CATALOGUE, "Microsoft Basic Display Adapter", 0))


class TestCatalogueLivre(unittest.TestCase):
    def test_complet(self):
        self.assertGreater(len(CATALOGUE.cpu), 400)
        self.assertGreater(len(CATALOGUE.gpu), 250)
        self.assertEqual(pieces.verifier(LIVRE), CATALOGUE.edition)
        self.assertLess(len(LIVRE), 60_000)

    def test_tout_ce_qui_se_vend_est_decrit(self):
        prises = {cle.split()[0] for genre, cle in CATALOGUE.pieces if genre == "carte"}
        for x in CATALOGUE.cpu.values():
            if x.prix:
                with self.subTest(x.nom):
                    self.assertIn(x.prise, prises)  # sans carte mère à vendre, il ne servirait à personne
                    self.assertTrue(x.puissance and x.sortie)
                    self.assertTrue(30 <= x.prix <= 1500, x.prix)
        for x in CATALOGUE.gpu.values():
            if x.prix:
                with self.subTest(x.nom):
                    self.assertTrue(x.go and x.full_hd and x.qhd and x.conseille and x.court)
                    self.assertTrue(100 <= x.prix <= 9000, x.prix)

    def test_une_seule_ligne_par_piece(self):
        lignes = [tuple(x.split("|")[: 3 if x[0] in "gp" else 2]) for x in TEXTE.split("\n") if x[:2] in ("c|", "g|", "p|", "b|")]
        self.assertEqual(len(lignes), len(set(lignes)))


class TestRefus(unittest.TestCase):
    def refuse(self, texte):
        with self.assertRaises(Invalide):
            pieces.verifier(plier(texte))

    def test_fichier_abime(self):
        for octets in (b"", b"404: Not Found", LIVRE[:-4], LIVRE[:-200], LIVRE[:3000], lzma.compress(TEXTE.encode(), preset=9), LIVRE[:500] + b"\0" + LIVRE[501:], lzma.compress(b"\xff\xfe"), lzma.compress(b"0" * (pieces.TAILLE_MAX + 1), preset=0)):
            with self.subTest(len(octets)), self.assertRaises(Invalide):
                pieces.verifier(octets)

    def test_autre_format(self):
        tete, reste = TEXTE.split("\n", 1)
        titre, _, edition, releve, *_ = tete.split("|")
        self.assertEqual(pieces.verifier(plier(TEXTE)), edition)
        for tete in ("", "vigie-pieces", f"autre|1|{edition}|{releve}", f"{titre}|2|{edition}|{releve}", f"{titre}|1|demain|{releve}", f"{titre}|1|{edition}|", f"{titre}|1|{edition}|hier"):
            with self.subTest(tete):
                self.refuse(f"{tete}\n{reste}")

    def test_une_seule_ligne_bizarre(self):
        for ligne in (
            "c|Ryzen 9|AM5|8|120|0|2024-11|100",  # il manque une colonne
            "c|Ryzen 9|AM5|8|120|0|2024-11|100|400|",
            "c|Ryzen 9|AM5|huit|120|0|2024-11|100|400",
            "c|Ryzen 9|AM5|8|120|2|2024-11|100|400",
            "c|Ryzen 9|AM5|8|120|0|2024-13|100|400",
            "c|Ryzen 9|AM5|8|120|0|2024-11|nan|400",
            "c|Ryzen 9|AM5|8|120|0|2024-11|100|0",
            "c||AM5|8|120|0|2024-11|100|400",
            f"c|{'R' * 71}|AM5|8|120|0|2024-11|100|400",
            "c|Ryzen\t9|AM5|8|120|0|2024-11|100|400",
            "g|Arc|-1|200|600|250|90|90|300",
            "b|Boîtier|5000|160",
            "p|carte|X Y|Carte mère|gratuite",
        ):
            with self.subTest(ligne):
                self.refuse(f"{TEXTE}\n{ligne}")

    def test_piece_indispensable_absente(self):
        for debut in ("p|memoire|DDR5 32|", "p|carte|AM5 DDR5|", "p|alimentation|", "p|ventirad|", "p|disque|", "c|", "g|"):
            with self.subTest(debut):
                self.assertNotEqual(sans(TEXTE, debut), TEXTE)
                self.refuse(sans(TEXTE, debut))

    def test_genre_d_une_version_plus_recente(self):
        self.assertEqual(pieces.verifier(plier(f"{TEXTE}\nz|un genre|que cette version|ne connaît pas")), CATALOGUE.edition)


class TestDossier(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def deposer(self, edition):
        tete, reste = TEXTE.split("\n", 1)
        titre, format_, _, releve, *_ = tete.split("|")
        (self.dossier / pieces.FICHIER).write_bytes(plier(f"{titre}|{format_}|{edition}|{releve}\n{reste}"))

    def test_le_plus_recent_des_deux(self):
        self.assertEqual(pieces.edition(self.dossier), CATALOGUE.edition)
        self.deposer("2099-01-01T00:00")
        self.assertEqual((pieces.edition(self.dossier), pieces.charger(self.dossier).edition), ("2099-01-01T00:00",) * 2)
        self.deposer("2020-01-01T00:00")  # Vigie s'est mise à jour depuis
        self.assertEqual(pieces.charger(self.dossier).edition, CATALOGUE.edition)

    def test_celui_d_internet_est_abime(self):
        (self.dossier / pieces.FICHIER).write_bytes(b"<html>")
        self.assertEqual(pieces.charger(self.dossier).edition, CATALOGUE.edition)
        with mock.patch.object(demarrage, "RESSOURCES", self.dossier), self.assertRaises(Invalide):
            pieces.charger(self.dossier)

    def test_boitiers(self):
        noms = lambda demande: [x.nom for x in pieces.chercher_boitiers(self.dossier, demande)]
        for demande in ("h510", "NZXT H510", "nzxt-h510", "H510 nzxt", "  h5 10 "):
            with self.subTest(demande):
                self.assertEqual(noms(demande)[0], "NZXT H510")
        self.assertEqual(noms("k500")[0], "Cooler Master MasterBox K500")  # avant le Deepcool CK500
        self.assertIn("Meshify 2", noms("meshify2")[0])
        self.assertEqual(noms(""), [])
        self.assertEqual(noms(" - "), [])
        self.assertEqual(noms("un boîtier qui n'existe pas"), [])
        self.assertEqual(len(noms("a")), 6)


if __name__ == "__main__":
    unittest.main()
