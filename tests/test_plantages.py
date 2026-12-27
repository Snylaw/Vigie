import unittest
from datetime import datetime
from unittest import mock

import acces
from plantages import A_VOIR, ANCIEN, BLEU, COUPURE, GRAPHIQUE, GRAVE, analyser, expliquer_appli, lire

MAINTENANT = datetime(2026, 12, 23, 21, 0)
WER, NOYAU = "Microsoft-Windows-WER-SystemErrorReporting", "Microsoft-Windows-Kernel-Power"


def evenement(quand, source, numero, *champs):
    return ["plantage", quand, source, str(numero), *champs]


def appli(quand, exe="jeu.exe", code="c0000005", module="ntdll.dll", ouverture="0", dossier=""):
    return evenement(quand, "Application Error", 1000, exe, "1.0", "0", module, "1.0", "0", code, "0", "1", ouverture, dossier + exe, module)


def coupure(quand, code="0", bouton="False"):
    return evenement(quand, NOYAU, 41, code, *"0000000", "0", "False", "0", "0", "False", "0", "0", bouton)


def arret(note):
    # Dernier signe de vie : 25/10/2026 à 01:57:36.
    return evenement(note, "EventLog", 6008, "01:57:36", "x", "", "", "26420", "", "", "EA-07-0A-00-00-00-19-00-01-00-39-00-24-00-61-02")


class Lecture(unittest.TestCase):
    def test_heure_de_la_coupure(self):
        (t,) = lire([coupure("2026-10-25T02:29:21"), arret("2026-10-25T02:29:29")])
        self.assertEqual((t.genre, t.quand), (COUPURE, datetime(2026, 10, 25, 1, 57, 36)))

    def test_ecran_bleu_compte_une_fois(self):
        dmp = r"\\?\C:\WINDOWS\Minidump\052426-13906-01.dmp"
        lignes = [
            coupure("2026-05-24T18:05:05", "159"),
            evenement("2026-05-24T18:05:10", WER, 1001, "0x0000009f (0x3, 0xff)", dmp, "x"),
            *(evenement(f"2026-05-24T18:05:{s}", "Windows Error Reporting", 1001, "", "0", "BlueScreen", "", "0", "9f", "3", "", "", "", "", "", "", "", "", dmp) for s in (18, 26)),
        ]
        (t,) = lire(lignes)
        self.assertEqual((t.genre, t.code, t.quand), (BLEU, "9f", datetime(2026, 5, 24, 18, 5, 26)))

    def test_ecran_bleu_sans_rapport(self):
        (t,) = lire([coupure("2026-05-24T18:05:05", "159")])
        self.assertEqual((t.genre, t.code), (BLEU, "9f"))

    def test_carte_graphique(self):
        vieux = evenement("2026-04-24T17:00:52", "Windows Error Reporting", 1001, "", "0", "LiveKernelEvent", "", "0", "141", *[""] * 9, r"\\?\C:\WINDOWS\LiveKernelReports\WATCHDOG\WATCHDOG-20250619-1614.dmp")
        rafale = [evenement(f"2026-05-08T{h}", "nvlddmkm", n) for h, n in (("21:58:46", 13), ("21:58:46", 153), ("22:02:00", 153))]
        self.assertEqual([(t.genre, t.quand.year) for t in lire([vieux, *rafale])], [(GRAPHIQUE, 2025), (GRAPHIQUE, 2026)])


class Explications(unittest.TestCase):
    def test_programmes(self):
        for module, code, attendu in (
            ("discordhook64.dll", "c0000005", "Discord ajoute"),
            ("nvwgf2umx.dll", "c0000005", "pilote de la carte graphique"),
            ("d3d11.dll", "c0000005", "affichage 3D"),
            ("jeu.exe", "c0000005", "programme lui-même"),
            ("ucrtbase.dll", "c0000409", "erreur interne"),
            ("ntdll.dll", "c0000005", "ne sait pas"),
            ("ntdll.dll", "c0000142", "manque un composant"),
            ("dwmcore.dll", "c00001ad", "plus de mémoire libre"),
        ):
            self.assertIn(attendu, expliquer_appli("jeu.exe", code, module)[0], module)


