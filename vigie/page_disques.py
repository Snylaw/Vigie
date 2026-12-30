"""Écran Disques : la santé de chacun, la place qui reste et ce qui la prend."""

import math
import queue
import re
import threading
import time
import tkinter as tk
import tkinter.font

import details
import espace
import menage
import sante
from dessin import COULEURS, FOND, Bouton, LeLien, Panneau, chiffre, icone, lier, melange, police
from lisse import Planche
from mouvement import animations, animer, arreter, deplier, en_vue, occupe, peindre, remplacer, visible
from page_liste import GUETTER_MS, MARGE, Carte, PageListe, TeteRepliable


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


PRESQUE_PLEIN = 0.9
A_TRIER = "Téléchargements :", "Fichiers temporaires récents"  # à trier soi-même : hors du compte
SANS_RISQUE = "Rien n'est effacé sans ta confirmation."


def _dessiner_disque(plan, genre, x0, y0, k, fond):
    """Le disque, d'après sa sorte : barrette, plateau, disque externe ou boîtier. Sur 64 points, à partir de (x0, y0)."""
    c = COULEURS
    corps, clair, accent = melange(fond, c["texte"], 0.16), melange(fond, c["texte"], 0.34), c["accent"]

    def boite(x, y, l, h, r, couleur):
        plan.rectangle(x0 + x * k, y0 + y * k, l * k, h * k, r * k, couleur)

    def rond(x, y, r, couleur):
        plan.disque(x0 + x * k, y0 + y * k, r * k, couleur)

    def trait(x1, y1, x2, y2, couleur, epais):
        plan.traits([(x0 + x1 * k, y0 + y1 * k, x0 + x2 * k, y0 + y2 * k, couleur, 1)], epais * k)

    if genre == sante.NVME:  # une barrette, ses puces et ses contacts dorés
        boite(2, 18, 60, 28, 5, corps)
        boite(12, 24, 16, 16, 2, clair)
        boite(32, 24, 16, 16, 2, clair)
        rond(55, 32, 3, accent)
        for y in range(23, 44, 5):
            trait(3, y, 7, y, "#d9a441", 2.4)
    elif genre == sante.DUR:  # le plateau et son bras
        boite(8, 3, 48, 58, 9, corps)
        rond(32, 27, 19, clair)
        rond(32, 27, 6, corps)
        rond(32, 27, 2, accent)
        trait(46, 50, 34, 34, c["texte"], 3)
        rond(46, 50, 4, accent)
    elif genre == sante.USB:  # un boîtier et son câble
        boite(12, 4, 40, 48, 9, corps)
        boite(22, 12, 20, 3, 1.5, clair)
        rond(32, 42, 3, accent)
        trait(32, 52, 32, 62, clair, 5)
    else:  # un boîtier 2,5 pouces
        boite(6, 8, 52, 48, 7, corps)
        boite(14, 18, 36, 20, 4, clair)
        trait(20, 46, 34, 46, accent, 3)


def _court(texte, lettres, large):
    """Coupé par des points de suspension s'il dépasse."""
    mesure = tkinter.font.Font(font=lettres)
    while mesure.measure(texte) > large and len(texte) > 4:
        texte = texte.rstrip("…")[:-1] + "…"
    return texte


def _octets(taille):
    """« 1,5 Go » en Go, pour comparer les longueurs de barres."""
    nombre, unite = taille.rsplit(" ", 1)
    return float("".join(x for x in nombre if x.isdigit() or x == ",").replace(",", ".") or 0) * {"Ko": 1e-6, "Mo": 1e-3, "To": 1000}.get(unite, 1)


ETATS = "En danger", "À surveiller", "En bonne santé", "Santé inconnue"


