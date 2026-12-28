import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import acces
from espace import A_VOIR, BIEN, GO, GRAVE, NEUTRE, Disque, conclure, jeux_steam, peser, reunir

MAINTENANT = 1_800_000_000
JOUR = 86400


class Pesee(unittest.TestCase):
    def test_dossiers(self):
        with tempfile.TemporaryDirectory() as d:
            racine = d + "\\"
            for chemin, taille in (
                ("Games/Jeu A/data/x.bin", 700),
                ("Games/Jeu A/y.bin", 100),
                ("Games/Jeu B/z.bin", 50),
                ("Films/Saga/1.mkv", 900),
                ("Films/2.mkv", 10),
                ("Downloads/gros/a.zip", 40),
                ("Downloads/b.zip", 60),
                ("Windows/systeme.dll", 5000),
                ("Users/Moi/AppData/Local/Prog/c.db", 30),
            ):
                fichier = Path(d, chemin)
                fichier.parent.mkdir(parents=True, exist_ok=True)
                fichier.write_bytes(b"x" * taille)
            tailles, complet = peser(racine)
        self.assertTrue(complet)
        voulu = {"Games\\Jeu A": 800, "Games\\Jeu B": 50, "Films": 910, "Downloads": 100, "Users\\Moi\\AppData\\Local\\Prog": 30}
        self.assertEqual({k[len(racine) :]: v for k, v in tailles.items() if v}, voulu)

    def test_temps_limite(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(Path(d, "a", "b"))
            self.assertFalse(peser(d + "\\", limite_s=-1)[1])

    def test_reunir(self):
        def essai(**tailles):
            return dict(reunir("D:\\", {"D:\\" + k.replace("__", "\\"): v for k, v in tailles.items()}))

        self.assertEqual(essai(Trucs=0, Trucs__a=50, Trucs__b=50), {"D:\\Trucs": 0, "D:\\Trucs\\a": 50, "D:\\Trucs\\b": 50})
        self.assertEqual(essai(Trucs=0, Trucs__a=90, Trucs__b=10), {"D:\\Trucs": 100})
        self.assertEqual(essai(Vrac=70, Vrac__a=15, Vrac__b=15), {"D:\\Vrac": 100})

    def test_steam(self):
        with tempfile.TemporaryDirectory() as d:
            jeu = Path(d, "steamapps", "common", "ARC")
            jeu.mkdir(parents=True)
            Path(d, "steamapps", "appmanifest_18.acf").write_text('"AppState"\n{\n\t"appid"\t\t"18"\n\t"name"\t\t"ARC Raiders"\n\t"installdir"\t\t"ARC"\n\t"LastPlayed"\t\t"1700000000"\n}', "utf-8")
            self.assertEqual(jeux_steam([str(jeu)]), {str(jeu).lower(): ("18", "ARC Raiders", 1_700_000_000)})


class Conclusions(unittest.TestCase):
    def bilan(self, libre=300, sante="Healthy", dossiers=None, steam=None, corbeille=0, complet=True, vieux=0, caches=None, etat=NEUTRE, **options):
        dossiers = {k: v * GO for k, v in (dossiers or {}).items()}
        d = Disque("C", "", libre * GO, 1000 * GO)
        return conclure([d], {"C": sante}, dossiers, {"C": (sum(dossiers.values()), complet)}, steam or {}, corbeille * GO, r"C:\Users\Moi\Downloads", r"C:\Users\Moi\AppData\Local\Temp", {"C": etat}, MAINTENANT, vieux={"temporaires": vieux * GO, **{x: o * GO for x, o in (caches or {}).items()}}, **options)

    def test_etat_du_disque(self):
        """Une ligne seulement pour ce qui ne va pas : la place se voit déjà au-dessus."""
        self.assertEqual([[x.etat for x in self.bilan(libre=x).lignes[:1]] for x in (300, 121, 119, 100, 51, 49)], [[None], [None], [A_VOIR], [A_VOIR], [A_VOIR], [GRAVE]])
        self.assertEqual(self.bilan(libre=40).titre, "Un disque est presque plein")
        malade = self.bilan(sante="Warning")
        self.assertEqual((malade.titre, malade.lignes[0].etat), ("Le disque C: est en mauvais état", GRAVE))
        self.assertIn("Sauvegarde", malade.lignes[0].detail)

    def test_erreurs_de_rangement(self):
        r = self.bilan(abimes={"C"})
        self.assertEqual((r.titre, r.lignes[0].etat, r.lignes[0].lien), ("Un disque est à surveiller", GRAVE, "faire:disque\tC"))
        self.assertEqual(self.bilan(abimes={"D"}).titre, "Tu as assez de place")
        self.assertEqual(self.bilan(abimes={"C"}, sante="Warning").lignes[0].bouton, "")  # en mauvais état : le remplacer d'abord
        for garde, prevenu in ((False, True), (True, False)):  # l'accès complet gardé : Windows ne demande plus rien
            with mock.patch.object(acces, "garde", lambda: garde):
                self.assertEqual("demandera ton accord" in self.bilan(abimes={"C"}).lignes[0].detail, prevenu)

    def test_sante(self):
        """Ce que le disque dit de lui-même passe avant la place."""
        self.assertEqual([self.bilan(etat=x).titre for x in (NEUTRE, BIEN, A_VOIR, GRAVE)], ["Tu as assez de place", "Ton disque va bien", "Un disque est à surveiller", "Le disque C: est en mauvais état"])
        self.assertEqual([self.bilan(etat=x, libre=40).titre for x in (BIEN, A_VOIR)], ["Un disque est presque plein", "Un disque est à surveiller"])
        # Sa fiche le dit déjà : pas deux fois.
        self.assertEqual([x.etat for x in self.bilan(etat=GRAVE, sante="Warning", libre=40).lignes], [None, 3])
        self.assertEqual(self.bilan(etat=A_VOIR, sante="Warning").lignes[0].etat, GRAVE)
        deux = [Disque(x, "", 300 * GO, 1000 * GO) for x in "CD"]
        self.assertEqual(conclure(deux, {}, {}, {}, {}, 0, "", "", {"C": BIEN, "D": NEUTRE}).titre, "Tes disques vont bien")
        self.assertEqual(conclure(deux, {}, {}, {}, {}, 0, "", "", {"C": BIEN, "D": GRAVE}).titre, "Le disque D: est en mauvais état")

    def test_idees(self):
        a, b = r"C:\Steam\steamapps\common\Vieux", r"C:\Steam\steamapps\common\Actuel"
        steam = {a.lower(): ("1", "Vieux jeu", MAINTENANT - 400 * JOUR), b.lower(): ("2", "Jeu actuel", MAINTENANT - 3 * JOUR)}
        r = self.bilan(dossiers={a: 50, b: 60, r"C:\Windows.old": 27, r"C:\Users\Moi\AppData\Local\Temp": 0.2, r"C:\Users\Moi\Downloads": 9, r"C:\Films": 80}, steam=steam, corbeille=1)
        titres = [x.titre for x in r.lignes]
        self.assertEqual(titres[:5], ["Idées pour libérer de la place", "Vieux jeu : 50 Go", "Ancienne version de Windows : 27 Go", "Téléchargements : 9,0 Go", "Corbeille : 1,0 Go"])
        self.assertIn("Pas lancé depuis 13 mois", r.lignes[1].detail)
        self.assertIn("Jusqu'à 78 Go", r.note)
        self.assertEqual(titres[6:], ["Windows et fichiers protégés : 474 Go", "Films : 80 Go", "Jeu actuel : 60 Go"])
        self.assertEqual([x.lien for x in r.lignes[7:]], [r"C:\Films", "steam://nav/games/details/2"])

    def test_menage(self):
        temp = r"C:\Users\Moi\AppData\Local\Temp"
        r = self.bilan(dossiers={temp: 5}, corbeille=0.3, vieux=3)
        self.assertEqual([(x.titre, x.bouton) for x in r.lignes[1:4]], [("Vieux fichiers temporaires : 3,0 Go", "Voir et effacer"), ("Fichiers temporaires récents : 2,0 Go", "Voir"), ("Corbeille : 322 Mo", "Vider")])
        self.assertIn("Jusqu'à 3,3 Go", r.note)
        # Un reste trop petit ne se présente pas comme un programme à désinstaller.
        self.assertFalse([x for x in self.bilan(dossiers={temp: 1.5}, vieux=1).lignes if "Temp :" in x.titre])

    def test_vieux_caches(self):
        """Ils se vident en un clic ; ce qui reste d'utile n'est ni proposé, ni caché."""
        nvidia, npm = r"C:\Users\Moi\AppData\Local\NVIDIA", r"C:\Users\Moi\AppData\Local\npm-cache"
        r = self.bilan(dossiers={nvidia: 19, npm: 8}, caches={"carte": 17, "npm": 7})
        self.assertEqual([(x.titre, x.lien) for x in r.lignes[1:3]], [("Vieux fichiers de la carte graphique : 17 Go", "faire:carte\tvoir"), ("Fichiers gardés par npm : 7,0 Go", "faire:npm\tvoir")])
        self.assertFalse([x for x in r.lignes[3:] if x.titre.startswith(("NVIDIA", "npm"))])
        self.assertIn("Jusqu'à 24 Go", r.note)
        r = self.bilan(dossiers={nvidia: 19}, caches={"carte": 0.5})
        self.assertFalse([x for x in r.lignes if "cache" in x.titre])
        self.assertTrue([x for x in r.lignes if x.titre == "NVIDIA : 19 Go"])

    def test_programme_ou_dossier(self):
        r = self.bilan(dossiers={r"C:\Program Files\Truc": 5, r"C:\Games\Jeu": 4, r"C:\Users\Moi\AppData\Local\Docker": 3, r"C:\Users\Moi\Videos": 2})
        self.assertEqual([x.bouton for x in r.lignes[2:]], ["Voir les applis"] * 3 + ["Ouvrir"])
        self.assertIn("pas à la main", r.lignes[4].detail)
        r = self.bilan(dossiers={r"C:\Programes Files\Ankama": 5, r"C:\ProgramData\NVIDIA Corporation": 4})
        self.assertEqual([x.bouton for x in r.lignes[2:]], ["Voir les applis"] * 2)

    def test_incomplet(self):
        r = self.bilan(complet=False)
        self.assertIn("incomplète", r.note)
        self.assertEqual(r.lignes, [])  # sans total sûr, pas de reste attribué à Windows


if __name__ == "__main__":
    unittest.main()
