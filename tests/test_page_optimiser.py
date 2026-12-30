"""La page Optimisation : tuiles, rangées, jeux, et ce qui les relie. Rien ici ne touche au PC : les actions sont fausses."""

import gc
import threading
import tkinter as tk
import unittest
from unittest import mock

import dessin
import page_optimiser
from controle import Point
from jeu import A_VOIR, NEUTRE, Ligne
from optimiser import A_REDEMARRER, ORDRE, REDEMARRER, RELIRE, Position, Reglage, Vue, _deux_positions, intitule
from optimiser_jeux import AUCUN, Jeux
from page_optimiser import REPOS, Jeu, PageOptimiser, Rangee, Repli
from pilotes import Resultat
from test_page_liste import Ecran

VERT, ORANGE = dessin.COULEURS["ok"], dessin.COULEURS["alerte"]
SAIN = Vue(False, [], [], AUCUN, [], {}, [])


def tuile(cle, allumee=False, nom=None):
    return _deux_positions(cle, nom or f"Nom de {cle}", allumee, "Allumé.", f"faire:{cle}\t0", f"faire:{cle}\t1", "Éteint.")


def point(titre, tout=True, etat=A_VOIR, bouton="Corriger", note="", detail="Parce que."):
    return Point(0, Ligne(etat, titre, detail, bouton, f"faire:corriger\t{titre}" if bouton else "", note=note), (), tout)


def partie(nom, pris=0, note="", niveaux=("", "equilibre", "images")):
    return Ligne(NEUTRE, nom, "Ce qui baisse : ombres.", choix=tuple((page_optimiser.NIVEAUX[x], f"faire:jeu\t{nom}\t{x}", i == pris) for i, x in enumerate(niveaux)), note=note)


