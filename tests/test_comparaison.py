import struct
import tempfile
import time
import types
import unittest
from unittest import mock

import photo
from comparaison import MODE_D_EMPLOI, _dire, comparer
from diagnostic import lire_parties
from moteur import Journal, Surveillance
from performances import FIL, PLAFOND

AVANT = "priorite=0 memoire=3200 ecran=2560x1440@144"
APRES = "priorite=1 memoire=3200 ecran=2560x1440@144"


def partie(images, pire, reglages=APRES, duree=600, jeu="partie", limite=FIL):
    return {"jeu": jeu, "durée (s)": str(duree), "limite": limite, "images/s": str(images), "images/s au pire": str(pire), "réglages": reglages}


def serie(*valeurs, reglages=APRES, pire=50, limite=FIL):
    return [partie(v, pire, reglages, limite=limite) for v in valeurs]


class TestComparaison(unittest.TestCase):
    def test_vrai_gain(self):
        r = comparer(serie(88, 91, 90, reglages=AVANT) + serie(103, 105, 104), "partie")
        self.assertEqual((r.titre, r.etat, r.avant, r.apres), ("partie : +16 % d'images par seconde", "ok", (90, 50, 3), (104, 50, 3)))
        self.assertEqual(r.detail, "Depuis : priorité au jeu activée. ")

    def test_perte(self):
        r = comparer(serie(103, 105, 104) + serie(88, 91, 90, reglages=AVANT), "partie")
        self.assertEqual((r.titre, r.etat), ("partie : -14 % d'images par seconde", "alerte"))
        self.assertIn("priorité au jeu coupée", r.detail)

    def test_le_hasard_n_est_pas_un_gain(self):
        """+9 % en moyenne, mais les parties varient déjà d'autant entre elles."""
        r = comparer(serie(80, 100, 90, reglages=AVANT) + serie(88, 108, 98), "partie")
        self.assertIn("pas de vraie différence", r.titre)
        self.assertIn("pas de vraie différence", comparer(serie(90, 90, 90, reglages=AVANT) + serie(91, 91, 91), "partie").titre)

    def test_moins_de_saccades(self):
        r = comparer(serie(90, 91, 90, reglages=AVANT, pire=50) + serie(91, 90, 91, pire=64), "partie")
        self.assertEqual((r.titre, r.etat), ("partie : moins de saccades (+28 % au pire moment)", "ok"))

    def test_trop_tot(self):
        r = comparer(serie(90, 90, reglages=AVANT) + serie(120), "partie")
        self.assertIn("+33 % pour l'instant, trop tôt", r.titre)
        self.assertIn("1 partie avec les anciens réglages et 2 parties avec les nouveaux réglages", r.detail)

    def test_plusieurs_changements(self):
        r = comparer(serie(90, 91, 90, reglages=AVANT) + serie(120, 121, 120, reglages=APRES.replace("3200", "3600")), "partie")
        self.assertIn("priorité au jeu activée, mémoire : 3200 → 3600. Tout a changé en même temps", r.detail)

    def test_bloque_par_l_ecran(self):
        r = comparer(serie(143, 144, 143, reglages=AVANT) + serie(144, 144, 143), "partie")
        self.assertIn("déjà au maximum de ton écran", r.titre)

    def test_bloque_par_le_jeu(self):
        """Dead by Daylight s'arrête à 120 : aucun réglage ne peut y changer quelque chose."""
        r = comparer(serie(119, 118, 119, reglages=AVANT, limite=PLAFOND) + serie(119, 120, 119, limite=PLAFOND), "partie")
        self.assertEqual((r.titre, r.etat), ("partie : déjà à sa limite d'images", "ok"))
        self.assertIn("vers 119 images par seconde", r.detail)
        # Inutile alors de proposer d'en changer un.
        for n in (1, 3):
            self.assertIn("aucun réglage ne peut lui en donner plus", comparer(serie(119) + serie(*[119] * n, limite=PLAFOND), "partie").detail)
            self.assertIn("un réglage dans Optimisation et rejoue", comparer(serie(119, limite=PLAFOND) + serie(*[91] * n), "partie").detail)
        # La limite montée de 60 à 120, ou le jeu enfin assez rapide pour l'atteindre : de vrais gains.
        for avant, limite in (((60, 60, 59), PLAFOND), ((90, 91, 90), FIL)):
            r = comparer(serie(*avant, reglages=AVANT, limite=limite) + serie(120, 119, 120, limite=PLAFOND), "partie")
            self.assertIn("% d'images par seconde", r.titre)
        r = comparer(serie(117, 118, 117, reglages=AVANT) + serie(119, 119, 120, limite=PLAFOND), "partie")
        self.assertIn("pas de vraie différence", r.titre)

    def test_seulement_ce_qui_se_compare(self):
        sans = [partie(90, 50, ""), partie("", ""), partie(300, 200, duree=130), partie(300, 200, jeu="autre"), {"jeu": "partie", "durée (s)": "900"}]
        self.assertEqual(comparer(sans, "partie").detail, MODE_D_EMPLOI)
        r = comparer(sans + serie(90, 92), "partie")
        self.assertEqual((r.titre, r.avant, r.apres), ("partie : 2 parties avec les mêmes réglages", None, (91, 50, 2)))

    def test_valeur_illisible(self):
        """Le pilote n'a pas répondu une fois : ce n'est pas un changement."""
        r = comparer(serie(90, reglages=APRES + " bar=0") + serie(90) + serie(90, reglages=APRES + " bar=0"), "partie")
        self.assertEqual(r.apres.parties, 3)

    def test_on_ne_compare_qu_au_dernier_changement(self):
        vieux = serie(10, 10, 10, reglages=APRES.replace("3200", "2133"))
        self.assertEqual(comparer(vieux + serie(90, 91, 90, reglages=AVANT) + serie(103, 105, 104), "partie").avant.moyenne, 90)


