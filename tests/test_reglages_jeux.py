import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import reglages_jeux
from performances import FIL, GPU, PLAFOND
from reglages_jeux import Jeu, freines, installes, lire
from test_oublis import vieillir

GTA = '<S><ScreenWidth value="3840" /><ScreenHeight value="2160" /><Windowed value="{}" /><VSync value="{}" /></S>'
UNREAL = "[/Script/Moteur]\nResolutionSizeX={l}\nResolutionSizeY={h}\nFullscreenMode={mode}\nbUseVSync={vsync}\nFrameRateLimit={limite}.000000\n"


def lus():
    """Seulement ce que les fichiers disent."""
    return [Jeu(*j[:5]) for j in lire()[0]]


class TestReglages(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.d, self.registre, self.connus = Path(dossier.name), {}, set()
        lieux = {"LOCALAPPDATA": "Local", "APPDATA": "Roaming", "ProgramData": "Donnees", "USERPROFILE": "Moi"}
        for essai in (mock.patch.dict(os.environ, {k: str(self.d / v) for k, v in lieux.items()}), mock.patch.object(reglages_jeux, "_registre", lambda cle: self.registre.get(cle, {})), mock.patch.object(reglages_jeux, "programmes_vus", lambda: self.connus)):
            essai.start()
            self.addCleanup(essai.stop)
        self.registre[r"Software\Valve\Steam"] = {"SteamPath": str(self.d / "Steam")}

    def ecrire(self, chemin, texte=""):
        fichier = self.d / chemin
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier.write_text(texte, "utf-8")
        return fichier

    def installer(self, nom, *fichiers):
        """Un jeu Steam, sur un second disque."""
        disque = str(self.d / "Disque 2").replace("\\", "\\\\")
        self.ecrire("Steam/steamapps/libraryfolders.vdf", f'"libraryfolders"\n{{\n "0" {{ "path"\t\t"{disque}" }}\n}}')
        self.ecrire(f"Disque 2/steamapps/appmanifest_{len(nom)}.acf", f'"AppState"\n{{\n "name"\t\t"{nom}"\n "installdir"\t\t"{nom} (dossier)"\n}}')
        for x in fichiers:
            self.ecrire(f"Disque 2/steamapps/common/{nom} (dossier)/{x}")
        return self.d / f"Disque 2/steamapps/common/{nom} (dossier)"

    def test_installes(self):
        attendus = [("Partie", self.installer("Partie")), ("Fort", Path(r"C:\Jeux\Fort")), ("VALORANT", Path("D:/Riot/VALORANT/live"))]
        self.ecrire("Donnees/Epic/EpicGamesLauncher/Data/Manifests/1.item", '{\n"DisplayName": "Fort",\n"InstallLocation": "C:\\\\Jeux\\\\Fort"\n}')
        self.ecrire("Donnees/Riot Games/Metadata/valorant.live/valorant.live.product_settings.yaml", 'locale: "fr"\nproduct_install_full_path: "D:/Riot/VALORANT/live"\n')
        self.ecrire("Donnees/Riot Games/Metadata/valorant.pbe/valorant.pbe.product_settings.yaml", 'product_install_full_path: "D:/Riot/VALORANT/pbe"\n')
        self.assertEqual(installes(), attendus)

    def test_rien_d_installe(self):
        self.registre.clear()
        self.assertEqual(lire(), ([], []))

    def test_unreal(self):
        self.installer("Partie", "Projet/Binaries/Win64/Projet-Win64-Shipping.exe", "Engine/Binaries/Win64/x.dll")
        config = "Local/Projet/Saved/Config/{}/GameUserSettings.ini"
        vieux = self.ecrire(config.format("WindowsNoEditor"), UNREAL.format(l=800, h=600, mode=0, vsync=True, limite=30))
        vieillir(vieux, 300)
        for mode, taille in ((0, (3840, 2160)), (1, (0, 0)), (2, (0, 0))):
            self.ecrire(config.format("Windows"), UNREAL.format(l=3840, h=2160, mode=mode, vsync=False, limite=120))
            self.assertEqual(lus(), [Jeu("Partie", *taille, False, 120)])
        self.assertEqual(lire()[0][0].genre, "")  # sans ses niveaux de qualité : rien que Vigie sache baisser
        self.ecrire(config.format("Windows"), "FPSLimitMode=60\n[ScalabilityGroups]\nsg.ShadowQuality=3\n" + UNREAL.format(l=1, h=1, mode=1, vsync=False, limite=60))
        (jeu,) = lire()[0]
        self.assertEqual((jeu.genre, jeu.limite, jeu.plafond), ("unreal", 0, 60))  # cette limite-là ne monte pas plus haut
        self.assertTrue(jeu.fichier.endswith(r"Projet\Saved\Config\Windows\GameUserSettings.ini"))
        self.assertTrue(jeu.ou.endswith("\\partie (dossier)\\projet\\"), jeu.ou)
        self.ecrire(config.format("Windows"), "ResolutionSizeX=n'importe quoi\nFullscreenMode=0\n")
        self.assertEqual(lire()[0], [])

    def test_unreal_range_autrement(self):
        """Un dossier de plus avant le projet ; des réglages rangés au nom du jeu."""
        self.installer("Rivaux", "Jeu/Projet/Binaries/Win64/x.exe")
        self.ecrire("Local/Projet/Saved/Config/Windows/GameUserSettings.ini", UNREAL.format(l=1, h=1, mode=1, vsync=True, limite=0))
        self.assertEqual(lus(), [Jeu("Rivaux", vsync=True)])
        self.installer("Rivaux", "Autre/Binaries/WinGDK/x.exe")
        (self.d / "Local/Projet").rename(self.d / "Local/Rivaux")
        self.assertEqual(lus(), [Jeu("Rivaux", vsync=True)])

    def test_unreal_venu_d_ailleurs(self):
        """Un jeu du Xbox Game Pass : seul Windows le connaît. Un jeu déjà vu par Steam n'est pas compté deux fois."""
        exe = self.ecrire("Xbox/Mon Jeu/Projet/Binaries/WinGDK/Projet-WinGDK-Shipping.exe")
        self.ecrire("Local/Projet/Saved/Config/WinGDK/GameUserSettings.ini", UNREAL.format(l=1, h=1, mode=1, vsync=True, limite=0))
        steam = self.installer("Partie", "Autre/Binaries/Win64/partie.exe")
        self.ecrire("Local/Autre/Saved/Config/Windows/GameUserSettings.ini", UNREAL.format(l=1, h=1, mode=1, vsync=False, limite=30))
        self.connus = {str(exe).lower(), str(steam / "Autre/Binaries/Win64/partie.exe").lower(), r"c:\parti\projet\binaries\win64\x.exe", r"c:\autre\jeu.exe"}
        self.assertEqual(lus(), [Jeu("Partie", limite=30), Jeu("Mon Jeu", vsync=True)])  # sa fiche est vide : c'est le nom de son dossier
        self.assertEqual([nom for nom, _ in lire()[1]], ["Partie", "Mon Jeu"])

    def test_unreal_hors_des_boutiques(self):
        """Un jeu posé n'importe où : par son programme, par son lanceur, ou par ses seuls réglages."""
        niveaux = "[ScalabilityGroups]\nsg.ShadowQuality=3\n"
        jeu = self.d / "Jeux/Star Wars Jedi Survivor"
        exe = self.ecrire(jeu / "SwGame/Binaries/Win64/SwGame-Win64-Shipping.exe", "le plus gros")
        self.ecrire(jeu / "SwGame/Binaries/Win64/aide.exe")
        lanceur = self.ecrire(jeu / "jedi.exe")
        fichier = self.ecrire("Local/SwGame/Saved/Config/WindowsNoEditor/GameUserSettings.ini", niveaux)
        ici = Jeu("Star Wars Jedi Survivor", genre="unreal", fichier=str(fichier), ou=f"{jeu.resolve()}\\SwGame\\".lower())
        for vu in (exe, lanceur):
            self.connus = {str(vu).lower()}
            self.assertEqual(lire(), ([ici], [("Star Wars Jedi Survivor", jeu.resolve())]), vu)
        self.connus = {r"c:\windows\notepad.exe"}
        self.assertEqual(lire(), ([ici._replace(nom="Star Wars Jedi", ou=r"\swgame\binaries\win")], []))
        self.connus = {r"c:\parti\swgame\binaries\win64\swgame-win64-shipping.exe"}  # Windows l'a vu, et il n'y est plus
        self.assertEqual(lire(), ([], []))
        self.connus = set()
        vieillir(fichier, 90)  # plus joué
        self.assertEqual(lire(), ([], []))

    def test_unreal_mais_pas_un_jeu_a_regler(self):
        """Le lanceur d'Epic, l'éditeur d'Unreal, et VALORANT, dont les réglages ne se touchent pas."""
        self.ecrire("Local/EpicGamesLauncher/Saved/Config/Windows/GameUserSettings.ini", "bUseVSync=True\n")
        self.ecrire("Local/MonProjet/Saved/Config/WindowsEditor/GameUserSettings.ini", "[ScalabilityGroups]\n")
        self.ecrire("Local/VALORANT/Saved/Config/WindowsClient/GameUserSettings.ini", "[ScalabilityGroups]\n")
        self.assertEqual(lire(), ([], []))

    def test_valorant_range_par_compte(self):
        self.ecrire("Donnees/Riot Games/Metadata/valorant.live/a.yaml", f"product_install_full_path: {(self.d / 'Riot/live').as_posix()}\n")
        self.ecrire("Riot/live/ShooterGame/Binaries/Win64/VALORANT-Win64-Shipping.exe")
        self.ecrire("Riot/live/Engine/Binaries/Win64/CrashReportClient.exe")
        self.ecrire("Local/VALORANT/Saved/Config/compte-eu/Windows/GameUserSettings.ini", "[ScalabilityGroups]\n" + UNREAL.format(l=1920, h=1080, mode=0, vsync=True, limite=0))
        self.ecrire("Local/ShooterGame/Saved/Config/Windows/GameUserSettings.ini", UNREAL.format(l=800, h=600, mode=0, vsync=False, limite=0))  # un autre jeu, plus récent
        self.assertEqual((lus(), lire()[0][0].genre), ([Jeu("VALORANT", 1920, 1080, True, 0)], ""))  # lu, mais jamais modifié

    def test_unity(self):
        self.ecrire(self.installer("Partie") / "PARTIE_Data/app.info", "Societe\nPARTIE")
        cle = self.registre.setdefault(r"Software\Societe\PARTIE", {"Screenmanager Resolution Width_h182942802": 3840, "Screenmanager Resolution Height_h2627697771": 2160, "VSync_h5": 0})
        self.assertEqual(lus(), [Jeu("Partie", 3840, 2160, False)])
        cle["VSync_h5"] = 1
        self.assertTrue(lire()[0][0].vsync)
        cle["Screenmanager Resolution Use Native_h1405027254"] = 1
        self.assertEqual(lus(), [Jeu("Partie", 0, 0, True)])
        reglages = "Moi/AppData/LocalLow/Societe/PARTIE/reglages/"
        vieillir(self.ecrire(f"{reglages}a.dat", '{"vsync_setting":true}'), 5)
        self.assertTrue(lire()[0][0].vsync)
        self.ecrire(f"{reglages}b.json", '{"a":1,"vSyncCount" : 0}')  # le plus récent a raison, même contre le registre
        self.assertFalse(lire()[0][0].vsync)
        self.ecrire(f"{reglages}c.dat", '{"rien":1}')
        self.ecrire("Moi/AppData/LocalLow/Societe/PARTIE/Player.log", '"vsync_setting":true')
        self.assertFalse(lire()[0][0].vsync)

    def test_rob_run(self):
        dossier = self.installer("ROB RUN")
        self.ecrire(dossier / "ROB RUN_Data/app.info", "Societe\nROB RUN")
        self.assertEqual(lire()[0][0].genre, "")  # jamais lancé : pas encore de réglages
        fichier = self.ecrire("Moi/AppData/LocalLow/Societe/ROB RUN/settings/settings_1.dat", '{"vsync_setting":true}')
        self.assertEqual(lire()[0], [Jeu("ROB RUN", vsync=True, genre="robrun", fichier=str(fichier), ou=f"{dossier}\\".lower())])

    def test_a_part(self):
        self.installer("Apex Legends")
        apex = self.ecrire("Moi/Saved Games/Respawn/Apex/local/videoconfig.txt", '"VideoConfig"\n{\n"setting.fullscreen"\t"1"\n"setting.defaultres"\t"3840"\n"setting.defaultresheight"\t"2160"\n"setting.mat_vsync_mode"\t"0"\n}')
        vieillir(apex, 200)
        vieillir(self.ecrire("Local/Roblox/GlobalBasicSettings_13.xml", '<int name="FramerateCap">-1</int>'), 3)
        self.ecrire("Local/Roblox/GlobalBasicSettings_13_Studio.xml", '<int name="FramerateCap">30</int>')  # l'outil de création, pas le jeu
        options = self.ecrire("Roaming/.minecraft/options.txt", "version:3955\nenableVsync:true\nmaxFps:260\n")
        cs = self.ecrire("Steam/userdata/7/730/local/cfg/cs2_video.txt", '"setting.fullscreen" "0"\n"setting.defaultres" "3840"\n"setting.defaultresheight" "2160"\n"setting.mat_vsync" "1"')
        attendus = [Jeu("Apex Legends", 3840, 2160), Jeu("Counter-Strike 2", vsync=True), Jeu("Roblox", limite=60), Jeu("Minecraft (Java)", vsync=True)]
        self.assertEqual(lus(), attendus)
        self.assertEqual([(j.genre, Path(j.fichier).name) for j in lire()[0]], [("apex", "videoconfig.txt"), ("cs2", "cs2_video.txt"), ("roblox", "GlobalBasicSettings_13.xml"), ("minecraft", "options.txt")])
        vieillir(options, 90), vieillir(cs, 90)  # plus joués, et pas dans les jeux installés
        self.assertEqual(lus(), [attendus[0], attendus[2]])
        for valeur, limite in ((0, 0), (240, 240)):
            self.ecrire("Local/Roblox/GlobalBasicSettings_13.xml", f'<int name="FramerateCap">{valeur}</int>')
            self.assertEqual(lus()[1], Jeu("Roblox", limite=limite))

    def test_minecraft_par_instance(self):
        """La dernière jouée ; chacune a son nom, pour ne pas mélanger leurs réglages."""
        lieux = {"Roaming/ModrinthApp/profiles/Pack A": "Minecraft (Pack A)", "Moi/curseforge/minecraft/Instances/Pack B": "Minecraft (Pack B)", "Roaming/PrismLauncher/instances/Pack C/.minecraft": "Minecraft (Pack C)", "Roaming/PrismLauncher/instances/Pack D/minecraft": "Minecraft (Pack D)", "Roaming/.minecraft": "Minecraft (Java)"}
        for i, (dossier, nom) in enumerate(lieux.items()):
            vieillir(self.ecrire(f"{dossier}/options.txt", "maxFps:120\n"), 10 - i)
            self.assertEqual(lus(), [Jeu(nom, limite=120)])

    def test_gta(self):
        self.registre[r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"] = {"Personal": str(self.d / "Mes documents")}
        self.ecrire("Mes documents/Rockstar Games/GTA V/settings.xml", GTA.format(0, 1))
        self.ecrire("Roaming/CitizenFX/gta5_settings.xml", GTA.format(2, 0))
        self.assertEqual(lus(), [Jeu("GTA V", 3840, 2160, True), Jeu("FiveM")])

    def test_league_of_legends(self):
        self.ecrire("Donnees/Riot Games/Metadata/league_of_legends.live/a.yaml", f"product_install_full_path: {(self.d / 'LoL').as_posix()}\n")
        for mode, taille in ((0, (3840, 2160)), (2, (0, 0))):
            self.ecrire("LoL/Config/game.cfg", f"[General]\nWidth=3840\nHeight=2160\nWindowMode={mode}\nWaitForVerticalSync=1\n")
            self.assertEqual(lus(), [Jeu("League of Legends", *taille, True)])

    def test_programme_de(self):
        racine = self.installer("Partie", "lanceur.exe", "Projet/Binaries/Win64/vrai.exe")
        with mock.patch.object(reglages_jeux, "nom_lisible", lambda chemin: {"vrai.exe": "PARTIE"}.get(Path(chemin).name, "autre")):
            self.assertEqual(reglages_jeux.programme_de("Partie", installes()), str(racine / "Projet/Binaries/Win64/vrai.exe"))
            self.assertEqual(reglages_jeux.programme_de("Inconnu", installes()), "Inconnu.exe")


class TestFreines(unittest.TestCase):
    def test_freines(self):
        partie = {"début": "2026-12-24 20:00:00", "jeu": "Partie", "limite": FIL, "carte graphique (%)": "56", "images/s": "91"}
        demander = lambda *changes, hz=144: freines([{**partie, **c} for c in changes], hz, datetime(2026, 12, 25))
        self.assertEqual(demander({}), ["Partie"])
        self.assertEqual(demander({"images/s": ""}), ["Partie"])  # pas mesurées
        self.assertEqual(demander({}, {"jeu": "Autre"}, {}), ["Partie", "Autre"])
        for change in ({"limite": GPU}, {"carte graphique (%)": "90"}, {"carte graphique (%)": ""}, {"images/s": "40"}, {"images/s": "140"}, {"jeu": "VALORANT"}, {"jeu": "Counter-Strike 2"}, {"début": "2026-11-20 20:00:00"}):
            self.assertEqual(demander(change), [], change)
        self.assertEqual(demander({}, {"limite": GPU}), [])  # la dernière partie décide
        self.assertEqual(demander({}, {"images/s": "40"}, {"images/s": ""}), [])  # la dernière mesure connue compte
        self.assertEqual(demander({}, hz=75), [])
        # À sa propre limite : seulement si l'écran peut montrer le double.
        limites = [demander({"limite": PLAFOND, "images/s": images}, hz=hz) for images, hz in (("60", 144), ("60", 120), ("60", 75), ("120", 144), ("30", 144))]
        self.assertEqual(limites, [["Partie"], ["Partie"], [], [], []])


if __name__ == "__main__":
    unittest.main()
