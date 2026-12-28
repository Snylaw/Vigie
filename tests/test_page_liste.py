import re
import threading
import time
import tkinter as tk
import unittest
from collections import namedtuple
from unittest import mock

import dessin
import icones
import mouvement
import page_liste
from espace import Ligne
from page_liste import EN_COURS, PageListe
from pilotes import Resultat


def px(n):
    return n


class FausseApp:
    """De la vraie fenêtre, seulement ce dont une page a besoin."""

    px, c, acces_complet = staticmethod(px), dessin.COULEURS, False
    ERREUR, ATTENTION, VALIDE, INFORMATION = "x!vi"  # de la largeur d'un pictogramme

    def __init__(self):
        self.ecrans = []  # ceux où un bouton a envoyé

    def aller(self, cle):
        self.ecrans.append(cle)

    def defilant(self, parent):
        return dessin.Defilant(parent, px, self.c)

    def texte(self, parent, texte="", taille=10, gras=False, couleur="texte", fond="fond", **options):
        return tk.Label(parent, text=texte, font=dessin.police(taille, gras), fg=self.c[couleur], bg=self.c[fond], anchor="w", justify="left", bd=0, padx=0, **options)

    def grand(self, parent, texte, taille):
        return tk.Label(parent, text=texte, font=dessin.lettre(taille), fg=self.c["texte"], bg=self.c["fond"], anchor="w", bd=0, padx=0, pady=0)

    def bouton(self, parent, texte, action, principal=False):
        return dessin.Bouton(parent, px, texte, action, principal)


class Ecran(unittest.TestCase):
    """Une fenêtre hors de l'écran, et de quoi faire tourner une page dedans."""

    @classmethod
    def setUpClass(cls):
        cls.racine = tk.Tk()
        cls.racine.overrideredirect(True)
        dessin.preparer_polices(cls.racine)

    @classmethod
    def tearDownClass(cls):
        cls.racine.destroy()

    def setUp(self):
        self.racine.geometry("900x700+-9000+0")
        self.racine.deiconify()
        self.erreurs = []
        self.racine.report_callback_exception = lambda *e: self.erreurs.append(e)
        self.app = FausseApp()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(page_liste, "GUETTER_MS", 5).start()
        self.windows = mock.patch.object(page_liste.os, "startfile", create=True).start()  # aucun test n'ouvre rien sur le PC

    def tearDown(self):
        for minuteur in self.minuteurs():
            self.racine.tk.call("after", "cancel", minuteur)
        for x in self.racine.winfo_children():
            x.destroy()
        self.assertEqual(self.erreurs, [])

    def minuteurs(self):
        return self.racine.tk.splitlist(self.racine.tk.call("after", "info"))

    def attendre(self, vrai):
        """Avec la vraie boucle de Tk, comme Vigie : hors d'elle, un autre fil attend une seconde par image morte qu'il ramasse."""
        fin = time.monotonic() + 5
        while not vrai() and time.monotonic() < fin:
            self.racine.after(5, self.racine.quit)
            self.racine.mainloop()
            self.racine.update()
        self.assertTrue(vrai())

    def touche(self, widget, nom):
        """Comme un appui sur cette touche, sans prendre le clavier à personne."""
        widget.tk.eval(re.sub("%.", "0", widget.bind(nom)))

    def dedans(self, parent, genre):
        """Tout ce qu'il y a de ce genre dans ce cadre."""
        return [y for x in parent.winfo_children() for y in ([x] * isinstance(x, genre) + self.dedans(x, genre))]


class Liste(Ecran):
    def setUp(self):
        super().setUp()
        self.suite = threading.Event()
        self.addCleanup(self.suite.set)
        self.reponse = Resultat("Tout est à jour", [Ligne(2, "Un pilote", "Il est à jour.")], "")

    def verifier(self):
        self.suite.wait(10)
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return self.reponse

    def page(self, **options):
        p = PageListe(self.racine, self.app, "Essai", self.verifier, 60, **options)
        p.pack(fill="both", expand=True)
        self.racine.update()
        p.montrer()
        self.racine.update()
        return p

    def finir(self, p):
        self.suite.set()
        self.attendre(lambda: not p.en_cours)
        self.suite.clear()


