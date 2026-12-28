"""La page Config : le plan, les blocs du volet et le bas de page. Le PC et les jeux sont inventés, et aucun navigateur ne s'ouvre."""

import tempfile
import threading
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import atelier
import dessin
import page_config
from atelier import Carte, Ligne
from page_config import AU_CLAVIER, FORMES, LaRecherche, LeLien, PageConfig, UneCarte, UneLigne
from test_configurateur import PCS
from test_page_liste import Ecran
from test_pieces import CATALOGUE

X3D = "Ryzen 7 9800X3D"
CENTRES = {"cpu": (74, 74), "gpu": (130, 190), "ram": (162, 70), "cm": (24, 254), "ssd": (60, 230), "psu": (40, 320), "ven": (74, 147), "boi": (228, 250)}


class Base(Ecran):
    def setUp(self):
        super().setUp()
        self.app.dossier = Path(self.enterContext(tempfile.TemporaryDirectory()))
        mock.patch.multiple(page_config, GUETTER_MS=5, LONG_MS=60, FRAPPE_MS=20, PRIX_MS=5).start()
        self.adresses = mock.patch.object(page_config.os, "startfile", create=True).start()
        self.lectures, self.libre = [], threading.Event()
        self.libre.set()
        self.addCleanup(self.libre.set)
        self.prix = []  # une réponse par demande de prix plus récents

    def lire(self, dossier):
        self.lectures.append(dossier)
        self.libre.wait(5)
        if isinstance(self.pc, Exception):
            raise self.pc
        return CATALOGUE, *self.pc

    def ouvrir(self, nom="am4 au bout", largeur=900, hauteur=700):
        self.racine.geometry(f"{largeur}x{hauteur}+-9000+0")
        self.pc = PCS[nom][:2]
        atelier.ecrire(self.app.dossier, {"infos": PCS[nom][2], "configs": [], "choix": {}})
        self.p = PageConfig(self.racine, self.app, self.lire, lambda: self.prix.pop(0) if self.prix else False)
        self.p.pack(fill="both", expand=True)
        self.racine.update()
        self.p.montrer()
        self.attendre(lambda: self.p.atelier)
        self.racine.update()
        return self.p

    def cliquer(self, cle):
        """Sur cette pièce du plan."""
        x, y = (round(v * self.p.plan.e) for v in CENTRES[cle])
        self.p.plan.event_generate("<Motion>", x=x, y=y)
        self.p.plan.event_generate("<Button-1>", x=x, y=y)
        self.racine.update()

    def bloc(self, nom):
        return next(b for b in self.p.zone.blocs if isinstance(b.bloc, (Carte, Ligne)) and b.bloc.nom.startswith(nom))

    def presser(self, widget, evenement="<Button-1>"):
        """Un clic, ou une touche : celle-ci sans prendre le clavier à personne."""
        if evenement == "<Button-1>":
            widget.event_generate(evenement)
        else:
            self.touche(widget, evenement)
        self.racine.update()

    def au_clavier(self, widget):
        """Comme si Tab venait de l'atteindre."""
        mock.patch.object(tk.Misc, "focus_get", lambda _: widget if widget.winfo_exists() else None).start()
        widget.event_generate("<FocusIn>")
        self.racine.update()

    def mots(self, canevas):
        return [canevas.itemcget(x, "text") for x in canevas.find_all() if canevas.type(x) == "text"]


