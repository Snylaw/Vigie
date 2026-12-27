"""Les pièces proposées à des PC inventés, puis à des centaines tirés au hasard : tout ce qui se propose doit pouvoir s'y monter."""

import random
import unittest
from datetime import datetime

import composants
import configurateur
import pieces
from composants import COMPACT, PORTABLE, TOUR, Barrettes, Disque, Mere, Pc
from configurateur import BUDGETS, Configurateur, Jeu, estimer
from performances import CHAUD, FIL, GPU, LIBRE, MEMOIRE, PLAFOND, PROCESSEUR, VRAM
from test_pieces import CATALOGUE

FHD60, FHD144, QHD144, UHD = (1920, 1080, 60), (1920, 1080, 144), (2560, 1440, 144), (3840, 2160, 144)
SSD, LENT = Disque("SSD NVMe", 1000 * 10**9, 390 * 10**9, "C", True), Disque("Disque dur", 1000 * 10**9, 90 * 10**9, "C", True)


def barrettes(sorte, *places, vitesse=3200, petites=False, soudees=False):
    return Barrettes(sum(places), sorte, vitesse, list(places), petites, soudees)


def mere(chipset, marque="MSI", bios=datetime(2021, 5, 1), mini=False, fermee=False):
    return Mere(f"{chipset or '8A2B'} PRO", marque, chipset, mini, bios, fermee)


def pc(cpu, gpu, go, mere, memoire, ecran=FHD144, disques=(SSD,), forme=TOUR):
    connu = pieces.trouver_cpu(CATALOGUE, cpu) or (composants.trop_vieux(cpu, memoire) if forme == TOUR else None)
    return Pc(forme, pieces.nom_cpu(cpu), connu, pieces.nom_gpu(gpu), pieces.trouver_gpu(CATALOGUE, gpu, go), go, mere, memoire, list(disques), ecran)


DEUX_FOIS_8, UNE_DE_8 = barrettes("DDR4", 0, 8, 0, 8), barrettes("DDR4", 0, 8, 0, 0)
# nom : (PC, jeux, ce que l'utilisateur a indiqué)
PCS = {
    "am4 au bout": (pc("Ryzen 7 5800X3D", "GeForce RTX 4070", 12, mere("B550"), barrettes("DDR4", 0, 16, 0, 16), QHD144), [Jeu("ROB RUN", 9, FIL, 115, 41, 97, 69), Jeu("Dead by Daylight", 2, PLAFOND, 120, 55, 60, 60)], {}),
    "ryzen 3600": (pc("Ryzen 5 3600", "GeForce RTX 3060", 12, mere("B450"), DEUX_FOIS_8), [Jeu("ROB RUN", 14, FIL, 77, 45, 97, 74)], {"alimentation": 650, "boitier": ["NZXT H510", 381, 165], "ventirad": "origine"}),
    "gtx 1060": (pc("Core i5-9400F", "GeForce GTX 1060", 6, mere("B365"), barrettes("DDR4", 8, 0, 8, 0), FHD60), [Jeu("Fortnite", 20, GPU, 45, 98, 60, 70), Jeu("Minecraft", 5, PLAFOND, 60, 40, 80, 60)], {}),
    "7700K": (pc("Core i7-7700K", "GeForce GTX 1080 Ti", 11, mere("Z270"), DEUX_FOIS_8, QHD144), [Jeu("ARC Raiders", 30, GPU, 58, 98, 75, 80), Jeu("Counter-Strike 2", 12, FIL, 130, 70, 95, 60)], {"alimentation": 750}),
    "de marque": (pc("Core i5-12400F", "GeForce RTX 3060", 12, mere("", "HP", fermee=True), barrettes("DDR4", 16, 0)), [Jeu("Dead by Daylight", 9, PLAFOND, 120, 55, 70, 60), Jeu("Fortnite", 5, FIL, 110, 60, 96, 66)], {}),
    "sans carte": (pc("Ryzen 5 5600G", "Radeon Graphics", 0, mere("A520"), barrettes("DDR4", 8, 8), FHD60), [Jeu("Roblox", 10, GPU, 42, 98, 40, 70)], {}),
    "haut de gamme": (pc("Ryzen 7 9800X3D", "GeForce RTX 4090", 24, mere("X870E"), barrettes("DDR5", 0, 16, 0, 16), UHD), [Jeu("Cyberpunk 2077", 10, GPU, 72, 98, 45, 50)], {"alimentation": 1000}),
    "ddr3": (pc("Core i5-3570", "GeForce GTX 750 Ti", 2, mere("H77"), barrettes("DDR3", 4, 4, 0, 0), FHD60, [LENT]), [Jeu("Roblox", 10, GPU, 45, 97, None, 88)], {}),
    "8 Go pleins": (pc("Ryzen 5 2600", "Radeon RX 580", 8, mere("B350"), UNE_DE_8, FHD60), [Jeu("Fortnite", 10, MEMOIRE, 55, 70, 70, 97)], {}),
    "portable": (pc("Ryzen 5 7535HS", "GeForce RTX 3050 6GB Laptop GPU", 6, mere("", "HP", fermee=True), barrettes("DDR5", 8, 0, petites=True), disques=[Disque("SSD NVMe", 512 * 10**9, 60 * 10**9, "C", True)], forme=PORTABLE), [Jeu("Roblox", 25, PLAFOND, 60, 30, 50, 82)], {}),
    "sans jeu": (pc("Ryzen 5 5600X", "Radeon RX 6700 XT", 12, mere("B550"), DEUX_FOIS_8), [], {}),
    "images jamais vues": (pc("Ryzen 5 5600X", "Radeon RX 6700 XT", 12, mere("B550"), DEUX_FOIS_8), [Jeu("Roblox", 6, FIL, None, 40, 95, 60)], {}),
    "trop chaud": (pc("Ryzen 7 5700X", "GeForce RTX 3070", 8, mere("B550"), barrettes("DDR4", 0, 16, 0, 16), QHD144), [Jeu("Warzone", 12, CHAUD, 80, 96, 60, 60)], {"alimentation": 650}),
    "inconnu": (pc("Core i7 860", "Radeon R9 200 Series", 4, mere(""), barrettes("DDR3", 4, 4, 0, 0), FHD60), [Jeu("League of Legends", 6, FIL, 48, 40, 97, 60)], {}),
}


