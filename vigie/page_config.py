"""L'écran Config : le plan du PC, ce qui peut y changer à droite, et le total en bas. Tout ce qu'il dit vient d'atelier.py."""

import math
import os
import queue
import threading
import tkinter as tk
from collections import namedtuple
from tkinter import font as polices

import atelier
import composants
import configurateur
import diagnostic
import maj
import pieces
from atelier import FREIN, INCONNU, NEUF, Atelier, Carte, Legende, Lien, Ligne, Pilules, Recherche, euros
from dessin import COULEURS, FOND, Attente, Bouton, Champ, Defilant, chiffre, lettre, lier, melange, police
from lisse import Planche

GUETTER_MS, LONG_MS, FRAPPE_MS, PRIX_MS = 50, 300, 150, 1000  # entre deux regards ; au-delà, la silhouette se montre ; après la dernière lettre tapée ; entre deux regards sur les prix
RAFRAICHIR_S = 24 * 3600  # les prix sont repris sur internet une fois par jour au plus

# Le plan, en points de la maquette : (x, y, largeur, hauteur, arrondi), du fond vers le dessus.
LARGE, HAUT, PLAT = 262, 362, 254  # `PLAT` : la hauteur d'un portable, sans alimentation ni boîtier
FORMES = {
    "boi": (1, 1, 260, 360, 16),
    "cm": (12, 12, 184, 258, 10),
    "cpu": (21, 21, 106, 106, 53),
    "ven": (24, 136, 100, 22, 6),
    "ram": (136, 18, 56, 142, 6),
    "gpu": (24, 168, 226, 42, 8),
    "ssd": (24, 220, 158, 20, 5),
    "psu": (12, 284, 130, 64, 10),
}
AU_CLAVIER = ("cpu", "gpu", "ram", "cm", "ssd", "psu", "ven", "boi")
ECHELLE, MOINDRE, PART = 1.25, 0.9, 0.45  # du plan par rapport à la maquette, au plus et au moins ; sa part de la largeur
TRAITS = 48  # autour du processeur
CAISSE, BORD, FLOU, REMPLI = "#191816", "#3a3832", "#6b675d", "#2b3a32"  # l'intérieur du PC ; ses bords ; ce que Windows ne voit pas ; ce qui sert
ENCRE, OMBRE, AVANT = "#5d594f", "#cfcabd", "#6f8a78"  # sur une pièce neuve, plus claire : les petits textes, ce qui sert ; les images d'aujourd'hui
CHAUFFE = melange(COULEURS["carte"], COULEURS["alerte"], 0.52)  # ce qui sert, sur la pièce qui freine

Tete = namedtuple("Tete", "titre note retour")  # `retour` : ce qu'on retrouve en revenant, ou « »


def lire(dossier):
    """(catalogue, PC, jeux). Une fraction de seconde, ou quelques-unes si un disque dort : à appeler hors de la fenêtre."""
    catalogue = pieces.charger(dossier)
    return catalogue, composants.lire(catalogue), configurateur.jeux(diagnostic.lire_parties(dossier))


# ---------------------------------------------------------------- plan