class Bilan(unittest.TestCase):
    def bilan(self, *lignes):
        return analyser([["depuis", "2026-04-27T19:59:09"], ["depuis", "2026-03-22T15:58:20"], *lignes], MAINTENANT)

    def test_rien(self):
        r = self.bilan()
        self.assertEqual((r.titre, r.lignes), ("Aucun plantage", []))
        self.assertIn("27/04/2026", r.note)
        self.assertEqual(analyser(None).lignes, [])

    def test_anciens_seulement(self):
        r = self.bilan(appli("2026-11-08T00:30:46"))
        self.assertEqual(r.titre, "Aucun plantage depuis 45 jours")
        self.assertEqual([x.etat for x in r.lignes], [None, ANCIEN])
        self.assertNotIn("Mets", r.lignes[1].detail)

    def test_grave_en_tete_et_bouton(self):
        r = self.bilan(coupure("2026-12-10T10:00:00", "278"), appli("2026-12-20T10:00:00"), appli("2026-10-01T10:00:00"))
        self.assertEqual(r.titre, "2 plantages en 30 jours")
        self.assertEqual([x.etat for x in r.lignes], [GRAVE, A_VOIR, None, ANCIEN, None, ANCIEN])  # la réparation de Windows, puis les anciens
        self.assertEqual((r.lignes[0].titre, r.lignes[0].lien), ("Écran bleu, 1 fois", "ecran:pilotes"))
        self.assertIn("Une seule fois : rien à faire. Si ça revient : mets-le", r.lignes[1].detail)

    def test_des_l_ouverture(self):
        # Ouvert le 20/12/2026 à 10:00:00 UTC, en décimal puis en hexadécimal.
        depart = int((datetime(2026, 12, 20, 10).timestamp() + 11644473600) * 1e7)
        r = self.bilan(appli("2026-12-20T10:00:20", ouverture=str(depart)), appli("2026-12-20T10:00:40", ouverture=f"{depart:x}"))
        self.assertIn("À chaque fois dans la minute après son ouverture", r.lignes[0].detail)
        self.assertEqual(r.lignes[0].titre, "jeu : 2 plantages")

    def test_memoire_commune(self):
        r = self.bilan(*(appli(f"2026-12-2{i}T10:00:00", f"jeu{i}.exe") for i in range(3)))
        self.assertEqual((r.lignes[0].etat, r.lignes[0].titre), (GRAVE, "Piste : la mémoire du PC"))
        meme = self.bilan(*(appli(f"2026-12-2{i}T10:00:00") for i in range(3)))
        self.assertEqual([x.titre for x in meme.lignes], ["jeu : 3 plantages"])

    def test_reparer_windows(self):
        """Proposé quand c'est Windows qui plante, pas pour un jeu."""
        propose = lambda r: [x.lien for x in r.lignes if x.titre == "Faire réparer Windows"]
        self.assertEqual(propose(self.bilan(appli("2026-12-20T10:00:00"), coupure("2026-12-10T10:00:00"))), [])
        self.assertEqual(propose(self.bilan(coupure("2026-12-10T10:00:00", "278"))), ["faire:windows\t"])
        self.assertEqual(propose(self.bilan(appli("2026-10-20T10:00:00", "explorer.exe", dossier="C:\\Windows\\"))), [])  # trop vieux
        r = self.bilan(*(appli(f"2026-12-20T1{i}:00:00", "explorer.exe", dossier="C:\\WINDOWS\\") for i in range(2)))
        self.assertEqual(propose(r), ["faire:windows\t"])
        self.assertIn("fait partie de Windows. S'il recommence, fais réparer Windows, plus bas.", r.lignes[0].detail)
        # Un pilote rangé chez Windows n'est pas à lui.
        self.assertEqual(propose(self.bilan(appli("2026-12-20T10:00:00", "NVDisplay.exe", dossier="C:\\Windows\\System32\\DriverStore\\nv\\"))), [])

    def test_accord_annonce(self):
        """Seulement si Windows va vraiment le demander."""
        lignes = evenement("2026-12-20T10:00:00", "disk", 7), coupure("2026-12-10T10:00:00", "278")
        for garde, prevenus in ((False, ["faire:disque\t", "faire:windows\t"]), (True, [])):
            with mock.patch.object(acces, "garde", lambda: garde):
                self.assertEqual(sorted(x.lien for x in self.bilan(*lignes).lignes if "demandera ton accord" in x.detail), prevenus)

    def test_pieces_a_verifier(self):
        disque = lambda numero: evenement("2026-12-20T10:00:00", "disk", numero)
        self.assertEqual([self.bilan(disque(n)).lignes[0].lien for n in (7, 52)], ["faire:disque\t", "ecran:disques"])
        self.assertEqual(self.bilan(coupure("2026-12-10T10:00:00", "26")).lignes[0].lien, "mdsched.exe")  # 1A : mémoire
        self.assertEqual(self.bilan(*(appli(f"2026-12-2{i}T10:00:00", f"jeu{i}.exe") for i in range(3))).lignes[0].lien, "mdsched.exe")

    def test_coupures(self):
        une, deux = self.bilan(coupure("2026-12-10T10:00:00")), self.bilan(coupure("2026-12-10T10:00:00"), coupure("2026-12-12T10:00:00"))
        self.assertEqual((une.lignes[0].etat, deux.lignes[0].etat), (A_VOIR, GRAVE))
        self.assertIn("alimentation", deux.lignes[0].detail)
        self.assertIn("avec le bouton", self.bilan(coupure("2026-12-10T10:00:00", bouton="True")).lignes[0].titre)


if __name__ == "__main__":
    unittest.main()
