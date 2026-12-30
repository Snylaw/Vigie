import subprocess
import threading
import tkinter as tk
from pathlib import Path
from unittest import mock

import dessin
import mascotte
import ouverture
import page_parametres
from mascotte import Mascotte
from page_parametres import COURSE_S, PageParametres, _aller_retour
from plan_ecrans import BoutonsEcrans, Pousseur
from test_moniteurs import ECRANS, GAUCHE, MILIEU
from test_page_liste import Ecran


class TestBoutonsEcrans(Ecran):
    def test_un_clic_envoie_sur_l_autre_ecran(self):
        action = mock.Mock()
        x = BoutonsEcrans(tk.Frame(self.racine, bg=dessin.FOND), self.app.px, action)
        x.montrer(ECRANS, 0)
        self.assertIsNone(x._sous(999, 999))
        x._choisir(0)  # elle y est déjà
        action.assert_not_called()
        x._choisir(1)
        action.assert_called_once_with(ECRANS[1])
        self.assertEqual(x._sous(x._case(1)[0] + 1, x._case(1)[1] + 1), 1)


class TestPousseur(Ecran):
    def test_l_icone_disparait_en_route_et_revient(self):
        u = ouverture._u
        for nom in ("ShowWindow", "UpdateLayeredWindow"):  # rien ne s'affiche sur le vrai écran
            mock.patch.object(u, nom).start()
        self.addCleanup(mock.patch.stopall)
        app = self.racine
        app.px = self.app.px
        app.marque = mascotte.Marque(tk.Frame(app, bg=dessin.FOND))
        app.marque.poser(tk.PhotoImage(master=app, width=24, height=24))
        etat = lambda: app.marque.itemcget("logo", "state")
        pousseur = Pousseur(app, (0, 0), (300, 0), (400, 300))
        self.assertEqual(pousseur.sens, (1, 0))
        for p in (0.0, 0.2, 0.5, 0.9, 1.0):
            pousseur.avancer(p)
        self.assertEqual(etat(), "hidden")
        pousseur.fermer()
        pousseur.fermer()  # un deuxième clic ne doit rien casser
        self.assertEqual(etat(), "normal")


