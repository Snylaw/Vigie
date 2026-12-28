"""Le logo qui ouvre les yeux : en grand dans Paramètres, et dans le menu, où il ne le dit à personne."""

import ctypes
import math
import tkinter as tk

import mouvement
from lisse import en_image
from mouvement import animer
from ouverture import CLIN_S, GAUCHE_S, MARGE, POSE_S, YEUX_S, Dessin


class _Vivant:
    """Le logo. Sous la souris, son V redevient deux yeux ; un clic, et il fait un clin d'œil."""

    OUVERTS, FERME = YEUX_S[1] + 0.1, GAUCHE_S[0]  # les yeux juste ouverts, avant le clin d'œil ; puis après, avant que le V se forme

    def _naitre(self):
        self.temps, self.eveille, self.outil, self.photo = POSE_S, False, None, None
        for evenement, action in (("<Enter>", self.eveiller), ("<Leave>", self.endormir), ("<Button-1>", self.cligner)):
            self.bind(evenement, lambda _, action=action: action())

    def eveiller(self):
        self.eveille = True
        if self.temps > self.FERME:
            animer(self, "temps", self.FERME, self._peindre, 0.45, self._reveille)

    def _reveille(self):
        self._yeux_ouverts()

    def _yeux_ouverts(self):
        self.temps = self.OUVERTS

    def endormir(self):
        self.eveille = False
        self.temps = max(self.temps, self.FERME)
        animer(self, "temps", POSE_S, self._peindre, 0.7)

    def cligner(self):
        """Puis le V se reforme si la souris est partie."""
        mouvement.arreter(self, "temps")
        self.temps = CLIN_S[0]
        animer(self, "temps", CLIN_S[-1], self._peindre, CLIN_S[-1] - CLIN_S[0], self._yeux_ouverts if self.eveille else self.endormir, lambda t: t)

    def _preparer(self, cote):
        """La couleur de derrière vient peut-être de changer."""
        if self.outil:
            self.outil.fermer()
        r, v, b = (x // 256 for x in self.winfo_rgb(self["bg"]))
        self.outil = Dessin(cote, 0xFF << 24 | r << 16 | v << 8 | b)

    def _en_photo(self):
        n = self.outil.cote
        points, image = ctypes.string_at(self.outil.image.bits, 4 * n * n), bytearray(3 * n * n)
        for canal in range(3):  # Windows range les couleurs dans l'autre sens
            image[canal::3] = points[2 - canal :: 4]
        self.photo = en_image(b"P6 %d %d 255\n" % (n, n) + image, n, n, self.photo)
        return self.photo

    def destroy(self):
        if self.outil:
            self.outil.fermer()
            self.outil = None
        super().destroy()


class Mascotte(_Vivant, tk.Label):
    """En grand, avec son ombre."""

    def __init__(self, parent, px, cote):
        super().__init__(parent, bg=parent["bg"], bd=0, padx=0, pady=0, cursor="hand2")
        self.cote = round(cote * (1 + 2 * MARGE)) // 4 * 4
        self._naitre()
        self.repeindre()

    def repeindre(self):
        self._preparer(self.cote)
        self._peindre()

    def _peindre(self):
        self.outil.dessiner(self.temps, self.cote)
        self.configure(image=self._en_photo())

    def liberer(self):
        self.configure(image="")
        self.photo = None


class Marque(_Vivant, tk.Canvas):
    """Celui du menu. Au repos, l'icône de Vigie ; elle ne s'anime que sous la souris, et rien ne l'annonce : c'est une surprise."""

    glisse = "centrer"  # voir mouvement.plier() : il monte en rapetissant

    def __init__(self, parent):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0)
        self.create_image(0, 0, anchor="nw", tags="logo")
        self.logo = None
        self._naitre()

    def poser(self, logo):
        """`logo` : l'icône, à la bonne taille."""
        self.logo, cote = logo, logo.width()
        mouvement.arreter(self, "temps")
        self.temps = POSE_S
        self.configure(width=cote, height=cote)
        self._peindre()

    def _reveille(self):
        self._yeux_ouverts()
        self.after(180, lambda: self.eveille and self.cligner())

    def repeindre(self):
        if self.outil:
            self._peindre(True)

    def _peindre(self, neuf=False):
        if self.temps >= POSE_S:
            if self.outil:
                self.outil.fermer()
                self.outil = None
            self.itemconfigure("logo", image=self.logo)
            self.coords("logo", 0, 0)
            return
        cote = self.logo.width()
        taille = cote * (1 + 2 * MARGE)  # l'ombre dépasse, hors de la toile
        if neuf or not self.outil:
            self._preparer(math.ceil(taille / 4) * 4)
        self.outil.dessiner(self.temps, taille)
        self.itemconfigure("logo", image=self._en_photo())
        self.coords("logo", *2 * [round((cote - taille) / 2)])