def calcul(nom, **infos):
    x, jeux, siennes = PCS[nom]
    return Configurateur(CATALOGUE, x, jeux, siennes | infos)


def au_hasard(graine):
    """Un PC, des jeux et des indications plausibles."""
    r = random.Random(graine)
    chipsets = {"AM4": ["A320", "B350", "B450", "X470", "A520", "B550", "X570"], "AM5": ["A620", "B650", "B850", "X870E"], "LGA1700": ["H610", "B660", "B760", "Z790"], "LGA1851": ["B860", "Z890"], "LGA1200": ["H410", "B560"], "LGA1151": ["H310", "B365", "Z390"], "LGA1150": ["H81", "Z97"]}
    cpu = r.choice([x for x in CATALOGUE.cpu.values() if x.prise in chipsets and x.puissance])
    gpu = r.choice([x for x in CATALOGUE.gpu.values() if x.full_hd and "Laptop" not in x.nom])
    sorte = {"AM5": "DDR5", "LGA1851": "DDR5", "LGA1150": "DDR3"}.get(cpu.prise) or ("DDR4" if cpu.prise != "LGA1700" else r.choice(["DDR4", "DDR5"]))
    fermee = r.random() < 0.15
    x = Pc(
        r.choice([TOUR] * 8 + [PORTABLE, COMPACT]),
        cpu.nom,
        cpu if r.random() < 0.95 else None,
        gpu.nom,
        gpu if r.random() < 0.95 else None,
        gpu.go,
        mere("" if fermee else r.choice(chipsets[cpu.prise]), "Dell" if fermee else "ASUS", r.choice([None, datetime(2019, 1, 1), datetime(2025, 1, 1)]), r.random() < 0.1, fermee),
        barrettes(sorte, *r.choice([(8, 0), (16, 0), (8, 8), (0, 8, 0, 8), (0, 16, 0, 16), (16, 16, 16, 16), (4, 4, 0, 0)]), petites=r.random() < 0.1, soudees=r.random() < 0.05),
        [r.choice([SSD, LENT]) for _ in range(r.randint(1, 3))],
        r.choice([FHD60, FHD144, QHD144, UHD]),
    )
    limites = (FIL, PROCESSEUR, GPU, VRAM, MEMOIRE, CHAUD, PLAFOND, LIBRE)
    jeux = [Jeu(f"Jeu {n}", r.uniform(0.1, 30), r.choice(limites), r.choice([None, r.uniform(20, 300)]), r.choice([None, r.uniform(5, 100)]), r.choice([None, r.uniform(20, 100)]), r.uniform(20, 100)) for n in range(r.randint(0, 4))]
    infos = {}
    if r.random() < 0.5:
        infos["alimentation"] = r.choice([450, 550, 650, 750, 850, 1000])
    if r.random() < 0.5:
        infos["ventirad"] = r.choice(["origine", "grand", "eau"])
    if r.random() < 0.5:
        infos["boitier"] = ["Un boîtier", r.choice([None, 170, 250, 330, 400]), r.choice([None, 45, 160])]
    return x, sorted(jeux, key=lambda j: -j.heures), infos