class Montant(tk.Canvas):
    """Un dessin qui se remplit quand on peut le voir : c'est la page qui donne le départ."""

    DUREE = 0.8

    def __init__(self, parent, app, hauteur, monte=0.0, **options):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, width=1, height=app.px(hauteur), **options)
        self.app, self.monte, self.venue, self.photo = app, monte, monte >= 1, None
        self.px = app.px  # pour mouvement.plier(), quand `glisse` est une largeur
        self.bind("<Configure>", lambda _: self._arriver())

    def _arriver(self):
        self.peindre()
        page = self.master
        while page and not hasattr(page, "guetter_montees"):
            page = page.master
        if not self.venue and page:
            page.guetter_montees()

    def monter(self):
        self.venue = True
        animer(self, "monte", 1.0, self.peindre, self.DUREE)

    def redescendre(self):
        """L'écran se cache : au retour, tout se remplit de nouveau."""
        arreter(self, "monte")
        self.monte, self.venue = 0.0, False
        self.peindre()

    def repeindre(self):
        self.peindre()


class CarteDisque(Montant):
    """Un disque : son dessin, sa santé d'un mot, un anneau par lecteur. Elle se soulève sous la souris ; un clic la choisit."""

    glisse = 16  # le coin de droite suit son bord ; étirée, son texte s'écraserait
    HAUT, TRAITS = 226, 60
    ANNEAUX = 3  # au-delà, ils se toucheraient : une barre par lecteur

    @classmethod
    def hauteur(cls, lecteurs):
        return max(cls.HAUT, 108 + 34 * lecteurs) if lecteurs > cls.ANNEAUX else cls.HAUT

    def __init__(self, parent, app, disque, verdict, lecteurs, choisir, haut, monte):
        """`haut` : la même pour toutes. `monte` : où en était celle qu'elle remplace."""
        super().__init__(parent, app, haut, monte, cursor="hand2", takefocus=True)
        self.disque, self.verdict, self.lecteurs, self.haut = disque, verdict, lecteurs, haut
        self.choisie, self.survol = False, 0.0
        for evenement in ("<Button-1>", "<Return>", "<space>"):
            self.bind(evenement, lambda _: choisir())
        for evenement, vise in (("<Enter>", 1.0), ("<Leave>", 0.0), ("<FocusIn>", 1.0), ("<FocusOut>", 0.0)):
            self.bind(evenement, lambda _, vise=vise: animer(self, "survol", vise, self.peindre, 0.18))

    def choisir(self, oui):
        self.choisie = oui
        self.peindre()

    def ecrits(self):
        return [self.itemcget(i, "text") for i in self.find_all() if self.type(i) == "text"]

    def peindre(self):
        large, px, c, d = self.winfo_width(), self.app.px, COULEURS, self.disque
        if large < 60:  # pas encore à l'écran
            return
        large, haut = large // 4 * 4, px(self.haut)
        fond = self["bg"]
        teinte = melange(c["carte"], c["survol"], 0.8 * self.survol)
        monte = round(px(4) * (1 - self.survol))  # soulevée sous la souris
        etat = c[("panne", "alerte", "ok", "doux")[self.verdict.etat]]
        plan = Planche(large, haut, fond)
        plan.rectangle(0, monte, large, haut - px(4), px(16), teinte)
        if self.choisie:
            plan.contour(0, monte, large, haut - px(4), px(16), c["accent"], px(2))
        _dessiner_disque(plan, d.genre, px(14), monte + px(16), px(44) / 64, teinte)
        anneaux = self.lecteurs if len(self.lecteurs) <= self.ANNEAUX else []
        n = max(1, len(anneaux))
        cote = min(px(86), (large - px(20)) // n - px(8))
        centres = [round(large / 2 + (i - (n - 1) / 2) * (cote + px(16))) for i in range(len(anneaux))]
        milieu = monte + px(132)
        for x, lecteur in zip(centres, anneaux):
            part = (1 - lecteur.libre / lecteur.taille)
            vif = c["alerte" if part > PRESQUE_PLEIN else "accent"]
            pleins, traits = round(part * self.TRAITS * self.monte), []
            for k in range(self.TRAITS):
                angle = math.radians(k * 360 / self.TRAITS - 90)
                long = 0.48 + (0.02 * self.survol if k < pleins else 0)
                traits.append((x + 0.39 * cote * math.cos(angle), milieu + 0.39 * cote * math.sin(angle), x + long * cote * math.cos(angle), milieu + long * cote * math.sin(angle), vif if k < pleins else melange(teinte, c["texte"], 0.12), 1))
            plan.traits(traits, px(5) / 2)
        rangs = [] if anneaux else [(monte + px(96 + 34 * i), x, 1 - x.libre / x.taille) for i, x in enumerate(self.lecteurs)]
        for y, _, part in rangs:
            plan.rectangle(px(16), y + px(20), large - px(32), px(5), px(2.5), melange(teinte, c["texte"], 0.12))
            plan.rectangle(px(16), y + px(20), max(px(5), (large - px(32)) * part * self.monte), px(5), px(2.5), c["alerte" if part > PRESQUE_PLEIN else "accent"])
        plan.disque(px(19.5), monte + px(75.5), px(3.5), etat)
        self.photo = plan.vers(self.photo)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self.photo)
        gras, petit = police(11, True), police(9)
        self.create_text(px(68), monte + px(18), anchor="nw", text=_court(d.nom, gras, large - px(78)), font=gras, fill=c["texte"])
        self.create_text(px(68), monte + px(40), anchor="nw", text=f"{d.genre} · {sante.capacite(d.taille)}", font=petit, fill=c["doux"])
        self.create_text(px(30), monte + px(75), anchor="w", text=ETATS[self.verdict.etat], font=police(9, True), fill=etat)
        if not self.lecteurs:
            self.create_text(large // 2, milieu, text="Pas de lettre : Windows\nne l'ouvre pas.", font=petit, fill=c["doux"], justify="center")
        for y, lecteur, part in rangs:
            droite = self.create_text(large - px(16), y, anchor="ne", text=f"{espace._go(lecteur.libre)} libres", font=petit, fill=c["alerte" if part > PRESQUE_PLEIN else "doux"])
            self.create_text(px(16), y, anchor="nw", text=_court(f"{lecteur.lettre}:  {lecteur.nom}".rstrip(), police(9, True), self.bbox(droite)[0] - px(24)), font=police(9, True), fill=c["texte"])
        for x, lecteur in zip(centres, anneaux):
            plein = 1 - lecteur.libre / lecteur.taille > PRESQUE_PLEIN
            nombre, unite = espace._go(lecteur.libre).split()
            self.create_text(x, milieu - px(6), text=nombre, font=chiffre(16 if cote > px(70) else 12), fill=c["alerte" if plein else "texte"])
            self.create_text(x, milieu + px(13), text=unite, font=police(8), fill=c["doux"])
            self.create_text(x, monte + px(188), text=_court(f"{lecteur.lettre}:  {lecteur.nom}".rstrip(), police(9, True), cote + px(14)), font=police(9, True), fill=c["texte"])
            self.create_text(x, monte + px(207), text=f"libres sur {espace._go(lecteur.taille)}" if n < 3 else espace._go(lecteur.taille), font=police(8), fill=c["doux"])


class Recuperer(Montant):
    """La place à récupérer, en grand. Elle monte en comptant."""

    glisse = "gauche"
    DUREE = 0.9

    def __init__(self, parent, app, gain):
        super().__init__(parent, app, 70)
        self.gain = gain

    def peindre(self):
        px, c = self.app.px, COULEURS
        self.delete("all")
        if self.gain:
            nombre, unite = self.gain.rsplit(" ", 1)
            valeur = _octets(self.gain) * {"Mo": 1000, "Ko": 1e6, "To": 1e-3}.get(unite, 1)
            vu = f"{valeur * self.monte:.{1 if ',' in nombre else 0}f}".replace(".", ",")
            grand = self.create_text(0, px(46), anchor="sw", text=f"{vu} {unite}", font=chiffre(32), fill=c["accent"])
            self.create_text(self.bbox(grand)[2] + px(12), px(38), anchor="sw", text="à récupérer", font=police(13, True), fill=c["texte"])
        else:
            self.create_text(0, px(32), anchor="sw", text="Libérer de la place", font=police(13, True), fill=c["texte"])
        self.create_text(0, px(52), anchor="nw", text=SANS_RISQUE, font=police(9), fill=c["doux"])


def suivre_sa_largeur(texte):
    """Le texte passe à la ligne à la largeur que sa tuile lui donne. Il ne demande lui-même aucune place (`width`) : sinon, d'un point
    à l'autre, le texte et sa colonne se remesureraient sans fin, et la fenêtre resterait figée. À poser avec `fill="x"`."""
    texte.configure(width=1)
    texte.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width))


