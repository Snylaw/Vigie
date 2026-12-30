"""Écran Paramètres : l'apparence, les animations, les sons, ce que Vigie fait avec Windows, et sa version.

Chaque choix se montre : le soleil se lève, les balles font la course, le son fait danser ses barres. Rien ne tourne ensuite : tout s'arrête une fois montré.
"""

import ctypes
import math
import subprocess
import threading
import tkinter as tk
import webbrowser

import bruits
import demarrage
import jeu
import maj
import moniteurs
import mouvement
from dessin import COULEURS, FOND, THEMES, Bouton, Champ, Interrupteur, LeLien, Panneau, police, theme_de_windows
from lisse import Planche, en_image
from mascotte import Mascotte
from moteur import ouvrir_dossier
from mouvement import LENT, NORMAL, VITE, animer
from mouvement import entre as melange
from plan_ecrans import PlanEcrans, identifier

COURSE_S = 2.6  # l'aller et retour des balles
CIELS = {"clair": "#cfe6fb", "sombre": "#0d1323"}
SOLEIL, LUNE, ETOILE = "#ffb92e", "#f4efd8", "#c9d6ff"
ETOILES = (0.1, 0.16), (0.24, 0.3), (0.38, 0.12), (0.52, 0.26), (0.64, 0.1), (0.95, 0.34)  # où, dans le ciel
BARRES = 0.4, 0.75, 1.0, 0.6, 0.85, 0.45  # hauteurs, au repos
PLACE = 56, 40  # d'un petit dessin, au début d'une ligne
VEILLE_MS = 500  # entre deux regards sur les écrans branchés et la souris, Paramètres ouvert
CRANS, CRAN_MS = 8, 110  # pour écouter le son du cercle : autant de traits, comme si la souris passait dessus
DETAILS = {  # sous chaque réglage ; deux phrases : ce qui se passe activé, puis désactivé
    "son_fini": "Un petit accord, pour venir voir le résultat.",
    "son_cran": "Un petit clic à chaque trait, sur l'écran Connexion.",
    "volume": "Il ne change pas le son de tes jeux ni celui de Windows.",
    "demarrage": ("Elle surveille ta connexion dès le début, sans ouvrir sa fenêtre.", "Elle ne surveille rien tant que tu ne l'ouvres pas toi-même."),
    "croix": ("La croix ferme sa fenêtre, mais Vigie surveille encore. Tu la retrouves près de l'horloge.", "La croix arrête Vigie complètement. Elle ne surveille plus ta connexion."),
    "messages": ("Par exemple, quand Vigie vient de se mettre à jour.", "Vigie ne te prévient plus que pour l'important, comme un disque qui s'abîme."),
    "pilote_alerte": ("Quand NVIDIA en sort un, une fois par version.", "Vigie ne le signale plus : il reste visible dans Pilotes."),
}


# ---------------------------------------------------------------- les dessins des cartes


def _paysage(plan, px, nom, x, y, l, h, vie):
    """Une petite Vigie dans ce thème, sous son ciel. `vie`, de 0 à 1 : le soleil ou la lune se lève."""
    t = THEMES[nom]
    plan.rectangle(x, y, l, h, px(8), CIELS[nom])
    ax, ay, r = x + 0.82 * l, y + melange(px(46), px(20), vie), px(10)
    if nom == "clair":
        plan.traits([(ax + d * math.cos(a), ay + d * math.sin(a), ax + f * math.cos(a), ay + f * math.sin(a), SOLEIL, vie) for k in range(8) for a in (math.tau * k / 8 + 0.8 * vie,) for d, f in ((r + px(3), r + px(3) + px(4) * vie),)], px(2))
        plan.disque(ax, ay, r, SOLEIL)
    else:
        for k, (ex, ey) in enumerate(ETOILES):  # elles s'allument une à une
            eclat = min(1.0, max(0.0, 2 * vie - k / len(ETOILES)))
            if eclat:
                plan.disque(x + ex * l, y + ey * h, px(1.4) * eclat, melange(CIELS[nom], ETOILE, eclat))
        plan.disque(ax, ay, r, LUNE)
        plan.disque(ax + 0.5 * r, ay - 0.35 * r, 0.85 * r, CIELS[nom])
    fx, fy, fl, fh = x + px(16), y + px(34), l - px(32), h - px(44)
    menu, bord = 0.24 * fl, px(5)
    plan.rectangle(fx, fy, fl, fh, px(6), t["menu"])
    plan.rectangle(fx + menu, fy + bord, fl - menu - bord, fh - 2 * bord, px(4), t["fond"])
    for k in range(3):
        plan.rectangle(fx + bord, fy + px(9) + k * px(9), menu - 2 * bord, px(4), px(2), t["trait"] if k else t["accent"])
    dedans, large = fx + menu + bord, fl - menu - 3 * bord
    plan.rectangle(dedans, fy + 2 * bord, 0.45 * large, px(5), px(2), t["texte"])
    for k in range(2):
        plan.rectangle(dedans + k * large / 2, fy + px(22), large / 2 - px(4) * (1 - k), fh - px(22) - 2 * bord, px(3), t["survol"])
    plan.contour(fx, fy, fl, fh, px(6), t["bord"])


def paysage(nom):
    def dessiner(plan, px, x, y, l, h, carte):
        _paysage(plan, px, nom, x, y, l, h, carte.vie)

    return dessiner