class TestOuverture(Base):
    def test_remplie(self):
        p = self.ouvrir()
        self.assertEqual(p.champ.titre["text"], "Ton processeur freine ROB RUN")
        self.assertEqual([type(b) for b in p.zone.blocs[1:4]], [UneCarte] * 3)
        self.assertIn("5800X3D", self.mots(p.plan))
        self.assertEqual(p.total.prix["text"], "0\u00a0€")
        self.assertFalse(p.total.garder.winfo_ismapped() or p.total.zero.winfo_ismapped())
        self.assertIsNone(p.progres)

    def test_attente(self):
        self.pc = PCS["am4 au bout"][:2]
        self.libre.clear()
        p = self.p = PageConfig(self.racine, self.app, self.lire, lambda: False)
        p.pack(fill="both", expand=True)
        p.montrer()
        self.attendre(lambda: p.progres)
        self.assertEqual((p.champ.titre["text"], p.progres.titre), ("", "Vérification en cours…"))
        p.montrer()  # un deuxième clic sur le menu ne relance rien
        self.libre.set()
        self.attendre(lambda: p.atelier)
        self.assertEqual((p.progres, len(self.lectures)), (None, 1))

    def test_pc_illisible(self):
        self.pc = OSError("table du BIOS absente")
        p = self.p = PageConfig(self.racine, self.app, self.lire, lambda: False)
        p.pack(fill="both", expand=True)
        p.montrer()
        self.attendre(lambda: not p.en_cours)
        self.assertEqual((p.champ.titre["text"], p.champ.detail["text"]), ("Vigie n'a pas pu lire ton PC", "OSError : table du BIOS absente"))
        self.pc = PCS["am4 au bout"][:2]
        p.montrer()
        self.attendre(lambda: p.atelier)

    def test_quitter_puis_revenir(self):
        p = self.ouvrir()
        self.cliquer("gpu")
        p.agir(("choisir", "cpu", X3D))
        p.liberer()
        self.assertEqual((p.atelier, p.zone.blocs, p.plan.photo, p.zone.plaques), (None, [], None, {}))
        self.assertEqual(p.zone.contenu.winfo_children(), [])
        p.liberer()
        self.libre.clear()
        p.montrer()  # tout de suite, sans attendre la nouvelle lecture
        self.assertEqual((p.atelier.vue, p.atelier.choix), ("gpu", {"cpu": X3D}))
        self.assertEqual(p.zone.blocs[0].bloc.titre, "Carte graphique")
        self.assertIn("9800X3D", self.mots(p.plan))
        avant = p.atelier
        self.libre.set()
        self.attendre(lambda: not p.en_cours)
        self.assertIs(p.atelier, avant)  # rien n'a changé : la page ne se refait pas

    def test_revenir_apres_une_partie(self):
        p = self.ouvrir("gtx 1060")
        p.liberer()
        pc, jeux = self.pc
        self.pc = pc, [jeux[1]]
        p.montrer()
        self.attendre(lambda: not p.en_cours)
        self.assertEqual(p.champ.titre["text"], "Rien ne freine tes jeux")

    def test_quittee_pendant_la_lecture(self):
        self.pc = PCS["am4 au bout"][:2]
        self.libre.clear()
        p = self.p = PageConfig(self.racine, self.app, self.lire, lambda: False)
        p.pack(fill="both", expand=True)
        p.montrer()
        p.liberer()
        self.libre.set()
        self.attendre(lambda: not p.en_cours)
        self.assertIsNone(p.atelier)

    def test_prix_plus_recents(self):
        self.prix = [True]
        p = self.ouvrir()
        self.attendre(lambda: len(self.lectures) == 2 and not p.en_cours)  # repris, donc relu
        self.prix = [True]
        p.liberer()
        p.montrer()
        self.attendre(lambda: not p.en_cours)
        self.assertEqual((self.prix, len(self.lectures)), ([True], 3))  # une seule fois par jour