class Dossier(Montant):
    """Un gros dossier : son nom, où il est, ce qu'il pèse, et une barre à la mesure du plus lourd."""

    glisse = 70  # ce qu'il pèse suit le bord droit
    DUREE = 0.7

    def __init__(self, parent, app, ligne, part):
        super().__init__(parent, app, 42)
        self.ligne, self.part = ligne, part
        self.nom, _, self.taille = ligne.titre.rpartition(" : ")
        self.ou = ligne.detail
        if self.ou.endswith(":\\."):  # « Dans C:\. » : le point se lit comme un bout du chemin
            self.ou = self.ou[:-1]

    def dire(self, phrase):
        self.ou = phrase
        self.peindre()

    def peindre(self):
        large, px, c = self.winfo_width(), self.app.px, COULEURS
        if large < 60:
            return
        large = large // 4 * 4
        self.delete("all")
        lourd = police(10, True)
        droite = self.create_text(large, px(3), anchor="ne", text=self.taille, font=lourd, fill=c["texte"])
        libre = self.bbox(droite)[0] - px(14)
        nom = self.create_text(0, px(3), anchor="nw", text=_court(self.nom, lourd, libre * 0.6), font=lourd, fill=c["texte"])
        debut = self.bbox(nom)[2] + px(10)
        self.create_text(debut, px(5), anchor="nw", text=_court(self.ou, police(9), max(px(20), libre - debut)), font=police(9), fill=c["doux"])
        plan = Planche(large, px(8), self["bg"])
        plan.rectangle(0, 0, large, px(6), px(3), c["trait"])
        plan.rectangle(0, 0, max(px(6), large * self.part * self.monte), px(6), px(3), c["accent"])
        self.photo = plan.vers(self.photo)
        self.create_image(0, px(27), anchor="nw", image=self.photo)


