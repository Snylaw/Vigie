import itertools
import json
import random
import tempfile
import unittest
from pathlib import Path

import egaliseur as e
from egaliseur import CASQUE, MICRO, Choix, Refus, Reglage


def essai(ecran, hasard, nom="Valo du soir"):
    r = Reglage(nom, tuple(hasard.randrange(-24, 25) / 2 for _ in e.BANDES))
    return r if ecran == CASQUE else r._replace(volume=hasard.randrange(e.MOINS, e.PLUS + 1), coupe=hasard.choice(e.COUPES))


class TestCode(unittest.TestCase):
    def test_relu_a_l_identique(self):
        """Même recopié à la main, en minuscules ou au milieu d'un message."""
        hasard = random.Random(7)
        for i in range(120):
            ecran, nom = (CASQUE, MICRO)[i % 2], "".join(hasard.choice("aé«»Z9😀ñ漢-") for _ in range(hasard.randrange(1, 9)))
            r = essai(ecran, hasard, e.propre(nom))
            code = e.coder(ecran, r)
            for recu in (code, code.lower(), code.replace("-", " "), f"Vigie : mets {code} et dis moi", code.replace("0", "O").replace("1", "l"), f"{code}\n{code}"):
                self.assertEqual(e.lire(recu), [(ecran, r)], recu)

    def test_abime(self):
        code = e.coder(CASQUE, e.preset(CASQUE, "Pas et tirs"))
        faux = [code[:i] for i in range(len(code))] + [code[:i] + code[i + 1 :] for i in range(6, len(code)) if code[i] != "-"]
        faux += [code[:i] + x + code[i + 1 :] for i in range(6, len(code)) if code[i] != "-" for x in e.LETTRES if x != code[i]]
        for recu in [*faux, "", "bonjour", "vigie est super", "VIGIE-" + "Z" * 90, "é" * 50, "1" * 3000]:
            with self.assertRaises(Refus, msg=recu) as refus:
                e.lire(recu)
            self.assertEqual(str(refus.exception), e.ABIME, recu)

    @staticmethod
    def fabriquer(bits):
        bits += "0" * (-len(bits) % 5)
        lettres = "".join(e.LETTRES[int(bits[i : i + 5], 2)] for i in range(0, len(bits), 5))
        return "VIGIE-" + lettres + e._controle(lettres)

    def test_casque_et_micro_ensemble(self):
        plat, nom = "011000" * 10, "00010" + "01100001" * 2
        deux = self.fabriquer("001" + "11" + plat + plat + f"{5 - e.MOINS:06b}10" + nom)
        self.assertEqual(e.lire(deux), [(CASQUE, Reglage("aa", e.PLAT)), (MICRO, Reglage("aa", e.PLAT, 5, 100))])

    def test_valeurs_impossibles(self):
        """Un code bien formé, mais qui demanderait un volume que Vigie ne propose pas."""
        plat, nom = "011000" * 10, "00000"
        for bits in ("001" + "10" + "111111" * 10 + nom, "001" + "01" + plat + "111111" + "00" + nom, "001" + "00" + nom):
            self.assertRaises(Refus, e.lire, self.fabriquer(bits))

    def test_d_une_vigie_plus_recente(self):
        with self.assertRaises(Refus) as refus:
            e.lire(self.fabriquer("010" + "10" + "0" * 60))
        self.assertEqual(str(refus.exception), e.PLUS_RECENT)

    def test_noms(self):
        for nom, attendu in (("  Valo\u200b du\tsoir ", "Valo dusoir"), ("é" * 30, "é" * 12), ("\u202e", e.SANS_NOM), ("", e.SANS_NOM)):
            self.assertEqual(e.lire(e.coder(CASQUE, Reglage(nom, e.PLAT)))[0][1].nom, attendu)


class TestCourbe(unittest.TestCase):
    def test_un_curseur(self):
        for f in e.BANDES:
            for gain in (-12, 3.5, 12):
                self.assertAlmostEqual(e.reponse([e.cloche(f, gain)], f), gain, places=6)
        self.assertAlmostEqual(e.reponse([e.passe_haut(80)], 80), -3.01, places=2)

    def test_rien_ne_sature(self):
        self.assertEqual((e.marge(e.filtres(e.PLAT)), e.filtres(e.PLAT)), (0, []))
        for r in e.presets(CASQUE):
            suite = e.filtres(r.gains, (3,) * 10)
            self.assertLess(max(e.reponse(suite, f) for f in range(20, 20000, 90)) - e.marge(suite), 0.05, r.nom)

    def test_presets(self):
        """Chacun a son nom, passe dans un code, et s'entend : aucun n'est le sosie d'un autre."""
        for ecran in (CASQUE, MICRO):
            tous = e.presets(ecran)
            self.assertEqual(len({r.nom for r in tous}), len(tous))
            for r in tous:
                self.assertEqual(e.lire(e.coder(ecran, r)), [(ecran, r)])
            for a, b in itertools.combinations(tous, 2):
                self.assertGreaterEqual(max(abs(x - y) for x, y in zip((*a.gains, a.volume), (*b.gains, b.volume))), 2, (a.nom, b.nom))

    def test_micro(self):
        self.assertEqual(len(e.filtres_micro(e.preset(MICRO, "Voix claire"))), 1 + 5)
        self.assertEqual(e.filtres_micro(Reglage("x", e.PLAT)), [])