class TestAttente(Liste):
    def test_le_cercle_laisse_la_place_au_resultat(self):
        p = self.page()
        s = p.progres
        self.assertTrue(s.winfo_ismapped())
        self.finir(p)
        self.assertIsNone(p.progres)
        self.assertEqual((s.part, s.plein), (1.0, True))  # rempli avant de partir
        self.assertFalse(s.winfo_exists())
        # Relancée d'elle-même, l'ancien résultat reste lisible.
        p.lancer()
        self.assertIsNone(p.progres)
        self.assertEqual(p.champ.titre["text"], EN_COURS)
        self.assertTrue(p.zone.contenu.winfo_children())
        self.finir(p)
        # Demandée d'un clic, le cercle le cache, et il revient ensuite.
        lignes = p.zone.contenu.winfo_children()
        p.bouton.invoke()
        self.racine.update()
        self.assertTrue(p.progres.winfo_ismapped())
        self.assertEqual((p.champ.titre["text"], p.bouton.winfo_ismapped()), ("", False))  # tout est sous le cercle
        self.finir(p)
        self.racine.update()
        self.assertEqual((p.champ.titre["text"], p.bouton.winfo_ismapped()), ("Tout est à jour", True))
        self.assertIsNone(p.progres)
        self.assertEqual(p.zone.contenu.winfo_children(), lignes)

    def test_le_cercle_part_aussi_en_cas_d_echec(self):
        self.reponse = OSError("refusé")
        p = self.page()
        self.assertIsNotNone(p.progres)
        self.finir(p)
        self.assertIsNone(p.progres)
        self.assertEqual(p.champ.titre["text"], "La vérification a échoué")
        self.assertTrue(p.bouton.winfo_manager())

    def test_le_pourcentage_suit_la_duree_habituelle(self):
        """Et le temps restant avec. La fois suivante, la durée est celle qui vient d'être mesurée."""
        p = self.page(duree=1000)
        p.debut -= 500
        p.progres.repartir(p.debut)
        dits = [p.progres.itemcget(x, "text") for x in ("part", "titre", "reste")]
        self.assertEqual(dits, ["45 %", EN_COURS, "Encore environ 9 min"])
        self.finir(p)
        self.assertAlmostEqual(p.duree, 500, delta=5)

    def test_relancee_en_cours_de_route(self):
        """Un seul cercle, qui repart du début."""
        p = self.page()
        s = p.progres
        p.demandes += 1
        self.suite.set()
        self.attendre(lambda: p.lues == 1)
        self.assertIs(p.progres, s)
        self.assertFalse(s.fini)
        self.attendre(lambda: not p.en_cours)
        self.assertEqual(self.dedans(p, dessin.Progression), [])

    def test_le_cercle_se_dessine_seulement_a_l_ecran(self):
        s = self.page().progres
        dessins = []
        s._dessiner = lambda: dessins.append(1)
        s._avancer()
        self.assertEqual(len(dessins), 1)
        self.racine.withdraw()
        self.racine.update()
        dessins.clear()
        s._avancer()
        self.assertEqual(dessins, [])
        self.assertTrue(s.finir())  # personne ne le voit : rien à attendre

    def test_le_tour_se_termine_sous_les_yeux(self):
        s = self.page().progres
        with mock.patch.object(mouvement, "permis", lambda x: True):
            self.assertFalse(s.finir())
            self.attendre(s.finir)
        self.assertEqual([s.itemcget(x, "text") for x in ("part", "titre", "reste")], ["100 %", "Terminé", ""])

    def test_changer_de_theme_pendant_une_verification(self):
        """Le cercle change de couleurs sans repartir."""
        s = self.page().progres
        debut = s.debut
        self.addCleanup(dessin.choisir_theme, "sombre")
        dessin.reteindre(self.racine, "clair")
        self.assertEqual((s["bg"], s.itemcget("part", "fill"), s.debut), (dessin.THEMES["clair"]["fond"], dessin.THEMES["clair"]["texte"], debut))