class TestPlan(Base):
    def test_chaque_piece_s_ouvre(self):
        p = self.ouvrir()
        for cle, titre in (("cpu", "Processeur"), ("gpu", "Carte graphique"), ("ram", "Mémoire"), ("cm", "Carte mère"), ("ssd", "Disques"), ("psu", "Alimentation"), ("ven", "Ventirad"), ("boi", "Boîtier")):
            with self.subTest(cle):
                self.cliquer(cle)
                self.assertEqual((p.atelier.vue, p.zone.blocs[0].bloc.titre), (cle, titre))
                self.assertEqual((p.plan.ouverte, p.plan.survole, str(p.plan["cursor"])), (cle, cle, "hand2"))
        self.cliquer("boi")  # un deuxième clic la referme
        self.assertEqual(p.zone.blocs[0].bloc.titre, "3 idées pour tes jeux")
        self.assertEqual(set(CENTRES), set(FORMES))

    def test_ou_l_on_clique(self):
        plan = self.ouvrir().plan
        coin = tuple(v * plan.e for v in (24, 24))  # dans le carré du processeur, hors de son cercle
        self.assertEqual(plan.sous(*coin), "cm")
        self.assertIsNone(plan.sous(-5, 10))
        self.assertIsNone(plan.sous(300 * plan.e, 10))

    def test_portable(self):
        plan = self.ouvrir("portable").plan
        self.assertEqual({plan.sous(*(v * plan.e for v in c)) for c in CENTRES.values()}, {"cpu", "gpu", "ram", "ssd", None})
        self.assertNotIn("Boîtier", self.mots(plan))
        self.assertLess(plan.winfo_reqheight(), 0.8 * 362 * plan.e)

    def test_couleurs(self):
        p = self.ouvrir()
        plan, e = p.plan, p.plan.e
        couleur = lambda x, y: "#%02x%02x%02x" % plan.photo.get(round(x * e), round(y * e))
        self.assertEqual(couleur(74, 30), dessin.COULEURS["alerte"])  # le premier trait du cadran : le processeur freine
        self.assertEqual(couleur(60, 176), dessin.COULEURS["rempli"])
        self.assertEqual(couleur(230, 176), dessin.COULEURS["carte"])  # la carte graphique ne sert qu'à 41 %
        p.agir(("choisir", "cpu", X3D))
        self.assertEqual(couleur(74, 100), dessin.COULEURS["texte"])
        p.agir(("zero",))
        self.assertEqual(couleur(74, 100), dessin.COULEURS["carte"])

    def test_carte_graphique_qui_freine(self):
        plan = self.ouvrir("gtx 1060").plan
        self.assertEqual("#%02x%02x%02x" % plan.photo.get(round(200 * plan.e), round(176 * plan.e)), dessin.COULEURS["chauffe"])

    def test_au_clavier(self):
        p = self.ouvrir()
        plan = p.plan
        self.au_clavier(plan)
        vues = []
        for _ in AU_CLAVIER:
            vues.append(plan.vise)
            suite = plan._suivante(1)
        self.assertEqual((tuple(vues), suite), (AU_CLAVIER, None))  # après la dernière, Tab sort du plan
        self.assertEqual(plan._suivante(-1), "break")
        self.assertEqual(plan.vise, "ven")
        plan._viser("cpu")
        self.assertIsNone(plan._suivante(-1))  # et avant la première, Maj+Tab aussi
        self.assertEqual(plan.vise, "cpu")
        plan._viser("ven")
        self.presser(plan, "<Return>")
        self.assertEqual(p.atelier.vue, "ven")
        self.presser(plan, "<space>")
        self.assertEqual(p.atelier.vue, "")
        plan.event_generate("<FocusOut>")
        self.assertIsNone(plan.vise)

    def test_taille(self):
        p = self.ouvrir(hauteur=900, largeur=1100)
        self.assertAlmostEqual(p.plan.e, page_config.ECHELLE, places=2)
        self.racine.geometry("754x560")
        self.racine.update()
        self.assertTrue(page_config.MOINDRE <= p.plan.e < 1.22, p.plan.e)
        self.assertLess(p.plan.winfo_y() + p.plan.winfo_height(), p.corps.winfo_height())

    def test_les_mots_tiennent_dans_leur_piece(self):
        """Pour chaque pièce qui se vend, le nom s'écrit en entier, sans sortir de son cadre."""
        p = self.ouvrir(largeur=754)
        plan, z = p.plan, p.atelier.zones()
        for zone, noms in (("cpu", {atelier.court_cpu(x.nom) for x in CATALOGUE.cpu.values() if x.prix}), ("gpu", {atelier.court_gpu(x.nom) for x in CATALOGUE.gpu.values() if x.prix})):
            x, _, l, _, _ = (v * plan.e for v in FORMES[zone])
            for nom in noms:
                with self.subTest(nom):
                    plan.montrer(z | {zone: z[zone]._replace(valeur=nom)}, p.atelier.places(), "")
                    ecrit = next((i for i in plan.find_withtag("mot") if plan.itemcget(i, "text") == nom), None)
                    self.assertIsNotNone(ecrit, "coupé")
                    gauche, _, droite, _ = plan.bbox(ecrit)
                    self.assertTrue(x < gauche and droite < x + l)
        for nom in ("Disque 500 Go", "Disque 4 To", "SSD 500 Go"):
            plan.montrer(z | {"ssd": z["ssd"]._replace(valeur=[(nom, 50, False), (nom, 50, False)])}, [], "")
            self.assertEqual(self.mots(plan).count(nom), 2)

    def test_nom_interminable(self):
        p = self.ouvrir()
        p.agir(("boitier", "Fractal Design Meshify 2 Compact Lite RGB Black TG Light Tint", 360, 169))
        long = next(m for m in self.mots(p.plan) if m.startswith("Fractal"))
        self.assertTrue(long.endswith("…"))
        bas = max(p.plan.bbox(x)[3] for x in p.plan.find_withtag("mot"))
        self.assertLess(bas, 361 * p.plan.e)


