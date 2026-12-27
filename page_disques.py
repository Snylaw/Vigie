"""Écran Disques : la santé de chacun, la place qui reste et ce qui la prend."""

import queue
import threading
import time
import tkinter as tk

import espace
import menage
import sante
from dessin import FOND, Attente, chiffre, icone, police
from page_liste import GUETTER_MS, PageListe

ATTENTE = "Je mesure tes dossiers. Ça prend en général moins d'une minute, et tu peux continuer à utiliser le PC."


class Chiffres(tk.Canvas):
    """Une rangée de chiffres : leur nom au-dessus, une précision en dessous. Elle se replie quand la place manque.

    Les colonnes ne dépendent que de la largeur : d'un disque à l'autre, elles tombent les unes sous les autres.
    """

    COLONNES, HAUTEUR = 5, 80
    LARGEUR = 124, 200  # d'une colonne : au moins, au plus

    def __init__(self, parent, app, cases):
        super().__init__(parent, bg=FOND, highlightthickness=0, height=app.px(self.HAUTEUR))
        self.app, self.cases, self.largeur = app, cases, 0
        self.bind("<Configure>", lambda e: self._dessiner(e.width))

    def _dessiner(self, largeur):
        if largeur == self.largeur:
            return
        self.largeur, px, c = largeur, self.app.px, self.app.c
        colonnes = max(1, min(self.COLONNES, largeur // px(self.LARGEUR[0])))
        pas = min(largeur // colonnes, px(self.LARGEUR[1]))
        self.delete("all")
        for i, x in enumerate(self.cases):
            gauche, haut = i % colonnes * pas, i // colonnes * px(self.HAUTEUR)
            self.create_text(gauche, haut, text=x.nom, anchor="nw", font=police(9), fill=c["doux"])
            grand = self.create_text(gauche, haut + px(48), text=x.valeur, anchor="sw", font=chiffre(20), fill=c["alerte" if x.alerte else "texte"])
            self.create_text(self.bbox(grand)[2] + px(3), haut + px(44), text=x.unite, anchor="sw", font=chiffre(12), fill=c["doux"])
            self.create_text(gauche, haut + px(49), text=x.precision, anchor="nw", font=police(9), fill=c["doux"])
        self.configure(height=px(self.HAUTEUR) * -(-len(self.cases) // colonnes) - px(10))  # rien à séparer sous la dernière


class PageDisques(PageListe):
    """La santé se lit tout de suite, et à chaque ouverture ; peser les dossiers est bien plus long, et refait une fois par jour."""

    def __init__(self, parent, app, vus):
        """`vus(fiches)` : appelé quand leur santé vient de s'afficher."""
        self.vus = vus
        super().__init__(parent, app, self._tout_verifier, ATTENTE, 24 * 3600, menage.agir, ronds=len(espace.lettres()))
        self.santes = queue.Queue()  # santés lues dans un autre fil, à montrer
        self.lecture = None  # le fil qui les lit
        self.fiches, self.bloc = [], None  # (disque, verdict) ; où elles s'affichent

    def montrer(self):
        pesait = self.en_cours
        super().montrer()
        if (pesait or not self.en_cours) and not self.lecture:  # une vérification qui commence la lit elle-même
            self.lecture = threading.Thread(target=self._lire_sante, daemon=True)
            self.lecture.start()
            self._guetter()

    def _lire_sante(self):
        disques, maintenant = sante.lire(), time.time()
        fiches = [(x, sante.juger(x, maintenant)) for x in disques]
        self.santes.put((espace.disques(), fiches))
        return {lettre: verdict.etat for x, verdict in fiches for lettre in x.lettres}

    def _tout_verifier(self):
        return espace.verifier(self._lire_sante())

    def _guetter(self):
        fini = not self.lecture.is_alive()
        if self.santes.empty() and not fini:
            self.after(GUETTER_MS, self._guetter)
            return
        self.lecture = None
        if not self.santes.empty():
            avant = self._etats()
            self._montrer_sante()
            if self._etats() != avant:  # le titre ne vaut plus rien, ni la pesée en route
                self.demandes += 1
                self.lancer()

    def _attendre(self):
        if not self.santes.empty():
            self._montrer_sante()
        super()._attendre()

    def _etats(self):
        return [verdict.etat for _, verdict in self.fiches]

    def _etat(self, lignes):
        return super()._etat([*lignes, *(verdict for _, verdict in self.fiches)])

    # ------------------------------------------------------------ fiches

    def _montrer_sante(self):
        lecteurs, self.fiches = self.santes.get()
        self.noms = {x.lettre: x.nom for x in lecteurs}
        if self.silhouette:  # la première fois : le reste suit dans moins d'une minute
            self.silhouette.destroy()
            self._montrer_barres(espace.anneaux(lecteurs))
            self._poser_fiches()
            self.silhouette = Attente(self.zone.contenu, self.app.px, height=self.app.px(250))
            self.silhouette.pack(fill="x", pady=(self.app.px(20), 0))
        elif self.bloc:
            self._garnir()
        self.vus(self.fiches)

    def _remplir(self, lignes):
        debut = next((i for i, x in enumerate(lignes) if x.etat is None), len(lignes))
        self.zone.vider()
        self._ajouter(lignes[:debut])  # ce qui ne va pas, avant tout le reste
        self._poser_fiches()
        self._ajouter(lignes[debut:])

    def _poser_fiches(self):
        self.bloc = tk.Frame(self.zone.contenu, bg=FOND)
        self.bloc.pack(fill="x")
        self._garnir()

    def _garnir(self):
        app, px = self.app, self.app.px
        for x in self.bloc.winfo_children():
            x.destroy()
        if self.fiches:
            app.grand(self.bloc, "Santé de tes disques" if len(self.fiches) > 1 else "Santé de ton disque", 13).pack(fill="x", pady=(px(20), px(6)))
        for i, (disque, verdict) in enumerate(self.fiches):
            if i:
                tk.Frame(self.bloc, bg=app.c["trait"], height=1).pack(fill="x")
            self._fiche(disque, verdict)

    def _fiche(self, disque, verdict):
        app, c, px = self.app, self.app.c, self.app.px
        symbole, couleur = ((app.ERREUR, "panne"), (app.ATTENTION, "alerte"), (app.VALIDE, "ok"), (app.INFORMATION, "doux"))[verdict.etat]
        fiche = tk.Frame(self.bloc, bg=FOND)
        fiche.pack(fill="x")
        tk.Label(fiche, text=symbole, font=icone(14), fg=c[couleur], bg=FOND, bd=0).pack(side="left", anchor="n", padx=(0, px(16)), pady=px(14))
        corps = tk.Frame(fiche, bg=FOND)
        corps.pack(fill="x", pady=(px(11), px(14)))
        tete = tk.Frame(corps, bg=FOND)
        tete.pack(fill="x")
        app.texte(tete, disque.nom, 11, True).pack(side="left")
        app.texte(tete, f"{disque.genre} de {sante.capacite(disque.taille)}", 10, couleur="doux").pack(side="left", padx=(px(8), 0))
        app.texte(tete, "    ".join(f"{x}:  {self.noms.get(x, '')}".rstrip() for x in disque.lettres), 10, couleur="doux").pack(side="right")
        phrase = app.texte(corps, verdict.phrase, 10, couleur="doux")
        phrase.pack(fill="x", pady=(px(1), 0))
        self.zone.suivre(phrase, px(50))
        maintenant = time.time()
        if cases := sante.chiffres(disque, maintenant):
            Chiffres(corps, app, cases).pack(fill="x", pady=(px(12), 0))
        if fin := sante.precisions(disque):
            petit = app.texte(corps, fin, 9, couleur="doux")
            petit.pack(fill="x", pady=(px(6), 0))
            self.zone.suivre(petit, px(50))