class TestActions(Liste):
    """Ce que devient un clic sur le bouton d'une ligne."""

    def liste(self, *lignes, **options):
        """La page remplie. Une action attend `self.libre`, puis donne la réponse prévue pour elle."""
        self.libre, self.demandes, self.reponses = threading.Event(), [], {}
        self.libre.set()
        self.addCleanup(self.libre.set)

        def agir(demande):
            self.demandes.append(demande)
            self.libre.wait(5)
            reponse = self.reponses.get(demande, (True, "Fait."))
            if isinstance(reponse, Exception):
                raise reponse
            return reponse

        self.reponse = Resultat("Prêt", [Ligne(1, x, "Avant.", "Corriger", f"faire:{x}") if isinstance(x, str) else x for x in lignes], "")
        p = self.page(agir=agir, **options)
        self.finir(p)
        self.boutons = self.dedans(p.zone.contenu, dessin.Bouton)
        self.textes = lambda: [x["text"] for x in self.dedans(p.zone.contenu, tk.Label)]  # symbole, titre, détail de chaque ligne
        return p

    def test_dans_l_ordre_des_clics(self):
        """Une à la fois : la suivante attend son tour, et le dit."""
        p = self.liste("a", "b", "c", pendant="Ça peut prendre quelques minutes.")
        self.libre.clear()
        a, b, c = self.boutons
        c.invoke(), a.invoke()
        self.assertEqual([x["text"] for x in (a, b, c)], ["En attente…", "Corriger", "En cours…"])
        self.assertEqual((p.occupee, self.textes().count("Ça peut prendre quelques minutes.")), (True, 2))
        c.invoke()  # déjà demandé
        self.attendre(lambda: self.demandes)
        self.assertEqual(self.demandes, ["c"])
        self.libre.set()
        self.attendre(lambda: not p.occupee)
        self.assertEqual(self.demandes, ["c", "a"])

    def test_ce_que_devient_le_bouton(self):
        self.liste("réussi", "raté", "planté", "suite", Ligne(3, "étapes", "Avant.", "Corriger", "faire:étapes"))
        self.reponses = {"raté": (False, "Refusé."), "planté": OSError("cassé"), "suite": (True, "Coupé.", ("Réactiver", "faire:retour")), "étapes": (None, "Fais ceci.", ("Continuer", "faire:oui"))}
        for x in self.boutons:
            x.invoke()
        self.attendre(lambda: len(self.demandes) == 5 and "Continuer" in [x["text"] for x in self.boutons])
        self.assertEqual([x["text"] for x in self.boutons[1:]], ["Réessayer", "Réessayer", "Réactiver", "Continuer"])
        self.assertFalse(self.boutons[0].winfo_manager())  # fait : plus rien à cliquer
        dits = self.textes()
        self.assertEqual(dits[::3], ["v", "!", "!", "v", "i"])  # la dernière n'a encore rien fait
        self.assertEqual([x.replace("\xa0", " ") for x in dits[2::3]], ["Fait.", "Refusé.", "OSError : cassé", "Coupé.", "Fais ceci."])
        self.boutons[3].invoke()
        self.attendre(lambda: self.demandes[-1] == "retour")

    def test_couleur_du_verdict(self):
        """Vert seulement quand il n'y a rien à faire."""
        for etats, bouton, attendu in (((2, 3), "x", "ok"), ((3,), "", "ok"), ((3,), "x", "doux"), ((1, 3), "x", "alerte"), ((0, 1), "x", "panne")):
            p = self.liste(*(Ligne(etat, "a", "", bouton, "faire:x") for etat in etats))
            self.assertEqual(p.champ.etat, attendu, etats)
            p.destroy()

    def test_icone_d_un_logiciel(self):
        """La sienne remplace le symbole, et son état se lit à côté de son nom. Windows n'en a pas : une icône neutre, à la même place."""
        logiciel = namedtuple("Logiciel", "etat titre detail bouton lien icone")
        demandees = []

        def lire(source, cote):
            demandees.append((source, cote))
            return icones.png(bytes(4 * cote * cote), cote) if source == "a.exe" else b""

        with mock.patch.object(icones, "lire", lire):
            p = self.liste(*(logiciel(etat, nom, "Avant.", "Corriger", "faire:x", source) for etat, nom, source in ((1, "a", "a.exe"), (3, "b", "a.exe"), (3, "c", "c.exe"), (3, "d", ""))))
        self.assertEqual(demandees, [("a.exe", 24), ("c.exe", 24)])
        siennes = [x for x in self.dedans(p.zone.contenu, tk.Label) if hasattr(x, "image") or x["text"] == page_liste.LOGICIEL]
        self.assertEqual([hasattr(x, "image") for x in siennes], [True, True, False, False])
        self.assertEqual(len({x.master.winfo_rootx() for x in siennes}), 1)
        self.assertEqual([x["text"] for x in self.dedans(p.zone.contenu, tk.Label) if x["text"] in ("!", "i", "v")], ["!"])
        self.boutons[2].invoke()
        self.attendre(lambda: not p.occupee)
        self.assertEqual([x["text"] for x in self.dedans(p.zone.contenu, tk.Label) if x["text"] in ("!", "i", "v")], ["!", "v"])

    def test_verification_plus_vieille_qu_un_clic(self):
        """Elle a lu le PC avant l'action : la montrer ferait croire que rien n'a changé."""
        p = self.liste("a")
        lectures = [Resultat(x, [Ligne(1, "a", x)], "") for x in ("Lu trop tôt", "Relu")]
        p.verifier = lambda: self.suite.wait(10) and lectures.pop(0)
        p.lancer()
        self.boutons[0].invoke()
        self.attendre(lambda: self.demandes and not p.file)
        lus = []
        p.champ.dire = lambda titre, *_: lus.append(titre)
        self.suite.set()  # la première finit, une autre repart d'elle-même
        self.attendre(lambda: not p.en_cours)
        self.assertEqual([x for x in lus if not x.startswith(EN_COURS)], ["Relu"])

    def test_pas_de_verification_pendant_une_action(self):
        p = self.liste("a")
        self.libre.clear()
        self.boutons[0].invoke()
        p.verifie = None
        p.lancer(), p.montrer()
        self.assertEqual((p.en_cours, p.bouton.actif), (False, False))
        self.libre.set()
        self.attendre(lambda: not p.occupee)
        self.assertTrue(p.bouton.actif)

    def test_autres_liens(self):
        """Un autre écran de Vigie, ou une page de Windows : la ligne ne change pas."""
        p = self.liste(Ligne(1, "Pilote", "Vieux.", "Voir", "ecran:pilotes"), Ligne(1, "Réglage", "Coupé.", "Ouvrir", "ms-settings:x"))
        for x in self.boutons:
            x.invoke()
        self.assertEqual((self.app.ecrans, self.windows.call_args_list, p.occupee), (["pilotes"], [mock.call("ms-settings:x")], False))
        self.windows.side_effect = OSError(2, "Introuvable")
        self.boutons[1].invoke()
        self.assertIn("Impossible de l'ouvrir : Introuvable.", [x.replace("\xa0", " ") for x in self.textes()])


if __name__ == "__main__":
    unittest.main()