class TestJeux(unittest.TestCase):
    def partie(self, jeu="Roblox", debut="2026-12-20 21:00:00", limite=GPU, duree=3600, **colonnes):
        return {"début": debut, "jeu": jeu, "durée (s)": str(duree), "limite": limite} | {k.replace("_", " "): v for k, v in colonnes.items()}

    def lire(self, *parties):
        return configurateur.jeux(list(parties), datetime(2026, 12, 26))

    def test_le_plus_joue_d_abord(self):
        x = self.lire(self.partie("A", duree=600), self.partie("B", duree=5000), self.partie("A", duree=900))
        self.assertEqual([(j.nom, round(j.heures * 3600)) for j in x], [("B", 5000), ("A", 1500)])

    def test_le_dernier_mois(self):
        vieille = self.partie("Vieux", "2026-10-01 21:00:00")
        self.assertEqual([j.nom for j in self.lire(vieille, self.partie("Neuf"))], ["Neuf"])
        self.assertEqual([j.nom for j in self.lire(vieille)], ["Vieux"])  # rien de plus récent

    def test_ce_qui_l_a_freine_le_plus_longtemps(self):
        x = self.lire(
            self.partie(limite=GPU, duree=1000, **{"images/s": "60", "carte graphique (%)": "98"}),
            self.partie(limite=FIL, duree=3000, **{"images/s": "100", "carte graphique (%)": "40", "cœur le plus chargé (%)": "96", "mémoire max (%)": "71"}),
            self.partie(limite=FIL, duree=1000, **{"images/s": "132", "carte graphique (%)": "", "mémoire max (%)": "83"}),
        )[0]
        self.assertEqual((x.limite, x.images, x.gpu, x.fil, x.memoire), (FIL, 108, 40, 96, 83))

    def test_un_coeur_a_fond_sans_images_ne_prouve_rien(self):
        comptee = self.partie(limite=PLAFOND, duree=600, **{"images/s": "118", "images/s le plus souvent": "120 (87 %)"})
        x = self.lire(self.partie(limite=FIL, duree=9000), comptee)[0]
        self.assertEqual((x.limite, x.images), (PLAFOND, 120))
        self.assertEqual(round(x.heures * 3600), 9600)
        self.assertEqual(self.lire(self.partie(limite=FIL))[0].limite, FIL)

    def test_ligne_coupee(self):
        self.assertEqual(self.lire({"début": "2026-12-20", "jeu": None, "limite": None}, {"début": None, "jeu": "A", "limite": GPU}), [])
        self.assertEqual(self.lire(), [])
        self.assertEqual(self.lire(self.partie(duree="illisible"))[0].heures, 0)