class TestPhoto(unittest.TestCase):
    def test_vitesse_de_la_memoire(self):
        def barrette(vitesse):
            bloc = bytearray(40)
            bloc[0], bloc[1] = 17, 40
            struct.pack_into("<H", bloc, 32, vitesse)
            return bytes(bloc) + b"DIMM\0Corsair\0\0"

        autre = bytes([1, 6, 0, 0, 0, 0]) + b"\0\0"
        fin = bytes([127, 4, 0, 0]) + b"\0\0"
        self.assertEqual(photo.vitesse_memoire(autre + barrette(0) + barrette(3600) + barrette(3200) + fin), 3200)
        for abimee in (b"", autre + fin, barrette(3600)[:20], bytes(50), bytes([1, 3, 0]) + b"\0\0" + barrette(3600)):
            self.assertIsNone(photo.vitesse_memoire(abimee))

    def test_prendre(self):
        s = types.SimpleNamespace(priorites=types.SimpleNamespace(actif=True), energie=types.SimpleNamespace(choix="1"), journal=types.SimpleNamespace(reglages=lambda: {"wifi": "1", "jeu_image_Partie": '["images", "\\\\partie\\\\", {}, "C:\\\\r.ini"]'}))
        with mock.patch.multiple(photo, nvidia=dict, carte=lambda: {"planification": (False, False), "version": None}, ecran=lambda: "1920x1080@60", vitesse_memoire=lambda: None), mock.patch.object(photo.bascules, "bon", lambda _: True):
            debut = "priorite=1 energie=auto fenetre=1 modejeu=1 enregistrement=1 transparence=1 ecran=1920x1080@60"
            self.assertEqual([photo.prendre(s, x) for x in (r"D:\Partie\x.exe", r"D:\Autre\x.exe")], [f"{debut} image=images", f"{debut} image=origine"])

    def test_image_du_jeu(self):
        """Avant la 3.16, rien n'était noté : c'étaient les réglages du joueur."""
        r = comparer(serie(88, 91, 90) + serie(103, 105, 104, reglages=f"{APRES} image=equilibre+taille"), "partie")
        self.assertEqual((r.titre, r.detail), ("partie : +16 % d'images par seconde", "Depuis : image du jeu : Équilibré, taille de l'écran. "))
        self.assertEqual(comparer(serie(88) + serie(90, reglages=f"{APRES} image=origine"), "partie").apres.parties, 2)
        self.assertEqual(_dire("image", "images", "origine"), "image du jeu : tes réglages")

    def test_notee_avec_la_partie(self):
        with tempfile.TemporaryDirectory() as d:
            for prises, attendu in ((["a=1", "a=1"], "a=1"), (["a=1", "a=2"], "")):  # réglage changé en pleine partie
                s = types.SimpleNamespace(journal=Journal(d), sorties=mock.Mock(), photo=[5, prises[0], "x.exe"], _photographier=lambda p, prises=prises: p.__setitem__(1, prises[1]))
                Surveillance._finir_partie(s, {"début": "2026-12-23 10:00:00", **partie(90, 50), "réglages": ""})
                self.assertEqual(lire_parties(d)[-1]["réglages"], attendu)

    def test_une_seule_photo_par_partie(self):
        faites = []
        s = types.SimpleNamespace(photo=None, detailler=False, droits=None, services=types.SimpleNamespace(jeux=()), priorites=mock.Mock(), energie=mock.Mock(), sonde=mock.Mock(), _finir_partie=lambda _: None, _photographier=faites.append, _changer_le_son=lambda _: None)
        s.parties = types.SimpleNamespace(chemin=lambda numero: f"{numero}.exe", jeu_devant=lambda _: (4, "partie"), processus=4, partie=None, ajouter=lambda *_: None)
        m = types.SimpleNamespace(t=1, processeur=1, memoire=1, jeu=None, pc=None)
        for debut in (None, 10, 10, 99):
            s.parties.partie = debut and ["partie", 4, debut]
            Surveillance._mesurer_pc(s, m)
            time.sleep(0.02)
        self.assertEqual([(x[0], x[2]) for x in faites], [(10, "4.exe"), (99, "4.exe")])


class TestPuissance(unittest.TestCase):
    def test_phrases(self):
        self.assertEqual([_dire("energie", "0", x) for x in ("auto", "1", "0")], [f"pleine puissance en jeu {x}" for x in ("en Auto", "à chaque partie", "coupée")])


if __name__ == "__main__":
    unittest.main()
