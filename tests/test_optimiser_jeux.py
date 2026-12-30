import json
import re
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import optimiser_jeux as o
import photo
from jeu import Ecran
from moteur import Journal
from optimiser_jeux import EQUILIBRE, IMAGES
from performances import FIL, GPU, PLAFOND
from reglages_jeux import Jeu
from test_oublis import vieillir

QHD = Ecran(True, 2560, 1440, 144, 144)
UNREAL = "[ScalabilityGroups]\r\nsg.ResolutionQuality=100\r\nsg.ShadowQuality=3\r\nsg.EffectsQuality=1\r\nsg.TextureQuality=3\r\nsg.ViewDistanceQuality=3\r\n\r\n[/Script/Moteur.Reglages]\r\nbUseVSync=True\r\nResolutionSizeX=3840\r\nResolutionSizeY=2160\r\nLastUserConfirmedResolutionSizeX=0\r\nFrameRateLimit=60.000000\r\nChemin=C:\\Users\\Zoé\r\n"
APEX = '"VideoConfig"\r\n{\r\n\t"setting.volumetric_lighting"\t\t"1"\r\n\t"setting.ssao_quality"\t\t"3"\r\n\t"setting.csm_coverage"\t\t"2"\r\n\t"setting.defaultres"\t\t"3840"\r\n\t"setting.defaultresheight"\t\t"2160"\r\n}\r\n'
MINECRAFT = 'renderDistance:20\nsimulationDistance:12\ngraphicsMode:2\nentityShadows:true\nmaxFps:60\nenableVsync:true\nlastServer:renderDistance:20\n'
GTA = '<Settings>\n  <graphics>\n    <ShadowQuality value="3" />\n    <GrassQuality value="3" />\n    <UltraShadows_Enabled value="true" />\n    <LodScale value="1.000000" />\n  </graphics>\n  <video>\n    <VSync value="1" />\n  </video>\n</Settings>\n'
ROBRUN = '{"setting_quality":"high","additional_cast_lights_setting":true,"hbao_setting":true,"lod_bias_setting":2,"vsync_setting":true,"controls":{"tir":"souris"}}'
DEADLOCK = '"setting.r_citadel_shadow_quality"\t\t"2"\n"setting.r_depth_of_field"\t\t"true"\n"setting.r_arealights"\t\t"true"\n'
ROBLOX = '<int name="FramerateCap">60</int>\n<int name="GraphicsQualityLevel">21</int>'