class Base(Ecran):
    def ouvrir(self, vue=SAIN, **reste):
        """La page, remplie sans attendre de vérification. Une action attend `self.libre`, puis donne la réponse prévue pour elle."""
        self.libre, self.demandes, self.reponses, self.relues = threading.Event(), [], {}, []
        self.libre.set()
        self.addCleanup(self.libre.set)

        def agir(demande):
            self.demandes.append(demande)
            self.libre.wait(5)
            return self.reponses.get(demande, (True, "C'est fait."))

        def verifier():
            self.relues.append(1)
            return Resultat(intitule(len(self.vue.problemes), 0), self.vue, "Relu.")

        self.vue = vue._replace(**reste)
        self.p = PageOptimiser(self.racine, self.app, verifier, agir)
        self.p.pack(fill="both", expand=True)
        self.racine.update()
        self.remplir()
        return self.p

    def remplir(self, **reste):
        self.vue = self.vue._replace(**reste)
        self.p.affiche, self.p.verifie = self.vue, 1
        self.p._remplir(self.vue)
        self.racine.update()

    def fini(self):
        self.attendre(lambda: not self.p.file and self.p.faits.empty())

    def clic(self, widget):
        """Un vrai clic : la souris arrive, appuie, puis reste."""
        widget.event_generate("<Enter>")
        widget.event_generate("<Button-1>", x=widget.winfo_width() // 2, y=5)
        self.racine.update()

    def verifier(self):
        """Une vérification complète, comme « Vérifier maintenant »."""
        with mock.patch.object(self.p, "after", lambda ms, f, *a: tk.Misc.after(self.p, min(ms, 5), f, *a)):
            self.p.lancer()
            self.attendre(lambda: not self.p.en_cours)

    @property
    def titre(self):
        return self.p.champ.titre["text"]

    def la_tuile(self, cle):
        return next(x for x in self.p.grille.tuiles if x.reglage.cle == cle)

    def rangee(self, titre):
        return next(x for x in self.dedans(self.p, Rangee) if x.ligne.titre == titre)

    def lu(self, widget):
        """Son texte, sans les espaces qui empêchent d'aller à la ligne."""
        return widget["text"].replace("\xa0", " ")

    def visibles(self, parent=None):
        """Les boutons qu'on peut voir, dans l'ordre."""
        return [x["text"] for x in self.dedans(parent or self.p.zone.contenu, dessin.Bouton) if x.winfo_ismapped()]


class TestTuiles(Base):
    def dit(self, x):
        return x.itemcget("mot", "text")

    def test_change_de_theme(self):
        """Ses dessins seront refaits aux nouvelles couleurs."""
        page = self.ouvrir()
        page.images = {("ancien",): None}
        page.repeindre()
        self.assertEqual(page.images, {})

    def test_un_clic_change_la_position(self):
        self.ouvrir(reglages=[tuile("priorite"), tuile("souris", True)])
        x = self.la_tuile("priorite")
        self.assertEqual((self.dit(x), self.p.nombre["text"], self.titre), ("Coupé", "1 activé, 1 coupé", "1 réglage conseillé à activer"))
        self.libre.clear()
        self.clic(x)
        self.assertEqual(self.dit(x), "En cours…")
        self.clic(x)  # impatient
        self.libre.set()
        self.fini()
        self.assertEqual((self.demandes, self.dit(x), x.itemcget("mot", "fill"), self.p.nombre["text"], self.titre), (["priorite\t1"], "Activé", dessin.COULEURS["accent"], "2 activés", "Ton PC est bien réglé"))
        self.clic(x)
        self.fini()
        self.assertEqual((self.demandes[1:], self.dit(x), self.p.nombre["text"]), (["priorite\t0"], "Coupé", "1 activé, 1 coupé"))

    def test_refusee_elle_ne_bouge_pas(self):
        self.ouvrir(reglages=[tuile("modejeu")])
        x = self.la_tuile("modejeu")
        self.reponses["modejeu\t1"] = False, "Windows a refusé ce réglage. Rien n'a changé."
        self.clic(x)
        self.fini()
        self.assertEqual((self.dit(x), self.p.nombre["text"]), ("Coupé", "0 activé, 1 coupé"))
        self.assertEqual((self.lu(self.p.aide), self.p.aide["fg"]), ("Windows a refusé ce réglage. Rien n'a changé.", ORANGE))

    def test_trois_positions(self):
        mots = ("Coupé", ""), ("Auto", "1"), ("Toujours", "2")
        self.ouvrir(reglages=[Reglage("energie", "Pleine puissance", tuple(Position(mot, bool(x), f"Aide {mot}.", f"faire:energie\t{x}") for mot, x in mots), 0)])
        x, dits = self.la_tuile("energie"), []
        for _ in range(3):
            self.clic(x)
            self.fini()
            dits.append(self.dit(x))
        self.assertEqual((self.demandes, dits), (["energie\t1", "energie\t2", "energie\t"], ["Auto", "Toujours", "Coupé"]))

    def test_les_clics_attendent_leur_tour(self):
        self.ouvrir(reglages=[tuile("priorite"), tuile("modejeu"), tuile("son")])
        self.libre.clear()
        for cle in ("son", "priorite", "modejeu"):
            self.clic(self.la_tuile(cle))
        self.assertEqual([self.dit(self.la_tuile(x)) for x in ("son", "priorite", "modejeu")], ["En cours…", "En attente…", "En attente…"])
        self.libre.set()
        self.fini()
        self.assertEqual(self.demandes, ["son\t1", "priorite\t1", "modejeu\t1"])
        self.assertEqual(self.p.nombre["text"], "3 activés")

    def test_page_de_windows(self):
        """La localisation coupée par quelqu'un d'autre : Vigie ouvre la page, et la tuile ne prétend rien."""
        ailleurs = _deux_positions("position", "Bloquer la localisation", True, "Allumé.", "ms-settings:x", "faire:corriger\tposition")
        self.ouvrir(reglages=[ailleurs, _deux_positions("ecran", "Écran plus fluide", False, "", "faire:ecran avant", "")])
        self.clic(self.la_tuile("position"))
        self.assertEqual((self.windows.call_args.args, self.dit(self.la_tuile("position"))), (("ms-settings:x",), "Activé"))
        self.windows.side_effect = OSError(2, "Introuvable")
        self.clic(self.la_tuile("position"))
        self.assertEqual((self.lu(self.p.aide), self.p.aide["fg"]), ("Impossible de l'ouvrir : Introuvable.", ORANGE))
        self.clic(self.la_tuile("ecran"))  # rien à demander : elle attend la prochaine vérification
        self.assertEqual((self.demandes, self.windows.call_count, self.dit(self.la_tuile("ecran"))), ([], 2, "Coupé"))

    def test_au_clavier(self):
        self.ouvrir(reglages=[tuile("priorite")])
        x = self.la_tuile("priorite")
        for nom in ("<Return>", "<space>"):
            self.touche(x, nom)
            self.fini()
        self.assertEqual(self.demandes, ["priorite\t1", "priorite\t0"])
        with mock.patch.object(x, "peindre"):
            x._viser("vise", True)
        self.assertEqual(self.lu(self.p.aide), "Éteint.")  # au clavier aussi, on sait ce qu'elle fait

    def test_explication_puis_ce_qui_vient_de_se_passer(self):
        self.ouvrir(reglages=[tuile("priorite"), tuile("souris", True)])
        x, autre = self.la_tuile("priorite"), self.la_tuile("souris")
        self.assertEqual(self.lu(self.p.aide), REPOS)
        x.event_generate("<Enter>")
        self.assertEqual(self.lu(self.p.aide), "Éteint.")
        x.event_generate("<Leave>")
        self.assertEqual(self.lu(self.p.aide), REPOS)
        self.reponses["priorite\t1"] = True, "C'est activé, dès ton prochain jeu."
        self.clic(x)
        self.fini()
        self.assertEqual(self.lu(self.p.aide), "C'est activé, dès ton prochain jeu.")
        x.event_generate("<Leave>")
        self.assertEqual(self.lu(self.p.aide), "C'est activé, dès ton prochain jeu.")  # le temps de la lire
        # Partie voir une autre tuile : la phrase dit de laquelle elle parle, sans effacer l'explication qu'on lit.
        self.libre.clear()
        self.clic(x)
        x.event_generate("<Leave>")
        autre.event_generate("<Enter>")
        self.libre.set()
        self.fini()
        self.assertEqual(self.lu(self.p.aide), "Allumé.")
        autre.event_generate("<Leave>")
        self.assertEqual(self.lu(self.p.aide), "Nom de priorite : c'est fait.")

    def test_nom_long(self):
        self.ouvrir(reglages=[tuile("priorite", nom="Un nom vraiment beaucoup trop long pour tenir sur deux lignes dans une si petite tuile"), tuile("son", nom="Son du jeu intact en appel")])
        noms = [self.la_tuile(x).itemcget("nom", "text") for x in ("priorite", "son")]
        self.assertTrue(noms[0].endswith("…"), noms)
        self.assertEqual(noms[1], "Son du jeu intact en appel")
        for x in self.p.grille.tuiles:
            gauche, haut, droite, bas = x.bbox("nom")
            self.assertTrue(gauche >= 0 and droite <= x.winfo_width() and haut > x.MARGE + 2 * x.ROND and bas <= x.winfo_height())

    def test_toutes_les_largeurs(self):
        """Autant de colonnes que possible, sans trou ni chevauchement, jusqu'au bord droit."""
        self.ouvrir(reglages=[tuile(x) for x in ORDRE])
        for large in (900, 640, 1500):
            self.racine.geometry(f"{large}x700")
            self.racine.update()
            g = self.p.grille
            places = [(x.winfo_x(), x.winfo_y(), x.winfo_width()) for x in g.tuiles]
            premiere = [x for x in places if x[1] == 0]
            self.assertTrue(all(b[0] - a[0] - a[2] in (g.ECART, g.ECART + 1) for a, b in zip(premiere, premiere[1:])), places)
            self.assertTrue(0 <= g.winfo_width() - premiere[-1][0] - premiere[-1][2] <= 1, places)
            self.assertGreaterEqual(places[0][2], g.LARGEUR)
            self.assertEqual(g.winfo_height(), places[-1][1] + g.tuiles[0].HAUTEUR + g.ECART)
            self.assertLessEqual(len(g.plaques), 1)  # toutes éteintes : une seule image pour les douze

    def test_une_tuile_de_plus_prend_sa_place(self):
        self.ouvrir(reglages=[tuile("priorite"), tuile("son")])
        for x in (tuile("trim", True), tuile("modejeu", True), tuile("son", True)):
            self.p.grille.recevoir(x)
        self.assertEqual([(x.reglage.cle, x.reglage.rang) for x in self.p.grille.tuiles], [("priorite", 0), ("modejeu", 1), ("son", 1), ("trim", 1)])

    def test_chaque_reglage_a_son_image(self):
        self.assertEqual(set(page_optimiser.ICONES), set(ORDRE))


class TestRangees(Base):
    def test_corrigee_elle_devient_une_tuile(self):
        self.ouvrir(reglages=[tuile("priorite", True)], problemes=[point("un"), point("deux", tout=False)])
        self.assertEqual((self.titre, self.p.champ.etat), ("2 choses à corriger", "alerte"))
        self.reponses["corriger\tun"] = True, "C'est fait.", tuile("trim", True, "Entretien des SSD")
        un = self.rangee("un")
        un.bouton.invoke()
        self.assertEqual(un.bouton["text"], "En cours…")
        self.fini()
        self.assertEqual((self.titre, self.p.nombre["text"], self.la_tuile("trim").reglage.nom), ("1 chose à corriger", "2 activés", "Entretien des SSD"))
        self.assertEqual((un.marque["text"], un.marque["fg"], bool(un.bouton.winfo_manager())), ("v", VERT, False))
        self.assertEqual((self.lu(un.detail), bool(un.detail.winfo_manager())), ("C'est fait.", True))
        self.reponses["corriger\tdeux"] = True, "C'est fait."
        self.rangee("deux").bouton.invoke()
        self.fini()
        self.assertEqual((self.titre, self.p.champ.etat), ("Ton PC est bien réglé", "ok"))

    def test_refusee(self):
        self.ouvrir(problemes=[point("un", note="Windows te demandera ton accord.")])
        un = self.rangee("un")
        self.assertTrue(un.note.winfo_manager())
        self.reponses["corriger\tun"] = False, "Sans ton accord, rien ne change."
        un.bouton.invoke()
        self.fini()
        self.assertEqual((self.titre, un.marque["text"], un.bouton["text"], self.lu(un.detail), un.detail["fg"]), ("1 chose à corriger", "!", "Réessayer", "Sans ton accord, rien ne change.", ORANGE))
        self.assertFalse(un.note.winfo_manager())  # la réponse remplace l'avertissement
        self.reponses["corriger\tun"] = False, "Fais-le toi-même.", ("Ouvrir le réglage", "ms-settings:x")
        un.bouton.invoke()
        self.fini()
        self.assertEqual(un.bouton["text"], "Ouvrir le réglage")
        un.bouton.invoke()
        self.windows.assert_called_once_with("ms-settings:x")

    def test_aller_et_retour(self):
        """« Ne plus lancer », puis « Réactiver » : c'est de nouveau à corriger."""
        self.ouvrir(problemes=[point("Steam"), point("autre")])
        x = self.rangee("Steam")
        self.reponses = {"corriger\tSteam": (True, "Coupé.", ("Réactiver", "faire:activer")), "activer": (True, "Remis.", ("Ne plus lancer", "faire:corriger\tSteam"))}
        dits = []
        for _ in range(3):
            x.bouton.invoke()
            self.fini()
            dits.append((self.titre, x.marque["text"], x.bouton["text"]))
        self.assertEqual(dits, [("1 chose à corriger", "v", "Réactiver"), ("2 choses à corriger", "!", "Ne plus lancer"), ("1 chose à corriger", "v", "Réactiver")])

    def test_etapes_a_suivre(self):
        """Rien n'est encore fait : ni coche, ni compte qui baisse."""
        self.ouvrir(problemes=[point("Resizable BAR", tout=False, bouton="Voir les étapes")])
        x = self.rangee("Resizable BAR")
        self.reponses["corriger\tResizable BAR"] = None, "Prends ces lignes en photo.", ("Redémarrer dans le BIOS", "faire:bios")
        avant = x.marque["text"]
        x.bouton.invoke()
        self.fini()
        self.assertEqual((self.titre, x.marque["text"], x.bouton["text"], self.lu(x.detail)), ("1 chose à corriger", avant, "Redémarrer dans le BIOS", "Prends ces lignes en photo."))

    def test_garder_ou_revenir_tout_seul(self):
        """Un nouveau rythme d'écran : sans clic à temps, l'autre lien est suivi ; un clic arrête le compte."""
        for clic, attendu in ((False, "rendre"), (True, "garder")):
            mock.patch.object(page_optimiser, "SECONDE_MS", 5).start()
            p = self.ouvrir(problemes=[point("Écran")])
            self.reponses = {"corriger\tÉcran": (None, "Tout s'affiche bien ?", ("Garder", "faire:garder", 2, "faire:rendre")), "garder": (True, "Gardé."), "rendre": (False, "Revenu comme avant.")}
            x, vus = self.rangee("Écran"), []

            def proposer(texte, lien, libre=True):
                Rangee._proposer(x, texte, lien, libre)
                if texte == "Garder (1)":
                    p.lancer()  # ni vérification, ni relance de Vigie pendant l'essai
                    vus.append((p.en_cours, p.occupee, x.marque["text"]))
                    if clic:
                        page_optimiser.SECONDE_MS = 60_000  # le clic arrive toujours avant la fin du compte
                        x.after(1, x.bouton.invoke)
                vus.append(texte)

            x._proposer = proposer
            x.bouton.invoke()
            self.attendre(lambda: self.relues and not p.occupee)
            self.assertEqual(vus[:5], ["En cours…", "Garder", "Garder (2)", (False, True, "!"), "Garder (1)"])
            self.assertEqual((self.demandes[1:], len(self.relues)), ([attendu], 1))  # la vérification demandée pendant l'essai vient après
            self.assertEqual(self.minuteurs(), ())  # le compte est bien arrêté
            p.destroy()

    def test_reessayer_apres_un_essai(self):
        """L'écran est revenu comme avant : « Réessayer » recommence l'essai, il ne redemande pas de garder."""
        mock.patch.object(page_optimiser, "SECONDE_MS", 1).start()
        self.ouvrir(problemes=[point("Écran")])
        self.reponses = {"corriger\tÉcran": (None, "Ça va ?", ("Garder", "faire:garder", 1, "faire:rendre")), "rendre": (False, "Revenu comme avant.")}
        x = self.rangee("Écran")
        for n in (2, 4):
            x.bouton.invoke()
            self.attendre(lambda: len(self.demandes) == n and not self.p.occupee)
            self.assertEqual(x.bouton["text"], "Réessayer")
        self.assertEqual(self.demandes, ["corriger\tÉcran", "rendre"] * 2)

    def test_sous_la_souris_rien_ne_bouge(self):
        """Une tuile de plus ajoute une ligne de tuiles : la rangée qu'on vient de cliquer reste où elle était."""
        self.racine.geometry("860x420")
        self.ouvrir(reglages=[tuile(x) for x in ORDRE[:8]], problemes=[point(f"n° {i}") for i in range(9)])
        self.assertEqual([len([x for x in self.p.grille.tuiles if x.winfo_y() == y]) for y in sorted({x.winfo_y() for x in self.p.grille.tuiles})], [4, 4])
        self.p.zone.defiler(150)
        self.racine.update()
        x = self.rangee("n° 3")
        self.reponses["corriger\tn° 3"] = True, "C'est fait.", tuile("trim", True)
        avant, haut = x.winfo_rooty(), self.p.grille.winfo_height()
        x.bouton.invoke()
        self.fini()
        self.racine.update()
        self.assertGreater(self.p.grille.winfo_height(), haut)
        self.assertAlmostEqual(x.winfo_rooty(), avant, delta=1)

    def test_les_moins_presses_sont_replies(self):
        self.ouvrir(problemes=[point("pressé"), point("à essayer", etat=NEUTRE), point("aussi", etat=NEUTRE)])
        self.assertEqual([x.ligne.titre for x in self.p.rangees if x.winfo_ismapped()], ["pressé"])
        (repli,) = self.dedans(self.p.zone.contenu, Repli)
        self.assertEqual((self.lu(repli.titre.nom), self.titre), ("2 autres", "3 choses à corriger"))
        self.clic(repli.titre)
        self.assertEqual(len([x for x in self.p.rangees if x.winfo_ismapped()]), 3)
        # Rien de pressé : les montrer directement, et sans couleur d'alerte.
        self.remplir(problemes=[point("à essayer", etat=NEUTRE)])
        self.assertEqual((self.dedans(self.p.zone.contenu, Repli), self.p.rangees[0].winfo_ismapped(), self.p.champ.etat), ([], True, "doux"))

    def test_ce_que_vigie_ne_peut_pas_faire(self):
        """L'outil gris : à faire soi-même. Le triangle : un clic suffit."""
        self.ouvrir(problemes=[point("clic"), point("main", bouton=""), Point(0, Ligne(A_VOIR, "bios", "", "Voir les étapes", "faire:bios\tbar"), (), False)])
        self.assertEqual([x.marque["text"] for x in self.p.rangees], ["!", page_optimiser.OUTIL, page_optimiser.OUTIL])


class TestEnsemble(Base):
    def test_tout_corriger(self):
        """D'abord ce que Vigie va faire, puis une seule demande."""
        note = "Windows te demandera ton accord."
        problemes = [point("un", note=note), point("deux", note="L'image se coupe une seconde. Windows te demandera ton accord, puis il faudra redémarrer."), point("trois", tout=False), point("quatre", etat=NEUTRE)]
        self.ouvrir(problemes=problemes)
        self.assertTrue(self.p.tout.winfo_ismapped())
        self.p.tout.invoke()
        self.racine.update()
        accord = self.p.accord
        self.assertEqual((self.demandes, self.p.tout.winfo_ismapped()), ([], 0))
        self.assertEqual(self.lu(accord.textes[0]), "Vigie va corriger :\n•  un\n•  deux\n•  quatre")
        # Chaque avertissement une fois, le plus complet.
        self.assertEqual(self.lu(accord.textes[1]), "L'image se coupe une seconde. Windows te demandera ton accord, puis il faudra redémarrer.")
        accord.non.invoke()
        self.racine.geometry("950x700")  # le panneau refermé, la fenêtre s'agrandit encore sans erreur
        self.racine.update()
        self.assertEqual((accord.winfo_exists(), self.p.tout.winfo_ismapped(), self.demandes), (0, 1, []))
        self.p.tout.invoke()
        self.libre.clear()
        self.p.accord.oui.invoke()
        self.racine.update()
        self.assertEqual([self.rangee(x).bouton["text"] for x in ("un", "deux", "trois")], ["En attente…", "En attente…", "Corriger"])
        self.attendre(lambda: self.demandes)
        self.assertEqual(self.demandes, ["tout\tcorriger\tun\ncorriger\tdeux\ncorriger\tquatre"])

    def test_ce_qui_a_ete_refuse_se_lit_apres_la_relecture(self):
        self.ouvrir(problemes=[point("un"), point("deux")])
        self.reponses["tout\tcorriger\tun\ncorriger\tdeux"] = False, "Windows a refusé : deux.", RELIRE
        self.p.tout.invoke()
        self.p.accord.oui.invoke()
        self.vue = self.vue._replace(problemes=[point("deux")])
        self.attendre(lambda: self.relues and not self.p.occupee)
        self.assertEqual((self.titre, [x.ligne.titre for x in self.p.rangees], self.p.accord), ("1 chose à corriger", ["deux"], None))
        orange = [self.lu(x) for x in self.dedans(self.p.zone.contenu, tk.Label) if x["fg"] == ORANGE and x["text"] != "!"]
        self.assertEqual(orange, ["Windows a refusé : deux."])
        self.remplir()
        self.assertNotIn("Windows a refusé", str([x["text"] for x in self.dedans(self.p.zone.contenu, tk.Label)]).replace("\xa0", " "))  # dit une fois

    def test_un_seul_a_corriger(self):
        """Son bouton suffit."""
        self.ouvrir(problemes=[point("un"), point("deux", tout=False), point("trois")])
        self.assertTrue(self.p.tout.winfo_ismapped())
        self.rangee("un").bouton.invoke()
        self.fini()
        self.racine.update()
        self.assertFalse(self.p.tout.winfo_ismapped())  # il n'en reste qu'un que Vigie sache faire

    def test_activer_les_conseilles(self):
        self.ouvrir(reglages=[tuile("priorite"), tuile("fenetre", True), tuile("modejeu"), tuile("enregistrement"), tuile("transparence")])
        self.assertEqual((self.p.conseilles["text"], self.p.conseilles.winfo_ismapped()), ("Activer les réglages conseillés", 1))
        self.p.conseilles.invoke()
        self.fini()
        self.racine.update()
        self.assertEqual((self.demandes, self.p.conseilles.winfo_ismapped()), (["priorite\t1", "modejeu\t1"], 0))
        self.clic(self.la_tuile("modejeu"))
        self.fini()
        self.racine.update()
        self.assertEqual((self.p.conseilles["text"], self.p.conseilles.winfo_ismapped()), ("Activer le réglage conseillé", 1))

    def test_redemarrer(self):
        """Une seule proposition, en bas, même après plusieurs corrections."""
        self.ouvrir(problemes=[point("un"), point("deux")])
        self.assertIsNone(self.p.redemarrage)
        for x in ("un", "deux"):
            self.reponses[f"corriger\t{x}"] = True, "C'est fait.", A_REDEMARRER
            self.rangee(x).bouton.invoke()
            self.fini()
        self.racine.update()
        (x,) = self.dedans(self.p.redemarrage, Rangee)
        self.assertEqual((x.ligne, x.winfo_ismapped(), len([y for y in self.dedans(self.p, Rangee) if y.ligne == REDEMARRER])), (REDEMARRER, 1, 1))
        self.assertGreaterEqual(self.p.redemarrage.winfo_rooty(), self.p.zone.winfo_rooty() + self.p.zone.winfo_height())
        self.reponses["redemarrer\t0"] = None, "Enregistre ton travail.", ("Redémarrer maintenant", "faire:redemarrer\t1")
        x.bouton.invoke()
        self.fini()
        self.p.recevoir([A_REDEMARRER])  # une correction de plus ne le remet pas à zéro
        self.assertEqual((self.demandes[-1], self.dedans(self.p.redemarrage, Rangee), x.bouton["text"]), ("redemarrer\t0", [x], "Redémarrer maintenant"))
        self.remplir(redemarrer=False)
        self.assertIsNone(self.p.redemarrage)
        self.remplir(redemarrer=True)
        self.assertTrue(self.p.redemarrage.winfo_ismapped())


class TestJeux(Base):
    def le_jeu(self, nom):
        return next(x for x in self.p.jeux if x.ligne.titre == nom)

    def test_choisir_un_niveau(self):
        self.ouvrir(jeux=Jeux([partie("Partie")], [], [], []))
        x = self.le_jeu("Partie")
        self.reponses["jeu\tPartie\timages"] = True, "C'est réglé."
        self.libre.clear()
        x.niveaux.event_generate("<Button-1>", x=x.niveaux.winfo_width() - 5, y=5)
        self.assertEqual((x.choisi, x.fait["text"]), ("Fluidité max", "En cours…"))
        x.niveaux.event_generate("<Button-1>", x=5, y=5)  # une chose à la fois
        self.libre.set()
        self.fini()
        self.assertEqual((self.demandes, x.choisi, self.lu(x.fait)), (["jeu\tPartie\timages"], "Fluidité max", "C'est réglé."))
        x.niveaux.event_generate("<Button-1>", x=x.niveaux.winfo_width() - 5, y=5)  # déjà choisi
        self.assertEqual(len(self.demandes), 1)

    def test_refuse(self):
        """Le jeu est ouvert : le niveau d'avant se rallume, avec la raison."""
        self.ouvrir(jeux=Jeux([partie("Partie", 1, "Il est ouvert.")], [], [], []))
        x = self.le_jeu("Partie")
        self.assertTrue(x.note.winfo_manager())
        self.reponses["jeu\tPartie\t"] = False, "Ferme d'abord Partie."
        x.niveaux.event_generate("<Button-1>", x=5, y=5)
        self.fini()
        self.assertEqual((x.choisi, x.fait["text"], self.lu(x.note), x.note["fg"]), ("Équilibré", "", "Ferme d'abord Partie.", ORANGE))

    def test_tous_en_equilibre(self):
        """Ceux que le joueur n'a pas réglés lui-même, et que ça aiderait."""
        jeux = [partie("A"), partie("B"), partie("Réglé", 2), partie("Remis exprès"), partie("C")]
        self.ouvrir(jeux=Jeux(jeux, ["A", "B", "Réglé", "C"], [], []))
        self.assertTrue(self.p.equilibre.winfo_ismapped())
        self.reponses["jeu\tB\tequilibre"] = False, "Ferme d'abord B."
        self.p.equilibre.invoke()
        self.fini()
        self.racine.update()
        self.assertEqual(self.demandes, [f"jeu\t{x}\tequilibre" for x in "ABC"])
        self.assertEqual([x.choisi for x in self.p.jeux], ["Équilibré", "Mes réglages", "Fluidité max", "Mes réglages", "Équilibré"])
        self.assertFalse(self.p.equilibre.winfo_ismapped())  # il n'en reste qu'un

    def test_deux_niveaux_et_fleches(self):
        self.ouvrir(jeux=Jeux([partie("Partie", niveaux=("", "images")), partie("Autre")], ["Autre"], [], []))
        x = self.le_jeu("Partie").niveaux
        self.assertEqual([x._rang(y) for y in (0, x.winfo_width() // 2 - 2, x.winfo_width() // 2 + 2, x.winfo_width() + 9)], [0, 0, 1, 1])
        for nom in ("<Left>", "<Right>", "<Right>", "<Left>"):  # la première et la troisième sont au bout
            self.touche(x, nom)
            self.fini()
        self.assertEqual(self.demandes, ["jeu\tPartie\timages", "jeu\tPartie\t"])

    def test_images_partagees(self):
        """Vingt jeux au même niveau : une seule image."""
        self.ouvrir(jeux=Jeux([partie(f"Jeu {i}", i % 2) for i in range(20)], [], [], []))
        self.assertEqual(len(self.p.images), 2)
        self.racine.geometry("1300x700")
        self.racine.update()
        self.assertEqual(len(self.p.images), 2)  # celles de l'ancienne largeur sont parties

    def test_ailleurs(self):
        self.ouvrir(jeux=Jeux([], [], ["VALORANT", "Overwatch"], []))
        self.assertEqual(self.dedans(self.p.zone.contenu, Jeu), [])
        (repli,) = self.dedans(self.p.zone.contenu, Repli)
        self.assertEqual(self.lu(repli.titre.nom), "À régler dans le menu du jeu : VALORANT, Overwatch")


class TestPage(Base):
    def test_changer_de_theme(self):
        self.ouvrir()
        self.p.images = {"a": 1}
        self.p.repeindre()
        self.assertEqual(self.p.images, {})

    def test_verifier_maintenant(self):
        """Le bouton relance la vérification, sous le cercle."""
        p = self.ouvrir()
        with mock.patch.object(page_optimiser.PageListe, "_montrer_progres") as cercle:
            p.bouton.invoke()
        self.assertEqual((p.en_cours, cercle.call_count), (True, 1))
        self.attendre(lambda: not p.en_cours)
        self.assertEqual(len(self.relues), 1)

    def test_verification_complete(self):
        """Du fil à part jusqu'à l'écran, puis plus rien ne bouge si rien n'a changé."""
        p = self.ouvrir()
        self.vue = SAIN._replace(problemes=[point("à essayer", etat=NEUTRE)])
        for _ in range(2):  # redessinée, puis laissée telle quelle : même couleur
            self.verifier()
            self.assertEqual((self.titre, p.champ.etat), ("1 chose à corriger", "doux"))
        self.vue = SAIN._replace(problemes=[point("un")], reglages=[tuile("priorite")])
        self.verifier()
        self.assertEqual((self.titre, self.lu(p.champ.detail), p.progres), ("1 chose à corriger", "Relu.", None))
        meme = self.rangee("un")
        self.verifier()
        self.assertIs(self.rangee("un"), meme)
        meme.bouton.invoke()
        self.fini()
        self.verifier()  # une action a changé la page : elle se redessine
        self.assertIsNot(self.rangee("un"), meme)
        p.en_cours = True  # une action qui finit pendant une vérification laisse le titre dire qu'elle tourne
        p.champ.dire("Vérification en cours…", "", "doux")
        p.compter()
        self.assertEqual(self.titre, "Vérification en cours…")

    def test_garde_ce_qui_est_deplie_et_la_hauteur(self):
        self.racine.geometry("900x400")
        p = self.ouvrir(problemes=[point(f"n° {i}") for i in range(12)], bons={"Matériel": ["32 Go de mémoire", "SSD"]}, laisser=[Ligne(NEUTRE, "À laisser", "Voilà.")])
        self.touche(self.rangee("n° 2").titre, "<Return>")
        self.dedans(p.zone.contenu, Repli)[-1].titre.basculer()
        p.zone.defiler(200)
        self.racine.update()
        self.assertEqual(round(p.zone.toile.canvasy(0)), 200)
        self.remplir(problemes=[point(f"n° {i}") for i in range(11)])
        self.assertEqual(round(p.zone.toile.canvasy(0)), 200)
        self.assertEqual([x.ligne.titre for x in p.rangees if x.detail.winfo_manager()], ["n° 2"])
        repli = self.dedans(p.zone.contenu, Repli)[-1]
        self.assertEqual((self.lu(repli.titre.nom), repli.titre.ouvert), ("2 points déjà bons", True))
        self.assertIn("32 Go de mémoire, SSD.", [self.lu(x) for x in self.dedans(repli, tk.Label)])
        self.clic(self.rangee("n° 2").titre)
        self.remplir()
        self.assertFalse(self.rangee("n° 2").detail.winfo_manager())

    def test_programmes(self):
        """« Mémoire déjà pleine » mène à la liste, dépliée."""
        programmes = [Ligne(None, "2 programmes ouverts pèsent 3,0 Go"), Ligne(A_VOIR, "Chrome", "Occupe le processeur.", "Fermer", "faire:fermer\tchrome"), Ligne(NEUTRE, "Steam", "900 Mo.", "Fermer", "faire:fermer\tsteam")]
        self.racine.geometry("900x300")
        p = self.ouvrir(problemes=[Point(0, Ligne(A_VOIR, "Mémoire déjà pleine à 91 %", "Ferme.", "Voir lesquels", "voir:programmes"), (), False), *[point(f"n° {i}") for i in range(9)]], programmes=programmes)
        self.assertEqual([x for x in self.dedans(p.zone.contenu, Rangee) if x.ligne.titre == "Chrome"], [])  # rien n'est construit avant
        for _ in range(2):  # déjà déplié : il le reste
            self.rangee("Mémoire déjà pleine à 91 %").bouton.invoke()
            self.racine.update()
            self.assertTrue(p.programmes.titre.ouvert)
        self.assertEqual(self.demandes, [])
        self.reponses["fermer\tsteam"] = True, "Fermé.", ("Rouvrir", "faire:ouvrir\tsteam")
        self.rangee("Steam").bouton.invoke()
        self.fini()
        self.assertEqual((self.rangee("Steam").bouton["text"], self.titre), ("Rouvrir", "10 choses à corriger"))  # fermer un programme n'est pas une correction

    def test_pc_sain(self):
        """Ni colonne vide, ni titre pour ne rien dire."""
        self.ouvrir(reglages=[tuile("priorite", True)], bons={"Matériel": ["SSD"]})
        textes = [self.lu(x) for x in self.dedans(self.p.zone.contenu, tk.Label) if x.winfo_ismapped()]
        self.assertEqual((self.titre, "À corriger" in textes, "Rien à corriger" in textes, "Tes jeux" in textes), ("Ton PC est bien réglé", False, False, False))
        self.assertEqual(self.visibles(), [])
        # Avec des jeux, la colonne de gauche dit pourquoi elle est vide.
        self.remplir(jeux=Jeux([partie("Partie")], [], [], []))
        self.assertIn("Rien à corriger", [self.lu(x) for x in self.dedans(self.p.zone.contenu, tk.Label) if x.winfo_ismapped()])

    def test_deux_colonnes(self):
        """À corriger à gauche, les jeux à droite, sans se toucher, et chaque texte tient dans la sienne."""
        long = "Une explication assez longue pour devoir aller plusieurs fois à la ligne, quelle que soit la largeur de la fenêtre. " * 2
        for large in (700, 1000, 1600):
            self.racine.geometry(f"{large}x700")
            p = self.ouvrir(problemes=[point("un titre plutôt long pour une seule colonne", detail=long, note=long)], jeux=Jeux([partie("Partie")._replace(detail=long, note=long)], [], [], []))
            rangee, jeu = p.rangees[0], p.jeux[0]
            rangee.titre.basculer(), jeu.titre.basculer()
            self.racine.update()
            droite = lambda x: x.winfo_rootx() + x.winfo_width()
            self.assertLess(droite(rangee), jeu.winfo_rootx())
            self.assertLessEqual(droite(jeu), droite(p.zone.toile))
            for boite, textes in ((rangee, (rangee.nom, rangee.note, rangee.detail)), (jeu, (jeu.detail, jeu.note))):
                for x in textes:
                    self.assertLessEqual(x.winfo_reqwidth(), droite(boite) - x.winfo_rootx() + 1, (large, x["text"][:20]))
            self.assertLess(rangee.nom.winfo_rootx() + rangee.nom.winfo_reqwidth(), rangee.bouton.winfo_rootx())
            p.destroy()

    def test_ne_grossit_pas(self):
        """Une page relue souvent ne garde ni ses anciens textes, ni leurs polices, ni leurs images."""
        p = self.ouvrir(problemes=[point("un")], reglages=[tuile("priorite")], jeux=Jeux([partie("Partie")], [], [], []))
        compte = lambda: (gc.collect() and 0, len(p.zone.textes), len(self.dedans(p, tk.Widget)), len(self.racine.tk.call("font", "names")), len(self.racine.tk.call("image", "names")))
        self.remplir()
        avant = compte()
        for _ in range(5):
            self.remplir()
        self.assertEqual(compte(), avant)


class TestAccord(unittest.TestCase):
    def test_arrete_en_route_on_reverifie(self):
        accord = mock.Mock()
        page_optimiser.Accord.finir(accord, False, "Une erreur.")
        self.assertIs(accord.page.a_relire, True)


if __name__ == "__main__":
    unittest.main()
