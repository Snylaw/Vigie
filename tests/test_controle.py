import unittest
from collections import namedtuple
from datetime import datetime
from unittest import mock

import controle
import corrections
import optimiser
from controle import GROS, INCONNUE, conclure
from corrections import CORRECTIONS
from jeu import A_VOIR, NEUTRE, Ecran, Programme
from materiel import CarteGraphique, CarteMere, Processeur
from oublis import ACTIF, COUPE, DOUTE, RIEN, Oublis
from reglages_jeux import Jeu

Disque = namedtuple("Disque", "lettre libre taille")
B = ["barrette", "3600", "CMH32GX4M2D3600C18"]
RYZEN = Processeur("AMD Ryzen 7 5800X3D 8-Core Processor", 25, 33, 169873930)
MACHINE = {**INCONNUE, "processeur": RYZEN, "mere": CarteMere("ASUSTeK COMPUTER INC.", "TUF GAMING", datetime(2024, 1, 1)), "prechargement": "2+3", "cache": "0"}
SAIN = {
    "portable": False, "uefi": True, "allume_j": 1, "memoire": (40, 32), "echange": ["?:\\pagefile.sys"], "sans_trim": False, "disques": [Disque("C", 200, 500)],
    "jeux_lents": [], "windows_lent": False, "windows_11": True, "machine": MACHINE, "materiel": [["pc", "G", "B550", "G", "B550"], [*B, "P0 CHANNEL A DIMM 1", "26"], [*B, "P0 CHANNEL B DIMM 1", "26"]],
    "ouverts": [], "au_demarrage": [], "nvidia": {"generation": 8, "fenetre_mo": 16384, "memoire_mo": 12282, "voies": 16, "watts": 200000, "watts_origine": 200000, "film": 0},
    "carte": {"nom": "NVIDIA GeForce RTX 4070", "planification": (True, True), "pilote": 30}, "ecrans": [Ecran(True, 2560, 1440, 144, 144)],
    "reglages": {"economie": False, "batterie": False}, "sorties": ("NVIDIA GeForce RTX 4070", {"NVIDIA GeForce RTX 4070"}), "jeux": set(),
    "alimentation": {"plafond": 100, "turbo": 2, "wifi": 0}, "petite_carte": [], "regles": [Jeu("Partie", 2560, 1440)], "fluide": {}, "tetus": (), "installes": [],
    "oublis": Oublis(rythme=ACTIF, navigateurs=[], puce=("3.57.0.5", True), sans_correctif_j=12, blocages=[], horloge_lente=False, appli_nvidia=r"C:\NVIDIA App.exe"),
}  # fmt: skip


O = SAIN["oublis"]


def titres(**change):
    f = {**SAIN, **change}
    f["nvidia"] = {**SAIN["nvidia"], **change["nvidia"]} if change.get("nvidia") else f["nvidia"]
    return [p.ligne.titre for p in conclure(f).points]


def pc(**change):
    """Le même PC, avec un autre matériel ou d'autres réglages de Windows."""
    return {**SAIN, "machine": {**MACHINE, **change}}