class TestEstimer(unittest.TestCase):
    def test_processeur_a_fond(self):
        jeu = Jeu("ROB RUN", 9, FIL, 115, 41, 97, 69)
        self.assertAlmostEqual(estimer(jeu, 1.3, 1).apres, 149.5)
        self.assertAlmostEqual(estimer(jeu, 1, 3).apres, 115)  # une carte plus forte n'y change rien
        limite = estimer(jeu, 10, 1)
        self.assertAlmostEqual(limite.apres, 115 / 0.41)  # c'est alors la carte graphique qui limite
        self.assertAlmostEqual(limite.part_gpu, 100)

    def test_carte_graphique_a_fond(self):
        jeu = Jeu("Fortnite", 9, GPU, 45, 98, 60, 69)
        self.assertAlmostEqual(estimer(jeu, 1, 1.5).apres, 67.5)
        self.assertAlmostEqual(estimer(jeu, 1, 5).apres, 75)  # le cœur le plus chargé était déjà à 60 %
        self.assertTrue(estimer(jeu, 1, 1.5).sur)
        self.assertFalse(estimer(jeu._replace(fil=None), 1, 1.5).sur)

    def test_rien_ne_le_freine(self):
        for limite in (PLAFOND, LIBRE, MEMOIRE):
            e = estimer(Jeu("Dead by Daylight", 9, limite, 120, 55, 60, 60), 2, 2)
            self.assertEqual((e.avant, e.apres, e.part_gpu, e.part_cpu), (120, 120, 27.5, 30))

    def test_images_jamais_vues(self):
        self.assertAlmostEqual(estimer(Jeu("Roblox", 6, FIL, None, 40, 95, 60), 1.2, 1).apres, 120)


class TestCompatibilite(unittest.TestCase):
    def accepte(self, cpu, *carte, **reste):
        x = pc({"AM4": "Ryzen 5 2600", "AM5": "Ryzen 5 7600", "LGA1700": "Core i3-12100F"}[CATALOGUE.cpu[cpu].prise], "GeForce RTX 3060", 12, mere(*carte, **reste), DEUX_FOIS_8)
        return Configurateur(CATALOGUE, x, []).accepte(CATALOGUE.cpu[cpu])

    def test_carte_mere(self):
        for cpu, chipset, bios, attendu in (
            ("Ryzen 7 5800X3D", "B550", datetime(2023, 1, 1), ""),
            ("Ryzen 7 5800X3D", "B550", datetime(2021, 1, 1), "bios"),  # sorti en avril 2022
            ("Ryzen 7 5800X3D", "B550", None, "bios"),
            ("Ryzen 5 5600X", "B450", datetime(2021, 1, 1), "bios"),  # connu des B450 quelques mois après les B550
            ("Ryzen 5 5600X", "B550", datetime(2021, 1, 1), ""),
            ("Ryzen 5 5600X", "A320", datetime(2023, 1, 1), "verifier"),
            ("Ryzen 9 5950X", "A520", datetime(2023, 1, 1), None),  # l'alimentation de cette carte mère ne suivrait pas
            ("Core i7-14700KF", "H610", datetime(2025, 1, 1), None),
            ("Core i7-14700KF", "Z790", datetime(2025, 1, 1), ""),
        ):
            with self.subTest(cpu=cpu, chipset=chipset, bios=bios):
                self.assertEqual(self.accepte(cpu, chipset, bios=bios), attendu)
        self.assertEqual(self.accepte("Core i7-14700KF", "", fermee=True), "marque")

    def test_autre_prise(self):
        c = calcul("ryzen 3600")
        self.assertIsNone(c.accepte(CATALOGUE.cpu["Ryzen 7 9800X3D"]))
        self.assertEqual(c.carte_neuve(CATALOGUE.cpu["Ryzen 7 9800X3D"]), ("AM5", "DDR5"))
        self.assertEqual(c.carte_neuve(CATALOGUE.cpu["Core i5-14400F"]), ("LGA1700", "DDR4"))  # celle qui garde sa mémoire
        self.assertIsNone(c.carte_neuve(CATALOGUE.cpu["Ryzen 7 5800X3D"]))
        self.assertIsNone(calcul("de marque").carte_neuve(CATALOGUE.cpu["Ryzen 7 9800X3D"]))

    def test_memoire_gardee(self):
        x, jeux, _ = PCS["ryzen 3600"]
        garde = lambda m, sorte="DDR4": Configurateur(CATALOGUE, x._replace(memoire=m), jeux).garde_memoire(sorte)
        self.assertTrue(garde(DEUX_FOIS_8))
        for m in (DEUX_FOIS_8._replace(petites=True), DEUX_FOIS_8._replace(soudees=True), Barrettes(0, "", None, [], False, False)):
            self.assertFalse(garde(m))
        self.assertFalse(garde(DEUX_FOIS_8, "DDR5"))

    def test_affiche_sans_carte_graphique(self):
        c = calcul("sans carte")
        for nom, oui in (("Ryzen 5 5600G", True), ("Ryzen 5 5600X", False), ("Ryzen 5 7600", True), ("Ryzen 5 7500F", False), ("Core i5-14400F", False), ("Core i5-14400", True), ("Core Ultra 7 265K", True), ("Core Ultra 7 265KF", False)):
            with self.subTest(nom):
                self.assertEqual(c.montre(CATALOGUE.cpu[nom]), oui)
        self.assertTrue(all(c.montre(CATALOGUE.cpu[o.cle]) for _, liste in c.processeurs() for o in liste))

    def test_longueur_du_boitier(self):
        toutes, _ = calcul("gtx 1060").cartes()
        courtes, trop_longues = calcul("gtx 1060", boitier=["Un petit", 180, None]).cartes()
        self.assertTrue(courtes and trop_longues and len(courtes) < len(toutes))
        for o in courtes:
            self.assertLessEqual(calcul("gtx 1060").gpu({"gpu": o.cle}).court, 180)
        self.assertEqual(calcul("gtx 1060", boitier=["Inconnu", None, None]).cartes()[1], 0)