class TestParametres(Ecran):
    def setUp(self):
        super().setUp()
        self.choix, self.allume, a = {}, False, self.app
        a.reglages, a.regler = lambda: dict(self.choix), self.regler
        a.choix_theme, a.changer_theme, a.droits, a.etat_maj, a.chercher_maj, a.visiter, a.dossier = "auto", mock.Mock(), mock.Mock(garde=False), "", mock.Mock(), mock.Mock(), Path("ici")
        self.sons = {nom: mock.patch.object(page_parametres.bruits, nom).start() for nom in ("fini", "cran", "essayer")}
        mock.patch.object(page_parametres.demarrage, "actif", lambda: self.allume).start()
        self.activer = mock.patch.object(page_parametres.demarrage, "activer").start()  # aucun raccourci sur le vrai PC
        self.desactiver = mock.patch.object(page_parametres.demarrage, "desactiver").start()
        self.ecrans = list(ECRANS)
        mock.patch.object(page_parametres.moniteurs, "liste", lambda: list(self.ecrans)).start()  # pas ceux de ce PC
        a.choisir_ecran, a.ecran_actuel = mock.Mock(side_effect=lambda v: self.regler("fenetre", v)), lambda ecrans: ecrans[0]
        self.site, self.dossier = mock.patch.object(page_parametres.webbrowser, "open").start(), mock.patch.object(page_parametres, "ouvrir_dossier").start()

    def regler(self, nom, valeur):
        self.choix = {k: v for k, v in {**self.choix, nom: valeur}.items() if v}

    def page(self):
        p = PageParametres(self.racine, self.app)
        p.pack(fill="both", expand=True)
        p.montrer()
        self.racine.update()
        return p

    def choisie(self, cartes):
        return [cle for cle, x in cartes.items() if x.choisie]

    def test_ce_qu_elle_montre_en_arrivant(self):
        self.choix, self.allume, self.app.choix_theme = {"images": "60", "son_cran": "non", "croix": "quitter"}, True, "clair"
        p = self.page()
        self.assertEqual((self.choisie(p.themes), self.choisie(p.images)), (["clair"], ["60"]))
        self.assertEqual({cle: x[1].allume for cle, x in p.lignes.items() if hasattr(x[1], "allume")}, {"son_fini": True, "son_cran": False, "demarrage": True, "croix": False, "messages": True, "pilote_alerte": True})
        self.assertIn("arrête Vigie", p.lignes["croix"][2]["text"])

    def test_ecrans(self):
        """Le dessin montre où Vigie s'ouvrira ; un clic, les flèches ou les cartes changent ce choix."""
        p = self.page()
        plan = p.plan_ecrans
        self.assertEqual((self.choisie(p.modes), plan.ecrans[plan.cible], bool(p.a_choisir.winfo_manager())), (["fixe"], MILIEU, True))
        x, y, large, haut = plan.cases[0]
        plan.event_generate("<Motion>", x=int(x + large / 2), y=int(y + haut / 2))
        plan.event_generate("<Button-1>", x=int(x + large / 2), y=int(y + haut / 2))
        self.racine.update()
        self.assertEqual((self.choix["fenetre"], plan.cible, str(plan["cursor"])), (GAUCHE.nom, 0, "hand2"))
        self.touche(plan, "<Right>")
        self.assertEqual((self.choix["fenetre"], plan.cible), (MILIEU.nom, 1))
        for mode, dit in (("souris", "est ta souris"), ("dernier", "dernière place"), ("fixe", "s'ouvre sur")):
            p._changer_mode(mode)
            self.assertEqual(self.choisie(p.modes), [mode])
            self.assertIn(dit, p.dire_ecran["text"])
        p.partir()
        self.assertIsNone(p.veille)

    def test_identifier_les_ecrans(self):
        """Une Vigie par écran, avec son numéro ; un second appui remplace les premières."""
        self.page().identifier.invoke()
        premieres = list(self.racine.numeros)
        self.assertEqual([a.numero for a in premieres], [1, 2])
        for a in premieres:
            a.entrer()
            a.parler()
        self.racine.update()
        self.assertEqual(premieres[0].toile.itemcget("numero", "text"), "1")
        self.page().identifier.invoke()
        self.assertFalse(any(a.winfo_exists() for a in premieres))
        for a in self.racine.numeros:
            a.destroy()

    def test_ecran_debranche_ou_unique(self):
        self.choix = {"fenetre": GAUCHE.nom}
        del self.ecrans[0]
        p = self.page()
        self.assertEqual((p.plan_ecrans.cible, p.a_choisir.winfo_manager(), self.choix["fenetre"]), (0, "", GAUCHE.nom))  # le choix est gardé
        self.assertIn("Un seul écran", p.dire_ecran["text"])
        self.ecrans[:] = [GAUCHE._replace(nom="autre"), MILIEU]
        p.regarder_les_ecrans()
        self.assertIn("pas branché", p.dire_ecran["text"])
        self.assertTrue(p.a_choisir.winfo_manager())

    def test_theme(self):
        p = self.page()
        self.touche(p.themes["sombre"], "<space>")
        self.assertEqual((self.app.changer_theme.call_args.args, self.choisie(p.themes)), (("sombre",), ["sombre"]))
        for windows, dit in (("sombre", "Suit Windows : sombre en ce moment"), ("clair", "Suit Windows : clair en ce moment")):
            with mock.patch.object(page_parametres, "theme_de_windows", lambda windows=windows: windows):
                p.repeindre()
            self.assertEqual(p.themes["auto"].itemcget("detail", "text"), dit)

    def test_images(self):
        """Celles de l'écran où est Vigie sont écrites ; sans savoir, aucun nombre inventé."""
        for hz, dit in ((165, "165 images par seconde, comme ton écran"), (0, "Autant d'images que ton écran en montre")):
            with mock.patch.object(page_parametres.jeu, "hz_autour", lambda _, hz=hz: hz):
                p = self.page()
            self.assertEqual(p.images[""].itemcget("detail", "text"), dit)
        for cle in ("aucune", "60", ""):
            p._changer_images(cle)
            self.assertEqual((self.choix.get("images", ""), self.choisie(p.images)), (cle, [cle]))
        with mock.patch.object(page_parametres.mouvement, "windows_en_veut", lambda: False):
            p.montrer()
            self.racine.update()
            self.assertTrue(p.avis.winfo_manager())
        p.montrer()
        self.assertFalse(p.avis.winfo_manager())

    def test_sons(self):
        """Allumer un son le fait entendre ; le volume aussi, à chaque barre, et celui de départ n'a pas à être retenu."""
        p = self.page()
        for _ in range(2):
            self.touche(p.lignes["son_fini"][0], "<Button-1>")
        self.assertEqual((self.choix, self.sons["fini"].call_count), ({}, 2))
        p._changer_son("son_cran", False, page_parametres.bruits.cran)
        self.assertEqual(self.choix, {"son_cran": "non"})
        self.assertEqual(p.niveau["text"], "Par défaut")
        for niveau, retenu, dit in ((8, "8", "8 sur 10"), (99, "10", "10 sur 10"), (5, "5", "5 sur 10"), (-3, None, "Par défaut")):
            p.volume.choisir(niveau)
            self.assertEqual((self.choix.get("volume"), p.niveau["text"]), (retenu, dit))
        self.assertEqual(self.sons["essayer"].call_count, 4)
        p.volume.choisir(1)  # rien n'a changé : aucun bruit
        self.assertEqual(self.sons["essayer"].call_count, 4)

    def test_ecouter(self):
        """Même coupés, et sans rien changer aux réglages."""
        self.choix = {"son_fini": "non", "son_cran": "non"}
        p, essayer = self.page(), self.sons["essayer"]
        boutons = [x for cle in ("son_fini", "son_cran") for x in p.lignes[cle][0].master.winfo_children() if isinstance(x, dessin.Bouton)]
        self.assertEqual([x["text"] for x in boutons], ["Écouter", "Écouter"])
        boutons[0].invoke()
        essayer.assert_called_once_with("fini")
        boutons[1].invoke()
        self.attendre(lambda: essayer.call_count == 1 + page_parametres.CRANS)
        self.assertEqual((essayer.call_args, self.choix), (mock.call("cran"), {"son_fini": "non", "son_cran": "non"}))

    def test_demarrage(self):
        """L'interrupteur répond tout de suite. Si Windows refuse, il revient et le dit ; un second clic attend le premier."""
        p, barriere = self.page(), threading.Event()
        interrupteur = p.lignes["demarrage"][1]

        def ranger():
            barriere.wait(5)
            self.allume = True

        self.activer.side_effect = ranger
        p._changer_demarrage(True)
        p._changer_demarrage(False)
        self.assertEqual((interrupteur.allume, self.desactiver.called), (True, False))
        barriere.set()
        self.attendre(lambda: not p.occupe)
        self.assertTrue(interrupteur.allume)
        self.desactiver.side_effect = OSError
        p._changer_demarrage(False)
        self.attendre(lambda: not p.occupe)
        self.assertEqual((interrupteur.allume, "refusé" in p.lignes["demarrage"][2]["text"]), (True, True))
        self.allume = False  # changé depuis l'écran Démarrage
        p.montrer()
        self.assertFalse(interrupteur.allume)
        self.activer.side_effect = subprocess.CalledProcessError(1, "powershell")
        p._changer_demarrage(True)
        self.attendre(lambda: not p.occupe)
        self.assertFalse(interrupteur.allume)

    def test_croix_et_messages(self):
        p = self.page()
        for cle, valeur, coupe, allume in (("croix", "quitter", "arrête Vigie", "surveille encore"), ("messages", "non", "ne te prévient plus", "Par exemple")):
            for choix, dit in (({cle: valeur}, coupe), ({}, allume)):
                self.touche(p.lignes[cle][0], "<Button-1>")
                self.assertEqual((self.choix, dit in p.lignes[cle][2]["text"]), (choix, True))

    def test_fenetre_cachee(self):
        """Ses images rendent leur mémoire, et reviennent toutes avec l'écran."""
        p, images = self.page(), lambda p: [n for x in p._dessins for n in (x.photos if hasattr(x, "photos") else [x.photo]) if n]
        avant = len(images(p))
        self.assertGreaterEqual(avant, len(p._dessins))
        p.liberer()
        self.assertEqual(images(p), [])
        p.montrer()
        self.assertEqual(len(images(p)), avant)

    def test_acces(self):
        """Rien à demander ici : seulement de quoi le retirer, une fois donné."""
        p = self.page()
        self.assertFalse(p.acces.winfo_manager())
        self.app.droits.garde = True
        p.droits_changes()
        self.assertTrue(p.acces.winfo_manager())
        self.touche(p.acces, "<Button-1>")
        self.assertEqual(self.app.ecrans, ["acces"])

    def test_a_propos(self):
        p = self.page()
        self.assertFalse(p.chercher.actif)  # depuis ses sources, rien à remplacer
        with mock.patch.object(page_parametres.demarrage, "INSTALLE", True):
            for etat, dit, actif in (("", "toute seule", True), ("cherche", "regarde", False), ("à jour", "dernière version", True), ("ratée", "n'a pas marché", True), ("prête", "prête", True), ("jeu", "après ta partie", True)):
                self.app.etat_maj = etat
                p.dire_maj()
                self.assertEqual((dit in p.etat["text"], p.chercher.actif), (True, actif), etat)
            p.chercher.invoke()
        self.assertEqual(self.app.chercher_maj.call_count, 1)

    def test_tout_se_dessine(self):
        """Dans les deux thèmes, à toutes les étapes, même toute petite : aucune image ratée."""
        p = self.page()
        self.addCleanup(dessin.choisir_theme, "sombre")
        for largeur in (900, 300):
            self.racine.geometry(f"{largeur}x700")
            self.racine.update()
            for nom in ("clair", "sombre"):
                dessin.reteindre(self.racine, nom)
                for carte in (*p.themes.values(), *p.images.values()):
                    for x in (0.0, 0.3, 0.5, 1.0):
                        carte.vie = carte.temps = carte.force = carte.lueur = x
                        carte.repeindre()
                for vignette in p.vignettes:
                    for part in (0.0, 0.4, 1.0):
                        for vie in (0.0, 0.5, 1.0):
                            vignette.part, vignette.vie = part, vie
                            vignette.repeindre()

    def test_les_deux_themes_cote_a_cote(self):
        p = self.page()
        carte = p.themes["auto"]
        photo, h = carte.photos["scene"], carte.px(12)
        gauche, droite = (photo.get(x, h) for x in (photo.width() // 4, 3 * photo.width() // 4))
        self.assertGreater(sum(gauche), 600)
        self.assertLess(sum(droite), 150)

    def test_la_balle(self):
        self.assertEqual([_aller_retour(x, 100) for x in (0, 30, 100, 150, 200, -30)], [100, 70, 0, 50, 100, 70])
        p = self.page()
        soixante = p.images["60"]

        def image(t):
            soixante.temps = t
            soixante._mettre_en_scene()
            return soixante.photos["scene"].tk.call(soixante.photos["scene"], "data")

        pas = 1 / (60 * COURSE_S)
        self.assertEqual(image(40.2 * pas), image(40.8 * pas))  # entre deux de ses images, elle ne bouge pas
        self.assertNotEqual(image(40.2 * pas), image(41.2 * pas))

    def test_mascotte(self):
        """Ses yeux s'ouvrent sous la souris, clignent au clic, et le V revient."""
        m = self.page().mascotte

        def image():
            return m.photo.tk.call(m.photo, "data")

        v = image()
        m.eveiller()
        self.assertEqual(m.temps, Mascotte.OUVERTS)
        self.assertNotEqual(image(), v)
        m.cligner()
        self.assertEqual(m.temps, Mascotte.OUVERTS)
        m.endormir()
        self.assertEqual((m.temps, image()), (mascotte.POSE_S, v))
        m.cligner()
        self.assertEqual(image(), v)


if __name__ == "__main__":
    import unittest

    unittest.main()