class TestControle(unittest.TestCase):
    def test_pc_sain(self):
        points, bons, *_ = conclure(SAIN)
        self.assertEqual(points, [])
        self.assertEqual(sum(map(len, bons.values())), 29)

    def test_chaque_defaut_est_vu(self):
        barrette = lambda ou, genre="26": [*B, ou, genre]
        for change, debut in (
            ({"reglages": {"economie": True, "batterie": False}}, "Économie d'énergie activée"),
            ({"windows_lent": True}, "Windows est sur un disque lent"),
            ({"materiel": [*SAIN["materiel"], ["reception", "HighlyRestricted"]]}, "Windows a été bridé"),
            ({"materiel": [*SAIN["materiel"], ["antivirus", "Windows Defender", "393472"], ["antivirus", "Avast", "266240"], ["antivirus", "Norton", "266240"]]}, "Plusieurs antivirus à la fois"),
            ({"oublis": O._replace(communs=(1, 60))}, "NVIDIA limite tes jeux à 60 images/s"),
            ({"oublis": O._replace(communs=(0, None))}, "G-Sync désactivé"),
            (pc(rivatuner=60) | {"ouverts": [Programme(r"C:\RTSS\RTSS.exe", 30, 0, 0, 0)]}, "RivaTuner limite tes jeux à 60 images/s"),
            (pc(correctifs=False), "Mises à jour de Windows coupées"),
            (pc(fiches={"": ((2560, 1440), 165)}), "Écran bridé par son câble : 144 Hz"),
            (pc(processeur=Processeur("13th Gen Intel(R) Core(TM) i7-13700K", 6, 183, 0x123)), "Intel : BIOS à mettre à jour"),
            (pc(processeur=Processeur("AMD Ryzen 7 7800X3D 8-Core Processor", 25, 97, 1), mere=CarteMere("MSI", "B650", datetime(2023, 2, 1))), "Ryzen X3D : BIOS à mettre à jour"),
            (pc(processeur=Processeur("AMD Ryzen 9 9950X3D 16-Core Processor", 26, 68, 1), pilote_x3d=False), "Ryzen X3D : pilote d'AMD manquant"),
            (pc(processeur=Processeur("12th Gen Intel(R) Core(TM) i5-12400F", 6, 151, 1)) | {"windows_11": False}, "Windows 10 range mal tes jeux"),
            ({"nvidia": {"fenetre_mo": 256}}, "Resizable BAR désactivé"),
            ({"nvidia": {"voies": 4}}, "Carte graphique mal branchée (x4)"),
            ({"nvidia": {"watts": 140000}}, "Carte graphique bridée à 140 W"),
            ({"nvidia": {"film": 7}}, "Quelque chose filme"),
            ({"materiel": [barrette("DIMM_A2")]}, "Une seule barrette"),
            ({"materiel": [barrette("DIMM_A1"), barrette("DIMM_A2")]}, "Barrettes de mémoire mal placées"),
            ({"memoire": (40, 7.9)}, "8 Go de mémoire seulement"),
            ({"memoire": (91, 32)}, "Mémoire déjà pleine"),
            ({"sorties": ("Intel(R) UHD Graphics 770", {"Intel(R) UHD Graphics 770", "NVIDIA GeForce RTX 4070"})}, "Écran branché au mauvais"),
            ({"carte": {**SAIN["carte"], "planification": (True, False)}}, "La carte graphique ne gère pas ses tâches"),
            ({"carte": {**SAIN["carte"], "pilote": 400}}, "Pilote graphique vieux de 13 mois"),
            ({"au_demarrage": [optimiser.Ligne(A_VOIR, "Steam", "Utilise 700 Mo.", "Ne plus lancer", "faire:arreter\tRun\tSteam")]}, "Steam au démarrage"),
            ({"allume_j": 9.5}, "PC pas redémarré depuis 9 jours"),
            ({"echange": []}, "Mémoire de secours"),
            ({"disques": [Disque("D", 5, 500)]}, "Disque D: presque plein"),
            ({"jeux_lents": ["partie"]}, "Jeux sur un disque lent"),
            ({"sans_trim": True}, "Entretien des SSD"),
            ({"alimentation": {"plafond": 99, "turbo": 2, "wifi": 0}}, "Processeur bridé à 99 %"),
            ({"alimentation": {"plafond": 100, "turbo": 0, "wifi": 0}}, "Turbo du processeur coupé"),
            ({"alimentation": {"plafond": 100, "turbo": 2, "wifi": 2}}, "Wi-Fi en économie"),
            ({"materiel": [*SAIN["materiel"], ["partage", "Internet"]]}, "Tes mises à jour partent chez des inconnus"),
            ({"petite_carte": [r"D:\Jeux\partie.exe"], "sorties": ("NVIDIA GeForce RTX 4070", {"NVIDIA GeForce RTX 4070", "AMD Radeon(TM) Graphics"})}, "Jeux sur la petite carte graphique"),
            ({"memoire": (40, 16), "ouverts": [Programme(r"C:\WindowsApps\CopilotApp.exe", 150, 0, 0, 0), Programme(r"C:\WindowsApps\WidgetBoard.exe", 90, 0, 0, 0)]}, "Copilot et Widgets en arrière-plan"),
            ({"ecrans": [Ecran(True, 2560, 1440, 60, 144)]}, "Écran bridé à 60 Hz"),
            ({"portable": True, "sorties": ("Intel(R) UHD Graphics", {"Intel(R) UHD Graphics", "NVIDIA GeForce RTX 4060 Laptop GPU"})}, "L'image passe par la petite carte graphique"),
            ({"oublis": O._replace(horloge_lente=True)}, "Horloge lente imposée"),
            ({"oublis": O._replace(puce=("3.54.0.5", False))}, "Ryzen : petits blocages"),
            ({"oublis": O._replace(rythme=COUPE)}, "G-Sync désactivé"),
            ({"oublis": O._replace(navigateurs=["Google Chrome"])}, "Google Chrome sans carte graphique"),
            ({"oublis": O._replace(navigateurs=["Firefox", "Discord"])}, "Firefox et Discord sans carte graphique"),
            ({"oublis": O._replace(sans_correctif_j=130)}, "Windows sans correctif depuis 4 mois"),
            ({"oublis": O._replace(blocages=[("Wallpaper Engine", False)])}, "Mise à jour de Windows bloquée"),
            ({"oublis": O._replace(rythme=""), "regles": [Jeu("Partie", vsync=True), Jeu("Autre")]}, "Synchro verticale : Partie"),
            ({"regles": [Jeu("Partie", 3840, 2160), Jeu("Autre", 2560, 1440)]}, "Partie : image trop grande"),
            ({"regles": [Jeu("Partie", limite=60), Jeu("Autre", limite=120)]}, "Partie limité à 60 images/s"),
            ({"fluide": {"Partie": None}}, "Partie : Mouvement fluide"),
        ):
            vus = titres(**change)
            self.assertEqual(len(vus), 1, (debut, vus))
            self.assertTrue(vus[0].startswith(debut), vus)
            self.assertLessEqual(len(vus[0]), 45, "trop long pour une ligne de la page")

    def test_les_noms_partis_du_titre_restent_dans_l_explication(self):
        """Un titre court, et le détail dit lesquels."""
        for change, attendu in (
            ({"materiel": [*SAIN["materiel"], ["antivirus", "Avast", "266240"], ["antivirus", "Norton", "266240"]]}, "Avast et Norton."),
            ({"jeux_lents": ["Partie", "Autre"]}, "Partie, Autre."),
            ({"petite_carte": [r"D:\Jeux\partie.exe"], "sorties": ("NVIDIA GeForce RTX 4070", {"NVIDIA GeForce RTX 4070", "AMD Radeon(TM) Graphics"})}, "partie : Windows a pour consigne de le lancer"),
            ({"nvidia": {**SAIN["nvidia"], "watts": 140000}}, "Elle peut en prendre 200."),
            (pc(fiches={"": ((2560, 1440), 165)}), "Il peut afficher 165 images par seconde"),
        ):
            (point,) = conclure({**SAIN, **change}).points
            self.assertIn(attendu, point.ligne.detail)

    def test_programmes_ouverts(self):
        r = conclure({**SAIN, "ouverts": [Programme(r"C:\G\chrome.exe", 900, 12, 0, 1), Programme(r"D:\partie.exe", 900, 40, 0, 1)], "jeux": {r"d:\partie.exe"}})
        self.assertEqual([x.titre for x in r.programmes], ["1 programme ouvert pèse 900 Mo, et Google Chrome occupe le processeur", "Google Chrome"])
        self.assertEqual((r.points, r.note), ([], "partie : ouvert en ce moment. "))
        self.assertNotIn("processeur libre", r.bons["Windows et programmes"])
        # Ce qui accompagne un jeu, sans fenêtre à soi, n'est ni un jeu ni un programme à fermer.
        jeux = [Programme(rf"D:\Jeux\{nom}.exe", 900, 40, 0, vues) for nom, vues in (("anti-triche", 0), ("un", 1), ("deux", 1), ("trois", 2))]
        r = conclure({**SAIN, "ouverts": jeux, "jeux": {x.chemin.lower() for x in jeux}})
        self.assertEqual((r.points, r.note), ([], "deux, trois et un : ouverts en ce moment. "))
        deux = conclure({**SAIN, "ouverts": [Programme(r"C:\G\chrome.exe", 900, 0, 0, 1), Programme(r"C:\S\steam.exe", 900, 0, 0, 1)]})
        self.assertEqual(deux.programmes[0].titre, "2 programmes ouverts pèsent 1,8 Go")

    def test_memoire_pleine_mene_aux_programmes(self):
        lien = lambda **x: conclure({**SAIN, "memoire": (91, 32), **x}).points[0].ligne[3:5]
        self.assertEqual(lien(), ("", ""))  # rien à fermer : pas de bouton
        self.assertEqual(lien(ouverts=[Programme(r"C:\G\chrome.exe", 900, 0, 0, 1)]), ("Voir lesquels", "voir:programmes"))

    def test_pas_de_fausse_alerte(self):
        soudee = [*B, "", "35"]
        for change in (
            {"nvidia": {"generation": 6, "fenetre_mo": 256}},  # RTX 20 : n'a pas Resizable BAR
            {"nvidia": {}, "carte": controle.SANS_CARTE, "sorties": ("AMD Radeon RX 6700 XT", {"AMD Radeon RX 6700 XT"})},
            {"machine": INCONNUE},  # rien n'a pu être lu
            {"portable": True, "nvidia": {"fenetre_mo": 256}},  # seul le fabricant du portable peut activer Resizable BAR
            {"oublis": O._replace(communs=(1, 138))},  # juste sous l'écran : c'est même conseillé avec G-Sync
            pc(rivatuner=60),  # RivaTuner n'est pas ouvert
            pc(fiches={"": ((3840, 2160), 240)}),  # l'écran n'est pas réglé sur sa taille : on ne peut pas comparer
            pc(fiches={"": ((2560, 1440), 145)}),
            pc(processeur=Processeur("13th Gen Intel(R) Core(TM) i7-13700K", 6, 183, 0x12B)),
            pc(processeur=Processeur("13th Gen Intel(R) Core(TM) i5-13400F", 6, 191, 0x30)),  # une autre puce, pas touchée
            pc(processeur=Processeur("13th Gen Intel(R) Core(TM) i9-13980HX", 6, 183, 0x110)) | {"portable": True},
            pc(processeur=Processeur("AMD Ryzen 7 9800X3D 8-Core Processor", 26, 68, 1), pilote_x3d=False),  # une seule moitié
            pc() | {"windows_11": False},  # tous ses cœurs sont pareils
            {"materiel": [*SAIN["materiel"], ["antivirus", "Windows Defender", "393472"], ["antivirus", "Avast", "266240"]]},  # Defender s'est effacé tout seul
            {"portable": True, "nvidia": {"voies": 4}, "sorties": ("NVIDIA GeForce RTX 4060 Laptop GPU", {"Intel(R) UHD Graphics", "NVIDIA GeForce RTX 4060 Laptop GPU"})},
            {"materiel": [soudee]},
            {"materiel": [[*B, "DIMM 0 BANK 0", "26"], [*B, "DIMM 1 BANK 1", "26"]]},  # emplacements illisibles
            {"materiel": [[*B, "BANK 0 Controller0-ChannelA-DIMM0", "34"], [*B, "BANK 0 Controller1-ChannelA-DIMM0", "34"]]},
            {"materiel": None},
            {"alimentation": {}},
            {"materiel": [*SAIN["materiel"], ["partage", "Lan"]]},
            {"ouverts": [Programme(r"C:\WindowsApps\CopilotApp.exe", 250, 0, 0, 0)]},  # 32 Go : sans effet
            {"echange": None},
            {"oublis": RIEN, "regles": [], "fluide": {}},  # rien n'a pu être lu
            {"oublis": O._replace(sans_correctif_j=99)},
            {"regles": [Jeu("Partie", vsync=True)]},  # avec G-Sync, elle ne gêne pas
            {"regles": [Jeu("Partie", vsync=True)], "oublis": O._replace(rythme=DOUTE)},
            {"regles": [Jeu("Partie", limite=60)], "ecrans": [Ecran(True, 1920, 1080, 60, 60)]},
            {"regles": [Jeu("Partie", 3840, 2160, True, 30)], "ecrans": []},
            {"fluide": {"Partie": 0, "Autre": 1}},  # déjà choisi
            {"fluide": {"Partie": None}, "oublis": O._replace(appli_nvidia="")},  # rien pour le régler
        ):
            self.assertEqual(titres(**change), [], change)

    def test_ne_dit_pas_bon_sans_avoir_lu(self):
        _, bons, *_ = conclure({**SAIN, "oublis": RIEN, "regles": []})
        self.assertEqual(sum(map(len, bons.values())), 23)

    def test_chaque_correction_sait_se_faire(self):
        """Un bouton « Corriger » mène à une correction qui existe, et dit d'avance ce que Windows demandera."""
        abime = {
            **pc(correctifs=False, prechargement="4+0", cache="1"), "alimentation": {"plafond": 99, "turbo": 0, "wifi": 3}, "reglages": {"economie": True, "batterie": False}, "echange": [], "sans_trim": True,
            "materiel": [*SAIN["materiel"], ["partage", "Internet"], ["reception", "Disabled"]], "carte": {**SAIN["carte"], "planification": (True, False)}, "petite_carte": ["a.exe"],
            "sorties": ("NVIDIA GeForce RTX 4070", {"NVIDIA GeForce RTX 4070", "AMD Radeon(TM) Graphics"}), "oublis": O._replace(rythme=COUPE, horloge_lente=True, communs=(0, 60)),
        }  # fmt: skip
        points = [p for p in conclure(abime).points if p.cles]
        self.assertEqual({cle for p in points for cle in p.cles}, set(CORRECTIONS) - {"position", "images"})  # proposées ailleurs
        for p in points:
            self.assertEqual((p.ligne.bouton, p.ligne.lien), ("Corriger", f"faire:corriger\t{' '.join(p.cles)}"))
            self.assertEqual("ton accord" in p.ligne.note, any(CORRECTIONS[x].permis for x in p.cles), p.ligne.titre)
            self.assertEqual("redémarrer" in p.ligne.note, any(CORRECTIONS[x].redemarrer for x in p.cles), p.ligne.titre)
            self.assertNotIn("ton accord", p.ligne.detail)  # dit une seule fois
        # Quelqu'un a coupé les mises à jour exprès : les rouvrir attend toujours un clic à soi.
        self.assertEqual({cle for p in points if not p.tout for cle in p.cles}, {"correctifs"})

    def test_pc_portable(self):
        """Débrider le processeur le ferait chauffer : jamais sans un clic à soi."""
        points = conclure({**SAIN, "portable": True, "alimentation": {"plafond": 99, "turbo": 2, "wifi": 0}}).points
        self.assertEqual([(p.tout, "chauffera" in p.ligne.detail) for p in points], [(False, True)])
        limites = {"oublis": O._replace(communs=(1, 60)), "regles": [Jeu("Partie", limite=60, genre="unreal")]}
        self.assertEqual([[p.tout for p in conclure({**SAIN, **limites, "portable": x}).points] for x in (True, False)], [[False, False], [True, True]])

    def test_cartes_des_autres_marques(self):
        def juger(nom, voies=16, voies_max=16, fenetre=8192, **reste):
            carte = CarteGraphique(nom, voies, voies_max, fenetre)
            return conclure({**pc(cartes=[CarteGraphique("AMD Radeon(TM) Graphics", 16, 16, 256), carte]), "nvidia": {}, "oublis": O._replace(rythme="", appli_nvidia="", communs=(None, None)), **reste})

        titres_ = lambda *a, **k: [p.ligne.titre for p in juger(*a, **k).points]
        self.assertEqual(titres_("AMD Radeon RX 6700 XT"), [])
        self.assertIn("Resizable BAR activé", juger("AMD Radeon RX 6700 XT").bons["Carte graphique"])
        self.assertEqual(titres_("AMD Radeon RX 7800 XT", fenetre=256), ["Resizable BAR désactivé"])
        self.assertEqual(titres_("AMD Radeon RX 9070 XT", voies=4), ["Carte graphique mal branchée (x4)"])
        self.assertEqual(titres_("AMD Radeon RX 6500 XT", voies=4, voies_max=4), [])  # prévue ainsi
        self.assertEqual(titres_("AMD Radeon RX 580", fenetre=256), [])  # trop ancienne pour Resizable BAR
        self.assertEqual(titres_("NVIDIA GeForce GTX 1660", fenetre=256), [])
        (point,) = juger("Intel(R) Arc(TM) B580 Graphics", None, None, 256).points
        self.assertIn("en ont vraiment besoin", point.ligne.detail)
        self.assertEqual(titres_("Intel(R) Arc(TM) Graphics", None, None, 256), [])  # celle d'un processeur

    def test_etapes_du_bios(self):
        """Un chemin précis chez les quatre grandes marques, une recherche ailleurs, et rien si Windows démarre à l'ancienne."""
        lien = lambda marque, **k: conclure({**pc(mere=CarteMere(marque, "", None)), "nvidia": {**SAIN["nvidia"], "fenetre_mo": 256}, **k}).points[0].ligne.lien
        for marque in ("ASUSTeK COMPUTER INC.", "Micro-Star International Co., Ltd.", "Gigabyte Technology Co., Ltd.", "ASRock"):
            self.assertEqual(lien(marque), "faire:bios\tbar")
        self.assertTrue(lien("Dell Inc.").startswith("https://www.google.com/search?q=activer%20Resizable%20BAR"))
        self.assertEqual(lien("ASRock", uefi=False), "")

    def test_pc_d_un_pote(self):
        """Un vieux portable sous Windows 10, sans carte NVIDIA : les lignes utiles, et aucune qui n'a pas de sens pour lui."""
        vieux = {
            **pc(processeur=Processeur("Intel(R) Core(TM) i5-7200U CPU @ 2.50GHz", 6, 142, 0xF4), mere=CarteMere("LENOVO", "LNVNB161216", datetime(2019, 3, 1))), "portable": True, "windows_11": False, "windows_lent": True,
            "memoire": (85, 7.8), "nvidia": {}, "carte": controle.SANS_CARTE, "sorties": ("Intel(R) HD Graphics 620", {"Intel(R) HD Graphics 620"}), "ecrans": [Ecran(True, 1920, 1080, 60, 60)], "regles": [],
            "materiel": [["pc", "LENOVO", "81BG", "LENOVO", "LNVNB161216"], ["barrette", "2133", "HX426S15IB2/8", "ChannelA-DIMM0", "26"]], "oublis": O._replace(rythme="", puce=None, appli_nvidia="", communs=(None, None), sans_correctif_j=200),
        }  # fmt: skip
        self.assertEqual({p.ligne.titre for p in conclure(vieux).points}, {"Windows est sur un disque lent", "Mémoire déjà pleine à 85 %", "8 Go de mémoire seulement", "Une seule barrette de mémoire", "Windows sans correctif depuis 6 mois"})

    def test_g_sync(self):
        """Une seule ligne quand l'écran sait attendre le jeu : la synchronisation verticale n'est plus un défaut une fois G-Sync activé."""
        (point,), *_ = conclure({**SAIN, "oublis": O._replace(rythme=COUPE), "regles": [Jeu("Partie", vsync=True), Jeu("Autre", vsync=True)]})
        self.assertEqual((point.gain, point.cles), (GROS, ("gsync",)))
        self.assertIn("Partie et Autre, en synchronisation verticale, y gagneront le plus.", point.ligne.detail)
        # Interdit pour tous les jeux dans le pilote : il faut aussi lever cette interdiction-là.
        (point,), *_ = conclure({**SAIN, "oublis": O._replace(rythme=COUPE, communs=(0, None))})
        self.assertEqual((point.cles, "vertical" in point.ligne.detail), (("gsync", "gsync_commun"), False))

    def test_windows_bloque(self):
        (point,), *_ = conclure({**SAIN, "oublis": O._replace(sans_correctif_j=369, blocages=[("Western Digital NVMe Disk", True), ("Jeu & Cie", False)])})
        for attendu in ("« Western Digital NVMe Disk » et « Jeu & Cie », et ton PC n'a plus reçu de correctif depuis 12 mois", "« SanDisk Dashboard » : sauvegarde d'abord", "Mets Jeu & Cie à jour, ou désinstalle-le.", "sera de nouveau protégé"):
            self.assertIn(attendu, point.ligne.detail)
        self.assertIn("Western%20Digital%20NVMe%20Disk", point.ligne.lien)
        (point,), *_ = conclure({**SAIN, "oublis": O._replace(blocages=[("Jeu", False), ("Autre", False)])})
        self.assertIn("Mets Jeu et Autre à jour, ou désinstalle-les.", point.ligne.detail)
        self.assertNotIn("correctif", point.ligne.detail)
        self.assertIn("restera protégé", point.ligne.detail)
        self.assertEqual(point.ligne.lien, "ms-settings:appsfeatures")

    def test_jeux_mal_regles(self):
        (point,), *_ = conclure({**SAIN, "regles": [Jeu("Partie", 2560, 1600), Jeu("Pire", 3840, 2160)], "ecrans": [Ecran(True, 1920, 1080, 144, 144)]})
        self.assertEqual((point.gain, point.ligne.titre), (GROS, "Image trop grande : Pire, Partie"))
        self.assertIn("calcule 4 fois plus de points", point.ligne.detail)
        for portable, etat in ((False, A_VOIR), (True, NEUTRE)):
            (point,), *_ = conclure({**SAIN, "portable": portable, "regles": [Jeu("Roblox", limite=60)]})
            self.assertEqual((point.ligne.etat, point.ligne.bouton), (etat, ""))
            self.assertIn("« Fréquence d'images maximale »", point.ligne.detail)

    def test_accorde_les_jeux_en_un_clic(self):
        """Ceux que Vigie sait régler ont un bouton ; les autres, et ceux qui remettent leurs réglages, une explication à part."""
        petit = [Ecran(True, 1920, 1080, 144, 144)]
        lire = lambda **x: [(p.ligne.titre, p.ligne.bouton, p.ligne.lien) for p in conclure({**SAIN, "ecrans": petit, **x}).points]
        grands = [Jeu("Apex", 3840, 2160, genre="apex"), Jeu("Autre", 2560, 1440), Jeu("Partie", 2560, 1440, genre="unreal")]
        self.assertEqual(lire(regles=grands), [("Image trop grande : Apex, Partie", "Corriger", "faire:taille\tApex\tPartie"), ("Autre : image trop grande", "", "")])
        self.assertEqual([x[2] for x in lire(regles=grands, tetus={("taille", "Apex")})], ["faire:taille\tPartie", ""])
        lents = [Jeu("Partie", limite=60, genre="unreal"), Jeu("VALORANT", limite=60), Jeu("Roblox", limite=60, genre="roblox")]
        self.assertEqual([x[1:] for x in lire(regles=lents)], [("Corriger", "faire:limite\tPartie"), ("Corriger", "faire:limite\tRoblox"), ("", "")])
        synchro = [Jeu("Partie", vsync=True, genre="unreal"), Jeu("VALORANT", vsync=True)]
        self.assertEqual(lire(regles=synchro, oublis=O._replace(rythme="")), [("Synchro verticale : Partie", "Essayer sans", "faire:vsync\tPartie"), ("Synchro verticale : VALORANT", "", "")])
        (point,) = conclure({**SAIN, "regles": synchro[1:], "oublis": O._replace(rythme="")}).points
        self.assertIn("Essaie sans, dans les réglages graphiques du jeu.", point.ligne.detail)

    def test_programmes_lourds_au_demarrage(self):
        """Une ligne et un bouton chacun, quatre au plus."""
        lourds = [optimiser.Ligne(A_VOIR, f"P{i}", "Lourd.", "Ne plus lancer", f"faire:arreter\tPC Run\tP{i}") for i in range(6)]
        self.assertEqual([p.ligne.lien[-2:] for p in conclure({**SAIN, "au_demarrage": lourds}).points], ["P0", "P1", "P2", "P3"])
        # Lancé pour tous les comptes : ce que Windows demandera se lit avant de cliquer, et une seule fois.
        (point,) = conclure({**SAIN, "au_demarrage": [lourds[0]._replace(detail=f"Lourd. {corrections.ACCORD}")]}).points
        self.assertEqual((point.ligne.detail, point.ligne.note), ("Il se lance avec Windows. Lourd.", corrections.ACCORD))

    def test_images_ajoutees(self):
        parties = [{"début": "9999", "jeu": "Partie", "limite": "Processeur", "images/s": "90", "carte graphique (%)": "40"}]
        demander = lambda generation, version: controle.images_ajoutees(parties, {"generation": generation}, {"version": version}, SAIN["ecrans"][0], [])
        with mock.patch.object(controle.oublis, "mouvement_fluide", lambda programme: programme):
            self.assertEqual(demander(8, "32.0.15.8108"), {"Partie": "Partie.exe"})
            self.assertEqual([demander(7, "32.0.15.8108"), demander(8, "32.0.15.8097"), demander(None, None)], [{}, {}, {}])

    def test_bios_ancien(self):
        """Windows démarré à l'ancienne : ne jamais envoyer dans le BIOS, il ne démarrerait plus."""
        (point,), *_ = conclure({**SAIN, "uefi": False, "nvidia": {**SAIN["nvidia"], "fenetre_mo": 256}})
        self.assertEqual((point.gain, point.ligne.bouton), (GROS, ""))
        self.assertIn("ne change rien", point.ligne.detail)

    def test_une_lecture_ratee_ne_cache_pas_les_autres(self):
        self.assertEqual(controle._essayer("secours", lambda: 1 / 0), "secours")


if __name__ == "__main__":
    unittest.main()