class TestCasques(unittest.TestCase):
    connus = e.casques()

    def test_liste(self):
        self.assertGreater(len(self.connus), 700)
        for nom, gains in self.connus.items():
            self.assertTrue(nom.isprintable() and len(gains) == 10 and max(map(abs, gains)) <= 12, nom)

    def test_reconnaitre(self):
        """Sous le nom que lui donne Windows ; au moindre doute, demander."""
        for windows, attendu in (
            ("Logitech PRO X Wireless Gaming Headset", "Logitech G PRO X LIGHTSPEED"),
            ("Realtek(R) Audio", ""),
            ("USB Audio Device", ""),
            ("Logitech", ""),
            ("HyperX", ""),
            ("", ""),
        ):
            self.assertEqual(e.reconnaitre(windows, self.connus), attendu, windows)
        self.assertEqual(e.reconnaitre("PRO X", {}), "")

    def test_chercher(self):
        self.assertTrue(all("HyperX" in x for x in e.chercher("hyperx cl", self.connus)))
        self.assertEqual(len(e.chercher("a", self.connus)), 8)
        self.assertEqual((e.chercher("", self.connus), e.chercher("zzz", self.connus)), ([], []))


class TestChoix(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = Path(dossier.name)
        self.c = Choix(self.dossier)

    def relu(self):
        self.c.garder()
        return Choix(self.dossier)

    def test_au_debut(self):
        """Une voix n'est pas changée sans qu'on le demande."""
        self.assertEqual((self.c.jeu.nom, self.c.reste.nom, self.c.micro.nom), ("Pas et tirs", "Musique", "Naturel"))
        self.assertEqual((self.c.auto, self.c.corriger, self.c.modele, self.c.appareils), (True, True, None, {}))
        self.assertEqual(list(self.dossier.iterdir()), [])

    def test_garde(self):
        hasard, guid = random.Random(1), "{0f0f0f0f-1111-2222-3333-444444444444}"
        a, b = essai(CASQUE, hasard), essai(MICRO, hasard, "Ma voix")
        self.c.ajouter(CASQUE, a)
        self.c.ajouter(MICRO, b)
        self.c.jeu, self.c.micro, self.c.auto, self.c.corriger, self.c.modele, self.c.appareils = a, b, False, False, "", {CASQUE: guid}
        c = self.relu()
        self.assertEqual((c.jeu, c.reste, c.micro, c.miens), (a, self.c.reste, b, {CASQUE: [a], MICRO: [b]}))
        self.assertEqual((c.auto, c.corriger, c.modele, c.appareils), (False, False, "", {CASQUE: guid}))

    def test_fichier_abime(self):
        for contenu in ("", "{", "[1]", "null", '{"jeu": 4, "miens": {"a": 1}, "appareils": [2], "modele": 7}', '{"miens": [null, "VIGIE-RIEN"], "appareils": {"casque": "{x}\\nInclude: autre.txt"}}'):
            (self.dossier / e.FICHIER).write_text(contenu, "utf-8")
            c = Choix(self.dossier)
            self.assertEqual((c.jeu.nom, c.miens, c.appareils, c.modele, c.auto), ("Pas et tirs", {CASQUE: [], MICRO: []}, {}, None, True), contenu)

    def test_dernier_partage(self):
        self.assertIsNone(self.c.partage)
        for x in ([True, 0.4, 1, None], [False, 1.0, 0.0, "{0.0.0}.{x}"]):
            self.c.partage = x
            self.assertEqual(self.relu().partage, x)
        for x in ("", {}, [True, 1, 1], ["a", 0.4, 1], [1, 1, 1, None], [True, 1, 2, None], [True, True, 1, None], [True, "1", 1, None], [True, 1, 1, 5]):
            (self.dossier / e.FICHIER).write_text(json.dumps({"partage": x}), "utf-8")
            self.assertIsNone(Choix(self.dossier).partage, x)

    def test_preset_ameliore(self):
        """Celui de Vigie se relit tel qu'il est aujourd'hui, pas tel qu'il était quand on l'a choisi."""
        x = {"jeu": e.coder(CASQUE, Reglage("Basses", e.PLAT))}
        (self.dossier / e.FICHIER).write_text(json.dumps(x), "utf-8")
        self.assertEqual(Choix(self.dossier).jeu, e.preset(CASQUE, "Basses"))
        (self.dossier / e.FICHIER).write_text(json.dumps({"jeu": e.coder(CASQUE, Reglage("Pas à fond", e.PLAT))}), "utf-8")
        self.assertEqual(Choix(self.dossier).jeu, e.preset(CASQUE, "Bruits de pas"))  # renommé depuis

    def test_nom_pris_depuis(self):
        """Un réglage perso portait déjà le nom qu'un réglage de Vigie a pris : il se choisit encore. Un code d'avant ne fait pas de doublon."""
        neuf, sien = e.preset(CASQUE, "Bruits de pas"), Reglage("Bruits de pas", (1,) * 10)
        code = e.coder(CASQUE, sien)
        (self.dossier / e.FICHIER).write_text(json.dumps({"jeu": code, "miens": [code]}), "utf-8")
        c = Choix(self.dossier)
        self.assertEqual((c.jeu.nom, c.jeu.gains, c.miens[CASQUE]), ("Bruits de pas (à toi)", sien.gains, [c.jeu]))
        self.assertEqual(c.recevoir(CASQUE, neuf._replace(nom="Pas à fond")), neuf)
        self.assertEqual(len(c.miens[CASQUE]), 1)

    def test_en_jeu(self):
        self.assertEqual([self.c.du_casque(x).nom for x in (True, False)], ["Pas et tirs", "Musique"])
        self.c.auto = False
        self.assertEqual(self.c.du_casque(True).nom, "Musique")

    def test_recevoir_n_ecrase_rien(self):
        hasard = random.Random(3)
        un, deux, trois = (essai(CASQUE, hasard) for _ in range(3))
        self.assertEqual([self.c.recevoir(CASQUE, x).nom for x in (un, un, deux, trois)], ["Valo du soir", "Valo du soir", "Valo du soir (reçu)", "Valo du soir (reçu 2)"])
        self.assertEqual([x.gains for x in self.c.miens[CASQUE]], [un.gains, deux.gains, trois.gains])
        self.assertEqual(self.c.recevoir(CASQUE, un._replace(nom=e.A_MOI)).nom, "Mon réglage (reçu)")
        self.assertEqual(self.c.recevoir(CASQUE, un._replace(nom="Neutre")).nom, "Neutre (reçu)")
        neutre = e.preset(CASQUE, "Neutre")
        self.assertEqual((self.c.recevoir(CASQUE, neutre), len(self.c.miens[CASQUE])), (neutre, 5))
        long = self.c.recevoir(CASQUE, un._replace(nom="é" * 12)), self.c.recevoir(CASQUE, deux._replace(nom="é" * 12))
        self.assertTrue(all(len(x.nom.encode()) <= e.NOM_LONG for x in long))
        self.assertEqual([x.nom for x in self.relu().miens[CASQUE]], [x.nom for x in self.c.miens[CASQUE]])

    def test_remplacer_et_retirer(self):
        """Partout où il sert."""
        hasard = random.Random(5)
        un, deux = essai(CASQUE, hasard), essai(CASQUE, hasard)
        self.c.ajouter(CASQUE, un)
        self.c.jeu = self.c.reste = un
        self.c.ajouter(CASQUE, deux)
        self.assertEqual((self.c.jeu, self.c.reste, self.c.miens[CASQUE]), (deux, deux, [deux]))
        self.c.retirer(CASQUE, deux)
        self.assertEqual((self.c.jeu.nom, self.c.reste.nom, self.c.miens[CASQUE]), ("Pas et tirs", "Musique", []))

    def test_retirer_un_brouillon(self):
        """Celui des jeux n'est pas celui du reste du temps, même s'ils s'appellent tous les deux « Mon réglage »."""
        hasard = random.Random(6)
        self.c.jeu, self.c.reste = (essai(CASQUE, hasard, e.A_MOI) for _ in range(2))
        jeu = self.c.jeu
        self.c.retirer(CASQUE, self.c.reste)
        self.assertEqual((self.c.jeu, self.c.reste.nom), (jeu, "Musique"))
        self.c.reste = jeu
        self.c.retirer(CASQUE, jeu)
        self.assertEqual((self.c.jeu.nom, self.c.reste.nom), ("Pas et tirs", "Musique"))

    def test_correction(self):
        connus = {"Le mien": [1] * 10}
        self.assertEqual(self.c.correction(connus), e.PLAT)
        self.c.modele = "Le mien"
        self.assertEqual(self.c.correction(connus), [1] * 10)
        self.c.corriger = False
        self.assertEqual(self.c.correction(connus), e.PLAT)
        self.c.corriger, self.c.modele = True, "Disparu de la liste"
        self.assertEqual(self.c.correction(connus), e.PLAT)


if __name__ == "__main__":
    unittest.main()
