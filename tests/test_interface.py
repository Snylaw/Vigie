"""Les couleurs, le menu et le changement de thème, dans une vraie fenêtre : sans mesure, sans icône près de l'horloge, et dans un dossier temporaire."""

import ctypes
import ctypes.wintypes
import gc
import queue
import shutil
import tempfile
import threading
import time
import tkinter as tk
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import dessin
import diagnostic
import egaliseur
import incidents
import moniteurs
import orbite
import surveille
import wifi
from moteur import Journal, Mesure


def luminance(couleur):
    canaux = [int(couleur[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(p * (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4) for p, c in zip((0.2126, 0.7152, 0.0722), canaux))


def contraste(a, b):
    haut, bas = sorted((luminance(a), luminance(b)), reverse=True)
    return (haut + 0.05) / (bas + 0.05)

A_DEMANDER = surveille.acces.a_demander  # la vraie : ailleurs, aucun test ne pose la question


class TestCouleurs(unittest.TestCase):
    def tearDown(self):
        with mock.patch.object(dessin, "_registre", lambda *_: None):
            dessin.choisir_theme("sombre")
            dessin.COULEURS["accent"] = dessin.THEMES["sombre"]["accent"]

    def test_lisibles(self):
        """4,5 pour 1, comme le demandent les règles d'accessibilité, sur tous les fonds où un texte se pose."""
        for nom, c in dessin.THEMES.items():
            for fond in ("menu", "fond", "carte"):
                for encre in ("texte", "doux", "ok", "alerte", "panne", "accent"):
                    self.assertGreaterEqual(contraste(c[encre], c[fond]), 4.5, (nom, encre, fond))
            for encre, fond in (("sur_accent", "accent"), ("texte", "survol"), ("texte", "panne_fond"), ("panne", "panne_fond"), ("texte", "chauffe")):
                self.assertGreaterEqual(contraste(c[encre], c[fond]), 4.5, (nom, encre, fond))
            for encre, fond in (("texte", "rail"), ("doux", "rail"), ("texte", "curseur")):
                self.assertGreaterEqual(contraste(c[encre], c[fond]), 4.5, (nom, encre, fond))
            couleurs = [x for cle, x in c.items() if isinstance(x, str)]
            self.assertEqual(len(couleurs), len(set(couleurs)), nom)  # reteindre() retrouve le rôle d'une couleur par sa valeur
        self.assertEqual(*(set(c) for c in dessin.THEMES.values()))

    def test_accent_de_windows(self):
        """La nuance claire sur fond sombre, la foncée sur fond clair. Sans elle, ou illisible, le bleu de Windows."""
        nuances = bytes.fromhex("111111002222220033333300444444005555550066666600")
        for lu, sombre, clair in ((nuances, "#222222", "#555555"), (None, "#4cc2ff", "#0067c0"), (b"12", "#4cc2ff", "#0067c0"), (7, "#4cc2ff", "#0067c0")):
            with mock.patch.object(dessin, "_registre", lambda *_, lu=lu: lu):
                for nom, voulu in (("sombre", sombre), ("clair", clair)):
                    dessin.choisir_theme(nom)
                    self.assertEqual(dessin.COULEURS["accent"], voulu)

    def test_theme_de_windows(self):
        for lu, voulu in ((0, "sombre"), (1, "clair"), (None, "clair")):
            with mock.patch.object(dessin, "_registre", lambda *_, lu=lu: lu):
                self.assertEqual(dessin.theme_de_windows(), voulu)

    def test_tous_les_ecrans_suivent(self):
        """Chacun a sa copie de FOND ; celui du Wi-Fi n'est pas une couleur."""
        import page_config
        import page_son

        avant = wifi.FOND
        dessin.choisir_theme("clair")
        self.assertEqual([x.FOND for x in (dessin, page_config, page_son)], [dessin.THEMES["clair"]["fond"]] * 3)
        self.assertEqual(wifi.FOND, avant)


class TestPieces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.racine = tk.Tk()
        cls.racine.geometry("400x300+-9000+0")
        cls.racine.configure(bg=dessin.FOND)
        dessin.preparer_polices(cls.racine)

    @classmethod
    def tearDownClass(cls):
        cls.racine.destroy()

    def test_etape_en_panne(self):
        """Sa carte passe au rouge, avec tout ce qu'elle contient, puis revient."""
        with mock.patch.object(dessin.mouvement, "COUPE", True):
            carte = orbite.Etape(self.racine, int, "box", mock.Mock(), mock.Mock())
            for panne, fond in ((False, "carte"), (True, "panne_fond"), (True, "panne_fond"), (False, "carte")):
                carte.montrer(("Box", "Câble", "4", "ms", panne))
                self.assertEqual({carte["bg"], carte.valeur["bg"], carte.pastille["bg"]}, {dessin.COULEURS[fond]})


class TestFenetre(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dossier, True)
        self.journal = Journal(self.dossier)
        self.journal.regler("theme", "sombre")
        self.journal.regler("visite", "vue")  # elle a ses propres essais, dans test_visite.py
        for quoi in (mock.patch.object(surveille, "Surveillance", self.fausse), mock.patch.object(surveille, "Veille", self.fausse_veille), mock.patch.object(surveille.plateau, "Plateau", lambda *_: mock.Mock(raccourci="", present=True)), mock.patch.object(surveille.acces, "garde", lambda: False), mock.patch.object(surveille.acces, "a_demander", lambda _: False), mock.patch.object(surveille.demarrage, "actif", lambda: False), mock.patch.object(surveille, "_plein_ecran", lambda verrouille=True: False)):
            quoi.start()
            self.addCleanup(quoi.stop)
        self.addCleanup(gc.collect)

    def fausse(self, *_):
        s = mock.Mock(journal=self.journal, sorties=queue.Queue(), reseau={})
        s.en_test.is_set.return_value = False
        s.detecteur.incident = s.parties.partie = None
        return s

    def fausse_veille(self, dossier, dire, *_):
        """Sa base est vraie, mais vide : aucun essai ne lit les journaux du PC."""
        return mock.Mock(registre=incidents.Registre(dossier), dire=dire)

    def ouvrir(self):
        f = surveille.Fenetre(self.dossier)
        f.geometry("+-9000+0")
        f.update()
        self.addCleanup(f.quitter)
        return f

    def test_la_fenetre_va_sur_l_ecran_choisi(self):
        """Choisi : elle y va ; agrandie, elle le reste. « Comme tu l'as laissée » : la place est retenue."""
        ici = moniteurs.Moniteur("ici", (-9000, 0, -6000, 1600), (-9000, 0, -6000, 1600), True)
        la = moniteurs.Moniteur("la", (-6000, 0, -3000, 1600), (-6000, 0, -3000, 1600), False)
        with mock.patch.object(moniteurs, "liste", lambda: [ici, la]):
            f = self.ouvrir()
            f.choisir_ecran("la")
            f.update()
            self.assertEqual(f.ecran_actuel([ici, la]), la)
            f.choisir_ecran(moniteurs.DERNIER)
            x, y = f._ou_est()[:2]
            self.assertEqual(f.reglages()["fenetre_xy"], f"{x} {y}")
            f.geometry("+-8900+10")
            f.update()
            f.regler("fenetre", "la")
            f.withdraw()
            f._replacer()
            f.deiconify()
            f.update()
            self.assertEqual(f.ecran_actuel([ici, la]), la)

    def test_un_incident_grave(self):
        """Une bulle, le menu en alerte ; un clic ouvre la fiche. Tout le reste ne fait que mettre l'écran à jour."""
        f = self.ouvrir()
        registre = f.veille.registre
        c = incidents.Constat("bleu:1", incidents.BLEU, "Windows", "Écran bleu (1)", "D", "Cause", incidents.CRITIQUE, "S", "", "", datetime.now().replace(microsecond=0))
        (n,) = registre.noter([c])
        f.veille.dire([])
        f._traiter()
        self.assertEqual((f.bulle, f.incident_grave), (None, False))
        f.veille.dire([registre.fiche(n)])
        f._traiter()
        self.assertTrue(f.incident_grave)
        self.assertIn("Écran bleu (1)", [x["text"] for x in f.bulle.winfo_children()])
        self.assertEqual(f.menu.lignes["centre"][3], "alerte")
        f._ouvrir_incident_grave(n)
        fin = time.monotonic() + 5
        while f.ecrans["centre"].ouverte != n and time.monotonic() < fin:
            f.after(10, f.quit)
            f.mainloop()
        self.assertEqual((f.ecran, f.ecrans["centre"].ouverte, f.incident_grave), ("centre", n, False))
        self.assertIsNone(f.menu.lignes["centre"][3])

    def test_les_messages_coupes_taisent_la_bulle(self):
        """L'incident reste noté, et le menu le montre."""
        self.journal.regler("messages", "non")
        f = self.ouvrir()
        f._incidents_changes([mock.Mock(titre="T", cause="C", gravite=0, numero=1)])
        self.assertEqual((f.bulle, f.incident_grave), (None, True))

    def test_new_sur_un_nom_long(self):
        """« Centre des incidents » prend toute sa ligne : un point sur l'icône, sans rien recouvrir."""
        f = self.ouvrir()
        f.menu.repeindre()
        self.assertEqual([f.menu.itemcget(f"mot:{x}", "state") for x in ("centre", "desinstaller")], ["hidden", "normal"])

    def test_new_sur_desinstaller_une_seule_fois(self):
        """Le premier clic retire l'étiquette et lance la mini-présentation ; ni l'une ni l'autre ne reviennent."""
        self.journal.regler("centre_vu", "oui")
        f = self.ouvrir()
        self.assertIn("desinstaller", f.menu.neufs)
        self.assertIsNotNone(f.menu.battement)  # elle se rappelle à l'œil
        def pleins():
            x = f.menu.photos["new:desinstaller"]
            fond = x.get(0, 0)
            return sum(x.get(i, j) != fond for i in range(x.width()) for j in range(x.height()))

        repos = pleins()
        f.menu.pouls = 0.5
        f.menu._etiqueter("desinstaller")
        self.assertGreater(pleins(), repos)  # le contour déborde en nuage
        with mock.patch.object(f, "after", lambda ms, action, *x: action(*x) if action == f._presenter else tk.Misc.after(f, ms, action, *x)):
            f._choisir_au_menu("desinstaller")
        self.assertEqual((f.menu.neufs, f.reglages()["desinstaller_vu"], f.visite.courte, len(f.visite.etapes)), (set(), "oui", True, 2))
        self.assertIsNone(f.menu.battement)
        f._couper_visite()  # fenêtre réduite en route : elle ne reprendra pas
        self.assertEqual((f.visite, f.visite_coupee), (None, False))
        f._choisir_au_menu("connexion")
        f._choisir_au_menu("desinstaller")
        f.update()
        self.assertIsNone(f.visite)

    def test_logo(self):
        """Dans le menu déplié, et sur chaque bulle : rouge quand c'est grave. Toujours à une taille prévue, jamais étiré."""
        f = self.ouvrir()
        for voulu, eu in ((16, 16), (24, 24), (25, 24), (48, 48), (59, 48)):
            for panne in (False, True):
                x = dessin.logo(voulu, panne)
                self.assertEqual((x.width(), x.height()), (eu, eu))
                self.assertTrue(x.transparency_get(0, eu - 1))  # aucun carré derrière
        self.assertTrue(f.marque.find_withtag("logo"))
        with mock.patch.object(surveille, "logo", wraps=dessin.logo) as pris, mock.patch.object(surveille.ctypes.windll.user32, "SystemParametersInfoW"):  # hors de l'écran
            for couleur in ("texte", "alerte", "panne"):
                f._montrer_bulle("Titre", "Texte", couleur=couleur)
        self.assertEqual([x.args[1] for x in pris.call_args_list], [False, False, True])
        f._fermer_bulle()

    def test_chaque_page_porte_son_nom(self):
        """Le même que dans le menu, puis ce qui s'y passe, en dessous."""
        f = self.ouvrir()
        for cle, nom in (("centre", "Centre des incidents"), ("performances", "Performances"), ("optimiser", "Optimisation"), ("config", "Composants"), ("son", "Son"), ("plantages", "Plantages"), ("demarrage", "Démarrage"), ("disques", "Disques"), ("logiciels", "Logiciels"), ("desinstaller", "Désinstaller"), ("pilotes", "Pilotes")):
            champ = f._construire_ecran(cle).champ  # Vigie a pu le préparer d'avance
            self.assertEqual(champ.nom["text"], nom)
            for etat in ("ok", "alerte", "panne"):
                champ.dire("Verdict", "Détail", etat)
                self.assertEqual((champ.titre["fg"], champ.nom["fg"]), (dessin.COULEURS[etat], dessin.COULEURS["texte"]))
            champ.dire("Verdict", "Détail", "doux")
            self.assertEqual(champ.titre["fg"], dessin.COULEURS["texte"])
        noms = [f.menu.itemcget(x, "text") for x in f.menu.find_all() if f.menu.type(x) == "text"]
        self.assertLessEqual({"Performances", "Composants", "Pilotes"}, set(noms))

    def test_le_menu_tient_dans_la_plus_petite_fenetre(self):
        """Douze écrans au-dessus des Paramètres, menu déplié ou réduit."""
        f = self.ouvrir()
        f.geometry("{}x{}".format(*f.minsize()))
        for _ in range(2):
            f.update()
            bas = f.menu.winfo_rooty() + f.menu.winfo_height()
            self.assertLessEqual(bas, f.pied.winfo_rooty())
            f._plier()
            surveille.tout_finir(f)

    def test_les_details_de_la_connexion(self):
        """Un détail porte son nom et sa flèche de retour ; Échap, la flèche ou le menu ramènent au cercle."""
        f = self.ouvrir()
        f._ajouter_lag({"heure": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "cause": "Le Wi-Fi", "explication": "Trop loin de la box."})
        self.assertEqual((f.nom_onglet["text"], f.retour.winfo_manager(), f.nombre_incidents["text"]), ("Connexion", "", "1 incident"))
        for revenir in (f._reculer, f.retour.action, lambda: f.aller("connexion")):
            f._ouvrir_incident(f.liste.get_children()[0])
            f.update()
            self.assertEqual((f.onglet, f.nom_onglet["text"], f.retour.winfo_manager(), f.explication["text"].partition(" : ")[2]), ("incidents", "7 derniers jours", "pack", "Trop loin de la box."))
            self.assertIn("1 incident", f.verdict["text"])
            revenir()
            f.update()
            self.assertEqual((f.onglet, f.nom_onglet["text"], f.retour.winfo_manager()), ("direct", "Connexion", ""))

    def test_les_conseils_se_resument_sur_leur_carte(self):
        """Le plus important, et combien il y en a. Pendant un test, où il en est."""
        f = self.ouvrir()
        f.constats = [diagnostic.Constat(diagnostic.PROBLEME, "Ta box répond mal", "Trop de retard.", "Rapproche-toi."), diagnostic.Constat(diagnostic.BIEN, "Le DNS va bien", "")]
        f._afficher_constats()
        self.assertEqual((f.conseil["text"], f.pourquoi["text"], f.combien["text"]), ("Ta box répond mal", "Rapproche-toi.", "1 à suivre"))
        f._lancer_test()
        self.assertEqual(f.orbite.essai[3], "Encore environ 25 s")
        f.progres.debut -= 10
        f._dire_etape("2/3 : téléchargement…")
        self.assertEqual(f.orbite.essai[2:4], ("Téléchargement…", "Étape 2 sur 3\nEncore environ 15 s"))
        f._dire_etape("Mesure de l'envoi…")
        self.assertEqual((f.conseil["text"], f.combien["text"], f.bouton_test.actif), ("Mesure de l'envoi…", "Test en cours", False))
        f._finir_test(None, None)
        self.assertEqual((f.conseil["text"], f.combien["text"], f.bouton_test.actif), ("Ta box répond mal", "Test raté, réessaie", True))
        self.assertEqual((f.orbite.essai[2], f.onglet), ("Le test a échoué", "direct"))

    def test_analyse_dans_le_menu(self):
        """Une analyse continue quand on change d'écran : son avancement se lit dans le menu, puis une coche, puis plus rien."""
        f = self.ouvrir()
        page = types.SimpleNamespace(analyse=0.25, ratee=False, progres=None)
        f.ecrans["disques"] = page
        m = f.menu
        f._suivre_les_analyses()
        self.assertEqual((m.analyses, getattr(m, "part:disques")), ({"disques": None}, 0.25))
        page.analyse = 0.5
        f._suivre_les_analyses()
        self.assertEqual(getattr(m, "part:disques"), 0.5)
        page.analyse = None
        with mock.patch.object(surveille.bruits, "fini") as son:
            f._suivre_les_analyses()
            self.assertEqual((getattr(m, "part:disques"), getattr(m, "coche:disques")), (1.0, 1.0))
            f._suivre_les_analyses()  # ni la coche ni le son ne recommencent
            self.assertEqual(son.call_count, 1)
            page.analyse, page.progres = 0.5, True
            f._suivre_les_analyses()
            page.analyse = None
            with mock.patch.object(f, "_en_jeu", lambda: True):  # en pleine partie, aucun son
                f._suivre_les_analyses()
            self.assertEqual(son.call_count, 1)
        m.retirer("disques")
        self.assertEqual((m.analyses, m.find_withtag("a:disques")), ({}, ()))
        # Ratée : pas de coche.
        page.analyse = 0.5
        f._suivre_les_analyses()
        page.analyse, page.ratee = None, True
        with mock.patch.object(surveille.bruits, "fini") as son:
            f._suivre_les_analyses()
        self.assertEqual((m.analyses, son.call_count), ({}, 0))

    def test_le_son_de_fin(self):
        """Pour la première analyse de chaque écran, et celles qu'on demande ; pas quand il se relit tout seul au retour."""
        f = self.ouvrir()
        essais = [(cle, cle, None, False, 1) for cle in ("optimiser", "config", "plantages", "disques", "logiciels", "demarrage")]
        essais += [("config", "config", None, False, 0), ("config", "pilotes", None, False, 0), ("disques", "disques", True, False, 1)]
        essais += [("pilotes", "pilotes", True, True, 0), ("pilotes", "config", None, False, 1), ("pilotes", "pilotes", None, False, 0)]
        for cle, ecran, progres, ratee, voulu in essais:
            page = types.SimpleNamespace(analyse=0.5, ratee=ratee, progres=progres)
            f.ecrans[cle], f.ecran = page, ecran
            with mock.patch.object(surveille.bruits, "fini") as son:
                f._suivre_les_analyses()
                page.analyse = None
                f._suivre_les_analyses()
            self.assertEqual(son.call_count, voulu, (cle, ecran, progres))
            del f.ecrans[cle]
        f.ecran = "connexion"

    def test_icone_qui_se_dessine(self):
        """À chaque arrivée sur un écran, son icône se trace une fois ; à la fin, il ne reste que l'icône."""
        f = self.ouvrir()
        m = f.menu
        with mock.patch.object(dessin.mouvement, "permis", lambda _: True), mock.patch.object(dessin, "animer") as animer:
            tracees = lambda: [x.args[0].formee for x in animer.call_args_list if x.args[1] == "trace"]
            m.choisir("pilotes")
            m.trace = 0.5
            m._tracer()
            self.assertEqual((m.itemcget("i:pilotes", "state"), bool(m.itemcget("trace", "image"))), ("hidden", True))
            m.choisir("pilotes")  # déjà ouvert : rien ne recommence
            m.choisir("disques")
            self.assertEqual((m.itemcget("i:pilotes", "state"), m.formee, len(m.find_withtag("trace"))), ("normal", "disques", 1))
            m.choisir("pilotes")
            self.assertEqual(len(tracees()), 3)
            m._figer()
            self.assertEqual((m.itemcget("i:pilotes", "state"), m.find_withtag("trace"), m.formee), ("normal", (), None))

    def test_son_eteint(self):
        """L'icône est barrée dès l'ouverture, et les partages ne démarrent pas."""
        dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dossier)
        fichier = dossier / "son.json"
        self.assertFalse(surveille._son_eteint(dossier))
        for actif in (True, False):
            choix = egaliseur.Choix(dossier)
            choix.actif, choix.partage = actif, [True, 0.5, 0.8, None]
            choix.garder()
            self.assertEqual((surveille._son_eteint(dossier), surveille._separe(dossier)), (not actif, [0.5, 0.8, None] if actif else None))
        self.assertTrue(fichier.exists())
        m = self.ouvrir().menu
        m.eteindre("son", True)
        self.assertEqual(m.itemcget("barre:son", "state"), "normal")
        m.eteindre("son", False)
        self.assertEqual(m.itemcget("barre:son", "state"), "hidden")

    def test_changer_de_theme(self):
        """On reste au même endroit, les mesures affichées aussi, et le choix est retenu."""
        f = self.ouvrir()
        f.cadran.ajouter(Mesure(1000, 5, [9, 9], True, "Câble", None))
        f.choisir("incidents")
        f.changer_theme("clair")
        f.update()
        c = dessin.THEMES["clair"]
        self.assertEqual((f.corps["bg"], f.barre["bg"], f["bg"], f.ecran, f.onglet, len(f.cadran.traces)), (c["fond"], c["menu"], c["menu"], "connexion", "incidents", 1))
        self.assertEqual((f.choix_theme, self.journal.reglages()["theme"]), ("clair", "clair"))
        f.changer_theme("sombre")
        self.assertEqual(f.corps["bg"], dessin.THEMES["sombre"]["fond"])

    def test_rien_n_est_refait(self):
        """Les mêmes pièces, les mêmes écrans, et aucune lecture relancée : seules les couleurs changent, même pendant un travail."""

        def pieces(x):
            return [str(x), *(z for y in x.winfo_children() for z in pieces(y))]

        f = self.ouvrir()
        lire = f.ecrans["disques"] = mock.Mock(occupee=True)
        avant = pieces(f)
        f.changer_theme("clair")
        self.assertEqual(pieces(f), avant)
        self.assertEqual(lire.mock_calls, [])

    def test_aucune_couleur_oubliee(self):
        """Aucune pièce ne garde une couleur de l'ancien thème."""
        f = self.ouvrir()
        f.changer_theme("clair")
        f.update()
        anciennes = set(dessin.THEMES["sombre"].values()) - set(dessin.THEMES["clair"].values()) - {dessin.THEMES["sombre"]["accent"]}

        def restes(x):
            trouve = [(str(x), o, str(x.cget(o))) for o in ("bg", "fg", "highlightbackground", "highlightcolor") if o in x.keys() and str(x.cget(o)) in anciennes]
            if isinstance(x, tk.Canvas):
                trouve += [(str(x), n, x.itemcget(n, "fill")) for n in x.find_all() if x.type(n) in ("text", "line", "oval") and x.itemcget(n, "fill") in anciennes]
            return trouve + [z for y in x.winfo_children() for z in restes(y)]

        self.assertEqual(restes(f), [])

    def test_ecrans_recouverts(self):
        """Ils changent de couleur après, même si le thème a rechangé entre-temps, ou dès qu'on y va. D'ici là, aucun résultat n'arrive."""
        f = self.ouvrir()
        f.choisir("incidents")
        f.choisir("direct")
        f.aller("acces")
        connexion, fond = f.ecrans["connexion"], lambda nom: dessin.THEMES[nom]["fond"]
        with mock.patch.object(f, "_rattraper"):
            f.changer_theme("clair")
            self.assertEqual((f.ecran_affiche["bg"], connexion["bg"], surveille.occupe(f)), (fond("clair"), fond("sombre"), True))
            f.changer_theme("sombre")
            f.changer_theme("clair")
            f.aller("connexion")
            self.assertEqual((connexion["bg"], f.verdict["bg"], f.onglets["incidents"]["bg"]), (fond("clair"), fond("clair"), fond("sombre")))
        f._rattraper()
        self.assertEqual((f.onglets["incidents"]["bg"], surveille.occupe(f)), (fond("clair"), False))
        with mock.patch.object(surveille, "rattraper", side_effect=lambda page: setattr(page, "couleurs", None) or 1 / 0), self.assertRaises(ZeroDivisionError):
            f.changer_theme("sombre")
        self.assertFalse(surveille.occupe(f))  # les mesures reprennent quand même

    def test_repeinte_une_seule_fois(self):
        """Ce qu'une pièce redessine elle-même ne change pas de couleur une seconde fois : le blanc du texte sombre est aussi un fond clair."""
        f = self.ouvrir()

        class Piece(tk.Frame):
            def repeindre(self):
                toile.delete("all")
                toile.create_text(0, 0, text="74", fill=dessin.COULEURS["texte"])

        for nom in ("clair", "sombre"):
            piece = Piece(f)
            toile = tk.Canvas(piece)
            f.changer_theme(nom)
            self.assertEqual(toile.itemcget("all", "fill"), dessin.THEMES[nom]["texte"])

    def test_comme_windows(self):
        """Sans choix, Vigie suit le thème de Windows, même s'il change pendant qu'elle est ouverte. Un choix y met fin."""
        self.journal.regler("theme", "")
        with mock.patch.object(surveille, "theme_de_windows", lambda: windows):
            windows = "clair"
            f = self.ouvrir()
            self.assertEqual((f.choix_theme, f.theme), ("auto", "clair"))
            windows = "sombre"
            f._suivre_windows()
            self.assertEqual((f.theme, f.corps["bg"]), ("sombre", dessin.THEMES["sombre"]["fond"]))
            self.assertNotIn("theme", self.journal.reglages())  # suivi, pas choisi
            f.changer_theme("sombre")  # le même en ce moment, mais pour de bon
            windows = "clair"
            f._suivre_windows()
            self.assertEqual((f.theme, self.journal.reglages()["theme"]), ("sombre", "sombre"))
            f.changer_theme("auto")
            self.assertEqual((f.theme, "theme" in self.journal.reglages()), ("clair", False))

    def test_quitter_malgre_tout(self):
        """Une erreur en rangeant ses affaires ne garde pas Vigie ouverte, et n'empêche pas les autres de ranger les leurs."""
        f = surveille.Fenetre(self.dossier)
        f.geometry("+-9000+0")
        f.partage = mock.Mock()
        f.partage.fermer.side_effect = f.plateau.retirer.side_effect = OSError("essai")
        with mock.patch.object(self.journal, "erreur") as erreur:
            f.quitter()
        self.assertEqual((f.fermee, erreur.call_count, f.partage.fermer.call_count, f.surveillance.arreter.call_count), (True, 2, 1, 1))
        self.assertRaises(tk.TclError, f.winfo_exists)

    def test_la_croix(self):
        """Elle cache Vigie, sauf si l'utilisateur préfère quitter."""
        f = self.ouvrir()
        with mock.patch.object(f, "cacher") as cacher, mock.patch.object(f, "quitter") as quitter:
            f.fermer()
            self.assertEqual((cacher.call_count, quitter.call_count), (1, 0))
            f.regler("croix", "quitter")
            f.fermer()
            self.assertEqual((cacher.call_count, quitter.call_count), (1, 1))

    def test_bonnes_nouvelles_en_silence(self):
        f = self.ouvrir()
        with mock.patch.object(f, "_montrer_bulle") as bulle:
            f._informer("Retour en 5 GHz", "")
            f.regler("messages", "non")
            f._informer("Retour en 5 GHz", "")
        self.assertEqual(bulle.call_count, 1)

    def test_reglages_suivis(self):
        """Lus à l'ouverture, et dès qu'ils changent. Un fichier abîmé ne donne pas un volume impossible."""
        self.addCleanup(lambda: (setattr(surveille.mouvement, "IMAGES", None), setattr(surveille.bruits, "FINI", True), setattr(surveille.bruits, "CRAN", True), setattr(surveille.bruits, "VOLUME", 1)))
        for nom, valeur in (("images", "60"), ("son_fini", "non"), ("volume", "99")):
            self.journal.regler(nom, valeur)
        f = self.ouvrir()
        b = surveille.bruits
        self.assertEqual((surveille.mouvement.IMAGES, b.FINI, b.CRAN, b.VOLUME), (60, False, True, 10))
        for nom, valeur in (("images", "aucune"), ("son_fini", ""), ("son_cran", "non"), ("volume", "fort")):
            f.regler(nom, valeur)
        self.assertEqual((surveille.mouvement.IMAGES, b.FINI, b.CRAN, b.VOLUME), (0, True, False, 1))
        f.regler("images", "")
        self.assertIsNone(surveille.mouvement.IMAGES)

    def test_chercher_une_mise_a_jour(self):
        """Demandée, elle part tout de suite et remplace la suivante : jamais deux à la fois."""
        f = self.ouvrir()
        f.prochaine_maj = f.after(10**6, f._chercher_maj)
        with mock.patch.object(surveille.threading, "Thread") as fil:
            f.chercher_maj()
            f.chercher_maj()  # déjà en route
            self.assertEqual((fil.call_count, f.etat_maj, f.prochaine_maj), (1, "cherche", None))
            for trouvee, etat in (({}, "à jour"), (None, "ratée")):
                f._maj_prete(trouvee)
                self.assertEqual((f.etat_maj, f.prochaine_maj is None), (etat, False))
                f.after_cancel(f.prochaine_maj)
            with mock.patch.object(f, "_en_jeu", lambda: True):
                f.chercher_maj()
            self.assertEqual((fil.call_count, f.etat_maj), (1, "jeu"))

    def test_rouverte_d_un_coup(self):
        """Elle se dessine en entier avant de se montrer, sans attendre les écrans qu'elle recouvre. Ils reviennent ensuite, et le voile s'en va même après une erreur."""
        f = self.ouvrir()
        f.aller("son")
        f.aller("connexion")
        f.update()
        f.cacher()
        self.assertFalse(f.ecrans["son"].winfo_manager())
        dessins, voiles = [], []
        f.cadran.bind("<Map>", lambda _: dessins.append(len(voiles)), add="+")
        with mock.patch.object(dessin.mouvement._dwm, "DwmSetWindowAttribute", side_effect=lambda cadre, quoi, valeur, taille: voiles.append((quoi, valeur._obj.value))):
            f.ouvrir()
            self.assertEqual((voiles, f.state()), ([(13, 1), (13, 0)], "normal"))
            self.assertEqual(set(dessins), {1})  # entre les deux
            f.ouvrir()  # déjà là : rien à voiler
            self.assertEqual(len(voiles), 2)
            f.cacher()
            with mock.patch.object(f, "_montrer", side_effect=OSError), self.assertRaises(OSError):
                f.ouvrir()
            self.assertEqual(voiles[-1], (13, 0))
        while f.pile.ajuster() or f.pile_onglets.ajuster():
            pass
        self.assertTrue(f.ecrans["son"].winfo_manager())
        f.cacher()
        f.ouvrir()
        f.aller("son")  # avant qu'il soit revenu
        f.update()
        self.assertTrue(f.ecrans["son"].winfo_viewable())
        self.assertEqual(f.ecrans["son"].winfo_width(), f.pile._taille()[0] + getattr(f.ecrans["son"], "deborde", 0))

    def test_entrer_malgre_une_erreur(self):
        """Une ouverture ratée ne laisse pas une fenêtre invisible."""
        f = self.ouvrir()
        f.attributes("-alpha", 0.0)
        o = types.SimpleNamespace(prete=threading.Event(), posee=threading.Event(), arrivee=threading.Event(), is_alive=lambda: False, partir=mock.Mock())
        for x in (o.prete, o.posee, o.arrivee):
            x.set()
        f.opacite = 0.0
        with mock.patch.object(f, "ouvrir", side_effect=OSError), mock.patch.object(f.surveillance.journal, "erreur") as erreur:
            f.entrer(o)
        erreur.assert_called_once()
        self.assertEqual((f.attributes("-alpha"), f.attributes("-topmost")), (1.0, 0))

    def test_nait_cachee(self):
        """Lancée avec Windows, elle ne se voit pas, même un instant. Ouverte ensuite, elle n'est plus transparente."""
        f = surveille.Fenetre(self.dossier, transparente=True)
        self.addCleanup(f.quitter)
        self.assertEqual(f.attributes("-alpha"), 0.0)
        with mock.patch.object(f.plateau, "present", True):
            f.reprendre("cachee")
        self.assertEqual((f.state(), f.opacite, f.attributes("-alpha")), ("withdrawn", 1.0, 1.0))
        f.geometry("+-9000+0")
        f.ouvrir()
        f.update()
        self.assertEqual((f.state(), f.attributes("-alpha")), ("normal", 1.0))

    def test_quittee_pendant_l_ouverture(self):
        """Une mise à jour ou l'installateur peut la fermer avant même qu'elle se montre : elle s'arrête, sans message d'erreur."""
        f = surveille.Fenetre(self.dossier)
        f.geometry("+-9000+0")
        o = types.SimpleNamespace(prete=threading.Event(), posee=threading.Event(), arrivee=threading.Event(), is_alive=lambda: True, partir=mock.Mock())
        o.posee.set()  # sur un PC lent, le logo est dessiné avant que la fenêtre soit peinte
        f.after(0, f.quitter)
        f.entrer(o)
        f.mainloop()  # rend la main tout de suite
        self.assertEqual((f.fermee, o.partir.called), (True, False))

    def test_theme_qui_ne_s_enregistre_pas(self):
        f = self.ouvrir()
        autre = "clair" if f.theme == "sombre" else "sombre"
        with mock.patch.object(f.surveillance.journal, "regler", side_effect=OSError), mock.patch.object(f.surveillance.journal, "erreur") as erreur:
            f.changer_theme(autre)
        erreur.assert_called_once()
        self.assertEqual((f.theme, f.c["fond"]), (autre, dessin.THEMES[autre]["fond"]))

    def test_entrer(self):
        """La fenêtre attend que le logo soit dessiné, lui dit où aller, et montre le sien quand il arrive. Menu réduit, c'est dans la barre."""
        f = self.ouvrir()
        for replie in (False, True):
            if replie:
                f._plier()
            f.opacite = 0.0
            f.attributes("-alpha", 0.0)
            o = types.SimpleNamespace(prete=threading.Event(), posee=threading.Event(), arrivee=threading.Event(), is_alive=lambda: True, partir=mock.Mock())
            f.entrer(o)
            f.update()
            self.assertEqual((o.prete.is_set(), o.partir.call_count, f.attributes("-alpha")), (True, 0, 0.0))
            o.posee.set()
            time.sleep(0.02)
            f.update()
            self.assertEqual((f.attributes("-alpha"), f.attributes("-topmost"), f.marque.itemcget("logo", "state")), (1.0, 0, "hidden"))
            cible = o.partir.call_args.args
            self.assertEqual((cible[0][2], f.marque.winfo_y() < f.cadre.haut), (f.marque.logo.width(), replie))
            self.assertTrue(f.barre.winfo_rootx() < cible[0][0] < f.barre.winfo_rootx() + f.barre.winfo_width())
            o.arrivee.set()
            f._poser_le_logo(o)
            self.assertEqual(f.marque.itemcget("logo", "state"), "normal")

    def test_au_milieu(self):
        """Dès sa première apparition, à égale distance des bords de l'écran principal."""
        f = surveille.Fenetre(self.dossier)
        self.addCleanup(f.quitter)
        cadre, libre = ctypes.wintypes.RECT(), ctypes.wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(int(f.frame(), 16), ctypes.byref(cadre))
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(libre), 0)
        self.assertEqual(f.state(), "normal")
        if cadre.right - cadre.left < libre.right - libre.left and cadre.bottom - cadre.top < libre.bottom - libre.top:
            self.assertAlmostEqual(cadre.left + cadre.right, libre.left + libre.right, delta=4)
            self.assertAlmostEqual(cadre.top + cadre.bottom, libre.top + libre.bottom, delta=4)

    def test_logo_surprise(self):
        """Sous la souris, le logo du menu ouvre les yeux ; elle partie, ou le menu plié, l'icône revient."""
        f = self.ouvrir()
        m = f.marque
        montre = lambda: m.itemcget("logo", "image")
        self.assertEqual(montre(), str(m.logo))
        for partir in (m.endormir, f._ranger_menu):
            m.eveiller()
            self.assertNotEqual(montre(), str(m.logo))
            m.cligner()
            self.assertNotEqual(montre(), str(m.logo))
            partir()
            self.assertEqual((montre(), m.outil), (str(m.logo), None))

    def test_barre_de_titre(self):
        """Celle de Vigie, avec ses trois boutons au-dessus de la page."""
        f = self.ouvrir()
        self.assertEqual((f.corps.winfo_y(), f.boutons_fenetre.winfo_x() + f.boutons_fenetre.winfo_width()), (f.cadre.haut, f.winfo_width()))
        self.assertAlmostEqual(f.corps.winfo_height(), f.px(788), delta=f.px(8))  # la page garde sa hauteur

    def test_barre_de_windows(self):
        """Quand celle de Vigie ne peut pas s'installer : la page est à sa place d'avant, et le logo n'a où aller que menu déplié."""
        with mock.patch.object(surveille.cadre, "installer", return_value=None):
            f = self.ouvrir()
        self.assertFalse(hasattr(f, "boutons_fenetre"))
        self.assertEqual((f.corps.winfo_y(), f.marque.winfo_ismapped()), (f.px(2), 1))
        self.assertAlmostEqual(f.corps.winfo_height(), f.px(788), delta=f.px(8))
        f._plier()
        f.update()
        self.assertEqual(f.marque.winfo_ismapped(), 0)

    def test_replier_le_menu(self):
        f = self.ouvrir()
        large = f.barre.winfo_width()
        f._plier()
        f.update()
        self.assertLess(f.barre.winfo_width(), large / 2)
        self.assertEqual((f.menu.itemcget("n:son", "state"), f.pied.itemcget("n:parametres", "state"), f.pied.winfo_ismapped()), ("hidden", "hidden", 1))
        f.changer_theme("clair")  # le menu reste réduit
        f.update()
        self.assertLess(f.barre.winfo_width(), large / 2)
        self.assertIn("menu_replie", self.journal.reglages())
        f._plier()
        f.update()
        self.assertEqual((f.barre.winfo_width(), f.menu.itemcget("n:son", "state")), (large, "normal"))
        self.assertNotIn("menu_replie", self.journal.reglages())

    def test_acces_demande_une_fois(self):
        """À qui avait déjà Vigie : fenêtre ouverte, hors d'une partie, une seule fois. Aucune ligne du menu n'en parle ensuite."""
        f = self.ouvrir()
        with mock.patch.object(f, "debloquer") as debloquer, mock.patch.object(surveille.acces, "ici", lambda: "ici"), mock.patch.object(surveille.acces, "a_demander", A_DEMANDER):
            with mock.patch.object(f, "_en_jeu", lambda: True):
                f._demander_acces()
            f.cacher()
            f._demander_acces()
            self.assertEqual((debloquer.called, "acces" in self.journal.reglages()), (False, False))
            f.ouvrir()
            for _ in range(2):
                f._demander_acces()
            self.assertEqual(debloquer.call_count, 1)
        f.aller("acces")
        self.assertEqual(f.pied.choisi, "parametres")

    def test_menu_de_l_icone(self):
        """Chaque ligne du menu près de l'horloge fait quelque chose, même fenêtre fermée."""
        f = self.ouvrir()
        self.assertEqual((f.plateau.sombre, f.plateau.cherche), (f.theme == "sombre", False))
        f.changer_theme("clair" if f.theme == "sombre" else "sombre")
        self.assertEqual(f.plateau.sombre, f.theme == "sombre")
        for quoi, ecran in (("parametres", "parametres"), ("chercher", "parametres"), ("test", "connexion")):
            f.cacher()
            with mock.patch.object(f, "chercher_maj") as chercher, mock.patch.object(f, "_lancer_test") as tester:
                f.surveillance.en_test = threading.Event()
                self.assertTrue(f._suivre_plateau(quoi))
                f.surveillance.en_test.set()
                f._suivre_plateau(quoi)  # un test à la fois
            self.assertEqual((f.state(), f.ecran, chercher.called, tester.call_count), ("normal", ecran, quoi == "chercher", quoi == "test"))
        with mock.patch.object(surveille.webbrowser, "open") as page:
            f._suivre_plateau("nouveautes")
        page.assert_called_once()

    def test_changer_d_ecran(self):
        """Un écran déjà vu revient tel quel : il n'est ni refait, ni vidé, ni remis en page. Il ne relit qu'une fois arrivé."""
        f = self.ouvrir()
        page = tk.Frame(f)
        page.montrer, page.partir, page.liberer, dimensions = mock.Mock(), mock.Mock(), mock.Mock(), []
        f.ecrans["pilotes"] = lambda: page
        f.aller("pilotes")
        f.update()
        page.bind("<Configure>", lambda e: dimensions.append((e.width, e.height)))
        self.assertEqual((page.montrer.call_count, page.dessous), (1, False))
        f.aller("connexion")
        f.update()
        self.assertEqual((page.partir.call_count, page.liberer.called, page.dessous, page.winfo_ismapped()), (1, False, True, 1))
        f.aller("pilotes")
        f.update()
        self.assertEqual((page.montrer.call_count, len(set(dimensions))), (2, min(1, len(dimensions))))
        f._liberer()
        self.assertTrue(page.liberer.called)

    def test_ecrans_construits_d_avance(self):
        """Un par un, sans rien lire ni passer devant ; jamais pendant que quelqu'un se sert du PC."""
        f = self.ouvrir()
        page = tk.Frame(f)
        page.montrer = mock.Mock()
        f.ecrans = {"connexion": f.ecrans["connexion"], "pilotes": lambda: page}
        with mock.patch.object(surveille, "_sans_toucher_s", lambda: 0):
            f._preparer_un_ecran()
        self.assertNotIsInstance(f.ecrans["pilotes"], tk.Widget)
        with mock.patch.object(surveille, "_sans_toucher_s", lambda: 99):
            f._preparer_un_ecran()
        self.assertEqual((f.ecrans["pilotes"], page.montrer.called, page.dessous, f.pile.devant), (page, False, True, f.ecrans["connexion"]))

    def test_mise_a_jour_gardee(self):
        """Prête avant le changement de couleurs, elle l'est encore après ; menu réduit, son bouton le fait déplier."""
        f = self.ouvrir()
        f._plier()
        f._suivre_maj("9.9.9", 1, 1)
        f.maj_prete = "9.9.9"
        f._proposer_relance()
        self.assertFalse(f.replie)
        f.changer_theme("clair")
        self.assertTrue(f.telechargement.propose)