class Base(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.d = Path(dossier.name)
        self.journal = Journal(str(self.d / "journaux"))
        self.jeux, self.ouverts = [], [r"C:\Windows\explorer.exe"]
        essais = mock.patch.object(o.reglages_jeux, "lire", lambda: (self.jeux, [])), mock.patch.object(o, "ecrans", lambda: [QHD])
        for essai in (*essais, mock.patch("priorites._numeros", lambda: range(len(self.ouverts))), mock.patch.object(o, "chemin_de", lambda i: self.ouverts[i])):
            essai.start()
            self.addCleanup(essai.stop)

    def jeu(self, nom, genre, texte, codage="utf-8", **reste):
        fichier = self.d / f"{nom}.cfg"
        fichier.write_bytes(texte.encode(codage) if isinstance(texte, str) else texte)
        self.jeux.append(Jeu(nom, genre=genre, fichier=str(fichier), ou=f"d:\\jeux\\{nom.lower()}\\", **reste))
        return fichier

    def valeurs(self, nom, *reglages):
        f = o.Fichier(next(j for j in self.jeux if j.nom == nom))
        return [f.lire(x) for x in reglages]


class TestRegler(Base):
    def test_un_niveau_puis_l_autre_puis_retour(self):
        fichier = self.jeu("Partie", "unreal", UNREAL)
        lire = lambda: self.valeurs("Partie", "sg.ShadowQuality", "sg.EffectsQuality", "sg.TextureQuality", "sg.ViewDistanceQuality", "sg.ResolutionQuality")
        self.assertTrue(o.regler("Partie", EQUILIBRE, self.journal)[0])
        self.assertEqual(lire(), ["2", "1", "3", "3", "100"])  # les effets étaient déjà plus bas : ils ne remontent pas
        self.assertTrue(o.regler("Partie", IMAGES, self.journal)[0])
        self.assertEqual(lire(), ["1", "1", "3", "2", "100"])
        self.assertTrue(o.regler("Partie", EQUILIBRE, self.journal)[0])
        self.assertEqual(lire(), ["2", "1", "3", "3", "100"])
        self.assertEqual(o.regler("Partie", "", self.journal), (True, "Tes réglages sont revenus."))
        self.assertEqual((fichier.read_bytes(), self.journal.reglages()), (UNREAL.encode(), {}))

    def test_chaque_forme(self):
        attendus = {
            ("apex", APEX): ({"volumetric_lighting": "0", "ssao_quality": "1", "csm_coverage": "2"}, {"volumetric_lighting": "0", "ssao_quality": "0", "csm_coverage": "1"}),
            ("minecraft", MINECRAFT): ({"renderDistance": "12", "simulationDistance": "8", "graphicsMode": "1", "entityShadows": "true"}, {"renderDistance": "8", "simulationDistance": "5", "graphicsMode": "0", "entityShadows": "false"}),
            ("gta", GTA): ({"ShadowQuality": "2", "GrassQuality": "1", "UltraShadows_Enabled": "false", "LodScale": "1.000000"}, {"ShadowQuality": "1", "GrassQuality": "0", "UltraShadows_Enabled": "false", "LodScale": "1.000000"}),
            ("robrun", ROBRUN): ({"setting_quality": '"custom"', "additional_cast_lights_setting": "false", "hbao_setting": "true", "lod_bias_setting": "2"}, {"setting_quality": '"custom"', "additional_cast_lights_setting": "false", "hbao_setting": "false", "lod_bias_setting": "1"}),
            ("deadlock", DEADLOCK): ({"r_citadel_shadow_quality": "1", "r_depth_of_field": "false", "r_arealights": "true"}, {"r_citadel_shadow_quality": "0", "r_depth_of_field": "false", "r_arealights": "false"}),
        }  # fmt: skip
        for (genre, texte), niveaux in attendus.items():
            fichier = self.jeu(genre, genre, texte)
            for niveau, voulu in zip((EQUILIBRE, IMAGES), niveaux):
                self.assertTrue(o.regler(genre, niveau, self.journal)[0])
                self.assertEqual(dict(zip(voulu, self.valeurs(genre, *voulu))), voulu, genre)
                self.assertEqual(len(fichier.read_text("utf-8").splitlines()), len(texte.splitlines()))
            if genre == "robrun":
                json.loads(fichier.read_text("utf-8"))
            if genre == "minecraft":
                self.assertIn("lastServer:renderDistance:20", fichier.read_text("utf-8"))
            o.regler(genre, "", self.journal)
            self.assertEqual(fichier.read_bytes(), texte.encode(), genre)

    def test_octet_pres(self):
        """Accents écrits à l'ancienne, UTF-16, marque de début : tout ce que Vigie ne connaît pas doit rester tel quel."""
        for nom, octets in {"ancien": UNREAL.encode("cp1252"), "large": b"\xff\xfe" + UNREAL.encode("utf-16-le"), "marque": b"\xef\xbb\xbf" + UNREAL.encode(), "casse": UNREAL.encode() + b"\x81\xff\x00"}.items():
            fichier = self.jeu(nom, "unreal", octets)
            self.assertTrue(o.regler(nom, EQUILIBRE, self.journal)[0], nom)
            self.assertEqual((self.valeurs(nom, "sg.ShadowQuality"), len(fichier.read_bytes())), (["2"], len(octets)), nom)
            o.regler(nom, "", self.journal)
            self.assertEqual(fichier.read_bytes(), octets, nom)

    def test_le_joueur_garde_la_main(self):
        """Ce qu'il change après Vigie n'est jamais remis en arrière."""
        fichier = self.jeu("Partie", "unreal", UNREAL)
        o.regler("Partie", IMAGES, self.journal)
        fichier.write_text(fichier.read_text("utf-8").replace("sg.ShadowQuality=1", "sg.ShadowQuality=0"), "utf-8", newline="")
        o.regler("Partie", "", self.journal)
        self.assertEqual(self.valeurs("Partie", "sg.ShadowQuality", "sg.ViewDistanceQuality"), ["0", "3"])

    def test_refus(self):
        fichier = self.jeu("Partie", "unreal", UNREAL)
        self.ouverts.append(r"D:\Jeux\Partie\Binaries\Win64\partie.exe")
        reussi, phrase = o.regler("Partie", EQUILIBRE, self.journal)
        self.assertEqual((reussi, phrase[:27]), (False, "Ferme d'abord Partie, puis "))
        self.ouverts.pop()
        fichier.chmod(stat.S_IREAD)
        self.assertIn("lecture seule", o.regler("Partie", EQUILIBRE, self.journal)[1])
        fichier.chmod(stat.S_IWRITE)
        with mock.patch.object(o.os, "replace", side_effect=PermissionError):
            self.assertIn("Rien n'a changé", o.regler("Partie", EQUILIBRE, self.journal)[1])
        self.assertEqual((fichier.read_bytes(), self.journal.reglages(), list(self.d.glob("*.vigie"))), (UNREAL.encode(), {}, []))
        self.assertIn("Vigie n'a pas pu", o.regler("Inconnu", EQUILIBRE, self.journal)[1])

    def test_copie_de_secours(self):
        """Une seule, celle d'avant Vigie, même en passant d'un niveau à l'autre."""
        self.jeu("Partie", "unreal", UNREAL)
        for niveau in (EQUILIBRE, IMAGES, EQUILIBRE):
            o.regler("Partie", niveau, self.journal)
        (copie,) = (self.d / "journaux/sauvegardes").iterdir()
        self.assertEqual(copie.read_bytes(), UNREAL.encode())
        self.assertRegex(copie.name, r"^Partie \d{4}-\d\d-\d\d \d{6} Partie\.cfg$")

    def test_plusieurs_jeux(self):
        for nom in ("A", "B", "C"):
            self.jeu(nom, "unreal", UNREAL)
        self.ouverts.append(r"d:\jeux\b\b.exe")
        self.assertEqual(o.adapter("limite", ["A", "B", "C"], self.journal), (False, "Ferme d'abord B, puis réessaie : un jeu remet ses réglages en se fermant."))
        self.assertEqual([self.valeurs(x, "FrameRateLimit")[0] == "60.000000" for x in "ABC"], [False, True, False])

    def test_nom_piege(self):
        """Le journal range un réglage par ligne, coupé au premier point-virgule."""
        self.jeux.clear()
        self.jeu("Partie", "unreal", UNREAL)
        self.jeux[0] = self.jeux[0]._replace(nom="Mon;jeu")
        o.regler("Mon;jeu", EQUILIBRE, self.journal)
        self.assertEqual(list(self.journal.reglages()), ["jeu_image_Mon jeu"])
        o.regler("Mon;jeu", "", self.journal)
        self.assertEqual(self.journal.reglages(), {})

    def test_le_jeu_change_de_nom(self):
        """D'abord trouvé par ses seuls réglages, puis par son programme : « Mes réglages » remet toujours tout."""
        for ancien in (False, True):  # noté par une Vigie d'avant : sans le fichier, mais au même endroit
            self.jeux.clear()
            fichier = self.jeu("Star Wars Jedi", "unreal", UNREAL)
            self.jeu("Autre", "unreal", UNREAL)
            self.assertTrue(o.regler("Star Wars Jedi", IMAGES, self.journal)[0])
            self.jeux[0] = self.jeux[0]._replace(nom="Jedi Survivor")
            if ancien:
                ((cle, note),) = self.journal.reglages().items()
                self.journal.regler(cle, json.dumps(json.loads(note)[:3]))
            else:
                self.jeux[0] = self.jeux[0]._replace(ou="e:\\ailleurs\\")
            vus = o.lignes(self.jeux, [], [], [], self.journal, [QHD]).lignes
            self.assertEqual({x.titre: [nom for nom, _, pris in x.choix if pris] for x in vus}, {"Jedi Survivor": ["Fluidité max"], "Autre": ["Mes réglages"]})
            self.assertTrue(o.regler("Jedi Survivor", "", self.journal)[0])
            self.assertEqual((fichier.read_bytes(), self.journal.reglages()), (UNREAL.encode(), {}))


class TestEcran(Base):
    def test_taille_limite_et_synchronisation(self):
        fichier = self.jeu("Partie", "unreal", UNREAL)
        self.jeu("Apex", "apex", APEX)
        self.assertTrue(o.adapter("taille", ["Partie", "Apex"], self.journal)[0])
        self.assertEqual(self.valeurs("Partie", "ResolutionSizeX", "ResolutionSizeY", "LastUserConfirmedResolutionSizeX"), ["2560", "1440", "0"])
        self.assertEqual(self.valeurs("Apex", "defaultres", "defaultresheight"), ["2560", "1440"])
        for quoi in ("limite", "vsync"):
            self.assertTrue(o.adapter(quoi, ["Partie"], self.journal)[0])
        self.assertEqual(self.valeurs("Partie", "FrameRateLimit", "bUseVSync"), ["144.000000", "False"])
        self.assertEqual(o.adaptes(self.jeux, self.journal)[:2], [("Partie", "taille"), ("Partie", "limite")])
        # Chacun se défait sans toucher aux autres, ni au niveau d'image.
        o.regler("Partie", EQUILIBRE, self.journal)
        self.assertEqual(o.adapter("taille", ["Partie"], self.journal, annuler=True), (True, "Annulé : c'est revenu comme avant."))
        self.assertEqual(self.valeurs("Partie", "ResolutionSizeX", "FrameRateLimit", "sg.ShadowQuality"), ["3840", "144.000000", "2"])
        for quoi in ("limite", "vsync"):
            o.adapter(quoi, ["Partie"], self.journal, annuler=True)
        o.regler("Partie", "", self.journal)
        self.assertEqual(fichier.read_bytes(), UNREAL.encode())

    def test_valeurs_du_menu(self):
        """Roblox et Minecraft ne proposent que certaines limites."""
        for hz, roblox, minecraft in ((144, "144", "150"), (75, "60", "80"), (165, "144", "170"), (240, "240", "240"), (360, "240", "260"), (100, "120", "100")):
            voulu = lambda genre, cle: o._pour_l_ecran("limite", Jeu("", genre=genre), QHD._replace(hz=hz))({cle: "30"})[cle]
            self.assertEqual((voulu("roblox", "FramerateCap"), voulu("minecraft", "maxFps")), (roblox, minecraft), hz)

    def test_tetus(self):
        """Le jeu a remis sa limite : ne pas la reproposer sans fin."""
        fichier = self.jeu("Partie", "unreal", UNREAL)
        o.adapter("limite", ["Partie"], self.journal)
        self.assertEqual(o.tetus(self.jeux, self.journal), set())
        fichier.write_bytes(UNREAL.encode())
        self.assertEqual((o.tetus(self.jeux, self.journal), o.adaptes(self.jeux, self.journal)), ({("limite", "Partie")}, []))


    def test_plafonds(self):
        """Jamais plus haut que ce que le joueur a choisi, et rien quand ce niveau n'a rien à en dire."""
        baisser = lambda *cas: [o._baisser(*x) for x in cas]
        self.assertEqual(baisser(("3", 2), ("2", 2), ("1.500000", 2), ("0", 2), ("beaucoup", 2)), ["2", None, None, None, None])
        self.assertEqual(baisser(("true", False), ("True", False), ("true", True), ("false", False), ("false", True)), ["false", "False", None, None, None])
        self.assertEqual(baisser(("high", "low"), ("low", "low"), (None, 2), ("3", None)), ["low", None, None, None])


class TestLignes(Base):
    def lignes(self, *parties, ouverts=(), hz=144):
        return o.lignes(self.jeux, ouverts, [{"début": "2099-01-01 20:00", "images/s": "", "limite": "", **p} for p in parties], [], self.journal, [QHD._replace(hz=hz)])

    def test_ce_qu_on_propose(self):
        self.jeu("Partie", "unreal", UNREAL)
        vieillir(self.jeu("Autre", "unreal", UNREAL), 1)
        vieillir(self.jeu("Vieux", "unreal", UNREAL), 90)
        self.jeu("Bas", "unreal", re.sub(r"(sg\.\w+)=\d+", r"\1=0", UNREAL))
        self.jeu("Tout fait", "robrun", '{"setting_quality":"low","hbao_setting":false}')
        (partie, autre), ensemble, ailleurs, legers = self.lignes()
        self.assertEqual((ensemble, ailleurs), (["Partie", "Autre"], []))
        self.assertEqual([partie.titre, autre.titre], ["Partie", "Autre"])
        self.assertEqual(sorted(legers), ["Bas déjà réglé pour les images par seconde", "Tout fait déjà réglé pour les images par seconde"])
        self.assertEqual((partie.detail, partie.note), ("Ce qui baisse : ombres, distance d'affichage.", ""))
        self.assertEqual(partie.choix, (("Mes réglages", "faire:jeu\tPartie\t", True), ("Équilibré", "faire:jeu\tPartie\tequilibre", False), ("Fluidité max", "faire:jeu\tPartie\timages", False)))

    def test_apres_un_clic(self):
        fichier = self.jeu("Partie", "unreal", UNREAL)
        o.regler("Partie", IMAGES, self.journal)
        (ligne,), ensemble, *_ = self.lignes()
        self.assertEqual((ensemble, [pris for *_, pris in ligne.choix]), ([], [False, False, True]))
        fichier.write_bytes(UNREAL.encode())
        self.jeu("Autre", "unreal", UNREAL), self.jeu("Encore", "unreal", UNREAL)
        lignes, ensemble, *_ = self.lignes()
        ligne = next(x for x in lignes if x.titre == "Partie")
        self.assertEqual(([pris for *_, pris in ligne.choix], "n'y est plus" in ligne.detail), ([True, False, False], True))
        self.assertEqual(sorted(ensemble), ["Autre", "Encore"])  # remis exprès, peut-être : pas avec les autres

    def test_un_seul_niveau_utile(self):
        self.jeu("Partie", "minecraft", "renderDistance:10\n")
        (ligne,), *_ = self.lignes()
        self.assertEqual([x for x, *_ in ligne.choix], ["Mes réglages", "Fluidité max"])

    def test_derniere_partie(self):
        self.jeu("Partie", "unreal", UNREAL), self.jeu("Autre", "unreal", UNREAL)
        detail = lambda **p: next(x for x in self.lignes({"jeu": "PARTIE", **p})[0] if x.titre == "Partie").detail
        self.assertIn("91 images par seconde, le processeur freinait", detail(**{"images/s": "91", "limite": FIL}))
        self.assertIn("À ta dernière partie, la carte graphique freinait", detail(limite=GPU))
        self.assertTrue(detail(limite="Rien").startswith("Ce qui baisse"))
        lignes, ensemble, *_ = self.lignes({"jeu": "Partie", "images/s": "143", "limite": GPU})
        self.assertEqual((ensemble, "inutile d'y toucher" in str(lignes)), ([], True))  # et plus qu'un seul jeu à régler
        self.assertIn("ferme-le", next(x for x in self.lignes(ouverts=[r"D:\Jeux\Partie\x.exe"])[0] if x.titre == "Partie").note)

    def test_derniere_partie_a_la_limite_du_jeu(self):
        self.jeu("Partie", "unreal", UNREAL), self.jeu("Autre", "unreal", UNREAL), self.jeu("Encore", "unreal", UNREAL)

        def voir(**p):
            lignes, ensemble, *_ = self.lignes({"jeu": "Partie", **p})
            return next(x for x in lignes if x.titre == "Partie").detail, "Partie" in ensemble

        # Sa limite est connue par la partie elle-même, ou lue dans ses réglages : une partie d'avant la 3.18 accusait le processeur.
        for p, plafond in (({"images/s": "60", "limite": PLAFOND}, 0), ({"images/s": "119", "limite": FIL}, 120)):
            self.jeux[0] = self.jeux[0]._replace(limite=0, plafond=plafond)
            detail, propose = voir(**p)
            self.assertIn(f"{p['images/s']} images par seconde : c'est la limite du jeu, et ton PC la tient", detail)
            self.assertFalse(propose)
        detail, propose = voir(**{"images/s": "110", "limite": FIL})
        self.assertEqual(("le processeur freinait" in detail, propose), (True, True))
        # Sans les images, impossible de l'accuser.
        detail, propose = voir(limite=FIL)
        self.assertEqual(("si le jeu n'était pas déjà à sa limite" in detail, "freinait" in detail, propose), (True, False, True))

    def test_par_son_programme(self):
        """La partie porte le nom écrit dans le programme, pas toujours celui de Steam."""
        self.jeu("Mon Jeu™", "unreal", UNREAL)
        with mock.patch.object(o.reglages_jeux, "programme_de", lambda nom, _: r"D:\Jeux\Mon Jeu™\x.exe" if nom == "MonJeu" else "x.exe"):
            (ligne,), _, ailleurs, _ = self.lignes({"jeu": "MonJeu", "images/s": "60", "limite": GPU}, {"jeu": "Inconnu"})
        self.assertIn("60 images par seconde", ligne.detail)
        self.assertEqual(ailleurs, ["Inconnu"])
        (ligne,), *_ = self.lignes()
        self.assertNotIn("images par seconde", ligne.detail)

    def test_mode_performance_de_fortnite(self):
        self.jeu("Fortnite", "unreal", UNREAL + "PreferredFeatureLevel=es31\r\n")
        self.assertEqual(self.lignes(), ([], [], [], ["Fortnite déjà réglé pour les images par seconde"]))

    def test_eclairage_rtx(self):
        self.jeu("ARC Raiders", "unreal", UNREAL + "RTXGIQuality=DynamicEpic\r\n")
        self.assertIn("« Statique »", self.lignes()[0][0].detail)

    def test_fichier_disparu(self):
        self.jeu("Partie", "unreal", UNREAL)
        o.adapter("vsync", ["Partie"], self.journal)
        with mock.patch.object(o, "Fichier", side_effect=OSError):
            self.assertEqual((self.lignes(), o.adaptes(self.jeux, self.journal)), (o.AUCUN, []))


class TestPhoto(Base):
    def test_note_avec_la_partie(self):
        self.jeu("Partie", "unreal", UNREAL)
        lire = lambda chemin: photo.image(self.journal.reglages(), chemin)
        self.assertEqual(lire(r"D:\Jeux\Partie\partie.exe"), "origine")
        o.regler("Partie", EQUILIBRE, self.journal)
        o.adapter("taille", ["Partie"], self.journal)
        self.assertEqual([lire(x) for x in (r"D:\Jeux\Partie\partie.exe", r"D:\Jeux\Autre\autre.exe", "")], ["equilibre+taille", "origine", "origine"])


if __name__ == "__main__":
    unittest.main()