class TestAchats(unittest.TestCase):
    def zones(self, c, **choix):
        return {a.zone: a for a in c.achats(choix)}

    def test_tout_ce_qu_il_oblige_a_changer(self):
        c = calcul("ryzen 3600")
        seul = self.zones(c, cpu="Ryzen 5 5600X")
        self.assertEqual(list(seul), ["cpu"])
        tout = self.zones(c, cpu="Ryzen 7 9800X3D")
        self.assertEqual(set(tout), {"cpu", "cm", "ram", "ven"})
        self.assertEqual((tout["cm"].nom, tout["ram"].nom), ("Carte mère B850", "16 Go de DDR5-6000"))
        self.assertEqual(c.prix({"cpu": "Ryzen 7 9800X3D"}), sum(a.prix for a in tout.values()))
        self.assertEqual(set(self.zones(c, cpu="Core i5-14400F")), {"cpu", "cm"})  # sa DDR4 va sur la nouvelle carte mère

    def test_petite_carte_mere(self):
        x, jeux, _ = PCS["ryzen 3600"]
        petite = self.zones(Configurateur(CATALOGUE, x._replace(mere=mere("B450", mini=True)), jeux), cpu="Ryzen 7 9800X3D")["cm"]
        self.assertEqual((petite.nom, petite.prix), ("Carte mère B850 mini-ITX", CATALOGUE.pieces["carte", "AM5 DDR5"].prix + 60))

    def test_alimentation_seulement_si_elle_est_trop_juste(self):
        gourmande = next(x for x in CATALOGUE.gpu.values() if x.prix and x.conseille == 750)
        for watts, ajoutee in ((None, False), (450, True), (650, True), (750, False), (1000, False)):
            with self.subTest(watts):
                c = calcul("gtx 1060", **({"alimentation": watts} if watts else {}))
                self.assertEqual("psu" in self.zones(c, gpu=f"{gourmande.nom}|{gourmande.go}"), ajoutee)
        self.assertEqual(self.zones(calcul("gtx 1060", alimentation=450), gpu=f"{gourmande.nom}|{gourmande.go}")["psu"].nom, "Alimentation de 750 W")

    def test_ventirad_seulement_s_il_le_faut(self):
        c = lambda **infos: calcul("am4 au bout", **infos)
        self.assertNotIn("ven", self.zones(c(), cpu="Ryzen 7 9800X3D"))  # on ne connaît pas le sien
        self.assertIn("ven", self.zones(c(ventirad="origine"), cpu="Ryzen 7 9800X3D"))
        self.assertNotIn("ven", self.zones(c(ventirad="grand"), cpu="Ryzen 7 9800X3D"))
        self.assertNotIn("ven", self.zones(c(ventirad="origine"), cpu="Ryzen 5 7600"))
        livre = CATALOGUE.cpu["Ryzen 7 9800X3D"]._replace(livre=True)  # vendu avec le sien
        autre = Configurateur(CATALOGUE._replace(cpu=CATALOGUE.cpu | {livre.nom: livre}), *PCS["am4 au bout"][:2], {"ventirad": "origine"})
        self.assertNotIn("ven", self.zones(autre, cpu=livre.nom))

    def test_memoire(self):
        cles = lambda m: [o.cle for o in Configurateur(CATALOGUE, PCS["ryzen 3600"][0]._replace(memoire=m), []).memoires()]
        self.assertEqual(cles(UNE_DE_8), ["+8", "DDR4 16", "DDR4 32", "DDR4 64"])
        self.assertEqual(cles(DEUX_FOIS_8), ["+16", "DDR4 32", "DDR4 64"])
        self.assertEqual(cles(barrettes("DDR4", 8, 8)), ["DDR4 32", "DDR4 64"])  # plus d'emplacement libre
        self.assertEqual(cles(barrettes("DDR5", 0, 16, 0, 16)), ["DDR5 64"])  # quatre barrettes de DDR5 tournent bien moins vite
        self.assertEqual(cles(barrettes("DDR3", 4, 4, 0, 0)), [])
        self.assertEqual(cles(barrettes("DDR5", 16, 0, soudees=True)), [])
        deux = {o.cle: o for o in calcul("8 Go pleins").memoires()}
        self.assertEqual(deux["+8"].prix, round(CATALOGUE.pieces["memoire", "DDR4 16"].prix / 2))
        portable = calcul("portable").memoires()
        self.assertTrue(all("portable" in o.achats[0].nom or o.cle == "+8" for o in portable))

    def test_ce_qui_ne_compte_plus(self):
        """Une pièce déjà dans le PC, ou qui ne se vend plus, ne se paie pas et ne fait rien gagner."""
        c = calcul("am4 au bout")
        for choix in ({"cpu": "Ryzen 7 5800X3D"}, {"gpu": "GeForce RTX 4070|12"}, {"cpu": "Core i7-2600"}, {"gpu": "Une carte|8"}, {"gpu": "n'importe quoi"}, {"ssd": "NVMe 3"}):
            with self.subTest(choix):
                self.assertEqual((c.prix(choix), c.valable(choix), c.gain(choix)), (0, {}, 0))
        self.assertEqual(c.valable({"cpu": "Ryzen 7 9800X3D", "gpu": "Une carte|8"}), {"cpu": "Ryzen 7 9800X3D"})

    def test_une_seule_barrette(self):
        """En avoir deux aide le processeur, qu'on ajoute la deuxième ou qu'on reparte d'un kit neuf ; pas si la mémoire ne change pas."""
        x, _, _ = PCS["8 Go pleins"]
        jeu = Jeu("Roblox", 5, FIL, 60, 10, 97, 60)
        c = Configurateur(CATALOGUE, x, [jeu])
        images = lambda **choix: c.effet(jeu, choix).apres / 60
        self.assertAlmostEqual(images(ram="+8"), 1.1)
        self.assertAlmostEqual(images(ram="DDR5 32"), 1)  # elle ne va pas sur sa carte mère
        rapport = CATALOGUE.cpu["Ryzen 7 9800X3D"].puissance / x.cpu.puissance
        self.assertAlmostEqual(images(cpu="Ryzen 7 9800X3D"), 1.1 * rapport)
        self.assertAlmostEqual(images(cpu="Core i5-14400F"), CATALOGUE.cpu["Core i5-14400F"].puissance / x.cpu.puissance)


