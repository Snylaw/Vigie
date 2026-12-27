import threading
import time
import tkinter as tk
import unittest
from unittest import mock

import dessin
import espace
import sante
from espace import A_VOIR, BIEN, GO, GRAVE, NEUTRE, Disque, Ligne
from page_disques import Chiffres, PageDisques
from pilotes import Resultat
from sante import DUR, NVME, USB, Case, Sante
from test_page_liste import Ecran

SSD = Sante(NVME, "Crucial P3", 500 * 10**9, "C", time.time() - 900 * 86400, 79, 9000, 33 * 10**12, 18 * 10**12, 1300, 17, 41, 0, 100, 0)
VIEUX = Sante(DUR, "WD10EZEX", 10**12, "DE", secteurs=24, heures=41000)
MUET = Sante(USB, "Elements", 10**12, "D")
IDEES = [Ligne(None, "Idées pour libérer de la place"), Ligne(NEUTRE, "Corbeille : 2,0 Go", "Des fichiers.", "Vider", "faire:x")]


class TestDisques(Ecran):
    def setUp(self):
        super().setUp()
        self.disques, self.pese = [SSD, MUET], threading.Event()
        self.resultat = Resultat("Tes disques vont bien", IDEES, "Rien n'est effacé.")
        self.pesees, self.vus = [], []
        self.addCleanup(self.pese.set)
        lecteurs = [Disque("C", "Windows", 60 * GO, 465 * GO), Disque("D", "", 300 * GO, 931 * GO), Disque("E", "Photos", 300 * GO, 931 * GO)]
        for ou, nom, faux in ((sante, "lire", lambda: list(self.disques)), (espace, "verifier", self.peser), (espace, "disques", lambda: lecteurs), (espace, "lettres", lambda: list("CDE"))):
            mock.patch.object(ou, nom, faux).start()

    def peser(self, etats):
        self.pesees.append(etats)
        self.pese.wait(10)
        if isinstance(self.resultat, Exception):
            raise self.resultat
        return self.resultat._replace(barres=espace.anneaux(espace.disques()))

    def page(self):
        p = PageDisques(self.racine, self.app, self.vus.append)
        p.pack(fill="both", expand=True)
        self.racine.update()
        p.montrer()
        self.racine.update()
        return p

    def textes(self, ou):
        return [x["text"] for x in self.dedans(ou, tk.Label)]

    def grands(self, p):
        """Ce que montrent les rangées de chiffres."""
        return [[toile.itemcget(i, "text") for i in toile.find_all()] for toile in self.dedans(p, Chiffres)]

    def finie(self):
        p = self.page()
        self.pese.set()
        self.attendre(lambda: not p.en_cours)
        self.racine.update()
        return p

    def test_une_lecture_a_la_fois(self):
        """La bulle d'alerte ouvre la fenêtre et cet écran : deux demandes d'un coup, une seule lecture. Les ouvertures suivantes relisent."""
        p = self.finie()
        lues, lire = [], sante.lire
        with mock.patch.object(sante, "lire", lambda: (time.sleep(0.05), lues.append(1), lire())[2]):
            for fois in (1, 2):
                p.montrer()
                p.montrer()
                self.attendre(lambda: not p.lecture)
                self.assertEqual((len(lues), len(self.vus)), (fois, fois + 1))

    def test_rouvert_pendant_la_pesee(self):
        """La santé se relit sans attendre que les dossiers soient pesés ; si elle a changé, ils le sont une deuxième fois, avec elle."""
        p = self.page()
        self.attendre(lambda: p.fiches)
        self.disques = [SSD._replace(alerte=True), MUET]
        p.montrer()
        self.attendre(lambda: p.fiches[0][1].etat == GRAVE)
        self.assertEqual((p.en_cours, len(self.vus)), (True, 2))
        self.pese.set()
        self.attendre(lambda: not p.en_cours)
        self.assertEqual([x["C"] for x in self.pesees], [BIEN, GRAVE])

    def test_disque_qui_ne_repond_plus(self):
        """La lecture échoue : la suivante a lieu quand même."""
        p = self.finie()
        with mock.patch.object(sante, "lire", side_effect=OSError), mock.patch.object(threading, "excepthook"):
            p.montrer()
            self.attendre(lambda: not p.lecture)
        self.assertEqual(len(self.vus), 1)
        p.montrer()
        self.attendre(lambda: len(self.vus) == 2)

    def test_la_sante_d_abord(self):
        """Elle se lit en un instant : elle s'affiche sans attendre que les dossiers soient pesés."""
        p = self.page()
        premiere = p.silhouette
        self.assertEqual(len(premiere.find_withtag("rond")), 3)
        self.attendre(lambda: p.fiches)
        self.racine.update()
        self.assertTrue(p.en_cours)
        self.assertFalse(premiere.winfo_exists())
        self.assertIn("Crucial P3", self.textes(p.zone.contenu))
        self.assertEqual([[s.nom for s, _ in x] for x in self.vus], [["Crucial P3", "Elements"]])  # plus besoin de bulle
        self.assertEqual(len(p.ronds), 3)
        self.assertTrue(p.silhouette.winfo_ismapped())
        self.assertFalse(p.silhouette.find_withtag("rond"))
        self.assertGreater(p.silhouette.winfo_rooty(), p.bloc.winfo_rooty() + p.bloc.winfo_height())
        self.assertEqual(self.pesees, [{"C": BIEN, "D": NEUTRE}])
        self.pese.set()
        self.attendre(lambda: not p.en_cours)
        self.assertIsNone(p.silhouette)
        self.assertEqual((p.champ.titre["text"], p.champ.etat), ("Tes disques vont bien", "ok"))
        textes = self.textes(p.zone.contenu)
        self.assertEqual(textes.count("Crucial P3"), 1)
        self.assertLess(textes.index("Santé de tes disques"), textes.index("Idées pour libérer de la place"))

    def test_une_fiche(self):
        textes = self.textes(self.finie().bloc)
        self.assertEqual(textes[:6], ["Santé de tes disques", "v", "Crucial P3", "SSD NVMe de 500 Go", "C:  Windows", "En bonne santé. À 10 h par jour, il en a encore pour environ 9 ans."])
        self.assertEqual(textes[7:], ["i", "Elements", "Disque USB de 1 To", "D:", "Branché en USB, il ne transmet rien de sa santé."])

    def test_ce_qui_ne_va_pas_avant_tout(self):
        self.disques = [SSD, VIEUX]
        self.resultat = Resultat("Un disque est à surveiller", [Ligne(A_VOIR, "Disque C: : 60 Go libres sur 465 Go", "La place commence à manquer."), *IDEES], "")
        p = self.finie()
        textes = self.textes(p.zone.contenu)
        voulus = ["La place commence à manquer.", "Santé de tes disques", "WD10EZEX", "Corbeille : 2,0 Go"]
        self.assertEqual([x for x in textes if x in voulus], voulus)
        self.assertIn("D:    E:  Photos", textes)
        self.assertEqual(self.pesees, [{"C": BIEN, "D": A_VOIR, "E": A_VOIR}])
        self.resultat = Resultat("", IDEES, "")
        self.assertEqual(p._etat(IDEES), "alerte")  # même sans autre souci, le titre prend la couleur du pire disque

    def test_rouverte(self):
        """Seule la santé est relue, et ce qu'on lisait ne bouge pas."""
        p = self.finie()
        p.zone.defiler(40)
        self.racine.update()
        place = p.zone.toile.yview()
        self.disques = [SSD._replace(temp=55), MUET]
        p.montrer()
        self.attendre(lambda: any("55" in x for x in self.grands(p)))
        self.racine.update()
        self.assertEqual((len(self.pesees), p.en_cours, p.zone.toile.yview()), (1, False, place))
        self.assertEqual(self.textes(p.zone.contenu).count("Santé de tes disques"), 1)
        # Un disque ne va plus comme avant : le titre doit suivre.
        self.disques = [SSD._replace(temp=75), MUET]
        p.montrer()
        self.attendre(lambda: len(self.pesees) == 2)
        self.assertEqual(self.pesees[1], {"C": A_VOIR, "D": NEUTRE})

    def test_verifier_encore(self):
        p = self.finie()
        self.pese.clear()
        self.disques = [SSD._replace(temp=48)]
        p.lancer()
        self.attendre(lambda: any("48" in x for x in self.grands(p)))
        self.assertTrue(p.en_cours)
        self.assertNotIn("Elements", self.textes(p.zone.contenu))
        self.assertIn("Corbeille : 2,0 Go", self.textes(p.zone.contenu))
        self.pese.set()
        self.attendre(lambda: not p.en_cours)

    def test_pesee_ratee(self):
        self.resultat = OSError("illisible")
        p = self.finie()
        self.assertEqual(p.champ.titre["text"], "La vérification a échoué")
        self.assertIn("Crucial P3", self.textes(p.zone.contenu))
        self.assertIsNone(p.silhouette)

    def test_aucun_disque_lisible(self):
        self.disques = []
        textes = self.textes(self.finie().zone.contenu)
        self.assertFalse([x for x in textes if x.startswith("Santé")])
        self.assertIn("Corbeille : 2,0 Go", textes)

    def test_chiffres(self):
        """D'un disque à l'autre, les colonnes tombent les unes sous les autres. Rien ne se recouvre, même à l'étroit."""
        longue = [Case("En service depuis", "sept. 2023", precision="d'après ses fichiers"), Case("Allumé", "112\u202f521", "h", "soit 4\u202f688 jours"), Case("Température", "41", "°C", "jamais trop chaud", True), Case("Écrit", "1\u202f412", "To", "202 Go par jour"), Case("Vie restante", "100", "%", "de la durée prévue")]
        a, b = (Chiffres(self.racine, self.app, x) for x in (longue, longue[:2]))
        for x in (a, b):
            x.place(x=0, y=0, width=800)
        self.racine.update()
        self.assertEqual([a.coords(i) for i in a.find_all()[:8]], [b.coords(i) for i in b.find_all()])
        self.assertEqual((a["height"], b["height"]), (a["height"],) * 2)
        self.assertEqual([a.itemcget(i, "fill") for i in a.find_all()[1::4]], [dessin.COULEURS["alerte" if x.alerte else "texte"] for x in longue])
        hauteurs = []
        for largeur in (800, 640, 400, 130, 60):
            a.place(width=largeur)
            self.racine.update()
            hauteurs.append(int(a["height"]))
            boites = [a.bbox(i) for i in a.find_all() if a.itemcget(i, "text")]
            for i, x in enumerate(boites):
                self.assertLessEqual(x[3], hauteurs[-1])
                for y in boites[i + 1 :]:
                    self.assertFalse(x[0] < y[2] - 1 and y[0] < x[2] - 1 and x[1] < y[3] - 8 and y[1] < x[3] - 8, (largeur, x, y))
        self.assertEqual(hauteurs[0], hauteurs[1])
        self.assertLess(hauteurs[1], hauteurs[2])
        self.assertEqual(hauteurs[3], hauteurs[4])


if __name__ == "__main__":
    unittest.main()