class Puce(tk.Canvas):
    """Une étiquette arrondie de la couleur de ce qu'elle dit. Avec `action`, elle se clique."""

    def __init__(self, parent, app, symbole, texte, couleur, action=None):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, cursor="hand2" if action else "", takefocus=bool(action))
        self.app, self.symbole, self.texte, self.couleur, self.action, self.photo = app, symbole, texte, couleur, action, None
        if action:
            for evenement in ("<Button-1>", "<Return>", "<space>"):
                self.bind(evenement, lambda _: action())
        self.repeindre()

    def repeindre(self):
        px, teinte = self.app.px, COULEURS[self.couleur]
        dessin, lettres = icone(11), police(10, True)
        marque, mot = tkinter.font.Font(font=dessin).measure(self.symbole), tkinter.font.Font(font=lettres).measure(self.texte)
        large, haut = -(-(marque + mot + px(34)) // 4) * 4, px(30)
        plan = Planche(large, haut, self["bg"])
        plan.rectangle(0, 0, large, haut, haut / 2, melange(self["bg"], teinte, 0.16))
        self.photo = plan.vers(self.photo)
        self.delete("all")
        self.configure(width=large, height=haut)
        self.create_image(0, 0, anchor="nw", image=self.photo)
        self.create_text(px(12), haut // 2, text=self.symbole, anchor="w", font=dessin, fill=teinte)
        self.create_text(px(20) + marque, haut // 2, text=self.texte, anchor="w", font=lettres, fill=teinte)


def _infos(disque):
    """Un disque qui répond de travers garde sa fiche : l'erreur se lit à la place de ces infos-là."""
    try:
        return details.lire(disque)
    except Exception as erreur:
        return details.Details([details.Info("Erreur", f"{type(erreur).__name__} : {erreur}")], [], "")


class PageDisques(TeteRepliable, PageListe):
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
        self.choisi = None  # le disque dont on montre le détail
        self.lignes, self.remplie, self.gain = [], False, ""
        self.cartes, self.sous = [], None
        self.puces = tk.Frame(self.champ.titre.master, bg=FOND)
        self.guet = None  # le prochain coup d'œil aux dessins qui attendent de se remplir
        self._replier_la_tete()

    def _zone(self):
        self.corps = tk.Frame(self, bg=self.app.c["fond"])  # ce qui glisse par-dessus le titre
        zone = self.app.defilant(self.corps)

        def defile(haut, bas):  # ce qui arrive à l'écran peut se remplir : inutile de le guetter en continu
            zone.barre.set(haut, bas)
            self.guetter_montees()

        zone.toile.configure(yscrollcommand=defile)
        return zone

    # ------------------------------------------------------------ remplissages

    def _montants(self):
        reste = [self.zone.contenu]
        while reste:
            x = reste.pop()
            reste += x.winfo_children()
            if isinstance(x, Montant):
                yield x

    def guetter_montees(self):
        if self.guet is None:
            self.guet = self.after_idle(self._faire_monter)

    def _faire_monter(self):
        """Chacun part quand on peut le voir : transition finie, et arrivé à l'écran en défilant."""
        self.guet, attente = None, None
        prets = []
        for x in self._montants():
            if x.venue or x.winfo_width() <= 40:  # pas encore mis en page : il se signalera
                continue
            if animations():
                if not visible(self):  # recouverte : montrer() reprendra ; fenêtre réduite : rien ne le dira
                    attente = None if getattr(self, "dessous", False) else 1000
                    break
                if occupe(x):
                    attente = 60
                    continue
                boite = en_vue(x)
                if boite[3] - boite[1] < self.app.px(20):  # hors champ : le défilement préviendra
                    continue
            prets.append(x)
        if prets and animations():
            peindre(self)  # ce qui vient d'arriver se dessine d'abord : les images qui suivent passeraient avant
        for x in prets:
            x.monter()
        if attente:
            self.guet = self.after(attente, self._faire_monter)

    def partir(self):
        for x in self._montants():
            x.redescendre()
        self.guetter_montees()

    def destroy(self):
        if self.guet:
            self.after_cancel(self.guet)
        super().destroy()

    def montrer(self):
        pesait = self.en_cours
        super().montrer()
        self.guetter_montees()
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
        if self.bloc:
            place = self.zone.toile.canvasy(0)
            self._garnir()
            self.zone.defiler(place)  # vidée un instant, la liste était remontée
        if not self.progres:  # sous le cercle, personne ne la voit encore
            self.vus(self.fiches)

    def lancer(self, cacher=False):
        if not self.occupee:
            self._entete(None)
        super().lancer(cacher)

    def _entete(self, r):
        """Le verdict et ce qu'on peut récupérer, en étiquettes. `r` à None : le titre et le détail ordinaires reviennent."""
        champ, app, px = self.champ, self.app, self.app.px
        for x in self.puces.winfo_children():
            x.destroy()
        self.puces.pack_forget()
        champ.titre.pack_forget()
        champ.detail.pack_forget()
        if r is None:
            champ.titre.pack(fill="x", pady=(px(2), 0))
            champ.detail.pack(fill="x", pady=(px(3), 0))
            return
        symbole, couleur = {"ok": (app.VALIDE, "ok"), "alerte": (app.ATTENTION, "alerte"), "panne": (app.ERREUR, "panne")}.get(champ.etat, (app.INFORMATION, "doux"))
        self.puces.pack(fill="x", pady=(px(16), px(4)))
        Puce(self.puces, app, symbole, r.titre, couleur).pack(side="left")
        note = re.sub(r"Jusqu'à .+? à récupérer\.", "", r.note.replace(SANS_RISQUE, ""))  # dit en grand plus bas
        if note := note.strip():
            champ.detail.configure(text=note)
            champ.detail.pack(fill="x", pady=(px(8), 0))

    def _recevoir(self, r):
        cachees = bool(self.progres)
        if not isinstance(r, Exception):  # avant que la liste se remplisse : elle l'affiche en grand
            self.gain = m.group(1) if (m := re.search(r"Jusqu'à (.+?) à récupérer\.", r.note)) else ""
        super()._recevoir(r)
        if not self.remplie:  # les dossiers n'ont pas pu être pesés : la santé se lit quand même
            self._remplir([])
        if not self.ratee:
            self._entete(r)
        if cachees:
            self.vus(self.fiches)

    # ------------------------------------------------------------ la page

    def _parts(self):
        """Ce qui ne va pas, les idées pour libérer de la place, puis les gros dossiers de chaque lecteur."""
        soucis, idees, dossiers, ou = [], [], {}, None
        for x in self.lignes:
            if x.etat is None:
                ou = dossiers.setdefault(x.titre.rsplit(" ", 1)[-1].rstrip(":"), []) if x.titre.startswith("Ce qui prend") else idees
            elif ou is None:
                soucis.append(x)
            else:
                ou.append(x)
        return soucis, idees, dossiers

    def _remplir(self, lignes):
        self.lignes, self.remplie = lignes, True
        self.zone.vider()
        self._ajouter(self._parts()[0])  # ce qui ne va pas, avant tout le reste
        self.recuperer = tk.Frame(self.zone.contenu, bg=FOND)
        self.recuperer.pack(fill="x")
        self._poser_recuperer()
        self.bloc = tk.Frame(self.zone.contenu, bg=FOND)
        self.bloc.pack(fill="x")
        self._garnir()

    # ------------------------------------------------------------ libérer de la place

    def _poser_recuperer(self):
        app, px = self.app, self.app.px
        if not self.remplie or not self.recuperer.winfo_exists():
            return
        for x in self.recuperer.winfo_children():
            x.destroy()
        idees = self._parts()[1]
        if not idees:
            return
        idees = sorted(idees, key=lambda x: x.titre.startswith(A_TRIER))  # d'abord ce que le grand chiffre compte
        Recuperer(self.recuperer, app, self.gain).pack(fill="x", pady=(px(4) if self._parts()[0] else 0, px(8)))
        grille = tk.Frame(self.recuperer, bg=FOND)
        grille.pack(fill="x")
        tuiles = []

        def ranger(large, pose=[0]):
            colonnes = min(len(tuiles), 4 if large >= 4 * px(165) else 2)  # quatre de front, deux quand la place manque
            if colonnes == pose[0] or large < 40:
                return
            pose[0] = colonnes
            for i in range(4):
                grille.columnconfigure(i, weight=int(i < colonnes), uniform="idee" if i < colonnes else "")
            for i, x in enumerate(tuiles):
                x.grid(row=i // colonnes, column=i % colonnes, sticky="nsew", padx=(0 if i % colonnes == 0 else px(5), 0 if i % colonnes == colonnes - 1 else px(5)), pady=(0, px(10)))

        for x in idees:
            tuile = Panneau(grille, px)
            tuiles.append(tuile)
            fond = tuile["bg"]
            corps = tk.Frame(tuile, bg=fond)
            corps.pack(fill="both", expand=True, padx=px(14), pady=px(12))
            nom, _, taille = x.titre.rpartition(" : ")
            tete = tk.Frame(corps, bg=fond)
            tete.pack(fill="x")
            app.texte(tete, taille, 16, True, couleur="accent", fond="carte").pack(side="left")
            marque = tk.Label(tete, text="", font=icone(11), bg=fond, bd=0, fg=COULEURS["ok"])
            marque.pack(side="left", padx=(px(8), 0))
            titre = app.texte(corps, nom, 10, True, fond="carte")
            titre.pack(fill="x", pady=(px(2), 0))
            suivre_sa_largeur(titre)
            detail = app.texte(corps, lier(x.detail), 9, couleur="doux", fond="carte")
            detail.pack(fill="x", pady=(px(4), px(10)))
            suivre_sa_largeur(detail)
            if x.bouton:
                bouton = app.bouton(corps, x.bouton, None, principal=x.lien.startswith("faire:"))
                bouton.pack(side="bottom", anchor="w")
                bouton.configure(command=lambda lien=x.lien, piece=Carte(self, marque, detail, bouton): self.ouvrir(lien, piece))
            tuile.reagir()
        grille.bind("<Configure>", lambda e: ranger(e.width))
        ranger(self.zone.toile.winfo_width())

    # ------------------------------------------------------------ les disques

    def _cle(self, disque):
        return disque.numero if disque.numero is not None else disque.nom

    def _garnir(self):
        app, px = self.app, self.app.px
        montes = {self._cle(x.disque): x.monte for x in self.cartes}
        for x in self.bloc.winfo_children():
            x.destroy()
        self.cartes = []
        if self.fiches:
            tk.Frame(self.bloc, bg=COULEURS["trait"], height=1).pack(fill="x", pady=(px(10), 0))  # ce qui se libère au-dessus, ce qu'on a au-dessous
            app.grand(self.bloc, "Tes disques" if len(self.fiches) > 1 else "Ton disque", 14).pack(fill="x", pady=(px(14), px(8)))
            cles = [self._cle(d) for d, _ in self.fiches]
            if self.choisi not in cles:  # celui qui va le plus mal ; sinon celui de Windows
                pire = min(self.fiches, key=lambda f: (f[1].etat if f[1].etat < 2 else 2, "C" not in f[0].lettres))
                self.choisi = self._cle(pire[0])
            rangee = tk.Frame(self.bloc, bg=FOND)
            rangee.pack(fill="x")
            places = [[x for x in self.lecteurs if x.lettre in d.lettres] for d, _ in self.fiches]
            haut = max(CarteDisque.hauteur(len(x)) for x in places)
            for (disque, verdict), siens in zip(self.fiches, places):
                carte = CarteDisque(rangee, app, disque, verdict, siens, lambda cle=self._cle(disque): self._choisir(cle), haut, montes.get(self._cle(disque), 0.0))
                carte.choisie = self._cle(disque) == self.choisi
                self.cartes.append(carte)

            def ranger(large, pose=[0]):
                colonnes = max(1, min(len(self.cartes), 3, large // px(230)))
                if len(self.cartes) == 4 and colonnes == 3:
                    colonnes = 2
                if colonnes == pose[0] or large < 40:
                    return
                pose[0] = colonnes
                for i in range(max(3, len(self.cartes))):  # aucune colonne vide ne doit garder sa part
                    rangee.columnconfigure(i, weight=int(i < colonnes), uniform="disque" if i < colonnes else "")
                for i, x in enumerate(self.cartes):
                    x.grid(row=i // colonnes, column=i % colonnes, sticky="ew", padx=(0 if i % colonnes == 0 else px(5), 0 if i % colonnes == colonnes - 1 else px(5)), pady=(0, px(6)))

            rangee.bind("<Configure>", lambda e: ranger(e.width))
            for i, x in enumerate(self.cartes):
                x.grid(row=0, column=i, sticky="ew")
                rangee.columnconfigure(i, weight=1)
        self.sous = tk.Frame(self.bloc, bg=FOND)
        self.sous.pack(fill="x")
        self._detailler()

    def _choisir(self, cle):
        if cle == self.choisi:
            return
        cles = [self._cle(carte.disque) for carte in self.cartes]
        sens = -1 if self.choisi in cles and cle in cles and cles.index(cle) < cles.index(self.choisi) else 1
        self.choisi = cle
        place = self.zone.toile.canvasy(0)

        def changer():
            for carte in self.cartes:
                carte.choisir(self._cle(carte.disque) == cle)
            self._detailler()
            self.zone.defiler(place)

        remplacer(self.zone, self.sous, changer, sens)

    def _detailler(self):
        """Sous les cartes : le disque choisi, puis ce qui le remplit. Rien à déplier."""
        app, c, px = self.app, self.app.c, self.app.px
        for x in self.sous.winfo_children():
            x.destroy()
        dossiers = self._parts()[2]
        choisi = next((f for f in self.fiches if self._cle(f[0]) == self.choisi), None)
        if choisi:
            disque, verdict = choisi
            panneau = Panneau(self.sous, px)
            panneau.pack(fill="x", pady=(px(6), 0))
            fond = panneau["bg"]
            corps = tk.Frame(panneau, bg=fond)
            corps.pack(fill="x", padx=px(MARGE), pady=px(14))
            app.texte(corps, disque.nom, 11, True, fond="carte").pack(fill="x")
            phrase = app.texte(corps, verdict.phrase, 10, couleur="doux", fond="carte")
            phrase.pack(fill="x", pady=(px(2), 0))
            self.zone.suivre(phrase, px(2 * MARGE))
            cases = sante.chiffres(disque, time.time())
            if cases:
                Chiffres(corps, app, cases).pack(fill="x", pady=(px(12), 0))
            fin, infos = sante.precisions(disque), self.infos.get(disque.numero)
            if fin or infos and any(infos):
                self._poser_details(corps, disque.numero, fin, infos if infos and any(infos) else None)
            vus = {x for d, _ in self.fiches for x in d.lettres}
            lettres = [x for x in disque.lettres if x in dossiers]
            if "C" in disque.lettres:  # ceux d'aucun disque connu se lisent avec Windows
                lettres += [x for x in dossiers if x not in vus]
        else:
            lettres = list(dossiers)
        for lettre in lettres:
            self._poser_dossiers(lettre, dossiers[lettre])

    def _poser_details(self, corps, numero, fin, infos):
        app, px = self.app, self.app.px
        fond = corps["bg"]
        plus = tk.Frame(corps, bg=fond)
        if fin:
            petit = app.texte(plus, fin, 9, couleur="doux", fond="carte")
            petit.pack(fill="x", pady=(px(6), 0))
            self.zone.suivre(petit, px(2 * MARGE))
        if infos:
            Infos(plus, app, infos).pack(fill="x", pady=(px(14), 0))

        def montrer():
            ouvert = numero in self.ouverts
            bouton.configure(text="Masquer les détails" if ouvert else "Voir les détails")
            deplier(plus, ouvert, lambda: plus.pack(fill="x", before=bouton), plus.pack_forget)

        def basculer():
            self.ouverts ^= {numero}
            montrer()

        bouton = Bouton(corps, px, "", basculer, hauteur=32)
        bouton.pack(anchor="w", pady=(px(10), 0))
        montrer()

    def _poser_dossiers(self, lettre, lignes):
        app, px = self.app, self.app.px
        app.grand(self.sous, f"Ce qui remplit {lettre}:", 14).pack(fill="x", pady=(px(18), 0))
        app.texte(self.sous, "Tes plus gros dossiers. Rien n'est à effacer ici : c'est pour savoir où part la place.", 9, couleur="doux").pack(fill="x", pady=(px(2), px(8)))
        panneau = Panneau(self.sous, px)
        panneau.pack(fill="x")
        fond = panneau["bg"]
        plus = max(_octets(x.titre.rpartition(" : ")[2]) for x in lignes) or 1
        for i, x in enumerate(lignes):
            rang = tk.Frame(panneau, bg=fond)
            rang.pack(fill="x", padx=px(MARGE), pady=(px(6) if i == 0 else 0, px(6) if i == len(lignes) - 1 else 0))
            place = tk.Frame(rang, bg=fond, width=px(140), height=px(1))
            place.pack(side="right", fill="y")
            place.pack_propagate(False)
            barre = Dossier(rang, app, x, _octets(x.titre.rpartition(" : ")[2]) / plus)
            barre.pack(fill="x")
            if x.bouton:
                bouton = Bouton(place, px, x.bouton, None, largeur=px(128), hauteur=30)  # tous de la même taille
                bouton.pack(side="right", expand=True, anchor="e")
                bouton.configure(command=lambda lien=x.lien, barre=barre: self.ouvrir(lien, barre))