def les_deux(plan, px, x, y, l, h, carte):
    """Le jour et la nuit se partagent la carte ; la limite penche et avance quand la carte s'anime."""
    jour = Planche(plan.largeur, plan.hauteur, carte.fond_de_scene)
    _paysage(jour, px, "clair", x, y, l, h, carte.vie)
    _paysage(plan, px, "sombre", x, y, l, h, carte.vie)
    haut, bas = (x + l * p for p in (melange(0.5, 0.62, carte.vie), melange(0.5, 0.38, carte.vie)))
    de, vers = ctypes.addressof(jour.octets) + jour.entete, ctypes.addressof(plan.octets) + plan.entete
    for rang in range(y, y + h):  # à gauche de la limite, le jour
        debut = 3 * plan.largeur * rang
        ctypes.memmove(vers + debut, de + debut, 3 * round(melange(haut, bas, (rang - y) / h)))
    plan.traits([(haut, y, bas, y + h, COULEURS["accent"], 1)], px(2))


def piste(images):
    """Une balle qui va et vient, avec la trace de ses dernières images : plus il y en a, plus elles se touchent. `images` : par seconde, None pour celles de l'écran, 0 sans animation."""

    def dessiner(plan, px, x, y, l, h, carte):
        c, r = COULEURS, px(8)
        plan.rectangle(x, y, l, h, px(8), melange(carte.fond_de_scene, c["texte"], 0.05))
        debut, long, milieu = x + px(22), l - px(44), y + h / 2
        plan.traits([(debut, milieu, debut + long, milieu, melange(carte.fond_de_scene, c["texte"], 0.16), 1)], px(2))
        hz = carte.hz if images is None else images
        t = carte.temps if carte.temps < 1 else 1.0
        if hz:
            t = math.floor(t * COURSE_S * hz) / (COURSE_S * hz) if t < 1 else t
            chemin = 2 * long * mouvement.regulier(t)
            pas = px(900) / hz
            for k in range(int(px(96) / pas), 0, -1):
                force = 0.55 * (1 - k * pas / px(96))
                plan.disque(debut + _aller_retour(chemin - k * pas, long), milieu, r, melange(melange(carte.fond_de_scene, c["texte"], 0.05), c["accent"], force))
        else:  # d'un bout à l'autre, d'un coup
            chemin = long if 0.25 < t < 0.75 else 0
            plan.cercle(debut + (0 if chemin == 0 else long), milieu, r - px(1), melange(carte.fond_de_scene, c["texte"], 0.3), px(1.5))
        plan.disque(debut + _aller_retour(chemin, long), milieu, r, c["accent"])

    return dessiner


def _aller_retour(chemin, long):
    """Où est, entre 0 et `long`, une balle partie du bout droit et qui a fait ce `chemin`."""
    chemin = abs(chemin) % (2 * long)
    return abs(long - chemin)


def _deux_ecrans(plan, px, x, y, l, h):
    """Deux petits écrans côte à côte. Renvoie leurs deux places."""
    c, large, haut = COULEURS, px(44), px(30)
    places = [(x + l / 2 - large - px(4), y + (h - haut) / 2), (x + l / 2 + px(4), y + (h - haut) / 2)]
    plan.rectangle(x, y, l, h, px(8), melange(c["carte"], c["texte"], 0.05))
    for a, b in places:
        plan.rectangle(a, b, large, haut, px(5), melange(c["carte"], c["texte"], 0.28))
        plan.rectangle(a + px(2), b + px(2), large - px(4), haut - px(4), px(4), melange(c["carte"], c["texte"], 0.07))
    return places


def _petite(plan, px, cx, cy, force=1.0):
    c = COULEURS
    l, h = px(26), px(18)
    plan.rectangle(cx - l / 2, cy - h / 2, l, h, px(3), melange(c["carte"], c["accent"], force))
    plan.rectangle(cx - l / 2 + px(7), cy - h / 2 + px(3), l - px(10), h - px(6), px(2), c["carte"])


def toujours_le_meme(plan, px, x, y, l, h, carte):
    """La fenêtre tombe sur le même écran, et une épingle la tient."""
    _, (a, b) = _deux_ecrans(plan, px, x, y, l, h)
    tombe = 1 - carte.vie if carte.vie < 1 else 0
    cx, cy = a + px(26), b + px(19) - px(12) * math.sin(math.pi * carte.vie) * (1 if tombe else 0)
    _petite(plan, px, cx, cy)
    plan.disque(cx + px(11), cy - px(10), px(4), COULEURS["texte"])


def avec_la_souris(plan, px, x, y, l, h, carte):
    """La souris passe d'un écran à l'autre, et la fenêtre la suit."""
    (a, b), (d, e) = _deux_ecrans(plan, px, x, y, l, h)
    t = mouvement.regulier(carte.vie)
    cx, cy = melange(a, d, t) + px(26), b + px(17)
    _petite(plan, px, cx, cy)
    sx, sy, s = cx + px(6), cy + px(2), px(1.4)
    plan.courbe([(sx, sy), (sx, sy + 10 * s), (sx + 3 * s, sy + 7 * s), (sx + 7 * s, sy + 7 * s), (sx, sy)], COULEURS["texte"], px(2), COULEURS["carte"], sy + 7 * s)


def comme_laissee(plan, px, x, y, l, h, carte):
    """La fenêtre part, puis revient se poser dans sa trace."""
    (a, b), _ = _deux_ecrans(plan, px, x, y, l, h)
    cx, cy = a + px(20), b + px(19)
    plan.contour(cx - px(13), cy - px(9), px(26), px(18), px(3), COULEURS["accent"], px(1.2), px(4))
    loin = math.sin(math.pi * carte.vie)
    _petite(plan, px, cx + px(44) * loin, cy - px(8) * loin)


