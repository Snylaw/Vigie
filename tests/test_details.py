import random
import struct
import unittest
from unittest import mock

import details
import espace
import sante
from details import INCONNU, compteurs_nvme, compteurs_sata, dire_lien
from sante import DUR, NVME, SSD, USB, Sante, lire_sata
from test_sante import JOURNAL, VraisReleves, fiche, lire_cases, table

TO = 10**12


def nvme(**quoi):
    """Les 4096 octets par lesquels un SSD NVMe se présente. `quoi` : {position: octets}."""
    x = bytearray(4096)
    for ou, y in {4: b"S4EVNF0M1234567890AB", 64: b"4B2QJXD7", 80: struct.pack("<I", 0x10400), 520: b"\x04", 525: b"\x01", 266: struct.pack("<2H", 358, 368), **{int(k[1:]): v for k, v in quoi.items()}}.items():
        x[ou : ou + len(y)] = y
    return bytes(x)


def sata(textes=((10, 20, "WD-WXA1A00A0123456 7"), (23, 8, "RVT04B6Q")), **mots):
    """Les 512 octets par lesquels un disque SATA se présente. `mots` : {numéro: valeur}."""
    x = [0] * 256
    for ou, combien, texte in textes:
        x[ou : ou + combien // 2] = struct.unpack(f">{combien // 2}H", texte[-combien:].ljust(combien).encode())
    for k, n in {"m76": 0x050E, "m77": 0x0086, "m78": 0x0D6C, "m80": 0x09FC, "m82": 0x0021, "m83": 0x4000, "m168": 0x0103, "m169": 1, "m217": 1, **mots}.items():
        x[int(k[1:])] = n
    return struct.pack("<256H", *x)


def dites(infos):
    return {x.nom: x.valeur for x in infos if x.valeur}


class Identite(unittest.TestCase):
    def test_nvme(self):
        self.assertEqual(
            dites(details.lire_nvme(nvme())),
            {"Micrologiciel": "4B2QJXD7", "Numéro de série": "S4EVNF0M1234567890AB", "Norme": "NVMe 1.4", "Fonctions": "S.M.A.R.T., TRIM, cache d'écriture", "Trop chaud": "à partir de 85 °C, critique à 95 °C"},
        )
        rien = dites(details.lire_nvme(nvme(o80=bytes(4), o266=bytes(4), o520=b"\xfb", o525=b"\xfe")))
        self.assertEqual((rien["Norme"], rien["Fonctions"], "Trop chaud" in rien), ("NVMe", "S.M.A.R.T.", False))
        self.assertEqual(dites(details.lire_nvme(nvme(o80=struct.pack("<I", 0x20000), o268=bytes(2))))["Trop chaud"], "à partir de 85 °C")

    def test_sata(self):
        self.assertEqual(
            dites(details.lire_sata(sata())),
            {"Micrologiciel": "RVT04B6Q", "Numéro de série": "WD-WXA1A00A0123456 7", "Branchement": "SATA 6 Gb/s", "Norme": "ACS-4", "Fonctions": "S.M.A.R.T., NCQ, TRIM, DevSleep, cache d'écriture", "Format": "2,5 pouces"},
        )
        dur = dites(details.lire_sata(sata(m76=0x0106, m77=2, m78=0, m80=0x01F0, m82=0x346B, m83=0x4208, m168=2, m169=0, m217=7200)))
        self.assertEqual((dur["Branchement"], dur["Norme"], dur["Fonctions"], dur["Format"], dur["Vitesse de rotation"]), ("SATA 1,5 Gb/s (il sait aller à 3 Gb/s)", "ATA8-ACS", "S.M.A.R.T., NCQ, cache d'écriture, économie d'énergie, réglage du bruit", "3,5 pouces", "7\u202f200 tours par minute"))

    def test_rien_d_invente(self):
        """Une case que le disque ne remplit pas ne donne pas de ligne."""
        vide = {f"m{n}": 0 for n in (76, 77, 78, 80, 82, 83, 168, 169, 217)}
        for n in (0, 0xFFFF):
            self.assertEqual(dites(details.lire_sata(sata(**dict.fromkeys(vide, n)))), {"Micrologiciel": "RVT04B6Q", "Numéro de série": "WD-WXA1A00A0123456 7"})
        self.assertEqual(dites(details.lire_sata(sata(m82=0xFFDF, m83=0x7DF7)))["Fonctions"], "S.M.A.R.T., NCQ, TRIM, DevSleep")
        self.assertEqual([dites(details.lire_sata(sata(m77=x)))["Branchement"] for x in (0, 0xFFFF, 6, 4)], ["SATA 6 Gb/s au maximum"] * 2 + ["SATA 6 Gb/s", "SATA 3 Gb/s (il sait aller à 6 Gb/s)"])
        for x in (b"", bytes(512), bytes(4096), b"\1" * 300):
            self.assertEqual((details.lire_nvme(x), details.lire_sata(x)), ([], []))

    def test_seul_le_numero_de_serie_est_cache(self):
        for infos in (details.lire_nvme(nvme()), details.lire_sata(sata())):
            self.assertEqual([x.nom for x in infos if x.secret], ["Numéro de série"])

    def test_lien(self):
        """Dit seulement quand la place occupée freine le SSD, pas l'inverse."""
        for lien, voulu in (
            ((3, 4, 3, 4), "PCIe 3.0 ×4"), ((3, 4, 4, 4), "PCIe 3.0 ×4 (il sait aller en PCIe 4.0 ×4)"), ((4, 2, 4, 4), "PCIe 4.0 ×2 (il sait aller en PCIe 4.0 ×4)"),
            ((4, 4, 0, 0), "PCIe 4.0 ×4"), ((4, 4, 3, 4), "PCIe 4.0 ×4"), ((0, 4, 4, 4), ""), ((3, 0, 4, 4), ""), ((255, 4, 4, 4), ""),
        ):  # fmt: skip
            self.assertEqual(dire_lien(*lien), voulu)

    def lire(self, genre, reponses, branche=17):
        """Les infos d'un disque qui répond ainsi. `reponses` : {(protocole, sorte): octets}."""
        x = bytearray(fiche("", "Modele", branche))
        for ou, place, texte in ((20, 200, b"FW Win  \0"), (24, 300, b" SERIE-WIN \0")):
            struct.pack_into("<I", x, ou, place)
            x[place : place + len(texte)] = texte
        with mock.patch.object(sante, "demander", lambda numero, protocole, sorte, valeur, **_: reponses.get((protocole, sorte), b"")), mock.patch.object(sante, "fiche_windows", lambda _: bytes(x)), mock.patch.object(details, "_lien", lambda _: "PCIe 4.0 ×4"):
            return dites(details._infos(Sante(genre, "", TO, "C", numero=1, modele="Un modèle 1TB")))

    def test_a_qui_on_demande(self):
        self.assertEqual(list(self.lire(NVME, {(3, 1): nvme()})), ["Modèle", "Micrologiciel", "Numéro de série", "Branchement", "Norme", "Fonctions", "Trop chaud"])
        self.assertEqual(self.lire(SSD, {(2, 1): sata()})["Micrologiciel"], "RVT04B6Q")
        secours = {"Modèle": "Un modèle 1TB", "Micrologiciel": "FW Win", "Numéro de série": "SERIE-WIN"}
        self.assertEqual(self.lire(DUR, {}), secours)  # son pilote ne transmet pas la question
        self.assertEqual(self.lire(NVME, {}), secours | {"Branchement": "PCIe 4.0 ×4"})
        self.assertEqual(self.lire(USB, {(2, 1): sata(), (3, 1): nvme()}), secours)  # en USB, on ne demande rien au disque


class Compteurs(unittest.TestCase):
    def nvme(self, **octets):
        x = bytearray(JOURNAL.ljust(512, b"\0"))
        for ou, y in octets.items():
            x[int(ou[1:]) : int(ou[1:]) + len(y)] = y
        return compteurs_nvme(Sante(NVME, "", TO, "C", **sante.lire_nvme(bytes(x)), releve=bytes(x)))

    def test_nvme(self):
        lignes = self.nvme()
        self.assertEqual([(f"{x.numero:02X}", x.valeur) for x in lignes], [
            ("01", "Aucune"), ("02", "41 °C"), ("03", "100 %"), ("04", "5 %"), ("05", "21 %"), ("06", "18,5 To"), ("07", "33,6 To"), ("08", "0"), ("09", "0"), ("0A", "15 h"), ("0B", "1\u202f338"), ("0C", "12\u202f520 h"), ("0D", "17"), ("0E", "0"), ("0F", "0"),
            ("10", "0 min"), ("11", "0 min"), ("1A", "0"), ("1B", "0"), ("1C", "0 min"), ("1D", "0 min"),
        ])  # fmt: skip
        self.assertEqual({(x.actuel, x.pire, x.alerte) for x in lignes}, {(None, None, False)})
        self.assertEqual(compteurs_nvme(Sante(NVME, "", TO, "C", **sante.lire_nvme(JOURNAL), releve=JOURNAL)), lignes)  # un journal plus court se lit aussi
        sondes = self.nvme(o200=struct.pack("<8H", 314, 0, 330, 1, 273, 0, 0, 300))
        self.assertEqual([(x.numero, x.nom, x.valeur) for x in sondes if "Sonde" in x.nom], [(0x12, "Sonde de température 1", "41 °C"), (0x14, "Sonde de température 3", "57 °C"), (0x19, "Sonde de température 8", "27 °C")])
        self.assertEqual([details._duree(x) for x in (0, 119, 120, 90_000)], ["0 min", "119 min", "2 h", "1\u202f500 h"])
        self.assertEqual([x.valeur for x in self.nvme(o216=struct.pack("<4I", 5, 1234, 119, 7260))[-4:]], ["5", "1\u202f234", "1 min", "2 h"])

    def test_nvme_en_orange(self):
        """Seulement ce qui rend le disque « à surveiller » au-dessus. Avoir eu chaud un jour n'en fait pas partie."""
        for octets, voulu in (
            ({"o0": b"\1"}, {"Alerte critique"}), ({"o0": b"\2"}, {"Alerte critique"}), ({"o1": struct.pack("<H", 273 + 72)}, {"Température"}), ({"o3": b"\4"}, {"Réserve de secours"}), ({"o3": b"\5"}, set()), ({"o5": b"\x5a"}, {"Usure"}), ({"o160": b"\2"}, {"Erreurs de données"}),
            ({"o192": struct.pack("<2I", 5, 1), "o216": struct.pack("<4I", 9, 9, 900, 900)}, set()), ({"o176": b"\xff\2"}, set()), ({"o144": b"\xff"}, set()),
        ):  # fmt: skip
            x = self.nvme(**octets)
            self.assertEqual({y.nom for y in x if y.alerte}, voulu, octets)
        self.assertEqual([self.nvme(o0=bytes([x]))[0].valeur for x in (0, 1, 6, 128)], ["Aucune", "Réserve épuisée", "Trop chaud, mémoire abîmée", "Oui"])

    def sata(self, modele, cases, genre=SSD, **champs):
        releve = bytes(4) + table(lire_cases(cases) if isinstance(cases, str) else cases)
        s = Sante(genre, "", TO, "C", **{**lire_sata(genre, modele, TO, releve), **champs}, modele=modele, releve=releve)
        return {f"{x.numero:02X}": x for x in compteurs_sata(s)}

    def test_kioxia(self):
        """Usé à 73 % : il note sa vie sur 200."""
        x = self.sata("KIOXIA-EXCERIA SATA SSD", "9:100:4200 12:100:900 167:100:0 168:100:0 169:100:0 173:127:0 192:100:31 194:70:30 241:100:500000")
        self.assertEqual([(k, y.nom, y.valeur) for k, y in x.items()], [
            ("09", "Heures allumé", "4\u202f200 h"), ("0C", "Démarrages", "900"), ("A7", "Protection en écriture", "0"), ("A8", "Erreurs de liaison SATA", "0"), ("A9", "Blocs défectueux", "0"), ("AD", "Vie restante", "27 %"),
            ("C0", "Coupures brutales", "31"), ("C2", "Température", "30 °C"), ("F1", "Total écrit", "16,8 To"),
        ])  # fmt: skip
        self.assertEqual((x["AD"].actuel, x["AD"].pire), (127, 127))

    def test_nombres_ranges_ensemble(self):
        """Certaines marques mettent trois nombres dans une case : pris pour un seul, il ferait peur pour rien."""
        dur = "5:100:0 9:100:500 12:100:9 1:82:168440053 7:63:1928738 195:82:168440053 188:100:4295032833 187:100:3"
        x = self.sata("ST2000DM008-2FR102", dur, DUR)
        self.assertEqual([x[k].valeur for k in ("01", "07", "C3", "BC", "BB")], ["00000A0A30F5", "0000001D6E22", "00000A0A30F5", "1", "3"])
        self.assertEqual(self.sata("WDC WD10EZEX", "5:100:0 9:100:500 12:100:9 1:200:31", DUR)["01"].valeur, "31")
        x = self.sata("TOSHIBA HDWD110", {3: (128, 0x000300AA00AD), 5: (100, 2 << 32 | 41), 9: (100, 0xAABBCC000100), 12: (100, 9), 196: (100, 1 << 32 | 7), 233: (100, 5), 240: (100, 0x4E7F00000123)}, DUR)
        self.assertEqual([y.valeur for y in x.values()], ["173", "41", "256 h", "9", "7", "5", "291 h"])
        self.assertEqual(self.sata("WDC WD10EZEX", {5: (100, 0), 9: (100, 1), 12: (100, 9), 233: (100, 5)}, DUR)["E9"].valeur, "5")  # ses SSD, eux, comptent là en Gio
        self.assertEqual([self.sata("X", {5: (100, 0), 9: (100, 1), 12: (100, 9), 194: (100, brut)})["C2"].valeur for brut in (0x260013001C, 0, 0xFF)], ["28 °C", "0", "255"])
        moyenne = lambda brut: self.sata("ADATA SU650", {5: (100, 0), 9: (100, 500), 12: (100, 9), 173: (100, brut)})["AD"].valeur
        self.assertEqual([moyenne(x) for x in (0, 434, 17 << 16 | 19, 0x019A01CE01B2, 0x02D7030C02AA, 0x0004002A0000)], ["0", "434", "17", "434", "727", "4"])
        a400 = lambda brut: self.sata("KINGSTON SA400S37240G", {5: (100, 0), 9: (100, 500), 12: (100, 9), 170: (100, brut)})["AA"].valeur
        self.assertEqual([a400(x) for x in (18, 2 << 32 | 18, 18 << 16)], ["18", "20", "18"])

    def test_grands_nombres(self):
        """Un vrai grand compte s'écrit en entier ; un code reste un code."""
        x = self.sata("CT500MX500SSD1", {5: (100, 0), 9: (100, 500), 12: (100, 9), 202: (90, 10), 246: (100, 4 * 10**9), 247: (100, 912_354_908), 251: (100, 912_354_908)})
        self.assertEqual([x[k].valeur for k in ("CA", "F6", "F7", "FB")], ["90 %", "2,0 To", "912\u202f354\u202f908", f"{912_354_908:012X}"])
        self.assertEqual(x["FB"].nom, INCONNU)
        lu = lambda modele: self.sata(modele, {5: (100, 0), 9: (100, 1), 12: (100, 9), 242: (100, 4 * 10**9)})["F2"].valeur
        self.assertEqual((lu("Samsung SSD 860 EVO"), lu("Marque inconnue")), ("2,0 To", "4\u202f000\u202f000\u202f000"))  # sans unité quand on ne la connaît pas

    def test_par_marque(self):
        """Le même numéro n'a pas le même sens partout."""
        debut = {5: (100, 0), 9: (100, 500), 12: (100, 9)}
        for modele, cases, numero, voulu in (
            ("SK hynix SC311 SATA 256GB", {180: (100, 774)}, "B4", ("Blocs de réserve", "774")),
            ("CT500MX500SSD1", {180: (100, 25)}, "B4", ("Blocs de réserve", "25")),
            ("Samsung SSD 860 EVO", {180: (100, 25)}, "B4", ("Réserve restante", "25")),
            ("Samsung SSD 860 EVO", {177: (98, 40)}, "B1", ("Effacements en moyenne", "40")),
            ("WDC WDS500G2B0B", {233: (100, 6041)}, "E9", ("Écrit dans la mémoire", "6,5 To")),
            ("WDC WDS500G2B0B", {230: (1, 0)}, "E6", ("Vie restante", "non rempli")),
            ("SanDisk SD7SB3Q128G", {230: (100, 47)}, "E6", ("Vie restante", "47")),  # ni vide, ni compris : tel quel
            ("INTEL SSDSC2KW256G8", {249: (100, 3000)}, "F9", ("Écrit dans la mémoire", "3,2 To")),
            ("APPLE SSD SM0256G", {174: (100, 1_000_000)}, "AE", ("Total lu", "1,0 To")),
            ("Marque inconnue", {174: (100, 12)}, "AE", ("Coupures brutales", "12")),
            ("Marque inconnue", {234: (100, 12)}, "EA", (INCONNU, "12")),
        ):
            with self.subTest(modele, numero=numero):
                x = self.sata(modele, debut | cases)[numero]
                self.assertEqual((x.nom, x.valeur), voulu)

    def test_disque_dur_en_orange(self):
        debut = {5: (100, 0), 9: (100, 500), 12: (100, 9), 197: (100, 0), 198: (100, 0), 199: (100, 60)}
        for cases, voulu in (({}, set()), ({5: (90, 24)}, {"05"}), ({197: (100, 8), 198: (100, 8)}, {"C5", "C6"}), ({197: (100, 0xFFFFFFFF)}, set())):
            self.assertEqual({k for k, x in self.sata("WDC WD10EZEX", debut | cases, DUR).items() if x.alerte}, voulu)
        self.assertFalse(any(x.alerte for x in self.sata("Samsung SSD 860 EVO", debut | {5: (90, 24)}).values()))  # un SSD en remplace : c'est prévu

    def test_vrais_releves(self):
        """Tout se lit, sans trou ni doublon, et le détail dit la même chose que les grands chiffres."""
        VraisReleves.setUpClass()
        inconnus = 0
        for genre, modele, cases, *_ in VraisReleves.releves:
            genre = {"HDD": DUR, "SSD": SSD}[genre]
            x = self.sata(modele, cases, genre)
            s = lire_sata(genre, modele, TO, bytes(4) + table(lire_cases(cases)))
            with self.subTest(modele):
                self.assertEqual(sorted(int(k, 16) for k in x), sorted(lire_cases(cases)))
                self.assertTrue(all(y.nom and y.valeur for y in x.values()))
                valeurs = {y.nom: y.valeur for y in x.values()}
                if s["heures"]:
                    self.assertEqual(valeurs["Heures allumé"], f"{sante._milliers(s['heures'])} h")
                if s.get("vie") is not None and "Vie restante" in valeurs:
                    self.assertEqual(valeurs["Vie restante"], f"{s['vie']} %")
                if s["ecrit"]:
                    self.assertEqual(valeurs["Total écrit"], sante._quantite(s["ecrit"]))
                self.assertEqual(any(y.alerte for y in x.values()), bool(s.get("secteurs")))
            inconnus += sum(y.nom == INCONNU for y in x.values())
        self.assertLess(inconnus / sum(len(lire_cases(x[2])) for x in VraisReleves.releves), 0.12)


class Ensemble(unittest.TestCase):
    def test_note(self):
        rien = lambda s: details.lire(s).note
        with mock.patch.object(details, "_infos", lambda _: []):
            self.assertEqual(rien(Sante(USB, "", TO, "D")), "")
            vieux = lambda n: Sante(NVME, "", TO, "C", **sante.lire_nvme(JOURNAL), releve=JOURNAL[:176] + bytes([n]) + bytes(335))
            self.assertEqual((rien(vieux(0)), "sans gravité" in rien(vieux(9))), ("", True))
            dur = lambda brut: Sante(DUR, "", TO, "D", modele="ST1", releve=bytes(4) + table({5: (100, 0), 9: (100, 1), 12: (100, 1), 1: (80, brut)}))
            self.assertIn("Une valeur comme 00000A0230F5 mélange", rien(dur(0x0A0230F5)))
            self.assertTrue(rien(dur(0)).endswith("jamais atteinte."))

    def test_n_importe_quoi(self):
        """Quoi que réponde un disque, l'écran s'ouvre."""
        hasard = random.Random(5)
        VraisReleves.setUpClass()
        modeles = [x[1] for x in VraisReleves.releves] + ["", "APPLE SSD", "Inconnu"]

        def octets(n):
            brut = hasard.choice((hasard.randbytes, lambda n: bytes([hasard.randrange(256)]) * n, bytes))(n)
            return brut[: hasard.choice((n, n, n, hasard.randrange(n)))]

        with mock.patch.object(espace, "_interroger", lambda *a: None), mock.patch.object(sante, "demander", lambda *a, combien=512, **k: octets(combien)):
            for _ in range(4000):
                genre, modele, releve = hasard.choice((NVME, DUR, SSD, SSD, USB)), hasard.choice(modeles), octets(512)
                if genre in (DUR, SSD):
                    cases = {hasard.randrange(1, 256): (hasard.randrange(256), hasard.getrandbits(hasard.choice((3, 16, 30, 48)))) for _ in range(hasard.randrange(30))}
                    releve = bytes(4) + table({9: (1, 1)} | dict(list(cases.items())[:29]))
                    champs = lire_sata(genre, modele, TO, releve)
                else:
                    champs = sante.lire_nvme(releve) if genre == NVME else {}
                    releve = releve if champs else b""
                lu = details.lire(Sante(genre, "", TO, "C", **champs, numero=0, modele=modele, releve=releve))
                for x in (*lu.infos, *lu.compteurs):
                    self.assertTrue(x.valeur and isinstance(x.valeur, str) and x.valeur.replace("\u202f", "").isprintable() and "None" not in x.valeur, x)

    def test_ce_pc(self):
        """Sur le vrai PC : chaque disque se présente."""
        for s in sante.lire():
            lu = details.lire(s)
            noms = [x.nom for x in lu.infos]
            self.assertEqual(("Modèle" in noms, len(set(noms))), (bool(s.modele), len(noms)))
            self.assertLessEqual(sum(x.secret for x in lu.infos), 1)
            if s.genre == NVME and s.releve:
                self.assertGreaterEqual(len(lu.compteurs), 21)


if __name__ == "__main__":
    unittest.main()
