"""Ce que l'écran Composants dit et fait, sans fenêtre : des centaines de clics sur des PC inventés, et ce qui est gardé entre deux ouvertures."""

import json
import random
import re
import tempfile
import unittest
from pathlib import Path

import atelier
from atelier import FIXE, FREIN, INCONNU, NEUF, Atelier, Carte, Legende, Lien, Ligne, Pilules, Recherche
from composants import TOUR
from configurateur import Jeu
from performances import FIL, MEMOIRE
from test_configurateur import PCS, au_hasard
from test_pieces import CATALOGUE

RIEN = {"infos": {}, "configs": [], "choix": {}}
X3D = "Ryzen 7 9800X3D"


class Base(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def ouvrir(self, nom="am4 au bout", vue="", **garde):
        """Avec ce qui était gardé dans le dossier, ou avec `garde`."""
        pc, jeux, infos = PCS[nom] if isinstance(nom, str) else nom
        if garde:
            atelier.ecrire(self.dossier, RIEN | {"infos": infos} | garde)
        return Atelier(CATALOGUE, pc, jeux, atelier.lire(self.dossier), self.dossier, vue)

    def neuf(self, nom="am4 au bout", vue=""):
        return self.ouvrir(nom, vue, choix={})

    def ligne(self, a, nom):
        return next(b for b in a.volet().blocs if isinstance(b, Ligne) and b.nom.startswith(nom))


def textes(a):
    """Tout ce que l'écran montre, en une liste."""
    v = a.volet()
    dit = [*a.entete()[:2], v.titre, v.note, a.bilan()[1], *(x[0] for x in a.configs())]
    for cle, z in a.zones().items():
        dit += [z.titre] + ([nom for nom, _, _ in z.valeur] if cle == "ssd" else [z.valeur])
    for b in v.blocs:
        if isinstance(b, Carte):
            dit += [b.nom, b.detail, *b.textes, *(nom for nom, _, _ in b.lignes)]
        elif isinstance(b, Ligne):
            dit += [b.nom, b.detail]
        elif isinstance(b, Pilules):
            dit += [x[0] for x in b.choix]
        elif isinstance(b, (Legende, Lien)):
            dit.append(b.texte)
    return dit


def actions(a):
    """Tout ce qui se clique à l'écran."""
    trouvees = [("vue", cle) for cle in a.zones()] + [x[2] for x in a.configs()] + [("garder",), ("zero",)]
    for b in a.volet().blocs:
        if isinstance(b, Pilules):
            trouvees += [x[2] for x in b.choix]
        elif isinstance(b, Recherche):
            trouvees += [("chercher", x) for x in ("h510", "zzz", "")]
        elif isinstance(b, Carte):
            trouvees += [b.action, *(x[2] for x in b.lignes)]
        elif isinstance(b, Ligne):
            trouvees += [x for x in (b.action, b.boutique) if x]
        elif isinstance(b, Lien):
            trouvees.append(b.action)
    return trouvees + ([("retour",)] if a.volet().retour else [])


class TestMots(unittest.TestCase):
    def test_nombres(self):
        self.assertEqual(atelier.euros(1055), "1\u202f055\u00a0€")
        self.assertEqual([atelier.nombre(x) for x in (8, 2.5, 2.0, 0.5)], ["8", "2,5", "2", "0,5"])
        self.assertEqual([atelier.taille(x * 10**9) for x in (500, 512, 1000, 2000, 960)], ["500 Go", "512 Go", "1 To", "2 To", "1 To"])
        self.assertEqual([atelier.arrondi(*x) for x in ((149.5, 115), (118, 117), (52,))], [150, 120, 50])
        self.assertEqual(atelier.arrondi(117.4, 117), 117)
        self.assertEqual([atelier.fois(x) for x in (1.32, 1.95, 2.4, 7)], ["environ 30 % d'images en plus", "environ 2 fois plus d'images", "environ 2,5 fois plus d'images", "au moins 5 fois plus d'images"])

    def test_noms_courts(self):
        for nom, attendu in (("Ryzen 7 5800X3D", "5800X3D"), ("Ryzen 5 3600", "R5 3600"), ("Core i5-12400F", "i5-12400F"), ("Core Ultra 7 265K", "Ultra 265K"), ("FX-8350", "FX-8350")):
            self.assertEqual(atelier.court_cpu(nom), attendu)
        for nom, attendu in (("GeForce RTX 4070 SUPER", "RTX 4070 SUPER"), ("GeForce RTX 3050 Laptop GPU", "RTX 3050"), ("Radeon Graphics", "Radeon Graphics")):
            self.assertEqual(atelier.court_gpu(nom), attendu)


class TestGarde(Base):
    def test_fichier_abime(self):
        for x in ("", "{", "[]", "3", "null", '{"infos": 3, "configs": {}, "choix": []}', '{"infos": {"alimentation": 3, "ventirad": ["grand"], "boitier": "H510"}, "configs": [3, {}, {"nom": "Config 1", "prix": 3, "choix": {"tour": "x"}}], "choix": {"cpu": 4}}'):
            with self.subTest(x):
                (self.dossier / atelier.FICHIER).write_text(x, "utf-8")
                self.assertEqual(atelier.lire(self.dossier), RIEN)

    def test_garde_ce_qui_se_lit(self):
        x = {"infos": {"alimentation": 650, "ventirad": "grand", "boitier": ["NZXT H510", 381, None], "autre": 1}, "configs": [{"nom": "Config 1", "date": "2026-12-26", "choix": {"cpu": X3D}, "prix": 1055}, None], "choix": {"gpu": "a|8"}}
        atelier.ecrire(self.dossier, x)
        lu = atelier.lire(self.dossier)
        self.assertEqual(lu, {"infos": {k: x["infos"][k] for k in ("alimentation", "ventirad", "boitier")}, "configs": x["configs"][:1], "choix": x["choix"]})
        self.assertEqual([p.name for p in self.dossier.iterdir()], [atelier.FICHIER])

    def test_retrouve_tout_a_la_reouverture(self):
        a = self.neuf()
        for x in (("info", "alimentation", 750), ("boitier", "NZXT H510", 381, 165), ("choisir", "cpu", X3D), ("garder",), ("choisir", "ssd", "NVMe 2000")):
            a.agir(x)
        b = self.ouvrir()
        self.assertEqual((b.infos, b.choix, b.configs()), (a.infos, a.choix, a.configs()))
        self.assertEqual(b.choix, {"cpu": X3D, "ssd": "NVMe 2000"})
        self.assertEqual(b.zones()["psu"].valeur, "750 W")

    def test_disque_plein(self):
        a = self.neuf()
        a.dossier = self.dossier / "absent"
        a.agir(("choisir", "cpu", X3D))
        self.assertEqual(a.choix, {"cpu": X3D})

    def test_piece_achetee_ou_retiree_de_la_vente(self):
        a = self.ouvrir(choix={"cpu": "Ryzen 7 5800X3D", "gpu": "Une carte|12", "ram": "DDR5 32"})
        self.assertEqual(a.choix, {})
        config = {"nom": "Config 1", "choix": {"cpu": X3D, "gpu": "Une carte|12"}, "prix": 3000}
        a = self.ouvrir(choix={}, configs=[config])
        self.assertIn("de pièces encore à trouver", a.configs()[0][0])
        a.agir(("reprendre", 0))
        self.assertTrue(a.enregistree())
        self.assertGreater(a.bilan()[0], 900)
        a.agir(("garder",))  # et elle se retire comme les autres
        self.assertEqual(a.configs(), [])


class TestConfigs(Base):
    def test_enregistrer_puis_retirer(self):
        a = self.neuf()
        a.agir(("garder",))
        self.assertEqual(a.configs(), [])  # rien n'est choisi
        a.agir(("choisir", "cpu", X3D))
        self.assertFalse(a.enregistree())
        a.agir(("garder",))
        prix = a.bilan()[0]
        self.assertEqual(a.configs(), [(f"Configuration 1, {atelier.euros(prix)}", True, ("reprendre", 0))])
        a.agir(("choisir", "gpu", a.calcul.cartes()[0][0].cle))
        a.agir(("garder",))
        self.assertEqual([x[1] for x in a.configs()], [False, True])
        a.agir(("reprendre", 0))
        self.assertEqual((a.choix, a.enregistree()), ({"cpu": X3D}, True))
        a.agir(("garder",))
        self.assertEqual([x[0].split(",")[0] for x in a.configs()], ["Configuration 2"])
        a.agir(("garder",))
        self.assertEqual([x[0].split(",")[0] for x in a.configs()], ["Configuration 2", "Configuration 1"])  # un numéro libre, jamais deux fois le même

    def test_le_prix_a_change(self):
        prix = self.neuf().calcul.prix({"cpu": X3D})
        for avant, suite in ((prix + 12, " (12\u00a0€ de moins)"), (prix - 1200, " (1\u202f200\u00a0€ de plus)"), (prix - 4, "")):
            a = self.ouvrir(choix={}, configs=[{"nom": "Config 1", "choix": {"cpu": X3D}, "prix": avant}])
            self.assertEqual(a.configs()[0][0], f"Config 1, {atelier.euros(prix)}{suite}")


class TestChoix(Base):
    def test_une_piece_puis_la_sienne(self):
        a = self.neuf(vue="cpu")
        self.assertTrue(self.ligne(a, "Ryzen 7 5800X3D").choisie)
        a.agir(self.ligne(a, X3D).action)
        self.assertEqual((self.ligne(a, "Ryzen 7 5800X3D").choisie, self.ligne(a, X3D).choisie), (False, True))
        z = a.zones()
        self.assertEqual((z["cpu"].valeur, z["cpu"].etat, z["cm"].valeur, z["cm"].etat, z["ram"].etat), ("9800X3D", NEUF, "B850", NEUF, NEUF))
        self.assertEqual(a.bilan()[0], a.calcul.prix(a.choix))
        a.agir(self.ligne(a, "Ryzen 7 5800X3D").action)
        self.assertEqual((a.choix, a.bilan()[0], a.zones()["cpu"].etat), ({}, 0, FREIN))

    def test_la_memoire_suit_la_carte_mere(self):
        a = self.neuf("ryzen 3600")
        a.agir(("choisir", "ram", "+16"))
        a.agir(("choisir", "cpu", X3D))
        self.assertEqual(a.choix, {"cpu": X3D})  # sa DDR4 n'irait pas dessus
        a.agir(("choisir", "ram", "DDR5 32"))
        self.assertEqual(a.calcul.go(a.choix), 32)
        a.agir(("choisir", "ram", "DDR5 16"))
        self.assertEqual(a.choix, {"cpu": X3D})  # celle qui vient de toute façon avec
        a.agir(("choisir", "ram", "DDR5 32"))
        a.agir(("choisir", "cpu", None))
        self.assertEqual(a.choix, {})

    def test_barrettes_du_plan(self):
        pc, jeux, infos = PCS["8 Go pleins"]
        for places, cle, attendu in (([8, 0, 0, 0], "+8", [True, True, False, False]), ([0, 8, 0, 0], "+8", [True, True, False, False]), ([8, 0, 8, 0], "+16", [True] * 4), ([8, 0], "+8", [True, True]), ([0, 8, 0, 8], "DDR4 32", [False, True, False, True])):
            with self.subTest(places):
                a = self.neuf((pc._replace(memoire=pc.memoire._replace(places=places, go=sum(places))), jeux, infos))
                self.assertEqual(a.places(), [bool(x) for x in places])
                a.agir(("choisir", "ram", cle))
                self.assertEqual(a.places(), attendu)

    def test_une_idee(self):
        a = self.neuf()
        carte = a.volet().blocs[1]
        self.assertEqual((carte.choisie, carte.lignes), (False, []))
        a.agir(carte.action)
        carte = a.volet().blocs[1]
        self.assertTrue(carte.choisie)
        self.assertEqual([x[0] for x in carte.lignes], [x.nom for x in a.idees[1].achats])
        self.assertEqual(a.bilan()[0], carte.prix)
        a.agir(carte.action)
        self.assertTrue(a.volet().blocs[1].choisie)  # un deuxième clic ne l'enlève pas
        a.agir(("zero",))
        self.assertTrue(a.volet().blocs[0].choisie)

    def test_ce_que_l_utilisateur_indique_change_les_idees(self):
        a = self.neuf("gtx 1060")
        avant = a.idees
        self.assertIn("À vérifier avant d'acheter : ton alimentation", " ".join(textes(a)))
        a.agir(("info", "alimentation", 450))
        self.assertIsNot(a.idees, avant)
        self.assertTrue(any(x.zone == "psu" for i in a.idees for x in i.achats))
        self.assertNotIn("ton alimentation (", " ".join(textes(a)))
        a.agir(("info", "alimentation", 450))  # un deuxième clic l'oublie
        self.assertEqual((a.infos, a.zones()["psu"].etat), ({}, INCONNU))

    def test_boitier(self):
        a = self.neuf("gtx 1060", vue="boi")
        a.agir(("chercher", "h510"))
        trouve = self.ligne(a, "NZXT H510")
        a.agir(trouve.action)
        self.assertEqual((a.zones()["boi"].valeur, a.cherche, a.zones()["boi"].etat), ("NZXT H510", "", ""))
        self.assertTrue(self.ligne(a, "NZXT H510").choisie)
        a.agir(("chercher", "rien de tel"))
        self.assertIn("n'en connaît pas", a.volet().blocs[1].texte)
        a.agir(("chercher", ""))
        a.agir(a.volet().blocs[-1].action)
        self.assertNotIn("boitier", a.infos)

    def test_volets(self):
        a = self.neuf()
        a.agir(("vue", "gpu"))
        self.assertTrue(a.volet().retour)
        a.agir(("vue", "gpu"))
        self.assertEqual(a.vue, "")
        a.agir(("vue", "psu"))
        a.agir(("retour",))
        self.assertFalse(a.volet().retour)

    def test_voir_les_autres_cartes(self):
        a = self.neuf("gtx 1060", vue="gpu")
        lien = next(b for b in a.volet().blocs if isinstance(b, Lien) and b.action == ("tout",))
        avant = sum(isinstance(b, Ligne) for b in a.volet().blocs)
        a.agir(lien.action)
        apres = sum(isinstance(b, Ligne) for b in a.volet().blocs)
        self.assertEqual(lien.texte, f"Voir les {apres - avant} autres")
        self.assertEqual(apres, 1 + len(a.calcul.cartes()[0]))

    def test_liens(self):
        a = self.neuf()
        self.assertEqual(a.agir(("boutique", "Ryzen 7 9800X3D")), "https://www.idealo.fr/prechcat.html?q=Ryzen+7+9800X3D")
        self.assertEqual(a.agir(("source",)), atelier.SOURCE)
        self.assertIsNone(a.agir(("vue", "cpu")))

    def test_mots_pour_la_boutique(self):
        """Ce qu'elle comprend, et jamais une barrette qui n'irait pas."""
        def prix(nom, *actions, vue="ram"):
            a = self.neuf(PCS[nom])
            for x in actions:
                a.agir(x)
            a.vue = vue
            return [b.boutique[1] for b in a.volet().blocs if getattr(b, "boutique", None)] + [x[2][1] for b in a.volet().blocs for x in getattr(b, "lignes", ())]

        self.assertEqual(prix("8 Go pleins", ("choisir", "ram", "DDR4 16")), ["DDR4 3200 16 Go"])
        self.assertEqual(prix("ryzen 3600", ("choisir", "ram", "+16")), ["DDR4 8 Go"])  # deux de plus, comme les siennes
        self.assertEqual(prix("portable", ("choisir", "ram", "+8")), ["DDR5 8 Go SODIMM"])
        self.assertEqual(prix("portable", ("choisir", "ram", "DDR5 32 portable")), ["DDR5 5600 32 Go SODIMM"])
        self.assertEqual(prix("am4 au bout", ("choisir", "cpu", "Ryzen 7 9800X3D")), ["DDR5 6000 32 Go"])
        self.assertEqual(prix("am4 au bout", ("idee", 1), vue=""), ["Ryzen 7 9800X3D", "Carte mère B850", "DDR5 6000 32 Go"])


class TestTextes(Base):
    def test_mon_pc(self):
        a = self.neuf()
        self.assertEqual(a.entete(), ("Ton processeur freine ROB RUN", "D'après tes 11 h de jeu. Il n'y a pas mieux pour ta carte mère. Dead by Daylight est déjà au maximum.", "alerte"))
        self.assertEqual(a.volet().titre, "3 idées pour tes jeux")
        z = a.zones()
        self.assertEqual([z[k].valeur for k in ("cpu", "gpu", "ram", "cm", "psu", "boi", "ven")], ["5800X3D", "RTX 4070", "32 Go", "B550", "À préciser", "À préciser", "Ventirad ?"])
        self.assertEqual((z["cpu"].etat, z["gpu"].etat, z["gpu"].part, z["ram"].part), (FREIN, "", 41, 69))
        self.assertEqual(a.places(), [False, True, False, True])

    def test_portable(self):
        a = self.neuf("portable")
        self.assertEqual(list(a.zones()), ["cpu", "gpu", "ram", "ssd"])
        self.assertEqual((a.zones()["cpu"].etat, a.zones()["ram"].etat), (FIXE, ""))
        self.assertIn("seuls la mémoire et le disque se changent", " ".join(textes(a)))
        pc, jeux, infos = PCS["portable"]
        soude = self.neuf((pc._replace(memoire=pc.memoire._replace(soudees=True, petites=False, places=[8])), jeux, infos))
        self.assertIn("seul le disque se change", " ".join(textes(soude)))

    def test_memoire_qui_se_remplit(self):
        a = self.neuf("8 Go pleins")
        self.assertIn("manque de mémoire", a.entete()[0])
        a.agir(("choisir", "ram", "+8"))
        self.assertIn("Fortnite ne saccadera plus quand la mémoire se remplit", a.bilan()[1])
        self.assertEqual(a.places(), [True, True, False, False])
        a.agir(("choisir", "cpu", X3D))  # sa carte mère apporte la mémoire
        self.assertIn("Fortnite ne saccadera plus", a.bilan()[1])

    def test_de_marque(self):
        dit = " ".join(textes(self.neuf("de marque")))
        self.assertIn("Les PC HP ont souvent une carte mère et une alimentation à eux", dit)

    def test_licence_et_date_des_prix(self):
        dit = textes(self.neuf())
        self.assertTrue(any("BuildCores OpenDB, licence CC BY-NC-SA 4.0" in x for x in dit))
        jour, mois = CATALOGUE.releve.split("-")[2], CATALOGUE.releve.split("-")[1]
        self.assertTrue(any(x.startswith(f"Prix approximatifs du {jour}/{mois}") for x in dit))


class TestTousLesClics(Base):
    """Des clics au hasard, sur tout ce qui se clique : jamais d'erreur, de texte bizarre ni de total faux."""

    BIZARRE = re.compile(r"None|nan|inf\b|\{|\}|\[|\]|  | \.|\.\.| ,|\bà [Ll]a une\b|_", re.I)

    def verifier(self, a):
        for x in textes(a):
            if not isinstance(x, str) or self.BIZARRE.search(x):
                self.fail(f"« {x} » : {a.pc.cpu_nom}, vue {a.vue!r}, choix {a.choix}")
        titre, phrase, etat = a.entete()
        self.assertTrue(titre and phrase.endswith(".") and etat in ("", "alerte"))
        self.assertLess(len(phrase), 165)
        self.assertEqual(a.bilan()[0], sum(x.prix for x in a.calcul.achats(a.choix)))
        self.assertTrue(a.bilan()[1].endswith("."))
        self.assertEqual({z for z, x in a.zones().items() if x.etat == NEUF}, {x.zone for x in a.calcul.achats(a.choix)})
        for b in a.volet().blocs:
            if isinstance(b, Ligne) and b.prix is not None:
                self.assertGreaterEqual(b.prix, 0)
            if isinstance(b, Carte) and b.barre:
                self.assertTrue(0 < b.barre[0] <= 1 and 0 < b.barre[1] <= 1.001, b.barre)
        self.assertLessEqual(len(a.places()), 4)
        for x in a.zones().values():
            self.assertTrue(x.part is None or 0 <= x.part <= 100)

    def se_promener(self, pc, graine, clics):
        r, a = random.Random(graine), self.neuf(pc)
        self.verifier(a)
        for _ in range(clics):
            action = r.choice(actions(a))
            adresse = a.agir(action)
            self.assertEqual(adresse is not None, action[0] in ("boutique", "source"))
            if adresse:
                self.assertRegex(adresse, r"^https://(www\.idealo\.fr/prechcat\.html\?q=[\w%.+-]+|github\.com/buildcores/buildcores-open-db)$")
            self.verifier(a)
        garde = atelier.lire(self.dossier)
        self.assertEqual((garde["choix"], garde["infos"], garde["configs"]), (a.choix, a.infos, a.garde["configs"]))
        (self.dossier / atelier.FICHIER).unlink(missing_ok=True)

    def test_pc_inventes(self):
        for n, nom in enumerate(PCS):
            with self.subTest(nom):
                self.se_promener(nom, n, 40)

    def test_pc_tires_au_hasard(self):
        for graine in range(120):
            with self.subTest(graine=graine):
                self.se_promener(au_hasard(graine), graine, 12)

    def test_chaque_volet_de_chaque_pc(self):
        for nom in PCS:
            a = self.neuf(nom)
            for vue in ("", *a.zones()):
                with self.subTest(nom, vue=vue):
                    a.vue = vue
                    self.verifier(a)
                    if a.pc.forme == TOUR and vue in ("cpu", "gpu", "ram", "ssd"):
                        self.assertEqual(sum(b.choisie is True for b in a.volet().blocs if isinstance(b, Ligne)), 1)

    def test_ecrit_du_json_ordinaire(self):
        a = self.neuf()
        a.agir(("choisir", "cpu", X3D))
        self.assertEqual(json.loads((self.dossier / atelier.FICHIER).read_text("utf-8")), {"infos": {}, "configs": [], "choix": {"cpu": X3D}})

    def test_une_seule_barrette_et_memoire_neuve(self):
        pc, _, infos = PCS["8 Go pleins"]
        a = self.neuf((pc, [Jeu("Roblox", 5, FIL, 60, 40, 97, 60), Jeu("Fortnite", 1, MEMOIRE, 50, 50, 50, 97)], infos))
        self.verifier(a)


if __name__ == "__main__":
    unittest.main()
