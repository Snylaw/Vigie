"""Écran Accès complet : autoriser Vigie une fois pour toutes, ou lui retirer ses droits. L'écran Paramètres y mène, une fois l'accès donné."""

import threading
import tkinter as tk

import acces
from dessin import COULEURS, FOND, Champ, Panneau, icone
from droits import ATTENTE, ECHEC, FERME, OUVERT, REFUSE

# (icône, titre, détail). Les quatre premières sont celles des écrans qui y gagnent.
CHANGE = (
    ("\ue945", "Corriger en un clic", "Vigie change les réglages de tout le PC sans que Windows te redemande ton accord à chaque fois."),
    ("\ue701", "Voir qui télécharge", "Vigie sait bien mieux quel programme prend ta connexion. Sans cet accès, une bonne partie lui échappe."),
    ("\uec4a", "Compter les images par seconde", "Dès maintenant, et à chaque partie."),
    ("\uebe8", "Expliquer un écran bleu", "Vigie lit quel pilote l'a causé."),
)
RESTE = (
    ("\ue72e", "Cette fenêtre n'a aucun droit de plus", "Seule une petite partie de Vigie a ces droits. Elle est rangée là où les autres programmes ne peuvent pas la modifier, et ne tourne que quand elle sert."),
    ("\uea18", "Windows garde le dernier mot", "Il te demandera toujours ton accord pour installer un logiciel, couper les mises à jour de Windows ou un programme qui se lance pour tous les comptes du PC."),
    ("\ue7a7", "Tu peux revenir en arrière", "Un bouton retire cet accès ici, quand tu veux. Désinstaller Vigie le retire aussi."),
)
OU = "Pour les curieux : cette partie est dans le dossier « Program Files\\Vigie », et le Planificateur de tâches de Windows la lance quand Vigie en a besoin."
RETIRER, JUSTE_UNE_FOIS = "Retirer l'accès", "Juste pour cette fois"


