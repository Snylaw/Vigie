import threading
import time
import tkinter as tk
import tkinter.font
import unittest
from unittest import mock

import dessin
import details
import espace
import mouvement
import page_disques
import sante
from details import Compteur, Details, Info
from espace import A_VOIR, BIEN, GO, GRAVE, NEUTRE, Disque, Ligne
from page_disques import CarteDisque, Chiffres, Dossier, Infos, PageDisques, Recuperer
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
        for ou, nom, faux in ((sante, "lire", lambda: list(self.disques)), (espace, "verifier", self.peser), (espace, "disques", lambda: lecteurs)):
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

    def test_le_haut_se_cache_quand_on_descend(self):
        self.resultat = Resultat("Tes disques vont bien", IDEES + [Ligne(None, "Ce qui prend le plus de place sur C:"), *[Ligne(NEUTRE, f"Dossier {i} : 2,0 Go", "") for i in range(30)]], "")
        p = self.finie()
        for cran, cachee in ((-4, True), (1, False)):
            p.zone.molette(cran)
            mouvement.tout_finir(p)
            self.racine.update()
            self.assertEqual((p.entete_cachee, p.corps.winfo_y() == 0), (cachee, cachee))

    def test_rien_ne_guette_hors_champ_ni_ecran_quitte(self):
        self.resultat = Resultat("Tes disques vont bien", [Ligne(None, "Ce qui prend le plus de place sur C:"), *[Ligne(NEUTRE, f"Dossier {i} : 2,0 Go", "") for i in range(30)]], "")
        mock.patch.object(page_disques, "animations", lambda: True).start()
        p = self.finie()
        self.attendre(lambda: p.guet is None)  # ce qui est en bas de page attend le défilement, sans minuterie
        bas = list(p._montants())
        self.assertFalse(all(x.venue for x in bas))
        p.zone.toile.yview_moveto(1)
        self.attendre(lambda: p.guet is None and any(x.venue for x in bas if x.winfo_rooty() > p.winfo_rooty() + p.winfo_height() // 2))
        p.dessous = True
        p.partir()
        self.attendre(lambda: p.guet is None)

    def cartes(self, p):
        return self.dedans(p.bloc, CarteDisque)

    def choisir(self, p, rang):
        """Comme un clic sur la carte de ce disque."""
        self.touche(self.cartes(p)[rang], "<Return>")
        self.racine.update()

    def boutons(self, p):
        """Ceux qui montrent les détails du disque choisi."""
        return [x for x in self.dedans(p.bloc, tk.Button) if "les détails" in x["text"]]

    def detailler(self, p):
        self.boutons(p)[0].invoke()
        self.racine.update()

    def noms(self, p):
        return [x.disque.nom for x in self.cartes(p)]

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
        self.assertEqual((p.en_cours, len(self.vus)), (True, 0))  # le cercle est encore seul : rien n'a été vu
        self.pese.set()
        self.attendre(lambda: not p.en_cours)
        self.assertEqual(([x["C"] for x in self.pesees], len(self.vus)), ([BIEN, GRAVE], 1))

    def test_disque_qui_ne_repond_plus(self):
        """La lecture échoue : la suivante a lieu quand même."""
        p = self.finie()
        with mock.patch.object(sante, "lire", side_effect=OSError), mock.patch.object(threading, "excepthook"):
            p.montrer()
            self.attendre(lambda: not p.lecture)
        self.assertEqual(len(self.vus), 1)
        p.montrer()
        self.attendre(lambda: len(self.vus) == 2)

    def test_le_cercle_puis_tout(self):
        """La santé se lit en un instant, mais ne s'affiche qu'avec le reste : une page à moitié remplie paraît encore en train de charger."""
        p = self.page()
        cercle = p.progres
        self.attendre(lambda: p.fiches)
        self.racine.update()
        self.assertTrue(p.en_cours)
        self.assertIs(p.progres, cercle)
        self.assertTrue(cercle.winfo_ismapped())
        self.assertEqual((p.zone.contenu.winfo_children(), self.vus), ([], []))
        self.assertEqual(self.pesees, [{"C": BIEN, "D": NEUTRE}])
        self.pese.set()
        self.attendre(lambda: not p.en_cours)
        self.assertIsNone(p.progres)
        self.assertEqual([[s.nom for s, _ in x] for x in self.vus], [["Crucial P3", "Elements"]])  # plus besoin de bulle
        self.assertEqual((p.champ.titre["text"], p.champ.etat), ("Tes disques vont bien", "ok"))
        self.assertEqual(self.noms(p), ["Crucial P3", "Elements"])
        textes = self.textes(p.zone.contenu)
        self.assertIn("Corbeille", textes)  # tout est sur la même page
        self.assertIn("2,0 Go", textes)

    def test_une_fiche(self):
        p = self.finie()
        ssd, usb = self.cartes(p)
        self.assertEqual([x for x in ssd.ecrits() if x in ("Crucial P3", "En bonne santé", "C:  Windows")], ["Crucial P3", "En bonne santé", "C:  Windows"])
        self.assertIn("Santé inconnue", usb.ecrits())
        self.assertEqual((ssd.choisie, usb.choisie), (True, False))  # celui de Windows
        # Ses chiffres se voient sans un clic ; le reste attend dans les détails.
        self.assertTrue(self.dedans(p.bloc, Chiffres)[0].winfo_ismapped())
        infos = self.dedans(p.bloc, Infos)
        self.assertFalse(any(x.winfo_ismapped() for x in infos))
        self.detailler(p)
        self.assertTrue(all(x.winfo_ismapped() for x in infos))
        self.detailler(p)
        self.assertFalse(any(x.winfo_ismapped() for x in infos))
        self.choisir(p, 1)
        self.assertEqual((ssd.choisie, usb.choisie), (False, True))
        self.assertIn("Branché en USB, il ne transmet rien de sa santé.", self.textes(p.bloc))
        self.assertEqual(self.dedans(p.bloc, Chiffres), [])

    def test_bouton_d_une_idee_survolee(self):
        """Ses coins prennent le fond de la tuile qui s'éclaire."""
        p = self.finie()
        [tuile] = self.dedans(p.recuperer, dessin.Panneau)
        [bouton] = self.dedans(tuile, tk.Button)
        photo = lambda: bouton.photo.get(0, 0)
        avant = photo()
        tuile.teindre(dessin.COULEURS["survol"])
        self.assertNotEqual(photo(), avant)

    def test_remplissages(self):
        """Rien ne se remplit hors de vue ; au retour sur l'écran, tout recommence."""
        self.racine.geometry("900x300")
        with mock.patch.object(page_disques, "animations", lambda: True):
            p = self.finie()
            [carte, _] = self.cartes(p)
            self.racine.update()
            self.assertFalse(carte.venue)  # sous la ligne de flottaison
            p.zone.defiler(carte.winfo_rooty() - p.zone.contenu.winfo_rooty())
            self.attendre(lambda: carte.venue)
            p.partir()
            self.assertEqual((carte.venue, carte.monte), (False, 0.0))
            self.attendre(lambda: carte.venue)

    def test_le_menu_peut_se_plier(self):
        """Chaque dessin de la page sait dire comment suivre le menu."""
        p = self.finie()
        places = mouvement._releve(p)
        dessins = [x for x in places if isinstance(x, page_disques.Montant)]
        self.assertTrue(dessins)
        for x in dessins:
            mouvement._Piece(x, None, [places[x], places[x]], (0, 0, 2000, 2000))

    def test_quatre_disques(self):
        """En carré, et les deux colonnes prennent toute la largeur."""
        self.disques = [SSD._replace(numero=i, nom=f"Disque {i}") for i in range(4)]
        self.racine.geometry("900x700")
        p = self.finie()
        a, b, c, _ = self.cartes(p)
        self.assertEqual((a.winfo_y(), c.winfo_x()), (b.winfo_y(), a.winfo_x()))
        self.assertGreater(a.winfo_width() + b.winfo_width(), p.bloc.winfo_width() - self.app.px(20))

    def test_recuperer(self):
        """En tête, en grand ; les idées dessous, en cartes."""
        idees = [Ligne(None, "Idées pour libérer de la place")] + [Ligne(NEUTRE, f"Idée {i} : {9 - i} Go", "Des fichiers.", "Vider", "faire:x") for i in range(6)]
        self.resultat = Resultat("", idees, "Jusqu'à 39 Go à récupérer. Rien n'est effacé sans ta confirmation.")
        p = self.finie()
        [barre] = self.dedans(p.zone.contenu, Recuperer)
        ecrits = [barre.itemcget(i, "text") for i in barre.find_all() if barre.type(i) == "text"]
        self.assertEqual(ecrits[:2], ["39 Go", "à récupérer"])
        # Le haut des chiffres n'est pas rogné : leurs 0,7 em tiennent au-dessus de la ligne d'écriture.
        base = barre.coords(barre.find_all()[0])[1] - tkinter.font.Font(font=dessin.chiffre(32)).metrics("descent")
        self.assertGreaterEqual(base, 0.7 * self.racine.winfo_fpixels("32p"))
        self.assertEqual(sum(x.winfo_ismapped() for x in self.dedans(p.recuperer, tk.Label) if x["text"].startswith("Idée ")), 6)  # toutes, sans clic

    def test_idees_de_front(self):
        """Quatre sur une ligne ; deux quand la fenêtre est étroite."""
        self.resultat = Resultat("", [Ligne(None, "Idées pour libérer de la place")] + [Ligne(NEUTRE, f"Idée {i} : {9 - i} Go", "Une explication assez longue pour passer à la ligne plusieurs fois.", "Vider", "faire:x") for i in range(4)], "")
        for large, rangs in ((1000, 1), (560, 2)):
            self.racine.geometry(f"{self.app.px(large)}x700")
            p = self.finie()
            tuiles = self.dedans(p.recuperer, dessin.Panneau)
            self.assertEqual(len({x.winfo_y() for x in tuiles}), rangs, large)
            self.assertLessEqual(max(x.winfo_x() + x.winfo_width() for x in tuiles), p.recuperer.winfo_width())
            p.destroy()

    def test_les_idees_comptees_d_abord(self):
        """Ce qu'on trie soi-même n'est pas dans le grand chiffre : ça vient après."""
        self.resultat = Resultat("", [Ligne(None, "Idées pour libérer de la place"), Ligne(NEUTRE, "Téléchargements : 500 Go", "À trier."), Ligne(NEUTRE, "Corbeille : 2,0 Go", "Jetés."), Ligne(NEUTRE, "Cache : 1,0 Go", "Ancien.")], "")
        p = self.finie()
        noms = [x for x in self.textes(p.recuperer) if x in ("Téléchargements", "Corbeille", "Cache")]
        self.assertEqual(noms, ["Corbeille", "Cache", "Téléchargements"])

    def test_beaucoup_de_lecteurs_ou_aucun(self):
        lettres = "CDEGH"
        self.disques = [SSD._replace(lettres=lettres), MUET._replace(lettres="")]
        lecteurs = [Disque(x, "Jeux", 60 * GO, 465 * GO) for x in lettres]
        with mock.patch.object(espace, "disques", lambda: lecteurs):
            p = self.finie()
        plein, vide = self.cartes(p)
        self.assertEqual(sum("60 Go libres" == x for x in plein.ecrits()), 5)  # une barre chacun, pas cinq anneaux serrés
        self.assertIn("Pas de lettre : Windows\nne l'ouvre pas.", vide.ecrits())
        self.assertEqual(plein.winfo_height(), vide.winfo_height())
        self.assertGreater(plein.winfo_height(), self.app.px(CarteDisque.HAUT))

    def test_gros_dossiers_du_disque_choisi(self):
        gros = [Ligne(None, "Ce qui prend le plus de place sur C:"), Ligne(NEUTRE, "Jeux : 90 Go", "Dans C:."), Ligne(NEUTRE, "Films : 45 Go", "Dans C:."), Ligne(None, "Ce qui prend le plus de place sur D:"), Ligne(NEUTRE, "Photos : 50 Go", "Dans D:.")]
        self.resultat = Resultat("", [*IDEES, *gros], "")
        p = self.finie()
        vus = lambda: [(x.nom, x.part) for x in self.dedans(p.bloc, Dossier)]
        self.assertEqual(vus(), [("Jeux", 1.0), ("Films", 0.5)])
        self.choisir(p, 1)  # le disque USB porte D:
        self.assertEqual(vus(), [("Photos", 1.0)])

    def test_ce_qui_ne_va_pas_avant_tout(self):
        self.disques = [SSD, VIEUX]
        self.resultat = Resultat("Un disque est à surveiller", [Ligne(A_VOIR, "Disque C: : 60 Go libres sur 465 Go", "La place commence à manquer."), *IDEES], "")
        p = self.finie()
        textes = self.textes(p.zone.contenu)
        self.assertLess(textes.index("La place commence à manquer."), textes.index("Corbeille"))
        self.assertEqual([x.choisie for x in self.cartes(p)], [False, True])  # celui qui ne va pas est choisi d'emblée
        self.assertIn("D:", "".join(self.cartes(p)[1].ecrits()))
        self.assertEqual(self.pesees, [{"C": BIEN, "D": A_VOIR, "E": A_VOIR}])
        self.resultat = Resultat("", IDEES, "")
        self.assertEqual(p._etat(IDEES), "alerte")  # même sans autre souci, le titre prend la couleur du pire disque

    def test_rouverte(self):
        """Seule la santé est relue, et ce qu'on lisait ne bouge pas."""
        self.racine.geometry("900x300")  # assez basse pour défiler
        p = self.finie()
        self.detailler(p)
        p.zone.defiler(40)
        self.racine.update()
        place = p.zone.toile.yview()
        self.assertGreater(place[0], 0)
        self.disques = [SSD._replace(temp=55), MUET]
        p.montrer()
        self.attendre(lambda: any("55" in x for x in self.grands(p)))
        self.racine.update()
        self.assertEqual((len(self.pesees), p.en_cours, p.zone.toile.yview()), (1, False, place))
        self.assertEqual(self.noms(p).count("Crucial P3"), 1)
        # Un disque ne va plus comme avant : le titre doit suivre.
        self.disques = [SSD._replace(temp=75), MUET]
        p.montrer()
        self.attendre(lambda: len(self.pesees) == 2)
        self.assertEqual(self.pesees[1], {"C": A_VOIR, "D": NEUTRE})

    def test_verifier_encore(self):
        p = self.finie()
        self.detailler(p)
        self.pese.clear()
        self.disques = [SSD._replace(temp=48)]
        p.bouton.invoke()
        self.attendre(lambda: any("48" in x for x in self.grands(p)))
        self.assertTrue(p.en_cours)
        self.assertEqual(self.noms(p), ["Crucial P3"])
        self.assertIn("Corbeille", self.textes(p.zone.contenu))
        self.pese.set()
        self.attendre(lambda: not p.en_cours)

    def test_pesee_ratee(self):
        self.resultat = OSError("illisible")
        p = self.finie()
        self.assertEqual(p.champ.titre["text"], "La vérification a échoué")
        self.assertIn("Crucial P3", self.noms(p))
        self.assertIsNone(p.progres)

    def test_aucun_disque_lisible(self):
        self.disques = []
        p = self.finie()
        self.assertEqual(self.cartes(p), [])
        self.assertIn("Corbeille", self.textes(p.zone.contenu))

    def test_toutes_ses_infos(self):
        """Repliées au départ, et rien n'est dessiné. Une fois ouvertes, elles le restent quand la santé est relue ; le numéro de série, lui, se recache."""
        self.disques = [SSD._replace(numero=0), SSD._replace(numero=1, nom="Autre"), MUET]
        lire = lambda s: Details(QUI, COMPTEURS, "Une explication.")
        with mock.patch.object(details, "lire", lire):
            p = self.finie()
            infos = self.dedans(p.bloc, Infos)
            self.assertEqual((len(self.boutons(p)), [len(x.find_all()) for x in infos]), (1, [0]))  # du disque choisi seulement
            self.detailler(p)
            self.assertEqual(p.ouverts, {0})
            ecrits = lambda x: [x.itemcget(i, "text") for i in x.find_all() if x.type(i) == "text"]
            self.assertCountEqual(ecrits(infos[0]), ["Modèle", "CT500P3SSD8", "Numéro de série", Infos.CACHE, "Fonctions", QUI[2].valeur, "N°", "Compteur", "Valeur", "Une explication."] + [y for x in COMPTEURS for y in (f"{x.numero:02X}", x.nom, x.valeur)])
            self.assertEqual([infos[0].itemcget(i, "fill") for i in infos[0].find_all() if infos[0].type(i) == "text" and infos[0].itemcget(i, "text") == "72 °C"], [dessin.COULEURS["alerte"]])
            self.touche(infos[0].lien, "<Return>")
            self.assertEqual((infos[0].lien["text"], "SERIE123" in ecrits(infos[0]), Infos.CACHE in ecrits(infos[0])), ("Masquer", True, False))
            self.touche(infos[0].lien, "<Return>")
            self.assertEqual((infos[0].lien["text"], "SERIE123" in ecrits(infos[0])), ("Afficher", False))
            infos[0]._devoiler()
            p.montrer()
            self.attendre(lambda: not p.lecture)
            self.racine.update()
            [infos] = self.dedans(p.bloc, Infos)
            self.assertTrue(infos.winfo_ismapped())  # laissées ouvertes, elles le restent
            self.detailler(p)
            self.assertEqual((infos.winfo_ismapped(), p.ouverts), (0, set()))
            self.assertIn(Infos.CACHE, ecrits(infos))
            self.assertNotIn("SERIE123", "".join(ecrits(infos)))

    def test_infos_en_panne(self):
        """Un disque qui répond de travers garde sa carte. Celui qui n'a rien à dire n'a rien à déplier."""
        self.disques = [SSD._replace(numero=0), MUET._replace(numero=1)]
        with mock.patch.object(details, "lire", lambda s: Details([], [], "") if s.nom == MUET.nom else 1 / 0):
            p = self.finie()
            [infos] = self.dedans(p.bloc, Infos)
            self.detailler(p)
            self.assertEqual([infos.itemcget(i, "text") for i in infos.find_all()], ["Erreur", "ZeroDivisionError : division by zero"])
            self.choisir(p, 1)
            self.assertEqual(self.boutons(p), [])
        self.assertEqual(self.noms(p), [SSD.nom, MUET.nom])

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
