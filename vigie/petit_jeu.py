"""Le jeu caché : un clic sur Vigie pendant une longue vérification, ses pixels se changent en vaisseau, et des bugs descendent.

Des carrés sur un Canvas, sans image ni fichier son. Il se met en pause dès qu'on ne le voit plus, et part avec le résultat.
"""

import math
import random
import tkinter as tk

import bruits
import mouvement
from dessin import COULEURS, icone, police
from mouvement import animer

PAS_MS = 25  # entre deux images du jeu
PAUSE_MS = 250  # entre deux coups d'œil quand on ne le voit pas
VIES = 3
CADENCE = 7  # images entre deux tirs : ils partent seuls
PATTES = 14  # images entre deux pas d'un bug
ENVOL_S = 0.8  # de Vigie au vaisseau

# Des dessins à nous, un carré par signe ; « o » est blanc.
VAISSEAU = (".....#.....", "....###....", "....#o#....", "#..#####..#", "###########", "###.###.###", "#....#....#")
LOGO = (".#######.", "#########", "#########", "###o#o###", "###o#o###", "#########", "#########", "#########", ".#######.")
# Les bugs : leur corps, puis leurs pattes, d'un pas à l'autre.
BUGS = (
    (("#.......#", ".#.....#.", "..#####..", ".##o#o##.", "..#####.."), (".#.....#.",), ("#.......#",)),
    (("...###...", ".#######.", "##o###o##", "#########"), ("..#...#..",), (".#.....#.",)),
)


def _cases(dessin):
    """[(colonne, ligne, blanche)], les colonnes et lignes comptées depuis le milieu."""
    return [(i - (len(rang) - 1) / 2, j - (len(dessin) - 1) / 2, x == "o") for j, rang in enumerate(dessin) for i, x in enumerate(rang) if x != "."]