class TestListes(unittest.TestCase):
    def test_des_moins_cheres_aux_plus_cheres(self):
        for nom in PCS:
            c = calcul(nom)
            for liste in (c.cartes()[0], *(options for _, options in c.processeurs()), c.memoires()):
                with self.subTest(nom):
                    self.assertEqual([o.prix for o in liste], sorted(o.prix for o in liste))
                    self.assertEqual(len({o.cle for o in liste}), len(liste))

    def test_que_du_mieux(self):
        for nom in PCS:
            c = calcul(nom)
            cpu, gpu = c.pc.cpu.puissance if c.pc.cpu else 0, c.force(c.pc.gpu) or 0
            with self.subTest(nom):
                self.assertTrue(all(o.puissance > cpu for _, options in c.processeurs() for o in options))
                self.assertTrue(all(o.puissance > gpu for o in c.cartes()[0]))

    def test_la_meilleure_y_est_toujours(self):
        """Même si elle fait à peine mieux que la précédente."""
        self.assertEqual(calcul("am4 au bout").processeurs()[-1][1][-1].cle, "Ryzen 7 9850X3D")
        for nom in PCS:
            c = calcul(nom)
            if options := c.cartes()[0]:
                with self.subTest(nom):
                    meilleure = max(c.force(x) for x in CATALOGUE.gpu.values() if x.prix and c.convient(x) and c.entre(x))
                    self.assertEqual(max(o.puissance for o in options), meilleure)

    def test_cartes_intel(self):
        """Avec un vieux processeur, elles perdent trop d'images : elles ne se proposent pas."""
        arc = next(x for x in CATALOGUE.gpu.values() if x.nom == "Arc B580")
        self.assertEqual([calcul(nom).convient(arc) for nom in ("ddr3", "inconnu", "am4 au bout")], [False, False, True])
        self.assertFalse(any(o.cle.startswith("Arc") for o in calcul("ddr3").cartes()[0]))

    def test_changer_de_carte_mere_doit_mener_plus_loin(self):
        ici, *ailleurs = calcul("ryzen 3600").processeurs()
        self.assertIsNone(ici[0])
        self.assertIn("Ryzen 7 5800X3D", [o.cle for o in ici[1]])
        self.assertGreater(min(o.puissance for _, options in ailleurs for o in options), max(o.puissance for o in ici[1]))

    def test_portable(self):
        c = calcul("portable")
        self.assertEqual((c.processeurs(), c.cartes()), ([], ([], 0)))


