import tempfile
import unittest
import winreg
from pathlib import Path
from unittest import mock

import services
from services import Service, Services, moteur_de_jeu, nom_du_jeu, nom_service, programmes_vus, projet_unreal, publique


class Juger(unittest.TestCase):
    def suite(self, *temps, avant=(10,) * 40):
        s = Service("Discord", "1.2.3.4")
        for v in avant:
            s.ajouter(v)
        return [s.ajouter(v) for v in temps]

    def test_trois_mauvaises_de_suite(self):
        self.assertEqual(self.suite(None, 300, None, 10), [False, False, True, False])
        self.assertNotIn(True, self.suite(None, 10, None, 10, None, 10))

    def test_serveur_lointain(self):
        self.assertNotIn(True, self.suite(190, 190, 190, avant=(140,) * 40))

    def test_pas_de_jugement_sans_recul_ni_si_souvent_muet(self):
        self.assertNotIn(True, self.suite(None, None, None, avant=(10,) * 5))
        self.assertNotIn(True, self.suite(None, None, None, avant=(10, 10, 10, None) * 10))


class Trouver(unittest.TestCase):
    CHEMINS = {1: r"C:\D\Discord.exe", 2: r"C:\Jeux\Partie.exe", 3: r"C:\x\chrome.exe", 4: r"C:\Roblox\Versions\v\RobloxPlayerBeta.exe"}

    def chercher(self, s, ouvertes):
        with mock.patch.multiple(services, connexions=lambda: ouvertes, jeux_connus=lambda: {r"c:\jeux\partie.exe"}, chemin_de=self.CHEMINS.get, nom_lisible=lambda _: "Partie"):
            s.chercher()
        return {n: x.ip for n, x in s.actuels.items()}

    def test_suivi(self):
        s = Services(lambda ip: None if ip == "9.0.0.9" else 5)
        ouvertes = {1: {("5.0.0.1", 443)}, 2: {("5.0.0.2", 443), ("5.0.0.3", 7777), ("9.0.0.9", 5000)}, 3: {("5.0.0.4", 443)}, 4: {("5.0.0.5", 443)}}
        self.assertEqual(self.chercher(s, ouvertes), {"Discord": "5.0.0.1", "Partie": "5.0.0.3", "Roblox": "5.0.0.5"})
        discord = s.actuels["Discord"]
        ouvertes[1].add(("4.0.0.1", 443))  # une connexion de plus ne change pas le serveur suivi
        del ouvertes[2]  # jeu fermé
        self.assertEqual(self.chercher(s, ouvertes), {"Discord": "5.0.0.1", "Roblox": "5.0.0.5"})
        self.assertIs(s.actuels["Discord"], discord)

    def test_muet_pas_reessaye_tout_de_suite(self):
        essais = []
        s = Services(lambda ip: essais.append(ip))
        for _ in range(3):
            self.assertEqual(self.chercher(s, {2: {("5.0.0.2", 443)}}), {})
        self.assertEqual(len(essais), 1)

    def test_adresses_locales(self):
        self.assertEqual([ip for ip in ("192.168.1.1", "10.0.0.1", "172.20.0.1", "127.0.0.1", "172.40.0.1", "8.8.8.8") if publique(ip)], ["172.40.0.1", "8.8.8.8"])

    def test_jeux_de_chaque_magasin(self):
        """Reconnus à leur dossier, même si Windows ne les a pas dans sa liste. Pas les lanceurs."""
        jeux = (r"C:\Program Files\EA Games\STAR WARS Battlefront II\starwarsbattlefrontii.exe", r"D:\SteamLibrary\steamapps\common\Jedi\Jedi.exe", r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\games\Star Wars Outlaws\Outlaws.exe", r"C:\XboxGames\Jedi\Content\Jedi.exe", r"C:\GOG Galaxy\Games\KOTOR\swkotor.exe")
        lanceurs = (r"C:\Program Files\Electronic Arts\EA Desktop\EA Desktop\EADesktop.exe", r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\upc.exe", r"C:\Program Files (x86)\GOG Galaxy\GalaxyClient.exe")
        with mock.patch.object(services, "nom_lisible", lambda _: "Partie"):
            self.assertEqual([nom_service(x, set()) for x in jeux + lanceurs], ["Partie"] * len(jeux) + [None] * len(lanceurs))

    def test_jeu_pose_n_importe_ou(self):
        """Reconnu à son moteur. Pas les outils livrés avec, ni les programmes ordinaires."""
        with tempfile.TemporaryDirectory() as d:
            for x in ("REPO.exe", "UnityPlayer.dll", "UnityCrashHandler64.exe", "REPO_Data/globalgamemanagers", "Autre/Autre.exe", "Autre/Autre_Data/a.txt"):
                fichier = Path(d, x)
                fichier.parent.mkdir(exist_ok=True)
                fichier.touch()
            attendus = {
                r"D:\Jeux\Jedi\SwGame\Binaries\Win64\SwGame-Win64-Shipping.exe": True,
                r"D:\Jeux\Jedi\Engine\Binaries\Win64\CrashReportClient.exe": False,
                r"D:\Epic\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe": False,
                rf"{d}\REPO.exe": True,
                rf"{d}\UnityCrashHandler64.exe": False,
                rf"{d}\Autre\Autre.exe": False,
                r"C:\Windows\notepad.exe": False,
                "": False,
            }
            self.assertEqual({x: moteur_de_jeu(x) for x in attendus}, attendus)
            self.assertEqual(nom_service(rf"{d}\REPO.exe", set()), "REPO")

    def test_nom_du_jeu(self):
        """Un nom de code laisse la place à celui du dossier, puis à celui du projet."""
        fin = r"SwGame\Binaries\Win64\SwGame-Win64-Shipping.exe"
        noms = {rf"D:\Jeux\Jedi Survivor\{fin}": "Jedi Survivor", rf"D:\Jeux\Jedi Survivor\WindowsNoEditor\{fin}": "Jedi Survivor", rf"D:\Jeux\{fin}": "Star Wars Jedi", rf"D:\{fin}": "Star Wars Jedi", r"D:\Jeux\Projet\Binaries\Win64\Projet.exe": "Projet", r"D:\Jeux\a-Win64-Shipping.exe": "a-Win64-Shipping"}
        self.assertEqual({x: nom_du_jeu(x) for x in noms}, noms)
        for fiche, nom in (("STAR WARS Jedi: Survivor", "STAR WARS Jedi: Survivor"), ("UnrealGame", "Jedi Survivor")):
            with mock.patch.object(services, "nom_lisible", lambda _, fiche=fiche: fiche):
                self.assertEqual(nom_du_jeu(rf"D:\Jeux\Jedi Survivor\{fin}"), nom)
        self.assertEqual(projet_unreal(rf"D:\{fin}"), "SwGame")

    def test_programmes_vus(self):
        cle = r"Software\VigieEssaiProgrammesVus"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, cle) as k:
            self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, cle)
            for nom in (r"D:\Jeux\A.exe.FriendlyAppName", r"D:\Jeux\A.exe.ApplicationCompany", r"D:\Jeux\B.exe", "LangID", r"SIGN.MEDIA=1 C.exe"):
                winreg.SetValueEx(k, nom, 0, winreg.REG_SZ, "")
        with mock.patch.multiple(services, LANCES=(cle, rf"{cle}\absente"), jeux_connus=lambda: {r"c:\d.exe"}):
            self.assertEqual(programmes_vus(), {r"d:\jeux\a.exe", r"d:\jeux\b.exe", r"c:\d.exe"})

    def test_programme_ordinaire(self):
        self.assertIsNone(nom_service(self.CHEMINS[3], set()))


if __name__ == "__main__":
    unittest.main()
