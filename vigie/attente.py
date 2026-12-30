"""Le cercle d'une vérification, et Vigie qui passe la tête dessous : inutile de rester devant, elle continue toute seule."""

import time
import tkinter as tk
from ctypes import byref

import mouvement
from dessin import COULEURS, Progression, police
from lisse import _F, _P, Planche, _argb, _g
from mascotte import Visage, _Vivant, ressort
from mouvement import NORMAL, animer
from ouverture import MARGE
from petit_jeu import Jeu


class Passant(Visage, _Vivant, tk.Canvas):
    """Il surgit du bas de l'écran, parle en montrant le menu des yeux, puis suit la souris en attendant."""

    TEXTE = "Hé ! Pas besoin de rester ici.\nVa où tu veux, je te préviens quand c'est fini."
    OMBREE = False
    LOGO, POINTE, AUTOUR, BOND = 72, 10, (18, 13), 8  # taille du logo ; ce qui relie la bulle à lui ; autour du texte ; le petit saut du « Hé ! »

    def __init__(self, parent, px, clic=None):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, cursor="hand2" if clic else "")
        if clic:  # rien ne l'annonce : c'est une surprise
            self.bind("<Button-1>", lambda _: clic())
        self.px, self.outil, self.photo, self.planche, self.fond = px, None, None, None, None
        self.cote = round(px(self.LOGO) * (1 + 2 * MARGE)) // 4 * 4
        self.monte = self.bulle = 0.0  # de caché, sous le bord, à là
        self.saut = 1.0
        self.create_image(0, 0, anchor="nw", tags="bulle")
        self.create_text(0, 0, anchor="nw", font=police(11), fill=COULEURS["texte"], text=self.TEXTE, tags="texte")
        self.create_image(0, 0, anchor="nw", tags="logo")
        x, y, x2, y2 = self.bbox("texte")
        self.grand = x2 - x + 2 * px(self.AUTOUR[0]), y2 - y + 2 * px(self.AUTOUR[1])
        self.large, self.haut = self.cote + px(self.POINTE) + self.grand[0], self.cote + px(22)  # au-dessus de lui, de quoi rebondir
        self.configure(width=self.large, height=self.haut)
        self.coords("texte", self.cote + px(self.POINTE + self.AUTOUR[0]), self.haut - self.cote // 2 - self.grand[1] // 2 + px(self.AUTOUR[1]))
        self.itemconfigure("texte", text="")
        self.repeindre()

    def arriver(self):
        animer(self, "monte", 1.0, self._peindre, 0.45, self._parler, ressort)

    def partir(self):
        for nom in ("lu", "bulle"):  # la phrase n'arrive pas après son départ
            mouvement.arreter(self, nom)
        self.itemconfigure("texte", text="")
        animer(self, "bulle", 0.0, self._gonfler, 0.12)
        animer(self, "monte", 0.0, self._peindre, 0.3)

    def _parler(self):
        def avancer():
            if "\n" in self._prononcer(self.TEXTE) and not self.regard[0]:
                animer(self, "regard", [-1.0, 0.0], self._peindre, 0.22)  # « là-bas », vers le menu
            self._peindre()

        def finir():
            animer(self, "levres", 0.0, self._peindre, NORMAL)
            if mouvement.animations():  # même si on a changé d'écran entre-temps : il sera vivant au retour
                self.dans(150, self._clin)
                self.dans(900, self._regarder)
                self.dans(2500, self._cligner_parfois)

        animer(self, "bulle", 1.0, self._gonfler, NORMAL, lambda: self.itemconfigure("texte", text=self.TEXTE))
        self.saut = 0.0
        animer(self, "saut", 1.0, self._peindre, 0.42, allure=lambda t: t)
        animer(self, "levres", 1.0, self._peindre, NORMAL)
        animer(self, "lu", 1.0, avancer, len(self.TEXTE) / self.LETTRES_S, finir, lambda t: t)

    def _regarder(self):
        self.dans(100, self._regarder)
        if mouvement.visible(self):
            self._viser(self.winfo_pointerx() - self.winfo_rootx() - self.cote // 2, self.winfo_pointery() - self.winfo_rooty() - self.haut + self.cote // 2)

    # ------------------------------------------------------------ son dessin

    def repeindre(self):
        self._preparer(self.cote)
        self._gonfler()
        self._peindre()

    def _peindre(self):
        self._tracer()
        self.itemconfigure("logo", image=self._en_photo())
        self.coords("logo", 0, round(self.haut - self.cote * self.monte - self.px(self.BOND) * 4 * self.saut * (1 - self.saut)))

    def _gonfler(self):
        """La bulle grandit depuis sa pointe."""
        (l, h), pointe, part, couleur = self.grand, self.px(self.POINTE), self.bulle, COULEURS["survol"]
        if not self.planche:
            self.planche = Planche(l + pointe, h, self["bg"])
        plan, milieu = self.planche, h / 2
        plan.effacer(self["bg"])
        if part > 0.05:
            plan.rectangle(pointe * part, milieu * (1 - part), l * part, h * part, self.px(14) * part, couleur)
            pinceau = _P()
            _g.GdipCreateSolidFill(_argb(couleur), byref(pinceau))
            _g.GdipFillPolygon(plan._g, pinceau, (_F * 6)(0, milieu, (pointe + 1) * part, milieu - 0.7 * pointe * part, (pointe + 1) * part, milieu + 0.7 * pointe * part), 3, 0)
            _g.GdipDeleteBrush(pinceau)
        self.fond = plan.vers(self.fond)
        self.itemconfigure("bulle", image=self.fond)
        self.coords("bulle", self.cote, self.haut - self.cote // 2 - h // 2)


class Attente(Progression):
    """Le cercle seul si c'est court, ou s'il n'y a pas la place."""

    APRES_S, LONG_S = 1, 4  # il laisse d'abord voir le cercle ; en dessous de ce qu'il reste à attendre, il n'aurait pas le temps de finir sa phrase

    def __init__(self, *arguments, **options):
        self.passant, self.jeu, self.libre = None, None, (0, 0)
        super().__init__(*arguments, **options)

    def _placer(self, e):
        super()._placer(e)
        self.libre = e.width, max(0, e.height - self.px(self.HAUTEUR)) * 3 // 5  # sous le cercle
        self._loger()

    def _loger(self):
        if self.passant and not self.jeu:
            if self.passant.large <= self.libre[0] and self.passant.haut <= self.libre[1]:
                self.passant.place(relx=0.5, rely=1, anchor="s")
            else:
                self.passant.place_forget()

    def jouer(self):
        """Le jeu prend sa place, au même endroit."""
        if self.jeu or self.fini:
            return
        large, haut = min(self.libre[0], self.px(440)), min(self.libre[1], self.px(200))  # sans mordre sur le texte du cercle
        p = self.passant  # son logo est à gauche de sa bulle : l'avion en part
        logo = (large - p.large) // 2 + p.cote // 2, haut - p.cote // 2, self.px(p.LOGO) // 2
        p.place_forget()
        self.jeu = Jeu(self, self.px, large, haut, logo, self.quitter_jeu)
        self.jeu.place(relx=0.5, rely=1, anchor="s")

    def quitter_jeu(self):
        """La croix : Vigie reprend sa place, et un clic relance une partie."""
        if self.jeu:
            self.jeu.destroy()
            self.jeu = None
            self._loger()

    def repartir(self, debut):
        if self.passant and self.fini:  # il était parti
            self.passant.destroy()
            self.passant = None
        super().repartir(debut)

    def finir(self):
        if self.jeu:  # le résultat est là : le jeu s'arrête tout de suite
            self.jeu.destroy()
            self.jeu = None
        if self.passant and not self.fini:
            self.passant.partir()
        return super().finir()

    def _avancer(self):
        super()._avancer()
        ecoule = time.monotonic() - self.debut
        if not self.passant and not self.fini and ecoule > self.APRES_S and abs(self.duree - ecoule) > self.LONG_S and mouvement.visible(self):  # il reste longtemps, ou c'est déjà bien plus long que prévu
            self.passant = Passant(self, self.px, self.jouer)
            self._loger()
            self.update_idletasks()  # à sa place avant de bouger, sinon il arriverait d'un coup
            self.passant.arriver()