class Carte(tk.Canvas):
    """Un choix parmi d'autres : son dessin, son nom, un détail. Se clique ; au clavier : Espace, et les flèches pour aller aux autres."""

    MARGE, TEXTES = 8, 54

    def __init__(self, parent, px, haut, dessin, titre, action):
        super().__init__(parent, width=1, height=px(haut + self.TEXTES + self.MARGE), bg=parent["bg"], highlightthickness=0, cursor="hand2", takefocus=True)
        self.px, self.haut, self.dessin, self.choisie = px, haut, dessin, False
        self.force = self.lueur = self.vie = 0.0  # choisie ; sous la souris ; où en est son dessin
        self.temps, self.hz, self.photos, self.vu = 1.0, 60, {}, None
        for nom in ("fond", "scene"):
            self.create_image(0, 0, anchor="nw", tags=nom)
        y = px(self.MARGE + haut)
        self.create_text(px(16), y + px(19), text=titre, font=police(11, True), anchor="w", tags="titre")
        self.create_text(px(16), y + px(38), font=police(9), anchor="w", tags="detail")
        self.bind("<Configure>", lambda _: self.repeindre())
        for evenement, dessus in (("<Enter>", True), ("<Leave>", False)):
            self.bind(evenement, lambda _, dessus=dessus: self._survoler(dessus))
        for evenement in ("<Button-1>", "<space>", "<Return>"):
            self.bind(evenement, lambda _: action())
        for touche, suivant in (("<Left>", self.tk_focusPrev), ("<Right>", self.tk_focusNext)):
            self.bind(touche, lambda _, suivant=suivant: suivant().focus_set())
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self.after_idle(self.repeindre))

    @property
    def fond_de_scene(self):
        c = COULEURS
        return melange(melange(c["carte"], c["survol"], 0.7 * self.lueur), c["accent"], 0.1 * self.force)

    def dire(self, detail):
        self.itemconfigure("detail", text=detail)

    def choisir(self, oui):
        self.choisie = oui
        animer(self, "force", float(oui), self.repeindre, NORMAL)
        self._vivre(oui or self.lueur > 0.5)

    def _survoler(self, dessus):
        animer(self, "lueur", float(dessus), self.repeindre, VITE)
        self._vivre(dessus or self.choisie)

    def _vivre(self, oui):
        animer(self, "vie", float(oui), self._mettre_en_scene, 0.6)

    def repeindre(self):
        l, h, px, c = self.winfo_width() // 4 * 4, self.winfo_height(), self.px, COULEURS  # un multiple de 4 : une Planche plus large perdrait son bord droit
        if l < px(80):
            return
        plan = Planche(l, h, self["bg"])
        creux, trait = px(2) * (1 - self.lueur), px(1) + px(1) * self.force
        bord = c["texte"] if self.focus_get() is self else melange(melange(c["trait"], c["bord"], self.lueur), c["accent"], self.force)
        plan.rectangle(creux, creux, l - 2 * creux, h - 2 * creux, px(14), bord)
        plan.rectangle(creux + trait, creux + trait, l - 2 * (creux + trait), h - 2 * (creux + trait), px(14) - trait, self.fond_de_scene)
        if self.force:  # une coche, dans un rond qui grossit
            x, y, r = l - px(26), px(self.MARGE + self.haut + 28), px(10) * self.force
            plan.disque(x, y, r, c["accent"])
            plan.courbe([(x - 0.42 * r, y + 0.02 * r), (x - 0.1 * r, y + 0.34 * r), (x + 0.44 * r, y - 0.32 * r)], c["sur_accent"], max(0.5, 0.19 * r))
        self._poser("fond", plan)
        self.itemconfigure("titre", fill=c["texte"])
        self.itemconfigure("detail", fill=c["doux"])
        self._mettre_en_scene()

    def _mettre_en_scene(self):
        """Le dessin seul : c'est lui qui bouge le plus."""
        px = self.px
        l = (self.winfo_width() - 2 * px(self.MARGE)) // 4 * 4
        if l < px(60):
            return
        plan = Planche(l, px(self.haut), self.fond_de_scene)
        self.dessin(plan, px, 0, 0, l, px(self.haut), self)
        self._poser("scene", plan)
        self.coords("scene", (self.winfo_width() - l) // 2, px(self.MARGE))

    def liberer(self):
        self.itemconfigure("fond", image="")
        self.itemconfigure("scene", image="")
        self.photos = {}

    def _poser(self, nom, plan):
        self.photos[nom] = plan.vers(self.photos.get(nom))
        self.itemconfigure(nom, image=self.photos[nom])


class Choix(Carte):
    """La même, couchée : le dessin à gauche, le nom et le détail à côté. Pour une colonne étroite."""

    HAUT, DESSIN = 56, 104

    def __init__(self, parent, px, dessin, titre, action):
        super().__init__(parent, px, 0, dessin, titre, action)
        self.configure(height=px(self.HAUT))
        x = px(self.DESSIN + 16)
        self.coords("titre", x, px(19))
        self.coords("detail", x, px(38))

    def repeindre(self):
        l, h, px, c = self.winfo_width() // 4 * 4, self.winfo_height(), self.px, COULEURS
        if l < px(180):
            return
        plan = Planche(l, h, self["bg"])
        trait = px(1) + px(1) * self.force
        bord = c["texte"] if self.focus_get() is self else melange(melange(c["trait"], c["bord"], self.lueur), c["accent"], self.force)
        plan.rectangle(0, 0, l, h, px(12), bord)
        plan.rectangle(trait, trait, l - 2 * trait, h - 2 * trait, px(12) - trait, self.fond_de_scene)
        if self.force:
            x, y, r = l - px(18), h / 2, px(8) * self.force
            plan.disque(x, y, r, c["accent"])
            plan.courbe([(x - 0.42 * r, y + 0.02 * r), (x - 0.1 * r, y + 0.34 * r), (x + 0.44 * r, y - 0.32 * r)], c["sur_accent"], max(0.5, 0.19 * r))
        self._poser("fond", plan)
        self.itemconfigure("titre", fill=c["texte"])
        self.itemconfigure("detail", fill=c["doux"])
        self._mettre_en_scene()

    def _mettre_en_scene(self):
        px = self.px
        l, h = px(self.DESSIN) // 4 * 4, px(self.HAUT - 12)
        plan = Planche(l, h, self.fond_de_scene)
        self.dessin(plan, px, 0, 0, l, h, self)
        self._poser("scene", plan)
        self.coords("scene", px(6), px(6))


# ---------------------------------------------------------------- les petits dessins des lignes


class Vignette(tk.Label):
    """Ce que fait un réglage, en tout petit. `part` : de coupé (0) à en marche (1) ; `vie` : de 0 à 1 pendant qu'il se montre, 1 au repos."""

    def __init__(self, parent, px, dessin, part=1.0):
        super().__init__(parent, bg=parent["bg"], bd=0, padx=0, pady=0)
        self.px, self.dessin, self.part, self.vie, self.photo = px, dessin, float(part), 1.0, None
        self.repeindre()

    def montrer(self, oui):
        animer(self, "part", float(oui), self.repeindre, LENT)

    def jouer(self, duree=1.1):
        mouvement.arreter(self, "vie")
        self.vie = 0.0
        animer(self, "vie", 1.0, self.repeindre, duree, allure=lambda t: t)

    def repeindre(self):
        l, h = (self.px(x) for x in PLACE)
        plan = Planche(l, h, self["bg"])
        teinte = melange(melange(self["bg"], COULEURS["texte"], 0.3), COULEURS["accent"], self.part)
        self.dessin(plan, self.px, plan.largeur, h, teinte, self.part, self.vie, self["bg"])
        self.photo = plan.vers(self.photo)
        self.configure(image=self.photo)

    def liberer(self):
        self.configure(image="")
        self.photo = None


def ondes(plan, px, l, h, teinte, part, vie, fond):
    """Des barres qui dansent avec le son ; coupées, elles s'aplatissent."""
    pas, large = l / len(BARRES), px(4)
    for k, haut in enumerate(BARRES):
        danse = 1 + 0.9 * (1 - vie) * math.sin(26 * vie + 1.7 * k)
        demi = max(large / 2, min(h / 2 - 1, haut * part * danse * h * 0.36))
        plan.rectangle(pas * (k + 0.5) - large / 2, h / 2 - demi, large, 2 * demi, large / 2, teinte)


def cadran(plan, px, l, h, teinte, part, vie, fond):
    """Le cercle de l'écran Connexion : un trait s'allonge après l'autre."""
    n, r = 20, h / 2 - px(3)
    traits = []
    for k in range(n):
        ecart = min(1.0, abs((k / n - 1.15 * vie) * n) / 3) if vie < 1 else 1.0
        a, long = math.tau * k / n - math.pi / 2, px(5) + px(5) * (1 - ecart) * part
        traits.append((l / 2 + r * math.cos(a), h / 2 + r * math.sin(a), l / 2 + (r - long) * math.cos(a), h / 2 + (r - long) * math.sin(a), teinte, 1))
    plan.traits(traits, px(2))


def _bureau(plan, px, l, h, fond):
    """Un écran d'ordinateur, avec sa barre des tâches. Renvoie (x, y, large, haut) de ce qu'il montre."""
    c, x, y = COULEURS, px(4), px(3)
    large, haut = l - 2 * x, h - 2 * y
    plan.rectangle(x, y, large, haut, px(5), melange(fond, c["texte"], 0.28))
    e = px(1.5)
    plan.rectangle(x + e, y + e, large - 2 * e, haut - 2 * e, px(4), melange(fond, c["texte"], 0.06))
    plan.rectangle(x + e, y + haut - e - px(6), large - 2 * e, px(6), px(2), melange(fond, c["texte"], 0.18))
    return x + e, y + e, large - 2 * e, haut - 2 * e


def au_demarrage(plan, px, l, h, teinte, part, vie, fond):
    """Vigie sort de la barre des tâches, dépasse un peu, et se pose."""
    x, y, large, haut = _bureau(plan, px, l, h, fond)
    monte = part * (1 + 0.45 * math.sin(math.pi * min(1.0, 2 * vie)) * (1 - vie))
    cote = px(13) * max(0.35, part)
    cy = melange(y + haut - px(3), y + (haut - px(6)) / 2, min(1.25, monte))
    plan.rectangle(x + large / 2 - cote / 2, cy - cote / 2, cote, cote, cote * 0.28, teinte)
    if part > 0.5:  # son V
        r = cote * 0.24
        plan.courbe([(x + large / 2 - r, cy - r * 0.8), (x + large / 2, cy + r * 0.9), (x + large / 2 + r, cy - r * 0.8)], COULEURS["sur_accent"], px(2))


def pres_de_l_horloge(plan, px, l, h, teinte, part, vie, fond):
    """La fenêtre rétrécit jusqu'à un point près de l'horloge ; sinon elle reste, avec sa croix."""
    x, y, large, haut = _bureau(plan, px, l, h, fond)
    t = part * mouvement.regulier(vie)
    fl, fh = melange(large * 0.66, px(4), t), melange((haut - px(6)) * 0.7, px(4), t)
    cx, cy = melange(x + large / 2, x + large - px(7), t), melange(y + (haut - px(6)) / 2, y + haut - px(3), t)
    plan.rectangle(cx - fl / 2, cy - fh / 2, fl, fh, min(fl, fh) * 0.25, teinte)
    if t < 0.4:
        r, dx, dy = px(2), cx + fl / 2 - px(5), cy - fh / 2 + px(5)
        encre = melange(fond, COULEURS["texte"], 0.9)
        plan.traits([(dx - r, dy - r, dx + r, dy + r, encre, 1 - 2.5 * t), (dx - r, dy + r, dx + r, dy - r, encre, 1 - 2.5 * t)], px(1.2))


def bulle(plan, px, l, h, teinte, part, vie, fond):
    """Un message glisse dans le coin de l'écran."""
    x, y, large, haut = _bureau(plan, px, l, h, fond)
    arrive = part * mouvement.adoucir(min(1.0, 1.6 * vie))
    if arrive > 0.05:
        bl, bh = large * 0.5 * arrive, px(10)
        plan.rectangle(x + large - px(3) - bl, y + haut - px(9) - bh, bl, bh, min(px(3), bl / 2), melange(fond, teinte, arrive))


def haut_parleur(plan, px, l, h, teinte, part, vie, fond):
    """`part` : le volume, de 0 à 1. Les ondes s'ajoutent une à une."""
    x, y = l / 2 - px(15), h / 2
    couleur = COULEURS["accent"]
    plan.courbe([(x, y - px(4)), (x + px(5), y - px(4)), (x + px(12), y - px(10)), (x + px(12), y + px(10)), (x + px(5), y + px(4)), (x, y + px(4)), (x, y - px(4))], couleur, px(2.4), couleur, y)
    for k in range(3):
        force = min(1.0, max(0.0, 3 * part - k + 0.15))
        r = px(6) + k * px(5)
        arc = [(x + px(14) + r * math.cos(a), y + r * math.sin(a)) for a in (0.85 * (i / 8 - 1) for i in range(17))]
        plan.courbe(arc, melange(melange(fond, COULEURS["texte"], 0.18), couleur, force), px(2.2))


class Volume(tk.Canvas):
    """Des barres de plus en plus hautes : un clic, un glissement ou les flèches. Un point marque celle de départ."""

    LARGE, ECART, HAUT, POINT = 9, 5, 34, 8

    def __init__(self, parent, px, niveau, action):
        self.n = bruits.VOLUME_MAX
        super().__init__(parent, width=px(self.LARGE + self.ECART) * self.n, height=px(self.HAUT + self.POINT), bg=parent["bg"], highlightthickness=1, highlightbackground=parent["bg"], highlightcolor=COULEURS["accent"], cursor="hand2", takefocus=True)
        self.px, self.niveau, self.plein, self.action, self.photo = px, niveau, float(niveau), action, None
        self.create_image(1, 1, anchor="nw", tags="barres")
        for evenement in ("<Button-1>", "<B1-Motion>"):
            self.bind(evenement, lambda e: self.choisir(1 + int(e.x / px(self.LARGE + self.ECART))))
        for touche, pas in (("<Left>", -1), ("<Down>", -1), ("<Right>", 1), ("<Up>", 1)):
            self.bind(touche, lambda _, pas=pas: self.choisir(self.niveau + pas))
        self.repeindre()

    def choisir(self, niveau):
        niveau = max(1, min(self.n, niveau))
        if niveau != self.niveau:
            self.niveau = niveau
            animer(self, "plein", float(niveau), self.repeindre, VITE)
            self.action(niveau)

    def repeindre(self):
        px, c, fond = self.px, COULEURS, self["bg"]
        pas, large, h = px(self.LARGE + self.ECART), px(self.LARGE), px(self.HAUT)
        plan = Planche(pas * self.n, h + px(self.POINT), fond)
        for k in range(self.n):
            force = min(1.0, max(0.0, self.plein - k))
            haut = melange(px(8), h, k / (self.n - 1))
            plan.rectangle(k * pas, h - haut, large, haut, px(3), melange(melange(fond, c["texte"], 0.16), c["accent"], force))
        plan.disque((bruits.VOLUME_DEPART - 1) * pas + large / 2, h + px(5), px(2), c["doux"])
        self.photo = plan.vers(self.photo)
        self.itemconfigure("barres", image=self.photo)

    def liberer(self):
        self.itemconfigure("barres", image="")
        self.photo = None


# ---------------------------------------------------------------- l'écran


class PageParametres(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=FOND)
        self.app, self.px = app, app.px
        px, choix = app.px, app.reglages()
        self.champ = Champ(self, px)
        self.champ.dire("Paramètres", "", "doux")
        self.champ.detail.pack_forget()
        self.champ.pack(fill="x")
        self.zone = app.defilant(self)
        self.zone.pack(fill="both", expand=True, padx=px(28), pady=(0, px(16)))
        self.vignettes, self.lignes, self.occupe, self.vide = [], {}, False, False  # `occupe` : Windows range ou enlève le raccourci ; `vide` : ses images sont rendues

        self._titre("Couleurs", 0)
        self.themes = self._cartes(104, (("clair", paysage("clair"), "Clair"), ("sombre", paysage("sombre"), "Sombre"), ("auto", les_deux, "Comme Windows")), self._changer_theme)
        self.themes["clair"].dire("Toujours en clair")
        self.themes["sombre"].dire("Toujours en sombre")
        self._titre("Sur quel écran")
        rangee = tk.Frame(self.zone.contenu, bg=FOND)  # le dessin, et à côté les trois façons
        rangee.pack(fill="x")
        rangee.columnconfigure(0, weight=1)
        self.plan_ecrans = PlanEcrans(rangee, px, self._choisir_ecran)
        self.plan_ecrans.grid(row=0, column=0, sticky="ew")
        self.a_choisir = tk.Frame(rangee, bg=FOND)  # caché s'il n'y a qu'un écran
        self.a_choisir.grid(row=0, column=1, sticky="n", padx=(px(12), px(8)))
        self.modes = {}
        for cle, dessin, titre, detail in (("fixe", toujours_le_meme, "Toujours le même", "Vigie s'ouvre sur l'écran\nque tu cliques sur le plan"), (moniteurs.SOURIS, avec_la_souris, "Avec ta souris", "Vigie s'ouvre sur l'écran\noù est ta souris"), (moniteurs.DERNIER, comme_laissee, "Là où tu l'as laissée", "Vigie se rouvre à l'endroit\noù tu l'as fermée")):
            x = self.modes[cle] = Choix(self.a_choisir, px, dessin, titre, lambda cle=cle: self._changer_mode(cle))
            x.HAUT = 68  # deux lignes d'explication
            x.configure(width=px(320), height=px(x.HAUT))
            x.coords("titre", px(x.DESSIN + 16), px(17))
            x.coords("detail", px(x.DESSIN + 16), px(45))
            x.pack(fill="x", pady=(0, px(6)))
            x.dire(detail)
        dessous = tk.Frame(self.zone.contenu, bg=FOND)
        dessous.pack(fill="x", pady=(px(2), 0))
        self.identifier = Bouton(dessous, px, "Identifier les écrans", lambda: identifier(self._root(), px, moniteurs.liste()), hauteur=30)
        self.identifier.pack(side="right", padx=(px(12), px(8)))
        self.dire_ecran = app.texte(dessous, "", 10, couleur="doux")
        self.dire_ecran.pack(side="left", fill="x", expand=True)
        self.zone.suivre(self.dire_ecran, px(200))
        self.veille = self.mode_montre = self.ecrit = None

        self._titre("Animations")
        self.images = self._cartes(56, (("", piste(None), "Le plus fluide"), ("60", piste(60), "Économe"), ("aucune", piste(0), "Aucune")), self._changer_images)
        self.images["60"].dire("60 images par seconde : ton PC travaille moins")
        self.images["aucune"].dire("Rien ne bouge, tout change d'un coup")
        for cle, carte in self.images.items():
            carte.bind("<Enter>", lambda _: self.courir(), add=True)
        self.avis = app.texte(self.zone.contenu, "Windows est réglé sans animations : Vigie ne bouge pas non plus. Ça se change dans les paramètres de Windows : Accessibilité, puis Effets visuels.", 9, couleur="alerte")
        self.zone.suivre(self.avis, 0)

        self._titre("Sons de Vigie")
        sons = self._panneau()
        self._ligne(sons, "son_fini", ondes, "Quand une analyse est finie", "son_fini" not in choix, lambda oui: self._changer_son("son_fini", oui, bruits.fini), self._ecouter_fini)
        self._ligne(sons, "son_cran", cadran, "Quand ta souris passe sur le cercle", "son_cran" not in choix, lambda oui: self._changer_son("son_cran", oui, bruits.cran), self._ecouter_cran)
        self._ligne(sons, "volume", haut_parleur, "Volume", bruits.VOLUME / bruits.VOLUME_MAX, droite=self._volume)

        self._titre("Fonctionnement")
        windows = self._panneau()
        self._ligne(windows, "demarrage", au_demarrage, "Lancer Vigie quand le PC s'allume", demarrage.actif(), self._changer_demarrage)
        self._ligne(windows, "croix", pres_de_l_horloge, "Continuer à surveiller, fenêtre fermée", "croix" not in choix, lambda oui: self._changer("croix", oui, "quitter"))
        self._ligne(windows, "messages", bulle, "Petits messages en bas de l'écran", "messages" not in choix, lambda oui: self._changer("messages", oui))
        self._ligne(windows, "pilote_alerte", bulle, "Nouveau pilote graphique", "pilote_alerte" not in choix, lambda oui: self._changer("pilote_alerte", oui))

        self._titre("À propos")
        carte = self._panneau()
        rangee = tk.Frame(carte, bg=carte["bg"])
        rangee.pack(fill="x", padx=px(14), pady=px(6))
        self.mascotte = Mascotte(rangee, px, px(76))
        self.mascotte.pack(side="left", padx=(0, px(12)))
        corps = tk.Frame(rangee, bg=carte["bg"])
        corps.pack(side="left", fill="x", expand=True)
        app.grand(corps, f"Vigie {maj.VERSION}", 15).pack(fill="x")
        self.etat = app.texte(corps, "", 10, couleur="doux")
        self.etat.pack(fill="x", pady=(px(2), px(8)))
        liens = tk.Frame(corps, bg=carte["bg"])
        liens.pack(fill="x")
        for texte, action in (("Revoir la visite", app.visiter), ("Voir les nouveautés", lambda: webbrowser.open(maj.PAGE + "/releases")), ("Ouvrir le dossier de mes mesures", lambda: ouvrir_dossier(app.dossier))):
            LeLien(liens, px, texte, action).pack(side="left", padx=(0, px(18)))
        self.acces = LeLien(liens, px, "Accès administrateur", lambda: app.aller("acces"))  # pour le retirer, une fois donné
        self.chercher = app.bouton(rangee, "Chercher une mise à jour", app.chercher_maj)
        self.chercher.pack(side="right", padx=(px(12), px(4)))
        tk.Frame(self.zone.contenu, bg=FOND, height=px(12)).pack()

        self.themes[app.choix_theme].choisir(True)
        self.images.get(choix.get("images", ""), self.images[""]).choisir(True)
        self.dire_maj()
        self.droits_changes()

    # ---- construction

    def _titre(self, texte, avant=22):
        self.app.grand(self.zone.contenu, texte, 13).pack(fill="x", pady=(self.px(avant), self.px(8)))

    def _panneau(self):
        panneau = Panneau(self.zone.contenu, self.px)
        panneau.pack(fill="x")
        return panneau

    def _cartes(self, haut, choix, action, parent=None):
        px, rangee, cartes = self.px, tk.Frame(parent or self.zone.contenu, bg=FOND), {}
        rangee.pack(fill="x")
        for i, (cle, dessin, titre) in enumerate(choix):
            cartes[cle] = Carte(rangee, px, haut, dessin, titre, lambda cle=cle: action(cle))
            cartes[cle].grid(row=0, column=i, sticky="ew", padx=(px(4 * i), px(8 - 4 * i)))  # la même largeur pour les trois
            rangee.columnconfigure(i, weight=1, uniform="cartes")
        return cartes

    def _ligne(self, panneau, cle, dessin, titre, allume, action=None, ecouter=None, droite=None):
        """Un réglage : son dessin, son nom, et de quoi le changer à droite. Un clic sur la ligne vaut un clic sur l'interrupteur."""
        app, px, fond = self.app, self.px, panneau["bg"]
        bloc = tk.Frame(panneau, bg=fond)
        bloc.pack(fill="x", padx=px(16), pady=px(8))
        vignette = Vignette(bloc, px, dessin, allume)
        vignette.pack(side="left", padx=(0, px(14)))
        self.vignettes.append(vignette)

        def basculer(_=None):
            action(not piece.allume)

        piece = droite(bloc) if droite else Interrupteur(bloc, px, basculer, allume)
        piece.pack(side="right", padx=(px(16), 0))
        if ecouter:
            Bouton(bloc, px, "Écouter", ecouter, hauteur=30).pack(side="right")
        corps = tk.Frame(bloc, bg=fond)
        corps.pack(side="left", fill="x", expand=True)
        nom, texte = app.texte(corps, titre, 11, True), app.texte(corps, "", 10, couleur="doux")
        nom.pack(fill="x")
        texte.pack(fill="x")
        self.zone.suivre(texte, px(PLACE[0] + 14 + 32 + 16 + (250 if ecouter or droite else 160)))
        if action:
            for x in (bloc, vignette, corps, nom, texte):
                x.configure(cursor="hand2")
                x.bind("<Button-1>", basculer)
        self.lignes[cle] = vignette, piece, texte
        self._detailler(cle, allume)
        return piece

    def _volume(self, bloc):
        """Ses barres, et où il en est."""
        px, cote = self.px, tk.Frame(bloc, bg=bloc["bg"])
        self.niveau = self.app.texte(cote, "", 10, couleur="doux")
        self.niveau.pack(side="left", padx=(0, px(14)))
        self.volume = Volume(cote, px, bruits.VOLUME, self._changer_volume)
        self.volume.pack(side="left")
        self._dire_volume()
        return cote

    # ---- arrivée

    def montrer(self):
        hz = jeu.hz_autour(self.winfo_id())
        for carte in self.images.values():
            carte.hz = hz or 60
        self.images[""].dire(f"{hz} images par seconde, comme ton écran" if hz else "Autant d'images que ton écran en montre")
        self._montrer_avis()
        allume = demarrage.actif()  # l'écran Démarrage a pu le changer
        if not self.occupe and allume != self.lignes["demarrage"][1].allume:
            self._basculer("demarrage", allume)
        self.repeindre()
        if self.vide:
            self.vide = False
            for x in self._dessins:
                x.repeindre()
        self.courir()
        for i, vignette in enumerate(self.vignettes):
            self.after(120 * i, vignette.jouer)
        self.regarder_les_ecrans()
        self.plan_ecrans.arriver()
        self._veiller()

    def partir(self):
        mouvement.liberer(self, False)
        if self.veille:
            self.after_cancel(self.veille)
            self.veille = None

    # ---- les écrans

    def _veiller(self):
        """Un écran branché ou la souris qui change d'écran se voient, sans rien faire. S'arrête avec la page."""
        if self.veille:
            self.after_cancel(self.veille)
        self.veille = self.after(VEILLE_MS, self._veiller)
        if self.winfo_viewable() and not mouvement.EN_MAIN:  # redessiner pendant qu'on déplace la fenêtre la ferait saccader
            self.regarder_les_ecrans()

    def regarder_les_ecrans(self):
        choix = self.app.reglages()
        mode, ecrans = choix.get("fenetre", ""), moniteurs.liste()
        if mode == moniteurs.DERNIER:  # là où elle est en ce moment : c'est là qu'elle reviendra
            cible = self.app.ecran_actuel(ecrans) or moniteurs.principal(ecrans)
        else:
            cible = moniteurs.prevu(choix, ecrans, moniteurs.souris())
        self.plan_ecrans.montrer_ecrans(ecrans, cible, mode == moniteurs.SOURIS)
        carte = mode if mode in self.modes else "fixe"
        if carte != self.mode_montre:
            self.mode_montre = carte
            for nom, x in self.modes.items():
                x.choisir(nom == carte)
        seul = len(ecrans) < 2
        if seul:
            self.a_choisir.grid_remove()
            self.identifier.pack_forget()
        elif not self.a_choisir.winfo_manager():
            self.a_choisir.grid()
            self.identifier.pack(side="right", padx=(self.px(12), self.px(8)), before=self.dire_ecran)
        vu_avant = mode, cible, tuple(ecrans)
        if vu_avant == self.ecrit:  # rien n'a changé : ne pas redemander sa définition à Windows deux fois par seconde
            return
        self.ecrit = vu_avant
        rang = ecrans.index(cible) + 1
        ou = f"l'écran {rang} ({moniteurs.situation(cible, ecrans)})"
        if seul:
            texte = "Un seul écran est branché : Vigie s'y ouvre. Branches-en un autre, il apparaîtra ici."
        elif mode == moniteurs.SOURIS:
            texte = f"Vigie s'ouvre là où est ta souris : en ce moment, {ou}."
        elif mode == moniteurs.DERNIER:
            texte = f"Vigie revient à sa dernière place : pour l'instant, {ou}."
        elif mode and all(m.nom != mode for m in ecrans):
            texte = f"L'écran choisi n'est pas branché : Vigie s'ouvre sur {ou} en attendant."
        else:
            texte = f"Vigie s'ouvre sur {ou}."
        if not seul and (vu := jeu.mode_actuel(cible.nom)):
            texte += f" {vu[0]} × {vu[1]}, {vu[2]} Hz."
        if texte != self.dire_ecran["text"]:
            self.dire_ecran.configure(text=texte)

    def _choisir_ecran(self, nom):
        self.app.choisir_ecran(nom)
        self.regarder_les_ecrans()

    def _changer_mode(self, mode):
        if mode == "fixe":  # l'écran montré en ce moment
            ecrans = self.plan_ecrans.ecrans
            mode = ecrans[self.plan_ecrans.cible].nom if ecrans else ""
        self._choisir_ecran(mode)

    @property
    def _dessins(self):
        return *self.themes.values(), *self.images.values(), *self.modes.values(), *self.vignettes, self.plan_ecrans, self.volume, self.mascotte

    def liberer(self):
        """Fenêtre cachée : rend la mémoire des images. `montrer` les redessine."""
        self.partir()
        for x in self._dessins:
            x.liberer()
        self.vide = True

    def _montrer_avis(self):
        self.avis.pack_forget()
        if not mouvement.windows_en_veut():
            self.avis.pack(fill="x", pady=(self.px(8), 0), after=self.images[""].master)

    def repeindre(self):
        """Appelé aussi quand le thème change."""
        self.plan_ecrans.repeindre()
        self.themes["auto"].dire("Suit Windows : sombre en ce moment" if theme_de_windows() == "sombre" else "Suit Windows : clair en ce moment")

    def courir(self):
        """Les trois balles partent ensemble : la différence se voit, même si Vigie est réglée sur moins d'images."""
        cartes = list(self.images.values())
        if mouvement.en_route(cartes[0], "temps") or not mouvement.permis(self):
            return
        mouvement.liberer(self, True)
        for i, carte in enumerate(cartes):
            carte.temps = 0.0
            animer(carte, "temps", 1.0, carte._mettre_en_scene, COURSE_S, None if i else lambda: mouvement.liberer(self, False), lambda t: t)

    # ---- choix

    def _changer_theme(self, cle):
        for nom, carte in self.themes.items():
            carte.choisir(nom == cle)
        self.app.changer_theme(cle)

    def _changer_images(self, cle):
        self.app.regler("images", cle)
        for nom, carte in self.images.items():
            carte.choisir(nom == cle)
        self.courir()

    def _basculer(self, cle, oui):
        vignette, piece, _ = self.lignes[cle]
        piece.montrer(oui)
        vignette.montrer(oui)
        self._detailler(cle, oui)
        if oui:
            vignette.jouer()

    def _detailler(self, cle, oui):
        phrases = DETAILS[cle]
        self.lignes[cle][2].configure(text=phrases if isinstance(phrases, str) else phrases[not oui])

    def _changer(self, cle, oui, sinon="non"):
        self.app.regler(cle, "" if oui else sinon)
        self._basculer(cle, oui)

    def _changer_son(self, cle, oui, jouer):
        self._changer(cle, oui)
        jouer()  # il se tait s'il vient d'être coupé

    def _ecouter_fini(self):
        self.lignes["son_fini"][0].jouer()
        bruits.essayer("fini")

    def _ecouter_cran(self):
        self.lignes["son_cran"][0].jouer()
        for k in range(CRANS):
            self.after(CRAN_MS * k, bruits.essayer, "cran")

    def _changer_volume(self, niveau):
        self.app.regler("volume", "" if niveau == bruits.VOLUME_DEPART else str(niveau))
        self.lignes["volume"][0].montrer(niveau / bruits.VOLUME_MAX)
        self._dire_volume()
        bruits.essayer("cran")

    def _dire_volume(self):
        niveau = self.volume.niveau
        self.niveau.configure(text="Par défaut" if niveau == bruits.VOLUME_DEPART else f"{niveau} sur {bruits.VOLUME_MAX}")

    def _changer_demarrage(self, oui):
        """Windows met une seconde ou deux à ranger le raccourci : l'interrupteur répond tout de suite, et revient si ça rate."""
        if self.occupe:
            return
        self.occupe, self.resultat = True, None
        self._basculer("demarrage", oui)

        def changer():
            try:
                (demarrage.activer if oui else demarrage.desactiver)()
                self.resultat = True
            except (OSError, subprocess.SubprocessError):
                self.resultat = False

        threading.Thread(target=changer, daemon=True).start()
        self.after(100, self._suivre_demarrage)

    def _suivre_demarrage(self):
        if self.resultat is None:
            self.after(100, self._suivre_demarrage)
            return
        self.occupe = False
        if not self.resultat:
            self._basculer("demarrage", demarrage.actif())
            self.lignes["demarrage"][2].configure(text="Windows a refusé ce changement. Un antivirus l'a peut-être bloqué.")

    # ---- ce qui change ailleurs

    def droits_changes(self, _=None):
        """L'accès complet vient d'être gardé ou retiré. Tant qu'il ne l'est pas, rien à retirer."""
        self.acces.pack_forget()
        if self.app.droits.garde:
            self.acces.pack(side="left")

    def dire_maj(self):
        if not demarrage.INSTALLE:
            texte = "Lancée depuis ses fichiers : elle ne se met pas à jour toute seule."
        else:
            texte = {
                "cherche": "Vigie regarde s'il y a du nouveau…",
                "à jour": "Tu as la dernière version.",
                "ratée": "La recherche n'a pas marché. Vigie réessaiera toute seule.",
                "prête": "Une nouvelle version est prête : elle s'installe dès que ça ne te gêne pas.",
                "jeu": "Vigie cherchera après ta partie.",
            }.get(self.app.etat_maj, "Vigie se met à jour toute seule.")
        self.etat.configure(text=texte)
        self.chercher.activer(demarrage.INSTALLE and self.app.etat_maj != "cherche")
