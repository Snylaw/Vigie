import threading
import time
import tkinter as tk
import unittest
from unittest import mock

import dessin
import details
import espace
import sante
from details import Compteur, Details, Info
from espace import A_VOIR, BIEN, GO, GRAVE, NEUTRE, Disque, Ligne
from page_disques import Chiffres, Infos, PageDisques
from page_liste import Titre
from pilotes import Resultat
from sante import DUR, NVME, USB, Case, Sante
from test_page_liste import Ecran

SSD = Sante(NVME, "Crucial P3", 500 * 10**9, "C", time.time() - 900 * 86400, 79, 9000, 33 * 10**12, 18 * 10**12, 1300, 17, 41, 0, 100, 0)
VIEUX = Sante(DUR, "WD10EZEX", 10**12, "DE", secteurs=24, heures=41000)
COMPTEURS = [Compteur(1, "Alerte critique", "Aucune"), Compteur(2, "Température", "72 °C", True), Compteur(0x0F, "Entrées du journal d'erreurs", "675")]
NOTES = [Compteur(9, "Heures allumé", "4\u202f200 h", False, 100, 100), Compteur(0xA7, "Blocs défectueux d'origine, par puce", "1\u202f234\u202f567", False, 253, 253), Compteur(0xA5, "Un compteur au nom bien trop long pour tenir sur une seule ligne du tableau", "001B02E80292", True, 1, 1)]
QUI = [Info("Modèle", "CT500P3SSD8"), Info("Numéro de série", "SERIE123", True), Info("Fonctions", "S.M.A.R.T., NCQ, TRIM, DevSleep, cache d'écriture, économie d'énergie")]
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

    def test_toutes_ses_infos(self):
        """Repliées au départ, et rien n'est dessiné. Une fois ouvertes, elles le restent quand la santé est relue ; le numéro de série, lui, se recache."""
        self.disques = [SSD._replace(numero=0), SSD._replace(numero=1, nom="Autre"), MUET]
        lire = lambda s: Details(QUI, COMPTEURS, "Une explication.")
        with mock.patch.object(details, "lire", lire):
            p = self.finie()
            titres, infos = self.dedans(p.bloc, Titre), self.dedans(p.bloc, Infos)
            self.assertEqual(([x.cle for x in titres], [len(x.find_all()) for x in infos]), ([0, 1], [0, 0]))  # le disque USB sans numéro n'en a pas
            titres[0].basculer()
            self.racine.update()
            ecrits = lambda x: [x.itemcget(i, "text") for i in x.find_all() if x.type(i) == "text"]
            self.assertCountEqual(ecrits(infos[0]), ["Modèle", "CT500P3SSD8", "Numéro de série", Infos.CACHE, "Fonctions", QUI[2].valeur, "N°", "Compteur", "Valeur", "Une explication."] + [y for x in COMPTEURS for y in (f"{x.numero:02X}", x.nom, x.valeur)])
            self.assertEqual([infos[0].itemcget(i, "fill") for i in infos[0].find_all() if infos[0].type(i) == "text" and infos[0].itemcget(i, "text") == "72 °C"], [dessin.COULEURS["alerte"]])
            self.assertFalse(infos[1].winfo_ismapped())
            self.touche(infos[0].lien, "<Return>")
            self.assertEqual((infos[0].lien["text"], "SERIE123" in ecrits(infos[0]), Infos.CACHE in ecrits(infos[0])), ("Masquer", True, False))
            self.touche(infos[0].lien, "<Return>")
            self.assertEqual((infos[0].lien["text"], "SERIE123" in ecrits(infos[0])), ("Afficher", False))
            infos[0]._devoiler()
            p.montrer()
            self.attendre(lambda: not p.lecture)
            self.racine.update()
            infos = self.dedans(p.bloc, Infos)
            self.assertEqual([x.winfo_ismapped() for x in infos], [1, 0])
            self.dedans(p.bloc, Titre)[0].basculer()
            self.racine.update()
            self.assertEqual(([x.winfo_ismapped() for x in infos], p.ouverts), ([0, 0], set()))
            self.assertIn(Infos.CACHE, ecrits(infos[0]))
            self.assertNotIn("SERIE123", "".join(ecrits(infos[0])))

    def test_infos_en_panne(self):
        """Un disque qui répond de travers garde sa fiche. Celui qui n'a rien à dire n'a pas de titre à déplier."""
        self.disques = [SSD._replace(numero=0), MUET._replace(numero=1)]
        with mock.patch.object(details, "lire", lambda s: Details([], [], "") if s.nom == MUET.nom else 1 / 0):
            p = self.finie()
            [titre], [infos] = self.dedans(p.bloc, Titre), self.dedans(p.bloc, Infos)
            titre.basculer()
            self.racine.update()
        self.assertEqual([infos.itemcget(i, "text") for i in infos.find_all()], ["Erreur", "ZeroDivisionError : division by zero"])
        self.assertLessEqual({SSD.nom, MUET.nom}, set(self.textes(p.bloc)))

    def test_infos_a_l_etroit(self):
        """Rien ne se recouvre ni ne dépasse, avec ou sans les notes, du plus large au plus étroit que permet la fenêtre."""
        for compteurs in (NOTES, COMPTEURS, []):
            x = Infos(self.racine, self.app, Details(QUI, compteurs, "Une explication assez longue pour devoir passer à la ligne quand la place manque, ce qui arrive vite." if compteurs else ""))
            x.place(x=0, y=0)
            hauteurs = []
            for largeur in (1400, 800, 640, 520):
                x.place(width=largeur)
                self.racine.update()
                hauteurs.append(int(x["height"]))
                boites = [(x.bbox(i), x.itemcget(i, "text") if x.type(i) == "text" else "") for i in x.find_all() if x.type(i) != "line"]
                self.assertEqual(len(boites), 2 * len(QUI) + 1 + (len(compteurs) * (5 if compteurs is NOTES else 3) + (5 if compteurs is NOTES else 3) + 1 if compteurs else 0))
                for i, (a, texte) in enumerate(boites):
                    self.assertTrue(0 <= a[0] + 1 and a[2] <= largeur + 1 and a[3] <= hauteurs[-1] + 1, (largeur, a, texte))
                    for b, autre in boites[i + 1 :]:
                        self.assertFalse(a[0] < b[2] - 2 and b[0] < a[2] - 2 and a[1] < b[3] - 2 and b[1] < a[3] - 2, (largeur, texte, autre))
            self.assertEqual(hauteurs, sorted(hauteurs))
            x.destroy()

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
