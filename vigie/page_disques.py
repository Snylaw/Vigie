"""Écran Disques : la santé de chacun, la place qui reste et ce qui la prend."""

import queue
import threading
import time
import tkinter as tk

import details
import espace
import menage
import sante
from dessin import FOND, LeLien, Panneau, chiffre, icone, lier, police
from mouvement import deplier, occupe
from page_liste import GUETTER_MS, MARGE, PageListe, Titre


class Chiffres(tk.Canvas):
    """Une rangée de chiffres : leur nom au-dessus, une précision en dessous. Elle se replie quand la place manque.

    Les colonnes ne dépendent que de la largeur : d'un disque à l'autre, elles tombent les unes sous les autres.
    """

    COLONNES, HAUTEUR = 5, 80
    LARGEUR = 124, 200  # d'une colonne : au moins, au plus

    def __init__(self, parent, app, cases):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, height=app.px(self.HAUTEUR))
        self.app, self.cases, self.largeur = app, cases, 0
        self.bind("<Configure>", lambda e: self._dessiner(e.width))

    def _dessiner(self, largeur):
        if largeur == self.largeur:
            return
        self.largeur, px, c = largeur, self.app.px, self.app.c
        colonnes = max(1, min(self.COLONNES, largeur // px(self.LARGEUR[0])))
        pas = min(largeur // colonnes, px(self.LARGEUR[1]))
        self.colonnes = colonnes, pas  # voir mouvement.plier()
        self.delete("all")
        for i, x in enumerate(self.cases):
            gauche, haut = i % colonnes * pas, i // colonnes * px(self.HAUTEUR)
            self.create_text(gauche, haut, text=x.nom, anchor="nw", font=police(9), fill=c["doux"])
            grand = self.create_text(gauche, haut + px(48), text=x.valeur, anchor="sw", font=chiffre(20), fill=c["alerte" if x.alerte else "texte"])
            self.create_text(self.bbox(grand)[2] + px(3), haut + px(44), text=x.unite, anchor="sw", font=chiffre(12), fill=c["doux"])
            self.create_text(gauche, haut + px(49), text=x.precision, anchor="nw", font=police(9), fill=c["doux"])
        self.configure(height=px(self.HAUTEUR) * -(-len(self.cases) // colonnes) - px(10))  # rien à séparer sous la dernière


class Infos(tk.Canvas):
    """Tout ce qu'un disque dit de lui-même : qui il est, puis ses compteurs. Dessiné la première fois qu'on le déplie."""

    glisse = "gauche"

    LARGEURS, NOMS = (470, 600), 150  # du tableau, au plus, sans puis avec les notes ; de la colonne des noms, au-dessus
    CACHE = "•" * 12

    def __init__(self, parent, app, dit):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, width=1, height=1)
        self.app, self.dit, self.largeur, self.montre = app, dit, 0, False  # `montre` : le numéro de série est affiché
        self.lien = LeLien(self, app.px, "Afficher", self._devoiler)
        self.bind("<Configure>", lambda e: self._dessiner(e.width))

    def deplier(self, ouvert):
        deplier(self, ouvert, lambda: self.pack(fill="x", pady=(self.app.px(10), 0)), self.pack_forget)

    def _devoiler(self):
        self.montre, largeur, self.largeur = not self.montre, self.largeur, 0
        self.lien.configure(text="Masquer" if self.montre else "Afficher")
        self._dessiner(largeur)

    def _ecrire(self, x, y, texte, couleur="doux", droite=False, large=0):
        """Le bord droit et le bas de ce qui vient d'être écrit."""
        return self.bbox(self.create_text(x, y, text=texte, anchor="ne" if droite else "nw", font=police(9), fill=self.app.c[couleur], width=max(0, large)))[2:]

    def _dessiner(self, largeur):
        if largeur == self.largeur:
            return
        self.largeur, px, y = largeur, self.app.px, 0
        self.delete("all")
        for x in self.dit.infos:
            self._ecrire(0, y, x.nom)
            bord, bas = self._ecrire(px(self.NOMS), y, x.valeur if self.montre or not x.secret else self.CACHE, "texte", large=largeur - px(self.NOMS))
            if x.secret:
                self.create_window(bord + px(10), bas + 1, window=self.lien, anchor="sw")  # il a un bord d'un point, pour le clavier
            y = bas + px(5)
        if self.dit.compteurs:
            y = self._tableau(largeur, y + px(14))
        self.configure(height=y)

    def _tableau(self, largeur, y):
        px, compteurs = self.app.px, self.dit.compteurs
        notes = compteurs[0].actuel is not None
        droite = min(largeur, px(self.LARGEURS[notes]))
        colonnes = (("actuel", "Actuel", droite - px(196)), ("pire", "Pire", droite - px(140))) if notes else ()
        gauche, place = px(34), droite - px(250 if notes else 150) - px(34)
        for x, titre, a_droite in ((0, "N°", False), (gauche, "Compteur", False), *((x, titre, True) for _, titre, x in colonnes), (droite, "Valeur", True)):
            bas = self._ecrire(x, y, titre, droite=a_droite)[1]
        y = bas + px(5)
        for x in compteurs:
            self.create_line(0, y, droite, y, fill=self.app.c["trait"])
            y += px(4)
            self._ecrire(0, y, f"{x.numero:02X}")
            for champ, _, ou in colonnes:
                self._ecrire(ou, y, getattr(x, champ), droite=True)
            self._ecrire(droite, y, x.valeur, "alerte" if x.alerte else "texte", droite=True)
            y = self._ecrire(gauche, y, x.nom, "texte", large=place)[1] + px(4)
        return self._ecrire(0, y + px(8), lier(self.dit.note), large=droite)[1] if self.dit.note else y


def _infos(disque):
    """Un disque qui répond de travers garde sa fiche : l'erreur se lit à la place de ces infos-là."""
    try:
        return details.lire(disque)
    except Exception as erreur:
        return details.Details([details.Info("Erreur", f"{type(erreur).__name__} : {erreur}")], [], "")


class PageDisques(PageListe):
    """La santé se lit en un instant, et à chaque ouverture ; peser les dossiers est bien plus long, et refait une fois par jour. La première fois, tout s'affiche ensemble, après le cercle."""

    def __init__(self, parent, app, vus):
        """`vus(fiches)` : appelé quand leur santé vient de s'afficher."""
        self.vus = vus
        super().__init__(parent, app, "Disques", self._tout_verifier, 24 * 3600, menage.agir, duree=40)
        self.santes = queue.Queue()  # santés lues dans un autre fil, à montrer
        self.lecture = None  # le fil qui les lit
        self.fiches, self.bloc = [], None  # (disque, verdict) ; où elles s'affichent
        self.lecteurs = []
        self.infos, self.ouverts = {}, set()  # {numéro du disque: ses Details} ; ceux qui sont dépliés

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
        self.santes.put((espace.disques(), fiches, {x.numero: _infos(x) for x in disques if x.numero is not None}))
        return {lettre: verdict.etat for x, verdict in fiches for lettre in x.lettres}

    def _tout_verifier(self):
        return espace.verifier(self._lire_sante())

    def _guetter(self):
        fini = not self.lecture.is_alive()
        if occupe(self) or (self.santes.empty() and not fini):  # ce qui se déplie ne doit pas être détruit en route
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
        if not self.santes.empty() and not occupe(self):
            self._montrer_sante()
        super()._attendre()

    def _etats(self):
        return [verdict.etat for _, verdict in self.fiches]

    def _etat(self, lignes):
        return super()._etat([*lignes, *(verdict for _, verdict in self.fiches)])

    # ------------------------------------------------------------ fiches

    def _montrer_sante(self):
        self.lecteurs, self.fiches, self.infos = self.santes.get()
        self.noms = {x.lettre: x.nom for x in self.lecteurs}
        if self.bloc:
            place = self.zone.toile.canvasy(0)
            self._garnir()
            self.zone.defiler(place)  # vidée un instant, la liste était remontée
        if not self.progres:  # sous le cercle, personne ne la voit encore
            self.vus(self.fiches)

    def _recevoir(self, r):
        cachees = bool(self.progres)
        super()._recevoir(r)
        if not self.bloc:  # les dossiers n'ont pas pu être pesés : la santé se lit quand même
            self._montrer_barres(espace.anneaux(self.lecteurs))
            self._poser_fiches()
        if cachees:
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
            panneau = Panneau(self.bloc, px)
            panneau.pack(fill="x")
        for i, (disque, verdict) in enumerate(self.fiches):
            if i:
                tk.Frame(panneau, bg=app.c["trait"], height=1).pack(fill="x", padx=px(MARGE))
            self._fiche(panneau, disque, verdict)

    def _fiche(self, panneau, disque, verdict):
        app, c, px, fond = self.app, self.app.c, self.app.px, panneau["bg"]
        symbole, couleur = ((app.ERREUR, "panne"), (app.ATTENTION, "alerte"), (app.VALIDE, "ok"), (app.INFORMATION, "doux"))[verdict.etat]
        fiche = tk.Frame(panneau, bg=fond)
        fiche.pack(fill="x", padx=px(MARGE), pady=px(2))
        tk.Label(fiche, text=symbole, font=icone(14), fg=c[couleur], bg=fond, bd=0).pack(side="left", anchor="n", padx=(0, px(16)), pady=px(14))
        corps = tk.Frame(fiche, bg=fond)
        corps.pack(fill="x", pady=(px(11), px(14)))
        tete = tk.Frame(corps, bg=fond)
        tete.pack(fill="x")
        app.texte(tete, disque.nom, 11, True).pack(side="left")
        app.texte(tete, f"{disque.genre} de {sante.capacite(disque.taille)}", 10, couleur="doux").pack(side="left", padx=(px(8), 0))
        app.texte(tete, "    ".join(f"{x}:  {self.noms.get(x, '')}".rstrip() for x in disque.lettres), 10, couleur="doux").pack(side="right")
        phrase = app.texte(corps, verdict.phrase, 10, couleur="doux")
        phrase.pack(fill="x", pady=(px(1), 0))
        self.zone.suivre(phrase, px(50 + 2 * MARGE))
        maintenant = time.time()
        if cases := sante.chiffres(disque, maintenant):
            Chiffres(corps, app, cases).pack(fill="x", pady=(px(12), 0))
        if fin := sante.precisions(disque):
            petit = app.texte(corps, fin, 9, couleur="doux")
            petit.pack(fill="x", pady=(px(6), 0))
            self.zone.suivre(petit, px(50 + 2 * MARGE))
        if any(self.infos.get(disque.numero, ())):
            infos = Infos(corps, app, self.infos[disque.numero])
            titre = Titre(self, corps, "Toutes ses infos", infos.deplier, gras=False, couleur="doux", cle=disque.numero)
            titre.pack(anchor="w", pady=(px(5), 0))
            titre.reprendre()
