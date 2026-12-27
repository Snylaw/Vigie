import re
import threading
import time
import tkinter as tk
import unittest
from unittest import mock

import dessin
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
        p = PageListe(self.racine, self.app, self.verifier, "Je regarde.", 60, **options)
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
    def test_la_silhouette_laisse_la_place_au_resultat(self):
        p = self.page(ronds=2)
        s = p.silhouette
        self.assertTrue(s.winfo_ismapped())
        self.assertEqual(len(s.find_withtag("rond")), 2)
        self.assertGreater(s.lignes, 5)
        self.finir(p)
        self.assertIsNone(p.silhouette)
        self.assertFalse(s.winfo_exists())
        # La fois suivante, l'ancien résultat reste lisible.
        p.lancer()
        self.assertIsNone(p.silhouette)
        self.assertTrue(p.zone.contenu.winfo_children())
        self.finir(p)

    def test_la_silhouette_part_aussi_en_cas_d_echec(self):
        self.reponse = OSError("refusé")
        p = self.page()
        self.assertIsNotNone(p.silhouette)
        self.finir(p)
        self.assertIsNone(p.silhouette)
        self.assertEqual(p.champ.titre["text"], "La vérification a échoué")

    def test_le_temps_passe_s_affiche(self):
        p = self.page()
        p.debut -= 7
        fin = time.monotonic() + 2
        while p.champ.titre["text"] == EN_COURS and time.monotonic() < fin:
            self.racine.update()
        self.assertEqual(p.champ.titre["text"], f"{EN_COURS} 7 s")
        self.finir(p)

    def test_la_lumiere_bouge_seulement_a_l_ecran(self):
        p = self.page(boutons=False)
        s = p.silhouette
        dessins = []
        s.after_cancel(s.minuteur)  # le test tourne la manivelle lui-même
        s._eclairer = lambda: dessins.append(1)
        s._tourner()
        self.assertEqual(len(dessins), 1)
        s.after_cancel(s.minuteur)
        self.racine.withdraw()
        self.racine.update()
        dessins.clear()
        s._tourner()
        self.assertEqual(dessins, [])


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