class PageAcces(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=FOND)
        self.app, px = app, app.px
        self.retrait = ""  # « en cours », ou ce qu'il a donné
        self.champ = Champ(self, px, "Accès complet")
        self.champ.pack(fill="x")
        rangee = tk.Frame(self, bg=FOND)
        rangee.pack(fill="x", padx=px(28))
        self.oui = app.bouton(rangee, "Autoriser Vigie", self._autoriser, principal=True)
        self.oui.pack(side="left")
        self.autre = app.bouton(rangee, "Plus tard", self._plus_tard)
        self.zone = app.defilant(self)
        self.zone.pack(fill="both", expand=True, padx=px(28), pady=(px(8), px(16)))
        for titre, lignes in (("Ce que ça change", CHANGE), ("Ce qui ne change pas", RESTE)):
            app.grand(self.zone.contenu, titre, 13).pack(fill="x", pady=(px(18), px(4)))
            panneau = Panneau(self.zone.contenu, px)
            panneau.pack(fill="x")
            for ligne in lignes:
                self._ligne(panneau, *ligne)
        curieux = app.texte(self.zone.contenu, OU, 9, couleur="doux")
        curieux.pack(fill="x", pady=(px(16), 0))
        self.zone.suivre(curieux, 0)
        self.droits_changes()

    def _ligne(self, panneau, symbole, titre, detail):
        app, px = self.app, self.app.px
        fond = COULEURS["carte"]
        bloc = tk.Frame(panneau, bg=fond)
        bloc.pack(fill="x", padx=px(18), pady=px(3))
        tk.Label(bloc, text=symbole, font=icone(14), fg=app.c["accent"], bg=fond, bd=0).pack(side="left", anchor="n", padx=(0, px(16)), pady=px(11))
        corps = tk.Frame(bloc, bg=fond)
        corps.pack(fill="x", pady=px(8))
        app.texte(corps, titre, 11, True).pack(fill="x")
        texte = app.texte(corps, detail, 10, couleur="doux")
        texte.pack(fill="x", pady=(px(1), 0))
        self.zone.suivre(texte, px(86))

    def montrer(self):
        self.retrait = self.retrait if self.occupee else ""
        self.droits_changes()

    @property
    def occupee(self):
        """Le retrait est en cours : Vigie ne doit pas se relancer pour une mise à jour."""
        return self.retrait == "en cours"

    def droits_changes(self, _=None):
        """L'accès complet vient de s'ouvrir, de se fermer ou d'être gardé."""
        d = self.app.droits
        attend = d.en_cours and not self.occupee
        if self.occupee:
            dire, oui, autre = ("Vigie retire son accès…", "Quelques secondes suffisent.", "doux"), None, ""
        elif attend or d.visible == ATTENTE:
            dire, oui, autre = ("Windows te demande ton accord", "Réponds « Oui » dans sa fenêtre. Si tu ne la vois pas, elle attend dans la barre des tâches.", "doux"), None, ""
        elif d.garde:
            dire, oui, autre = ("Gardé pour de bon", self.retrait or "Vigie le retrouve chaque fois que ton PC redémarre, sans rien te redemander.", "alerte" if self.retrait else "ok"), "", RETIRER
        elif d.refus == ECHEC:
            dire, oui, autre = ("L'accès n'a pas pu être gardé", "La partie protégée de Vigie n'a pas démarré : un antivirus l'a peut-être arrêtée. Tu peux ouvrir l'accès complet jusqu'à ce que tu fermes Vigie.", "alerte"), "Réessayer", JUSTE_UNE_FOIS
        elif d.visible == OUVERT:
            dire, oui, autre = ("Ouvert jusqu'à ce que tu fermes Vigie", "Autorise-la une fois pour toutes, et tu n'auras plus à le refaire.", "ok"), "Autoriser Vigie", ""
        elif not acces.ici():  # lancée depuis ses sources
            dire, oui, autre = ("Pas encore débloqué", "Cette Vigie n'est pas installée sur le PC : l'accès durera jusqu'à ce que tu la fermes.", "doux"), "Débloquer", "Plus tard"
        elif REFUSE in (d.refus, d.etat):
            dire, oui, autre = ("Tu n'as pas donné ton accord", "Rien n'a changé. Tu peux réessayer quand tu veux.", "doux"), "Réessayer", "Plus tard"
        else:
            dire, oui, autre = ("Autorise Vigie une fois pour toutes", self.retrait or "Windows te demande ton accord maintenant, puis il le garde, même quand ton PC redémarre.", "doux"), "Autoriser Vigie", "Plus tard"
        self.champ.dire(*dire)
        self._bouton(self.oui, "En attente…" if oui is None else oui, oui is not None)
        self._bouton(self.autre, autre, True)

    def _bouton(self, bouton, texte, actif):
        bouton.pack_forget()
        if texte:
            bouton.activer(actif, texte)
            bouton.pack(side="left", padx=(0, self.app.px(8)))

    def _autoriser(self):
        self.app.droits.refus = ""  # après un échec : retenter de le garder
        self.app.debloquer()

    def _plus_tard(self):
        if self.autre["text"] == RETIRER:
            self.retrait = "en cours"
            threading.Thread(target=self.app.droits.retirer, daemon=True).start()
            self.droits_changes()
            self.after(200, self._suivre_retrait)
        elif self.autre["text"] == JUSTE_UNE_FOIS:
            self.app.debloquer()
        else:
            self.app.aller("connexion")

    def _suivre_retrait(self):
        if self.app.droits.en_cours:
            self.after(200, self._suivre_retrait)
            return
        self.retrait = "Windows n'a pas pu le retirer. Réessaie après un redémarrage." if self.app.droits.garde else "C'est retiré : Vigie n'a plus aucun droit d'administrateur."
        self.app.colorer_menu()
        self.droits_changes()