class TestIdees(unittest.TestCase):
    def essais(self, c, mini, maxi):
        """Les combinaisons que ce budget permet. La mémoire n'y est que si elle change quelque chose."""
        trouves = []
        for x in c._essais():
            achats = c.achats(x)
            if "ram" in x:
                self.assertNotEqual(achats, c.achats({k: v for k, v in x.items() if k != "ram"}))
            prix = sum(a.prix for a in achats)
            if mini <= prix <= maxi:
                trouves.append(configurateur.Idee("", x, achats, prix, c.gain(x), False))
        return trouves

    def verifier(self, c):
        """Tout ce qui doit être vrai de n'importe quel PC."""
        idees, frein = c.idees(), c.frein()
        self.assertTrue(1 <= len(idees) <= 3)
        soulage = lambda i: c._points(c.effet(frein, i.choix)) >= 10
        if frein and len(idees) > 1 and any(soulage(i) and i.gain >= max(8, idees[0].gain + 5) for i in self.essais(c, idees[0].prix + 1, BUDGETS[1])):
            self.assertTrue(soulage(idees[1]))  # d'abord ce qui libère le jeu freiné
        self.assertEqual(sum(i.conseil for i in idees), 1)
        for i, budget in zip(idees, BUDGETS, strict=False):
            self.assertLessEqual(i.prix, budget)
            self.assertEqual(i.prix, sum(a.prix for a in i.achats))
            self.assertEqual(i.achats, c.achats(i.choix))
            self.assertEqual(c.valable(i.choix), i.choix)
            zones = [a.zone for a in i.achats]
            self.assertEqual(len(zones), len(set(zones)))
            cpu, gpu, neuve = c.cpu(i.choix), c.gpu(i.choix), None
            if c.pc.forme != TOUR:
                self.assertLessEqual(set(i.choix), {"ram", "ssd"})
            if cpu:
                neuve = c.carte_neuve(cpu)
                self.assertFalse(c.pc.mere.fermee)
                self.assertTrue(neuve or c.accepte(cpu) is not None)
                self.assertEqual("cm" in zones, bool(neuve))
                if neuve:
                    self.assertEqual(neuve[0], cpu.prise)
                    self.assertIn(("carte", " ".join(neuve)), CATALOGUE.pieces)
            for a in i.achats:
                if a.zone == "ram" and "barrette" not in a.nom:
                    self.assertIn(neuve[1] if neuve else c.pc.memoire.sorte, a.nom)
            if gpu:
                watts = c.infos.get("alimentation")
                neuve_alim = next((int(a.nom.split()[-2]) for a in i.achats if a.zone == "psu"), watts)
                self.assertGreaterEqual(neuve_alim or 9999, gpu.conseille)
                place = (c.infos.get("boitier") or [None, None])[1]
                self.assertTrue(not place or gpu.court <= place)
            if i.achats:
                self.assertGreater(i.gain, 0)
            self.assertGreaterEqual(c.go(i.choix), c.pc.memoire.go)
        for avant, apres in zip(idees, idees[1:], strict=False):
            self.assertGreater(apres.prix, avant.prix)
            self.assertGreater(apres.gain, avant.gain)
        return idees

    def test_pc_inventes(self):
        for nom in PCS:
            with self.subTest(nom):
                self.verifier(calcul(nom))

    def test_pc_tires_au_hasard(self):
        for graine in range(400):
            with self.subTest(graine=graine):
                self.verifier(Configurateur(CATALOGUE, *au_hasard(graine)))

    def test_plus_de_memoire_avec_une_carte_mere_neuve(self):
        essais = calcul("ryzen 3600")._essais()
        self.assertIn({"cpu": "Ryzen 7 9800X3D", "ram": "DDR5 32"}, essais)
        self.assertNotIn("ram", {cle for x in essais for cle in x if CATALOGUE.cpu.get(x.get("cpu"), CATALOGUE.cpu["Ryzen 5 3600"]).prise == "AM4"})

    def test_d_abord_ce_qui_freine(self):
        for nom, piece in (("am4 au bout", "cpu"), ("ryzen 3600", "cpu"), ("gtx 1060", "gpu"), ("sans carte", "gpu"), ("8 Go pleins", "ram")):
            with self.subTest(nom):
                premiere = next(i for i in calcul(nom).idees() if i.achats)
                self.assertIn(piece, {a.zone for a in premiere.achats})

    def test_rien_a_acheter(self):
        for nom in ("haut de gamme", "portable"):
            with self.subTest(nom):
                self.assertEqual([(i.prix, i.conseil) for i in calcul(nom).idees()], [(0, True)])

    def test_ne_conseille_pas_d_achat_sans_etre_sur(self):
        for nom in ("trop chaud", "images jamais vues", "sans jeu"):
            with self.subTest(nom):
                conseillee = next(i for i in calcul(nom).idees() if i.conseil)
                if nom != "sans jeu":
                    self.assertEqual(conseillee.prix, 0)

    def test_windows_sur_un_disque_dur(self):
        self.assertTrue(any(i.choix.get("ssd") for i in calcul("ddr3").idees()))
        self.assertFalse(any(i.choix.get("ssd") for i in calcul("ryzen 3600").idees()))

    def test_frein(self):
        self.assertEqual(calcul("am4 au bout").frein().nom, "ROB RUN")
        self.assertIsNone(calcul("portable").frein())
        x, _, _ = PCS["gtx 1060"]
        deja_a_fond = Jeu("Fortnite", 9, GPU, 61, 98, 60, 60)  # plus d'images que l'écran n'en montre
        self.assertIsNone(Configurateur(CATALOGUE, x, [deja_a_fond]).frein())
        self.assertEqual(Configurateur(CATALOGUE, x, [deja_a_fond, Jeu("B", 1, GPU, 40, 98, 60, 60)]).frein().nom, "B")


if __name__ == "__main__":
    unittest.main()