def _paires():
    """Chaque carré du logo et celui du vaisseau où il va : le blanc au blanc, les autres en tournant dans le même sens."""
    paires = []
    for blanc in (False, True):
        de, vers = (sorted((c for c in _cases(d) if c[2] == blanc), key=lambda c: (math.atan2(c[1], c[0]), math.hypot(c[0], c[1]))) for d in (LOGO, VAISSEAU))
        paires += [(c, vers[i * len(vers) // len(de)], blanc) for i, c in enumerate(de)]
    return paires


class Jeu(tk.Canvas):
    """La souris déplace le vaisseau, qui tire tout seul."""

    def __init__(self, parent, px, large, haut, depart=None, quitter=None):
        """`depart` : (x, y, demi-côté) du logo de Vigie, d'où le vaisseau prend forme ; None : il est déjà prêt."""
        super().__init__(parent, bg=parent["bg"], width=large, height=haut, highlightthickness=0, cursor="hand2")
        self.px, self.large, self.haut = px, large, haut
        self.depart, self.vol = depart, 0.0 if depart else 1.0
        self.x, self.sol = large / 2, haut - px(20)  # le milieu du vaisseau
        self.tableau = self.create_text(0, 0, anchor="nw", font=police(10, True), fill=COULEURS["texte"])
        self.quitter = quitter
        self.croix = self.create_text(large - px(2), 0, anchor="ne", text="\ue8bb", font=icone(10), fill=COULEURS["doux"], state="normal" if quitter else "hidden")
        self.reste = self.create_text(large - px(28) if quitter else large, 0, anchor="ne", font=police(10, True), fill=COULEURS["panne"])
        self.flamme = self.create_rectangle(0, 0, 0, 0, fill=COULEURS["alerte"], outline="")
        self.carres = [(self.create_rectangle(0, 0, 0, 0, fill="white" if blanc else COULEURS["accent"], outline=""), de, vers) for de, vers, blanc in _paires()]
        self.mot = self.create_text(large / 2, haut / 2, font=police(12, True), fill=COULEURS["texte"], justify="center")
        self.minuteur = None
        self.bind("<Motion>", lambda e: (self.viser(e.x), self.itemconfigure(self.croix, fill=COULEURS["panne" if self._sur_la_croix(e) else "doux"])))
        self.bind("<Button-1>", self._cliquer)
        self._dessiner()
        if self.vol < 1:
            bruits.jeu("envol")
            animer(self, "vol", 1.0, self._dessiner, ENVOL_S, allure=lambda t: t)  # calé sur l'écran : aussi fluide que lui
        self.recommencer()

    def recommencer(self):
        self.delete("bug", "tir")
        self.bugs, self.images, self.nes = [], 0, 0
        self.score, self.vies, self.attente, self.recharge = 0, VIES, 0, 0
        self.itemconfigure(self.mot, text="")
        self._noter()
        self.pas()

    def _sur_la_croix(self, e):
        """Une zone un peu plus large que le signe : on la vise en jouant."""
        return bool(self.quitter) and e.x >= self.large - self.px(24) and e.y <= self.px(24)

    def _cliquer(self, e):
        if self._sur_la_croix(e):
            self.after_idle(self.quitter)  # pas pendant que le clic le traverse encore
        elif not self.vies:
            self.recommencer()

    def destroy(self):
        if self.minuteur:
            self.after_cancel(self.minuteur)
            self.minuteur = None
        mouvement.arreter(self, "vol")
        super().destroy()

    def viser(self, x):
        self.x = max(self.px(24), min(self.large - self.px(24), x))
        self._dessiner()

    def _dessiner(self):
        """Chaque carré à sa place ; pendant l'envol, entre le logo et le vaisseau, ceux du milieu partis les premiers."""
        px = self.px
        dx, dy, demi = self.depart or (self.x, self.sol, px(36))
        q, p = 2 * demi / len(LOGO), px(4)  # le côté d'un carré, dans le logo puis dans le vaisseau
        for item, (i, j, _), (k, m, _) in self.carres:
            u = max(0.0, min(1.0, (self.vol - 0.3 * min(1.0, math.hypot(i, j) / 5)) / 0.7))
            u = u * u * u * (u * (6 * u - 15) + 10)  # départ et arrivée sans à-coup
            cx, cy = dx + i * q, dy + j * q
            x, y = cx + (self.x + k * p - cx) * u, cy + (self.sol + m * p - cy) * u - math.sin(math.pi * u) * px(34)
            r = (q + (p - q) * u) / 2
            self.coords(item, x - r, y - r, x + r + 0.5, y + r + 0.5)

    def nait(self, x, y, genre=0):
        """Un bug : ses carrés, avec ses deux paires de pattes dont une seule se voit."""
        self.nes += 1
        nom, p = f"b{self.nes}", self.px(3)
        corps, *pattes = BUGS[genre]
        for groupe, dessin in enumerate((corps, *pattes)):
            for j, rang in enumerate(dessin):
                ligne = j if not groupe else len(corps) + j
                for i, case in enumerate(rang):
                    if case != ".":
                        gauche, haut = x + (i - len(rang) / 2) * p, y + ligne * p
                        couleur = "white" if case == "o" else COULEURS["ok" if genre else "alerte"]
                        self.create_rectangle(gauche, haut, gauche + p, haut + p, fill=couleur, outline="", tags=("bug", nom, f"{nom}-{groupe}"), state="hidden" if groupe == 2 else "normal")
        self.bugs.append(nom)

    def pas(self):
        """Une image : les tirs montent, les bugs descendent, et il en arrive de plus en plus vite."""
        if self.minuteur:
            self.after_cancel(self.minuteur)
            self.minuteur = None
        if not self.vies:
            return
        if self.winfo_ismapped() and not mouvement.visible(self):
            self.minuteur = self.after(PAUSE_MS, self.pas)
            return
        if self.vol >= 1:  # pendant l'envol, rien ne commence
            self._jouer()
        if self.vies:
            self.minuteur = self.after(PAS_MS, self.pas)

    def _jouer(self):
        px = self.px
        self.images += 1
        flamme = px(8) if self.images % 6 < 3 else px(5)
        self.coords(self.flamme, self.x - px(2), self.sol + px(14), self.x + px(2), self.sol + px(14) + flamme)
        self.recharge -= 1
        if self.recharge <= 0:
            self.recharge = CADENCE
            y = self.sol - px(16)
            self.create_rectangle(self.x - px(2), y - px(9), self.x + px(2), y, fill=COULEURS["accent"], outline="", tags="tir")
            bruits.jeu("tir")
        self.attente -= 1
        if self.attente <= 0:
            self.attente = max(9, 30 - self.score)
            self.nait(random.uniform(px(18), self.large - px(18)), px(20), random.randrange(len(BUGS)))
        for tir in self.find_withtag("tir"):
            self.move(tir, 0, -px(10))
            gauche, haut, droite, bas = self.coords(tir)
            touche = next((self.gettags(i)[1] for i in self.find_overlapping(gauche, haut, droite, bas + px(8)) if "bug" in self.gettags(i)), None)
            if touche:
                self.delete(tir, touche)
                self.bugs.remove(touche)
                self.score += 1
                self._noter()
                bruits.jeu("touche")
            elif haut < 0:
                self.delete(tir)
        # Plus la fenêtre est basse, plus ils descendent doucement : le temps de viser reste le même.
        chute = self.haut / 115 * (1 + self.score / 25)
        for nom in list(self.bugs):
            self.move(nom, 0, chute)
            if not self.images % PATTES:
                pas = self.images // PATTES % 2
                self.itemconfigure(f"{nom}-1", state="hidden" if pas else "normal")
                self.itemconfigure(f"{nom}-2", state="normal" if pas else "hidden")
            if self.bbox(nom)[3] > self.haut - px(10):
                self.delete(nom)
                self.bugs.remove(nom)
                self.vies -= 1
                self._noter()
                bruits.jeu("perdu")
        if not self.vies:
            self.itemconfigure(self.mot, text=f"{self.score} bug{'s' * (self.score > 1)} abattu{'s' * (self.score > 1)}\nClique pour rejouer")

    def _noter(self):
        self.itemconfigure(self.tableau, text=f"Bugs abattus : {self.score}")
        self.itemconfigure(self.reste, text="♥ " * self.vies)