class Plan(tk.Canvas):
    """Le PC vu de côté. Chaque pièce se remplit selon ce qu'elle sert, et s'ouvre d'un clic, ou avec Tab puis Entrée."""

    def __init__(self, parent, px, ouvrir):
        super().__init__(parent, bg=FOND, width=1, height=1, highlightthickness=0, takefocus=True)
        self.px, self.ouvrir, self.e = px, ouvrir, 0
        self.zones, self.places, self.ouverte = {}, [], ""
        self.survole = self.vise = self.photo = None
        self.create_image(0, 0, anchor="nw", tags="plan")
        self.bind("<Motion>", lambda e: self._survoler(self.sous(e.x, e.y)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        self.bind("<Button-1>", lambda e: (cle := self.sous(e.x, e.y)) and self.ouvrir(cle))
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: self.vise and self.ouvrir(self.vise))
        for touche, pas in (("<Tab>", 1), ("<Shift-Tab>", -1), ("<Right>", 1), ("<Down>", 1), ("<Left>", -1), ("<Up>", -1)):
            self.bind(touche, lambda e, pas=pas: self._suivante(pas))
        self.bind("<FocusIn>", lambda _: self._viser(self.vise or next((x for x in AU_CLAVIER if x in self.zones), None)))
        self.bind("<FocusOut>", lambda _: self._viser(None))

    def montrer(self, zones, places, ouverte):
        if (zones, places, ouverte) != (self.zones, self.places, self.ouverte) or not self.photo:
            self.zones, self.places, self.ouverte = zones, places, ouverte
            self.dessiner()

    def mesurer(self, e):
        """`e` : pixels par point de la maquette."""
        if abs(e - self.e) > 0.005:
            self.e = e
            self.dessiner()

    def liberer(self):
        self.photo = None
        self.delete("mot")
        self.itemconfigure("plan", image="")

    # -------- souris et clavier

    def sous(self, x, y):
        """La pièce à cet endroit : la plus au-dessus."""
        x, y = x / (self.e or 1), y / (self.e or 1)
        ici = [cle for cle, (gauche, haut, l, h, _) in FORMES.items() if cle in self.zones and gauche <= x <= gauche + l and haut <= y <= haut + h]
        if "cpu" in ici and math.hypot(x - 74, y - 74) > 53:
            ici.remove("cpu")
        return ici[-1] if ici else None

    def _survoler(self, cle):
        if cle != self.survole:
            self.survole = cle
            self.configure(cursor="hand2" if cle else "")
            self.dessiner()

    def _viser(self, cle):
        if cle != self.vise:
            self.vise = cle
            self.dessiner()

    def _suivante(self, pas):
        """La pièce d'à côté ; après la dernière, la touche Tab quitte le plan."""
        siennes = [x for x in AU_CLAVIER if x in self.zones]
        rang = siennes.index(self.vise) + pas if self.vise in siennes else 0
        if 0 <= rang < len(siennes):
            self._viser(siennes[rang])
            return "break"
        return None

    # -------- dessin

    def dessiner(self):
        if not self.zones or not self.e:
            return
        self.delete("mot")
        tour = "boi" in self.zones
        l, h = round(LARGE * self.e), round((HAUT if tour else PLAT) * self.e)
        self.configure(width=l, height=h)
        self.plan = Planche(l, h, FOND)
        if tour:
            self._boitier()
            self._carte_mere()
            self._ventirad()
            self._alimentation()
        else:
            self._plaque((1, 1, 260, 252, 16), CAISSE, BORD)
        self._processeur()
        self._memoire()
        self._carte_graphique()
        self._disques()
        if self.vise:
            x, y, l, h, r = FORMES[self.vise]
            self._contour((x - 3, y - 3, l + 6, h + 6, r + 3) if self.vise != "boi" else FORMES["boi"], COULEURS["ok"], self.px(2))
        meme_taille = self.photo and (self.photo.width(), self.photo.height()) == (self.plan.largeur, self.plan.hauteur)
        self.photo = self.plan.vers(self.photo if meme_taille else None)
        self.itemconfigure("plan", image=self.photo)
        self.plan = None

    def _cadre(self, forme):
        """En pixels entiers : un bord entre deux pixels serait flou."""
        x, y, l, h, r = forme
        gauche, haut = round(x * self.e), round(y * self.e)
        return gauche, haut, round((x + l) * self.e) - gauche, round((y + h) * self.e) - haut, r * self.e

    def _contour(self, forme, couleur, epaisseur=1.0, tirets=0):
        self.plan.contour(*self._cadre(forme), couleur, epaisseur, tirets)

    def _plaque(self, forme, fond, bord, tirets=0):
        x, y, l, h, r = self._cadre(forme)
        self.plan.rectangle(x, y, l, h, min(r, h / 2), fond)
        self.plan.contour(x, y, l, h, min(r, h / 2), bord, self.px(1), tirets)

    def _bord(self, cle):
        """(couleur, longueur des tirets) du bord d'une pièce."""
        etat = self.zones[cle].etat
        if cle == self.ouverte or etat == NEUF and cle not in ("cm", "ssd"):  # la carte mère reste sombre, et le disque d'avant reste là
            return COULEURS["texte"], 0
        return COULEURS["doux"] if cle == self.survole else FLOU if etat == INCONNU else BORD, 4 * self.e if etat == INCONNU else 0

    def _piece(self, cle, forme=None, fond=None):
        """Dessine le fond et le bord d'une pièce ; rend ses deux encres, celle des valeurs et celle des petits textes."""
        neuve = self.zones[cle].etat == NEUF
        self._plaque(forme or FORMES[cle], fond or COULEURS["texte" if neuve else "carte"], *self._bord(cle))
        if neuve and not fond and cle == self.ouverte:  # elle est déjà claire : un second bord montre qu'elle est ouverte
            x, y, l, h, r = forme or FORMES[cle]
            self._contour((x - 3, y - 3, l + 6, h + 6, r + 3), COULEURS["texte"], self.px(1))
        return (FOND, ENCRE) if neuve and not fond else (COULEURS["texte"], COULEURS["doux"])

    def _ecrire(self, x, y, texte, couleur, large, petit=False, ancre="w", lignes=1):
        """Un texte qui tient dans cette largeur : plus petit s'il le faut, puis coupé. Rend la largeur prise."""
        pixels, large = round((11 if petit else 12) * self.e), large * self.e
        while (lettres := polices.Font(self, police(-pixels))).measure(texte) > large * lignes * 0.92 and pixels > 9 * self.e:
            pixels -= 1
        while len(texte) > 4 and lettres.measure(texte) > large * lignes * (1 if lignes == 1 else 0.85):
            texte = texte.rstrip("…")[:-1].rstrip() + "…"
        self.create_text(x * self.e, y * self.e, text=texte, font=police(-pixels), fill=couleur, anchor=ancre, width=round(large) + 2 if lignes > 1 else 0, tags="mot")
        return lettres.measure(texte) / self.e

    def _rond(self, x, y, *rayons, couleur=BORD):
        for r in rayons:
            self.plan.cercle(x * self.e, y * self.e, r * self.e, couleur, self.px(1))

    def _boitier(self):
        clair, doux = self._piece("boi", fond=CAISSE)
        for y in (42, 90, 138):
            self._rond(228, y, 19, 5)
        self._ecrire(156, 308, "Boîtier", doux, 98, petit=True)
        self._ecrire(156, 317, self.zones["boi"].valeur, clair, 98, ancre="nw", lignes=2)

    def _etiquette(self, x, y, texte, couleur, neuve, ancre="w"):
        """Un petit texte, sur fond clair quand la pièce est neuve."""
        if neuve:
            l = polices.Font(self, police(-round(12 * self.e))).measure(texte) / self.e + 10
            self._plaque((x - 5 if ancre == "w" else x - l / 2, y - 9, l, 18, 5), COULEURS["texte"], COULEURS["texte"])
        self._ecrire(x, y, texte, FOND if neuve else couleur, 100, ancre=ancre)

    def _carte_mere(self):
        clair, doux = self._piece("cm", fond=COULEURS["carte"])
        l = self._ecrire(24, 254, "Carte mère", doux, 90, petit=True)
        neuve = self.zones["cm"].etat == NEUF
        self._etiquette(24 + l + (10 if neuve else 6), 254, self.zones["cm"].valeur, clair, neuve)

    def _processeur(self):
        z, c = self.zones["cpu"], COULEURS
        clair, doux = self._piece("cpu")
        neuve, traits = z.etat == NEUF, []
        plein = ENCRE if neuve else c["alerte" if z.etat == FREIN else "ok"]
        vifs = round(TRAITS * (z.part or 0) / 100)
        for k in range(TRAITS):
            angle = math.radians(k * 360 / TRAITS - 90)
            traits.append((*(74 * self.e + r * self.e * f(angle) for r in (39.6, 48.4) for f in (math.cos, math.sin)), plein if k < vifs else OMBRE if neuve else BORD, 1))
        self.plan.traits(traits, 1.9 * self.e)
        self._ecrire(74, 66, "Processeur", doux, 72, petit=True, ancre="center")
        self._ecrire(74, 82, z.valeur, clair, 72, ancre="center")

    def _ventirad(self):
        _, doux = self._piece("ven")
        self._ecrire(74, 147, self.zones["ven"].valeur, FOND if self.zones["ven"].etat == NEUF else doux, 94, petit=True, ancre="center")

    def _memoire(self):
        z = self.zones["ram"]
        neuve, (bord, _), n = z.etat == NEUF, self._bord("ram"), len(self.places)
        for i, pleine in enumerate(self.places):
            forme = (162 - (12 * n - 4) / 2 + 12 * i, 24, 8, 98, 2)
            if not pleine:
                self._contour(forme, BORD, self.px(1))
                continue
            self._plaque(forme, COULEURS["texte" if neuve else "carte"], bord)
            x, y, l, h, _ = self._cadre(forme)
            dedans, haut = l - 2 * self.px(1), round((h - 2 * self.px(1)) * (z.part or 0) / 100)
            if haut > 2:
                self.plan.rectangle(x + self.px(1), y + h - self.px(1) - haut, dedans, haut, 1, OMBRE if neuve else COULEURS["alerte"] if z.etat == FREIN else REMPLI)
        self._ecrire(162, 132, "Mémoire", COULEURS["doux"], 60, petit=True, ancre="center")
        self._etiquette(162, 150, z.valeur, COULEURS["texte"], neuve, ancre="center")

    def _remplir(self, forme, part, moindre, couleur):
        """La partie qui sert, depuis la gauche."""
        x, y, l, h, r = self._cadre(forme)
        bord = self.px(1)
        plein = max(moindre * self.e, (l - 2 * bord) * part / 100)
        self.plan.rectangle(x + bord, y + bord, plein, h - 2 * bord, min(r - bord, plein / 2), couleur)

    def _carte_graphique(self):
        z = self.zones["gpu"]
        clair, doux = self._piece("gpu")
        if z.part:
            self._remplir(FORMES["gpu"], z.part, 14, OMBRE if z.etat == NEUF else CHAUFFE if z.etat == FREIN else REMPLI)
            self._ecrire(240, 189, f"{z.part} %", clair, 40, ancre="e")
        self._ecrire(34, 181, "Carte graphique", COULEURS["texte"] if z.etat == FREIN else doux, 160, petit=True)
        self._ecrire(34, 197, z.valeur, clair, 160)

    def _disques(self):
        for i, (nom, part, neuf) in enumerate(self.zones["ssd"].valeur):
            forme = (24 + 82 * i, 220, 76, 20, 5)
            self._plaque(forme, COULEURS["texte" if neuf else "carte"], *((COULEURS["texte"], 0) if neuf else self._bord("ssd")))
            if part:
                self._remplir(forme, part, 8, REMPLI)
            self._ecrire(32 + 82 * i, 230, nom, FOND if neuf else COULEURS["texte"], 64, petit=True)

    def _alimentation(self):
        clair, doux = self._piece("psu")
        self._rond(116, 316, 17, 4, couleur=ENCRE if clair == FOND else BORD)
        self._ecrire(24, 308, "Alimentation", doux, 72, petit=True)
        self._ecrire(24, 325, self.zones["psu"].valeur, clair, 72)


# ---------------------------------------------------------------- volet


class LeLien(tk.Label):
    """Un texte qui se clique."""

    def __init__(self, parent, px, texte, action, couleur="ok", fond=FOND):
        super().__init__(parent, text=texte, font=police(9), fg=COULEURS[couleur], bg=fond, bd=0, padx=0, pady=0, cursor="hand2", takefocus=True, highlightthickness=1, highlightbackground=fond, highlightcolor=COULEURS["ok"])
        self.couleur = couleur
        self.bind("<Enter>", lambda _: self.configure(fg=COULEURS["texte"]))
        self.bind("<Leave>", lambda _: self.configure(fg=COULEURS[couleur]))
        for evenement in ("<Button-1>", "<Return>", "<space>"):
            self.bind(evenement, lambda _: action())

    def sur(self, fond):
        self.configure(bg=fond, highlightbackground=fond)


class Case(tk.Canvas):
    """Un bloc sur une plaque arrondie, qui se clique s'il porte une action. Sa hauteur suit ses textes."""

    BAS = 8  # entre deux blocs

    def __init__(self, volet, bloc):
        super().__init__(volet.contenu, bg=FOND, width=1, height=1, highlightthickness=0)
        self.volet, self.px, self.large, self.photo = volet, volet.px, 0, None
        self.dessus = self.vise = False  # sous la souris, atteinte au clavier
        for evenement, nom, oui in (("<Enter>", "dessus", True), ("<Leave>", "dessus", False), ("<FocusIn>", "vise", True), ("<FocusOut>", "vise", False)):
            self.bind(evenement, lambda _, nom=nom, oui=oui: self._viser(nom, oui))
        for evenement in ("<Button-1>", "<Return>", "<space>"):
            self.bind(evenement, lambda _: self.bloc.action and volet.agir(self.bloc.action))
        self.bind("<Configure>", lambda e: e.width != self.large and self.refaire(e.width))
        self.recevoir(bloc)

    def recevoir(self, bloc):
        self.bloc = bloc
        self.configure(cursor="hand2" if bloc.action else "", takefocus=bool(bloc.action))
        self.refaire(self.volet.large)

    def refaire(self, large):
        self.large = large
        self.delete("all")
        for x in self.winfo_children():
            x.destroy()
        self.liens = []
        self.create_image(0, 0, anchor="nw", tags="plaque")
        self.haut = self.poser(large)
        self.configure(height=self.haut)
        self.peindre()

    def _viser(self, nom, oui):
        if nom == "dessus" and not oui and (sous := self.winfo_containing(*self.winfo_pointerxy())) and str(sous).startswith(str(self)):
            return  # passée sur un de ses liens
        setattr(self, nom, oui)
        if self.vise and nom == "vise":
            self.volet.voir(self)
        self.peindre()

    @property
    def fond(self):
        return COULEURS["survol" if self.dessus and self.bloc.action else "carte"]

    def peindre(self):
        self.photo = self.volet.plaque(self.large, self.haut, self.fond, self.bloc.choisie, self.vise)
        self.itemconfigure("plaque", image=self.photo)
        for x in self.liens:
            x.sur(self.fond)

    def ecrire(self, x, y, texte, lettres, couleur="texte", ancre="nw", large=0):
        """Rend le bas du texte."""
        numero = self.create_text(x, y, text=lier(texte), font=lettres, fill=COULEURS[couleur], anchor=ancre, width=large)
        return self.bbox(numero)[3]

    def largeur(self, texte, lettres):
        return polices.Font(self, lettres).measure(texte)

    def lien(self, droite, milieu, texte, action):
        """Un lien calé à droite. Rend sa largeur."""
        x = LeLien(self, self.px, texte, lambda: self.volet.agir(action), fond=self.fond)
        self.liens.append(x)
        self.create_window(droite, milieu, anchor="e", window=x)
        return x.winfo_reqwidth()


class UneLigne(Case):
    """Une pièce : son nom, ce qu'elle donne, son prix. Un rond plein quand elle est choisie."""

    BAS = 6
    ROND, PRIX = 14, "Voir les prix"

    def poser(self, large):
        b, px = self.bloc, self.px
        gauche, droite, haut = px(12) if b.choisie is None else px(12 + self.ROND + 10), large - px(12), px(9)
        prix = "" if b.prix is None else euros(b.prix)
        reserve = max(self.largeur(prix, chiffre(12)), self.largeur(self.PRIX, police(9)) if b.boutique else 0)
        place = droite - gauche - (reserve + px(14) if reserve else 0)
        y = self.ecrire(gauche, haut, b.nom, police(10, True), large=place)
        if b.detail:
            y = self.ecrire(gauche, y, b.detail, police(9), "doux", large=place)
        fin = y + px(9)
        if prix:
            milieu = fin / 2 - (px(9) if b.boutique else 0)
            self.ecrire(droite, milieu, prix, chiffre(12), ancre="e")
        if b.boutique:
            self.lien(droite, fin / 2 + px(10), self.PRIX, b.boutique)
        if b.choisie is not None:
            self.create_image(px(12), fin / 2, anchor="w", image=self.volet.rond(b.choisie, self.fond), tags="rond")
        return fin

    def peindre(self):
        super().peindre()
        if self.bloc.choisie is not None:
            self.point = self.volet.rond(self.bloc.choisie, self.fond)
            self.itemconfigure("rond", image=self.point)


class UneCarte(Case):
    """Une des trois idées. Choisie, elle détaille ce qu'il faut acheter."""

    def poser(self, large):
        b, px = self.bloc, self.px
        gauche, droite = px(13), large - px(13)
        ligne = px(20)
        self.ecrire(gauche, px(20), b.nom, police(10, True), ancre="w")
        if b.conseil:
            self.ecrire(gauche + self.largeur(b.nom, police(10, True)) + px(9), px(20), "Conseillé", police(9), "ok", "w")
        self.ecrire(droite, px(20), euros(b.prix), chiffre(14), ancre="e")
        y = px(33)
        if b.detail:
            y = self.ecrire(gauche, y, b.detail, police(9), "doux", large=droite - gauche)
        for nom, prix, action in b.lignes:
            milieu = y + ligne // 2 + px(1)
            l = self.lien(droite, milieu, UneLigne.PRIX, action)
            self.ecrire(droite - l - px(10), milieu, euros(prix), police(9), ancre="e")
            place = droite - gauche - l - px(20) - self.largeur(euros(prix), police(9))
            self.ecrire(gauche, milieu, self._couper(nom, place), police(9), "doux", "w")
            y += ligne
        self.barre = None
        if b.barre:
            y += px(9)
            self.create_image(gauche, y, anchor="nw", tags="barre")
            y += px(4)
        for i, texte in enumerate(b.textes):
            y = self.ecrire(gauche, y + px(0 if i else 6), texte, police(9), large=droite - gauche)
        return y + px(11)

    def _couper(self, texte, large):
        lettres = polices.Font(self, police(9))
        while lettres.measure(texte) > large and len(texte) > 5:
            texte = texte.rstrip("…")[:-1].rstrip() + "…"
        return texte

    def peindre(self):
        super().peindre()
        if not self.bloc.barre:
            return
        l, h = self.large - 2 * self.px(13), self.px(4)
        plan = Planche(l, h, self.fond)
        avant, apres = (max(h, round(l * x)) for x in self.bloc.barre)
        for long, couleur in ((l, COULEURS["survol"] if self.fond != COULEURS["survol"] else BORD), (apres, COULEURS["texte"]), (avant, AVANT)):
            plan.rectangle(0, 0, long, h, h / 2, couleur)
        self.barre = plan.vers()
        self.itemconfigure("barre", image=self.barre)


class LaTete(tk.Frame):
    """Le titre du volet. Sa note est à droite, ou dessous quand elle explique une pièce."""

    BAS = 10

    def __init__(self, volet, bloc):
        super().__init__(volet.contenu, bg=FOND)
        self.volet, self.px = volet, volet.px
        self.bind("<Configure>", lambda e: self._ranger(e.width))
        self.recevoir(bloc)

    def recevoir(self, bloc):
        self.bloc = bloc
        for x in self.winfo_children():
            x.destroy()
        if bloc.retour:
            LeLien(self, self.px, f"‹  {bloc.retour}", lambda: self.volet.agir(("retour",)), "doux").pack(anchor="w", pady=(0, self.px(6)))
        self.titre = tk.Label(self, text=bloc.titre, font=lettre(13), fg=COULEURS["texte"], bg=FOND, bd=0, padx=0, pady=0, anchor="w")
        self.note = tk.Label(self, text=lier(bloc.note), font=police(9), fg=COULEURS["doux"], bg=FOND, bd=0, padx=0, pady=0, anchor="w", justify="left")
        self._ranger(self.volet.large)

    def _ranger(self, large):
        cote_a_cote = not self.bloc.retour and self.titre.winfo_reqwidth() + self.note.winfo_reqwidth() + self.px(16) <= large
        self.note.configure(wraplength=0 if cote_a_cote else large)
        for x in (self.titre, self.note):
            x.pack_forget()
        if cote_a_cote:
            self.note.pack(side="right", anchor="s", pady=(0, self.px(2)))
            self.titre.pack(side="left")
        else:
            self.titre.pack(fill="x")
            self.note.pack(fill="x", pady=(self.px(2), 0))


class LaLegende(tk.Label):
    HAUT, BAS = 8, 7

    def __init__(self, volet, bloc):
        super().__init__(volet.contenu, font=police(9), fg=COULEURS["doux"], bg=FOND, bd=0, padx=0, pady=0, anchor="w", justify="left", wraplength=volet.large)
        self.bind("<Configure>", lambda e: self.configure(wraplength=e.width))
        self.recevoir(bloc)

    def recevoir(self, bloc):
        self.bloc = bloc
        self.configure(text=lier(bloc.texte))


class LeRenvoi(tk.Frame):
    """Un lien seul sur sa ligne."""

    HAUT, BAS = 2, 6

    def __init__(self, volet, bloc):
        super().__init__(volet.contenu, bg=FOND)
        self.lien = LeLien(self, volet.px, "", lambda: volet.agir(self.bloc.action))
        self.lien.pack(anchor="w")
        self.recevoir(bloc)

    def recevoir(self, bloc):
        self.bloc = bloc
        self.lien.configure(text=f"{bloc.texte}  ›")


class Flot(tk.Frame):
    """Des boutons à la suite, sur autant de rangées qu'il en faut."""

    ECART = 8

    def __init__(self, parent, px, agir):
        super().__init__(parent, bg=FOND, height=1)
        self.px, self.agir, self.choix = px, agir, None
        self.bind("<Configure>", lambda e: self._ranger(e.width))

    def montrer(self, choix):
        """`choix` : [(texte, choisi, action)]."""
        if choix == self.choix:
            return
        boutons = self.winfo_children()
        for x in boutons[len(choix) :]:
            x.destroy()
        for i, (texte, choisi, action) in enumerate(choix):
            if i < len(boutons):
                boutons[i].principal = choisi
                boutons[i].configure(text=texte, command=lambda action=action: self.agir(action))
            else:
                Bouton(self, self.px, texte, lambda action=action: self.agir(action), principal=choisi, hauteur=30)
        self.choix = choix
        self._ranger(self.winfo_width())

    def _ranger(self, large):
        x = y = 0
        for b in self.winfo_children():
            l = b.winfo_reqwidth()
            if x and x + l > large > 1:
                x, y = 0, y + self.px(30 + self.ECART)
            b.place(x=x, y=y)
            x += l + self.px(self.ECART)
        self.configure(height=y + self.px(30) if self.winfo_children() else 1)


class LesPilules(Flot):
    BAS = 10

    def __init__(self, volet, bloc):
        super().__init__(volet.contenu, volet.px, volet.agir)
        self.recevoir(bloc)

    def recevoir(self, bloc):
        self.bloc = bloc
        self.montrer(bloc.choix)


class LaRecherche(tk.Canvas):
    """Où taper le nom de son boîtier. Ce qui est tapé reste pendant que les réponses changent dessous."""

    BAS, EXEMPLE = 10, "Par exemple : H510 Flow"

    def __init__(self, volet, bloc):
        px = volet.px
        super().__init__(volet.contenu, bg=FOND, width=1, height=px(38), highlightthickness=0, cursor="xterm")
        self.volet, self.px, self.bloc, self.minuteur, self.photo = volet, px, bloc, None, None
        c = COULEURS
        self.create_image(0, 0, anchor="nw", tags="plaque")
        self.entree = tk.Entry(self, font=police(10), bg=c["survol"], fg=c["texte"], insertbackground=c["texte"], selectbackground=c["ok"], selectforeground=FOND, relief="flat", bd=0, highlightthickness=0)
        self.entree.insert(0, bloc.texte)
        self.exemple = tk.Label(self.entree, text=self.EXEMPLE, font=police(10), bg=c["survol"], fg=c["doux"], bd=0, padx=px(1), pady=0, cursor="xterm")
        self.create_window(px(16), px(19), anchor="w", window=self.entree, tags="entree")
        self.exemple.bind("<Button-1>", lambda _: self.entree.focus_set())
        self.bind("<Button-1>", lambda _: self.entree.focus_set())
        self.entree.bind("<KeyRelease>", lambda _: self._attendre())
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.entree.bind(evenement, lambda _: self.after_idle(self._peindre))
        self.bind("<Configure>", lambda _: self._peindre())
        self._montrer_exemple()
        self.entree.focus_set()

    def recevoir(self, bloc):
        """Seulement si le texte a changé ailleurs qu'ici : un boîtier vient d'être choisi."""
        self.bloc = bloc
        if self.entree.get() != bloc.texte:
            self.entree.delete(0, "end")
            self.entree.insert(0, bloc.texte)
            self._montrer_exemple()

    def destroy(self):
        if self.minuteur:
            self.after_cancel(self.minuteur)
        super().destroy()

    def _montrer_exemple(self):
        if self.entree.get():
            self.exemple.place_forget()
        else:
            self.exemple.place(x=self.px(2), rely=0.5, anchor="w")

    def _attendre(self):
        self._montrer_exemple()
        if self.minuteur:
            self.after_cancel(self.minuteur)
        self.minuteur = self.after(FRAPPE_MS, self._chercher)

    def _chercher(self):
        self.minuteur = None
        if self.entree.get() != self.bloc.texte:
            self.bloc = Recherche(self.entree.get())
            self.volet.agir(("chercher", self.bloc.texte))

    def _peindre(self):
        l, h = self.winfo_width(), self.px(38)
        if l < 40:
            return
        plan = Planche(l, h, FOND)
        plan.rectangle(0, 0, l, h, h / 2, COULEURS["survol"])
        if self.focus_get() is self.entree:
            plan.contour(0, 0, l, h, h / 2, COULEURS["ok"], self.px(2))
        self.photo = plan.vers()
        self.itemconfigure("plaque", image=self.photo)
        self.itemconfigure("entree", width=l - 2 * self.px(16))


BLOCS = {Tete: LaTete, Carte: UneCarte, Ligne: UneLigne, Legende: LaLegende, Lien: LeRenvoi, Pilules: LesPilules, Recherche: LaRecherche}


class Volet(Defilant):
    """La colonne de droite. Un bloc qui n'a pas changé reste en place : rien ne saute, et le clavier garde sa position."""

    def __init__(self, parent, px, agir):
        super().__init__(parent, px, COULEURS)
        self.px, self.agir = px, agir
        self.blocs, self.plaques, self.taille, self.ouvert = [], {}, 0, None

    @property
    def large(self):
        """Avant d'être affichée, une largeur vraisemblable : les blocs prennent tout de suite leur bonne hauteur, ou presque."""
        return self.toile.winfo_width() if self.toile.winfo_width() > 50 else self.px(440)

    def vider(self):
        self.blocs, self.ouvert = [], None
        self.plaques.clear()
        super().vider()

    def montrer(self, ouvert, blocs):
        """`ouvert` : la pièce dont on parle ; en changer repart du haut."""
        if ouvert != self.ouvert:
            self.vider()
            self.ouvert = ouvert
        for i, bloc in enumerate(blocs):
            if i < len(self.blocs) and type(self.blocs[i].bloc) is type(bloc):
                if self.blocs[i].bloc != bloc:
                    self.blocs[i].recevoir(bloc)
                continue
            self._retirer(i)
            x = BLOCS[type(bloc)](self, bloc)
            x.pack(fill="x", pady=(self.px(getattr(x, "HAUT", 0)), self.px(x.BAS)))
            self.blocs.append(x)
        self._retirer(len(blocs))

    def _retirer(self, rang):
        for x in self.blocs[rang:]:
            x.destroy()
        del self.blocs[rang:]

    def voir(self, bloc):
        """Fait défiler jusqu'à ce bloc, atteint au clavier."""
        self.update_idletasks()
        y, h, total, visible = bloc.winfo_y(), bloc.winfo_height(), max(1, self.contenu.winfo_height()), self.toile.winfo_height()
        haut = self.toile.canvasy(0)
        if y < haut:
            self.toile.yview_moveto(y / total)
        elif y + h > haut + visible:
            self.toile.yview_moveto((y + h - visible) / total)

    def plaque(self, l, h, fond, choisie, vise):
        """Les blocs de même taille et de même aspect partagent leur image. Une seule largeur à la fois : la leur."""
        if l != self.taille:
            self.plaques.clear()
            self.taille = l
        cle = l, h, fond, bool(choisie), vise
        if cle not in self.plaques:
            plan, r = Planche(l, h, FOND), self.px(10)
            plan.rectangle(0, 0, l, h, r, fond)
            if vise or choisie:
                plan.contour(0, 0, l, h, r, COULEURS["ok" if vise else "texte"], self.px(2 if vise else 1))
            self.plaques[cle] = plan.vers()
        return self.plaques[cle]

    def rond(self, choisi, fond):
        cle = choisi, fond
        if cle not in self.plaques:
            cote = self.px(UneLigne.ROND)
            plan, milieu = Planche(cote, cote, fond), cote / 2
            if choisi:
                plan.cercle(milieu, milieu, milieu - self.px(2), COULEURS["texte"], self.px(4))
            else:
                plan.cercle(milieu, milieu, milieu - 0.5, COULEURS["doux"], 1)
            self.plaques[cle] = plan.vers()
        return self.plaques[cle]


# ---------------------------------------------------------------- bas de page


class Total(tk.Frame):
    """Ce que coûte le choix en cours, ce qu'il change, et les configs enregistrées."""

    def __init__(self, parent, px, agir):
        super().__init__(parent, bg=FOND)
        self.px, c = px, COULEURS
        tk.Frame(self, bg=c["trait"], height=1).pack(fill="x")
        rangee = tk.Frame(self, bg=FOND, height=px(64))  # toujours la même hauteur : une phrase plus longue ne fait pas bouger le plan
        rangee.pack(fill="x")
        rangee.pack_propagate(False)
        self.prix = tk.Label(rangee, font=chiffre(20), fg=c["texte"], bg=FOND, bd=0, padx=0, pady=0)
        self.prix.pack(side="left", padx=(0, px(16)))
        self.garder = Bouton(rangee, px, "Enregistrer", lambda: agir(("garder",)), principal=True)
        self.zero = Bouton(rangee, px, "Tout remettre", lambda: agir(("zero",)))
        self.phrase = tk.Label(rangee, font=police(9), fg=c["doux"], bg=FOND, bd=0, padx=0, pady=0, anchor="w", justify="left")
        self.phrase.pack(side="left", fill="x", expand=True)
        self.phrase.bind("<Configure>", lambda e: self.phrase.configure(wraplength=e.width))
        self.gardees = Flot(self, px, agir)

    def montrer(self, prix, phrase, configs, enregistree, change):
        """`change` : une pièce au moins est choisie."""
        self.prix.configure(text=euros(prix))
        self.phrase.configure(text=lier(phrase))
        if change:
            self.garder.pack(side="right", padx=(self.px(8), 0), before=self.phrase)
            self.zero.pack(side="right", padx=(self.px(16), 0), before=self.phrase)
        else:  # rien à remettre, rien à enregistrer
            self.garder.pack_forget()
            self.zero.pack_forget()
        if (self.garder["text"] == "Retirer") != enregistree:
            self.garder.principal = not enregistree
            self.garder.configure(text="Retirer" if enregistree else "Enregistrer")
        if configs:
            self.gardees.pack(fill="x", pady=(0, self.px(4)))
        else:
            self.gardees.pack_forget()
        self.gardees.montrer(configs)


# ---------------------------------------------------------------- page


class PageConfig(tk.Frame):
    """`lire(dossier)` : le catalogue, le PC et les jeux ; `rafraichir()` : reprend les prix sur internet, True s'ils sont plus récents."""

    def __init__(self, parent, app, lire=lire, rafraichir=maj.rafraichir_pieces):
        super().__init__(parent, bg=FOND)
        self.app, self.px, self.lire, self.rafraichir = app, app.px, lire, rafraichir
        px = app.px
        self.atelier = self.connu = self.silhouette = None  # `connu` : (PC, jeux) de la dernière lecture
        self.vue, self.montree, self.en_cours, self.prix_demandes = "", False, False, False
        self.reponses, self.prix = queue.Queue(), queue.Queue()
        self.champ = Champ(self, px)
        self.champ.pack(fill="x")
        self.total = Total(self, px, self.agir)
        self.total.pack(side="bottom", fill="x", padx=px(28), pady=(px(10), px(12)))
        self.corps = tk.Frame(self, bg=FOND)
        self.corps.pack(fill="both", expand=True, padx=(px(28), px(18)))
        self.corps.pack_propagate(False)
        gauche = tk.Frame(self.corps, bg=FOND)
        gauche.pack(side="left", fill="y", padx=(0, px(24)))
        self.plan = Plan(gauche, px, lambda cle: self.agir(("vue", cle)))
        self.plan.pack()
        self.legende = app.texte(gauche, "", 9, couleur="doux")
        self.legende.pack(pady=(px(7), 0))
        self.zone = Volet(self.corps, px, self.agir)
        self.zone.pack(side="left", fill="both", expand=True)
        self.corps.bind("<Configure>", self._mesurer)

    def _mesurer(self, e):
        """Le plan prend la place qu'il a, jusqu'à sa taille voulue."""
        self.plan.mesurer(max(self.px(100) * MOINDRE, min(self.px(100) * ECHELLE, 100 * (e.height - self.px(26)) / HAUT, 100 * e.width * PART / LARGE)) / 100)

    # -------- ouverture

    def montrer(self):
        self.montree = True
        if self.connu:  # tout de suite, avec le PC de la dernière fois ; il est relu pendant ce temps
            try:
                self._ouvrir(pieces.charger(self.app.dossier), *self.connu)
            except pieces.Invalide:
                pass
        if not self.en_cours:
            self.en_cours = True
            threading.Thread(target=self._travailler, daemon=True).start()
            self.after(GUETTER_MS, self._guetter)
            self.after(LONG_MS, self._patienter)

    def liberer(self):
        """L'écran ne se voit plus : rend le catalogue et les images. Le choix en cours est déjà enregistré."""
        self.montree = False
        if self.atelier:
            self.vue, self.atelier = self.atelier.vue, None
            self.zone.vider()
            self.plan.liberer()

    def _travailler(self):
        try:
            self.reponses.put(self.lire(self.app.dossier))
        except Exception as erreur:  # affichée : sans ça, l'écran attendrait pour toujours
            self.reponses.put(erreur)

    def _patienter(self):
        if self.en_cours and self.montree and not self.atelier and not self.silhouette:
            self.champ.dire("Je regarde ton PC…", "Je lis ses pièces et tes dernières parties.", "doux")
            self.silhouette = Attente(self.corps, self.px)
            self.silhouette.place(relwidth=1, relheight=1)

    def _guetter(self):
        try:
            r = self.reponses.get_nowait()
        except queue.Empty:
            self.after(GUETTER_MS, self._guetter)
            return
        self.en_cours = False
        if self.silhouette:
            self.silhouette.destroy()
            self.silhouette = None
        if isinstance(r, Exception):
            if not self.atelier:
                self.champ.dire("Vigie n'a pas pu lire ton PC", f"{type(r).__name__} : {r}", "alerte")
            return
        catalogue, *neuf = r
        if self.montree and (neuf != self.connu or not self.atelier or self.atelier.calcul.catalogue.edition != catalogue.edition):
            self._ouvrir(catalogue, *neuf)
        self.connu = neuf
        if not self.prix_demandes:
            self.prix_demandes = True
            self.after(RAFRAICHIR_S * 1000, lambda: setattr(self, "prix_demandes", False))
            threading.Thread(target=lambda: self.prix.put(self.rafraichir()), daemon=True).start()
            self.after(PRIX_MS, self._guetter_les_prix)

    def _guetter_les_prix(self):
        if self.prix.empty():
            self.after(PRIX_MS, self._guetter_les_prix)
        elif self.prix.get() and self.montree and not self.en_cours:  # plus récents que ceux qui sont à l'écran
            self.montrer()

    # -------- ce qui se voit

    def _ouvrir(self, catalogue, pc, jeux):
        self.atelier = Atelier(catalogue, pc, jeux, atelier.lire(self.app.dossier), self.app.dossier, self.atelier.vue if self.atelier else self.vue)
        self._rendre()

    def _rendre(self):
        a = self.atelier
        au_clavier = self._dans_le_volet()
        self.champ.dire(*a.entete())
        self.plan.montrer(a.zones(), a.places(), a.vue)
        self.legende.configure(text="Plus c'est rempli, plus c'est utilisé.")
        v, n = a.volet(), len(a.idees)
        self.zone.montrer(a.vue, [Tete(v.titre, v.note, (f"Les {n} idées" if n > 1 else "Retour") if v.retour else ""), *v.blocs])
        self.total.montrer(*a.bilan(), a.configs(), a.enregistree(), bool(a.choix))
        if au_clavier and not self._dans_le_volet():  # le lien qu'on vient de suivre n'existe plus
            self.plan.focus_set()

    def _dans_le_volet(self):
        try:
            return str(self.focus_get() or "").startswith(str(self.zone))
        except KeyError:  # une fenêtre de Windows a le clavier
            return False

    def agir(self, action):
        if not self.atelier:
            return
        if adresse := self.atelier.agir(action):
            try:
                os.startfile(adresse)
            except OSError:
                self.total.phrase.configure(text="Impossible d'ouvrir ton navigateur.")
            return
        self._rendre()