class TestVolet(Base):
    def test_choisir_une_piece(self):
        p = self.ouvrir()
        self.cliquer("cpu")
        ligne = self.bloc(X3D)
        self.presser(ligne)
        self.assertEqual(p.atelier.choix, {"cpu": X3D})
        self.assertIs(self.bloc(X3D), ligne)  # le même bloc : la liste n'a ni bougé ni clignoté
        self.assertTrue(ligne.bloc.choisie)
        self.assertEqual(p.total.prix["text"], atelier.euros(p.atelier.calcul.prix(p.atelier.choix)))
        self.assertTrue(p.total.garder.winfo_ismapped() and p.total.zero.winfo_ismapped())
        p.total.zero.invoke()
        self.racine.update()
        self.assertEqual((p.atelier.choix, p.total.zero.winfo_ismapped()), ({}, 0))

    def test_voir_les_prix(self):
        p = self.ouvrir()
        self.presser(p.zone.blocs[2])
        liens = p.zone.blocs[2].liens
        self.assertEqual(len(liens), len(p.atelier.idees[1].achats))
        self.presser(liens[0])
        self.adresses.assert_called_once_with(atelier.BOUTIQUE + p.atelier.idees[1].achats[0].nom.replace(" ", "+"))
        self.assertEqual(p.atelier.choix, p.atelier.idees[1].choix)  # le clic sur le lien n'a pas aussi cliqué sur la carte
        self.adresses.side_effect = OSError
        self.presser(liens[0], "<Return>")
        self.assertEqual(p.total.phrase["text"], "Impossible d'ouvrir ton navigateur.")

    def test_enregistrer(self):
        p = self.ouvrir()
        self.presser(p.zone.blocs[2])
        p.total.garder.invoke()
        self.racine.update()
        pilule = p.total.gardees.winfo_children()[0]
        self.assertTrue(p.total.garder["text"] == "Retirer" and pilule.principal and pilule.winfo_ismapped())
        p.total.zero.invoke()
        self.assertFalse(pilule.principal)
        pilule.invoke()
        self.assertEqual(p.atelier.choix, p.atelier.idees[1].choix)
        p.total.garder.invoke()
        self.racine.update()
        self.assertEqual((p.total.gardees.winfo_children(), p.total.gardees.winfo_ismapped(), p.total.garder["text"]), ([], 0, "Enregistrer"))

    def test_beaucoup_de_configs(self):
        """Elles passent à la ligne, sans se chevaucher ni sortir de la page."""
        p = self.ouvrir(largeur=754)
        for o in p.atelier.calcul.cartes()[0][:3]:
            for ssd in ("NVMe 1000", "NVMe 2000", "NVMe 4000"):
                p.agir(("choisir", "gpu", o.cle))
                p.agir(("choisir", "ssd", ssd))
                p.agir(("garder",))
        self.racine.update()
        boites = [(x.winfo_x(), x.winfo_y(), x.winfo_x() + x.winfo_width(), x.winfo_y() + x.winfo_height()) for x in p.total.gardees.winfo_children()]
        self.assertGreaterEqual(len(boites), 6)
        self.assertGreater(len({b[1] for b in boites}), 1)
        for i, a in enumerate(boites):
            self.assertTrue(a[0] >= 0 and a[2] <= p.total.gardees.winfo_width() and a[3] <= p.total.gardees.winfo_height(), a)
            for b in boites[i + 1 :]:
                self.assertTrue(a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b))

    def test_images_partagees(self):
        """Une image pour tous les blocs pareils, et aucune gardée d'une ancienne largeur."""
        p = self.ouvrir()
        self.cliquer("gpu")
        lignes = [b for b in p.zone.blocs if isinstance(b, page_config.UneLigne) and b.haut == p.zone.blocs[1].haut]
        self.assertGreater(len(lignes), 2)
        self.assertEqual(len({str(b.photo) for b in lignes if not b.bloc.choisie}), 1)
        for large in (500, 480, 460):
            for b in lignes:
                b.refaire(large)
        self.assertEqual({cle[0] for cle in p.zone.plaques if len(cle) == 5}, {460})

    def test_un_volet_plus_court(self):
        p = self.ouvrir()
        self.cliquer("psu")
        p.agir(("info", "alimentation", 450))
        self.assertEqual([type(b.bloc).__name__ for b in p.zone.blocs], ["Tete", "Pilules", "Legende"])
        p.agir(("info", "alimentation", 450))
        self.assertEqual([type(b.bloc).__name__ for b in p.zone.blocs], ["Tete", "Pilules"])
        self.assertEqual(len(p.zone.contenu.winfo_children()), 2)

    def test_survol_et_clavier(self):
        p = self.ouvrir()
        carte, c = p.zone.blocs[2], dessin.COULEURS
        fond = lambda: "#%02x%02x%02x" % carte.photo.get(carte.large // 2, carte.haut - 6)
        self.assertEqual(fond(), c["carte"])
        carte._viser("dessus", True)
        self.assertEqual(fond(), c["survol"])
        carte._viser("dessus", False)
        self.assertEqual(fond(), c["carte"])
        self.au_clavier(carte)
        self.assertEqual("#%02x%02x%02x" % carte.photo.get(carte.large // 2, 0), c["accent"])
        self.presser(carte, "<Return>")
        self.assertTrue(carte.bloc.choisie and carte.vise and carte.winfo_exists())  # le clavier reste où il était

    def test_le_lien_suivi_au_clavier_disparait(self):
        p = self.ouvrir()
        self.cliquer("cpu")
        retour = next(x for x in p.zone.blocs[0].winfo_children() if isinstance(x, LeLien))
        self.assertEqual(retour["text"], "‹  Les 3 idées")
        self.au_clavier(retour)
        with mock.patch.object(p.plan, "focus_set") as au_plan:
            self.presser(retour, "<Return>")
        self.assertEqual(p.atelier.vue, "")
        au_plan.assert_called_once_with()

    def test_descend_jusqu_au_bloc_atteint_au_clavier(self):
        p = self.ouvrir("ryzen 3600", hauteur=480)
        self.cliquer("gpu")
        haut = p.zone.toile.canvasy(0)
        dernier = [b for b in p.zone.blocs if isinstance(b, UneLigne)][-1]
        self.au_clavier(dernier)
        self.assertGreater(p.zone.toile.canvasy(0), haut)
        self.assertLessEqual(dernier.winfo_y() + dernier.winfo_height(), p.zone.toile.canvasy(0) + p.zone.toile.winfo_height() + 1)
        self.cliquer("cpu")
        self.assertEqual(p.zone.toile.canvasy(0), 0)  # une autre pièce : on repart du haut

    def test_rien_ne_se_chevauche(self):
        """Dans chaque bloc de chaque volet, à la plus petite largeur comme à la largeur normale : les textes et les liens restent dans leur case, sans se toucher."""
        for nom, largeur in (("ryzen 3600", 754), ("ddr3", 754), ("portable", 754), ("gtx 1060", 874)):
            p = self.ouvrir(nom, largeur)
            p.agir(("idee", len(p.atelier.idees) - 1))
            for vue in ("", *p.atelier.zones()):
                p.atelier.vue = vue
                p._rendre()
                self.racine.update()
                for b in p.zone.blocs:
                    if isinstance(b, page_config.Case):
                        with self.subTest(nom, vue=vue, largeur=largeur, bloc=b.bloc.nom):
                            self.verifier_bloc(b)
            p.destroy()

    def verifier_bloc(self, b):
        cases = [b.bbox(x) for x in b.find_all() if b.type(x) in ("text", "window") and b.bbox(x)]
        self.assertEqual((b.winfo_width(), b.winfo_height()), (b.large, b.haut))
        for i, a in enumerate(cases):
            self.assertTrue(a[0] >= 8 and a[1] >= 4 and a[2] <= b.large - 8 and a[3] <= b.haut - 4, a)
            for x in cases[i + 1 :]:
                self.assertTrue(a[2] <= x[0] + 1 or x[2] <= a[0] + 1 or a[3] <= x[1] + 3 or x[3] <= a[1] + 3, (a, x))

    def test_les_images_sont_partagees(self):
        p = self.ouvrir("ryzen 3600")
        self.cliquer("gpu")
        lignes = [b for b in p.zone.blocs if isinstance(b, UneLigne) and not b.bloc.choisie]
        self.assertGreater(len(lignes), 3)
        self.assertLess(len({str(b.photo) for b in lignes}), len(lignes))


class TestRecherche(Base):
    def taper(self, texte):
        r = next(b for b in self.p.zone.blocs if isinstance(b, LaRecherche))
        r.entree.insert("end", texte)
        self.touche(r.entree, "<KeyRelease>")
        return r

    def test_taper_puis_choisir(self):
        p = self.ouvrir()
        self.cliquer("boi")
        r = p.zone.blocs[1]
        self.assertTrue(r.exemple.winfo_ismapped())
        self.taper("h510")
        self.assertEqual(len(p.zone.blocs), 2)  # attend la fin de la frappe
        self.attendre(lambda: len(p.zone.blocs) > 2)
        self.assertIs(p.zone.blocs[1], r)
        self.assertEqual((r.entree.get(), r.exemple.winfo_ismapped()), ("h510", 0))
        self.presser(self.bloc("NZXT H510"))
        self.assertEqual((r.entree.get(), p.atelier.infos["boitier"][0]), ("", "NZXT H510"))
        self.assertTrue(r.exemple.winfo_ismapped())
        self.assertIn("NZXT H510", self.mots(p.plan))

    def test_page_quittee_en_pleine_frappe(self):
        p = self.ouvrir()
        self.cliquer("boi")
        minuteur = self.taper("h5").minuteur
        self.assertIn(minuteur, self.minuteurs())
        p.liberer()
        self.assertNotIn(minuteur, self.minuteurs())

    def test_meme_texte(self):
        p = self.ouvrir()
        self.cliquer("boi")
        with mock.patch.object(p.zone, "agir") as agir:
            r = self.taper("a")
            r.entree.delete(0, "end")
            self.attendre(lambda: not r.minuteur)
        agir.assert_not_called()


if __name__ == "__main__":
    unittest.main()
